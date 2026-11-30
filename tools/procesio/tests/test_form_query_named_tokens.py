"""A saved form query may name its stores and columns, as a Query Store node does.

Without it a writer looks up the id of every table and column and lists them as bindings by
hand, which is where a tag ends up pointing at the wrong column. `{{ds:Store}}` and
`{{col:Store.Column}}` are resolved from the workspace's Data Store list instead.
"""
from __future__ import annotations

import json

import pytest

from tools.procesio import main
from tools.procesio.client import ProcesioClient
from tools.procesio.errors import UsageError
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V", "workspace_id": "WS1"}
QID = "11111111-1111-1111-1111-111111111111"
STORES = {"pageItems": [{"id": "store-p", "name": "Products", "columns": [
    {"name": "Sku", "columnId": "col-sku"}, {"name": "Qty", "columnId": "col-qty"}]}]}


def _call(action, argv, session):
    return main.dispatch(
        action, argv,
        client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t", session=session))


def _form(queries=None) -> dict:
    return {"id": "F1", "name": "Stock", "isPrivate": False, "type": 1, "status": 1,
            "state": True, "assignees": [], "customUrl": None, "queries": queries or [],
            "data": {"code": "", "elements": []}}


def test_named_stores_and_columns_become_tags_and_bindings():
    sql = "SELECT {{col:Products.Qty}} FROM {{ds:Products}} WHERE {{col:Products.Sku}} = @sku"
    stored = _form([{"id": QID, "name": "Stock of one", "value": "x", "variable": [],
                     "parameters": ["@sku"], "timeoutSeconds": None}])
    s = FakeSession(queue=[FakeResp(200, STORES), FakeResp(200, _form()), FakeResp(200, {}),
                           FakeResp(200, stored)])
    _call("form-set-saved-statement",
          ["--form-id", "F1", "--query-id", QID, "--name", "Stock of one", "--sql", sql], s)
    put = next(c for c in s.calls if c["method"] == "PUT")
    q = put["json"]["Queries"][0]
    assert "{{" not in q["value"]
    assert [t in q["value"] for t in ("<%1%>", "<%2%>", "<%3%>")] == [True, True, True]
    by_tag = {b["id"]: b for b in q["variable"]}
    assert by_tag[1]["columnId"] == "col-qty" and by_tag[1]["dataStoreId"] == "store-p"
    assert by_tag[2]["type"] == "dataStoreTable" and by_tag[2]["dataStoreId"] == "store-p"
    assert by_tag[3]["columnId"] == "col-sku"
    assert [p.lstrip("@") for p in q["parameters"]] == ["sku"]


def test_names_and_explicit_bindings_together_are_refused():
    s = FakeSession(queue=[])
    with pytest.raises(UsageError):
        main.dispatch(
            "form-set-saved-statement",
            ["--form-id", "F1", "--name", "Q", "--sql", "SELECT 1 FROM {{ds:Products}}",
             "--bindings", json.dumps([{"id": 1, "type": "dataStoreTable", "dataStoreId": "x"}])],
            client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t", session=s))


def test_an_unknown_column_names_the_ones_the_store_has():
    s = FakeSession(queue=[FakeResp(200, STORES)])
    with pytest.raises(UsageError, match="known: qty, sku"):
        main.dispatch(
            "form-set-saved-statement",
            ["--form-id", "F1", "--name", "Q", "--sql", "SELECT {{col:Products.Price}} FROM {{ds:Products}}"],
            client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t", session=s))
