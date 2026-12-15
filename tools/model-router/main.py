"""model-router entrypoint: which model a sub-agent runs on.

The rules live in tools/_lib/modelpolicy.py, shared with the Claude Code hook. This file adds what a
command needs: the user's config, the list of models a provider offers, and JSON in / JSON out.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

TOOL_ROOT = Path(__file__).resolve().parent
FRAMEWORK_ROOT = TOOL_ROOT.parents[1]
if str(FRAMEWORK_ROOT) not in sys.path:
    sys.path.insert(0, str(FRAMEWORK_ROOT))

from tools._lib import modelpolicy as policy  # noqa: E402
from tools._lib import userdata  # noqa: E402
from tools._lib.io import emit, fail  # noqa: E402

TOOL = "model-router"


class UsageError(Exception):
    """Bad arguments: exit 2 with code invalid_argument."""


class ProviderError(Exception):
    """A provider's model list could not be read."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise UsageError(message)


def config_path() -> Path:
    return userdata.config_dir(TOOL) / "config.json"


def _split(value: str | None) -> list[str] | None:
    if not value:
        return None
    if value.lstrip().startswith("["):
        try:
            return [str(v) for v in json.loads(value)]
        except ValueError as e:
            raise UsageError(f"--available is not a JSON list: {e}") from e
    return [v.strip() for v in value.split(",") if v.strip()]


def _provider(name: str) -> dict:
    path = userdata.config_dir("llm") / "providers.json"
    try:
        providers = json.loads(path.read_text(encoding="utf-8")).get("providers") or {}
    except (OSError, ValueError) as e:
        raise ProviderError(f"no readable provider list at {path}; pass --available instead") from e
    if name not in providers:
        raise UsageError(f"unknown provider {name!r}; configured: {', '.join(providers) or 'none'}")
    return providers[name]


def _is_local(entry: dict) -> bool:
    return any(h in str(entry.get("base_url") or "") for h in ("localhost", "127.0.0.1", "[::1]"))


def models_of(name: str, entry: dict, *, opener=urllib.request.urlopen) -> list[str]:
    """The model ids an OpenAI-compatible or Anthropic provider lists at /models."""
    from tools._lib import creds
    base = str(entry.get("base_url") or "").rstrip("/")
    if not base:
        raise ProviderError(f"provider {name!r} has no base_url to ask (adapter {entry.get('adapter')}); "
                            "pass --available instead")
    headers, style = {"Accept": "application/json"}, entry.get("auth_style") or "bearer"
    if entry.get("adapter") == "claude_api":
        base = base if base.endswith("/v1") else base + "/v1"
        headers["anthropic-version"] = entry.get("anthropic_version") or "2023-06-01"
    if style != "none":
        key = creds.get_optional("llm", name)
        if not key:
            raise ProviderError(f"no key stored for provider {name!r}: python scripts/set-credential.py llm {name}")
        headers.update({"x-api-key": key} if entry.get("adapter") == "claude_api" else
                       {"api-key": key} if style == "api-key" else {"Authorization": f"Bearer {key}"})
    try:
        with opener(urllib.request.Request(base + "/models", headers=headers), timeout=20) as r:
            rows = json.loads(r.read().decode("utf-8")).get("data") or []
    except (urllib.error.URLError, OSError, ValueError) as e:
        # the reason only: the request carries the key
        raise ProviderError(f"provider {name!r} did not answer its model list ({type(e).__name__}); "
                            "pass --available instead") from None
    return [str(m["id"]) for m in rows if isinstance(m, dict) and m.get("id")]


def _offer(args) -> tuple[list[str] | None, str | None]:
    """(the models on offer, the host) for the arguments given."""
    available, host = _split(args.available), args.host
    if available is None and args.provider:
        entry = _provider(args.provider)
        if _is_local(entry):
            return None, host or "local"
        available = models_of(args.provider, entry)
    return available, host


def _pick(args, available, host, overrides, **task) -> dict:
    try:
        answer = policy.pick(args.main_model, host=host, available=available, overrides=overrides, **task)
    except ValueError as e:
        raise UsageError(str(e)) from e
    answer["host_params"] = policy.host_params(host, answer)
    return answer


def pick(args) -> dict:
    if not args.kind and not args.task:
        raise UsageError("pass --task (what the sub-agent will do) or --kind")
    available, host = _offer(args)
    return _pick(args, available, host, policy.load_overrides(config_path()),
                 kind=args.kind, task=args.task, tool_calls=args.tool_calls)


def plan(args) -> dict:
    raw = args.tasks
    if raw.startswith("@"):
        try:
            raw = Path(raw[1:]).read_text(encoding="utf-8")
        except OSError as e:
            raise UsageError(f"--tasks {args.tasks}: {e}") from e
    try:
        tasks = json.loads(raw)
    except ValueError as e:
        raise UsageError(f"--tasks is not JSON: {e}") from e
    if not isinstance(tasks, list) or not tasks or not all(isinstance(t, dict) for t in tasks):
        raise UsageError('--tasks is a list of objects: [{"title": "...", "task": "...", "kind": "..."}]')
    (available, host), overrides, picks = _offer(args), policy.load_overrides(config_path()), []
    for i, t in enumerate(tasks):
        if not (t.get("title") or t.get("task") or t.get("kind")):
            raise UsageError(f"--tasks[{i}] needs a title, a task or a kind")
        picks.append({"title": t.get("title"),
                      **_pick(args, available, host, overrides, kind=t.get("kind"), title=t.get("title"),
                              task=t.get("task") or t.get("title"), tool_calls=t.get("tool_calls"))})
    return {"picks": picks, "by_model": dict(Counter(p["model"] for p in picks if p["launch"])),
            "inline": sum(not p["launch"] for p in picks)}


def levels(args) -> dict:
    overrides, path = policy.load_overrides(config_path()), config_path()
    placed = {m: (lambda p: p and {"level": p.level, "provider": p.provider})(policy.place(m, overrides.get("families")))
              for m in _split(args.models) or []}
    return {"levels": list(policy.LEVELS), "kinds": {**policy.KINDS, **(overrides.get("kinds") or {})},
            "families": [{"match": m, "provider": p, "level": policy.level_of(r)}
                         for m, p, r, _ in [*(overrides.get("families") or []), *policy.FAMILIES]],
            "placed": placed, "config": {"path": str(path), "exists": path.exists()}}


def _common(p) -> None:
    p.add_argument("--main-model", dest="main_model", required=True, help="model id of the main thread")
    p.add_argument("--host", help="claude-code | codex | opencode | llm | local | mcp-client | live-intelligence | chatgpt")
    p.add_argument("--available", help="models on offer, comma-separated or as a JSON list")
    p.add_argument("--provider", help="an entry of the llm tool's providers.json whose model list to read")


def _pick_args(p) -> None:
    _common(p)
    p.add_argument("--task", help="what the sub-agent will do")
    p.add_argument("--kind", help=" | ".join(policy.KINDS))
    p.add_argument("--tool-calls", dest="tool_calls", type=int, help="about how many tool calls it takes")


def _plan_args(p) -> None:
    _common(p)
    p.add_argument("--tasks", required=True, help="JSON list of {title, task, kind, tool_calls}, or @path")


def _levels_args(p) -> None:
    p.add_argument("--models", help="model ids to place on the scale, comma-separated")


@dataclass(frozen=True)
class ActionDef:
    func: Callable
    add_args: Callable
    description: str


ACTIONS = {"pick": ActionDef(pick, _pick_args, "The model for one sub-agent."),
           "plan": ActionDef(plan, _plan_args, "The same for several at once."),
           "levels": ActionDef(levels, _levels_args, "The scale and what is on it.")}


def build_parser(action: str) -> argparse.ArgumentParser:
    p = _Parser(prog=f"{TOOL} {action}", description=ACTIONS[action].description)
    ACTIONS[action].add_args(p)
    return p


def dispatch(action: str, argv: list[str]) -> dict:
    if action not in ACTIONS:
        raise UsageError(f"unknown action: {action}. Known: {', '.join(ACTIONS)}")
    return ACTIONS[action].func(build_parser(action).parse_args(argv))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(f"usage: {TOOL} <action> [args]\nactions: {', '.join(ACTIONS)}")
        return 0
    try:
        emit(dispatch(argv[0], argv[1:]))
        return 0
    except UsageError as e:
        fail("invalid_argument", str(e), exit_code=2)
    except ProviderError as e:
        fail("provider_unavailable", str(e))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
