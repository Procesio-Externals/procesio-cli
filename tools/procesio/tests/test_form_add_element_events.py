"""form-add-element: a new control's events resolve against the LIVE form.

Two gaps closed here (todo/done/procesio-form-add-element-query-events.md):

* a QUERY event could not be added at all: the build context held no saved queries, so every
  query name failed with "known: (none)" although the form had it. A live GET keeps the queries
  at the TOP level of the template (`form["queries"]`), not inside `Data`.
* a map naming an EXISTING field kept the bare name (the builder only knows the controls it
  builds in the same call). The API accepts such a row and the event then sends the name as
  text or fills nothing. Data Store maps and RUN_PROCESS maps now go through the same
  resolvers as form-set-element-event.
"""
from __future__ import annotations

import copy
import json

import pytest

from tools.procesio import main
from tools.procesio.client import ProcesioClient
from tools.procesio.dto.form import addelement
from tools.procesio.dto.form import fieldpath
from tools.procesio.errors import UsageError
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V", "workspace_id": "WS1"}
ROOT = "65396456-36bf-4d9f-8d32-63a4a9e5c8c0"
FIELDS_NS = fieldpath.FIELDS_NS
QID = "11111111-1111-1111-1111-111111111111"
PRODUCT_EL, PRODUCT_VAL = "aaaaaaaa-1111-1111-1111-111111111111", "bbbbbbbb-2222-2222-2222-222222222222"
COUNT_EL, COUNT_VAL = "aaaaaaaa-3333-3333-3333-333333333333", "bbbbbbbb-4444-4444-4444-444444444444"
PICK_EL, PICK_SRC, PICK_TYPE = ("aaaaaaaa-5555-5555-5555-555555555555",
                                "bbbbbbbb-6666-6666-6666-666666666666",
                                "bbbbbbbb-7777-7777-7777-777777777777")
SQL = "SELECT Product, Qty FROM  <%1%>\nWHERE <%2%> = @product"


def _input(el_id, val_id, name):
    return {"id": el_id, "type": "input", "section": "body", "parentId": None, "category": "field",
            "configs": [{"id": val_id, "key": "value", "value": ""},
                        {"id": el_id[:-4] + "9999", "key": "name", "value": name}]}


def _sub_model(el_id, name, attrs):
    return {"id": el_id, "dataTypeId": el_id, "name": name, "parentDataTypeId": FIELDS_NS,
            "isDataModel": True,
            "attributes": [{"id": i, "name": n, "parentDataTypeId": el_id} for i, n in attrs]}


def _live_form(queries=None) -> dict:
    """GET /api/FormTemplate/{id}: two inputs and a dropdown, one saved query at the top level."""
    pick = {"id": PICK_EL, "type": "select", "section": "body", "parentId": None,
            "category": "field",
            "configs": [{"id": "cccccccc-0000-0000-0000-000000000001", "key": "value", "value": ""},
                        {"id": "cccccccc-0000-0000-0000-000000000002", "key": "name", "value": "pick"},
                        {"id": PICK_TYPE, "key": "sourceType", "value": ""},
                        {"id": PICK_SRC, "key": "sourceValue", "value": []}]}
    return {
        "id": "F1", "name": "Stock", "isPrivate": False, "type": 1, "status": 1, "state": True,
        "assignees": [], "customUrl": None,
        "queries": [{"id": QID, "name": "Find product", "value": SQL, "variable": [],
                     "parameters": ["@product"], "timeoutSeconds": None}]
        if queries is None else queries,
        "data": {
            "code": "",
            "elements": [_input(PRODUCT_EL, PRODUCT_VAL, "product"),
                         _input(COUNT_EL, COUNT_VAL, "count"), pick],
            "variables": [{"id": ROOT, "dataType": ROOT, "name": "form", "type": 20}],
            "dataModel": {"id": ROOT, "name": "form", "attributes": [
                {"id": FIELDS_NS, "dataTypeId": FIELDS_NS, "name": "fields",
                 "parentDataTypeId": ROOT, "isDataModel": True, "attributes": [
                     _sub_model(PRODUCT_EL, "product", [(PRODUCT_VAL, "value")]),
                     _sub_model(COUNT_EL, "count", [(COUNT_VAL, "value")]),
                     _sub_model(PICK_EL, "pick", [("cccccccc-0000-0000-0000-000000000001", "value"),
                                                   (PICK_SRC, "sourceValue")]),
                 ]}]},
        },
    }


def _button(event: dict, name="find") -> dict:
    return {"type": "button", "name": name, "label": "Find", "events": [event]}


QUERY_EVENT = {"on": "click", "do": "datastore", "operation": "query", "query": "Find product",
               "inputs": [{"left": "@product", "right": "product"}],
               "outputs": [{"left": "count", "right": "count"}]}


def _call(argv, session):
    return main.dispatch(
        "form-add-element", argv,
        client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t", session=session))


def _path(el, val):
    return fieldpath.build(ROOT, el, val)


def _event_of(body: dict, name: str) -> dict:
    el = next(e for e in body["Data"]["elements"]
              if any(c.get("key") == "name" and c.get("value") == name for c in e["configs"]))
    slot = next(c for c in el["configs"] if c.get("key") == "onClickEvents")
    (event,) = slot["value"]["events"]
    return event


# -- the query event ---------------------------------------------------------------------------

def test_a_query_event_lands_in_one_save_with_the_live_query():
    form = _live_form()
    s = FakeSession(queue=[FakeResp(200, form), FakeResp(200, {})])
    out = _call(["--id", "F1", "--elements", json.dumps(_button(QUERY_EVENT))], s)
    get, put = s.calls
    assert get["method"] == "GET" and put["method"] == "PUT"
    event = _event_of(put["json"], "find")
    assert event["action"] == "RUN_DATA_STORE_OPERATION"
    cfg = event["config"]
    assert cfg["queryId"] == QID and cfg["operation"] == "QUERY" and cfg["dataStoreId"] is None
    # an EXISTING field, by name, becomes its value path on both sides of the map
    assert cfg["inputMap"] == [{"id": 0, "left": "@product", "right": _path(PRODUCT_EL, PRODUCT_VAL)}]
    assert {r["left"]: r["right"] for r in cfg["outputMap"]} == {
        "rows": "", "columns": "", "count": _path(COUNT_EL, COUNT_VAL), "success": ""}
    # the queries are read, never written: the PUT echoes them unchanged
    assert put["json"]["Queries"] == form["queries"]
    assert out["applied"] is True
    assert out["added"][0]["events"] == [{"slot": "onClickEvents", "type": "CLICK",
                                          "action": "RUN_DATA_STORE_OPERATION",
                                          "queryId": QID, "query": "Find product"}]


def test_the_query_resolves_by_id_too():
    ev = {**QUERY_EVENT, "query": QID.upper()}
    s = FakeSession(queue=[FakeResp(200, _live_form()), FakeResp(200, {})])
    _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    assert _event_of(s.calls[1]["json"], "find")["config"]["queryId"] == QID


def test_an_unknown_query_fails_before_any_put_and_lists_the_real_names():
    ev = {**QUERY_EVENT, "query": "Nope"}
    s = FakeSession(queue=[FakeResp(200, _live_form())])
    with pytest.raises(UsageError, match="known: 'Find product'"):
        _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    assert [c["method"] for c in s.calls] == ["GET"]


def test_a_parameter_spelled_differently_fails_before_any_put():
    ev = {**QUERY_EVENT, "inputs": [{"left": "product", "right": "product"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form())])
    with pytest.raises(UsageError, match="name parameters exactly as declared"):
        _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    assert [c["method"] for c in s.calls] == ["GET"]


def test_an_unknown_output_fails_before_any_put():
    ev = {**QUERY_EVENT, "outputs": [{"left": "total", "right": "count"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form())])
    with pytest.raises(UsageError, match="rows | columns | count | success"):
        _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    assert [c["method"] for c in s.calls] == ["GET"]


def test_a_misspelled_field_on_an_output_fails_before_any_put():
    ev = {**QUERY_EVENT, "outputs": [{"left": "count", "right": "cuont"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form())])
    with pytest.raises(UsageError, match="'find' onClickEvents"):
        _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    assert [c["method"] for c in s.calls] == ["GET"]


def test_dry_run_shows_the_resolved_event_and_writes_nothing():
    s = FakeSession(queue=[FakeResp(200, _live_form())])
    out = _call(["--id", "F1", "--dry-run", "--elements", json.dumps(_button(QUERY_EVENT))], s)
    assert [c["method"] for c in s.calls] == ["GET"]
    assert out["dry_run"] is True and out["applied"] is False
    assert out["added"][0]["events"][0]["queryId"] == QID


def test_rows_into_an_existing_dropdown_go_to_its_source_and_warn_without_a_limit():
    ev = {**QUERY_EVENT, "outputs": [{"left": "rows", "right": "pick"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form()), FakeResp(200, {})])
    out = _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    cfg = _event_of(s.calls[1]["json"], "find")["config"]
    assert {r["left"]: r["right"] for r in cfg["outputMap"]}["rows"] == _path(PICK_EL, PICK_SRC)
    warnings = out.get("warnings") or []
    assert any("no LIMIT" in w and "LIMIT 100" in w for w in warnings)      # a dropdown: 100
    assert any("no source type" in w for w in warnings)                     # and it shows nothing yet


def test_a_query_with_a_limit_fills_a_dropdown_without_the_limit_warning():
    form = _live_form()
    form["queries"][0]["value"] = SQL + " LIMIT 100"
    ev = {**QUERY_EVENT, "outputs": [{"left": "rows", "right": "pick"}]}
    s = FakeSession(queue=[FakeResp(200, form), FakeResp(200, {})])
    out = _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    assert not any("LIMIT" in w for w in out.get("warnings") or [])


def test_a_typed_value_on_an_input_is_reported():
    ev = {**QUERY_EVENT, "inputs": [{"left": "@product", "right": "Oven X"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form()), FakeResp(200, {})])
    out = _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    assert out["typed_values"] == [{"element": "find", "left": "@product", "value": "Oven X"}]


def test_a_new_field_in_the_same_call_resolves_as_well():
    new_input = {"type": "input", "name": "qty"}
    ev = {**QUERY_EVENT, "outputs": [{"left": "count", "right": "qty"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form()), FakeResp(200, {})])
    _call(["--id", "F1", "--elements", json.dumps([new_input, _button(ev)])], s)
    body = s.calls[1]["json"]
    qty = next(e for e in body["Data"]["elements"]
               if any(c.get("value") == "qty" for c in e["configs"] if c.get("key") == "name"))
    qty_val = next(c["id"] for c in qty["configs"] if c.get("key") == "value")
    cfg = _event_of(body, "find")["config"]
    assert {r["left"]: r["right"] for r in cfg["outputMap"]}["count"] == _path(qty["id"], qty_val)


# -- RUN_PROCESS events added the same way -----------------------------------------------------

def _process(var_id="99999999-0000-0000-0000-000000000001"):
    return {"id": "P1", "variables": [{"id": var_id, "name": "tz", "isList": False,
                                       "direction": 1}]}


def test_a_run_process_event_maps_an_existing_field_and_the_variable_id():
    ev = {"on": "click", "do": "process", "processId": "P1",
          "inputs": [{"to": "tz", "from": "product"}]}

    def responder(method, url, kw):
        if method == "GET" and "FormTemplate" in url:
            return FakeResp(200, _live_form())
        if method == "GET":
            return FakeResp(200, _process())
        return FakeResp(200, {})

    s = FakeSession(responder=responder)
    _call(["--id", "F1", "--elements", json.dumps(_button(ev, "go"))], s)
    put = next(c for c in s.calls if c["method"] == "PUT")
    (row,) = _event_of(put["json"], "go")["config"]["inputMap"]
    assert row["left"]["value"] == "99999999-0000-0000-0000-000000000001"
    assert row["right"]["value"] == _path(PRODUCT_EL, PRODUCT_VAL)


# -- the splice itself -------------------------------------------------------------------------

def test_add_elements_reads_the_top_level_queries_and_never_changes_them():
    form = _live_form()
    before = copy.deepcopy(form)
    warnings: list = []
    data = addelement.add_elements(form, [_button(QUERY_EVENT)], warnings=warnings)
    assert form == before
    assert "queries" not in data and "Queries" not in data
    assert warnings == []


def test_add_elements_without_queries_still_names_none():
    with pytest.raises(UsageError, match=r"known: \(none\)"):
        addelement.add_elements(_live_form(queries=[]), [_button(QUERY_EVENT)])


# -- review fixes (2026-11-30) -------------------------------------------------------------------

def test_a_filter_naming_an_existing_field_gets_its_value_path():
    # the builder writes a field named in a filter as a marker that only form-create's late pass
    # resolved; a splice used to save the marker itself
    ev = {"on": "click", "do": "datastore", "operation": "read", "dataStoreId": "S1",
          "filters": [{"column": "Product", "field": "product"}],
          "outputs": [{"left": "count", "right": "count"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form()), FakeResp(200, {})])
    _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    cfg = _event_of(s.calls[1]["json"], "find")["config"]
    value = cfg["filters"][0]["rightOperator"]["value"]
    assert value == _path(PRODUCT_EL, PRODUCT_VAL) and "\x00" not in json.dumps(cfg)


def test_a_typed_value_stays_typed_even_when_it_matches_a_field_name():
    ev = {**QUERY_EVENT, "inputs": [{"left": "@product", "value": "product"}]}
    s = FakeSession(queue=[FakeResp(200, _live_form()), FakeResp(200, {})])
    _call(["--id", "F1", "--elements", json.dumps(_button(ev))], s)
    cfg = _event_of(s.calls[1]["json"], "find")["config"]
    assert cfg["inputMap"] == [{"id": 0, "left": "@product", "right": "product"}]
    assert "\x00" not in json.dumps(s.calls[1]["json"])


def test_form_create_keeps_a_typed_value_typed_and_never_ships_the_mark():
    import itertools
    from tools.procesio.dto.form import builder as fb
    cnt = itertools.count(1)
    cfg = {"name": "Stock", "elements": [
        {"type": "input", "name": "product"},
        {"type": "button", "name": "find", "events": [
            {"on": "click", "do": "datastore", "operation": "query", "query": "Q",
             "inputs": [{"left": "@product", "value": "product"}]}]}],
        "queries": [{"name": "Q", "sql": "SELECT 1 FROM t WHERE x = @product"}]}
    dto = fb.build(cfg, {"new_id": lambda: f"00000000-0000-0000-0000-{next(cnt):012d}"})
    assert fb.TYPED_MARK not in json.dumps(dto)
    button = next(e for e in dto["Data"]["elements"] if e["type"] == "button")
    slot = next(c for c in button["configs"] if c["key"] == "onClickEvents")
    assert slot["value"]["events"][0]["config"]["inputMap"][0]["right"] == "product"


def test_a_list_valued_process_variable_is_mapped_as_a_list():
    ev = {"on": "click", "do": "process", "processId": "P1",
          "outputs": [{"to": "count", "from": "rows"}]}

    def responder(method, url, kw):
        if method == "GET" and "FormTemplate" in url:
            return FakeResp(200, _live_form())
        if method == "GET":
            return FakeResp(200, {"id": "P1", "variables": [
                {"id": "99999999-0000-0000-0000-000000000002", "name": "rows", "isList": True,
                 "direction": 2}]})
        return FakeResp(200, {})

    s = FakeSession(responder=responder)
    _call(["--id", "F1", "--elements", json.dumps(_button(ev, "go"))], s)
    put = next(c for c in s.calls if c["method"] == "PUT")
    (row,) = _event_of(put["json"], "go")["config"]["outputMap"]
    assert row["left"]["isList"] is True and row["right"]["isList"] is True
