"""What a caller's value cannot do: change which route a call reaches, load a file as a form
control, or remove parts of a live resource without saying so."""
from __future__ import annotations

import types

import pytest

from tools.procesio.client import ProcesioClient
from tools.procesio.dto.datatype import builder as datatype
from tools.procesio.dto.document import builder as document
from tools.procesio.dto.form import builder as form
from tools.procesio.errors import RemovalBlocked, UsageError
from tools.procesio.handlers import dto_actions
from tools.procesio.tests.conftest import FakeResp, FakeSession

_ID = "11111111-1111-4111-8111-111111111111"
_PROFILE = {"type": "apikey", "key": "N", "value": "V", "workspace_id": "WS"}


@pytest.mark.parametrize("path", [
    f"/api/Schedules/../Projects/{_ID}",
    f"/api/Projects/{_ID}?x=1#y/payload",
    f"/api/Projects/{_ID}#y",
    "/api/Projects/./x",
    "/api/Projects/..%2FCredentials",
    "/api/Projects/%2e%2e/Credentials",
    "/api/Projects\\..\\Credentials",
    "/api/Projects/a\nb",
])
def test_a_path_that_would_reach_another_route_is_refused_before_it_is_sent(path):
    session = FakeSession(queue=[FakeResp(200, {})])
    client = ProcesioClient(profile=_PROFILE, name="t", session=session)
    for send in (lambda: client.get(path), lambda: client.post(path, {}),
                 lambda: client.request_bytes("GET", path)):
        with pytest.raises(UsageError):
            send()
    assert session.calls == []


def test_an_ordinary_path_is_sent_with_its_query_beside_it():
    session = FakeSession(queue=[FakeResp(200, {"ok": True})])
    client = ProcesioClient(profile=_PROFILE, name="t", session=session)
    assert client.get(f"/api/Projects/{_ID}/payload", {"a": "b"}) == {"ok": True}
    assert session.calls[0]["url"].endswith(f"/api/Projects/{_ID}/payload")


@pytest.mark.parametrize("kind", ["../data_shell", "..\\data_shell", "input/../input", "", "nosuch"])
def test_a_form_control_type_is_a_name_from_the_list(kind):
    form._golden.cache_clear()
    with pytest.raises(UsageError, match="unknown form control type"):
        form._golden(kind)
    assert form._golden("input")


class _Reads:
    """A client that answers a GET from a table and records every other call."""
    def __init__(self, answers):
        self.answers, self.writes = answers, []

    def get(self, path, *a, **k):
        return self.answers[path]

    def put(self, path, *a, **k):
        self.writes.append(("PUT", path))

    def delete(self, path, *a, **k):
        self.writes.append(("DELETE", path))

    def post(self, path, *a, **k):
        self.writes.append(("POST", path))


def test_a_data_model_edit_names_the_attributes_it_would_remove():
    client = _Reads({f"/api/DataTypes/{_ID}": {"attributes": [{"name": "a", "id": "1"}, {"name": "B", "id": "2"}]}})
    assert datatype._removals(client, _ID, {"name": "m", "attributes": [{"name": "b", "type": "string"}]}, None, {})         == {"attribute(s)": ["a"]}
    assert datatype._removals(client, _ID, {"name": "m", "fromJson": {"x": 1}}, None, {}) == {}


def test_a_document_edit_names_the_variables_it_would_remove():
    client = _Reads({f"/api/DocumentTemplate/{_ID}": {"result": {"variables": [{"name": "who"}, {"name": "when"}]}}})
    assert document._removals(client, _ID, {"variables": [{"name": "who"}]}, None, {}) == {"variable(s)": ["when"]}


def _element(name):
    return {"id": name + "-id", "configs": [{"key": "name", "value": name, "id": name + "-cfg"}]}


def test_a_form_dry_run_names_the_elements_it_would_remove():
    ctx = {"_live": {"form_elements": ["fullName", "submit"]}}
    assert form._removals(None, _ID, {}, {"Data": {"elements": [_element("submit")]}}, ctx)         == {"element(s)": ["fullName"]}
    assert form._removals(None, _ID, {}, None, ctx) == {}


def test_a_form_edit_that_removes_an_element_is_refused_before_the_write(monkeypatch):
    client = _Reads({f"/api/FormTemplate/{_ID}": {"data": {"elements": [_element("fullName"), _element("submit")]}}})
    monkeypatch.setattr(form, "build", lambda config, ctx: {"Data": {"elements": [_element("submit")]}})
    config = {"queries": [], "events": [], "messages": {}}
    with pytest.raises(RemovalBlocked) as refused:
        form._edit(client, _ID, config, {"_live": {}})
    assert refused.value.removed == {"element(s)": ["fullName"]} and client.writes == []


def _edit_args(**over):
    return types.SimpleNamespace(**{"id": _ID, "dry_run": False, "allow_remove": False, "force": False,
                                    "no_types": False, "config": None, **over})


def _edit_of_a_data_model(monkeypatch, config, **over):
    client = _Reads({f"/api/DataTypes/{_ID}": {"attributes": [{"name": "a", "id": "1", "dataTypeId": "x"}]}})
    monkeypatch.setattr(dto_actions, "_load_config", lambda args: config)
    monkeypatch.setattr(dto_actions.framework, "prepare", lambda component, c, cfg: {"model_ids": {}})
    monkeypatch.setattr(dto_actions.framework, "validate_config", lambda component, cfg: None)
    monkeypatch.setattr(dto_actions.framework, "build_edit_dto", lambda *a, **k: {})
    monkeypatch.setattr(dto_actions, "_gate", lambda *a, **k: None)
    monkeypatch.setattr(dto_actions, "_shown", lambda key, value, args: {key: value})
    return client, dto_actions._make_edit(datatype.COMPONENT), _edit_args(**over)


def test_an_edit_that_removes_something_is_refused_and_writes_nothing(monkeypatch):
    client, edit, args = _edit_of_a_data_model(monkeypatch, {"name": "m", "attributes": [{"name": "b", "type": "string"}]})
    with pytest.raises(RemovalBlocked) as refused:
        edit(client, args)
    assert refused.value.removed == {"attribute(s)": ["a"]} and client.writes == []


def test_a_dry_run_says_what_the_edit_would_remove(monkeypatch):
    client, edit, args = _edit_of_a_data_model(
        monkeypatch, {"name": "m", "attributes": [{"name": "b", "type": "string"}]}, dry_run=True)
    out = edit(client, args)
    assert out["would_remove"] == {"attribute(s)": ["a"]} and client.writes == []
    assert any("REMOVE" in w for w in out["warnings"])


def test_an_edit_that_keeps_everything_is_not_stopped_by_the_removal_check(monkeypatch):
    client, edit, args = _edit_of_a_data_model(
        monkeypatch, {"name": "m", "attributes": [{"name": "a", "type": "string"}]}, dry_run=True)
    assert "would_remove" not in edit(client, args)
