"""Claude Code hook (PreToolUse on the Agent tool): set the model a sub-agent runs on.

Wired in .claude/settings.json, so every session in this repository has it. The rules are in
tools/_lib/modelpolicy.py; this file only reads the hook's input and writes its answer.

What it does, in order:
  * a fork, or an agent type that declares its own model: left alone;
  * `model` given: kept, and lowered to the main thread's own only when it is above it;
  * `model` missing on a general agent: chosen from the title and the prompt.

It never blocks and never asks: any error, an unknown main model, or CLAUDE_CODE_SUBAGENT_MODEL set by
the user leaves the launch as it was. Standard library only.

The hook input does not name the main thread's model, so it is read from the end of the session's
transcript: the `model` of the newest assistant message that is not from a sub-agent.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

GENERAL_TYPES = {"", "general-purpose", "claude", "plan"}
_TAIL_BYTES = 512 * 1024


def main_model(transcript_path: str | None) -> str | None:
    try:
        path = Path(str(transcript_path))
        with path.open("rb") as f:
            size = path.stat().st_size
            f.seek(max(0, size - _TAIL_BYTES))
            lines = f.read().split(b"\n")
    except (OSError, ValueError):
        return None
    for line in reversed(lines):
        if b'"assistant"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        model = (row.get("message") or {}).get("model")
        # `<synthetic>` marks a message the app wrote itself
        if row.get("type") == "assistant" and not row.get("isSidechain") and model and not model.startswith("<"):
            return model
    return None


def decide(payload: dict, env=os.environ) -> tuple[dict | None, dict]:
    """(the tool input to send instead, or None to leave it; what was decided, for the log)."""
    from tools._lib import modelpolicy as policy
    if payload.get("tool_name") not in ("Agent", "Task"):
        return None, {"skip": "not a sub-agent launch"}
    given = payload.get("tool_input") or {}
    kind_of_agent = str(given.get("subagent_type") or "").strip().lower()
    if kind_of_agent == "fork":
        return None, {"skip": "a fork runs on its parent's model"}
    if env.get("CLAUDE_CODE_SUBAGENT_MODEL"):
        return None, {"skip": "CLAUDE_CODE_SUBAGENT_MODEL is set"}
    overrides = _overrides(policy)
    if overrides.get("enabled") is False:
        return None, {"skip": "switched off in config"}
    main = main_model(payload.get("transcript_path"))
    placed = policy.place(main, overrides.get("families"))
    if placed is None or not placed.alias:
        return None, {"skip": "main model unknown", "main": main}
    asked = str(given.get("model") or "").strip()
    if asked:
        wanted = policy.place(asked, overrides.get("families"))
        if wanted is None or wanted.rank <= placed.rank:
            return None, {"skip": "chosen by the caller", "main": main, "model": asked}
        return {**given, "model": placed.alias}, {"main": main, "model": placed.alias, "lowered_from": asked}
    if kind_of_agent not in GENERAL_TYPES:
        return None, {"skip": f"agent type {kind_of_agent} has its own rule", "main": main}
    answer = policy.pick(main, task=given.get("prompt"), title=given.get("description"), overrides=overrides)
    params = (policy.host_params("claude-code", answer) or {}).get("params") or {}
    if not params.get("model") or params["model"] == placed.alias:
        return None, {"skip": "the main thread's own level", "main": main, "kind": answer["kind"]}
    return {**given, **params}, {"main": main, "model": params["model"], "kind": answer["kind"]}


def _overrides(policy) -> dict:
    try:
        from tools._lib import userdata
        return policy.load_overrides(userdata.config_dir("model-router") / "config.json")
    except Exception:  # noqa: BLE001 - no user data folder: the defaults
        return {}


def _log(decision: dict, payload: dict) -> None:
    """One line per launch, without the prompt or the title: enough to see what was chosen."""
    try:
        from tools._lib import userdata
        folder = userdata.state_dir("model-router")
        folder.mkdir(parents=True, exist_ok=True)
        row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "session": payload.get("session_id"),
               "type": (payload.get("tool_input") or {}).get("subagent_type"), **decision}
        with (folder / "decisions.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:  # noqa: BLE001 - the log is a convenience
        pass


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        changed, decision = decide(payload)
        if changed is not None:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": changed}}))
        if "model" in decision or "main" in decision:
            _log(decision, payload)
    except Exception as e:  # noqa: BLE001 - never in the way of a launch
        print(f"hook-subagent-model: {type(e).__name__}: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
