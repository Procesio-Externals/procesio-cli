"""Saved versions of a process: list, save, activate, rename, restore, delete (Web-Api v3.4+).

Verified contract (production, 2026-12-15), all under /api/Projects/{id}/versions:
  list      GET                          -> [{id, number, name, description, isActive, ...}]
  save      POST   {name, description}   -> the new version; it copies the saved draft
  activate  POST   /{versionId}/set-active
  rename    PATCH  /{versionId} {name, description}
  restore   POST   /{versionId}/restore  -> writes that version over the draft
  delete    DELETE /{versionId}          -> 400 code 473 on the active one
Limits: 20 versions per process, 50 characters per name. Two versions may share a name.
"""
from __future__ import annotations

import argparse
import copy
import json

from tools.procesio import processread
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import UsageError
from tools.procesio.handlers.common import add_profile_arg

_ROW = ("id", "number", "name", "description", "isActive", "createdBy", "createdOn", "updatedOn")


def _row(v: dict) -> dict:
    return {k: v.get(k) for k in _ROW}


def _base(args) -> str:
    return f"/api/Projects/{args.id}/versions"


def version_list(client, args) -> dict:
    rows = [_row(v) for v in processread.list_versions(client, args.id)]
    active = next((r for r in rows if r["isActive"]), None)
    out = {"id": args.id, "count": len(rows), "limit": processread.MAX_VERSIONS,
           "active": active and {"number": active["number"], "name": active["name"], "id": active["id"]},
           "versions": rows}
    if active is None:
        out["note"] = "no version is active, so callers run the draft"
    return out


def _name(value: str | None, *, required: bool) -> str | None:
    name = (value or "").strip()
    if not name:
        if required:
            raise UsageError("--name must say what this version is, for example \"Approval over 5000\"")
        return None
    if len(name) > processread.MAX_NAME:
        raise UsageError(f"--name is {len(name)} characters; a version name takes at most "
                         f"{processread.MAX_NAME}")
    return name


def version_save(client, args) -> dict:
    name = _name(args.name, required=True)
    rows = processread.list_versions(client, args.id)
    if len(rows) >= processread.MAX_VERSIONS:
        raise UsageError(f"this process already has {len(rows)} versions, the most PROCESIO keeps; "
                         "delete one with process-version-delete first")
    draft = processread.flow_in(processread.read_draft(client, args.id))
    if isinstance(draft, dict) and draft.get("isValid") is False:
        raise UsageError("the draft is not valid, and PROCESIO saves a version only from a valid one. "
                         "See what is wrong with validate-process or flow-lint")
    body = {"name": name, "description": args.description or ""}
    if args.dry_run:
        return {"dry_run": True, "id": args.id, "would_save": body, "versions_now": len(rows)}
    saved = client.post(_base(args), body)
    return {"saved": True, "id": args.id, "version": _row(saved if isinstance(saved, dict) else {}),
            "next": "callers do not run it yet: process-version-activate makes it the one they run"}


def version_activate(client, args) -> dict:
    found = processread.find_version(client, args.id, args.version)
    before = next((v for v in processread.list_versions(client, args.id) if v.get("isActive")), None)
    was = before and {"number": before.get("number"), "name": before.get("name")}
    if found.get("isActive"):
        return {"activated": False, "id": args.id, "version": _row(found),
                "note": "it is already the active version"}
    if args.dry_run:
        return {"dry_run": True, "id": args.id, "would_activate": _row(found), "active_now": was}
    done = client.post(f"{_base(args)}/{found['id']}/set-active")
    return {"activated": True, "id": args.id, "version": _row(done if isinstance(done, dict) else found),
            "previous": was or "draft",
            "note": "every form, webhook, schedule, parent process and plain run now starts this "
                    "version. Once a version is active the process does not go back to running the "
                    "draft; activate another version to change it."}


def version_rename(client, args) -> dict:
    found = processread.find_version(client, args.id, args.version)
    name = _name(args.name, required=False)
    if name is None and args.description is None:
        raise UsageError("pass --name, --description or both")
    body = {"name": name or found.get("name"),
            "description": found.get("description") if args.description is None else args.description}
    done = client.patch(f"{_base(args)}/{found['id']}", body)
    return {"renamed": True, "id": args.id, "version": _row(done if isinstance(done, dict) else found)}


# What a save writes; the rest of a flow (ids of the row, who changed it, when) says nothing about
# whether two definitions are the same.
_CONTENT = ("variables", "actions", "canvasData", "customResponse", "timeout")


def _content(flow) -> str:
    """A flow's design as comparable text. Node and port ids are rewritten when a version is
    copied, so they are numbered in order of appearance instead of compared."""
    flow = copy.deepcopy(flow) if isinstance(flow, dict) else {}
    text = json.dumps({k: flow.get(k) for k in _CONTENT}, sort_keys=True, ensure_ascii=False)
    ids: dict[str, str] = {}
    for a in flow.get("actions") or []:
        for key in ("id", "flowId"):
            if a.get(key):
                ids.setdefault(str(a[key]), f"#{len(ids)}")
    for old, new in ids.items():
        text = text.replace(old, new)
    return text


def _draft_is_saved(client, args) -> bool:
    draft = _content(processread.flow_in(processread.read_draft(client, args.id)))
    return any(_content(processread.flow_in(processread.read(client, args.id, str(v["id"])))) == draft
               for v in processread.list_versions(client, args.id))


def version_restore(client, args) -> dict:
    found = processread.find_version(client, args.id, args.version)
    saved = args.discard_draft or _draft_is_saved(client, args)
    if args.dry_run:
        return {"dry_run": True, "id": args.id, "would_restore": _row(found), "draft_is_saved": bool(saved)}
    if not saved:
        raise UsageError(
            "the draft holds changes that no saved version has, and restoring writes version "
            f"{found.get('number')} over it. Keep them first with process-version-save, or pass "
            "--discard-draft to lose them.")
    client.post(f"{_base(args)}/{found['id']}/restore")
    return {"restored": True, "id": args.id, "version": _row(found),
            "note": "the draft now holds this version. What callers run did not change."}


def version_delete(client, args) -> dict:
    found = processread.find_version(client, args.id, args.version)
    if found.get("isActive"):
        raise UsageError(f"version {found.get('number')} is the active one, and PROCESIO refuses to "
                         "delete it. Activate another version first")
    client.delete(f"{_base(args)}/{found['id']}")
    return {"deleted": True, "id": args.id, "version": _row(found)}


def _args(*extra):
    def add(p: argparse.ArgumentParser) -> None:
        add_profile_arg(p)
        p.add_argument("--id", required=True, help="process (project) id")
        for fn in extra:
            fn(p)
    return add


def _ref(p):
    p.add_argument("--version", required=True, help="the saved version: its number, name or id")


def _text(p):
    p.add_argument("--name", help=f"version name, at most {processread.MAX_NAME} characters")
    p.add_argument("--description", help="what changed in this version")


def _dry(p):
    p.add_argument("--dry-run", dest="dry_run", action="store_true", help="report; change nothing")


def _discard(p):
    p.add_argument("--discard-draft", dest="discard_draft", action="store_true",
                   help="restore even when the draft holds changes that no saved version has")


ACTIONS = {
    "process-version-list": ActionDef(
        func=version_list, add_args=_args(), needs_client=True,
        description="List the saved versions of a process and which one is active, meaning the one "
                    "every form, webhook, schedule, parent process and plain run starts. With none "
                    "active they run the draft."),
    "process-version-save": ActionDef(
        func=version_save, add_args=_args(_text, _dry), needs_client=True,
        description="Save the draft of a process as a new version (--name, --description). The draft "
                    "must be valid. Callers do not run it until process-version-activate. At most 20 "
                    "versions per process."),
    "process-version-activate": ActionDef(
        func=version_activate, add_args=_args(_ref, _dry), needs_client=True,
        description="Make a saved version the active one. Every form, webhook, schedule, parent "
                    "process and plain run starts it from then on, so ask the owner before using it on "
                    "a process in use. Activating another version takes it back."),
    "process-version-rename": ActionDef(
        func=version_rename, add_args=_args(_ref, _text), needs_client=True,
        description="Change the name or the description of a saved version."),
    "process-version-restore": ActionDef(
        func=version_restore, add_args=_args(_ref, _discard, _dry), needs_client=True,
        description="Write a saved version over the draft, to go on editing from it. Refused when the "
                    "draft holds changes that no saved version has, unless --discard-draft. What "
                    "callers run does not change."),
    "process-version-delete": ActionDef(
        func=version_delete, add_args=_args(_ref), needs_client=True,
        description="Delete a saved version for good. The active version cannot be deleted."),
}
