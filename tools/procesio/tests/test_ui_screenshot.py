"""ui-screenshot: any app page, opened with the profile's own sign-in and photographed."""
from __future__ import annotations

import argparse

import pytest

from tools.procesio.errors import UsageError
from tools.procesio.handlers import ui_screenshot as us


class FakeDriver:
    def __init__(self, landed="https://app.example/admin/document-designer/edit/D1#W1", appears=True):
        self.calls = []
        self._url = landed
        self._appears = appears

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def set_viewport(self, w, h):
        self.calls.append(("viewport", w, h))

    def add_cookies(self, cookies):
        self.calls.append(("cookies", [c["name"] for c in cookies], cookies[0]["url"]))

    def goto(self, url):
        self.calls.append(("goto", url))

    def eval_js(self, script, arg=None):
        self.calls.append(("js", script[:40], arg))
        return self._appears

    def wait(self, _ms):
        pass

    def screenshot(self, path, full_page=True):
        self.calls.append(("shot", path, full_page))

    def diagnostics(self):
        return {"page_errors": [], "bad_responses": [{"url": "https://fonts.example/a", "status": 404}]}

    def current_url(self):
        return self._url


class FakeClient:
    def __init__(self, kind="userpass"):
        self.name, self.workspace_id = "acct", "W1"
        self.profile = {"type": kind, "web_base": "https://webapi.example",
                        "app_base": "https://app.example"}
        self._session = None


def _ns(tmp_path, **over):
    base = dict(path="admin/document-designer/edit/D1", out=str(tmp_path / "d.png"), width=1600,
                height=1000, wait_selector=None, settle_ms=0, hide=[], full_page=False, headed=False)
    base.update(over)
    return argparse.Namespace(**base)


def _patch(monkeypatch, drv):
    monkeypatch.setattr(us.ps, "_open_driver", lambda headless: drv)
    monkeypatch.setattr(us.ps.auth, "get_valid_cookies", lambda *a: {"__Host-procesio.access": "v"})


def test_a_route_opens_under_the_app_host_with_the_workspace_after_the_cookies(tmp_path, monkeypatch):
    drv = FakeDriver()
    _patch(monkeypatch, drv)
    out = us.ui_screenshot(FakeClient(), _ns(tmp_path))["result"]
    kinds = [c[0] for c in drv.calls]
    assert kinds.index("cookies") < kinds.index("goto") < kinds.index("shot")
    assert ("goto", "https://app.example/admin/document-designer/edit/D1#W1") in drv.calls
    # the Document Designer reads the workspace from localStorage, not from the hash
    target = drv.calls.index(("goto", "https://app.example/admin/document-designer/edit/D1#W1"))
    assert drv.calls.index(("goto", "https://app.example/")) < target
    assert any(c[0] == "js" and "localStorage" in c[1] and c[2] == "W1"
               for c in drv.calls[:target])
    assert ("viewport", 1600, 1000) in drv.calls
    assert out["signed_in"] and out["bad_responses"] == []     # third-party noise is not reported
    assert "hint" not in out


def test_a_path_that_carries_its_own_hash_keeps_it():
    assert us.build_url("https://app.example", "/admin/forms/designer/F1#OTHER", "W1") == \
        "https://app.example/admin/forms/designer/F1#OTHER"


def test_a_full_url_on_another_host_is_refused():
    with pytest.raises(UsageError):
        us.build_url("https://app.example", "https://elsewhere.example/admin/x", "W1")
    assert us.build_url("https://app.example", "https://APP.example/admin/x", "") == "https://APP.example/admin/x"


def test_an_empty_path_is_refused():
    with pytest.raises(UsageError):
        us.build_url("https://app.example", "  ", "W1")


def test_hidden_selectors_are_styled_invisible_before_the_picture(tmp_path, monkeypatch):
    drv = FakeDriver()
    _patch(monkeypatch, drv)
    out = us.ui_screenshot(FakeClient(), _ns(tmp_path, hide=[".avatar", " "]))["result"]
    js = [c for c in drv.calls if c[0] == "js"]
    assert js and ".avatar{visibility:hidden !important}" == js[-1][2]
    assert [c[0] for c in drv.calls].index("js") < [c[0] for c in drv.calls].index("shot")
    assert out["hidden"] == [".avatar"]


def test_a_selector_that_never_appears_fails_instead_of_photographing_a_blank_page(tmp_path, monkeypatch):
    drv = FakeDriver(appears=False)
    _patch(monkeypatch, drv)
    monkeypatch.setattr(us.time, "time", iter([0, 0, 100]).__next__)
    with pytest.raises(UsageError):
        us.ui_screenshot(FakeClient(), _ns(tmp_path, wait_selector=".editor"))
    assert "shot" not in [c[0] for c in drv.calls]


def test_landing_on_the_sign_in_page_is_reported(tmp_path, monkeypatch):
    drv = FakeDriver(landed="https://app.example/")
    _patch(monkeypatch, drv)
    out = us.ui_screenshot(FakeClient(), _ns(tmp_path))["result"]
    assert out["signed_in"] is False and "check-auth" in out["hint"]


def test_an_api_key_profile_is_refused_before_a_browser_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(us.ps, "_open_driver", lambda headless: pytest.fail("must not open a browser"))
    with pytest.raises(UsageError):
        us.ui_screenshot(FakeClient(kind="apikey"), _ns(tmp_path))
