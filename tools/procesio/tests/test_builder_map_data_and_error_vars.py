"""Two builder gaps agents hit while building processes from a compact config.

1. `mapData` on a Map Data action. The config could not assign a literal or another variable
   to a variable, so an agent used a Trim action as a setter. The runtime and designer row
   shapes pinned here are the ones designer-built exports carry.
2. `onError` minted its `<id>_error` variable inside the build loop, after every binding had
   been resolved, so no other action of the same config could bind it or its `.message`.
Pure: no network, ids from a counter.
"""
from __future__ import annotations

import itertools

import pytest

from tools.procesio.dto import framework
from tools.procesio.dto.process import builder as pb
from tools.procesio.errors import UsageError

MAP_PID = "d7ffa148-c29b-4e33-bb32-0171f2fb5a56"
MESSAGE_ATTR = "737254e9-368c-40cd-b4b5-eb12a379a771"


def _ctx():
    counter = itertools.count(1)
    return {"new_id": lambda: f"00000000-0000-0000-0000-{next(counter):012d}"}


def _vars(dto):
    return {v["Name"]: v for v in dto["Variables"]}


def _node(dto, template):
    return next(a for a in dto["Actions"] if a["ActionTemplateName"] == template)


def _designer_rows(node):
    def walk(settings):
        for s in settings or []:
            if s.get("type") == "map-process-data":
                return s["value"]
            if isinstance(s.get("value"), list):
                found = walk(s["value"])
                if found is not None:
                    return found
    for tab in node["CustomData"]["configuration"]:
        found = walk(tab.get("settings"))
        if found is not None:
            return found


def _map_config(map_data):
    return {"title": "T",
            "variables": [{"name": "grade", "type": "integer", "direction": "output"},
                          {"name": "label", "type": "string", "direction": "output"},
                          {"name": "src", "type": "string", "direction": "input"},
                          {"name": "meta", "type": "json", "direction": "output"}],
            "actions": [{"id": "set", "action": "Map Data", "mapData": map_data}]}


def test_map_data_runtime_rows_have_the_designer_shape():
    dto = pb.build(_map_config({"grade": 7, "label": {"var": "src"}, "meta": {"value": {"a": 1}}}), _ctx())
    ids = {n: v["Id"] for n, v in _vars(dto).items()}
    node = _node(dto, "Map Data")
    param = next(p for p in node["Parameters"] if p["TabPropertyId"] == MAP_PID)
    assert param["Variable"] == []                      # bindings live inline, per row
    rows = param["Value"]
    assert rows[0] == {"id": 0, "source": {"value": "7", "variable": []},
                       "destination": {"id": 0, "variableId": ids["grade"], "attribute": None}}
    # destination takes an index before its source, as designer exports number them (0/1, 2/3)
    assert rows[1]["destination"] == {"id": 1, "variableId": ids["label"], "attribute": None}
    assert rows[1]["source"] == {"value": "<%2%>", "variable": [
        {"id": 2, "variableId": ids["src"], "attribute": None}]}
    assert rows[2]["source"] == {"value": '{"a": 1}', "variable": []}   # JSON text, like the designer


def test_map_data_designer_rows_mirror_the_runtime():
    dto = pb.build(_map_config({"grade": 7, "label": {"var": "src"}}), _ctx())
    ids = {n: v["Id"] for n, v in _vars(dto).items()}
    assert _designer_rows(_node(dto, "Map Data")) == [
        {"id": 0, "destination": ids["grade"], "source": "7"},
        {"id": 1, "destination": ids["label"], "source": ids["src"]}]


def test_map_data_list_form_and_boolean_literal():
    cfg = _map_config([{"to": "label", "from": True}, {"to": "grade", "from": {"value": 3}}])
    rows = next(p for p in _node(pb.build(cfg, _ctx()), "Map Data")["Parameters"]
                if p["TabPropertyId"] == MAP_PID)["Value"]
    assert [r["source"]["value"] for r in rows] == ["true", "3"]


def test_map_data_refuses_an_unknown_destination():
    with pytest.raises(UsageError, match="not a variable of this process"):
        pb.build(_map_config({"gradee": 1}), _ctx())


def test_map_data_only_on_a_map_data_action():
    cfg = _map_config({"grade": 1})
    cfg["actions"][0]["action"] = "Generate GUID"
    with pytest.raises(UsageError, match="Map Data"):
        pb.build(cfg, _ctx())


def test_map_data_is_named_by_what_it_sets():
    node = _node(pb.build(_map_config({"grade": 7, "label": "x"}), _ctx()), "Map Data")
    assert node["ActionName"] == "Set grade, label"


def test_map_data_config_satisfies_the_schema():
    comp = pb.COMPONENT
    framework.validate_config(comp, _map_config({"grade": 7, "label": {"var": "src"}}))
    framework.validate_config(comp, _map_config([{"to": {"var": "meta", "path": ["a"]},
                                                 "from": {"var": "src"}}]))
    with pytest.raises(UsageError):
        framework.validate_config(comp, _map_config({}))


# -- onError variable, bindable in the same config ------------------------------------------

def _error_config():
    return {"title": "T",
            "variables": [{"name": "errText", "type": "string", "direction": "output"},
                          {"name": "err", "type": "json", "direction": "output"}],
            "actions": [
                {"id": "call", "action": "Call API",
                 "params": {"Verb": "GET", "Endpoint": "https://example.invalid/x"},
                 "onError": "keep"},
                {"id": "keep", "action": "Map Data",
                 "mapData": {"errText": {"var": "call_error", "path": ["message"]},
                             "err": {"var": "call_error"}}}],
            # only the error port reaches `keep`: with the success edge there too, the
            # platform refuses the save ("Duplicate connection port!", measured 2026-12-15)
            "edges": [["start", "call"], ["call", "stop"], ["keep", "stop"]]}


def test_an_on_error_variable_binds_in_the_same_config():
    dto = pb.build(_error_config(), _ctx())
    err_var = _vars(dto)["call_error"]
    assert err_var["IsError"] is True and err_var["DataType"] == pb.ERROR_MODEL
    call = next(a for a in dto["Actions"] if a["ActionTemplateName"] == "Call API")
    assert call["VariableErrorId"] == err_var["Id"]          # the same id the binding used
    rows = next(p for p in _node(dto, "Map Data")["Parameters"]
                if p["TabPropertyId"] == MAP_PID)["Value"]
    message, whole = rows[0]["source"]["variable"][0], rows[1]["source"]["variable"][0]
    assert message["variableId"] == err_var["Id"]
    # the attribute resolves to ErrorDataModel's real id, offline: a name there fails the save
    assert message["attribute"] == {"attributeId": MESSAGE_ATTR, "nextAttribute": None}
    assert whole == {"id": whole["id"], "variableId": err_var["Id"], "attribute": None}


def test_a_declared_variable_named_like_the_error_variable_is_refused():
    cfg = _error_config()
    cfg["variables"].append({"name": "call_error", "type": "string", "direction": "process"})
    with pytest.raises(UsageError, match="call_error"):
        pb.build(cfg, _ctx())


def test_an_unknown_error_attribute_is_refused():
    cfg = _error_config()
    cfg["actions"][1]["mapData"] = {"errText": {"var": "call_error", "path": ["mesage"]}}
    with pytest.raises(UsageError, match="message"):
        pb.build(cfg, _ctx())
