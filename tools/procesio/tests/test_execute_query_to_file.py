"""`Execute Query to File` (platform action, Process-Execution v3.3): the builder, the bundled
catalog and the SQL parameterization helpers must treat it as its OWN family.

Its name starts with "Execute Query", which is the trap: a substring or alias match would take it for
a result-set action and migrate, convert or range-check it as one.
"""
from __future__ import annotations

import itertools

import pytest

from tools.procesio.dto.process import builder as pb
from tools.procesio.errors import UsageError
from tools.procesio.flowmodel import families, sqlparam

CRED = "45a1dd18-9d06-47cf-8a7b-7732447264af"
TID = "9e9e9e9e-0000-0000-0000-aaaaaaaaaaaa"


def _ctx():
    c = itertools.count(1)
    return {"new_id": lambda: f"00000000-0000-0000-0000-{next(c):012d}"}


def _cfg(**params):
    base = {"Select Database Server": {"credential": CRED},
            "Query": "SELECT a, b FROM t WHERE c = @customer",
            "File format": "CSV", "File name": "out", "Output file": {"var": "report"}}
    base.update(params)
    return {"title": "t",
            "variables": [{"name": "customer", "type": "string"},
                          {"name": "report", "type": "object", "model": "File"},
                          {"name": "rows", "type": "integer"}],
            "actions": [{"id": "q", "action": "Execute Query to File", "params": base}]}


def _node(dto):
    return next(a for a in dto["Actions"] if a["ActionName"].startswith("Execute Query to File"))


def _val(node, pid):
    return next(p for p in node["Parameters"] if p["TabPropertyId"] == pid)


def test_bundled_catalog_knows_the_action_by_name_and_id():
    idx = pb.catalog_index()
    tpl = idx["execute query to file"]
    assert tpl["actionId"] == TID and idx[TID] is tpl
    assert tpl["name"] != "Execute Query" and idx["execute query"]["actionId"] != TID


def test_family_and_caption_are_mapped():
    assert families.classify("Execute Query to File") == "integration"
    import json
    from pathlib import Path
    cap = json.loads((Path(pb.__file__).parent.parent / "data" / "action_captions.json").read_text("utf-8"))
    assert cap["captions"]["Execute Query to File"]


def test_it_is_not_a_superseded_alias():
    assert "execute query to file" not in pb.SUPERSEDED_ACTIONS
    pb.build(_cfg(), _ctx())          # does not raise "superseded"


def test_unbound_parameters_tab_is_seeded_empty():
    node = _node(pb.build(_cfg(), _ctx()))
    assert _val(node, sqlparam.EQF_PID_BIND)["Value"] == []


def test_params_bind_as_native_named_parameters():
    cfg = _cfg(**{"Parameters config tab": {"map": {"customer": {"var": "customer"}}}})
    node = _node(pb.build(cfg, _ctx()))
    row = _val(node, sqlparam.EQF_PID_BIND)["Value"][0]
    assert row["destination"]["value"] == "customer"
    assert row["source"]["variable"][0]["variableId"]          # a variable, never text in the SQL
    assert "@customer" in _val(node, sqlparam.EQF_PID_QUERY)["Value"]


@pytest.mark.parametrize("given,stored", [("csv", "CSV"), ("Xlsx", "XLSX"), ("XLSX", "XLSX")])
def test_file_format_is_stored_as_the_designer_option_value(given, stored):
    node = _node(pb.build(_cfg(**{"File format": given}), _ctx()))
    assert _val(node, sqlparam.EQF_PID_FILE_FORMAT)["Value"] == stored


def test_unsupported_file_format_is_refused_at_build_time():
    with pytest.raises(UsageError, match="File format"):
        pb.build(_cfg(**{"File format": "PDF"}), _ctx())


@pytest.mark.parametrize("t", [0, 5, 59, 100, 1801, 7200, "0"])
def test_time_out_has_no_60_to_1800_range(t):
    node = _node(pb.build(_cfg(**{"Time Out": t}), _ctx()))
    assert _val(node, sqlparam.EQF_PID_TIMEOUT)["Value"] == int(t)


@pytest.mark.parametrize("t", [-1, "soon", 1.5])
def test_time_out_must_be_a_whole_non_negative_number(t):
    with pytest.raises(UsageError, match="Time Out"):
        pb.build(_cfg(**{"Time Out": t}), _ctx())


def test_csv_options_pass_through_as_the_designer_stores_them():
    node = _node(pb.build(_cfg(**{"Export header": False, "Column delimiter": "\\t",
                                  "Compress (zip)": True}), _ctx()))
    vals = {p["TabPropertyId"][14:18]: p["Value"] for p in node["Parameters"]}
    assert vals["0008"] is False and vals["0009"] == "\\t" and vals["000a"] is True


# -- sqlparam: its own family, never captured by Execute Query ---------------------------------

def _eqf_node(sql="SELECT a FROM t WHERE c = N'<%0%>'"):
    return {
        "id": "n1", "actionName": "Export", "actionTemplateName": "Execute Query to File",
        "templateId": sqlparam.EQF_TEMPLATE_ID,
        "customData": {"configuration": [{"settings": [
            {"id": sqlparam.EQF_PID_CRED, "type": "credentials", "value": CRED},
            {"id": sqlparam.EQF_PID_SIDEPANEL, "type": "side-pannel", "value": [
                {"id": sqlparam.EQF_PID_QUERY, "label": "Query", "type": "code-editor", "value": sql}]},
        ]}]},
        "parameters": [{"tabPropertyId": sqlparam.EQF_PID_QUERY, "value": sql,
                        "variable": [{"id": 0, "variableId": "aaaaaaaa-0000-0000-0000-000000000000",
                                      "attribute": None}]}],
    }


def test_family_of_is_its_own_by_template_id_and_by_label():
    assert sqlparam.family_of(_eqf_node())[0] == sqlparam.EQF_TEMPLATE
    assert sqlparam.family_of({"actionTemplateName": "Execute Query to File"})[0] == sqlparam.EQF_TEMPLATE
    assert sqlparam.family_of({"actionTemplateName": "Execute Query"})[0] == sqlparam.EQ_TEMPLATE


def test_parameterize_binds_with_its_own_property_id():
    node = _eqf_node()
    ok, _ = sqlparam.parameterize_node(node)
    assert ok
    assert node["templateId"] == sqlparam.EQF_TEMPLATE_ID                       # not migrated
    assert node["actionTemplateName"] == "Execute Query to File"
    bp = next(p for p in node["parameters"] if p["tabPropertyId"] == sqlparam.EQF_PID_BIND)
    assert bp["value"][0]["destination"]["value"] == "p0"
    assert not any(p["tabPropertyId"] == sqlparam.PID_BIND for p in node["parameters"])


def test_convert_family_refuses_it_in_both_directions():
    node = _eqf_node()
    ok, msg = sqlparam.convert_family(node, sqlparam.EQ_TEMPLATE)
    assert not ok and "file" in msg.lower() and node["templateId"] == sqlparam.EQF_TEMPLATE_ID
    with pytest.raises(ValueError):
        sqlparam.convert_family({"actionTemplateName": "Execute Query"}, sqlparam.EQF_TEMPLATE)
