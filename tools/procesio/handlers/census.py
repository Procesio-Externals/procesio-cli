"""Workspace census inputs: dump every definition, and answer "who calls this process?".

  workspace-dump    every process (GET /api/Projects/{id}) and form (GET /api/FormTemplate/{id}) of
                    the workspace as raw JSON files under --out, plus each schedule's target process.
                    Read-only on the platform. The census (`procesio` agent `audit --dump`) and
                    `process-callers --in` read it offline, and every number they report can be
                    checked against these files (IMPLEMENTATION-PATTERNS/05 O1).
  process-callers   the forms (element + trigger) and processes that start one process, the
                    schedules that target it and its own webhooks. Read-only.

JSON in / JSON out. The pure call graph is tools/procesio/flowmodel/callers.py.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from tools._lib import fileroot
from tools.procesio import processread
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.flowmodel import callers as _c
from tools.procesio.handlers.common import add_profile_arg
from tools.procesio.handlers.process_docs import _list_all

_LIMIT = 1000
# A schedule's stored processInputs can hold authentication material
# (SCHEDULE-INPUT-SECURITY-NOTES.md): the dump keeps only what links it to a process.
_SCHEDULE_KEEP = ("id", "name", "status", "targetProcess", "recurrence")


def _log(msg: str) -> None:
    from tools._lib.io import log
    log(msg)


def _items(r) -> list:
    items = r.get("pageItems") if isinstance(r, dict) and "pageItems" in r else r
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def _schedules(client, title: str | None = None) -> tuple[list[dict], list[dict]]:
    """Every schedule of the workspace with its target process, or only those of the process
    titled `title`. The list row names the process (`processName`) but carries no id; only the
    by-id read has `targetProcess`, so each candidate is read once. Paging stops at the total,
    since a page past the end serves the last page again."""
    rows, errors, page, size = [], [], 1, 50
    while True:
        env = client.get("/api/Schedules", {"pageNumber": page, "pageItemCount": size})
        batch = _items(env)
        rows.extend(batch)
        total = int((env or {}).get("totalItemCount") or 0) if isinstance(env, dict) else 0
        if not batch or page >= -(-total // size):
            break
        page += 1
    out = []
    for row in rows:
        name = row.get("processName")
        if title is not None and name is not None and _c.low(name) != _c.low(title):
            continue
        try:
            full = client.get(f"/api/Schedules/{row.get('id')}")
        except ProcesioAPIError as e:
            errors.append({"schedule": row.get("id"), "error": str(e)})
            continue
        full = full.get("result", full) if isinstance(full, dict) else {}
        out.append({k: full.get(k) for k in _SCHEDULE_KEEP})
    return out, errors


def _write(path: Path, obj) -> None:
    path.write_bytes(json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8"))


def _read_workspace(client, search: str | None, limit: int, forms: bool, schedules: bool,
                    out: Path | None = None) -> dict:
    """Read every process and form (and the schedules), writing raw files under `out` if given."""
    read = {"flows": [], "forms": [], "schedules": [], "errors": [], "files": [],
            "truncated": {"processes": False, "forms": False}}
    if out is not None:
        (out / "processes").mkdir(parents=True, exist_ok=True)
        if forms:
            (out / "forms").mkdir(parents=True, exist_ok=True)
    procs = _list_all(client, search, limit + 1)
    if len(procs) > limit:
        read["truncated"]["processes"] = True
        procs = procs[:limit]
    _log(f"census: {len(procs)} processes to read")
    for i, p in enumerate(procs, 1):
        pid = p.get("id")
        try:
            raw = processread.read_draft(client, pid)
        except ProcesioAPIError as e:
            read["errors"].append({"process": pid, "title": p.get("title"), "error": str(e)})
            continue
        read["flows"].extend(_c.flows_of(raw))
        if out is not None:
            _write(out / "processes" / f"{pid}.json", raw)
            read["files"].append({"kind": "process", "id": pid, "title": p.get("title"),
                                  "file": f"processes/{pid}.json"})
        if i % 20 == 0:
            _log(f"census: {i}/{len(procs)} processes read")
    if forms:
        listed = _items(client.get("/api/FormTemplate/all/basic"))
        if len(listed) > limit:
            read["truncated"]["forms"] = True
            listed = listed[:limit]
        _log(f"census: {len(listed)} forms to read")
        for f in listed:
            fid = f.get("id")
            try:
                raw = client.get(f"/api/FormTemplate/{fid}")
            except ProcesioAPIError as e:
                read["errors"].append({"form": fid, "name": f.get("name"), "error": str(e)})
                continue
            read["forms"].extend(_c.forms_of(raw))
            if out is not None:
                _write(out / "forms" / f"{fid}.json", raw)
                read["files"].append({"kind": "form", "id": fid, "name": f.get("name"),
                                      "file": f"forms/{fid}.json"})
    if schedules:
        read["schedules"], errs = _schedules(client)
        read["errors"].extend(errs)
    return read


def _load_json(path: Path, errors: list):
    try:
        return json.loads(path.read_bytes().decode("utf-8-sig"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
        errors.append({"file": str(path), "error": str(e)})
        return None


def load_dump(path: str) -> dict:
    """Read a workspace-dump folder offline. With an INDEX.json (what workspace-dump writes), exactly
    the files it lists are read, so an older dump left in the same folder never leaks into the
    numbers; without one, every *.json and *.procesio under the folder (process answers, form
    answers, export bundles with their flows AND forms)."""
    root = Path(path)
    if not root.is_dir():
        raise UsageError(f"--in {path}: not a folder (pass a workspace-dump --out folder)")
    read = {"flows": [], "forms": [], "schedules": [], "errors": [], "search": None,
            "truncated": {}, "index": False}
    index_path = root / "INDEX.json"
    index = _load_json(index_path, read["errors"]) if index_path.exists() else None
    if isinstance(index, dict) and isinstance(index.get("files"), list):
        read.update(index=True, search=index.get("search"), truncated=index.get("truncated") or {})
        # The index is a file the caller supplied: a name in it is judged like a path argument.
        files = [fileroot.resolve(root / str(f.get("file")))
                 for f in index["files"] if isinstance(f, dict) and f.get("file")]
    else:
        files = [p for p in sorted([*root.rglob("*.json"), *root.rglob("*.procesio")])
                 if p.name not in ("INDEX.json", "SCHEDULES.json") and not p.name.endswith(".code.json")]
    for p in files:
        raw = _load_json(p, read["errors"])
        if raw is None:
            continue
        read["flows"].extend(_c.flows_of(raw))
        read["forms"].extend(_c.forms_of(raw))
    sched_path = root / "SCHEDULES.json"
    if sched_path.exists():
        sched = _load_json(sched_path, read["errors"])
        read["schedules"] = [s for s in sched if isinstance(s, dict)] if isinstance(sched, list) else []
    return read


# -- workspace-dump ---------------------------------------------------------------------------

def _dump_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--out", type=fileroot.arg, required=True,
                   help="folder to write processes/<id>.json, forms/<id>.json, SCHEDULES.json and "
                        "INDEX.json into. The files hold the definitions as stored, literal values "
                        "and webhook ids included: keep the folder private and out of version control")
    p.add_argument("--search", help="only processes whose name matches (searchName); the census "
                                    "of such a dump does not report callers it cannot see")
    p.add_argument("--limit", type=int, default=_LIMIT,
                   help=f"read at most this many processes and forms (default {_LIMIT}); a dump cut "
                        "short says so in `truncated`")
    p.add_argument("--no-forms", dest="no_forms", action="store_true", help="skip the forms")
    p.add_argument("--no-schedules", dest="no_schedules", action="store_true",
                   help="skip the schedules (one read per schedule)")


def workspace_dump(client, args) -> dict:
    out = Path(args.out)
    read = _read_workspace(client, args.search, args.limit, forms=not args.no_forms,
                           schedules=not args.no_schedules, out=out)
    if not args.no_schedules:
        _write(out / "SCHEDULES.json", read["schedules"])
    index = {"workspace_id": getattr(client, "workspace_id", None),
             "dumped_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "search": args.search, "limit": args.limit, "truncated": read["truncated"],
             "processes": sum(1 for f in read["files"] if f["kind"] == "process"),
             "forms": sum(1 for f in read["files"] if f["kind"] == "form"),
             "schedules": len(read["schedules"]), "files": read["files"], "errors": read["errors"]}
    _write(out / "INDEX.json", index)
    return {"out": str(out), "processes": index["processes"], "forms": index["forms"],
            "schedules": index["schedules"], "truncated": read["truncated"], "errors": read["errors"],
            "next": f"procesio agent: audit --dump {out}; tool: process-callers --id <id> --in {out}"}


# -- process-callers --------------------------------------------------------------------------

def _callers_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id whose callers to list")
    p.add_argument("--in", type=fileroot.arg, dest="in_path",
                   help="a workspace-dump folder to read offline instead of the live workspace")
    p.add_argument("--limit", type=int, default=_LIMIT,
                   help=f"live: read at most this many processes and forms (default {_LIMIT})")


def process_callers(client, args) -> dict:
    if args.in_path:
        read = load_dump(args.in_path)
    else:
        read = _read_workspace(client, None, args.limit, forms=True, schedules=False)
    target = str(args.id).strip()
    flow = next((f for f in read["flows"] if _c.low(f.get("id")) == target.lower()), None)
    if flow is None and not args.in_path:
        try:
            flow = (_c.flows_of(processread.read_draft(client, target)) or [None])[0]
        except ProcesioAPIError:
            flow = None
        if flow is not None:
            read["flows"].append(flow)     # past --limit: still one of the workspace's processes
    if flow is None:
        raise UsageError(f"process {target} is not in the workspace read "
                         f"({len(read['flows'])} processes)")
    found = _c.process_callers(target, read["flows"], read["forms"])
    if args.in_path:
        schedules = [s for s in read["schedules"] if _c.low(s.get("targetProcess")) == target.lower()]
    else:
        # not /api/Projects/{id}/restricted/schedules: that route answers the process's flow
        # detail (its variables), not the schedules that target it
        try:
            found_s, errs = _schedules(client, title=flow.get("title"))
            schedules = [s for s in found_s if _c.low(s.get("targetProcess")) == target.lower()]
            read["errors"].extend(errs)
        except ProcesioAPIError as e:
            schedules = None
            read["errors"].append({"schedules": target, "error": str(e)})
    # a webhook id is the bearer capability of its launch route: name the webhook, never its id
    webhooks = [{"name": w.get("name")} for w in _c.live_webhooks(flow)]
    truncated = {k: v for k, v in (read.get("truncated") or {}).items() if v}
    no_schedules = bool(args.in_path) and not (Path(args.in_path) / "SCHEDULES.json").exists()
    return {"id": flow.get("id"), "title": flow.get("title"), **found,
            "schedules": schedules, "webhooks": webhooks,
            "read": {"processes": len(read["flows"]), "forms": len(read["forms"]),
                     "source": args.in_path or "live", "truncated": truncated,
                     "errors": read["errors"]},
            "not_seen": "outside API callers and a form's global JavaScript are not part of these "
                        "definitions"
                        + ("; the read was cut short, so callers may be missing" if truncated else "")
                        + ("; this dump carries no schedules" if no_schedules else "")}


ACTIONS = {
    "workspace-dump": ActionDef(
        func=workspace_dump, add_args=_dump_args, needs_client=True,
        description="Write every process and form of the workspace as raw JSON files (plus each "
                    "schedule's target process, without its stored inputs) under --out, for an "
                    "offline census: `procesio` agent `audit --dump <out>` and `process-callers "
                    "--in <out>`. Read-only on the platform."),
    "process-callers": ActionDef(
        func=process_callers, add_args=_callers_args, needs_client=True,
        description="Who starts this process: forms (element, trigger, sync) and processes (Call / "
                    "Trigger Subprocess), other places that mention its id or call one of its "
                    "webhooks, the schedules that target it and its own live webhooks (by name). "
                    "Live (reads every process and form) or --in a workspace-dump folder. "
                    "Read-only. Run it before editing a shared process."),
}
