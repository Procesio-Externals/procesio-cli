"""Entity Audit Log (Web-Api v3.4+): who changed what, in a team workspace.

Read-only. Routes (released contract, PRC-4668):
  workspace log   GET /api/AuditLog              (Workspace.Write)
  settings        GET /api/AuditLog/settings     (Workspace.Write)
  users           GET /api/AuditLog/users        (Workspace.Write)
  export (CSV)    GET /api/AuditLog/export       (Workspace.Write)
  one resource    GET /api/<Controller>/{id}/audit-history   (Read on that resource type)
  custom actions  GET /api/Actions/audit-history  and  API keys  GET /api/ApiKey/audit-history
                  (type-wide, no id, and they take --user-id)

Only a team workspace has a log: the personal workspace answers 400 1014 on every route.
An event names the entity, the operation, the zones touched and the actor. It never
carries a value (no credential property, row value or process definition).
Read PROCESIO-AUDIT-LOG-NOTES.md for the contract and what was measured live.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re

from tools._lib import fileroot
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import UsageError
from tools.procesio.handlers.common import add_profile_arg

MAX_PAGE_SIZE = 100

# AuditEntityType / AuditOperation, as the released enums name them (AuditEntityType.cs,
# AuditOperation.cs). The server matches names case-insensitively and refuses numbers.
ENTITY_TYPES = ("Process", "Schedule", "Webhook", "FormTemplate", "FormApplication",
                "DocumentTemplate", "Credential", "DataModel", "DataStore", "CustomAction",
                "Workspace", "User", "ApiKey", "AuditLog")
OPERATIONS = ("Create", "Update", "Toggle", "Delete", "Import", "Export", "Restore")

# kind -> (route template, takes an id, takes --user-id)
_HISTORY = {
    "process": ("/api/Projects/{id}/audit-history", True, False),
    "schedule": ("/api/Schedules/{id}/audit-history", True, False),
    "webhook": ("/api/Webhooks/{id}/audit-history", True, False),
    "form": ("/api/FormTemplate/{id}/audit-history", True, False),
    "form-application": ("/api/FormApplication/{id}/audit-history", True, False),
    "document": ("/api/DocumentTemplate/{id}/audit-history", True, False),
    "credential": ("/api/Credentials/{id}/audit-history", True, False),
    "data-model": ("/api/DataTypes/{id}/audit-history", True, False),
    "data-store": ("/api/DataStore/{id}/audit-history", True, False),
    "custom-action": ("/api/Actions/audit-history", False, True),
    "api-key": ("/api/ApiKey/audit-history", False, True),
}

# ISO 8601 only: a date, or a date with time to the minute / second / 7-digit fraction and an
# optional Z or offset (no zone = UTC). Local formats are refused by the server (1015).
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d{1,7})?)?(Z|[+-]\d{2}:\d{2})?)?$")
_GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def _enum(value, valid, flag):
    if value is None:
        return None
    for v in valid:
        if v.lower() == str(value).lower():
            return v
    raise UsageError(f"{flag}: unknown value {value!r}; valid: {', '.join(valid)} "
                     "(names, case-insensitive; numbers are refused)")


def _date(value, flag):
    if value is None:
        return None
    if not _ISO.match(str(value)):
        raise UsageError(f"{flag}: {value!r} is not ISO 8601, e.g. 2026-03-01 or "
                         "2026-03-01T08:30:00Z (no zone means UTC)")
    return value


def _guid(value, flag):
    if value is not None and not _GUID.match(str(value)):
        raise UsageError(f"{flag}: {value!r} is not a GUID")
    return value


def _page(args) -> dict:
    size = args.page_size
    if size is not None and not 1 <= size <= MAX_PAGE_SIZE:
        raise UsageError(f"--page-size must be 1..{MAX_PAGE_SIZE}: the server reads 0, a "
                         f"negative or anything above {MAX_PAGE_SIZE} as {MAX_PAGE_SIZE}, "
                         "never as 'all'")
    if args.page is not None and args.page < 1:
        raise UsageError("--page starts at 1")
    return {"pageNumber": args.page, "pageItemCount": size}


def _filters(args, *, entity_type=False, correlation=False, user=True) -> dict:
    q = {"operation": _enum(getattr(args, "operation", None), OPERATIONS, "--operation"),
         "dateFrom": _date(getattr(args, "date_from", None), "--date-from"),
         "dateTo": _date(getattr(args, "date_to", None), "--date-to"),
         "targetWorkspace": _guid(getattr(args, "target_workspace", None), "--target-workspace")}
    if user:
        q["userId"] = _guid(getattr(args, "user_id", None), "--user-id")
    if entity_type:
        q["entityType"] = _enum(args.entity_type, ENTITY_TYPES, "--entity-type")
    if correlation:
        q["correlationId"] = _guid(args.correlation_id, "--correlation-id")
    return q


def _filter_args(p, *, entity_type=False, correlation=False, user=True) -> None:
    p.add_argument("--operation", help="one of: " + ", ".join(OPERATIONS))
    p.add_argument("--date-from", dest="date_from",
                   help="ISO 8601, inclusive (2026-03-01 or 2026-03-01T08:30:00Z; no zone = UTC)")
    p.add_argument("--date-to", dest="date_to", help="ISO 8601, exclusive; must be after --date-from")
    if user:
        p.add_argument("--user-id", dest="user_id", help="only events by this user (GUID; see audit-users)")
    if entity_type:
        p.add_argument("--entity-type", dest="entity_type",
                       help="one of: " + ", ".join(ENTITY_TYPES))
    if correlation:
        p.add_argument("--correlation-id", dest="correlation_id",
                       help="only the events one request wrote together (GUID)")
    p.add_argument("--target-workspace", dest="target_workspace",
                   help="a direct sub-workspace GUID, read from an active master workspace")


def _paging(p) -> None:
    p.add_argument("--page", type=int, help="page number, from 1; past the end answers the last page")
    p.add_argument("--page-size", dest="page_size", type=int,
                   help=f"events per page, 1..{MAX_PAGE_SIZE} (default and maximum {MAX_PAGE_SIZE})")


# -- actions ----------------------------------------------------------------

def _log_args(p):
    add_profile_arg(p)
    _paging(p)
    _filter_args(p, entity_type=True, correlation=True)


def audit_log(client, args) -> dict:
    q = {**_page(args), **_filters(args, entity_type=True, correlation=True)}
    return {"result": client.get("/api/AuditLog", q)}


def _history_args(p):
    add_profile_arg(p)
    p.add_argument("--kind", required=True, choices=sorted(_HISTORY),
                   help="the resource type")
    p.add_argument("--id", help="the resource id (not for custom-action and api-key, "
                                "whose history is type-wide)")
    _paging(p)
    _filter_args(p)


def audit_history(client, args) -> dict:
    route, takes_id, takes_user = _HISTORY[args.kind]
    if takes_id and not args.id:
        raise UsageError(f"--id is required for --kind {args.kind}")
    if not takes_id and args.id:
        raise UsageError(f"--kind {args.kind} is type-wide: its history covers every "
                         f"{args.kind} event in the workspace and takes no --id "
                         "(filter with --user-id instead)")
    if args.user_id and not takes_user:
        raise UsageError(f"--user-id is not a filter of the {args.kind} history; "
                         "use audit-log --entity-type with --user-id")
    q = {**_page(args), **_filters(args, user=takes_user)}
    return {"result": client.get(route.format(id=args.id), q)}


def _plain_args(p):
    add_profile_arg(p)
    p.add_argument("--target-workspace", dest="target_workspace",
                   help="a direct sub-workspace GUID, read from an active master workspace")


def audit_settings(client, args) -> dict:
    q = {"targetWorkspace": _guid(args.target_workspace, "--target-workspace")}
    return {"result": client.get("/api/AuditLog/settings", q)}


def audit_users(client, args) -> dict:
    q = {"targetWorkspace": _guid(args.target_workspace, "--target-workspace")}
    return {"result": client.get("/api/AuditLog/users", q)}


def _export_args(p):
    add_profile_arg(p)
    p.add_argument("--out", required=True, type=fileroot.arg,
                   help="CSV file to write (a directory gets audit-log.csv)")
    _filter_args(p, entity_type=True, correlation=True)
    for act in p._actions:
        if act.dest in ("date_from", "date_to"):
            act.required = True


def audit_export(client, args) -> dict:
    if not args.date_from or not args.date_to:
        raise UsageError("--date-from and --date-to are required for an export")
    q = _filters(args, entity_type=True, correlation=True)
    out = fileroot.resolve(args.out)
    if out.is_dir():
        out = out / "audit-log.csv"
    status, content, headers = client.request_bytes("GET", "/api/AuditLog/export", query=q,
                                                    timeout=600)
    if not 200 <= status < 300:
        try:
            body = json.loads((content or b"").decode("utf-8", "replace"))
        except ValueError:
            body = (content or b"")[:300].decode("utf-8", "replace")
        raise client._api_error(status, {"body": body})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(content)
    rows = sum(1 for _ in csv.reader(io.StringIO(content.decode("utf-8-sig", "replace")))) - 1
    rh = {str(k).lower(): v for k, v in (headers or {}).items()}
    return {"exported": True, "path": str(out), "bytes": len(content),
            "rows": max(rows, 0), "mimeType": rh.get("content-type")}


_TEAM = "Team workspaces only (the personal workspace writes no events and answers 400 1014). "
_NOVALUES = "Events carry no values, only what changed where and by whom. "

ACTIONS = {
    "audit-log": ActionDef(
        func=audit_log, add_args=_log_args, needs_client=True,
        description=_TEAM + "The workspace audit log, newest first (GET /api/AuditLog), "
                    "paged, filtered by --entity-type, --operation, --user-id, "
                    "--correlation-id and a date range. Needs Workspace.Write. " + _NOVALUES),
    "audit-history": ActionDef(
        func=audit_history, add_args=_history_args, needs_client=True,
        description=_TEAM + "The audit history of one resource (--kind, --id), or of every "
                    "custom action / API key (type-wide, no --id). Needs Read on that "
                    "resource type. An id with no events answers an empty page. " + _NOVALUES),
    "audit-export": ActionDef(
        func=audit_export, add_args=_export_args, needs_client=True,
        description=_TEAM + "Export the audit log as a CSV file (GET /api/AuditLog/export) "
                    "for a required --date-from/--date-to; the server refuses a period "
                    "over its limit (1017) or too many rows (1018). Returns path, bytes and "
                    "rows, never the content. The export itself is logged as an event. "
                    "Needs Workspace.Write."),
    "audit-settings": ActionDef(
        func=audit_settings, add_args=_plain_args, needs_client=True,
        description=_TEAM + "Audit retention and export limits of this installation: "
                    "retentionDays, exportMaxDays, exportMaxRows. Needs Workspace.Write."),
    "audit-users": ActionDef(
        func=audit_users, add_args=_plain_args, needs_client=True,
        description=_TEAM + "The users that have events in this workspace's log (former "
                    "members included), to feed --user-id. Needs Workspace.Write."),
}
