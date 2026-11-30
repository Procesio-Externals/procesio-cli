"""A credential's `label` (Web-Api v3.3): the connector type it is labelled for.

The server trims a label and stores an empty or absent one as null, so a desired-state PUT that
leaves it out takes the credential out of every labelled connector's dropdown. Create, edit and
copy must therefore carry it (todo/procesio-action-core-2-2-adoption.md).
"""
from __future__ import annotations

import json

import pytest

from tools.procesio import errors, main
from tools.procesio.errors import UsageError
from tools.procesio.client import ProcesioClient
from tools.procesio.dto import framework
from tools.procesio.dto.credential import builder as cb
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V", "workspace_id": "WS1"}
TEMPLATE = {"gid": "G", "pid": "P", "name": "REST API", "type": 1,
            "properties": [{"id": "url", "label": "URL", "type": "text"}]}


def _call(action, argv, session):
    return main.dispatch(action, argv, client_builder=lambda prof: ProcesioClient(
        profile=APIKEY, name="t", session=session))


def test_the_schema_takes_a_label_or_null():
    for label in ("Acme", None, ""):
        framework.validate_config(cb.COMPONENT, {"template": "REST API", "name": "x",
                                                  "label": label, "properties": {"URL": "https://a"}})


def test_the_schema_refuses_a_label_past_the_server_limit():
    # Web-Api v3.3 stores the label in VARCHAR(50) and refuses 51 with code 131 (measured on prod)
    base = {"template": "REST API", "name": "x", "properties": {"URL": "https://a"}}
    framework.validate_config(cb.COMPONENT, {**base, "label": "a" * 50})
    with pytest.raises(UsageError):
        framework.validate_config(cb.COMPONENT, {**base, "label": "a" * 51})


def test_the_label_limit_hint_names_the_real_limit():
    exc = errors.ProcesioAPIError(400, "HTTP 400", {"body": [
        {"statusCode": 131, "value": "The credential label can have at most 50 characters.",
         "target": "Label"}]})
    _, _, details, _ = errors.classify(exc)
    assert "50" in details["hints"][0] and "255" not in details["hints"][0]


def test_build_sends_the_label_it_is_given():
    dto = cb.build({"template": "REST API", "name": "x", "label": "Acme",
                    "properties": {"URL": "https://a"}}, {"template": TEMPLATE})
    assert dto["label"] == "Acme"
    assert "label" not in cb.build({"template": "REST API", "name": "x",
                                    "properties": {"URL": "https://a"}}, {"template": TEMPLATE})


def _edit_session(current_label):
    live = {"gid": "C1", "name": "x", "label": current_label, "properties": []}

    def responder(method, url, kw):
        if method == "GET" and url.endswith("/api/Credentials/types"):
            return FakeResp(200, [TEMPLATE])
        if method == "GET" and url.endswith("/api/Credentials/C1"):
            return FakeResp(200, live)
        if url.endswith("/api/Credentials/test"):
            return FakeResp(200, {"isSuccess": True})
        return FakeResp(200, {})
    return FakeSession(responder=responder)


def _put(session):
    return next(c for c in session.calls if c["method"] == "PUT")["json"]


def test_an_edit_that_does_not_name_the_label_keeps_the_current_one():
    s = _edit_session("Acme")
    cfg = {"template": "REST API", "name": "renamed", "properties": {"URL": "https://b"}}
    _call("credential-edit", ["--id", "C1", "--config", json.dumps(cfg)], s)
    assert _put(s)["label"] == "Acme"


def test_an_edit_can_change_or_clear_the_label():
    for given in ("Other", None):
        s = _edit_session("Acme")
        cfg = {"template": "REST API", "name": "x", "label": given, "properties": {"URL": "https://b"}}
        _call("credential-edit", ["--id", "C1", "--config", json.dumps(cfg)], s)
        assert _put(s)["label"] == given


def test_the_copy_keeps_the_label():
    src = {"gid": "C1", "name": "Mail", "gtid": "G", "gtpid": "P", "type": 1, "status": 1,
           "label": "Acme", "properties": [{"id": "p", "value": "v"}]}

    def responder(method, url, kw):
        if method == "GET" and url.endswith("/api/Credentials/C1"):
            return FakeResp(200, src)
        if method == "GET" and url.endswith("/api/Credentials"):
            return FakeResp(200, {"pageItems": []})
        if url.endswith("/api/Credentials/test"):
            return FakeResp(200, {"isSuccess": True})
        return FakeResp(200, {"gid": "NEW"})

    s = FakeSession(responder=responder)
    _call("credential-copy", ["--id", "C1", "--from-workspace-id", "SRC", "--workspace-id", "DST"], s)
    saved = next(c for c in s.calls if c["method"] == "POST" and c["url"].endswith("/api/Credentials"))
    assert saved["json"]["label"] == "Acme"


def test_the_list_actions_take_a_label_filter():
    s = FakeSession(queue=[FakeResp(200, {"pageItems": []})])
    _call("get-credentials-list-by-typeid", ["--typeId", "T1", "--label", "Acme"], s)
    assert s.calls[0]["params"].get("label") == "Acme"


def test_the_new_upload_codes_get_a_hint():
    exc = errors.ProcesioAPIError(400, "HTTP 400", {"body": [
        {"statusCode": 272, "value": "unknown key", "target": "CredentialDefaults"}]})
    code, _, details, _ = errors.classify(exc)
    assert details["procesio_codes"] == [272]
    assert "be_id" in details["hints"][0]
