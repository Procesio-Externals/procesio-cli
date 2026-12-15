"""Which definition of a process a read answers: the draft, the active version, or a saved one.

Since Web-Api v3.4 a process can have saved versions, and one of them can be active. Two facts,
measured on production, decide everything here:

* `GET /api/Projects/{id}` answers the ACTIVE version when there is one, and `PUT /api/Projects`
  always writes the DRAFT. So a read-change-save that reads the plain way replaces the draft with
  the active version plus one change, and says "saved".
* Every caller (a form, a webhook, a schedule, a parent process, a plain run) starts the active
  version. So what a form may map to is the active version's variables, not the draft's.

Hence two reads, named for who is asking, and no third way to read a process:

    read_draft       what an editor changes: every edit, lint, validation, audit, picture
    read_as_caller   what a form, a parent process or a run starts

`tests/test_processread.py` fails when a module reads `/api/Projects/{id}` by hand. The save has
its own stop: `refuse_version_over_draft`, called by the client for every process save, refuses a
body that was read from a version.

A process with no active version answers the draft both ways, and an installation older than
v3.4 ignores `draft=true`, so `read_draft` is safe everywhere.
"""
from __future__ import annotations

from tools.procesio.errors import ProcesioAPIError, UsageError

DRAFT = "draft"
ACTIVE = "active"
MAX_VERSIONS = 20
MAX_NAME = 50

VERSION_HELP = ("which definition to read: `draft` (default: what the designer edits), `active` (what "
                "every caller runs), or a saved version by number, name or id")


def _path(process_id) -> str:
    return f"/api/Projects/{process_id}"


def read_draft(client, process_id, query: dict | None = None):
    """The process as the designer edits it."""
    return client.get(_path(process_id), {**(query or {}), "draft": "true"})


def read_as_caller(client, process_id, query: dict | None = None):
    """The process as a form, a parent process or a run starts it: the active version, or the
    draft while none is active."""
    return client.get(_path(process_id), query) if query else client.get(_path(process_id))


def flow_in(body):
    """The flow inside an answer: `{"flow": {...}}`, the same under `result`, or the flow itself."""
    if isinstance(body, dict) and "flow" not in body and isinstance(body.get("result"), dict):
        body = body["result"]
    return body.get("flow", body) if isinstance(body, dict) else body


def list_versions(client, process_id) -> list[dict]:
    """The saved versions, newest number first."""
    try:
        rows = client.get(f"{_path(process_id)}/versions")
    except ProcesioAPIError as e:
        if e.status in (404, 405):
            raise UsageError("this PROCESIO installation has no process versions (they came with "
                             "Web-Api v3.4)") from e
        raise
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def find_version(client, process_id, ref: str) -> dict:
    """The saved version named by `ref`: its id, its number (`3`, `v3`) or its name."""
    ref = str(ref).strip()
    rows = list_versions(client, process_id)
    known = ", ".join(f"{r.get('number')} {r.get('name')!r}" for r in rows) or "none"
    by_id = [r for r in rows if str(r.get("id")).lower() == ref.lower()]
    number = ref[1:] if ref[:1] in "vV#" and ref[1:].isdigit() else ref
    by_number = [r for r in rows if number.isdigit() and r.get("number") == int(number)]
    by_name = [r for r in rows if str(r.get("name") or "").strip().lower() == ref.lower()]
    hits = by_id or by_name if not by_number else by_number
    if by_number and by_name and by_name != by_number:
        raise UsageError(f"{ref!r} is the number of one version and the name of another; pass the id "
                         f"(saved: {known})")
    if len(hits) > 1:
        raise UsageError(f"{len(hits)} versions are named {ref!r}; pass the number or the id "
                         f"(saved: {known})")
    if not hits:
        raise UsageError(f"process {process_id} has no version {ref!r} (saved: {known})")
    return hits[0]


def read(client, process_id, version: str | None = None, query: dict | None = None):
    """The definition `version` names, in the shape `GET /api/Projects/{id}` answers."""
    ref = (version or DRAFT).strip()
    if ref.lower() == DRAFT:
        return read_draft(client, process_id, query)
    if ref.lower() == ACTIVE:
        return read_as_caller(client, process_id, query)
    found = find_version(client, process_id, ref)
    body = client.get(f"{_path(process_id)}/versions/{found['id']}")
    flow = flow_in(body)
    if not isinstance(flow, dict):
        raise ProcesioAPIError(502, f"version {ref!r} of process {process_id} came back with no flow",
                               {"body": body})
    return {"flow": flow}


def active_of(body) -> dict | None:
    """{id, number, name} of the version callers run, or None while the draft is what runs."""
    flow = flow_in(body)
    if not isinstance(flow, dict) or not flow.get("activeVersionId"):
        return None
    return {"id": flow.get("activeVersionId"), "number": flow.get("activeVersionNumber"),
            "name": flow.get("activeVersionName")}


def about(body, asked: str | None = None) -> dict | None:
    """What a reader must know beside the definition, only when the process has an active version:
    which one this is and which one callers run."""
    active = active_of(body)
    if active is None:
        return None
    flow = flow_in(body)
    if flow.get("versionId"):
        shown: object = {"number": flow.get("versionNumber"), "name": flow.get("versionName")}
    else:
        shown = DRAFT if (asked or DRAFT).lower() == DRAFT else asked
    return {"shown": shown, "active": active,
            "note": "forms, webhooks, schedules, parent processes and plain runs use the active "
                    "version, not the draft"}


def after_edit(body) -> dict | None:
    """What an edit's result says when the process has an active version: the change is in the
    draft, and nobody runs it yet."""
    active = active_of(body)
    if active is None:
        return None
    return {"changed": DRAFT, "active": active,
            "next": f"callers still run version {active['number']} ({active['name']}). Check the "
                    "change with run-process --version draft. To put it in use: "
                    "process-version-save, then process-version-activate, which changes what "
                    "production callers run, so ask first."}


def refuse_version_over_draft(body) -> None:
    """Every process save passes here (client.request). A body read from a version carries its
    `versionId`; the save would write that version over the draft, whatever the draft holds."""
    flow = flow_in(body)
    if not isinstance(flow, dict):
        return
    version = flow.get("versionId") or flow.get("VersionId")
    if version:
        number = flow.get("versionNumber") or flow.get("VersionNumber")
        raise UsageError(
            f"refused to save: this definition was read from version {number or version}, and a save "
            "writes the draft, so the draft's own changes would be lost. Read the draft "
            "(get-process --version draft) and change that. To replace the draft with the version on "
            "purpose, use process-version-restore.")
