"""form-designer-save: a designer Save / Publish on a live form, with a fake browser.

What is pinned: nothing is clicked without --confirm; Save goes first and Publish only after
the Save's PUT answered well; a refused PUT (an HTTP error, or a 200 carrying `is_error`) is
reported as not ok and stops the Publish; the report names the data keys the save changed;
an API-key profile is refused before a browser opens.
"""
from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from tools.procesio.errors import UsageError
from tools.procesio.handlers import form_designer as fd


class FakeButton:
    def __init__(self, page, label, enabled=True, present=True):
        self.page, self.label, self.enabled, self.present = page, label, enabled, present

    @property
    def first(self):
        return self

    def count(self):
        return 1 if self.present else 0

    def is_enabled(self):
        return self.enabled

    def click(self):
        self.page.clicks.append(self.label)
        self.page.on_click(self.label)


class FakePage:
    def __init__(self, answers):
        self.clicks: list[str] = []
        self.answers = list(answers)       # one (status, body) per PUT, in click order
        self.buttons = {"Save": FakeButton(self, "Save"), "Publish": FakeButton(self, "Publish")}
        self._pending = None

    def wait_for_selector(self, sel, timeout=0):
        assert sel == fd.TOPBAR

    def locator(self, sel, has_text=None):
        assert sel.startswith(fd.TOPBAR)
        return self.buttons[has_text]

    def on_click(self, label):
        status, body = self.answers.pop(0)
        req = SimpleNamespace(method="PUT")
        self._pending = SimpleNamespace(request=req, url="https://webapi.example/api/FormTemplate",
                                        status=status, json=lambda: body)

    @contextmanager
    def expect_response(self, pred, timeout=0):
        info = SimpleNamespace(value=None)
        yield info
        assert self._pending is not None and pred(self._pending)
        info.value, self._pending = self._pending, None


class FakeDriver:
    def __init__(self, page):
        self.page, self.calls = page, []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def set_viewport(self, w, h):
        pass

    def add_cookies(self, cookies):
        self.calls.append("cookies")

    def goto(self, url):
        self.calls.append(("goto", url))

    def wait(self, _ms):
        pass

    def screenshot(self, path, full_page=True):
        self.calls.append(("shot", path))

    def diagnostics(self):
        return {"page_errors": []}

    def current_url(self):
        return "https://app.example/admin/forms/designer/F1#W1"


def _form(**data):
    base = {"elements": [1], "dataModel": {"a": 1}, "code": "x"}
    base.update(data)
    return {"id": "F1", "name": "f", "status": 1, "isPrivate": False, "data": json.dumps(base)}


class FakeClient:
    def __init__(self, reads, kind="userpass"):
        self.name, self.workspace_id, self._session = "acct", "W1", None
        self.profile = {"type": kind, "web_base": "https://webapi.example",
                        "app_base": "https://app.example"}
        self.reads = list(reads)

    def get(self, path):
        assert path == "/api/FormTemplate/F1"
        return self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]


def _ns(**over):
    base = dict(id="F1", publish=False, confirm=False, out=None, settle_ms=0, headed=False)
    base.update(over)
    return argparse.Namespace(**base)


@pytest.fixture
def wire(monkeypatch):
    def _wire(answers):
        page = FakePage(answers)
        drv = FakeDriver(page)
        monkeypatch.setattr(fd, "_open_driver", lambda headless: drv)
        monkeypatch.setattr(fd, "_browser_cookies", lambda client: [{"name": "c"}])
        return page, drv
    return _wire


def test_without_confirm_nothing_is_clicked_and_the_buttons_are_reported(wire):
    page, drv = wire([])
    out = fd.form_designer_save(FakeClient([_form()]), _ns(publish=True))["result"]
    assert page.clicks == [] and out["dry_run"] and out["steps"] == []
    assert out["buttons"] == {"save": {"found": True, "enabled": True},
                              "publish": {"found": True, "enabled": True}}
    assert ("goto", "https://app.example/admin/forms/designer/F1#W1") in drv.calls
    assert drv.calls.index("cookies") < drv.calls.index(("goto", "https://app.example/admin/forms/designer/F1#W1"))
    assert "after" not in out and out["signed_in"]


def test_save_then_publish_each_confirmed_by_its_put(wire):
    page, _ = wire([(200, {"is_error": False}), (200, {})])
    client = FakeClient([_form(), _form(dataModel={"a": 2}, chainConfig={})])
    out = fd.form_designer_save(client, _ns(confirm=True, publish=True))["result"]
    assert page.clicks == ["Save", "Publish"]
    assert [s["ok"] for s in out["steps"]] == [True, True] and out["ok"]
    assert out["changed_data_keys"] == ["chainConfig", "dataModel"]


def test_a_refused_save_is_not_ok_and_publish_is_not_pressed(wire):
    page, _ = wire([(200, {"is_error": True, "error_content": ["x"]})])
    out = fd.form_designer_save(FakeClient([_form()]), _ns(confirm=True, publish=True))["result"]
    assert page.clicks == ["Save"] and out["ok"] is False and out["steps"][0]["ok"] is False


def test_an_http_error_on_the_put_is_not_ok(wire):
    page, _ = wire([(500, {})])
    out = fd.form_designer_save(FakeClient([_form()]), _ns(confirm=True))["result"]
    assert out["steps"] == [{"button": "Save", "http_status": 500, "ok": False}] and not out["ok"]


def test_a_missing_save_button_stops_before_any_click(wire, monkeypatch):
    page, _ = wire([])
    page.buttons["Save"].present = False
    monkeypatch.setattr(fd.time, "time", iter(range(0, 10_000, 40)).__next__)
    with pytest.raises(UsageError, match="Save button is not available"):
        fd.form_designer_save(FakeClient([_form()]), _ns(confirm=True))
    assert page.clicks == []


def test_an_api_key_profile_is_refused_before_a_browser_opens(monkeypatch):
    monkeypatch.setattr(fd, "_open_driver", lambda headless: pytest.fail("must not open a browser"))
    with pytest.raises(UsageError, match="username/password profile"):
        fd.form_designer_save(FakeClient([_form()], kind="apikey"), _ns())


def test_summary_digests_each_data_key_and_reads_a_string_or_object_data():
    a = fd.summarize(_form())
    b = fd.summarize({**_form(), "data": json.loads(_form()["data"])})
    assert a == b and set(a["data"]) == {"elements", "dataModel", "code"}
    assert fd.changed_keys(a, fd.summarize(_form(code="y"))) == ["code"]
