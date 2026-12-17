"""Run a process THROUGH A FORM, the way a browser submission does.

Why this exists (and why it is not the same as `run-process-with-file`): a form and the
process behind it are assembled separately, and nothing in the process API asserts that the
two agree. A form whose submit button is wired to nothing, or whose input reaches the engine
but is never consumed, passes every process-side assertion ever written. Both defects have
shipped. Exercising the FORM surface is what catches them.

The FormProcess controller is the public front-end route (anonymous, scoped entirely by the
`formTemplateWorkspaceId` header). The sequence mirrors the process side:

    publish (metadata only) -> upload each file (multipart) -> launch -> read variables

Two mechanics the generated `<method>-<path>` actions cannot reach, which is why this is a
curated handler: every call needs the `formTemplateWorkspaceId` header, and the file upload
is `multipart/form-data` with the field name `package`.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import time
import uuid

from tools._lib import fileroot
from tools._lib.io import log
from tools.procesio.actiondef import ActionDef
from tools.procesio.client import parse_json_arg
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.handlers.common import add_profile_arg, upload_retrying_lock

_TERMINAL = {6, 40, 50}
_LABEL = {1: "starting", 6: "stopped", 40: "finished_with_errors", 50: "finished"}


def _json_call(client, method, path, *, query=None, body=None, headers=None, timeout=None):
    """A JSON request that can carry extra headers. client.request() cannot, and these
    endpoints are addressed by header, so everything here goes through request_bytes.
    `timeout` is passed on only when set, so the default stays request_bytes' own."""
    extra = {"timeout": timeout} if timeout is not None else {}
    status, raw, _ = client.request_bytes(method, path, query=query, body=body,
                                          headers=headers, **extra)
    text = (raw or b"").decode("utf-8", "replace").strip()
    parsed = None
    if text:
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = text
    if 200 <= status < 300:
        return parsed
    raise ProcesioAPIError(status, f"HTTP {status}",
                           parsed if isinstance(parsed, dict) else {"body": parsed})


def _instance_id(resp):
    """The published instance id, wherever this manager-defined shape puts it."""
    if isinstance(resp, str) and resp.count("-") == 4:
        return resp
    if isinstance(resp, dict):
        for k in ("id", "instanceId", "instanceID", "flowInstanceId"):
            v = resp.get(k)
            if isinstance(v, str) and v:
                return v
        flows = resp.get("flows")
        if isinstance(flows, list) and flows and isinstance(flows[0], dict):
            v = flows[0].get("id")
            if v:
                return v
        for key in ("result", "value", "data", "instance"):
            inner = resp.get(key)
            if isinstance(inner, (dict, str)):
                got = _instance_id(inner)
                if got:
                    return got
    return None


ZERO_WORKSPACE = "00000000-0000-0000-0000-000000000000"


def _form_workspace(client, args) -> tuple[str, str]:
    """(the workspace the FormProcess calls are scoped to, where it came from).

    Every FormProcess call carries it in the `formTemplateWorkspaceId` header, and it has to
    be the FORM's own workspace. `--workspace-id` wins when given. Otherwise the form is read
    and its `workspaceId` used; a form in a personal workspace reports all zeros (or nothing),
    and all zeros is what the header then takes. Only when the form cannot be read does the
    profile's workspace stand in, and with neither the call is refused before anything runs."""
    if args.workspace_id:
        return args.workspace_id, "--workspace-id"
    try:
        form = client.get(f"/api/FormTemplate/{args.form_id}")
    except ProcesioAPIError as e:
        fallback = (client.profile or {}).get("workspace_id")
        if fallback:
            log(f"could not read form {args.form_id} ({e}); using the profile's workspace")
            return fallback, "profile (the form could not be read)"
        raise UsageError(
            f"could not read form {args.form_id} to learn its workspace ({e}). FormProcess is "
            f"scoped by the formTemplateWorkspaceId header: pass --workspace-id (all zeros, "
            f"{ZERO_WORKSPACE}, for a form in a personal workspace)") from e
    if isinstance(form, dict) and isinstance(form.get("result"), dict):
        form = form["result"]
    if not isinstance(form, dict) or "workspaceId" not in form:
        # a read that does not say: the old rule (the profile's workspace), else refuse
        fallback = (client.profile or {}).get("workspace_id")
        if fallback:
            return fallback, "profile (the form read carries no workspaceId)"
        raise UsageError(f"the read of form {args.form_id} carries no workspaceId; pass "
                         f"--workspace-id (all zeros, {ZERO_WORKSPACE}, for a personal "
                         f"workspace)")
    ws = form.get("workspaceId")
    if not ws or ws == ZERO_WORKSPACE:
        return ZERO_WORKSPACE, "form (personal workspace)"
    return ws, "form"


def run_form_with_files(client, args) -> dict:
    form_id = args.form_id
    process_id = args.process_id
    ws, ws_source = _form_workspace(client, args)
    hdr = {"formTemplateWorkspaceId": ws}

    payload = parse_json_arg(args.payload, "payload") if args.payload else {}
    if not isinstance(payload, dict):
        raise UsageError("--payload must be a JSON object")

    # File inputs are staged as METADATA ONLY at publish; the bytes follow per file.
    staged = []
    for spec in (args.file or []):
        if "=" not in spec:
            raise UsageError(f"--file must be VARNAME=PATH, got {spec!r}")
        var, path = spec.split("=", 1)
        var, path = var.strip(), path.strip()
        if not os.path.isfile(path):
            raise UsageError(f"file not found for {var}: {path}")
        size = os.path.getsize(path)
        name = os.path.basename(path)
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        fid = str(uuid.uuid4())
        staged.append({"var": var, "path": path, "name": name, "size": size,
                       "mime": mime, "file_id": fid})
        payload[var] = {"path": "", "size": size, "mimeType": mime,
                        "name": name, "id": fid, "hash": ""}

    log(f"publishing through form {form_id}")
    pub = _json_call(client, "POST",
                     f"/api/FormProcess/{form_id}/{process_id}/publish",
                     body=payload, headers=hdr)
    inst = _instance_id(pub)
    if not inst:
        raise ProcesioAPIError(0, "form publish returned no instance id",
                               {"response": pub})
    log(f"instance {inst}")

    for f in staged:
        with open(f["path"], "rb") as fh:
            content = fh.read()
        upload_retrying_lock(
            client, f"/api/FormProcess/{form_id}/{inst}/upload",
            files={"package": (f["name"], content, f["mime"])},
            headers={"flowTemplateId": process_id, "variableName": f["var"],
                     "fileId": f["file_id"], "formTemplateWorkspaceId": ws}, log=log)
        log(f"uploaded {f['name']} ({f['size']} bytes) -> {f['var']}")

    # The launch route's second path segment is documented as processTemplateId, but the
    # body already carries flowTemplateId, so on the process side that slot is the INSTANCE.
    # Try the instance first and fall back, rather than guessing which the platform means.
    body = {"connectionId": None, "flowTemplateId": process_id}
    query = {"runSynchronous": "true" if args.synchronous else "false",
             "secondsTimeOut": args.timeout}
    launched, used = None, None
    for seg in (inst, process_id):
        try:
            launched = _json_call(client, "POST",
                                  f"/api/FormProcess/{form_id}/{seg}/launch",
                                  query=query, body=body, headers=hdr)
            used = seg
            break
        except ProcesioAPIError as e:
            if seg == process_id:
                raise
            log(f"launch with instance in path failed ({e}); retrying with template")
    log(f"launched (path segment used: {'instance' if used == inst else 'template'})")

    variables, status = None, None
    deadline = time.time() + max(int(args.timeout or 60), 5)
    while time.time() < deadline:
        try:
            variables = _json_call(
                client, "GET",
                f"/api/FormProcess/{form_id}/{process_id}/{inst}/variables",
                headers=hdr)
        except ProcesioAPIError:
            variables = None
        status = None
        if isinstance(variables, dict):
            for k in ("status", "instanceStatus"):
                if isinstance(variables.get(k), int):
                    status = variables[k]
            inner = variables.get("instance")
            if isinstance(inner, dict) and isinstance(inner.get("status"), int):
                status = inner["status"]
        if status in _TERMINAL or not args.synchronous:
            break
        time.sleep(3)

    # The variables endpoint returns flow-variable DEFINITIONS and carries the runtime value
    # in `defaultValue`, not `value`. Flatten to {name: value} so callers cannot misread an
    # empty `value` key as "the form produced nothing" -- which is exactly the false negative
    # this action exists to prevent.
    flat = {}
    if isinstance(variables, dict):
        for item in (variables.get("variables") or []):
            if isinstance(item, dict) and item.get("name"):
                flat[item["name"]] = item.get("defaultValue")

    return {"form_id": form_id, "process_id": process_id, "instance_id": inst,
            "workspace_id": ws, "workspace_source": ws_source,
            "launch_path_segment": "instance" if used == inst else "template",
            "files": [{"variable": f["var"], "name": f["name"], "size": f["size"]}
                      for f in staged],
            "status": status, "status_label": _LABEL.get(status, str(status)),
            "variable": flat, "variables": variables, "launch": launched}


def _args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--form-id", dest="form_id", required=True, help="form template id")
    p.add_argument("--process-id", dest="process_id", required=True,
                   help="process (flow template) id the form submits to")
    p.add_argument("--file", type=fileroot.keyed_arg, action="append",
                   help="VARNAME=PATH for a File input variable (repeatable)")
    p.add_argument("--payload", help="non-file input variables as a JSON object")
    p.add_argument("--synchronous", action="store_true", default=True,
                   help="wait for the flow to finish (default)")
    p.add_argument("--no-synchronous", dest="synchronous", action="store_false",
                   help="fire and forget")
    p.add_argument("--timeout", type=int, default=120,
                   help="synchronous wait, seconds (default 120)")


# ---------------------------------------------------------------------------
# formprocess-bench: time a process through the FormProcess routes, the way a page
# that calls processes from its own code does (publish, then a synchronous launch).
# ---------------------------------------------------------------------------

def _pct(values, q):
    """Nearest-rank percentile of a list of numbers (None for an empty list)."""
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round(q / 100.0 * len(ordered) + 0.5)) - 1))
    return ordered[k]


def _stats(values):
    if not values:
        return None
    return {"n": len(values), "min": round(min(values), 1), "p50": round(_pct(values, 50), 1),
            "p90": round(_pct(values, 90), 1), "max": round(max(values), 1),
            "mean": round(sum(values) / len(values), 1)}


def _anon_call(client, method, path, *, query=None, body=None, headers=None, timeout=120):
    """The same call with NO session: no cookie, no workspaceid, only the headers a
    browser on a public page would send. Answers (status, parsed body)."""
    import requests
    from tools.procesio import config
    url = f"{config.web_base(client.profile)}{path}"
    hdrs = {"User-Agent": "Mozilla/5.0", "Accept": "application/json",
            "x-version": config.api_version(client.profile)}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    resp = requests.request(method, url, params={k: v for k, v in (query or {}).items()
                                                  if v is not None},
                            json=body, headers=hdrs, timeout=timeout)
    text = (resp.content or b"").decode("utf-8", "replace").strip()
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        parsed = text
    return resp.status_code, parsed, len(resp.content or b"")


def _auth_call(client, method, path, *, query=None, body=None, headers=None, timeout=120):
    status, raw, _ = client.request_bytes(method, path, query=query, body=body,
                                          headers=headers, timeout=timeout)
    text = (raw or b"").decode("utf-8", "replace").strip()
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        parsed = text
    return status, parsed, len(raw or b"")


def _fill_payload(payload: dict, specs) -> dict:
    """--fill VAR=N puts a string of N ASCII characters in VAR (input-size tests)."""
    for spec in (specs or []):
        if "=" not in spec:
            raise UsageError(f"--fill must be VAR=CHARS, got {spec!r}")
        var, n = spec.split("=", 1)
        try:
            count = int(n)
        except ValueError as e:
            raise UsageError(f"--fill size must be an integer, got {n!r}") from e
        payload[var.strip()] = "x" * count
    return payload


def _one_run(client, args, ws, payload, call):
    hdr = {"formTemplateWorkspaceId": ws}
    out = {"ok": False}
    t0 = time.perf_counter()
    st, pub, _ = call(client, "POST", f"/api/FormProcess/{args.form_id}/{args.process_id}/publish",
                      body=payload, headers=hdr, timeout=args.timeout + 30)
    t1 = time.perf_counter()
    out["publish_status"] = st
    out["publish_ms"] = (t1 - t0) * 1000
    inst = _instance_id(pub) if 200 <= st < 300 else None
    if not inst:
        out["error"] = {"stage": "publish", "status": st,
                        "body": (json.dumps(pub)[:300] if pub is not None else None)}
        out["total_ms"] = out["publish_ms"]
        return out
    body = {"connectionId": None, "flowTemplateId": args.process_id}
    query = {"runSynchronous": "true", "secondsTimeOut": args.timeout}
    st2, launched, nbytes = call(client, "POST", f"/api/FormProcess/{args.form_id}/{inst}/launch",
                                 query=query, body=body, headers=hdr, timeout=args.timeout + 30)
    t2 = time.perf_counter()
    out.update({"launch_status": st2, "launch_ms": (t2 - t1) * 1000,
                "total_ms": (t2 - t0) * 1000, "response_bytes": nbytes, "instance_id": inst})
    if 200 <= st2 < 300:
        out["ok"] = True
        out["response"] = launched
    else:
        out["error"] = {"stage": "launch", "status": st2,
                        "body": (json.dumps(launched)[:300] if launched is not None else None)}
    return out


def formprocess_bench(client, args) -> dict:
    """Run one process N times through the FormProcess routes and report timings."""
    from concurrent.futures import ThreadPoolExecutor
    if args.runs < 1 or args.concurrency < 1:
        raise UsageError("--runs and --concurrency must be at least 1")
    ws, ws_source = _form_workspace(client, args)
    payload = parse_json_arg(args.payload, "payload") if args.payload else {}
    if not isinstance(payload, dict):
        raise UsageError("--payload must be a JSON object")
    payload = _fill_payload(payload, args.fill)
    call = _anon_call if args.anonymous else _auth_call
    for _ in range(max(0, args.warmup)):
        _one_run(client, args, ws, payload, call)
    if args.concurrency == 1:
        results = [_one_run(client, args, ws, payload, call) for _ in range(args.runs)]
    else:
        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            results = list(pool.map(lambda _i: _one_run(client, args, ws, payload, call),
                                    range(args.runs)))
    ok = [r for r in results if r.get("ok")]
    sample = None
    if ok:
        resp = ok[0].get("response")
        text = json.dumps(resp, ensure_ascii=False) if resp is not None else ""
        sample = text if len(text) <= args.sample_chars else text[:args.sample_chars] + "..."
    errors = [r["error"] for r in results if r.get("error")][:5]
    return {"form_id": args.form_id, "process_id": args.process_id, "workspace_id": ws,
            "workspace_source": ws_source, "anonymous": bool(args.anonymous),
            "runs": args.runs, "concurrency": args.concurrency, "warmup": args.warmup,
            "payload_chars": len(json.dumps(payload)),
            "ok": len(ok), "failed": len(results) - len(ok),
            "statuses": sorted({(r.get("publish_status"), r.get("launch_status")) for r in results},
                               key=str),
            "publish_ms": _stats([r["publish_ms"] for r in results if "publish_ms" in r]),
            "launch_ms": _stats([r["launch_ms"] for r in ok]),
            "total_ms": _stats([r["total_ms"] for r in ok]),
            "response_bytes": _stats([r["response_bytes"] for r in ok]),
            "errors": errors, "sample_response": sample}


def _bench_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--form-id", dest="form_id", required=True, help="form template id")
    p.add_argument("--process-id", dest="process_id", required=True,
                   help="process (flow template) id to run through the form routes")
    p.add_argument("--payload", help="input variables as a JSON object")
    p.add_argument("--fill", action="append",
                   help="VAR=CHARS: put a string of CHARS characters in VAR (repeatable)")
    p.add_argument("--runs", type=int, default=10, help="measured runs (default 10)")
    p.add_argument("--concurrency", type=int, default=1, help="parallel runs (default 1)")
    p.add_argument("--warmup", type=int, default=1, help="unmeasured runs first (default 1)")
    p.add_argument("--anonymous", action="store_true",
                   help="send the calls with NO PROCESIO session (no cookie, no workspaceid)")
    p.add_argument("--timeout", type=int, default=60,
                   help="secondsTimeOut of the synchronous launch (default 60)")
    p.add_argument("--sample-chars", dest="sample_chars", type=int, default=600,
                   help="characters of the first successful response to return (default 600)")


ACTIONS = {
    "run-form-with-files": ActionDef(
        func=run_form_with_files, add_args=_args, needs_client=True,
        description="Submit a form the way a browser does: publish -> upload files -> "
                    "launch -> read variables, through the public FormProcess endpoints. "
                    "Proves the form's own input/output maps carry values. The calls are "
                    "scoped to the FORM's workspace (the formTemplateWorkspaceId header): "
                    "--workspace-id when given, else read from the form, all zeros for a "
                    "personal workspace; the answer says which under `workspace_source`.",
    ),
    "formprocess-bench": ActionDef(
        func=formprocess_bench, add_args=_bench_args, needs_client=True,
        description="Time a process through the FormProcess routes the way a page that calls "
                    "processes from its own code does: publish, then a synchronous launch, N "
                    "times (optionally in parallel). Reports publish/launch/total ms "
                    "(min/p50/p90/max), response sizes, HTTP statuses and a sample answer. "
                    "--anonymous sends the calls with no PROCESIO session, to test whether a "
                    "private form's processes can be started from outside; --fill VAR=CHARS "
                    "builds large inputs for size tests.",
    ),
}
