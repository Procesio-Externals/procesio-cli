"""A form's public link: its custom URL record, the tiny URL the server mints, and the link
by id.

A form template gets its short public link from a separate entity, not from the form save:
`POST /api/CustomUrl/FormTemplate` with `{workspaceId, entityId: <form id>, entityType: 1
(Form), type: 3 (Entity), url: <slug>}` answers with the record, whose `tinyUrl` is what the
forms host resolves. The form POST and PUT both ignore the form's own `CustomUrl` field
(measured on DEV 2026-11-25: a create that carried one left the form without a link).

Two link shapes reach a public form (`links`):
  <forms host>/<tinyUrl>                     needs the record above
  <forms host>/forms/<form id>#<workspace>   works with no record; a personal workspace is
                                             written as all zeros

A personal workspace cannot hold a custom URL at all: the create answers 400 with
`{"statusCode": 1008, "value": "Not working on workspace."}` (DEV, 2026-11-25), and the
designer hides the share settings there. Its public link is the one by id.

The forms host is a single-page app that answers HTTP 200 for ANY path, so a status code
proves nothing about a link. What proves a tiny URL is the Web API's anonymous resolver:
`GET <web api>/<tinyUrl>` answers 200 with the form (its `id`), and 404 when the token
resolves to nothing (`resolves`). The forms host always comes from the active environment
(config.forms_base), never a hard-coded production host.

Deleting the form does NOT delete its record (measured on production 2026-11-30): the record
still reads back by the form id, its slug stays taken in the workspace, and its tiny URL
answers 400 instead of 404. The record is removed by its own id, so form-delete reads it
first (`lookup`) and removes it after the form is gone (`release`).

A slug is at most 32 characters (MAX_SLUG, measured on production 2026-11-30, the same for
letters only and for a mix of '-', '_', digits and capitals): a longer one answers 400 with
`{"statusCode": 502, "value": "Invalid request. Provided resource is not able to be created
or modified."}`, words that do not mention the length. So a slug made from the form name is
cut at a word boundary to fit, and a slug the caller chose that is too long is refused before
the form is saved.

A slug made from the form name keeps the letters of a name written with diacritics: they are
folded to their base letter ("Înscriere" -> "inscriere", "Straße" -> "strasse"), never dropped.
It also never equals one of the Web API's route names (`_RESERVED`): a name that would give
one gets "-form" appended. That rule is the tool's own, the same one an explicit slug meets:
the form's CustomUrl endpoint itself accepts those words (measured on production 2026-11-30),
but the anonymous launch routes take every first path segment except them.
"""
from __future__ import annotations

import json
import re
import unicodedata

from tools.procesio.errors import ProcesioAPIError, UsageError

ZERO_WORKSPACE = "00000000-0000-0000-0000-000000000000"
ENTITY_FORM = 1        # CustomUrlEntityType.Form
TYPE_ENTITY = 3        # CustomUrlType.Entity
# The Web API's anonymous launch routes take every first segment except these
_RESERVED = {"api", "internal", "health"}
# Latin letters that Unicode does not decompose into a base letter and a mark
_FOLD = str.maketrans({"ß": "ss", "ẞ": "SS", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
                       "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "þ": "th",
                       "Þ": "TH", "ð": "d", "Ð": "D", "ı": "i", "ħ": "h", "Ħ": "H"})
_SLUG_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
# The longest slug the server takes; one character more is refused with INVALID_WORDS
MAX_SLUG = 32
INVALID_WORDS = "Invalid request. Provided resource is not able to be created or modified."
PERSONAL_NOTE = ("a personal workspace cannot hold a custom URL (the server answers "
                 "\"Not working on workspace.\"), so the form's public link is the one by id")


def trim(text: str, limit: int = MAX_SLUG) -> str:
    """`text` cut to at most `limit` characters, at the last '-' or '_' that fits so no word
    is broken. A cut that would keep less than half the limit (one very long word) is made at
    the limit instead, since a two-letter slug is worth less than a broken word."""
    text = str(text or "")
    if len(text) <= limit:
        return text
    if text[limit] in "-_":                       # a word ends exactly at the limit
        return text[:limit].rstrip("-_")
    head = text[:limit]
    cut = max(head.rfind("-"), head.rfind("_"))
    if cut >= limit // 2:
        return head[:cut].rstrip("-_")
    return head.rstrip("-_")


def fold(text: str) -> str:
    """`text` with every accented Latin letter replaced by its base letter(s): the marks are
    split off (NFKD) and dropped, and the letters that do not split (ß, æ, ø, ł, ...) are
    spelled out. Romanian ș / ț come out as s / t, with a comma below or a cedilla alike."""
    split = unicodedata.normalize("NFKD", str(text or "").translate(_FOLD))
    return "".join(c for c in split if not unicodedata.combining(c))


def slug(text: str) -> str:
    """A URL slug from a form name: its words, diacritics folded to the base letter, in
    lowercase and joined by hyphens, at most MAX_SLUG characters (cut at a word boundary),
    and never one of the Web API's route names ("api" becomes "api-form")."""
    out = re.sub(r"[^a-z0-9]+", "-", fold(text).lower()).strip("-")
    out = trim(out) or "form"
    return f"{out}-form" if out in _RESERVED else out


def fallback_slug(base: str, form_id) -> str:
    """The second slug for a name-derived one the server refused: `base` cut so that '-' and
    the form id's first block still fit in MAX_SLUG. The id block keeps apart two forms whose
    names give the same slug."""
    suffix = "-" + str(form_id or "")[:8]
    return f"{trim(base, MAX_SLUG - len(suffix)) or 'form'}{suffix}"


def requested_slug(value, form_name: str) -> str | None:
    """The slug a config's `publicUrl` asks for: true -> from the form name, a string -> that
    slug, false / absent -> None. A slug with spaces or slashes, one of the Web API's own
    route names, or one longer than MAX_SLUG is refused before anything is saved: the server
    would refuse it only after the form exists."""
    if value in (None, False, ""):
        return None
    if value is True:
        return slug(form_name)
    if not isinstance(value, str):
        raise UsageError("publicUrl must be true (a slug made from the form name) or the slug "
                         "itself, a string")
    text = value.strip()
    if not _SLUG_OK.match(text):
        raise UsageError(f"publicUrl {value!r} is not a URL slug: use letters, digits, '-' and "
                         f"'_' only (no spaces, no '/')")
    if text.lower() in _RESERVED:
        raise UsageError(f"publicUrl {text!r} is a Web API route name; pick another slug")
    if len(text) > MAX_SLUG:
        raise UsageError(f"publicUrl {text!r} is {len(text)} characters; the server takes a slug "
                         f"of at most {MAX_SLUG} (a longer one is refused as \"{INVALID_WORDS}\"). "
                         f"Pick a shorter slug, or pass publicUrl: true for one made from the "
                         f"form name, which is cut to fit")
    return text


def personal(workspace_id) -> bool:
    return not workspace_id or str(workspace_id) == ZERO_WORKSPACE


def links(forms_base: str, form_id: str, workspace_id, tiny: str | None = None) -> dict:
    """The form's public link(s). `link` is the one to hand out: the tiny URL when there is
    one, else the link by id."""
    base = str(forms_base or "").rstrip("/")
    by_id = f"{base}/forms/{form_id}#{workspace_id or ZERO_WORKSPACE}"
    out = {"link": f"{base}/{tiny}" if tiny else by_id, "by_id": by_id}
    if tiny:
        out["tiny"] = f"{base}/{tiny}"
    return out


def _unwrap(body):
    if isinstance(body, dict) and isinstance(body.get("result"), dict):
        return body["result"]
    return body


def lookup(client, form_id: str) -> tuple[dict | None, str | None]:
    """(record, error): the form's custom URL record, and why it could not be read.

    (None, None) means the form has no link: the GET answers 200 with an empty body. A
    failed read is (None, <the server's words>), so a caller that must not mistake "could
    not tell" for "there is none" (form-delete) can say which it was."""
    try:
        body = _unwrap(client.get(f"/api/CustomUrl/FormTemplate/{form_id}"))
    except ProcesioAPIError as e:
        return None, api_error_text(e)
    found = isinstance(body, dict) and (body.get("id") or body.get("tinyUrl"))
    return (body if found else None), None


def read(client, form_id: str) -> dict | None:
    """The form's custom URL record, or None when it has none (the GET then answers empty)."""
    record, _ = lookup(client, form_id)
    return record if record and record.get("tinyUrl") else None


def api_error_text(exc: Exception) -> str:
    """The server's own words from an ApiErrorResponse list, else the exception text."""
    details = getattr(exc, "details", None) or {}
    body = details.get("body", details) if isinstance(details, dict) else details
    items = body if isinstance(body, list) else [body]
    words = [str(i.get("value") or i.get("Value")) for i in items
             if isinstance(i, dict) and (i.get("value") or i.get("Value"))]
    if words:
        return "; ".join(words)
    if isinstance(body, str) and body.strip():
        return body.strip()
    return str(exc) or exc.__class__.__name__


def resolves(client, tiny: str, form_id: str) -> dict:
    """Whether the Web API resolves `tiny` to this form: {resolves, http_status}. Never raises."""
    try:
        status, raw, _ = client.request_bytes("GET", f"/{tiny}", timeout=60)
    except Exception as e:  # noqa: BLE001 - a check never fails the action
        return {"resolves": None, "http_status": None, "check_error": str(e)}
    form = None
    try:
        form = _unwrap(json.loads((raw or b"").decode("utf-8", "replace") or "null"))
    except ValueError:
        pass
    found = isinstance(form, dict) and str(form.get("id") or form.get("Id") or "").lower() \
        == str(form_id).lower()
    out = {"resolves": bool(200 <= status < 300 and found), "http_status": status}
    if 200 <= status < 300 and not found:
        out["resolve_note"] = "the tiny URL answered, but with another resource than this form"
    elif status == 400:
        out["resolve_note"] = "the form is a draft or disabled: publish and enable it for the link to work"
    elif status == 401:
        out["resolve_note"] = "the form is private: only a signed-in member of its workspace can open it"
    return out


_RESERVED_WARNING = ("the form is deleted but its custom URL record may still exist: its slug "
                     "stays taken in the workspace (a new form asking for it is refused as a "
                     "duplicate) and its tiny URL answers 400 instead of 404. Read it with "
                     "GET /api/CustomUrl/FormTemplate/<form id> and remove it with "
                     "DELETE /api/CustomUrl/FormTemplate/<record id>")


def release(client, form_id: str, record: dict | None, lookup_error: str | None) -> dict:
    """Remove a DELETED form's custom URL record, which the form delete leaves behind.

    `record` / `lookup_error` come from `lookup`, taken BEFORE the form was deleted. The
    record is deleted by its OWN id (`DELETE /api/CustomUrl/FormTemplate/{record id}`), not
    the form id, then read back by the form id to prove it is gone. Never raises: the form is
    already deleted, and the caller still needs to hear that.

    Returns `custom_url_deleted` (bool) and, when it is False, `custom_url_reason`; when the
    slug may stay reserved, a `warning` too. A form with no link is a no-op."""
    if lookup_error is not None:
        if "not working on workspace" in lookup_error.lower():
            return {"custom_url_deleted": False, "custom_url_reason": PERSONAL_NOTE}
        return {"custom_url_deleted": False,
                "custom_url_reason": f"could not read the form's custom URL before the delete: "
                                     f"{lookup_error}",
                "warning": _RESERVED_WARNING}
    if not record:
        return {"custom_url_deleted": False, "custom_url_reason": "the form had no custom URL"}
    found = {k: record.get(k) for k in ("id", "url", "tinyUrl") if record.get(k) is not None}
    out: dict = {"custom_url": found}
    record_id = record.get("id")
    if not record_id:
        return {**out, "custom_url_deleted": False, "warning": _RESERVED_WARNING,
                "custom_url_reason": "the custom URL record carries no id to delete it by"}
    try:
        client.request("DELETE", f"/api/CustomUrl/FormTemplate/{record_id}")
    except ProcesioAPIError as e:
        return {**out, "custom_url_deleted": False, "warning": _RESERVED_WARNING,
                "custom_url_reason": f"the custom URL delete was refused: {api_error_text(e)}"}
    still, check_error = lookup(client, form_id)
    if still:
        return {**out, "custom_url_deleted": False, "warning": _RESERVED_WARNING,
                "custom_url_reason": "the custom URL delete answered success but the record "
                                     "still reads back by the form id"}
    out["custom_url_deleted"] = True
    if check_error is not None:
        out["custom_url_check_error"] = check_error
    return out


def _duplicate(error_text: str) -> bool:
    # measured on production 2026-11-25: a slug another form of the workspace already uses
    return "duplicate" in error_text.lower()


def _invalid(error_text: str) -> bool:
    # measured on production 2026-11-30: a slug longer than MAX_SLUG. The words are generic,
    # so an environment with a lower limit, or another rule, answers the same
    return "not able to be created or modified" in error_text.lower()


def ensure(client, form_id: str, workspace_id, wanted_slug: str, forms_base: str,
           fallback_slug: str | None = None) -> dict:
    """Give the form its public link, creating the custom URL record when it has none.

    Returns a report: `status` is created | exists | not_available (personal workspace) |
    refused (the server said no; `error` carries its words), plus the links and, for a tiny
    URL, whether the Web API resolves it. Never raises for a refusal: the form is already
    saved, and losing its id over a link would be worse.

    A slug is unique in a workspace: one another form already uses is refused with
    "Duplicate Entry. Please provide unique data.". A slug the server will not take for
    another reason (longer than MAX_SLUG, measured) is refused with INVALID_WORDS. When the
    caller let the slug be made from the form name, `fallback_slug` (see `fallback_slug()`,
    shorter than MAX_SLUG) is tried once in its place on either refusal, reported under
    `slug_taken` or `slug_refused`; a slug the caller chose is never changed."""
    ws = workspace_id or ZERO_WORKSPACE
    report: dict = {"slug": wanted_slug}
    if personal(ws):
        return {**report, "status": "not_available", "reason": PERSONAL_NOTE,
                **links(forms_base, form_id, ws)}
    record = read(client, form_id)
    if record:
        report["status"] = "exists"
    else:
        body = {"workspaceId": ws, "entityId": form_id, "entityType": ENTITY_FORM,
                "type": TYPE_ENTITY, "url": wanted_slug}
        try:
            record = _unwrap(client.post("/api/CustomUrl/FormTemplate", body))
        except ProcesioAPIError as e:
            error = api_error_text(e)
            record = None
            retry = fallback_slug and fallback_slug != wanted_slug
            if retry and (_duplicate(error) or _invalid(error)):
                report["slug_taken" if _duplicate(error) else "slug_refused"] = wanted_slug
                try:
                    record = _unwrap(client.post("/api/CustomUrl/FormTemplate",
                                                 {**body, "url": fallback_slug}))
                    report["slug"] = fallback_slug
                except ProcesioAPIError as again:
                    error = api_error_text(again)
            if record is None:
                return {**report, "status": "refused", "error": error,
                        **links(forms_base, form_id, ws)}
        if not (isinstance(record, dict) and record.get("tinyUrl")):
            record = read(client, form_id)   # the create answered without the record
        report["status"] = "created" if record else "refused"
        if not record:
            report["error"] = "the server accepted the custom URL but no record can be read back"
            return {**report, **links(forms_base, form_id, ws)}
    tiny = record.get("tinyUrl")
    report.update({"slug": record.get("url") or wanted_slug, "tinyUrl": tiny,
                   "custom_url_id": record.get("id"), **links(forms_base, form_id, ws, tiny)})
    report.update(resolves(client, tiny, form_id))
    return report
