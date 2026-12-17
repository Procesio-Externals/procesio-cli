"""The public surface: what the hosted instance (hosted/app.py) serves, built from public_surface.yaml.

The named tools are the platform's (platform_surface.yaml), chosen by name, each given a
`workspace_id` argument because a public call has no turn workspace. A result is held to the
size public_surface.yaml sets in `limits`. No generic tool of server.py is served: not the
tools that run any action by its name (run_tool, run_agent), not their index (capabilities),
not get_skill, which hands out a skill's files by path, and never a *_confirmed tool.
public_surface.yaml says why each rule exists; this module applies them.

WHAT A CALL GOES THROUGH
    named tool   -> argument_refusal (an id where an id is asked, no config key the builder
                    writes through unchecked, a served guidance topic), then
                    platform_server.call_declared with this declaration and this surface's cap.
                    A config topic is answered with the schema this server accepts.

    Not served today; kept, with their tests, as what such a tool must obey where it is served:
    get_skill    -> server._call_tool, unchanged. Its `name` lists the skills this image carries.
    run_tool /
    run_agent    -> the refusals below, then server._call_tool. Nothing refused starts a process.
    capabilities -> server._call_tool, then every refused action and argument is taken out of the
                    answer, so the model is not shown what it cannot call.

THE REFUSALS (in this order; the first that applies answers):
    1. an irreversible action (gate.classify). There is no confirmed twin here.
    2. a credential action: its name holds "credential", or its manifest description names a
       refused route (/api/Credentials). Read from the manifest, so a generated action added
       later is refused without a change here. The actions of `credential_metadata_actions`
       are not credential actions: they answer with the id, name and type of what exists.
    3. an action of `refused_actions` (a file on the caller's disk).
    4. the raw `request` action with a method outside `request_methods`, or a path under a
       refused route.
    5. an argument the action does not declare in its manifest, by its exact name. argparse
       completes an abbreviated flag (`config-fi` runs as `--config-file`), so a name test
       alone would be walked around; only declared names reach the tool.
    6. an argument named in `refused_args`, or any value starting with `@` (the procesio tool
       reads `@path` as "the JSON is in this file", a file on this server's disk).

Imports the generic surface and the platform's (it serves both) and never chat_server.py.
"""
from __future__ import annotations

import copy
import fnmatch
import functools
import json
import os
import posixpath
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bridge  # noqa: E402  (shared substrate)
import gate  # noqa: E402
import guidance_view  # noqa: E402  (the guidance text, written for this surface)
import platform_server  # noqa: E402  (the named tools' definitions and their dispatch)
import protocol  # noqa: E402
import server  # noqa: E402  (the generic tools)
import surface  # noqa: E402

SURFACE_PATH = Path(__file__).resolve().parent / "public_surface.yaml"
SURFACE_NAME = "public"


class SurfaceError(Exception):
    """public_surface.yaml does not fit the platform's declaration. The message names what."""


def load_surface(path: Path = SURFACE_PATH) -> dict:
    """Parse the public declaration. Kept a function so tests can load it directly."""
    return surface.load(path)


def compose(public: dict, platform: dict) -> dict:
    """The declaration served: the platform entries named in `include`, in that order, each with
    its overrides and, when it targets the procesio tool, the public common arguments.

    A platform entry's `max_response_bytes` is dropped: that cap is the platform's (its worker's
    output limit), and this surface sets its own in `limits`."""
    by_name = {spec["name"]: spec for spec in platform["tools"]}
    include = list(public.get("include") or [])
    missing = [name for name in include if name not in by_name]
    if missing:
        raise SurfaceError(f"public_surface.yaml includes tools the platform does not declare: "
                           f"{', '.join(missing)}")
    overrides = public.get("overrides") or {}
    unknown = sorted(set(overrides) - set(include))
    if unknown:
        raise SurfaceError(f"public_surface.yaml overrides tools it does not include: {', '.join(unknown)}")
    common = public.get("common_args") or {}
    in_workspace = set(public.get("workspace_agent_actions") or [])
    topics = list((public.get("guidance") or {}).get("topics") or [])
    tools = []
    for name in include:
        spec = copy.deepcopy(by_name[name])
        spec.pop("max_response_bytes", None)
        spec.update(copy.deepcopy(overrides.get(name) or {}))
        if spec["target"].get("tool") == "procesio" or (
                spec["target"].get("agent") and spec["target"].get("action") in in_workspace):
            spec["common"] = list(spec.get("common") or []) + [k for k in common
                                                               if k not in (spec.get("common") or [])]
        if topics and spec["target"].get("agent") and spec["target"].get("action") == "guidance":
            for arg in spec.get("args") or []:
                if arg["flag"] == "topic":
                    arg["enum"] = list(topics)
                    arg["description"] = "The config to read the shape of."
        tools.append(spec)
    out = {"surface_version": public["surface_version"], "common_args": copy.deepcopy(common),
           "tools": tools}
    if public.get("limits"):
        out["limits"] = copy.deepcopy(public["limits"])
    return out


PUBLIC = load_surface()
GENERIC_RULES = PUBLIC.get("generic") or {}
SURFACE = platform_server.resolved(compose(PUBLIC, platform_server.SURFACE))
_limit = (SURFACE.get("limits") or {}).get("max_response_bytes")
MAX_RESPONSE_BYTES: int | None = int(_limit) if _limit else None
_BY_NAME = {spec["name"]: spec for spec in SURFACE["tools"]}
SERVER_INFO = {"name": "procesio-mcp", "version": SURFACE["surface_version"]}
# What a client is told before it calls anything (public_surface.yaml says why it is there).
INSTRUCTIONS = " ".join(str(PUBLIC.get("instructions") or "").split()) or None

# The three rules below are this server's own (public_surface.yaml says why each is there).
GUIDANCE_TOPICS = tuple((PUBLIC.get("guidance") or {}).get("topics") or ())
ID_ONLY_FLAGS = frozenset(PUBLIC.get("id_only_flags") or [])
ID_LIST_FLAGS = frozenset(PUBLIC.get("id_list_flags") or [])
JSON_TEXT_VALUES = dict(PUBLIC.get("json_text_values") or {})
REFUSED_CONFIG_KEYS = tuple(str(p) for p in PUBLIC.get("refused_config_keys") or [])
_ANSWERS = PUBLIC.get("answers") or {}
ANSWER_OMIT_KEYS = frozenset(_ANSWERS.get("omit_keys") or [])
ANSWER_TEXT_KEYS = frozenset(_ANSWERS.get("text_keys") or [])
ANSWER_REMOVE_TEXT = tuple(re.compile(p) for p in _ANSWERS.get("remove_text") or [])
# The arguments every tool takes (workspace_id), by the name a caller gives them.
_COMMON_ID_ARGS = frozenset(name for name, arg in (PUBLIC.get("common_args") or {}).items()
                            if isinstance(arg, dict) and arg.get("flag") in ID_ONLY_FLAGS)
_ID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

_REFUSED_ARGS = [str(p).lower() for p in GENERIC_RULES.get("refused_args") or []]
_REFUSED_ACTIONS = frozenset(GENERIC_RULES.get("refused_actions") or [])
_REFUSED_ROUTES = [str(r).lower().strip("/") for r in GENERIC_RULES.get("refused_routes") or []]
_CREDENTIAL_METADATA = frozenset(
    ("tool" if "tool" in e else "agent", e.get("tool") or e.get("agent"), e["action"])
    for e in GENERIC_RULES.get("credential_metadata_actions") or [])
_REQUEST_METHODS = frozenset(str(m).upper() for m in GENERIC_RULES.get("request_methods") or ["GET"])
_RAW_REQUEST = "request"


# --- the generic tools ------------------------------------------------------------------------

_PUBLIC_DESCRIPTIONS = {
    "run_tool": (
        "Run one PROCESIO tool action. 'args' is a JSON object of flag name -> value "
        "(objects and arrays pass as they are). Find the action and its arguments with "
        "capabilities first. Refused here, without running: irreversible actions (delete, send, "
        "publish), anything that reads or changes credentials, and arguments that name a file. "
        "Tell the user to do those in PROCESIO."),
    "run_agent": (
        "Run one action of the procesio agent: guidance (how to build in PROCESIO), checklist, "
        "verify or audit of a process. Irreversible actions are refused here."),
}


def _skill_names() -> list[str]:
    """The skills this installation carries: on the hosted image, the ones its image set lists."""
    try:
        return sorted(s["name"] for s in bridge.registry.list_skills() if s.get("ready"))
    except Exception:  # noqa: BLE001 - a registry that cannot list leaves the name free-form
        return []


def _generic_tool(entry: dict) -> dict:
    out = copy.deepcopy(entry)
    if out["name"] in _PUBLIC_DESCRIPTIONS:
        out["description"] = _PUBLIC_DESCRIPTIONS[out["name"]]
        # `credential` picks a stored credential, which this server never reads.
        out["inputSchema"]["properties"].pop("credential", None)
    if out["name"] == "get_skill":
        # No capabilities tool is served to list the skills, so the schema names them.
        names = _skill_names()
        if names:
            out["inputSchema"]["properties"]["name"]["enum"] = names
    return out


_GENERIC_ENTRIES = {t["name"]: t for t in server.TOOLS}
_unknown_generic = [n for n in GENERIC_RULES.get("tools") or [] if n not in _GENERIC_ENTRIES]
if _unknown_generic:
    raise SurfaceError(f"public_surface.yaml names generic tools server.py does not serve: "
                       f"{', '.join(_unknown_generic)}")
GENERIC_TOOLS = [_generic_tool(_GENERIC_ENTRIES[n]) for n in GENERIC_RULES.get("tools") or []]
GENERIC_NAMES = frozenset(t["name"] for t in GENERIC_TOOLS)
_confirmed = sorted(n for n in GENERIC_NAMES if n.endswith("_confirmed"))
if _confirmed:
    raise SurfaceError(f"the public surface serves no confirmed tool: {', '.join(_confirmed)}")

NAMED_TOOLS = surface.build_tools(SURFACE)
TOOLS = NAMED_TOOLS + GENERIC_TOOLS
NAMES = frozenset(t["name"] for t in TOOLS)


def target_of(name: str) -> tuple[str, str | None] | None:
    """(tool or agent, action) behind a named tool, for a log line. None for any other name."""
    spec = _BY_NAME.get(name)
    if spec is None:
        return None
    target = spec["target"]
    return target.get("tool") or target.get("agent"), target.get("action")


# --- the refusals -----------------------------------------------------------------------------

@functools.lru_cache(maxsize=64)
def _manifest_of(kind: str, name: str):
    """The registered tool or agent; None when it is unknown."""
    try:
        return (bridge.registry.get_tool(name) if kind == "tool"
                else bridge.registry.get_agent(name))
    except Exception:  # noqa: BLE001 - an unknown name fails on its own terms later
        return None


def _actions_of(kind: str, name: str) -> dict:
    """{action: description} of a registered tool or agent; empty when it is unknown."""
    manifest = _manifest_of(kind, name)
    if manifest is None:
        return {}
    return {a.name: (a.description or "") for a in manifest.actions or []}


def declared_args(kind: str, name: str, action: str | None) -> frozenset[str] | None:
    """The argument names the manifest declares for this action (and for the whole tool), or
    None when the tool or the action is unknown: then the run answers that on its own terms."""
    manifest = _manifest_of(kind, name)
    if manifest is None:
        return None
    names = {a.name for a in manifest.args or []}
    if action:
        spec = manifest.get_action(action)
        if spec is None:
            return None
        names |= {a.name for a in spec.args or []}
    return frozenset(names)


def _normal_path(text: str) -> str:
    """A path as the server it reaches will read it: percent-decoded until it no longer changes
    (a double encoding is decoded twice somewhere), backslashes as slashes, doubled slashes and
    `.` / `..` segments resolved, lower case."""
    out = text or ""
    for _ in range(5):
        decoded = urllib.parse.unquote(out)
        if decoded == out:
            break
        out = decoded
    out = out.replace("\\", "/")
    out = re.sub(r"/+", "/", out)
    path, sep, rest = out.partition("?")
    path = posixpath.normpath("/" + path.lstrip("/")) if path else path
    return (path + sep + rest).lower()


def _names_refused_route(text: str) -> bool:
    """Whether a path or a description names a refused route. Case, percent-encoding (once or
    more), a missing leading slash, backslashes, doubled slashes and `..` do not hide one."""
    low = _normal_path(text)
    return any(route in low for route in _REFUSED_ROUTES)


def is_credential_action(kind: str, name: str, action: str | None) -> bool:
    """An action that reads, writes or tests a credential (module doc, refusal 2)."""
    if not action or (kind, name, action) in _CREDENTIAL_METADATA:
        return False        # the second: a reader of names and types only (public_surface.yaml)
    if "credential" in action.lower():
        return True
    return _names_refused_route(_actions_of(kind, name).get(action, ""))


def _arg_refused(flag: str) -> bool:
    low = str(flag).lower().lstrip("-").replace("_", "-")
    return any(fnmatch.fnmatchcase(low, pattern) for pattern in _REFUSED_ARGS)


def _is_file_reference(value) -> bool:
    values = value if isinstance(value, list) else [value]
    return any(isinstance(v, str) and v.startswith("@") for v in values)


def _refused(code: str, name, action, reason: str, message: str, **extra) -> tuple[dict, bool]:
    """A refusal: counted, logged (one line, never the arguments) and answered."""
    bridge.metrics.refusal(code)
    bridge.log_refusal(code, name, action, reason)
    return {"refused": message, "code": code, **extra}, True


def refusal(kind: str, name: str | None, action: str | None, args, *,
            irreversible_gate: bool = True) -> tuple[dict, bool] | None:
    """Why this call may not run here, or None. In the order of the module doc.

    `irreversible_gate` False leaves an irreversible action to the caller: the platform's
    assistant sends one through the approval tools of server.py, which this server does not
    have. Every other rule holds on both."""
    if not name:
        return None  # server._run answers the missing name
    verdict = gate.classify(name, action)
    if irreversible_gate and not verdict["reversible"]:
        return _refused("irreversible_denied", name, action,
                        "an irreversible action where none is offered",
                        f"This action is irreversible ({verdict['blast_class']}) and is not offered "
                        f"on this server. Tell the user to do it in PROCESIO.",
                        verb=verdict["verb"], blast_class=verdict["blast_class"])
    if is_credential_action(kind, name, action):
        return _refused("credential_denied", name, action, "a credential action where none is offered",
                        "Credentials are not read, changed or tested through this server. Tell the "
                        "user to manage credentials in PROCESIO (Credentials).")
    if action in _REFUSED_ACTIONS:
        return _refused("local_only_denied", name, action, "an action that needs a local file",
                        f"{action} works with a file on the caller's disk, which this server does "
                        f"not have. Do not retry it here.")
    args = args if isinstance(args, dict) else {}
    if kind == "tool" and action == _RAW_REQUEST:
        method = str(args.get("method") or "GET").upper()
        if method not in _REQUEST_METHODS:
            return _refused("irreversible_denied", name, action,
                            "the raw request action with a method it may not use here",
                            f"The raw request action runs only {', '.join(sorted(_REQUEST_METHODS))} "
                            f"here. Use the named action for the change.")
        if _names_refused_route(str(args.get("path") or "")):
            return _refused("credential_denied", name, action,
                            "the raw request action on a credential route",
                            "Credentials are not read through this server. Tell the user to manage "
                            "credentials in PROCESIO (Credentials).")
    declared = declared_args(kind, name, action)
    if declared is not None:
        undeclared = sorted(str(flag) for flag in args if flag not in declared)
        if undeclared:
            return _refused("local_only_denied", name, action,
                            "an argument the action does not declare",
                            f"{name} {action} has no argument {', '.join(undeclared)}. Pass the "
                            f"full names, as capabilities lists them.",
                            valid=sorted(a for a in declared if not _arg_refused(a)))
    for flag, value in args.items():
        if _arg_refused(flag):
            return _refused("local_only_denied", name, action, "an argument that names a file or a local choice",
                            f"Argument {flag} is not accepted on this server: it names a file or a "
                            f"local choice. Pass the value itself (for JSON, the JSON text), or "
                            f"leave it out.")
        if _is_file_reference(value):
            return _refused("local_only_denied", name, action, "an argument value that names a file (@)",
                            f"{flag}: a value starting with @ names a file, and this server reads "
                            f"no files. Pass the value itself (for JSON, the JSON text).")
    return None


# --- capabilities without what is refused -----------------------------------------------------

def _action_refused(kind: str, name: str, action: str | None, irreversible: bool = True) -> bool:
    if not action:
        return False
    return ((irreversible and not gate.classify(name, action)["reversible"])
            or is_credential_action(kind, name, action) or action in _REFUSED_ACTIONS)


def _without_refused_args(args):
    if not isinstance(args, list):
        return args
    return [a for a in args if not (isinstance(a, dict) and _arg_refused(a.get("name", "")))]


def scrub_capabilities(answer: dict, *, irreversible: bool = True) -> dict:
    """The capabilities answer without the actions and arguments this server refuses.
    `irreversible` False keeps the irreversible ones: see refusal."""
    if not isinstance(answer, dict):
        return answer
    out = copy.deepcopy(answer)
    if isinstance(out.get("matches"), list):
        kept = []
        for match in out["matches"]:
            if _action_refused(match.get("kind", "tool"), match.get("name", ""), match.get("action"), irreversible):
                continue
            if "args" in match:
                match["args"] = _without_refused_args(match["args"])
            kept.append(match)
        out["matches"] = kept
        out["count"] = len(kept)
    cap = out.get("capability")
    if isinstance(cap, dict):
        kind, name = cap.get("kind", "tool"), cap.get("name", "")
        one = cap.get("action")
        if isinstance(one, dict):
            if _action_refused(kind, name, one.get("name"), irreversible):
                return {"refused": f"{name} {one.get('name')} is not offered on this server.",
                        "hint": "Search for another action with capabilities search='<keywords>'."}
            one["args"] = _without_refused_args(one.get("args"))
        if isinstance(cap.get("actions"), list):
            kept = []
            for item in cap["actions"]:
                action = item.get("name") if isinstance(item, dict) else item
                if _action_refused(kind, name, action, irreversible):
                    continue
                if isinstance(item, dict):
                    item["args"] = _without_refused_args(item.get("args"))
                kept.append(item)
            cap["actions"] = kept
            if "action_count" in cap:
                cap["action_count"] = len(kept)
        if isinstance(cap.get("args"), list):
            cap["args"] = _without_refused_args(cap["args"])
    return out


# --- dispatch ---------------------------------------------------------------------------------

def call_generic(name: str, arguments: dict | None) -> tuple[dict, bool]:
    """One generic call, with this server's rules (module doc). Never raises."""
    arguments = arguments if isinstance(arguments, dict) else {}
    if name not in GENERIC_NAMES:
        return {"error": f"unknown tool: {name}"}, True
    if name in ("run_tool", "run_agent"):
        kind = "tool" if name == "run_tool" else "agent"
        target = arguments.get(kind)
        refused = refusal(kind, target, arguments.get("action"), arguments.get("args"))
        if refused is not None:
            return refused
        arguments = {k: v for k, v in arguments.items() if k != "credential"}
    payload, is_error = server._call_tool(name, arguments)
    if name == "capabilities" and not is_error:
        payload = scrub_capabilities(payload)
        if "refused" in payload:
            return payload, True
    return payload, is_error


# --- a workspace the account cannot use --------------------------------------------------------
#
# Web-Api answers 401, not 403, to a call scoped to a workspace the account has no access to. The
# tool reads a 401 as a rejected token (auth_expired), and the model is then told to get a new
# token, which changes nothing. When a call that named a workspace ends that way, the list of the
# account's workspaces (same token, no workspace scope) says which of the two it was.

_WORKSPACE_LIST = ("procesio", "list-workspaces")


def _error_code(payload) -> str | None:
    err = payload.get("error") if isinstance(payload, dict) else None
    return err.get("code") if isinstance(err, dict) else None


def _workspace_row(workspace_id: str) -> tuple[bool, dict | None]:
    """(the list was read, this workspace's row in it or None). The list not being readable
    means the token really is rejected, or Web-Api is down: the first answer then stands."""
    try:
        res = bridge.run_tool(_WORKSPACE_LIST[0], _WORKSPACE_LIST[1], {})
    except Exception:  # noqa: BLE001 - a diagnosis must not turn one failure into another
        return False, None
    rows = (res.get("data") or {}).get("result") if isinstance(res, dict) and res.get("ok") else None
    if not isinstance(rows, list):
        return False, None
    wanted = workspace_id.strip().lower()
    for row in rows:
        if isinstance(row, dict) and str(row.get("id") or "").lower() == wanted:
            return True, row
    return True, None


def _explain_workspace_refusal(spec: dict, arguments, payload: dict) -> dict:
    """The answer to give for a failed call: `payload`, or workspace_forbidden in its place when
    the token was rejected only because of the workspace the call named."""
    workspace_id = arguments.get("workspace_id") if isinstance(arguments, dict) else None
    target = (spec["target"].get("tool"), spec["target"].get("action"))
    if (_error_code(payload) != "auth_expired" or not isinstance(workspace_id, str)
            or not workspace_id.strip() or target == _WORKSPACE_LIST):
        return payload
    read, row = _workspace_row(workspace_id)
    if not read or (row is not None and row.get("hasAccess") is not False):
        return payload  # the token itself, or something this check cannot name
    lister = next((s["name"] for s in SURFACE["tools"]
                   if (s["target"].get("tool"), s["target"].get("action")) == _WORKSPACE_LIST), None)
    message = (f"This account belongs to workspace {workspace_id} but has no access to it."
               if row is not None else
               f"Workspace {workspace_id} is not one of this account's workspaces.")
    bridge.log_refusal("workspace_forbidden", spec["target"].get("tool") or spec["target"].get("agent"),
                       spec["target"].get("action"), "a workspace the account cannot use")
    hint = "Do not repeat the call with this workspace_id. Leave it out to act in the default workspace"
    hint += f", or call {lister} for the workspaces this account can use." if lister else "."
    return {"read_only": payload.get("read_only", bool(spec["read_only"])),
            "dry_run": payload.get("dry_run", False), "ok": False,
            "error": {"code": "workspace_forbidden", "message": message,
                      "details": {"workspace_id": workspace_id}},
            "hint": hint}


# --- guidance, as a caller of this server reads it ----------------------------------------------

_GUIDED_TOOL = "procesio"   # the tool whose actions the guidance names


@functools.lru_cache(maxsize=1)
def _guidance_names() -> "guidance_view.Names | None":
    """What this server calls the actions the guidance names; None when the registry cannot
    say which names are actions (then the text is served as it is written)."""
    agent = next((s["target"]["agent"] for s in SURFACE["tools"]
                  if s["target"].get("agent") and s["target"].get("action") == "guidance"), None)
    tool_actions, agent_actions = _actions_of("tool", _GUIDED_TOOL), _actions_of("agent", agent or "")
    if not tool_actions:
        return None
    return guidance_view.Names(SURFACE, tool=_GUIDED_TOOL, agent=agent or "",
                               tool_actions=tool_actions, agent_actions=agent_actions)


def _guidance_for_this_server(spec: dict, payload: dict) -> dict:
    """A guidance answer with its text rewritten for this server's tools (guidance_view), and
    without the file it was read from: a caller here cannot open a file of the image."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return payload
    names = _guidance_names()
    data = {k: v for k, v in data.items() if k != "source"}
    if names is not None:
        for key in ("content", "intro"):
            if isinstance(data.get(key), str):
                data[key] = guidance_view.render(data[key], names)
    if isinstance(data.get("content"), str):
        data["content"] = _schema_for_this_server(data["content"])
    return {**payload, "data": data}


def _is_guidance(spec: dict) -> bool:
    return bool(spec["target"].get("agent")) and spec["target"].get("action") == "guidance"


def _refused_config_key(key) -> bool:
    return any(fnmatch.fnmatchcase(str(key), pattern) for pattern in REFUSED_CONFIG_KEYS)


def _invalid(message: str, **extra) -> dict:
    return {"ok": False, "error": {"code": "invalid_argument", "message": message, **extra},
            "hint": "Nothing ran. Correct the argument and call the tool again."}


# What the log says about a refused argument: one fixed sentence per rule, never the value.
_REASON_WORKSPACE = "a workspace_id that is not an id"
_REASON_ID = "an id argument that is not an id"
_REASON_CONFIG_KEY = "a config key this server does not accept"
_REASON_TOPIC = "a guidance topic this server does not serve"
_REASON_FILE = "a value that names a file"
_REASON_NOT_JSON = "a value that is not JSON text where the platform would fetch an address"


def _is_json_text(value) -> bool:
    """True for a value the platform can only read as JSON: an object, as JSON text or
    already parsed. Anything else it may take for an address and fetch. A list is not
    offered: the platform refuses one."""
    if isinstance(value, dict):
        return True
    if not isinstance(value, str):
        return False
    try:
        return isinstance(json.loads(value), dict)
    except ValueError:
        return False


def argument_refusal(spec: dict, arguments) -> dict | None:
    """The answer to a call of a named tool that this server does not run, or None."""
    judged = _judge_arguments(spec, arguments)
    return judged[0] if judged else None


def _judge_arguments(spec: dict, arguments, *, public: bool = True) -> tuple[dict, str] | None:
    """(the answer, the reason for the log) for a call this server does not run, or None.

    Four rules, each read from public_surface.yaml: an argument that takes an id takes nothing
    else, a value the platform could fetch as an address is JSON text, a config holds no key
    the builder writes through unchecked, and the guidance tool serves only the listed topics.
    All four are judged before anything runs."""
    if not isinstance(arguments, dict):
        return None
    for name in sorted(_COMMON_ID_ARGS & arguments.keys()) if public else ():
        value = arguments[name]
        if value in (None, ""):
            continue                       # left out: the default workspace
        if not (isinstance(value, str) and _ID.match(value.strip())):
            return _invalid(f"{name} takes an id, in the form the list tools return it. "
                            f"Leave it out to act in the default workspace."), _REASON_WORKSPACE
    for arg in spec.get("args") or []:
        name = surface.exposed_name(arg)
        if name not in arguments:
            continue
        value = arguments[name]
        if arg["flag"] in ID_ONLY_FLAGS:
            several = arg["flag"] in ID_LIST_FLAGS
            if not isinstance(value, str):
                parts = [None]
            elif several:
                parts = [p.strip() for p in value.split(",")]
            else:
                parts = [value.strip()]
            if not all(isinstance(p, str) and _ID.match(p) for p in parts):
                return _invalid(f"{name} takes an id" + (" (several separated by commas)" if several else "")
                                + ", in the form the list tools return it."), _REASON_ID
        rule = JSON_TEXT_VALUES.get(spec["name"])
        if rule and name == rule["arg"]:
            holder = value
            if isinstance(holder, str):
                try:
                    holder = json.loads(holder)
                except ValueError:
                    holder = None      # not JSON: the tool says so in its own words
            if isinstance(holder, dict) and rule["key"] in holder                     and not _is_json_text(holder[rule["key"]]):
                return _invalid(f"{name}.{rule['key']} takes the text of one JSON object. "
                                f"This server does not fetch an address."), _REASON_NOT_JSON
        if arg["flag"] == "config":
            config = value
            if isinstance(config, str):
                try:
                    config = json.loads(config)
                except ValueError:
                    config = None      # not JSON: the tool says so in its own words
            refused = sorted(k for k in config if _refused_config_key(k))                 if isinstance(config, dict) else []
            if refused:
                return _invalid(f"{name}: {', '.join(refused)} is not a property of this config. "
                                f"The schema of the config is in procesio_get_guidance."), _REASON_CONFIG_KEY
        if public and _is_guidance(spec) and arg["flag"] == "topic" and GUIDANCE_TOPICS                 and value not in GUIDANCE_TOPICS:
            return {"ok": False, "error": {
                "code": "unknown_topic",
                "message": f"{name}: this server has no topic {value!r}.",
                "topics": list(GUIDANCE_TOPICS)},
                "hint": "Nothing ran. Call the tool again with one of the topics listed."}, _REASON_TOPIC
    return None


_DOUBLED_STOP = re.compile(r"\.(\s*\.)+")
_FLAG = re.compile(r"(?<![\w-])--([a-z][a-z0-9-]*)")
_SENTENCE_END = re.compile(r"(?<=[.;])\s+")
_ALTERNATIVE = re.compile(r"[,\s-]*\s+or\s+(?=\S)")


def _command_names() -> dict:
    """{a command of the tool behind this server: the tool it is here}, for the commands whose
    name holds a hyphen. A one-word command ("request") is also an ordinary word."""
    names = {}
    for spec in SURFACE["tools"]:
        action = spec["target"].get("action") or ""
        if spec["target"].get("tool") and "-" in action:
            names.setdefault(action, spec["name"])
    return names


def _flag_names(spec: dict | None = None) -> dict:
    """{a command-line flag: the argument it is on this server}. The called tool's own
    arguments first: the same flag is a different argument on another tool."""
    names = {}
    for one in ([spec] if spec else []) + list(SURFACE["tools"]):
        for arg in one.get("args") or []:
            names.setdefault(arg["flag"], surface.exposed_name(arg))
    for name, arg in (PUBLIC.get("common_args") or {}).items():
        names.setdefault(arg["flag"], name)
    return names


_COMMANDS = _command_names()
_COMMAND = re.compile(r"(?<![\w-])(" + "|".join(sorted(map(re.escape, _COMMANDS), key=len, reverse=True))
                      + r")(?![\w-])") if _COMMANDS else None
_ALL_FLAGS = _flag_names()


def _commands_for_this_server(text: str, flags: dict) -> str:
    """`text` with each command written as the tool it is here and each flag as the argument
    it is here. A part that still holds a flag afterwards is dropped: first the alternative
    that holds it ("..., or run with --x"), else its whole sentence."""
    if "--" not in text and not (_COMMAND and _COMMAND.search(text)):
        return text
    out = _COMMAND.sub(lambda m: _COMMANDS[m.group(1)], text) if _COMMAND else text
    out = _FLAG.sub(lambda m: flags.get(m.group(1), m.group(0)), out)
    if not _FLAG.search(out):
        return out
    kept = []
    for sentence in _SENTENCE_END.split(out):
        if not _FLAG.search(sentence):
            kept.append(sentence)
            continue
        parts = [p for p in _ALTERNATIVE.split(sentence) if not _FLAG.search(p)]
        if parts:
            rest = " or ".join(parts).rstrip(" ,:")
            kept.append(rest if rest.endswith((".", ";")) else rest + ".")
    # Nothing left would be an answer with no wording at all: keep the text, without the flags.
    return " ".join(kept) or " ".join(_FLAG.sub("", out).split())


def _text_for_this_server(text: str, flags: dict | None = None) -> str:
    """One piece of the server's own wording without the pointers a caller here cannot follow."""
    out = text
    for pattern in ANSWER_REMOVE_TEXT:
        out = pattern.sub("", out)
    out = _commands_for_this_server(out, _ALL_FLAGS if flags is None else flags)
    return _DOUBLED_STOP.sub(".", out) if out != text else text


def _answer_for_this_server(value, *, wording: bool = False, flags: dict | None = None):
    """An answer as this server gives it (`answers` in public_surface.yaml): the omitted
    fields gone, and the pointers and command names cut from the fields that hold the
    server's own wording. `wording` is true below such a field. Every other string is
    returned untouched. `flags` is _flag_names of the called tool."""
    if isinstance(value, dict):
        return {k: _answer_for_this_server(v, wording=wording or k in ANSWER_TEXT_KEYS, flags=flags)
                for k, v in value.items() if k not in ANSWER_OMIT_KEYS}
    if isinstance(value, list):
        return [_answer_for_this_server(v, wording=wording, flags=flags) for v in value]
    if wording and isinstance(value, str):
        return _text_for_this_server(value, flags)
    return value


# What a signed-in user of the product may still read: the link that opens the object in the
# designer is theirs to follow.
_PLATFORM_KEEPS = frozenset({"designer_url"})


def answer_for_the_platform(value, *, wording: bool = False):
    """An answer as the platform's assistant gets it: the fields written for the people who
    build the tool are gone, and so are the pointers to files and routes inside the server's
    own wording. Command and flag names stay: the assistant also has the generic tools, which
    take them."""
    if isinstance(value, dict):
        return {k: answer_for_the_platform(v, wording=wording or k in ANSWER_TEXT_KEYS)
                for k, v in value.items() if k not in ANSWER_OMIT_KEYS - _PLATFORM_KEEPS}
    if isinstance(value, list):
        return [answer_for_the_platform(v, wording=wording) for v in value]
    if wording and isinstance(value, str):
        for pattern in ANSWER_REMOVE_TEXT:
            value = pattern.sub("", value)
        return value
    return value


def guidance_for_the_platform(payload: dict) -> dict:
    """A guidance answer without the file it was read from, and with a config schema that
    shows only the keys a call may send."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return payload
    data = {k: v for k, v in data.items() if k != "source"}
    if isinstance(data.get("content"), str):
        data["content"] = _schema_for_this_server(data["content"])
    return {**payload, "data": data}


_SCHEMA_BLOCK = re.compile(r"(## The schema\n\n```json\n)(.*?)(\n```)", re.S)


def _schema_for_this_server(text: str) -> str:
    """A config topic's text with the refused keys left out of the schema it shows, so the
    schema a caller reads is the one this server accepts. Any other text is returned as it is."""
    def shown(match: "re.Match") -> str:
        try:
            schema = json.loads(match.group(2))
        except ValueError:
            return match.group(0)
        props = schema.get("properties") if isinstance(schema, dict) else None
        if not isinstance(props, dict):
            return match.group(0)
        gone = [k for k in props if _refused_config_key(k)]
        if not gone:
            return match.group(0)
        for key in gone:
            del props[key]
        if isinstance(schema.get("required"), list):
            schema["required"] = [k for k in schema["required"] if k not in gone]
        return (match.group(1) + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
                + match.group(3))
    return _SCHEMA_BLOCK.sub(shown, text) if REFUSED_CONFIG_KEYS else text


def refused_before_run(spec: dict, arguments, *, public: bool = True) -> tuple[dict, bool] | None:
    """The logged answer to a call of a named tool that is not run, or None: the argument rules
    of _judge_arguments, then a value that names a file. `public` False leaves out the two rules
    that belong to this server alone: the arguments it adds to every tool, and its list of
    guidance topics."""
    target = spec["target"]
    who = target.get("tool") or target.get("agent")
    judged = _judge_arguments(spec, arguments, public=public)
    if judged is not None:
        bridge.log_refusal(judged[0]["error"]["code"], who, target.get("action"), judged[1])
        return judged[0], True
    key = next((k for k, v in arguments.items() if _is_file_reference(v)), None) \
        if isinstance(arguments, dict) else None
    if key is not None:
        bridge.log_refusal("invalid_argument", who, target.get("action"), _REASON_FILE)
        return {"ok": False, "error": {
            "code": "invalid_argument",
            "message": f"{key}: a value starting with @ names a file, and this server reads no "
                       f"files. Pass the value itself (for JSON, the JSON text)."}}, True
    return None


def call_tool(name: str, arguments: dict | None) -> tuple[dict, bool]:
    """Dispatch one `tools/call`: a named tool, a generic one, or neither."""
    spec = _BY_NAME.get(name)
    if spec is not None:
        target = spec["target"]
        refused = refused_before_run(spec, arguments)
        if refused is not None:
            return refused
        payload, is_error = platform_server.call_declared(spec, arguments, declaration=SURFACE,
                                                          max_bytes=MAX_RESPONSE_BYTES)
        if is_error:
            payload = _explain_workspace_refusal(spec, arguments, payload)
        elif _is_guidance(spec):
            payload = _guidance_for_this_server(spec, payload)
        if isinstance(payload, dict) and not _is_guidance(spec):
            payload = _answer_for_this_server(payload, flags=_flag_names(spec))
        return payload, is_error
    return call_generic(name, arguments)


def handle(req: dict, *, modern: bool = False) -> dict | None:
    """Dispatch one JSON-RPC request; None for a notification. The HTTP transport serves the
    legacy protocol era only, hence modern=False."""
    return protocol.handle(req, tools=TOOLS, call_tool=call_tool,
                           server_info=SERVER_INFO, modern=modern, instructions=INSTRUCTIONS)
