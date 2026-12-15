"""Live process operations that pair with the offline layout engine: duplicate a
process, and re-lay-out a LIVE process in place (read → layout → save back).

These bridge the offline `layout-flow` (which operates on a `.procesio` bundle) to the
live Web-API, so you can duplicate a process and apply an auto-layout to the copy without
leaving the tool.

Endpoints (Web-API v1.19, ProcessTemplateController):
  duplicate  POST /api/Projects/{id}/duplicate      -> {hasWebhook}  (no new id returned;
                                                        we diff the project list to find it)
  get        GET  /api/Projects/{id}                 -> {flow: FlowResponseDto}
  validate   POST /api/Projects/validate             (does NOT persist — a safety gate)
  update     PUT  /api/Projects                       (FlowRequestDto; id identifies target)

The re-layout engine is chosen by the LAYOUT_ENGINE env flag (legacy default, `elk`
opt-in) via `layout.dispatch` — set `LAYOUT_ENGINE=elk` for this invocation to use ELK
without changing any config file. The chosen engine is reported in the result.

Both actions are workspace-scoped: pass --workspace-id (the GUID after `#` in a
designer URL, https://procesio.app/admin/process/designer/{id}#{workspaceId}).
"""
from __future__ import annotations

import argparse

from tools.procesio import config, processread
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.handlers.common import add_profile_arg
from tools.procesio.handlers.fevalidate import (FORCE_HELP, GATE_RULE, gate_save, record_save,
                                                save_flow)
from tools.procesio.layout import adapter, dispatch

def _designer_url(client, process_id: str, workspace_id: str | None) -> str:
    # The designer host comes from the active environment (folded into the profile);
    # defaults to production. Distinct from the Web API host.
    app_base = config.app_base(client.profile)
    frag = f"#{workspace_id}" if workspace_id else ""
    return f"{app_base}/admin/process/designer/{process_id}{frag}"


def _project_ids(client) -> set[str]:
    """All process (project) ids visible in the client's current workspace scope."""
    res = client.get("/api/Projects", {"pageNumber": 1, "pageItemCount": 500})
    items = res.get("pageItems") if isinstance(res, dict) else res
    ids = set()
    for p in (items or []):
        pid = p.get("id") or p.get("Id")
        if pid:
            ids.add(pid)
    return ids


def _flow_of(client, process_id: str) -> dict:
    res = processread.read_draft(client, process_id)
    return res.get("flow") if isinstance(res, dict) and "flow" in res else res


# -- duplicate-process ------------------------------------------------------

def _dup_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id to duplicate")
    p.add_argument("--version", help="copy a saved version instead of the draft: its number, name or "
                                     "id, or `active`. The copy's draft and its version 1 hold it")


def _version_to_copy(client, args) -> dict | None:
    ref = (getattr(args, "version", None) or processread.DRAFT).strip()
    if ref.lower() == processread.DRAFT:
        return None
    if ref.lower() != processread.ACTIVE:
        return processread.find_version(client, args.id, ref)
    active = next((v for v in processread.list_versions(client, args.id) if v.get("isActive")), None)
    if active is None:
        raise UsageError(f"process {args.id} has no active version; leave --version out to copy the draft")
    return active


def duplicate_process(client, args) -> dict:
    ws = client.workspace_id
    source = _version_to_copy(client, args)
    before = _project_ids(client)
    try:
        dup = (client.post(f"/api/Projects/{args.id}/duplicate", None, {"versionId": source["id"]})
               if source else client.post(f"/api/Projects/{args.id}/duplicate"))
    except ProcesioAPIError as e:
        raise UsageError(f"duplicate failed for {args.id} (workspace {ws}): {e.details}")
    after = _project_ids(client)
    new_ids = sorted(after - before)
    copy_id = new_ids[0] if len(new_ids) == 1 else None
    title = active = status = None
    if copy_id:
        try:
            copy_flow = _flow_of(client, copy_id)
            title = copy_flow.get("title")
            active = copy_flow.get("active")
            status = copy_flow.get("status")
        except ProcesioAPIError:
            pass
    result = {
        "source_id": args.id,
        "workspace_id": ws,
        "source_version": source and {"number": source.get("number"), "name": source.get("name")},
        "copy_id": copy_id,
        "copy_candidates": new_ids if copy_id is None else None,
        "title": title,
        "active": active,
        "status": status,
        "has_webhook": (dup or {}).get("hasWebhook") if isinstance(dup, dict) else None,
        "designer_url": _designer_url(client, copy_id, ws) if copy_id else None,
    }
    # PROCESIO creates the duplicate DEACTIVATED, so it will not run - a form or webhook
    # trigger fires nothing - until it is turned on. Surface that loudly: the source was
    # almost certainly active, and a silent inactive copy is exactly the trap a caller
    # who "duplicated to reuse" walks into.
    if active is False:
        result["note"] = (
            "copy is INACTIVE - PROCESIO duplicates are created deactivated and will not "
            "run until activated. Turn it on with: process-toggle-activation --id "
            f"{copy_id} --state true")
    return {"result": result}


# -- relayout-process -------------------------------------------------------

def _relayout_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id to re-lay-out in place")
    p.add_argument("--no-validate", dest="no_validate", action="store_true",
                   help="skip the runtime validator (POST /api/Projects/validate); the designer "
                        "checks still run and still refuse a save that adds an error")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="compute + return the new layout and the gate's verdict (blocked / "
                        "blocked_reasons / would_save) WITHOUT saving (no PUT)")
    p.add_argument("--force", action="store_true", help=FORCE_HELP)
    p.add_argument("--no-cluster", dest="cluster", action="store_false", default=True,
                   help="legacy engine: disable clustering (clustering is ON by default — the "
                        "classic engine folds long chains into shelves)")


def relayout_process(client, args) -> dict:
    ws = client.workspace_id
    engine_name = dispatch.selected_engine()   # from LAYOUT_ENGINE env: legacy (default) | elk
    try:
        flow = _flow_of(client, args.id)
    except ProcesioAPIError as e:
        raise UsageError(f"could not read process {args.id} (workspace {ws}): {e.details}")

    # DEFAULT: classic (legacy) engine + clustering ON (the default preference; ELK stays opt-in).
    res = adapter.layout_flow(flow, cluster=getattr(args, "cluster", True))  # engine from LAYOUT_ENGINE
    new_flow = res["bundle"]
    summary = {
        "process_id": args.id,
        "workspace_id": ws,
        "engine": engine_name,
        "nodes_moved": res["nodes_moved"],
        "areas_resized": res["areas_resized"],
        "bbox": res["bbox"],
        "designer_url": _designer_url(client, args.id, ws),
    }
    # The surgical save gate, the dry run included: a re-layout that would be refused says so
    # before anything is written. layout_flow returns a modified COPY, so `flow` is still the
    # stored process and serves as the baseline without a second read. Every save stamps the
    # validity mark, this one included: the platform never computes `isValid`, it stores what
    # the body carries, and a re-layout is a save like any other.
    stamp = gate_save(client, new_flow, summary, force=bool(getattr(args, "force", False)),
                      dry_run=args.dry_run, stored=lambda: flow,
                      runtime=not args.no_validate)
    validated = None if args.no_validate else "errors" not in summary
    if args.dry_run:
        return {"result": {**summary, "validated": validated, "saved": False}}
    try:
        saved = save_flow(client, new_flow, flow_id=args.id, valid=stamp, layout=False)
    except ProcesioAPIError as e:
        raise UsageError(f"save (PUT) failed for {args.id}: {e.details}")
    record_save(summary, saved)
    return {"result": {**summary, "validated": validated, "saved": True}}


ACTIONS = {
    "duplicate-process": ActionDef(
        func=duplicate_process, add_args=_dup_args, needs_client=True,
        description=("Duplicate a process (POST /api/Projects/{id}/duplicate) and return "
                     "the copy's id + designer URL (found by diffing the workspace's "
                     "project list). The copy lands DEACTIVATED (active=false) and will "
                     "not run until process-toggle-activation turns it on - the result "
                     "carries `active`/`status` and a note when it is off. Workspace-scoped: "
                     "pass --workspace-id."),
    ),
    "relayout-process": ActionDef(
        func=relayout_process, add_args=_relayout_args, needs_client=True,
        description=("Re-lay-out a LIVE process in place: read the flow, run the "
                     "auto-layout engine (LAYOUT_ENGINE env: legacy default / elk), "
                     "validate, and save back (PUT /api/Projects). --dry-run to preview "
                     "without saving. Workspace-scoped: pass --workspace-id." + GATE_RULE),
    ),
}
