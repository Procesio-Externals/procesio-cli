"""list-actions-catalog --template: one action's input/output property labels - zero live HTTP.

The compact catalog carries no property labels and --full is ~280KB, so a builder guessed an
output label and learned the real one from the refusal. --template answers one template's labels
from the name-filtered catalog (or GET /api/Actions/{id}), with custom actions as the fallback.
"""
from __future__ import annotations

import pytest

from tools.procesio import errors, main
from tools.procesio.client import ProcesioClient
from tools.procesio.handlers import catalog
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V"}
DATETIME = "0317bfee-b2f5-4bde-bfe8-121212121218"
STRING = "0317bfee-b2f5-4bde-bfe8-121212121214"
UTC_ID = "7f6de28d-e756-492f-8d89-268aa95306ba"


def _s(label, direction, typ="datatype", dt=STRING, **kw):
    return {"id": f"id-{label}", "label": label, "direction": direction, "type": typ,
            "dataTypeId": dt, "isRequired": kw.get("req", False), "isList": kw.get("lst", False),
            "value": kw.get("value"), "options": kw.get("options")}


def _t(name, settings, aid=None):
    return {"actionId": aid or f"aid-{name}", "name": name, "description": f"{name} desc",
            "configuration": [{"id": "tab", "label": "Details", "settings": settings}]}


UTC = _t("UTC Now", [_s("UTC Now", 3, dt=DATETIME, req=True)], UTC_ID)
CALL_API = _t("Call API", [
    _s("Select REST API credentials", 1, typ="credentials", dt=None),
    {"id": "panel", "label": "Configure Request", "type": "side-pannel", "direction": None,
     "value": [_s("Verb", 1, typ="verb", req=True,
                  options=[{"name": "GET", "value": "GET"}, {"name": "POST", "value": "POST"}]),
               _s("Response Body", 3, dt="0317bfee-b2f5-4bde-bfe8-121212121221")]},
])
FOR_EACH = _t("For Each", [_s("In List", 1, typ="any", req=True),
                           _s("Zero based list index", 2, typ="ignore", value="-1"),
                           _s("For Each Item", 3, typ="any")])


def _run(argv, responder):
    sess = FakeSession(responder=responder)
    out = main.dispatch("list-actions-catalog", argv,
                        client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t",
                                                                   session=sess))
    return out, sess


def _catalog(stock, custom=()):
    """Responder: name-filtered stock catalog (contains, case-insensitive), the custom list,
    and GET /api/Actions/{id}."""
    def responder(method, url, kw):
        params = kw.get("params") or {}
        if url.endswith("/api/Actions/node"):
            return FakeResp(200, {"actions": list(custom), "prototypes": []})
        if url.endswith("/api/Actions"):
            flt = str(params.get("actionFilter") or "").lower()
            return FakeResp(200, {"actions": [a for a in stock if flt in a["name"].lower()]})
        aid = url.rsplit("/", 1)[-1]
        hit = next((a for a in stock if a["actionId"] == aid), None)
        return FakeResp(200, hit) if hit else FakeResp(204, None)
    return responder


def test_template_by_name_returns_its_output_label():
    out, sess = _run(["--template", "UTC Now"], _catalog([UTC, CALL_API]))
    (t,) = out["result"]["templates"]
    assert t["name"] == "UTC Now" and t["actionId"] == UTC_ID
    assert t["inputs"] == []
    assert t["outputs"] == [{"label": "UTC Now", "type": "datatype", "dataType": "DateTime",
                             "isList": False, "required": True, "id": "id-UTC Now"}]
    call = sess.calls[0]
    assert call["params"] == {"actionFilter": "UTC Now", "getFullAction": "true"}


def test_template_by_actionid_uses_the_single_template_route():
    out, sess = _run(["--template", UTC_ID], _catalog([UTC]))
    assert out["result"]["templates"][0]["name"] == "UTC Now"
    assert sess.calls[0]["url"].endswith(f"/api/Actions/{UTC_ID}")


def test_side_panel_settings_are_listed_with_their_panel_and_options():
    out, _ = _run(["--template", "call api"], _catalog([CALL_API]))
    t = out["result"]["templates"][0]
    assert [r["label"] for r in t["inputs"]] == ["Select REST API credentials", "Verb"]
    verb = t["inputs"][1]
    assert verb["panel"] == "Configure Request" and verb["options"] == ["GET", "POST"]
    assert t["outputs"][0]["label"] == "Response Body" and t["outputs"][0]["dataType"] == "Object"


def test_engine_written_and_in_out_settings_are_kept_apart():
    add = _t("Add", [_s("Input object to be added", 1), _s("List to which the object is added", 2)])
    out, _ = _run(["--template", "For Each,Add"], _catalog([FOR_EACH, add]))
    fe, ad = out["result"]["templates"]
    assert [r["label"] for r in fe["engine"]] == ["Zero based list index"]
    assert fe["engine"][0]["default"] == "-1"
    assert [r["label"] for r in fe["outputs"]] == ["For Each Item"]
    assert [r["label"] for r in ad["in_out"]] == ["List to which the object is added"]
    assert out["result"]["count"] == 2


def test_a_name_two_templates_share_returns_both():
    a1 = _t("Add", [_s("First number", 1)], "a1")
    a2 = _t("Add", [_s("Input object to be added", 1)], "a2")
    out, _ = _run(["--template", "add"], _catalog([a1, a2, _t("Add Days", [])]))
    assert [t["actionId"] for t in out["result"]["templates"]] == ["a1", "a2"]


def test_a_single_partial_match_is_returned_and_flagged():
    out, _ = _run(["--template", "utc"], _catalog([UTC]))
    t = out["result"]["templates"][0]
    assert t["name"] == "UTC Now" and "partial" in t["matched"]


def test_several_partial_matches_are_refused_with_the_candidates():
    with pytest.raises(errors.UsageError, match="Add Days, Add Months"):
        _run(["--template", "add "], _catalog([_t("Add Days", []), _t("Add Months", [])]))


def test_a_custom_action_is_found_when_the_stock_catalog_has_none():
    conn = _t("My Connector Action", [_s("Out", 3)], "cust-1")
    out, sess = _run(["--template", "My Connector Action"], _catalog([], custom=[conn]))
    assert out["result"]["templates"][0]["actionId"] == "cust-1"
    assert any(c["url"].endswith("/api/Actions/node") for c in sess.calls)


def test_an_unknown_name_is_a_usage_error():
    with pytest.raises(errors.UsageError, match="no action template with this name"):
        _run(["--template", "Nope"], _catalog([UTC]))


def test_an_unknown_actionid_is_a_usage_error():
    with pytest.raises(errors.UsageError, match="no action template has this actionId"):
        _run(["--template", "00000000-0000-0000-0000-000000000000"], _catalog([UTC]))


def test_the_compact_view_points_at_template():
    out, _ = _run([], _catalog([UTC]))
    assert "--template" in out["result"]["hint"] and "families" in out["result"]


def test_template_view_is_pure_and_takes_a_type_table():
    v = catalog.template_view(UTC, names={})
    assert v["outputs"][0]["dataType"] == DATETIME      # unknown id is shown as the id


def test_brief_lists_names_and_descriptions_only():
    out, _ = _run(["--brief"], _catalog([UTC, CALL_API, _t("Zzz Unknown Action", [])]))
    rows = [row for family in out["result"]["families"].values() for row in family]
    assert {row["name"] for row in rows} == {"UTC Now", "Call API", "Zzz Unknown Action"}
    assert all(set(row) <= {"name", "desc"} for row in rows)          # no icon, no shape
    assert all(row.get("desc") for row in rows if "desc" in row)      # no empty description
    assert "template" in out["result"]["hint"] and "--" not in out["result"]["hint"]


def test_brief_does_not_change_a_template_answer():
    brief, _ = _run(["--brief", "--template", "UTC Now"], _catalog([UTC]))
    plain, _ = _run(["--template", "UTC Now"], _catalog([UTC]))
    assert brief == plain
