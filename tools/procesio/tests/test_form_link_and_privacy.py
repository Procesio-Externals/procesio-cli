"""form-create / form-edit: the link in the answer, and --default-private.

1. The answer of a save says where the form opens (`link.url`) and for whom (`link.opens_for`).
   The host is the installation's forms host. A profile that names its own Web API host and no
   forms host gets no link: the environment's forms host would be another installation's.
2. --default-private: a config that does not say isPrivate gives a private form on a create,
   and keeps the live form's choice on an edit. A config that says isPrivate is always obeyed.
   Without the flag nothing changes: such a config gives a form open to anyone.

Every test runs against fakes: no live HTTP.
"""
from __future__ import annotations

import json

import pytest

from tools.procesio import main
from tools.procesio.client import ProcesioClient
from tools.procesio.dto.form import publicurl
from tools.procesio.tests.conftest import FakeResp, FakeSession

WS = "3fd85e9d-0000-4000-8000-000000000001"
FORMS = "https://forms.example.test"
PROFILE = {"type": "apikey", "key": "N", "value": "V", "forms_base": FORMS,
           "web_base": "https://api.example.test"}


def _config(**extra) -> dict:
    return {"name": "Contact", "elements": [
        {"type": "input", "label": "Name", "name": "fullname"},
        {"type": "button", "label": "Send", "name": "send", "submit": True}], **extra}


class _Api:
    """Keeps the form that was saved and answers the read-back with it."""

    def __init__(self, ws=WS, live=None):
        self.ws, self.form = ws, live
        self.sent: list = []

    def _stored(self, dto):
        return {"id": dto["Id"], "workspaceId": self.ws, "isPrivate": dto["IsPrivate"],
                "status": dto["Status"], "state": dto["State"], "queries": [],
                "customUrl": None, "data": {"elements": [], "events": []}}

    def __call__(self, method, url, kw):
        path = url.split("example.test", 1)[1]
        if method in ("POST", "PUT") and path == "/api/FormTemplate":
            self.sent.append(kw["json"])
            self.form = self._stored(kw["json"])
            return FakeResp(200, self.form["id"] if method == "POST" else {})
        if method == "GET" and self.form and path == f"/api/FormTemplate/{self.form['id']}":
            return FakeResp(200, self.form)
        raise AssertionError(f"unexpected call {method} {path}")


def _call(action, argv, api, profile=None):
    session = FakeSession(responder=api)
    return main.dispatch(action, argv, client_builder=lambda prof: ProcesioClient(
        profile=profile or PROFILE, name="t", session=session))


def _live(api, **fields):
    api.form = {"id": "F1", "workspaceId": api.ws, "isPrivate": False, "status": 1, "state": True,
                "queries": [], "customUrl": None, "data": {"elements": [], "events": []}, **fields}
    return api


# --- 1. the link ---------------------------------------------------------------------------------

def test_a_created_form_answers_with_its_link_and_who_can_open_it():
    api = _Api()
    out = _call("form-create", ["--config", json.dumps(_config()), "--brief"], api)
    assert out["form_link"] == {"url": f"{FORMS}/forms/{api.form['id']}#{WS}",
                           "opens_for": "anyone who has the link, without a login"}


def test_a_personal_workspace_is_written_as_zeros():
    api = _Api(ws=None)
    out = _call("form-create", ["--config", json.dumps(_config())], api)
    assert out["form_link"]["url"] == f"{FORMS}/forms/{api.form['id']}#{publicurl.ZERO_WORKSPACE}"


@pytest.mark.parametrize("extra, says", [
    ({"isPrivate": True}, "signed in"),
    ({"publish": False}, "draft"),
    ({"enabled": False}, "disabled"),
])
def test_the_link_says_who_it_opens_for(extra, says):
    out = _call("form-create", ["--config", json.dumps(_config(**extra))], _Api())
    assert says in out["form_link"]["opens_for"]


def test_an_edited_form_answers_with_its_link():
    out = _call("form-edit", ["--id", "F1", "--config", json.dumps(_config())], _live(_Api()))
    assert out["form_link"]["url"] == f"{FORMS}/forms/F1#{WS}"


def test_a_dry_run_has_no_link():
    out = _call("form-create", ["--config", json.dumps(_config()), "--dry-run"], _Api())
    assert "form_link" not in out


def test_no_link_when_the_profile_names_a_web_api_host_and_no_forms_host():
    """A platform profile: Web-Api inside the cluster, and nothing about the forms host. The
    default environment's forms host is production's, which is not this installation."""
    profile = {"type": "apikey", "key": "N", "value": "V", "web_base": "https://api.example.test"}
    out = _call("form-create", ["--config", json.dumps(_config())], _Api(), profile)
    assert out["created"] is True and "form_link" not in out


# --- 2. --default-private ------------------------------------------------------------------------

@pytest.mark.parametrize("extra, flags, private", [
    ({}, [], False),                                   # unchanged without the flag
    ({}, ["--default-private"], True),
    ({"isPrivate": False}, ["--default-private"], False),   # the config is obeyed
    ({"isPrivate": True}, [], True),
])
def test_a_new_form_without_isprivate_is_private_only_when_asked(extra, flags, private):
    api = _Api()
    _call("form-create", ["--config", json.dumps(_config(**extra)), *flags], api)
    assert api.sent[0]["IsPrivate"] is private


def test_default_private_shows_in_a_dry_run():
    out = _call("form-create", ["--config", json.dumps(_config()), "--dry-run",
                                "--default-private"], _Api())
    assert out["dto"]["IsPrivate"] is True


@pytest.mark.parametrize("live_private", [True, False])
def test_an_edit_with_default_private_keeps_what_the_live_form_has(live_private):
    api = _live(_Api(), isPrivate=live_private)
    # the config lists queries, events and messages: nothing else would read the live form
    config = _config(queries=[], events=[], messages=[])
    _call("form-edit", ["--id", "F1", "--config", json.dumps(config), "--default-private"], api)
    assert api.sent[0]["IsPrivate"] is live_private


def test_an_edit_without_the_flag_still_opens_a_form_whose_config_says_nothing():
    api = _live(_Api(), isPrivate=True)
    _call("form-edit", ["--id", "F1", "--config", json.dumps(_config())], api)
    assert api.sent[0]["IsPrivate"] is False
