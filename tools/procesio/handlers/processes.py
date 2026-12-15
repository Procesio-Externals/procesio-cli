"""Curated process + instance actions (the heart of PROCESIO automation).

Paths are the exact Web-API v1.19 routes (tag ProcessTemplate/ProcessInstance):
  list      GET    /api/Projects
  get       GET    /api/Projects/{id}
  payload   GET    /api/Projects/{id}/payload
  run       POST   /api/Projects/{id}/run
  instances GET    /api/Projects/{id}/instances   (live runs)
  history   GET    /api/Projects/{id}/history     (finished runs, by time window)
  status    GET    /api/Projects/instances/{id}/status
  output    GET    /api/Projects/instances/{id}/output
  stop      POST   /api/Projects/instances/{id}/stop
"""
from __future__ import annotations

import argparse
import re

from tools._lib import fileroot
from tools._lib.io import log
from tools.procesio import processread, reliability
from tools.procesio.actiondef import ActionDef
from tools.procesio.client import VARIABLES_ONLY, parse_json_arg
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.handlers.common import add_paging_args, add_profile_arg, upload_retrying_lock


# -- list / get -------------------------------------------------------------

def _list_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    add_paging_args(p)
    p.add_argument("--search", help="filter by process name (searchName)")


def list_processes(client, args) -> dict:
    q = {"pageNumber": args.page, "pageItemCount": args.page_size,
         "searchName": args.search}
    return {"result": client.get("/api/Projects", q)}


def _id_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id")


def _get_process_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id")
    p.add_argument("--compact", action="store_true",
                   help="a structural summary (nodes, edges, variables) instead of the "
                        "full flow DTO - the full DTO can be tens of KB and bloats a "
                        "small context; use the default for editing/validation")
    p.add_argument("--version", help=processread.VERSION_HELP)


def _ci(d, *keys):
    if not isinstance(d, dict):
        return None
    low = {k.lower(): k for k in d}
    for k in keys:
        if k.lower() in low:
            return d[low[k.lower()]]
    return None


def get_process(client, args) -> dict:
    asked = getattr(args, "version", None)
    res = processread.read(client, args.id, asked)
    about = processread.about(res, asked)          # only when a version is active
    beside = {"versions": about} if about else {}
    if not getattr(args, "compact", False):
        return {**beside, "result": res}
    flow = _ci(res, "flow") if isinstance(res, dict) and _ci(res, "flow") else res
    actions = _ci(flow, "actions") or []
    nodes = [{"name": _ci(a, "actionName") or _ci(a, "actionTemplateName"),
              "template": _ci(a, "actionTemplateName")}
             for a in actions if isinstance(a, dict)]
    variables = [_ci(v, "name") for v in (_ci(flow, "variables") or [])
                 if isinstance(v, dict)]
    ports = _ci(flow, "ports") or _ci(flow, "connections") or []
    return {**beside, "result": {
        "id": _ci(flow, "id"), "title": _ci(flow, "title") or _ci(flow, "name"),
        "isValid": _ci(flow, "isValid"),
        "node_count": len(nodes), "nodes": nodes,
        "edge_count": len(ports) if isinstance(ports, list) else None,
        "variables": variables,
    }}


def get_process_payload(client, args) -> dict:
    """The input-variable shape expected by run-process for this process."""
    return {"result": client.get(f"/api/Projects/{args.id}/payload")}


# -- run --------------------------------------------------------------------

_RUN_VERSION_HELP = ("which definition to run: `draft` (to check an edit before it is put in use), a "
                     "saved version by number, name or id, or `active` (default: what every caller "
                     "runs, which is the draft while no version is active)")


def _run_target(client, args) -> dict | None:
    """The definition a run was asked for, as `{"id", "shown"}`, or None for the one callers run.
    The platform takes the process id itself as the version id of the draft."""
    ref = (getattr(args, "version", None) or processread.ACTIVE).strip()
    if ref.lower() == processread.ACTIVE:
        return None
    if ref.lower() == processread.DRAFT:
        return {"id": args.id, "shown": processread.DRAFT}
    found = processread.find_version(client, args.id, ref)
    return {"id": found["id"], "shown": {"number": found.get("number"), "name": found.get("name")}}


def _version_that_ran(client, process_id: str) -> dict | None:
    """After a plain run: the active version, when there is one. Said because an edit changes the
    draft, so a run right after it answers from a definition that does not have the edit. It is
    information beside the run's answer, so a failed look-up says nothing."""
    try:
        return processread.active_of(processread.read_as_caller(client, process_id, VARIABLES_ONLY))
    except Exception:  # noqa: BLE001 - the run already happened; its answer must not be lost
        return None


def _run_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id to run")
    p.add_argument("--payload", help="input variables as a JSON object")
    p.add_argument("--connection-id", dest="connection_id",
                   help="connectionid value (default null)")
    p.add_argument("--synchronous", action="store_true",
                   help="wait for the run to end and return its status and output variables "
                        "(runSynchronous=true). Without it the call only STARTS the run and "
                        "returns its instanceId")
    p.add_argument("--timeout", type=int, help="secondsTimeOut for synchronous runs")
    p.add_argument("--version", help=_RUN_VERSION_HELP)
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="show the request that WOULD be sent; do not run")


def _run_next_hint(process_id: str, result, synchronous: bool) -> "str | None":
    """The step after run-process, whenever its answer is not yet the run's outcome.

    An asynchronous run answers `{instanceId}` and nothing else, which reads as "done, no
    output" to a caller who did not know the call only started the run. A synchronous run
    whose wait ran out answers a non-terminal status. Both need the same next step.
    """
    res = result if isinstance(result, dict) else {}
    iid = res.get("instanceId") or res.get("instanceID") or res.get("id") or "<instanceId>"
    poll = f"get-instance-status --id {iid} --flow-template-id {process_id}"
    if not synchronous:
        return ("The run was started, not finished: this answer carries only its instance id. "
                f"Read the outcome with {poll} until status is 50 (finished), 40 (finished "
                "with errors) or 6 (stopped), or run with --synchronous --timeout <seconds> to "
                "wait and get the output variables in one call.")
    status = res.get("status")
    if status is not None and status not in _TERMINAL_STATUSES:
        return (f"The wait ended before the run did (status {status}). Read the outcome "
                f"later with {poll}.")
    return None


def run_process(client, args) -> dict:
    payload = parse_json_arg(args.payload, "payload") or {}
    body = {"payload": payload, "connectionid": args.connection_id}
    query = {"runSynchronous": "true" if args.synchronous else None,
             "secondsTimeOut": args.timeout}
    query = {k: v for k, v in query.items() if v is not None}
    target = _run_target(client, args)
    if args.dry_run:
        if target:
            return {"dry_run": True, "version": target["shown"], "method": "POST",
                    "path": f"/api/Projects/{args.id}/instances/publish/{target['id']}", "query": query,
                    "body": payload, "then": "POST /api/Projects/instances/{instanceId}/launch"}
        return {"dry_run": True, "method": "POST",
                "path": f"/api/Projects/{args.id}/run", "query": query, "body": body}
    # An execution is EXEMPT from the client's total wall-clock deadline: a
    # synchronous run of a many-action process legitimately takes minutes, and
    # aborting it client-side does NOT stop the server run (it keeps executing and
    # writing its side effects). Instead give the socket a per-read timeout matched
    # to the requested --timeout (+buffer), or no read timeout at all when a
    # synchronous run has no --timeout (wait for it). See PROCESIO-API-NOTES.md.
    read_timeout = reliability.READ_TIMEOUT
    if args.synchronous:
        read_timeout = (args.timeout + 30) if args.timeout else None
    if target:
        # `/run` always starts what callers start, so a chosen definition goes the two-step way:
        # publish that version, then launch the instance. The answer has the same shape.
        published = client.post(f"/api/Projects/{args.id}/instances/publish/{target['id']}", payload)
        instance_id = _instance_id_from_publish(published)
        result = client.post(f"/api/Projects/instances/{instance_id}/launch",
                             {"flowTemplateId": args.id, "connectionId": args.connection_id}, query,
                             deadline=None, read_timeout=read_timeout)
        if not isinstance(result, dict) or not result.get("instanceId"):
            result = {"instanceId": instance_id}
        out = {"version": target["shown"], "result": result}
    else:
        result = client.post(f"/api/Projects/{args.id}/run", body, query,
                             deadline=None, read_timeout=read_timeout)
        ran = _version_that_ran(client, args.id)
        out = {"version": {"number": ran["number"], "name": ran["name"],
                           "note": "the active version. The draft may differ: run it with "
                                   "--version draft"}} if ran else {}
        out["result"] = result
    # `next` sits BESIDE `result`, never in it: callers read result.instanceId as is.
    hint = _run_next_hint(args.id, result, args.synchronous)
    if hint:
        out["next"] = hint
    return out


# -- run with FILE inputs ---------------------------------------------------
#
# The one-call /run endpoint cannot carry file bytes: its body is JSON, and a File
# process variable expects a materialised file behind a fileId. So a run with a file
# input is a four-step sequence against three endpoints (verified live 2026-07-03,
# and again 10/08/2026):
#
#   publish  POST /api/Projects/{id}/instances/publish   file var = METADATA only,
#                                                        carrying a client-made GUID
#   upload   POST /api/File/upload/flow                  bytes in multipart 'package',
#                                                        ids in HEADERS (variableNAME)
#   launch   POST /api/Projects/instances/{iid}/launch
#   poll     GET  /api/Projects/instances/{iid}/status -> /output
#
# Publishing WITHOUT launching leaves a zombie instance in "starting", so the launch
# leg is not optional once publish has run.

_STATUS_LABELS = {1: "starting", 5: "inactive", 6: "stopped_by_user",
                  15: "initializing", 30: "running",
                  40: "finished_with_errors", 50: "finished"}
_TERMINAL_STATUSES = {6, 40, 50}


def _parse_file_bindings(raw: "list[str] | None") -> "dict[str, str]":
    """`--file VARNAME=PATH` (repeatable) -> {variable name: local path}."""
    out: "dict[str, str]" = {}
    for item in raw or []:
        name, sep, path = (item or "").partition("=")
        if not sep or not name.strip() or not path.strip():
            raise UsageError(f"--file expects VARNAME=PATH, got {item!r}")
        out[name.strip()] = path.strip()
    return out


def _instance_id_from_publish(published) -> str:
    """The publish response carries the new instance id at the TOP level as `id`;
    older shapes nested it under `flows`. Try both before giving up."""
    if isinstance(published, dict):
        for key in ("id", "instanceId", "instanceID"):
            if published.get(key):
                return str(published[key])
        flows = published.get("flows")
        if isinstance(flows, list) and flows and isinstance(flows[0], dict):
            for key in ("id", "instanceId"):
                if flows[0].get(key):
                    return str(flows[0][key])
    raise ProcesioAPIError(0, "could not find the instance id in the publish response",
                           {"response": published})


def _run_with_files_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id to run")
    p.add_argument("--file", type=fileroot.keyed_arg, action="append", metavar="VARNAME=PATH",
                   help="bind a local file to a File input variable; repeatable")
    p.add_argument("--payload", help="the NON-file input variables as a JSON object")
    p.add_argument("--timeout", type=int, default=300,
                   help="seconds to wait for a terminal status (default 300)")
    p.add_argument("--poll-interval", dest="poll_interval", type=float, default=3.0,
                   help="seconds between status polls (default 3)")
    p.add_argument("--no-wait", dest="no_wait", action="store_true",
                   help="launch and return the instance id without polling")
    p.add_argument("--version", help=_RUN_VERSION_HELP)


def run_process_with_files(client, args) -> dict:
    """Run a process that takes one or more File input variables."""
    import mimetypes
    import os
    import time
    import uuid

    bindings = _parse_file_bindings(args.file)
    if not bindings:
        raise UsageError("run-process-with-file needs at least one --file VARNAME=PATH "
                         "(a run with no file input is just run-process)")

    payload = parse_json_arg(args.payload, "payload") or {}
    staged = []
    for var_name, path in bindings.items():
        if not os.path.isfile(path):
            raise UsageError(f"--file {var_name}: no such file: {path}")
        name = os.path.basename(path)
        size = os.path.getsize(path)
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        file_id = str(uuid.uuid4())
        # The publish payload carries METADATA ONLY; the bytes follow in step 2.
        payload[var_name] = {"path": "", "size": size, "mimeType": mime,
                             "name": name, "id": file_id, "hash": ""}
        staged.append({"var": var_name, "path": path, "name": name,
                       "size": size, "mime": mime, "file_id": file_id})

    target = _run_target(client, args)
    published = client.post(f"/api/Projects/{args.id}/instances/publish"
                            + (f"/{target['id']}" if target else ""), payload)
    instance_id = _instance_id_from_publish(published)
    log(f"published instance {instance_id}")

    for f in staged:
        with open(f["path"], "rb") as fh:
            content = fh.read()
        upload_retrying_lock(
            client, "/api/File/upload/flow",
            files={"package": (f["name"], content, f["mime"])},
            headers={"flowInstanceId": instance_id, "flowTemplateId": args.id,
                     "variableName": f["var"], "fileId": f["file_id"]}, log=log)
        log(f"uploaded {f['name']} ({f['size']} bytes) -> {f['var']}")

    client.post(f"/api/Projects/instances/{instance_id}/launch",
                {"flowTemplateId": args.id, "connectionId": None})
    log("launched")

    result = {"instance_id": instance_id,
              "files": [{"variable": f["var"], "name": f["name"], "size": f["size"]}
                        for f in staged]}
    if args.no_wait:
        return {"result": {**result, "status": None, "status_label": "launched"}}

    deadline = time.monotonic() + args.timeout
    status_val = None
    while True:
        # The poll reads `status` only. Every flag below defaults to true server-side, and
        # `addExtras` alone costs several backend look-ups per call (starter, webhook,
        # schedule, form names, resource usage), so each poll asks for none of it. The
        # final read below is /output, which is unaffected.
        st = client.get(f"/api/Projects/instances/{instance_id}/status",
                        {"flowTemplateId": args.id, "getActions": "false",
                         "getVariables": "false", "getInternalVariables": "false",
                         "addExtras": "false"})
        inst = st.get("instance") if isinstance(st, dict) else None
        status_val = (inst or st or {}).get("status")
        if status_val in _TERMINAL_STATUSES:
            break
        if time.monotonic() > deadline:
            raise ProcesioAPIError(
                0, f"instance {instance_id} did not reach a terminal status within "
                   f"{args.timeout}s; read it later with get-instance-output",
                {"instance_id": instance_id, "last_status": status_val})
        time.sleep(args.poll_interval)

    output = client.get(f"/api/Projects/instances/{instance_id}/output",
                        {"flowTemplateId": args.id})
    inst = output.get("instance") if isinstance(output, dict) else None
    return {"result": {**result,
                       "status": status_val,
                       "status_label": _STATUS_LABELS.get(status_val, str(status_val)),
                       "variable": (inst or {}).get("variable"),
                       "error": (inst or {}).get("error"),
                       "output": output}}


# -- instances --------------------------------------------------------------
#
# A process's runs live in two tiers, and a run moves from the first to the second on
# its own, within minutes of finishing:
#
#   live     GET /api/Projects/{id}/instances   runs still in the runtime store. No date
#                                               filter; `filterStatus` filters server-side.
#   history  GET /api/Projects/{id}/history     finished runs, inside one time window
#                                               (`filter`, a ProcessTimeSpanFilterType
#                                               calendar bucket). No status filter.
#
# Reading only `/instances` answers `totalItemCount: 0` for a process that ran many times,
# and the reader concludes it never ran. So list-instances reads BOTH tiers by default and
# merges them newest first; --live-only keeps the single-tier read.
#
# Order matters: the live tier is read FIRST. A move writes the history row before it
# deletes the live one, so a run that moves while this reads is seen twice (and merged
# into one row), never zero times. Reading history first could miss it.
# See PROCESIO-INSTANCE-HISTORY-NOTES.md.

_HISTORY_WINDOWS = {
    "last-hour": 1, "last-24-hours": 2, "last-3-days": 3, "last-7-days": 4,
    "last-30-days": 5, "this-month": 6, "this-quarter": 7, "this-year": 8,
    "last-month": 9, "last-quarter": 10, "last-3-months": 11, "last-6-months": 12,
    "last-year": 13,
}
_HISTORY_WINDOW_BY_NUMBER = {v: k for k, v in _HISTORY_WINDOWS.items()}
_CERTAIN_MONTH = 14
# `auto` reads this calendar year, then the previous one. The two buckets are disjoint and
# ordered (every row of the first is newer than every row of the second), so reading them
# in turn yields one list, newest first, reaching 12 to 24 months back. Not the endpoint's
# own default `last-30-days` (it misses anything older), and not `last-3-months` /
# `last-6-months`: measured, they leave out the CURRENT month and answer zero for a run
# made yesterday.
_AUTO_WINDOWS = ("this-year", "last-year")
_INSTANCE_PAGE_SIZE = 10
_MAX_TIER_PAGES = 50          # a deep --page costs one call per page per tier; cap it
_STATUS_SCAN_PAGE_SIZE = 100  # history has no status filter: scan it in larger pages

_FLOW_STATUS_NAMES = {
    "status_none": 1, "inactive": 5, "status_stop_by_user": 6, "status_initializing": 15,
    "status_dispatched_actions": 20, "status_running": 30, "status_running_with_errors": 40,
    "break_point": 45, "status_finish": 50, "status_temporary_waiting": 60,
    **{label: code for code, label in _STATUS_LABELS.items()},
    "stopped": 6,
}

# Fields a run (an instance, or a row of a run list) carries under the PROCESS's names but
# the platform does not fill for a run: `isValid` reads false and `description` null even
# on a process that validates and is documented (measured 2026-11). Left in, they read as
# facts about the process. Each is dropped only while it holds that unfilled value, so a
# platform release that starts filling one shows it again.
_UNFILLED_RUN_FIELDS = {
    "isValid": ((False, None),
                "not the process's validity: the platform does not fill it on a run (it reads "
                "false even for a process that validates). Check the process with "
                "process-validate, or isValid on get-process."),
    "description": ((None, ""),
                    "not the process's description: the platform does not copy it onto a run "
                    "(it reads null even for a documented process). Read it with get-process "
                    "or process-docs."),
}


def _drop_unfilled(row, omitted: dict, prefix: str) -> None:
    """Remove the unfilled process-named fields from one run object, noting each in `omitted`."""
    if not isinstance(row, dict):
        return
    for key, (unfilled, why) in _UNFILLED_RUN_FIELDS.items():
        if key in row and row[key] in unfilled:
            del row[key]
            omitted[f"{prefix}{key}"] = why


def _parse_statuses(raw) -> "list[int] | None":
    """`--status` -> FlowStatus numbers. Accepts numbers, FlowStatus names and the labels
    run-process-with-file prints, comma-separated for several."""
    if raw is None or not str(raw).strip():
        return None
    out: "list[int]" = []
    for part in str(raw).split(","):
        token = part.strip()
        if not token:
            continue
        if token.isdigit():
            out.append(int(token))
            continue
        code = _FLOW_STATUS_NAMES.get(token.lower().replace("-", "_").replace(" ", "_"))
        if code is None:
            raise UsageError(
                f"--status: unknown status {token!r}. Use a FlowStatus number or name: 50 "
                "finished, 40 finished with errors, 6 stopped, 30 running, 1 starting")
        out.append(code)
    return out or None


def _history_windows(args) -> "list[dict]":
    """The history buckets to read, in order, each as {window, filter, query}."""
    month = getattr(args, "history_month", None)
    window = getattr(args, "history_window", None)
    if month:
        if window:
            raise UsageError("--history-month and --history-window are alternatives; give one")
        m = re.fullmatch(r"(\d{4})-(\d{2})", month.strip())
        if not m or not 1 <= int(m.group(2)) <= 12:
            raise UsageError(f"--history-month expects YYYY-MM, got {month!r}")
        return [{"window": f"month {m.group(1)}-{m.group(2)}", "filter": _CERTAIN_MONTH,
                 "query": {"filter": _CERTAIN_MONTH,
                           "monthFilter": f"{m.group(1)}-{m.group(2)}-01T00:00:00Z"}}]
    raw = (window or "auto").strip().lower().replace("_", "-")
    if raw == "auto":
        names = _AUTO_WINDOWS
    elif raw.isdigit() and int(raw) in _HISTORY_WINDOW_BY_NUMBER:
        names = (_HISTORY_WINDOW_BY_NUMBER[int(raw)],)
    elif raw in _HISTORY_WINDOWS:
        names = (raw,)
    else:
        raise UsageError(
            f"--history-window: unknown window {window!r}. Use auto or one of "
            + ", ".join(f"{n} ({c})" for n, c in _HISTORY_WINDOWS.items()))
    return [{"window": n, "filter": _HISTORY_WINDOWS[n], "query": {"filter": _HISTORY_WINDOWS[n]}}
            for n in names]


def _envelope(body) -> dict:
    """The paged list envelope {totalItemCount, pageNumber, pageItemCount, pageItems}."""
    if isinstance(body, dict) and "pageItems" not in body and isinstance(body.get("result"), dict):
        return body["result"]
    return body if isinstance(body, dict) else {}


def _read_tier(client, path: str, query: dict, need: int, size: int, keep=None) -> dict:
    """The first `need` rows (that pass `keep`) of one paged run list, newest first.

    Stops at the last page the total implies, because a page number past the end is not
    answered with an empty page: the server serves the LAST page again.
    """
    rows: list = []
    total = scanned = 0
    page = 1
    exhausted = False
    while True:
        env = _envelope(client.get(path, {**query, "pageNumber": page, "pageItemCount": size}))
        total = int(env.get("totalItemCount") or 0)
        items = [i for i in (env.get("pageItems") or []) if isinstance(i, dict)]
        if page == 1 and 0 < len(items) < size and total > len(items):
            size = len(items)   # the server capped the page size: page on with ITS size
        scanned += len(items)
        rows.extend(i for i in items if keep is None or keep(i))
        exhausted = not items or page >= -(-total // size)
        if exhausted or len(rows) >= need or page >= _MAX_TIER_PAGES:
            break
        page += 1
    return {"rows": rows[:need], "matched": len(rows), "total": total, "scanned": scanned,
            "exhausted": exhausted, "capped": not exhausted and len(rows) < need}


_TIMESTAMP = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$")


def _created_key(row) -> float:
    """Sort key: when the run started, as UTC seconds.

    The tiers write the time differently: live `2026-01-02T03:04:05.1234567Z` (7-digit
    fraction, Z), history `2026-01-02T03:04:05` (rounded to the second, no zone, also UTC).
    Compared as text they order wrongly inside a second, and fromisoformat refuses a 7-digit
    fraction before Python 3.11, so both are parsed here.
    """
    from datetime import datetime, timezone
    for key in ("createdOn", "updatedOn"):
        m = _TIMESTAMP.match(str(row.get(key) or "").strip())
        if not m:
            continue
        y, mo, d, h, mi, s, frac, zone = m.groups()
        secs = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s),
                        tzinfo=timezone.utc).timestamp() + (float("0." + frac) if frac else 0.0)
        if zone and zone != "Z":
            sign = 1 if zone[0] == "+" else -1
            hh, mm = int(zone[1:3]), int(zone[-2:])
            secs -= sign * (hh * 3600 + mm * 60)
        return secs
    return float("-inf")


def _instances_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id")
    p.add_argument("--page", type=int, help="page number (1-based, default 1)")
    p.add_argument("--page-size", dest="page_size", type=int,
                   help=f"runs per page (default {_INSTANCE_PAGE_SIZE})")
    p.add_argument("--status", dest="filter_status",
                   help="only runs in this status: a FlowStatus number or name, comma-separated "
                        "for several (50 finished, 40 finished with errors, 6 stopped, "
                        "30 running). The live tier filters server-side; history rows are "
                        "filtered here, so the history count is exact only once scanned to "
                        "the end")
    p.add_argument("--live-only", dest="live_only", action="store_true",
                   help="read only the live tier (GET /instances), the single-tier read this "
                        "action did before it merged history. Finished runs leave that tier "
                        "within minutes, so an empty answer does NOT mean the process never ran")
    p.add_argument("--history-window", dest="history_window",
                   help="which finished runs to merge in: auto (default: this calendar year, "
                        "then the previous one) or one ProcessTimeSpanFilterType bucket by name "
                        "or number: last-hour (1), last-24-hours (2), last-3-days (3), "
                        "last-7-days (4), last-30-days (5), this-month (6), this-quarter (7), "
                        "this-year (8), last-month (9), last-quarter (10), last-3-months (11), "
                        "last-6-months (12), last-year (13). Buckets are calendar periods: "
                        "last-year is the previous calendar year, and last-3-months / "
                        "last-6-months leave out the current month")
    p.add_argument("--history-month", dest="history_month",
                   help="merge in the finished runs of one calendar month instead (YYYY-MM; "
                        "CertainMonth=14), e.g. for runs older than the previous year")


def _list_live_only(client, args, statuses) -> dict:
    if getattr(args, "history_window", None) or getattr(args, "history_month", None):
        raise UsageError("--live-only reads no history: drop --history-window / --history-month")
    q = {"pageNumber": args.page, "pageItemCount": args.page_size, "filterStatus": statuses}
    body = client.get(f"/api/Projects/{args.id}/instances", q)
    env = _envelope(body)
    omitted: dict = {}
    for row in env.get("pageItems") or []:
        if isinstance(row, dict):
            row["source"] = "live"
            _drop_unfilled(row, omitted, "pageItems[].")
    out = {"result": body}
    if omitted:
        out["omitted_fields"] = omitted
    if env and not env.get("totalItemCount"):
        out["next"] = ("Live tier only, and it is empty. Finished runs leave it within minutes: "
                       "run list-instances without --live-only to include them.")
    return out


def list_instances(client, args) -> dict:
    """A process's runs, live and finished, newest first, one paged envelope."""
    statuses = _parse_statuses(args.filter_status)
    if args.live_only:
        return _list_live_only(client, args, statuses)

    windows = _history_windows(args)
    page = 1 if args.page is None else args.page
    size = _INSTANCE_PAGE_SIZE if args.page_size is None else args.page_size
    if page < 1 or size < 1:
        raise UsageError("--page and --page-size must be 1 or more")
    if page > _MAX_TIER_PAGES:
        raise UsageError(f"--page {page} is deeper than the {_MAX_TIER_PAGES} pages read per "
                         "tier: raise --page-size, or narrow with --history-window / "
                         "--history-month")
    need = page * size          # the merged top `need` needs at most `need` rows of each tier
    keep = (lambda row: row.get("status") in statuses) if statuses else None

    # 1. live tier FIRST (see the section comment): server-side status filter, exact total.
    live = _read_tier(client, f"/api/Projects/{args.id}/instances",
                      {"filterStatus": statuses}, need, size)

    # 2. history, bucket by bucket, newest bucket first.
    hist_path = f"/api/Projects/{args.id}/history"
    hist_rows: list = []
    windows_out: list = []
    exact = True
    capped = live["capped"]
    for w in windows:
        remaining = need - len(hist_rows)
        if remaining <= 0:
            # Its rows are not needed, its size is (for the total): one 1-row read.
            size_only = _read_tier(client, hist_path, w["query"], 1, 1)["total"]
            if keep is not None and size_only:
                size_only, exact = None, False   # matching count needs a full scan
            windows_out.append({"window": w["window"], "filter": w["filter"],
                                "totalItemCount": size_only, "rowsRead": 0})
            continue
        scan = size if keep is None else max(size, _STATUS_SCAN_PAGE_SIZE)
        tier = _read_tier(client, hist_path, w["query"], remaining, scan, keep)
        hist_rows.extend(tier["rows"])
        capped = capped or tier["capped"]
        if keep is None:
            count = tier["total"]
        elif tier["exhausted"]:
            count = tier["matched"]
        else:
            count, exact = None, False
        entry = {"window": w["window"], "filter": w["filter"],
                 "totalItemCount": count, "rowsRead": len(tier["rows"])}
        if count is None:
            entry["matchedAtLeast"] = tier["matched"]
        windows_out.append(entry)

    # 3. merge: one row per run id, newest first; a run seen in both tiers is mid-move.
    merged: dict = {}
    in_both = 0
    for row in live["rows"]:
        merged[row.get("id") or id(row)] = {**row, "source": "live"}
    for row in hist_rows:
        key = row.get("id") or id(row)
        if key in merged:
            in_both += 1
            merged[key] = {**row, "source": "both"}
        else:
            merged[key] = {**row, "source": "history"}
    ordered = sorted(merged.values(), key=_created_key, reverse=True)

    known = sum(w["totalItemCount"] if w["totalItemCount"] is not None
                else w.get("matchedAtLeast", 0) for w in windows_out)
    total = live["total"] + known - in_both
    page_rows = ordered[(page - 1) * size:page * size]
    omitted: dict = {}
    for row in page_rows:
        _drop_unfilled(row, omitted, "pageItems[].")

    window_names = ", ".join(w["window"] for w in windows_out)
    basis = (f"live runs ({live['total']}) + finished runs in the history window(s) read "
             f"({window_names}: {known}) - runs found in both tiers on the pages read "
             f"({in_both}). A run moving from live to history while this ran is listed once; "
             "outside the pages read it can be counted in both tiers for a few minutes.")
    if not exact:
        basis += (" History has no status filter, so its matching runs were counted only as "
                  "far as they were scanned: the total is a LOWER bound.")
    result = {
        "totalItemCount": total,
        "pageNumber": page,
        "pageItemCount": len(page_rows),
        "pageItems": page_rows,
        "pageSize": size,
        "pageCount": -(-total // size),
        "totalItemCountExact": exact,
        "totalItemCountBasis": basis,
        "sources": {"live": {"totalItemCount": live["total"], "rowsRead": len(live["rows"])},
                    "history": {"windows": windows_out}},
    }
    out = {"result": result}
    if omitted:
        out["omitted_fields"] = omitted
    if total == 0:
        out["next"] = (f"No run in the live tier or in history ({window_names}). For older "
                       "runs read one month at a time with --history-month YYYY-MM.")
    elif not page_rows:
        out["next"] = f"Page {page} is past the last page ({result['pageCount']})."
    if capped:
        out["warning"] = (f"A tier was read only to its {_MAX_TIER_PAGES}-page cap, so this "
                          "page can be missing runs. Narrow it with --history-window / "
                          "--history-month or a larger --page-size.")
    return out


def _add_flow_template_arg(p: argparse.ArgumentParser) -> None:
    # Required although the API spec marks it optional: see autogen.REQUIRED_QUERY.
    p.add_argument("--flow-template-id", dest="flow_template_id", required=True,
                   help="flowTemplateId, the id of the process this instance belongs to "
                        "(the call fails without it)")


def _instance_status_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="instance id")
    _add_flow_template_arg(p)
    p.add_argument("--variables", action="store_true",
                   help="include variables (getVariables=true)")
    p.add_argument("--actions", action="store_true",
                   help="include actions (getActions=true)")


def get_instance_status(client, args) -> dict:
    q = {"flowTemplateId": args.flow_template_id,
         "getVariables": "true" if args.variables else None,
         "getActions": "true" if args.actions else None}
    body = client.get(f"/api/Projects/instances/{args.id}/status", q)
    omitted: dict = {}
    if isinstance(body, dict):
        inst = body.get("instance") if isinstance(body.get("instance"), dict) else None
        if inst is not None:
            _drop_unfilled(inst, omitted, "instance.")
    out = {"result": body}
    if omitted:
        out["omitted_fields"] = omitted
    return out


def _instance_id_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="instance id")
    _add_flow_template_arg(p)


def get_instance_output(client, args) -> dict:
    q = {"flowTemplateId": args.flow_template_id}
    return {"result": client.get(f"/api/Projects/instances/{args.id}/output", q)}


def stop_instance(client, args) -> dict:
    q = {"flowTemplateId": args.flow_template_id}
    try:
        return {"result": client.post(f"/api/Projects/instances/{args.id}/stop", None, q)}
    except ProcesioAPIError as e:
        # Measured: a process id that is not this instance's gets this same bare 400, which
        # reads as a fault of the run. A run that has already ended answers success.
        if e.status == 400 and "Stopping process failed" in str(e.details):
            raise ProcesioAPIError(
                400, "Stopping process failed. PROCESIO also answers this when "
                     "--flow-template-id is not the process this instance belongs to, "
                     "so check that id first.", e.details) from e
        raise


# -- put-projects (curated: empty-body echo hardening) ----------------------

_EMPTY_PUT_WARNING = (
    "PUT /api/Projects returned a SUCCESS status with an EMPTY body. An empty-body "
    "success has been observed to LIE: the response looked fine while the change did "
    "NOT land server-side (see PROCESIO-API-NOTES.md 'Empirical reliability profile', "
    "O4). Do NOT trust this echo — verify behaviourally: run the process "
    "(run-process) and observe the effect, or re-read the definition and compare."
)


def _put_projects_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--body", help="request body as JSON (object or array)")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="compose and return the request without sending it")


def _is_empty_echo(parsed) -> bool:
    """The PROCESIO empty-body shape: no JSON body -> _parse_body returns
    {"raw_text": ""}; also treat {} / None as empty."""
    if parsed is None or parsed == {}:
        return True
    if isinstance(parsed, dict) and set(parsed) <= {"raw_text"}:
        return not parsed.get("raw_text")
    return False


def put_projects(client, args) -> dict:
    """Curated PUT /api/Projects: same passthrough as the generated action, but it
    reports the HTTP status/elapsed/body-length and WARNS when the body is empty,
    because an empty-body success can silently fail to persist (O4). Shadows the
    autogenerated put-projects (curated names win in main.collect_actions)."""
    body = parse_json_arg(args.body, "body")
    # A raw PUT bypasses every documentation rule the writers enforce. It is not refused (it is
    # the last-resort tool), but what it sends is read back as documentation, gaps included.
    from tools.procesio.flowmodel import docs
    try:
        documentation = docs.read(body) if isinstance(body, dict) and (
            body.get("actions") or body.get("Actions")) else None
    except Exception:  # noqa: BLE001 - an odd body must not stop the PUT it describes
        documentation = None
    doc_out = ({"documented": documentation["documented"], "findings": documentation["findings"],
                "note": "raw PUT: no documentation rule was enforced; prefer process-edit or a "
                        "node-* writer with --doc"} if documentation else None)
    if args.dry_run:
        out = {"dry_run": True, "method": "PUT", "path": "/api/Projects", "body": body}
        if doc_out:
            out["documentation"] = doc_out
        return out
    result = client.put("/api/Projects", body)
    meta = client.last_meta or {}
    out = {
        "result": result,
        "http": {"status": meta.get("status"),
                 "elapsed_s": meta.get("elapsed_s"),
                 "body_len": meta.get("body_len")},
    }
    if _is_empty_echo(result) or meta.get("body_len") == 0:
        out["warning"] = _EMPTY_PUT_WARNING
    if doc_out:
        out["documentation"] = doc_out
    return out


ACTIONS = {
    "list-processes": ActionDef(
        func=list_processes, add_args=_list_args, needs_client=True,
        description="List processes (GET /api/Projects).",
    ),
    "get-process": ActionDef(
        func=get_process, add_args=_get_process_args, needs_client=True,
        description="Get one process by id (GET /api/Projects/{id}). Answers the DRAFT, which is what "
                    "an edit changes; --version active reads the version callers run, or a saved one "
                    "by number or name. When a version is active the answer says so under `versions`.",
    ),
    "get-process-payload": ActionDef(
        func=get_process_payload, add_args=_id_args, needs_client=True,
        description="Get a process's input-variable payload shape for run-process.",
    ),
    "run-process": ActionDef(
        func=run_process, add_args=_run_args, needs_client=True,
        description="Run a process (POST /api/Projects/{id}/run). Async by default: returns "
                    "only an instanceId; add --synchronous to wait and get the outputs. Runs what "
                    "every caller runs: the active version, or the draft while none is active. To "
                    "check an edit on a process with an active version use --version draft. "
                    "Supports --dry-run.",
    ),
    "run-process-with-file": ActionDef(
        func=run_process_with_files, add_args=_run_with_files_args, needs_client=True,
        description="Run a process that takes File input variable(s): publish -> upload "
                    "bytes -> launch -> poll -> output. --file VARNAME=PATH (repeatable).",
    ),
    "list-instances": ActionDef(
        func=list_instances, add_args=_instances_args, needs_client=True,
        description="List a process's runs, live AND finished, newest first (GET "
                    "/api/Projects/{id}/instances + /history, rows tagged source); "
                    "--live-only reads live alone.",
    ),
    "get-instance-status": ActionDef(
        func=get_instance_status, add_args=_instance_status_args, needs_client=True,
        description="Get an instance's status/variables (GET /api/Projects/instances/{id}/status). "
                    "Drops isValid/description, which the platform does not fill on a run.",
    ),
    "get-instance-output": ActionDef(
        func=get_instance_output, add_args=_instance_id_args, needs_client=True,
        description="Get an instance's output (GET /api/Projects/instances/{id}/output).",
    ),
    "stop-instance": ActionDef(
        func=stop_instance, add_args=_instance_id_args, needs_client=True,
        description="Stop a running instance (POST /api/Projects/instances/{id}/stop).",
    ),
    "put-projects": ActionDef(
        func=put_projects, add_args=_put_projects_args, needs_client=True,
        description="Update a process (PUT /api/Projects). Reports HTTP status/elapsed "
                    "and WARNS on an empty-body success (which can silently not persist).",
    ),
}
