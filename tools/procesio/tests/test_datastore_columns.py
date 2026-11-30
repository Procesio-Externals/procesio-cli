"""datastore-create / -update / -modify-column column handling - zero live HTTP.

A column's dataTypeId may be a type name (mapped to the platform GUID the tool already ships in
dto/data/platform_types.json), and a create with columns but no primary key is refused BEFORE
the request: PROCESIO answers it with a bare 400 / statusCode 502 / target Columns.
"""
from __future__ import annotations

import json

import pytest

from tools.procesio import errors, main
from tools.procesio.client import ProcesioClient
from tools.procesio.dto import refdata
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V"}
STRING = "0317bfee-b2f5-4bde-bfe8-121212121214"
INTEGER = "0317bfee-b2f5-4bde-bfe8-121212121211"
DATETIME = "0317bfee-b2f5-4bde-bfe8-121212121218"
MODEL = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def _run(action, payload, sess=None, extra=()):
    sess = sess or FakeSession(queue=[FakeResp(200, {"id": "NEW"})])
    out = main.dispatch(action, ["--payload", json.dumps(payload), *extra],
                        client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t",
                                                                   session=sess))
    return out, sess


@pytest.mark.parametrize("name,guid", [
    ("string", STRING), ("integer", INTEGER), ("double", "0317bfee-b2f5-4bde-bfe8-121212121213"),
    ("float", "0317bfee-b2f5-4bde-bfe8-121212121212"),
    ("boolean", "0317bfee-b2f5-4bde-bfe8-121212121210"), ("datetime", DATETIME),
    ("guid", "0317bfee-b2f5-4bde-bfe8-121212121222"),
    ("json", "0317bfee-b2f5-4bde-bfe8-121212121220"),
    ("object", "0317bfee-b2f5-4bde-bfe8-121212121221"),
    ("String", STRING), ("int", INTEGER), ("DateTime", DATETIME),
])
def test_type_names_map_to_their_guids(name, guid):
    _, sess = _run("datastore-create", {"name": "T", "columns": [
        {"name": "k", "dataTypeId": name, "isPrimaryKey": True}]})
    assert sess.calls[-1]["json"]["columns"][0]["dataTypeId"] == guid


def test_the_mapping_is_the_bundled_platform_table():
    for d in refdata.platform_types()["primary"]:
        assert refdata.primitive_type_id(d["name"]) == d["id"]


def test_type_and_datatype_keys_are_accepted_and_become_datatypeid():
    _, sess = _run("datastore-create", {"name": "T", "columns": [
        {"name": "k", "type": "string", "isPrimaryKey": True},
        {"name": "n", "dataType": "integer"}]})
    cols = sess.calls[-1]["json"]["columns"]
    assert cols[0] == {"name": "k", "dataTypeId": STRING, "isPrimaryKey": True}
    assert cols[1] == {"name": "n", "dataTypeId": INTEGER}


def test_guids_and_data_model_ids_pass_through_unchanged():
    payload = {"name": "T", "columns": [
        {"name": "k", "dataTypeId": STRING, "isPrimaryKey": True},
        {"name": "m", "dataTypeId": MODEL}]}
    _, sess = _run("datastore-create", payload)
    assert sess.calls[-1]["json"] == payload


def test_pascal_case_payload_keeps_its_keys():
    _, sess = _run("datastore-create", {"Name": "T", "Columns": [
        {"Name": "k", "DataTypeId": "string", "IsPrimaryKey": True}]})
    assert sess.calls[-1]["json"]["Columns"][0]["DataTypeId"] == STRING


def test_an_unknown_type_name_is_refused_before_the_request():
    sess = FakeSession()
    with pytest.raises(errors.UsageError, match=r"columns\[0\].*unknown column type 'text2'"):
        _run("datastore-create", {"name": "T", "columns": [
            {"name": "k", "dataTypeId": "text2", "isPrimaryKey": True}]}, sess)
    assert sess.calls == []


def test_columns_without_a_primary_key_are_refused_before_the_request():
    sess = FakeSession()
    with pytest.raises(errors.UsageError, match="needs a primary key"):
        _run("datastore-create", {"name": "T", "columns": [
            {"name": "k", "dataTypeId": "string"}, {"name": "v", "dataTypeId": "integer",
                                                   "isPrimaryKey": False}]}, sess)
    assert sess.calls == []


def test_update_with_columns_needs_a_primary_key_too():
    sess = FakeSession()
    with pytest.raises(errors.UsageError, match="needs a primary key"):
        _run("datastore-update", {"id": "D1", "name": "T", "columns": [
            {"name": "k", "dataTypeId": "string"}]}, sess)
    assert sess.calls == []


def test_a_store_without_columns_or_with_an_empty_list_needs_no_key():
    _, sess = _run("datastore-create", {"name": "T"})
    assert sess.calls[-1]["json"] == {"name": "T"}
    _, sess = _run("datastore-create", {"name": "T", "columns": []})
    assert sess.calls[-1]["json"] == {"name": "T", "columns": []}


def test_a_composite_key_is_accepted():
    _, sess = _run("datastore-create", {"name": "T", "columns": [
        {"name": "a", "dataTypeId": "string", "isPrimaryKey": True},
        {"name": "b", "dataTypeId": "integer", "isPrimaryKey": True}]})
    assert sess.calls[-1]["method"] == "POST"


def test_modify_column_maps_the_updated_columns_type():
    sess = FakeSession(queue=[FakeResp(200, {})])
    main.dispatch("datastore-modify-column",
                  ["--id", "11111111-1111-1111-1111-111111111111", "--payload",
                   json.dumps({"originalColumn": {"name": "A"},
                               "updatedColumn": {"name": "A", "dataTypeId": "datetime"}})],
                  client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t",
                                                             session=sess))
    assert sess.calls[-1]["json"]["updatedColumn"]["dataTypeId"] == DATETIME
    assert sess.calls[-1]["json"]["originalColumn"] == {"name": "A"}


def test_create_help_lists_the_type_guids_and_the_primary_key_rule(capsys):
    with pytest.raises(SystemExit):
        main.dispatch("datastore-create", ["--help"])
    # argparse wraps at spaces AND hyphens and splits words longer than the width: compare
    # with every whitespace removed.
    text = "".join(capsys.readouterr().out.split())
    for d in refdata.platform_types()["primary"]:
        assert f"{d['name'].lower()}={d['id']}" in text
    assert '"isPrimaryKey":true' in text
