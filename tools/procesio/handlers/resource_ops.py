"""Curated CRUD-parity + verification-oracle actions.

Closes the ergonomic gaps the capability audit found: every resource had curated
create/edit but raw-only get/delete/list, and the verification oracles the notes
champion (validate, credential test, custom-action test) were only reachable
internally. Naming mirrors the existing `<resource>-create`/`-edit` pairs.

JSON in / JSON out; impure (live client). Thin wrappers over documented endpoints:
  form/document/webhook/credential   -get / -delete   (+ -list for form/document)
  form-delete            also removes the custom URL record the form delete leaves behind
  process   -delete / -validate / -toggle-activation
  form      -duplicate
  webhook   -launch
  credential-test        POST /api/Credentials/test  (builds the DTO, returns the probe)
  credential-copy        GET + test + POST /api/Credentials  (secrets stay in memory)
  customaction-test      POST /api/Actions/test
  import                 POST /api/Transport/import  (multipart .procesio, mirrors `export`)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools._lib import fileroot
from tools.procesio import processread
from tools.procesio.actiondef import ActionDef
from tools.procesio.client import parse_json_arg
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.handlers.common import add_profile_arg


def _id_args(p: argparse.ArgumentParser, help_text: str) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help=help_text)


# -- factories for the thin get / delete / list / post-by-id wrappers ---------

def _get_action(path_tpl: str, help_text: str) -> ActionDef:
    def fn(client, args):
        return {"result": client.get(path_tpl.format(id=args.id))}
    return ActionDef(func=fn, add_args=lambda p: _id_args(p, help_text), needs_client=True,
                     description=f"Get one resource by id (GET {path_tpl}).")


def _delete_action(path_tpl: str, help_text: str) -> ActionDef:
    def fn(client, args):
        client.request("DELETE", path_tpl.format(id=args.id))
        return {"deleted": True, "id": args.id}
    return ActionDef(func=fn, add_args=lambda p: _id_args(p, help_text), needs_client=True,
                     description=f"Delete a resource by id (DELETE {path_tpl}).")


def form_delete(client, args) -> dict:
    """Delete a form template AND the public link the form delete leaves behind.

    `DELETE /api/FormTemplate/{id}` keeps the form's custom URL record: the slug stays taken
    in the workspace, so a later form asking for it is refused as a duplicate, and the tiny
    URL answers 400 instead of 404. The record is read BEFORE the delete (afterwards nothing
    links it to a live form any more) and removed AFTER the form delete succeeds, by its own
    record id. A failed form delete raises as before and touches no link."""
    from tools.procesio.dto.form import publicurl
    record, lookup_error = publicurl.lookup(client, args.id)
    client.request("DELETE", f"/api/FormTemplate/{args.id}")
    return {"deleted": True, "id": args.id,
            **publicurl.release(client, args.id, record, lookup_error)}


def _list_action(path: str, desc: str) -> ActionDef:
    def fn(client, args):
        r = client.get(path)
        items = r.get("pageItems") if isinstance(r, dict) and "pageItems" in r else r
        return {"count": len(items) if isinstance(items, list) else None, "items": items}
    return ActionDef(func=fn, add_args=add_profile_arg, needs_client=True, description=desc)


def _post_by_id_action(path_tpl: str, help_text: str, result_key: str) -> ActionDef:
    def fn(client, args):
        resp = client.post(path_tpl.format(id=args.id))
        return {result_key: True, "id": args.id, "result": resp}
    return ActionDef(func=fn, add_args=lambda p: _id_args(p, help_text), needs_client=True,
                     description=f"POST {path_tpl}.")


# -- verification oracles + import (bespoke bodies) ---------------------------

def validate_process(client, args) -> dict:
    """Run PROCESIO's own validator on an existing process (POST /api/Projects/validate
    with the flow DTO). An EMPTY 200 response means VALID; validation failures come back
    as an error list (surfaced whether the platform returns 200-with-errors or a 4xx)."""
    flow = processread.read_draft(client, args.id)
    flow = flow.get("flow") if isinstance(flow, dict) and "flow" in flow else flow
    try:
        res = client.post("/api/Projects/validate", flow)
    except ProcesioAPIError as e:
        det = e.details if isinstance(e.details, dict) else {"body": e.details}
        return {"id": args.id, "isValid": False, "errors": det.get("body", det)}
    empty = (not res) or (isinstance(res, dict) and list(res.keys()) == ["raw_text"] and not res["raw_text"])
    if empty:
        return {"id": args.id, "isValid": True, "errors": []}
    errs = (res.get("errors") or res.get("validationErrors")) if isinstance(res, dict) else None
    valid = res.get("isValid") if isinstance(res, dict) else None
    return {"id": args.id, "isValid": valid if valid is not None else (not errs), "errors": errs, "result": res}


def credential_test(client, args) -> dict:
    """Build a credential DTO from a config and run the live connection probe
    (POST /api/Credentials/test) WITHOUT saving it — the notes' 'connection oracle'."""
    from tools.procesio.dto.credential import builder as cb
    cfg = parse_json_arg(args.config, "config") if args.config else \
        json.loads(Path(args.config_file).read_text(encoding="utf-8"))
    ctx = cb.prepare_ctx(client, cfg)          # resolves the template (+ probes)
    dto = cb.build(cfg, ctx)
    res = client.post("/api/Credentials/test", dto)
    ok = isinstance(res, dict) and res.get("isSuccess") is True
    return {"tested": True, "isSuccess": ok, "result": res}


def credential_copy(client, args) -> dict:
    """Copy a credential into the --workspace-id workspace: test it there, then save it.

    GET /api/Credentials/{id} answers with every property in clear, so the values stay inside
    this call. They never reach a file, argv or the result, which is why the copy is an action
    and not a credential-get piped into a credential-create."""
    target = client.workspace_id
    if not target:
        raise UsageError("provide --workspace-id: the workspace that receives the copy")
    client.workspace_id = args.from_workspace_id
    src = client.get(f"/api/Credentials/{args.id}")
    client.workspace_id = target
    name = args.name or src.get("name")
    taken = client.get("/api/Credentials", query={"searchName": name, "pageNumber": 1, "pageItemCount": 50})
    for item in (taken.get("pageItems") or []) if isinstance(taken, dict) else []:
        if item.get("name") == name:
            raise UsageError(f"the target workspace already has a credential named {name!r} "
                             f"(id {item.get('gid') or item.get('id')}); pass --name to copy it under another one")
    # `label` (Web-Api v3.3) travels with the copy: without it the copy is missing from the
    # dropdown of every custom action that asks for credentials with that label.
    dto = {key: src.get(key) for key in ("properties", "gtid", "gtpid", "type", "status", "label")}
    dto.update(name=name, workspaceId=target)
    verdict = client.post("/api/Credentials/test", dto)
    if not (isinstance(verdict, dict) and verdict.get("isSuccess") is True):
        safe = verdict if isinstance(verdict, dict) else {}
        raise ProcesioAPIError(422, "the copy failed its connection test, nothing was saved",
                               {"state": safe.get("state"), "message": safe.get("message")})
    saved = client.post("/api/Credentials", dto)
    new_id = (saved.get("gid") or saved.get("id")) if isinstance(saved, dict) else None
    return {"copied": True, "id": new_id, "name": name, "from_workspace_id": args.from_workspace_id,
            "workspace_id": target, "tested": True}


def customaction_test(client, args) -> dict:
    """Run a single action in TEST mode and return its resolved result.

    Two ways to say what to test:
      --body / --body-file : a full DetailedTestAction request (power users).
      --action + --values  : friendly - the request is built from the live catalog
                             (a built-in action OR any custom action in the
                             workspace), binding each supplied input and every
                             output to a fresh test variable, exactly as the
                             designer's side-panel "Test" does.

    `POST /api/Actions/test` only STARTS the test and hands back a server-assigned
    test id; the result is produced asynchronously (the designer receives it over
    SignalR). This polls `GET /api/Actions/test/{id}` until it resolves and returns
    `{status, errorMessage, errorCode, testResult, variables}`. `testResult` maps
    each OUTPUT variable id to the value the action produced; `errorMessage` carries
    the action's exception text when it failed."""
    timeout = getattr(args, "timeout", None) or 60
    if args.body or args.body_file:
        body = parse_json_arg(args.body, "body") if args.body else \
            json.loads(Path(args.body_file).read_text(encoding="utf-8"))
    else:
        if not getattr(args, "action", None):
            raise UsageError("provide --body/--body-file, or --action (+ --values)")
        values = {}
        if getattr(args, "values", None):
            values = parse_json_arg(args.values, "values")
        elif getattr(args, "values_file", None):
            values = json.loads(Path(args.values_file).read_text(encoding="utf-8"))
        body = _build_test_request(client, args.action, values)
    return _run_test_action(client, body, timeout)


def _build_test_request(client, action_ref, values) -> dict:
    """Build a DetailedTestAction request from the live catalog. Each supplied input
    value and every output is bound to a fresh test variable (VariableDto Type 10
    for input, 30 for output), mirroring what the designer sends."""
    import uuid
    from tools.procesio.dto.process import builder as pb

    # Catalog = bundled built-ins + the workspace's custom actions (fast, scoped
    # fetch). This is what lets --action name ANY custom action in the workspace.
    try:
        rc = pb._fetch_custom_actions(client)
        custom = (rc.get("actions") if isinstance(rc, dict) else rc) or []
    except Exception:  # noqa: BLE001 - built-ins still resolve from the bundled catalog
        custom = []
    ctx = {"catalog": pb.catalog_index(extra=list(custom))}
    template = pb._resolve_template(str(action_ref), ctx)
    gtid = template.get("actionId") or template.get("id")

    props = pb._property_index(template)
    by_id = {}
    for prop in props.values():
        pid = prop.get("id")
        if pid:
            by_id[pid] = prop

    # map each supplied value (by label or id) to a property id
    want = {}
    for key, val in (values or {}).items():
        prop = props.get(str(key).strip().lower()) or by_id.get(str(key))
        if not prop:
            raise UsageError(
                f"test value {key!r} does not match any property of {action_ref!r}")
        want[prop["id"]] = val

    variables, parameters, test_values = [], [], []
    counter = 0
    for pid, prop in by_id.items():
        direction = prop.get("direction")
        dtid = prop.get("dataTypeId")
        name = prop.get("label") or pid
        if direction == 1:            # input: only bind what the caller supplied
            if pid not in want:
                continue
            if prop.get("type") == "credentials":
                # a process binds a credential as the instance id itself; a variable for it
                # has no data type and the test endpoint refuses it with a 400
                parameters.append({"TabPropertyId": pid, "Value": want[pid], "Variable": []})
                continue
            vid = str(uuid.uuid4())
            variables.append({"Id": vid, "DataType": dtid, "Type": 10, "Name": name,
                              "IsList": bool(prop.get("isList")), "IsError": False, "IsRequired": False})
            parameters.append({"TabPropertyId": pid, "Value": f"<%{counter}%>",
                               "Variable": [{"id": counter, "variableId": vid, "attribute": None}]})
            test_values.append({"VariableId": vid, "Value": want[pid], "Attribute": None})
            counter += 1
        elif direction == 3:          # output: bind so its value comes back in testResult
            vid = str(uuid.uuid4())
            variables.append({"Id": vid, "DataType": dtid, "Type": 30, "Name": name,
                              "IsList": bool(prop.get("isList")), "IsError": False, "IsRequired": False})
            parameters.append({"TabPropertyId": pid, "Value": f"<%{counter}%>",
                               "Variable": [{"id": counter, "variableId": vid, "attribute": None}]})
            counter += 1

    return {"variables": variables, "Gid": str(uuid.uuid4()),
            "Action": {"gtid": gtid, "parameters": parameters},
            "TestValues": test_values, "ConnectionId": None}


def _run_test_action(client, body, timeout) -> dict:
    """POST the test, then poll GET /api/Actions/test/{id} until it resolves."""
    import time
    started = client.post("/api/Actions/test", body,
                          read_timeout=min(int(timeout), 60) + 30, deadline=None)
    inst = started.get("testActionInstance") if isinstance(started, dict) else None
    gid = (inst or {}).get("gid") if isinstance(inst, dict) else None
    if not gid:                       # fall back to the request Gid if the shape differs
        gid = (body or {}).get("Gid")
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        time.sleep(3)
        try:
            g = client.get(f"/api/Actions/test/{gid}")
        except Exception:  # noqa: BLE001 - not ready yet (the result row 500s until written)
            continue
        last = g
        # Test-action terminal codes: 40 = done (result in testResult), 90 = failed
        # (errorMessage set); 50 is accepted defensively. errorMessage also ends it.
        if isinstance(g, dict) and (g.get("status") in (40, 50, 90) or g.get("errorMessage")):
            break
    result = last if isinstance(last, dict) else {}
    tr = result.get("testResult")
    if isinstance(tr, str):
        try:
            tr = json.loads(tr)
        except Exception:  # noqa: BLE001 - leave it as the raw string
            pass
    return {"tested": True, "gid": gid, "status": result.get("status"),
            "errorMessage": result.get("errorMessage"), "errorCode": result.get("errorCode"),
            "testResult": tr, "variables": result.get("variables")}


def webhook_launch(client, args) -> dict:
    """Fire a webhook-triggered process with a payload (POST /api/Webhooks/launch/{id})."""
    payload = parse_json_arg(args.payload, "payload") if args.payload else None
    return {"launched": True, "id": args.id,
            "result": client.post(f"/api/Webhooks/launch/{args.id}", payload)}


# `POST /api/Transport/import` takes SEVEN required boolean headers, one per
# entity category plus the overwrite switch. They default to including
# everything, because a pack is normally imported whole and a silently skipped
# category is the failure this endpoint is worst at reporting.
_IMPORT_FLAGS = {
    "override_data": "overrideData",
    "data_types": "importDataTypes",
    "flows": "importFlows",
    "credentials": "importCredentials",
    "documents": "importDocuments",
    "forms": "importForms",
    "data_stores": "importDataStores",
}


def import_bundle(client, args) -> dict:
    """Import components from a .procesio bundle (POST /api/Transport/import,
    multipart). Mirrors the curated `export`.

    ⚠ TWO THINGS THIS ENDPOINT IS UNFORGIVING ABOUT, both learned the hard way:

    * the file part is named **`importedData`**, not `file`. A wrongly named
      part is not reported as such.
    * the seven boolean headers are **required** (`[FromHeader]` value types).
      Omitting them is a malformed request.

    ⚠ AND IT ANSWERS `403 Forbidden` WITH THE BODY `MIGRATE` ON *ANY* ERROR -
    a malformed request and a genuine permission failure are indistinguishable
    from the response alone. It also requires `Workspace:Admin`. So the result
    below ECHOES the headers that were sent: without that, a 403 cannot be read
    against the request that caused it, and the obvious reading ("we lack the
    permission") may simply be wrong.
    """
    path = Path(args.file)
    if not path.is_file():
        raise UsageError(f"bundle file not found: {args.file}")
    data = path.read_bytes()
    headers = {}
    for dest, wire in _IMPORT_FLAGS.items():
        off = getattr(args, "no_" + dest, False)
        headers[wire] = "false" if off else "true"
    try:
        resp = client.request_multipart(
            "/api/Transport/import",
            files={"importedData": (path.name, data,
                                    "application/octet-stream")},
            headers=headers)
    except ProcesioAPIError as e:
        # surface the request alongside the opaque refusal
        raise ProcesioAPIError(
            getattr(e, "status", None) or 0,
            "import failed. ⚠ This endpoint returns 403/MIGRATE on ANY error, "
            "including a malformed request, and requires Workspace:Admin — a "
            "403 here is not by itself evidence of a permission problem",
            {"headers_sent": headers, "file": path.name,
             "bytes": len(data), "underlying": str(e)[:300]}) from e
    return {"imported": True, "file": path.name, "bytes": len(data),
            "headers_sent": headers, "result": resp}


def _import_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--file", type=fileroot.arg, required=True,
                   help="path to the .procesio bundle to import")
    for dest, wire in _IMPORT_FLAGS.items():
        p.add_argument("--no-" + dest.replace("_", "-"),
                       dest="no_" + dest, action="store_true",
                       help="send %s=false (default true)" % wire)


def _cred_test_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--config", help="credential config as a JSON object")
    p.add_argument("--config-file", type=fileroot.arg, dest="config_file", help="path to a credential JSON config file")


def _cred_copy_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="credential id in the source workspace")
    p.add_argument("--from-workspace-id", dest="from_workspace_id", required=True,
                   help="workspace that holds the credential (--workspace-id receives the copy)")
    p.add_argument("--name", help="name of the copy (default: the source credential's name)")


def _ca_test_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--action",
                   help="action to test, by name or template id (built-in or a "
                        "workspace custom action); the request is built from the catalog")
    p.add_argument("--values",
                   help="input values as a JSON object {property label or id: value}")
    p.add_argument("--values-file", type=fileroot.arg, dest="values_file",
                   help="path to the input-values JSON")
    p.add_argument("--timeout", type=int, default=60,
                   help="seconds to poll for the result (default 60)")
    p.add_argument("--body", help="full DetailedTestAction request as a JSON object")
    p.add_argument("--body-file", type=fileroot.arg, dest="body_file", help="path to the request JSON")


def _launch_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="webhook id")
    p.add_argument("--payload", help="JSON payload to send to the webhook")


def _toggle_args(p: argparse.ArgumentParser) -> None:
    _id_args(p, "process (project) id")
    p.add_argument("--state", required=True, choices=["true", "false"],
                   help="target state: true activates, false deactivates (sent as the "
                        "`state` header the endpoint reads; it is a setter, not a toggle)")


def _read_active(client, pid: str):
    """The ONLY trustworthy activation read: the `active` field of the list projection.

    Best-effort by design - a process past page 1 of a large workspace is simply not
    found, and that has to read as "unknown" rather than "inactive".
    """
    try:
        listing = client.get("/api/Projects") or {}
        row = next((p for p in (listing.get("pageItems") or [])
                    if str(p.get("id")) == str(pid)), None)
        return row.get("active") if row is not None else None
    except Exception:  # noqa: BLE001 - advisory read; never mask the caller's own call
        return None


def toggle_activation(client, args) -> dict:
    """Set a process's activation state (PATCH /api/Projects/{id}/toggle-activation).

    Despite the endpoint's name this is a SETTER, not a toggle. It reads the target
    state from a `state` REQUEST HEADER - `state: true` activates, `state: false`
    deactivates - and the header is the only way to say which you want: the path
    carries the id, the body is `{}`, and nothing else in the request differs between
    the two directions.

    Called without the header it deactivates every time while answering
    `{"value": null, "errors": []}`, which is what this action used to do: it looked
    like an endpoint that could only ever turn things off. It was our omission, not a
    platform defect. The designer sends the header on both directions, which is how
    the two behaviours were finally told apart.

    The response is the same either way and reports nothing, so the state is still read
    back from the list-processes projection - the only trustworthy source for `active`
    (`GET /api/Projects/{id}.status` is a different field). `changed` compares the two
    reads rather than trusting the echo, and stays None when the process cannot be
    found in the projection, because unknown must not read as "did not change".
    """
    want = str(getattr(args, "state", "") or "").strip().lower()
    if want not in ("true", "false"):
        raise UsageError("--state is required and must be true or false: "
                         "the endpoint sets the state, it does not flip it")
    target = want == "true"
    before = _read_active(client, args.id)
    patch = client.request("PATCH", f"/api/Projects/{args.id}/toggle-activation",
                           body={}, headers={"state": want})
    active = _read_active(client, args.id)
    out = {"id": args.id, "requested": target, "active": active,
           "active_before": before, "patch_result": patch,
           "changed": None if (before is None or active is None) else before != active}
    if active is None:
        out["warning"] = (
            "could not confirm activation from the list-processes projection; the PATCH "
            "response is NOT a reliable signal (it reports success either way) - verify "
            "in the designer or re-run list-processes and read `active`.")
    elif active is not target:
        out["warning"] = (
            f"asked for active={target} but the process reads active={active} after the "
            "call, and the endpoint reported success. Verify in the designer.")
    return out


ACTIONS = {
    # -- get by id (parity with get-process) --
    "form-get": _get_action("/api/FormTemplate/{id}", "form template id"),
    "document-get": _get_action("/api/DocumentTemplate/{id}", "document template id"),
    "webhook-get": _get_action("/api/Webhooks/{id}", "webhook id"),
    "credential-get": _get_action("/api/Credentials/{id}", "credential id"),
    # -- delete by id (teardown parity) --
    "process-delete": _delete_action("/api/Projects/{id}", "process (project) id"),
    "form-delete": ActionDef(
        func=form_delete, add_args=lambda p: _id_args(p, "form template id"), needs_client=True,
        description="Delete a form template (DELETE /api/FormTemplate/{id}) and its public link. "
                    "The form delete leaves the form's custom URL record behind (its slug stays "
                    "taken and its tiny URL answers 400), so the record is read first and deleted "
                    "by its own id after the form is gone, then read back. Reports "
                    "`custom_url_deleted`, the removed `custom_url` {id, url, tinyUrl}, and "
                    "`custom_url_reason` when nothing was removed; a form with no link is a no-op, "
                    "and a `warning` says when the slug may still be reserved."),
    "document-delete": _delete_action("/api/DocumentTemplate/{id}", "document template id"),
    "webhook-delete": _delete_action("/api/Webhooks/{id}", "webhook id"),
    "credential-delete": _delete_action("/api/Credentials/{id}", "credential id"),
    # -- list (parity with list-processes / list-datatypes) --
    "form-list": _list_action("/api/FormTemplate/all/basic", "List forms (GET /api/FormTemplate/all/basic)."),
    "document-list": _list_action("/api/DocumentTemplate", "List documents (GET /api/DocumentTemplate)."),
    # -- duplicate / activation --
    "form-duplicate": _post_by_id_action("/api/FormTemplate/{id}/duplicate", "form template id", "duplicated"),
    "process-toggle-activation": ActionDef(
        func=toggle_activation,
        add_args=_toggle_args, needs_client=True,
        description="Activate or deactivate a process (PATCH /api/Projects/{id}/toggle-activation). "
                    "--state true|false is REQUIRED: despite its name the endpoint is a setter, "
                    "and it reads the target from a `state` request header - called without it, it "
                    "deactivates every time while reporting success. The response says nothing "
                    "either way, so this reads `active` before and after from the list-processes "
                    "projection and warns when the result is not what was asked for."),
    # -- verification oracles --
    "process-validate": ActionDef(
        func=validate_process, add_args=lambda p: _id_args(p, "process (project) id"), needs_client=True,
        description="Validate a process with PROCESIO's own validator (POST /api/Projects/validate)."),
    "credential-test": ActionDef(
        func=credential_test, add_args=_cred_test_args, needs_client=True,
        description="Live-test a credential config without saving it (POST /api/Credentials/test)."),
    "credential-copy": ActionDef(
        func=credential_copy, add_args=_cred_copy_args, needs_client=True,
        description="Copy a credential from another workspace into --workspace-id. The copy must pass "
                    "its connection test before it is saved, and a name already taken in the target is "
                    "refused. Property values stay in memory: they reach no file, argument or output."),
    "customaction-test": ActionDef(
        func=customaction_test, add_args=_ca_test_args, needs_client=True,
        description="Run a single action in TEST mode and return its resolved result (--action + "
                    "--values builds the request from the catalog, incl. a workspace custom "
                    "action; or pass --body). Polls GET /api/Actions/test/{id}; returns status, "
                    "errorMessage and testResult."),
    "webhook-launch": ActionDef(
        func=webhook_launch, add_args=_launch_args, needs_client=True,
        description="Fire a webhook-triggered process with a payload (POST /api/Webhooks/launch/{id})."),
    "import": ActionDef(
        func=import_bundle, add_args=_import_args, needs_client=True,
        description="Import components from a .procesio bundle (POST /api/Transport/import); mirrors export."),
}
