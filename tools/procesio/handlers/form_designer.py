"""form-designer-save: press Save (and Publish) on a live form in the Form Designer.

A designer save is not the same as a save through the API: the designer rebuilds the form's
definition from its own state before it sends it (the data model is re-read from the data type,
unused queries are dropped, the field names are re-keyed, much else is rewritten; see
FORM-DEV-GUIDE/08-PITFALLS.md, *A designer save changes far more than the edit you made*). So
whether an API-built form survives a person's first save can only be checked by having the
designer make that save. This opens the designer with the profile's own sign-in (the Web-API
session cookies, as process-screenshot does: no saved browser login, no password typed into a
page), presses the topbar's Save, then Publish when asked, and confirms each click by the
answer to the `PUT /api/FormTemplate` it sends, not by what the screen shows.

Without --confirm nothing is clicked: the designer is opened and the two buttons are reported.
Read in user-playground `modules/Form/components/Topbar` and `Builder` (2026-11): Save sends the
form as a draft, Publish sends it again with the published status, and Publish stays disabled
until the form counts as saved.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time

from tools._lib import fileroot
from tools.procesio import config
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.handlers.common import add_profile_arg
from tools.procesio.handlers.process_screenshot import _browser_cookies, _open_driver

TOPBAR = ".pup-form-builder-topbar"
SAVE_PATH = "/api/FormTemplate"


def _args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="form (FormTemplate) id")
    p.add_argument("--publish", action="store_true",
                   help="press Publish after the Save (the designer publishes only a saved form)")
    p.add_argument("--confirm", action="store_true",
                   help="really press the buttons (else open the designer and only report them)")
    p.add_argument("--out", type=fileroot.arg, help="PNG of the designer after the last step (optional)")
    p.add_argument("--settle-ms", dest="settle_ms", type=int, default=3000,
                   help="wait after the topbar appears, for the designer to load the form (default 3000)")
    p.add_argument("--headed", action="store_true", help="show the browser window")


def _parse(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _read(client, form_id: str) -> dict:
    try:
        resp = client.get(f"{SAVE_PATH}/{form_id}")
    except ProcesioAPIError as e:
        raise UsageError(f"could not read form {form_id}: {e}") from e
    form = resp.get("content", resp) if isinstance(resp, dict) and "content" in resp else resp
    if not isinstance(form, dict):
        raise UsageError(f"form {form_id}: unexpected read shape")
    return form


def _g(d: dict, *keys, default=None):
    for k in keys:
        if isinstance(d, dict) and k in d:
            return d[k]
    return default


def _digest(v) -> str:
    return hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def summarize(form: dict) -> dict:
    """The parts of a form a designer save may change: status, privacy, and a digest per data key."""
    data = _parse(_g(form, "data", "Data", default={})) or {}
    if not isinstance(data, dict):
        data = {}
    return {"status": _g(form, "status", "Status"), "isPrivate": _g(form, "isPrivate", "IsPrivate"),
            "name": _g(form, "name", "Name"),
            "data": {k: _digest(_parse(v)) for k, v in sorted(data.items())}}


def changed_keys(before: dict, after: dict) -> list[str]:
    keys = sorted(set(before["data"]) | set(after["data"]))
    return [k for k in keys if before["data"].get(k) != after["data"].get(k)]


def _button(page, label: str):
    # A substring match: the button's text content holds more than its visible word (an
    # anchored regex on it matched nothing, measured 2026-11-30). In the topbar only Save says
    # "Save" and only Publish says "Publish".
    return page.locator(f"{TOPBAR} button.pds-c-button", has_text=label).first


def _state(btn) -> dict:
    try:
        return {"found": btn.count() > 0, "enabled": btn.count() > 0 and btn.is_enabled()}
    except Exception:  # noqa: BLE001 - a missing button is a report, not a crash
        return {"found": False, "enabled": False}


def _press(page, btn, label: str, timeout_ms: int) -> dict:
    """Click and wait for the PUT the click sends; its answer says whether the save worked."""
    def is_save(r):
        return r.request.method == "PUT" and SAVE_PATH.lower() in r.url.lower().split("?")[0]
    with page.expect_response(is_save, timeout=timeout_ms) as info:
        btn.click()
    r = info.value
    body = {}
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        pass
    is_error = bool(body.get("is_error") or body.get("isError")) if isinstance(body, dict) else False
    return {"button": label, "http_status": r.status, "ok": 200 <= r.status < 300 and not is_error}


def form_designer_save(client, args) -> dict:
    before_form = _read(client, args.id)
    before = summarize(before_form)
    ws = client.workspace_id or client.profile.get("workspace_id") or ""
    url = f"{config.app_base(client.profile)}/admin/forms/designer/{args.id}"
    if ws:
        url += f"#{ws}"
    cookies = _browser_cookies(client)
    steps: list[dict] = []
    buttons: dict = {}

    with _open_driver(headless=not args.headed) as d:
        d.set_viewport(1600, 1000)
        d.add_cookies(cookies)
        d.goto(url)
        page = d.page
        try:
            page.wait_for_selector(TOPBAR, timeout=45000)
        except Exception as e:  # noqa: BLE001
            raise UsageError(f"the Form Designer did not open within 45 s (landed on {d.current_url()}); "
                             f"diagnostics: {json.dumps(d.diagnostics().get('bad_responses'))[:300]}") from e
        save_btn, publish_btn = _button(page, "Save"), _button(page, "Publish")
        deadline = time.time() + 30
        while time.time() < deadline and not _state(save_btn)["enabled"]:
            d.wait(500)
        d.wait(max(0, args.settle_ms))
        buttons = {"save": _state(save_btn), "publish": _state(publish_btn)}
        if args.confirm:
            if not buttons["save"]["enabled"]:
                raise UsageError(f"the designer's Save button is not available: {buttons}")
            steps.append(_press(page, save_btn, "Save", 30000))
            if args.publish and steps[-1]["ok"]:
                deadline = time.time() + 20
                while time.time() < deadline and not _state(publish_btn)["enabled"]:
                    d.wait(500)
                if not _state(publish_btn)["enabled"]:
                    raise UsageError("Save worked, but Publish did not become available within 20 s")
                d.wait(1000)
                steps.append(_press(page, publish_btn, "Publish", 30000))
            d.wait(1500)
        if args.out:
            out = os.path.abspath(args.out)
            os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
            d.screenshot(out, full_page=False)
        diag = d.diagnostics()
        final_url = d.current_url()

    result = {"id": args.id, "url": url, "final_url": final_url,
              "signed_in": "/forms/designer/" in final_url, "buttons": buttons,
              "dry_run": not args.confirm, "steps": steps, "before": before,
              "page_errors": diag.get("page_errors", [])[:10]}
    if args.out:
        result["screenshot"] = os.path.abspath(args.out)
    if args.confirm:
        after = summarize(_read(client, args.id))
        result["after"] = after
        result["changed_data_keys"] = changed_keys(before, after)
        result["ok"] = bool(steps) and all(s["ok"] for s in steps)
    return {"result": result}


ACTIONS = {
    "form-designer-save": ActionDef(
        func=form_designer_save, add_args=_args, needs_client=True,
        description=("Press Save (and, with --publish, Publish) on a live form in the Form Designer, "
                     "the way a person does: opens the designer headless with the profile's own "
                     "sign-in (a userpass profile; no saved browser login), clicks the topbar "
                     "buttons and confirms each by the answer to the PUT /api/FormTemplate it "
                     "sends. A designer save rewrites much of a form's definition, so use it to "
                     "check whether an API-built form survives a person's first save; it reports "
                     "which data keys the save changed. Without --confirm nothing is clicked. "
                     "Needs the Playwright Chromium browser. Workspace-scoped: pass --workspace-id."),
    ),
}
