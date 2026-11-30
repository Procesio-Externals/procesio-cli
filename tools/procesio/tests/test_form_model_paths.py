"""form-create / form-edit resolve a data-model NAME path on the form side of a map row.

A process input mapped from `instance.currentUser.id` (the signed-in user) used to reach the
runtime as those words: the builder resolved only field names and passed any other text
through, the API accepted it, and the process received the literal text. form-set-element-event
already resolved it (fieldpath.LiveForm.model_path); the builder now runs the same resolver once
the form's data model exists. The ids below are the platform's instance tree, the same on every
form (data_shell.json, and real exports carry exactly this path)."""
from __future__ import annotations

import uuid

import pytest

from tools.procesio.dto.form import builder, fieldpath
from tools.procesio.errors import UsageError

INSTANCE = "8b49c48a-0834-40d0-920a-4c53566495a8"
CURRENT_USER = "d2bf7758-2900-48fd-8886-b9c110927134"
USER_ID = "ddd25b58-c531-4a54-95cd-6486d9a031be"
USER_EMAIL = "0bbc344b-2c85-4601-8f59-3c3d46596e94"

PID = "proc-1"
USER_VAR = "var-procesio-user-id"


def _ctx():
    return {"new_id": lambda: str(uuid.uuid4()),
            "process_vars": {PID: {"procesioUserId": USER_VAR, "note": "var-note",
                                   "out": "var-out"}}}


def _user_path(dto, leaf=USER_ID):
    return f"{dto['Data']['dataModel']['id']}.{INSTANCE}.{CURRENT_USER}.{leaf}"


def _button_event(dto, name="runBtn"):
    btn = next(e for e in dto["Data"]["elements"]
               if any(c.get("key") == "name" and c.get("value") == name for c in e["configs"]))
    return next(c["value"] for c in btn["configs"] if c["key"] == "onClickEvents")["events"][0]


def _run_form(inputs, outputs=None):
    return {"name": "F", "elements": [
        {"type": "input", "label": "Result", "name": "result"},
        {"type": "button", "label": "Run", "name": "runBtn", "events": [
            {"on": "click", "do": "process", "processId": PID, "syncRun": True,
             "inputs": inputs, "outputs": outputs or []}]}]}


def test_run_process_input_from_the_signed_in_user_holds_the_id_path():
    dto = builder.build(_run_form([{"to": "procesioUserId", "from": "instance.currentUser.id"}]),
                        _ctx())
    row = _button_event(dto)["config"]["inputMap"][0]
    assert row["left"] == {"value": USER_VAR, "isList": False, "path": {}}
    assert row["right"] == {"value": _user_path(dto), "isList": False, "path": None}
    assert "currentUser" not in row["right"]["value"]
    # the id chain walks the data model the form is saved with
    assert fieldpath.LiveForm({"data": dto["Data"]})._model_ids_ok(row["right"]["value"])


def test_field_names_and_typed_text_keep_their_existing_meaning():
    dto = builder.build(_run_form([{"to": "note", "from": "result"},
                                   {"to": "procesioUserId", "from": "hello"},
                                   {"to": "note", "from": "v1.2"}],
                                  [{"to": "result", "from": "out"}]), _ctx())
    cfg = _button_event(dto)["config"]
    field_path = cfg["inputMap"][0]["right"]["value"]
    assert field_path.split(".")[1] == fieldpath.FIELDS_NS
    assert [r["right"]["value"] for r in cfg["inputMap"][1:]] == ["hello", "v1.2"]
    assert cfg["outputMap"][0]["right"]["value"] == field_path


def test_a_field_name_declared_after_the_button_still_resolves():
    cfg = _run_form([{"to": "procesioUserId", "from": "instance.currentUser.id"},
                     {"to": "note", "from": "later"}])
    cfg["elements"].append({"type": "input", "label": "Later", "name": "later"})
    dto = builder.build(cfg, _ctx())
    rows = _button_event(dto)["config"]["inputMap"]
    assert rows[0]["right"]["value"] == _user_path(dto)
    assert rows[1]["right"]["value"].split(".")[1] == fieldpath.FIELDS_NS


def test_a_misspelled_attribute_is_refused_with_the_ones_that_exist():
    with pytest.raises(UsageError) as e:
        builder.build(_run_form([{"to": "procesioUserId", "from": "instance.currentUser.idd"}]),
                      _ctx())
    assert "'idd'" in str(e.value) and "email" in str(e.value) and "RUN_PROCESS" in str(e.value)


def test_a_form_level_event_resolves_too():
    cfg = {"name": "F", "elements": [{"type": "input", "label": "A", "name": "a"}],
           "events": [{"on": "load", "do": "process", "processId": PID, "syncRun": True,
                       "inputs": [{"to": "note", "from": "instance.currentUser.email"}]}]}
    dto = builder.build(cfg, _ctx())
    assert dto["Data"]["events"][0]["config"]["inputMap"][0]["right"]["value"] == \
        _user_path(dto, USER_EMAIL)


_QUERY = {"name": "Mine", "sql": "SELECT Id FROM <%1%> WHERE Owner = @owner AND State = @state",
          "bindings": [{"id": 1, "type": "dataStoreTable", "dataStoreId": "DS1"}]}


def test_query_parameter_from_the_signed_in_user_resolves_and_typed_values_stay():
    cfg = {"name": "F", "queries": [_QUERY],
           "elements": [{"type": "input", "label": "Count", "name": "count"}],
           "events": [{"on": "load", "do": "datastore", "operation": "query", "query": "Mine",
                       "inputs": [{"left": "@owner", "right": "instance.currentUser.id"},
                                  {"left": "@state", "right": "open"}],
                       "outputs": [{"left": "count", "right": "count"}]}]}
    dto = builder.build(cfg, _ctx())
    rows = dto["Data"]["events"][0]["config"]["inputMap"]
    assert rows[0]["right"] == _user_path(dto)
    assert rows[1]["right"] == "open"


def test_read_filter_field_resolves_and_a_filter_value_stays_typed():
    cfg = {"name": "F", "elements": [{"type": "input", "label": "Count", "name": "count"}],
           "events": [{"on": "load", "do": "datastore", "operation": "read", "dataStoreId": "DS1",
                       "filters": [{"column": "Owner", "op": "equals",
                                    "field": "instance.currentUser.id"},
                                   {"column": "Note", "op": "equals",
                                    "value": "instance.currentUser.id"}],
                       "outputs": [{"left": "count", "right": "count"}]}]}
    dto = builder.build(cfg, _ctx())
    filters = dto["Data"]["events"][0]["config"]["filters"]
    assert filters[0]["rightOperator"]["value"] == _user_path(dto)
    assert filters[1]["rightOperator"]["value"] == "instance.currentUser.id"


def test_a_filter_field_that_is_neither_a_field_nor_a_model_path_is_refused():
    cfg = {"name": "F", "elements": [{"type": "input", "label": "Count", "name": "count"}],
           "events": [{"on": "load", "do": "datastore", "operation": "read", "dataStoreId": "DS1",
                       "filters": [{"column": "Owner", "op": "equals", "field": "owner.id"}]}]}
    with pytest.raises(UsageError) as e:
        builder.build(cfg, _ctx())
    assert "'owner.id'" in str(e.value)


def test_an_add_column_from_the_signed_in_user_resolves():
    cfg = {"name": "F", "elements": [{"type": "button", "label": "Save", "name": "save", "events": [
        {"on": "click", "do": "datastore", "operation": "add", "dataStoreId": "DS1",
         "inputs": [{"left": "Owner", "right": "instance.currentUser.id"},
                    {"left": "State", "right": "open"}]}]}]}
    dto = builder.build(cfg, _ctx())
    rows = _button_event(dto, "save")["config"]["inputMap"]
    assert rows[0]["right"] == _user_path(dto)
    assert rows[1]["right"] == "open"


def test_an_edit_resolves_the_words_a_kept_live_event_still_carries():
    """A form saved before this fix holds the words in a form-level event; an edit that keeps
    the live events (no `events` in the config) writes the id path in their place."""
    live_event = {"id": "ev-1", "type": "FORM_LOAD", "action": "RUN_PROCESS", "config": {
        "processId": PID, "syncRun": True, "outputMap": [], "conditions": [],
        "inputMap": [{"id": 0, "left": USER_VAR, "right": "instance.currentUser.id"},
                     {"id": 1, "left": "var-note",
                      "right": {"value": "instance.currentUser.email", "isList": False,
                                "path": None}}]}}
    ctx = dict(_ctx(), form_id=str(uuid.uuid4()), live_events=[live_event], live_elements=[])
    dto = builder.build({"name": "F", "elements": [{"type": "input", "label": "A"}]}, ctx)
    rows = dto["Data"]["events"][0]["config"]["inputMap"]
    assert rows[0]["right"] == _user_path(dto)
    assert rows[1]["right"]["value"] == _user_path(dto, USER_EMAIL)
