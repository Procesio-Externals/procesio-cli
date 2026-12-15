"""ui-screenshot: a picture of any page of the PROCESIO app, the way a signed-in person sees it.

process-screenshot covers the Process Designer, where the canvas has to be panned into view.
Every other screen (the Document Designer with a template open, the Form Designer, a list of
credentials or data stores, an instance's details) only needs to be opened and photographed,
and that is what this does: a slide that shows the product, a check of what a template looks
like in the editor, a before / after of a UI change.

Sign-in is the same as process-screenshot's: a username/password profile's Web-API session
cookies go into the headless browser before it opens the page, so no saved browser login is
needed and no password is ever typed into a page. Read-only: nothing is clicked or saved.

Paths are the app's own routes, relative to the app host (read in user-playground
src/router/index.ts), for example:
  admin/document-designer/edit/<templateId>   a document template in the Document Designer
  admin/forms/designer/<formId>               a form in the Form Designer
  admin/process/designer/<processId>          a process (process-screenshot also pans it)
The workspace id is appended as `#<id>` when the path carries none, as the app does itself.
Only some routes read that hash (the designers of processes and forms, instances, form fill
pages, the data store viewer: `isWorkspaceCheckoutRoute` in user-playground
src/router/middleware.ts). Every other page, the Document Designer among them, opens in the
active workspace, which the app reads on load from `localStorage["workspace"]` (a plain id).
So the browser first opens the app host and writes that key, then opens the page: without it a
template of another workspace answers 400 and the app falls back to the list.

`--hide` takes CSS selectors made invisible before the picture (the avatar or the notification
counter, for a screenshot that leaves the building); their space is kept, so nothing moves.
"""
from __future__ import annotations

import argparse
import os
import time
from urllib.parse import urlsplit

from tools._lib import fileroot
from tools.procesio import config
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import UsageError
from tools.procesio.handlers.common import add_profile_arg
from tools.procesio.handlers import process_screenshot as ps

SIGN_IN_MARKERS = ("/login", "/sign-in", "/signin")


def _args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--path", required=True,
                   help="app route to open, relative to the app host (e.g. "
                        "admin/document-designer/edit/<id>), or a full URL on the app host")
    p.add_argument("--out", type=fileroot.arg, required=True, help="PNG file to write")
    p.add_argument("--width", type=int, default=1600, help="browser window width in px (default 1600)")
    p.add_argument("--height", type=int, default=1000, help="browser window height in px (default 1000)")
    p.add_argument("--wait-selector", dest="wait_selector",
                   help="CSS selector to wait for (up to 45 s) before the settle wait")
    p.add_argument("--settle-ms", dest="settle_ms", type=int, default=3000,
                   help="wait after the page (or --wait-selector) appears, for it to draw (default 3000)")
    p.add_argument("--hide", action="append", default=[],
                   help="CSS selector to make invisible before the picture; repeatable")
    p.add_argument("--full-page", dest="full_page", action="store_true",
                   help="capture the whole scrollable page, not only the window")
    p.add_argument("--headed", action="store_true", help="show the browser window")


def build_url(app: str, path: str, workspace: str) -> str:
    """The page to open: a route under the app host, with the workspace as `#<id>`."""
    path = (path or "").strip()
    if not path:
        raise UsageError("--path is empty: give an app route such as admin/document-designer/edit/<id>")
    if "://" in path:
        if urlsplit(path).netloc.lower() != urlsplit(app).netloc.lower():
            raise UsageError(f"--path {path} is not on the app host {app}: this action opens "
                             "PROCESIO pages only, with the profile's own sign-in")
        url = path
    else:
        url = f"{app.rstrip('/')}/{path.lstrip('/')}"
    if workspace and "#" not in url:
        url += f"#{workspace}"
    return url


def _hide_css(selectors: list[str]) -> str:
    return "".join(f"{s}{{visibility:hidden !important}}" for s in selectors if s.strip())


def ui_screenshot(client, args) -> dict:
    ws = client.workspace_id or client.profile.get("workspace_id") or ""
    url = build_url(config.app_base(client.profile), args.path, ws)
    cookies = ps._browser_cookies(client)
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    waited_for = None

    with ps._open_driver(headless=not args.headed) as d:
        d.set_viewport(args.width, args.height)
        d.add_cookies(cookies)
        if ws:
            d.goto(f"{config.app_base(client.profile).rstrip('/')}/")
            d.eval_js("(w) => localStorage.setItem('workspace', w)", arg=ws)
        d.goto(url)
        if args.wait_selector:
            deadline = time.time() + 45
            while time.time() < deadline:
                if d.eval_js("(s) => !!document.querySelector(s)", arg=args.wait_selector):
                    waited_for = args.wait_selector
                    break
                d.wait(500)
            else:
                raise UsageError(f"{args.wait_selector!r} did not appear within 45 s (landed on "
                                 f"{d.current_url()})")
        d.wait(max(0, args.settle_ms))
        css = _hide_css(args.hide)
        if css:
            d.eval_js("(c) => { const s = document.createElement('style'); s.textContent = c; "
                      "document.head.appendChild(s); }", arg=css)
            d.wait(200)
        d.screenshot(out, full_page=bool(args.full_page))
        diag = d.diagnostics()
        final_url = d.current_url()

    final_path = urlsplit(final_url).path.lower()
    signed_in = not any(m in final_path for m in SIGN_IN_MARKERS) and final_path not in ("", "/")
    bad = [r for r in diag.get("bad_responses", []) if "procesio" in str(r.get("url", ""))]
    result = {"path": out, "url": url, "final_url": final_url, "signed_in": signed_in,
              "waited_for": waited_for, "hidden": [s for s in args.hide if s.strip()],
              "page_errors": diag.get("page_errors", []), "bad_responses": bad}
    if not signed_in:
        result["hint"] = ("the page landed on the sign-in screen: the profile's session was not "
                          "accepted, so the picture shows the sign-in page. Run `procesio check-auth` "
                          "for this profile.")
    return {"result": result}


ACTIONS = {
    "ui-screenshot": ActionDef(
        func=ui_screenshot, add_args=_args, needs_client=True,
        description=("Screenshot any page of the PROCESIO app as a signed-in person sees it (the "
                     "Document Designer with a template open, the Form Designer, a list or details "
                     "page): opens the route headless with the profile's own sign-in (a userpass "
                     "profile; no saved browser login), optionally waits for a selector and hides "
                     "selectors (an avatar, a counter), and writes a PNG. Read-only: nothing is "
                     "clicked or saved. For a process canvas use process-screenshot, which also "
                     "pans the flow into view. Needs the Playwright Chromium browser. "
                     "Workspace-scoped: pass --workspace-id."),
    ),
}
