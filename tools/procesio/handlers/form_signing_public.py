"""Public signing envelopes: run the signing lifecycle for an OUTSIDE signer (no PROCESIO account).

A public form's `document-signing` element can have an envelope prepared and sent entirely over the
API, anonymously, before the signer opens anything (measured on Main-PROD 2026-11-29,
FORM-DEV-GUIDE/11-DOCUMENT-SIGNING.md "Public signers and external parties"):

    form-signing-public-create   POST api/form/signing/public/envelope        multipart, anonymous
                                 (+ PUT .../public/envelope/{id} {rowVersion, spots, parties: []})
    form-signing-public-submit   POST api/Form                                anonymous
    form-signing-public-send     POST .../public/envelope/{id}/send?formId=&rowVersion=
    form-signing-public-start    create, submit and send in order, stopping at the first failure
    form-signing-public-status   GET  api/form/signing/envelope/{id}          the OWNER's session
    form-signing-public-void     DELETE api/Form/{submission}                 the OWNER's session

Why the generated endpoint actions cannot do it: they send the signed-in session, and a public route
called with a session answers 404, code 710; and the multipart public create is not covered.

THE ACCESS TOKEN. The create answers `{envelope, accessToken}`. The token comes back ONCE (43
characters, stored hashed by the server, valid 14 days), every later public call needs it in the
`x-signing-token` header, and whoever holds it signs. So it goes straight into Windows Credential
Manager as `agents-and-tools:procesio:signing-token-<envelope id>` and never appears in stdout,
stderr or an error's details; outputs name the credential target instead. Losing it means a new
envelope.

What is NOT here: the signer's own steps. There is no public decline route (it answers a bare 401),
and signing belongs to whoever holds the token.
"""
from __future__ import annotations

import argparse
import json
import re
import uuid
from pathlib import Path

from tools._lib import fileroot
from tools._lib import creds
from tools.procesio import config
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import (ProcesioAPIError, SigningIncomplete, SigningTokenMissing,
                                   UsageError)
from tools.procesio.handlers.common import add_profile_arg
from tools.procesio.handlers.form_code import _fetch
from tools.procesio.handlers.form_signing import _read_pdf

TOOL = "procesio"
PUBLIC = "/api/form/signing/public/envelope"
OWNER = "/api/form/signing/envelope"
SIGNING_TYPE = "document-signing"
_GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
# Request headers that carry a signed-in identity. A public call holding one is refused by the
# server (404, code 710), so the tool refuses it first.
_IDENTITY_HEADERS = {"authorization", "cookie", "key", "value", "apikey", "workspaceid"}
_UA = "Mozilla/5.0 (procesio-cli public signing)"


def token_secret(envelope_id: str) -> str:
    return f"signing-token-{str(envelope_id).lower()}"


def token_target(envelope_id: str) -> str:
    return f"agents-and-tools:{TOOL}:{token_secret(envelope_id)}"


def _store_token(envelope_id: str, token: str) -> str:
    creds.set_secret(TOOL, token_secret(envelope_id), token)
    return token_target(envelope_id)


def _token(envelope_id: str) -> str:
    tok = creds.get_optional(TOOL, token_secret(envelope_id))
    if not tok:
        raise SigningTokenMissing(
            f"no signing token stored for envelope {envelope_id} "
            f"({token_target(envelope_id)}). The token is returned once, by "
            f"form-signing-public-create; without it the envelope cannot be sent or signed, "
            f"and a new envelope is the only way on.", {"credential": token_target(envelope_id)})
    return tok


# --- anonymous HTTP -------------------------------------------------------------------------

def _anon_session():
    """A fresh session: no cookie jar shared with the signed-in client. Tests replace this."""
    import requests
    return requests.Session()


class Anonymous:
    """HTTP to the client's environment with NO identity: no cookies, no API key, no workspace
    header. Built from the client only for its base URL and API version."""

    def __init__(self, client, session=None):
        self.base = config.web_base(client.profile)
        self.version = config.api_version(client.profile)
        self.session = session if session is not None else _anon_session()
        # no .netrc / environment credentials: they would add an identity _refuse_identity
        # cannot see
        self.session.trust_env = False

    def call(self, method: str, path: str, *, token: str | None = None, json_body=None,
             files=None, data=None, params=None):
        headers = {"Accept": "application/json", "x-version": self.version, "User-Agent": _UA}
        if token:
            headers["x-signing-token"] = token
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        _refuse_identity(self.session, headers)
        # No redirects: the token is a custom header, which a redirect would carry to any host.
        resp = self.session.request(method, self.base + path, params=params, json=json_body,
                                    files=files, data=data, headers=headers, timeout=120,
                                    allow_redirects=False)
        # A cookie the server sets (a load balancer's affinity cookie) is not an identity we
        # sent; drop it so the next public call goes out as anonymous as this one.
        jar = getattr(self.session, "cookies", None)
        if jar is not None and hasattr(jar, "clear"):
            jar.clear()
        status = int(getattr(resp, "status_code", 0) or 0)
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001 - a bare 401 has no body
            body = {"raw_text": (getattr(resp, "text", "") or "")[:500]}
        if 200 <= status < 300:
            return body
        details = body if isinstance(body, dict) else {"body": body}
        hint = (" The x-signing-token was refused: wrong, or past its 14 days." if status == 401
                and token else "")
        raise ProcesioAPIError(status, f"public signing call {method} {path} answered HTTP "
                                       f"{status}.{hint}", details)


def _refuse_identity(session, headers: dict) -> None:
    carried = sorted(k for k in headers if k.lower() in _IDENTITY_HEADERS)
    jar = getattr(session, "cookies", None)
    if carried or (jar is not None and len(jar)):
        raise UsageError(
            "a public signing call must be anonymous: it carried "
            f"{', '.join(carried) or 'session cookies'}, and the server answers a public route "
            "called with a session with 404, code 710. Nothing was sent.")


# --- reading the form and the envelope ------------------------------------------------------

def _signing_element(form: dict, ref: str | None) -> dict:
    els = [e for e in (form.get("data") or {}).get("elements") or []
           if e.get("type") == SIGNING_TYPE]
    if not els:
        raise UsageError(f"form {form.get('id')} has no {SIGNING_TYPE} element")
    if ref:
        for e in els:
            names = {c.get("value") for c in e.get("configs") or [] if c.get("key") in ("name", "id")}
            if str(e.get("id")).lower() == str(ref).lower() or ref in names:
                return e
        raise UsageError(f"no {SIGNING_TYPE} element {ref!r} on the form; it has: "
                         + ", ".join(_label(e) for e in els))
    if len(els) > 1:
        raise UsageError(f"the form has {len(els)} {SIGNING_TYPE} elements; name one with "
                         f"--element-id: " + ", ".join(_label(e) for e in els))
    return els[0]


def _label(element: dict) -> str:
    name = next((c.get("value") for c in element.get("configs") or [] if c.get("key") == "name"),
                None)
    return f"{name!r} ({element.get('id')})" if name else str(element.get("id"))


def _check_public(form: dict) -> None:
    """An anonymous create needs the form public, published and enabled; otherwise the server
    refuses it without saying which of the three is missing."""
    problems = []
    if form.get("isPrivate"):
        problems.append("private (form-update --is-private false)")
    if form.get("status") not in (1, "1", None):
        problems.append("not published (form-update --status 1)")
    if form.get("state") is False:
        problems.append("disabled (form-update --state true)")
    if problems:
        raise UsageError(f"form {form.get('id')} cannot take a public envelope: it is "
                         + "; ".join(problems))


def _envelope_of(body) -> dict:
    env = body.get("envelope") if isinstance(body, dict) else None
    env = env if isinstance(env, dict) else body
    if not isinstance(env, dict) or not env.get("id"):
        raise UsageError(f"the signing service answered without an envelope: {_safe(body)}")
    return env


def _safe(body) -> str:
    """A response for an error message, with any token removed."""
    if isinstance(body, dict):
        body = {k: v for k, v in body.items() if k.lower() != "accesstoken"}
    return json.dumps(body, ensure_ascii=False, default=str)[:400]


def _hash(env: dict, key: str):
    doc = env.get("document") if isinstance(env.get("document"), dict) else {}
    return env.get(key) or doc.get(key)


def _summary(env: dict) -> dict:
    return {
        "envelope_id": env.get("id"),
        "status": env.get("status"),
        "row_version": env.get("rowVersion"),
        "sent_on": env.get("sentOn"),
        "expires_on": env.get("expiresOn"),
        "completed_on": env.get("completedOn"),
        "original_hash": _hash(env, "originalHash"),
        "current_hash": _hash(env, "currentHash"),
        "signed_file_id": _hash(env, "signedFileId"),     # under `document` on the owner read
        "submission_id": env.get("formId"),
        "parties": [{"name": " ".join(x for x in (p.get("firstName"), p.get("lastName")) if x),
                     "email": p.get("email"), "status": p.get("status"),
                     "signed_on": p.get("signedOn"), "decline_reason": p.get("declineReason")}
                    for p in env.get("parties") or [] if isinstance(p, dict)],
    }


def _spots(path: str, party_id: str) -> list:
    p = Path(path)
    if not p.is_file():
        raise UsageError(f"--spots-file {path!r} is not a file")
    try:
        spots = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise UsageError(f"--spots-file must be a JSON array of spots: {e}") from e
    if not isinstance(spots, list) or not all(isinstance(s, dict) for s in spots):
        raise UsageError("--spots-file must be a JSON array of spot objects "
                         "{type, page, x, y, w, h, required?}")
    out = []
    for s in spots:
        spot = dict(s)
        spot.setdefault("spotId", str(uuid.uuid4()))
        spot.setdefault("partyId", party_id)       # a public envelope has exactly one party
        spot.setdefault("required", True)
        out.append(spot)
    return out


# --- the steps --------------------------------------------------------------------------------

def _create(client, args, anon: Anonymous, created: dict | None = None) -> dict:
    name, pdf = _read_pdf(args.pdf)
    form = _fetch(client, args.form_id)
    _check_public(form)
    element = _signing_element(form, args.element_id)
    workspace = client.workspace_id or form.get("workspaceId") or client.profile.get("workspace_id")
    if not workspace:
        raise UsageError("no workspace id: pass --workspace-id")
    fields = {"formTemplateId": form["id"], "workspaceId": workspace, "elementId": element["id"],
              "name": args.name or name, "firstName": args.first_name, "lastName": args.last_name}
    if args.email:
        fields["email"] = args.email
    body = anon.call("POST", PUBLIC, files={"package": (name, pdf, "application/pdf")},
                     data=fields)
    token = None
    if isinstance(body, dict):
        token = body.pop("accessToken", None) or body.pop("AccessToken", None)
    env = _envelope_of(body)
    if not token:
        raise UsageError(f"envelope {env['id']} was created but no access token came back; it "
                         f"cannot be sent. Discard the draft with "
                         f"delete-form-signing-public-envelope-by-id.")
    target = _store_token(env["id"], token)
    if created is not None:      # it exists now, whatever fails next
        created.update(envelope_id=env["id"], token_credential=target, form_id=form["id"],
                       element_id=element["id"])
    out = {**_summary(env), "form_id": form["id"], "element_id": element["id"],
           "workspace_id": workspace, "token_credential": target}
    if getattr(args, "spots_file", None):
        party = (env.get("parties") or [{}])[0].get("id")
        put = {"rowVersion": env.get("rowVersion"), "spots": _spots(args.spots_file, party),
               "parties": []}
        saved = _envelope_of(anon.call("PUT", f"{PUBLIC}/{env['id']}", token=token, json_body=put))
        out.update(row_version=saved.get("rowVersion"), spots=len(put["spots"]))
    return out


def _submit(client, anon: Anonymous, envelope_id: str, form_id: str | None,
            element_id: str | None, workspace: str | None, name: str | None) -> dict:
    token = _token(envelope_id)
    if not (form_id and element_id and workspace):
        env = _envelope_of(anon.call("GET", f"{PUBLIC}/{envelope_id}", token=token))
        form_id = form_id or env.get("formTemplateId")
        element_id = element_id or env.get("elementId")
        workspace = workspace or env.get("workspaceId")
    workspace = workspace or client.workspace_id
    missing = [k for k, v in (("--form-id", form_id), ("--element-id", element_id),
                              ("--workspace-id", workspace)) if not v]
    if missing:
        raise UsageError(f"the envelope does not say {', '.join(missing)}; pass them")
    submission = str(uuid.uuid4())
    value = {"envelopeId": envelope_id, "status": "DRAFT", "signedFileId": None}
    body = {"id": submission, "pid": form_id, "workspaceId": workspace,
            "name": name or f"Signing {envelope_id}", "chainStage": 1,
            "data": {"valueMap": {element_id: value}, "elements": []}}
    answer = anon.call("POST", "/api/Form", json_body=body)
    if isinstance(answer, str) and answer:
        submission = answer
    elif isinstance(answer, dict):
        submission = answer.get("value") or answer.get("id") or submission
    return {"submission_id": submission, "envelope_id": envelope_id, "form_id": form_id}


def _send(anon: Anonymous, envelope_id: str, submission_id: str) -> dict:
    token = _token(envelope_id)
    env = _envelope_of(anon.call("GET", f"{PUBLIC}/{envelope_id}", token=token))
    sent = anon.call("POST", f"{PUBLIC}/{envelope_id}/send", token=token,
                     params={"formId": submission_id, "rowVersion": env.get("rowVersion")})
    try:
        env = _envelope_of(sent)
    except UsageError:
        env = _envelope_of(anon.call("GET", f"{PUBLIC}/{envelope_id}", token=token))
    return {**_summary(env), "submission_id": submission_id}


# --- the actions ------------------------------------------------------------------------------

def _network_errors() -> tuple:
    import requests
    return (requests.RequestException,)


def _incomplete(action: str, step: str, created: dict, e: Exception) -> SigningIncomplete:
    if "submission_id" in created:
        undo = "form-signing-public-void --submission-id " + created["submission_id"]
    else:
        undo = ("delete-form-signing-public-envelope-by-id --id " + created["envelope_id"]
                + " (the DRAFT)")
    detail = {"failed_step": step, "created": created, "cause": str(e), "undo": undo}
    if isinstance(e, ProcesioAPIError):
        detail.update(status=e.status, body=e.details)
    elif isinstance(e, _network_errors()):
        detail["outcome"] = ("unknown: the request may have reached the server. Read "
                             "form-signing-public-status before retrying or undoing.")
    return SigningIncomplete(f"{action} stopped at {step}: {e}", detail)


def public_create(client, args) -> dict:
    created: dict = {}
    try:
        return _create(client, args, Anonymous(client), created)
    except (ProcesioAPIError, UsageError, *_network_errors()) as e:
        if not created:
            raise
        raise _incomplete("form-signing-public-create", "spots", created, e) from e


def public_submit(client, args) -> dict:
    return _submit(client, Anonymous(client), args.envelope_id, args.form_id, args.element_id,
                   client.workspace_id, args.name)


def public_send(client, args) -> dict:
    return _send(Anonymous(client), args.envelope_id, args.submission_id)


def public_start(client, args) -> dict:
    """create -> submit -> send. A failure stops the run and names what exists by then, so a
    retry does not leave orphans behind it."""
    anon = Anonymous(client)
    created: dict = {}
    step = "create"
    try:
        made = _create(client, args, anon, created)
        step = "submit"
        sub = _submit(client, anon, made["envelope_id"], made["form_id"], made["element_id"],
                      made["workspace_id"], args.name)
        created["submission_id"] = sub["submission_id"]
        step = "send"
        sent = _send(anon, made["envelope_id"], sub["submission_id"])
    except (ProcesioAPIError, UsageError, SigningTokenMissing, *_network_errors()) as e:
        if not created:
            raise
        if step == "create":
            step = "spots"                 # the envelope exists, so the create itself answered
        raise _incomplete("form-signing-public-start", step, created, e) from e
    return {**sent, "form_id": made["form_id"], "element_id": made["element_id"],
            "token_credential": made["token_credential"]}


def public_status(client, args) -> dict:
    env = client.get(f"{OWNER}/{args.envelope_id}")
    env = env.get("result") if isinstance(env, dict) and isinstance(env.get("result"), dict) else env
    out = _summary(env if isinstance(env, dict) else {})
    out["token_stored"] = creds.get_optional(TOOL, token_secret(args.envelope_id)) is not None
    return out


def _envelope_in_submission(client, submission_id: str) -> str | None:
    body = client.get(f"/api/Form/{submission_id}")
    body = body.get("result") if isinstance(body, dict) and isinstance(body.get("result"), dict) \
        else body
    data = body.get("data") if isinstance(body, dict) else None
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            data = None
    for value in ((data or {}).get("valueMap") or {}).values():
        if isinstance(value, dict) and value.get("envelopeId"):
            return str(value["envelopeId"])
    return None


def public_void(client, args) -> dict:
    held = _envelope_in_submission(client, args.submission_id)
    if args.envelope_id and held and str(held).lower() != str(args.envelope_id).lower():
        raise UsageError(
            f"submission {args.submission_id} holds envelope {held}, not {args.envelope_id}: "
            f"nothing was deleted (a wrong --envelope-id would delete another envelope's token, "
            f"which cannot be recovered)")
    envelope_id = args.envelope_id or held
    client.request("DELETE", f"/api/Form/{args.submission_id}")
    out = {"submission_id": args.submission_id, "deleted": True, "envelope_id": envelope_id}
    if envelope_id:
        try:
            out["envelope"] = public_status(client, argparse.Namespace(envelope_id=envelope_id))
        except ProcesioAPIError as e:
            out["envelope_read_error"] = f"HTTP {e.status}"
        if creds.get_optional(TOOL, token_secret(envelope_id)) is not None:
            creds.delete(TOOL, token_secret(envelope_id))
            out["token_deleted"] = token_target(envelope_id)
    else:
        out["note"] = ("the submission named no envelope, so no stored token was deleted; pass "
                       "--envelope-id to remove it")
    return out


# --- arguments --------------------------------------------------------------------------------

def _create_args(p: argparse.ArgumentParser, with_name: bool = True) -> None:
    add_profile_arg(p)
    p.add_argument("--form-id", dest="form_id", required=True,
                   help="the PUBLIC form (public, published, enabled) whose document-signing "
                        "element takes the envelope")
    p.add_argument("--element-id", dest="element_id",
                   help="the document-signing element: its uuid, `name` or `id` config; optional "
                        "when the form has one")
    p.add_argument("--pdf", type=fileroot.arg, required=True, help="the PDF to sign (at most 10 MB)")
    p.add_argument("--first-name", dest="first_name", required=True,
                   help="the signer's first name (stamped by a PRINTED_NAME spot)")
    p.add_argument("--last-name", dest="last_name", required=True, help="the signer's last name")
    p.add_argument("--email", help="the signer's e-mail (stored on the party; PROCESIO e-mails "
                                   "nobody outside the workspace)")
    if with_name:
        p.add_argument("--name", help="document name (default: the PDF's file name)")
    p.add_argument("--spots-file", type=fileroot.arg, dest="spots_file",
                   help="JSON array of spots for the one signer ({type: SIGNATURE|PRINTED_NAME|"
                        "DATE_SIGNED, page, x, y, w, h} as page fractions); without spots the "
                        "signer places the signature")


def _submit_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--envelope-id", dest="envelope_id", required=True)
    p.add_argument("--form-id", dest="form_id",
                   help="the public form (read from the envelope when left out)")
    p.add_argument("--element-id", dest="element_id",
                   help="the signing element uuid (read from the envelope when left out)")
    p.add_argument("--name", help="submission name")


def _send_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--envelope-id", dest="envelope_id", required=True)
    p.add_argument("--submission-id", dest="submission_id", required=True,
                   help="the submission form-signing-public-submit made")


def _start_args(p: argparse.ArgumentParser) -> None:
    _create_args(p, with_name=False)
    p.add_argument("--name", help="document and submission name (default: the PDF's file name)")


def _status_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--envelope-id", dest="envelope_id", required=True)


def _void_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--submission-id", dest="submission_id", required=True,
                   help="the submission that holds the envelope; deleting it voids a SENT envelope")
    p.add_argument("--envelope-id", dest="envelope_id",
                   help="the envelope (read from the submission when left out), whose stored "
                        "token is deleted")


_TOKEN_NOTE = ("The signer's access token is stored in Windows Credential Manager as "
               "agents-and-tools:procesio:signing-token-<envelope id> and never printed.")

ACTIONS = {
    "form-signing-public-create": ActionDef(
        func=public_create, add_args=_create_args, needs_client=True,
        description="Create a PUBLIC signing envelope for an outside signer (no PROCESIO account) "
                    "on a public form's document-signing element: anonymous multipart POST "
                    "api/form/signing/public/envelope with the PDF, then (--spots-file) the spots "
                    "for the one signer. Returns the envelope (DRAFT), its hashes and the "
                    "credential target of the token. " + _TOKEN_NOTE),
    "form-signing-public-submit": ActionDef(
        func=public_submit, add_args=_submit_args, needs_client=True,
        description="Attach a public envelope to a new submission of its form (anonymous POST "
                    "api/Form naming the envelope in valueMap[<element uuid>]), which the send "
                    "needs. Returns the submission id. Deleting that submission voids the "
                    "envelope (form-signing-public-void)."),
    "form-signing-public-send": ActionDef(
        func=public_send, add_args=_send_args, needs_client=True,
        description="Send a public envelope (POST .../public/envelope/{id}/send with the stored "
                    "token): SENT, expires 14 days later, and only the token holder can sign. "
                    "PROCESIO e-mails nobody outside the workspace: getting the link to the "
                    "signer is the caller's job."),
    "form-signing-public-start": ActionDef(
        func=public_start, add_args=_start_args, needs_client=True,
        description="Create, submit and send a public envelope in one call. Stops at the first "
                    "failure with signing_incomplete, naming what it created and how to undo it, "
                    "so a retry leaves no orphans. " + _TOKEN_NOTE),
    "form-signing-public-status": ActionDef(
        func=public_status, add_args=_status_args, needs_client=True,
        description="Read a public envelope with the owner's session (GET "
                    "api/form/signing/envelope/{id}): status, sent/expires/completed dates, both "
                    "SHA-256 hashes, signedFileId, and per party status, signedOn and "
                    "declineReason; plus whether its token is stored."),
    "form-signing-public-void": ActionDef(
        func=public_void, add_args=_void_args, needs_client=True,
        description="Void a public envelope by deleting its submission (DELETE api/Form/{id}, "
                    "the owner's session): the only way to void a SENT envelope; a later sign "
                    "answers 409, code 711. Deletes the stored token. A DRAFT is discarded with "
                    "delete-form-signing-public-envelope-by-id instead. Irreversible."),
}
