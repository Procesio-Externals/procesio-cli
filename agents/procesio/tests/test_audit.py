from __future__ import annotations

from agents.procesio import audit
from agents.procesio.tests.conftest import action

START = action("Start")
STOP = action("Stop")


def _codes(findings):
    return {f["code"] for f in findings}


def test_clean_process_has_no_correctness_findings():
    configured = action("Add", params=[{"Value": "x", "Variable": []}],
                        settings=[{"value": "x"}])
    flow = {"Title": "Clean", "Description": "does a thing",
            "Actions": [START, configured, STOP]}
    assert audit.correctness_findings(flow) == []


def test_designer_blank_is_flagged_as_correctness_warn():
    # runtime Parameters set, designer configuration empty -> the documented bug
    blank = action("Send Email", params=[{"Value": "<%0%>", "Variable": [{"id": 0}]}],
                   settings=[{"value": ""}])
    flow = {"Actions": [START, blank, STOP]}
    cf = audit.correctness_findings(flow)
    assert "designer-blank" in _codes(cf)
    assert all(f["severity"] in ("warn", "fail") for f in cf)


def test_datastore_masquerade_flagged_as_fail():
    # a Call API node NAMED like a cache op is the FX-usecase bug: it never touches
    # the Data Store, but the process still runs green.
    masq = action("Call API", name="Cache read")
    flow = {"Actions": [START, masq, STOP]}
    cf = audit.correctness_findings(flow)
    hits = [f for f in cf if f["code"] == "datastore-as-callapi"]
    assert hits and hits[0]["severity"] == "fail"
    assert hits[0]["action"] == "Cache read"


def test_real_datastore_node_and_plain_callapi_not_flagged():
    real_cache = action("Data Store", name="Cache read",
                        params=[{"Value": "x"}], settings=[{"value": "x"}])
    plain_api = action("Call API", name="Fetch BNR XML",
                       params=[{"Value": "https://bnr.ro"}], settings=[{"value": "url"}])
    flow = {"Actions": [START, real_cache, plain_api, STOP]}
    assert "datastore-as-callapi" not in _codes(audit.correctness_findings(flow))


def test_practice_smells_flagged():
    acts = [START, STOP]
    acts += [action("Call API"), action("SQL Server"), action("Decisional")]
    acts += [action(f"Add{i}", params=[{"Value": "1"}], settings=[{"value": "1"}])
             for i in range(4)]  # push count over 5
    flow = {"Title": "Heavy", "Description": "", "Actions": acts}
    rep = audit.audit_process(flow)
    codes = _codes(rep["findings"])
    assert "high-action-count" in codes
    assert "slow-actions" in codes
    assert "missing-description" in codes
    assert rep["summary"]["nonstructural_action_count"] == 7


def test_audit_handles_live_camelcase_shape():
    # the LIVE Web-API returns camelCase; the auditor must work on it, not just
    # PascalCase export goldens (regression: live audit found 0 actions before ci()).
    flow = {"title": "Live", "description": "", "actions": [
        {"actionTemplateName": "Start", "parameters": []},
        {"actionName": "notify", "actionTemplateName": "Send Email",
         "parameters": [{"value": "<%0%>", "variable": [{"id": 0}]}],
         "customData": {"configuration": [{"settings": [{"value": ""}]}]}},
        {"actionTemplateName": "Stop", "parameters": []}]}
    rep = audit.audit_process(flow)
    assert rep["summary"]["nonstructural_action_count"] == 1
    assert rep["summary"]["title"] == "Live"
    assert "designer-blank" in _codes(rep["findings"])


def test_inline_secret_flagged_but_guid_credential_is_not():
    secret = action("Connect", params=[{"Value": "p@ssw0rd-secret-value", "Variable": []}])
    credid = action("Send Email",
                    params=[{"Value": "2aacf4f1-310c-469f-80ef-394d6ab9582f", "Variable": []}])
    flow = {"Actions": [START, secret, credid, STOP]}
    codes = _codes(audit.audit_process(flow)["findings"])
    assert "possible-inline-secret" in codes
    # the credential GUID literal must NOT be mistaken for a secret
    secret_findings = [f for f in audit.audit_process(flow)["findings"]
                       if f["code"] == "possible-inline-secret"]
    assert all(f["action"] != "Send Email" for f in secret_findings)


# -- a process that only reads a Data Store ----------------------------------

def _query_store(sql):
    return action("Query Store", name="Read stock",
                  params=[{"Value": sql, "Variable": []}, {"Value": "60"}],
                  settings=[{"value": sql}])


def _data_store(operation):
    return action("Data Store", name="Read stock",
                  params=[{"Value": "store-guid"}, {"Value": operation}],
                  settings=[{"value": operation}])


def _read_only_hits(*acts):
    flow = {"Title": "Reader", "Description": "reads", "Actions": [START, *acts, STOP]}
    return [f for f in audit.audit_process(flow)["findings"]
            if f["code"] == "datastore-read-only"]


def test_a_process_that_only_selects_from_a_data_store_points_to_the_form_trigger():
    hits = _read_only_hits(_query_store("SELECT Sku, Qty FROM <%0%>\nWHERE <%1%> = @c"))
    assert hits and hits[0]["severity"] == "info"
    assert "saved query" in hits[0]["message"] and "form" in hits[0]["message"]


def test_a_data_store_select_rows_node_counts_as_a_read():
    assert _read_only_hits(_data_store("SelectRows"))


def test_a_read_with_a_cte_and_comments_is_still_a_read():
    sql = "-- latest first\nWITH t AS (SELECT * FROM <%0%>) SELECT * FROM t ORDER BY 1"
    assert _read_only_hits(_query_store(sql))


def test_a_write_is_not_flagged():
    assert not _read_only_hits(_query_store("UPDATE <%0%> SET Qty = 0 WHERE Sku = @s"))
    assert not _read_only_hits(_query_store("SELECT 1; DELETE FROM <%0%>"))
    assert not _read_only_hits(_data_store("InsertRows"))


def test_a_word_like_update_inside_a_literal_does_not_make_it_a_write():
    assert _read_only_hits(_query_store("SELECT * FROM <%0%> WHERE Note = 'update me'"))


def test_a_read_followed_by_other_work_is_not_flagged():
    other = action("Call API", params=[{"Value": "https://x"}], settings=[{"value": "u"}])
    assert not _read_only_hits(_query_store("SELECT * FROM <%0%>"), other)


def test_a_process_with_no_data_store_action_is_not_flagged():
    add = action("Add", params=[{"Value": "1"}], settings=[{"value": "1"}])
    assert not _read_only_hits(add)


# -- structure: counted from the ports, not from words in the JSON ---------------------------

def _node(nid, template, *, name=None, ports=(), parent=None, disabled=False, params=None,
          custom=None):
    a = {"Id": nid, "ActionName": name or template, "ActionTemplateName": template,
         "Parameters": params or [], "Ports": list(ports), "CustomData": custom or {}}
    if parent:
        a["ParentId"] = parent
    if disabled:
        a["IsDisabled"] = True
    return a


def _port(src, dst, *, error=False, default=False):
    p = {"SourceId": src, "DestinationId": dst, "Type": 1 if error else 0, "Data": {}}
    if error:
        p["Data"] = {"isDefault": "error"}
    elif default:
        p["Data"] = {"isDefault": "default"}
    return p


def _camel(x):
    from tools.procesio.flowmodel.digest import _camel as camel
    return camel(x)


INLINE_SQL = "SELECT * FROM t WHERE Name = N'<%0%>'"


def _workspace_flow():
    """A Call API with an error port, an SFTP and an inline SQL node without one, a disabled node,
    a Decisional without a Default outside a For Each and one inside, and a variable named like
    an error so the old substring heuristic would have said 'handled'."""
    return {"Id": "11111111-1111-1111-1111-111111111111", "Title": "Census", "Description": "x",
            "Variables": [{"Id": "v1", "Name": "e_error", "Type": 2}],
            "Actions": [
                _node("s", "Start", ports=[_port("s", "api")]),
                _node("api", "Call API", ports=[_port("api", "sftp"), _port("api", "h", error=True)]),
                _node("h", "Map Data", name="handle error"),
                _node("sftp", "SFTP Download", ports=[_port("sftp", "sql")]),
                _node("sql", "Execute Query", params=[{"Value": INLINE_SQL, "Variable": [{"id": 0}]}],
                      ports=[_port("sql", "dec")]),
                _node("dec", "Decisional", ports=[_port("dec", "e")]),
                _node("off", "Map Data", name="old step", disabled=True),
                _node("fe", "For Each", custom={"name": "For Each", "type": "area"}),
                _node("dec2", "Decisional", name="skip row", parent="fe", ports=[_port("dec2", "e")]),
                _node("e", "Stop")]}


def test_a_flow_with_the_word_error_and_no_error_port_has_none():
    flow = {"Title": "Words", "Description": "on error we retry",
            "Variables": [{"Id": "v", "Name": "error"}],
            "Actions": [_node("s", "Start", ports=[_port("s", "a")]),
                        _node("a", "Call API", name="error report", ports=[_port("a", "b")]),
                        _node("b", "Map Data", ports=[_port("b", "e")]), _node("e", "Stop")]}
    rep = audit.audit_process(flow)
    assert rep["summary"]["error_handling_detected"] is False
    assert rep["summary"]["structure"]["error_ports"] == 0
    assert {"no-error-handling", "external-without-error-port"} <= _codes(rep["findings"])


def test_error_ports_are_counted_per_node_family():
    st = audit.structure(_workspace_flow())
    assert st["error_ports"] == 1
    assert st["error_ports_by_family"] == {"call_api": {"nodes": 1, "with_error_port": 1},
                                           "sftp": {"nodes": 1, "with_error_port": 0},
                                           "sql": {"nodes": 1, "with_error_port": 0}}
    assert [m["action"] for m in st["nodes"]["without_error_port"]] == ["SFTP Download",
                                                                        "Execute Query"]


def test_the_new_findings_name_their_action():
    rep = audit.audit_process(_workspace_flow())
    by = {(f["code"], f.get("action")) for f in rep["findings"]}
    assert ("inline-sql", "Execute Query") in by
    assert ("disabled-node", "old step") in by
    assert ("decisional-no-default", "Decisional") in by
    # inside a For Each, a Decisional without a Default moves on to the next item: no finding
    assert ("decisional-no-default", "skip row") not in by
    st = rep["summary"]["structure"]
    assert (st["decisionals_without_default"], st["decisionals_without_default_in_foreach"]) == (1, 1)
    assert "no-error-handling" not in _codes(rep["findings"])


def test_a_decisional_whose_fall_through_is_the_error_port_is_called_out():
    flow = {"Actions": [_node("d", "Decisional", ports=[_port("d", "x"), _port("d", "y", error=True)]),
                        _node("x", "Stop"), _node("y", "Stop")]}
    codes = _codes(audit.audit_process(flow)["findings"])
    assert "decisional-error-as-default" in codes and "decisional-no-default" not in codes


def test_a_decisional_with_a_default_branch_is_fine():
    flow = {"Actions": [_node("d", "Decisional", ports=[_port("d", "x"), _port("d", "y", default=True)]),
                        _node("x", "Stop"), _node("y", "Stop")]}
    assert audit.structure(flow)["decisionals_without_default"] == 0


def test_live_camelcase_and_export_pascalcase_give_the_same_counts():
    pascal = audit.audit_process(_workspace_flow())
    camel = audit.audit_process(_camel(_workspace_flow()))
    assert camel["summary"]["structure"] == pascal["summary"]["structure"]
    assert sorted(_codes(camel["findings"])) == sorted(_codes(pascal["findings"]))


def test_a_flow_without_ports_skips_the_port_checks_instead_of_reporting_none():
    flow = {"Actions": [{"ActionTemplateName": "Call API"}, {"ActionTemplateName": "Decisional"}]}
    rep = audit.audit_process(flow)
    st = rep["summary"]["structure"]
    assert st["error_ports"] is None and st["decisionals_without_default"] is None
    assert {"error-ports", "decisional-default"} <= set(st["skipped"])
    assert rep["summary"]["error_handling_detected"] is None
    assert not {"no-error-handling", "external-without-error-port",
                "decisional-no-default"} & _codes(rep["findings"])


# -- census: the workspace numbers and its call graph -----------------------------------------

CALLER = "22222222-2222-2222-2222-222222222222"
TARGET = "11111111-1111-1111-1111-111111111111"
GHOST = "33333333-3333-3333-3333-333333333333"


def _subprocess(nid, target):
    return _node(nid, "Call Subprocess", custom={"configuration": [{"settings": [
        {"label": "Process", "type": "flow-list", "value": target}]}]})


def _form(runs):
    return {"id": "f1", "name": "Order form", "data": {"elements": [
        {"configs": [{"key": "name", "value": "Submit"},
                     {"key": "onClickEvents", "value": {"events": [
                         {"action": "RUN_PROCESS", "config": {"processId": pid, "syncRun": True}}
                         for pid in runs]}}]}]}}


def test_census_sums_the_workspace_and_finds_callers():
    target = _workspace_flow()
    caller = {"Id": CALLER, "Title": "Census", "Description": "calls it",
              "Actions": [_node("s", "Start", ports=[_port("s", "c")]), _subprocess("c", TARGET),
                          _subprocess("g", GHOST), _node("e", "Stop")]}
    rep = audit.census([target, caller], [_form([TARGET])], [{"targetProcess": CALLER}])
    t = rep["totals"]
    assert t["processes"] == 2 and t["inline_sql_nodes"] == 1 and t["error_ports"] == 1
    assert t["processes_with_error_port"] == 1 and t["processes_without_error_port"] == 1
    assert t["error_ports_by_family"]["sftp"] == {"nodes": 1, "with_error_port": 0}
    assert rep["findings_by_code"]["inline-sql"] == 1
    assert [len(d) for d in rep["duplicate_titles"]] == [2]       # both are titled "Census"
    row = {r["id"]: r for r in rep["processes"]}
    assert row[TARGET]["callers"]["forms"] == 1 and row[TARGET]["callers"]["processes"] == 1
    assert row[CALLER]["callers"]["schedules"] == 1
    assert rep["callers"]["no_caller"] == []
    assert [u["target"] for u in rep["callers"]["unresolved"]] == [GHOST]


def test_census_without_callers_says_no_caller_is_inferred():
    rep = audit.census([_workspace_flow()])
    assert rep["callers"]["no_caller"] == [{"id": TARGET, "title": "Census"}]
    assert "inferred" in rep["callers"]["note"] and "no forms were read" in rep["callers"]["note"]


def test_audit_all_reads_a_dump_folder_offline(tmp_path, fake_invoke):
    import json as _json
    from agents.procesio.context import ProcesioContext
    from agents.procesio.handlers import audit as handler
    (tmp_path / "processes").mkdir()
    (tmp_path / "forms").mkdir()
    (tmp_path / "processes" / f"{TARGET}.json").write_text(
        _json.dumps({"flow": _camel(_workspace_flow())}), encoding="utf-8")
    (tmp_path / "forms" / "f1.json").write_text(_json.dumps(_form([TARGET])), encoding="utf-8")
    args = handler.argparse.Namespace(process_id=None, all=False, dump=str(tmp_path), out=None,
                                      search=None, profile=None, workspace_id=None)
    rep = handler._audit(ProcesioContext.create(invoke=fake_invoke), args)
    assert fake_invoke.calls == []                       # offline: nothing live was called
    assert rep["source"]["processes"] == 1 and rep["source"]["forms"] == 1
    assert rep["processes"][0]["callers"]["forms"] == 1


def test_audit_all_without_a_folder_dumps_first(tmp_path, fake_invoke):
    from agents.procesio.context import ProcesioContext
    from agents.procesio.handlers import audit as handler
    fake_invoke.set("workspace-dump", {"out": str(tmp_path), "errors": []})
    args = handler.argparse.Namespace(process_id=None, all=True, dump=None, out=str(tmp_path),
                                      search=None, profile="p", workspace_id="w")
    rep = handler._audit(ProcesioContext.create(invoke=fake_invoke), args)
    tool, action, argv = fake_invoke.calls[0]
    assert action == "workspace-dump" and argv[:2] == ["--out", str(tmp_path)]
    assert "--workspace-id" in argv and rep["source"]["dumped"] is True


def test_audit_without_a_process_or_all_is_a_usage_error(fake_invoke):
    import pytest as _pytest
    from agents._lib.errors import UsageError
    from agents.procesio.context import ProcesioContext
    from agents.procesio.handlers import audit as handler
    args = handler.argparse.Namespace(process_id=None, all=False, dump=None, out=None,
                                      search=None, profile=None, workspace_id=None)
    with _pytest.raises(UsageError):
        handler._audit(ProcesioContext.create(invoke=fake_invoke), args)


# -- identity by templateId, loops by parent, real template names (review of the census) -------

T_CALL_SUB = "c37e56fe-d924-4604-a86f-7c93f863fcdf"
T_DECISIONAL = "f5dcbb04-253d-4061-99a1-9b2822c2e6d2"
T_START = "c0e32108-6e3e-4ab8-96bd-cd61be6edb33"
T_STOP = "c0e32108-6e3e-4ab8-96bd-cd61be6edb34"
T_CALL_API = "cd8bd0bc-9c9c-476c-b16e-975acde804de"
T_EXEC_QUERY = "76470756-6dbd-4ab2-a4bf-88b47ed381ba"
T_UPLOAD_FILE = "9e34f0c1-2763-418f-9eac-26bbfb0d6faf"
T_FOR_EACH = "dbef0804-66a9-4f8f-872c-ece1b89b8fdb"


def _nameless(nid, tid, *, name="x", ports=(), parent=None, params=None, custom=None):
    """An action as exports often carry it: ActionTemplateName null, only the templateId says what it is."""
    a = _node(nid, "?", name=name, ports=ports, parent=parent, params=params, custom=custom)
    a["ActionTemplateName"] = None
    a["TemplateId"] = tid
    return a


def _nameless_flow():
    return {"Id": "99999999-9999-9999-9999-999999999999", "Title": "Nameless", "Description": "d",
            "Actions": [
                _nameless("s", T_START, name="Start", ports=[_port("s", "api")]),
                _nameless("api", T_CALL_API, name="fetch rates", ports=[_port("api", "up")]),
                _nameless("up", T_UPLOAD_FILE, name="push file", ports=[_port("up", "q")]),
                _nameless("q", T_EXEC_QUERY, name="lookup", ports=[_port("q", "d")],
                          params=[{"Value": INLINE_SQL, "Variable": [{"id": 0}]}]),
                _nameless("d", T_DECISIONAL, name="route", ports=[_port("d", "e")]),
                _nameless("fe", T_FOR_EACH, name="ForEach account", custom={"name": "ForEach account"}),
                _nameless("d2", T_DECISIONAL, name="skip", parent="fe", ports=[_port("d2", "e")]),
                _nameless("e", T_STOP, name="Stop")]}


def test_a_nameless_action_is_identified_by_its_template_id():
    rep = audit.audit_process(_nameless_flow())
    st = rep["summary"]["structure"]
    assert rep["summary"]["nonstructural_action_count"] == 6        # Start and Stop are not work
    assert {f: c["nodes"] for f, c in st["error_ports_by_family"].items()} == \
        {"call_api": 1, "sftp": 1, "sql": 1}
    assert st["inline_sql_nodes"] == 1
    assert (st["decisionals_without_default"], st["decisionals_without_default_in_foreach"]) == (1, 1)
    by = {(f["code"], f.get("action")) for f in rep["findings"]}
    assert ("decisional-no-default", "route") in by and ("decisional-no-default", "skip") not in by


def test_a_renamed_for_each_still_holds_its_children():
    rep = audit.audit_process(_nameless_flow())
    assert ("decisional-no-default", "skip") not in {(f["code"], f.get("action")) for f in rep["findings"]}


def test_real_sftp_templates_count_as_sftp():
    # "Upload File" / "Move File v1" say nothing about SFTP: the templateId or the icon does
    upload = _nameless("u", T_UPLOAD_FILE, name="push", ports=[_port("u", "e")])
    move = _node("m", "Move File v1", ports=[_port("m", "e", error=True)], custom={"icon": "icon-sftp"})
    st = audit.structure({"Actions": [upload, move, _node("e", "Stop")]})
    assert st["error_ports_by_family"]["sftp"] == {"nodes": 2, "with_error_port": 1}


def _deep_pascal(x):
    if isinstance(x, dict):
        return {(k[:1].upper() + k[1:] if isinstance(k, str) else k): _deep_pascal(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_deep_pascal(v) for v in x]
    return x


def test_pascal_case_at_every_depth_gives_the_same_census():
    flows = [_camel(_workspace_flow()), _camel(_nameless_flow())]
    a = audit.census(flows)
    b = audit.census([_deep_pascal(f) for f in flows])
    assert a["totals"] == b["totals"] and a["findings_by_code"] == b["findings_by_code"]


def test_a_census_narrowed_by_a_search_reports_no_callers_it_cannot_see():
    rep = audit.census([_workspace_flow()], partial="Census")
    assert "unresolved" not in rep["callers"] and "no_caller" not in rep["callers"]
    assert rep["callers"]["partial"] == "Census"


def test_odd_shapes_are_skipped_not_fatal():
    flow = {**_workspace_flow(), "Webhooks": "not a list"}
    forms = [{"id": "f9", "name": "Broken", "data": "{not json"},
             {"id": "f8", "name": "Odd", "data": {"elements": [{"configs": ["x", {"key": "onClickEvents",
                                                   "value": [{"action": "RUN_PROCESS", "config": "oops"}]}]}]}}]
    rep = audit.census([flow], forms, {"not": "a list"})
    assert [s["form"] for s in rep["callers"]["skipped_forms"]] == ["Broken"]
    assert rep["processes"][0]["callers"]["webhooks"] == 0


def test_an_obsoleted_webhook_is_not_a_caller():
    flow = {**_workspace_flow(), "Webhooks": [{"WebhookId": "w", "IsObsoleted": True}]}
    rep = audit.census([flow])
    assert rep["callers"]["no_caller"] == [{"id": TARGET, "title": "Census"}]


def test_a_temporary_dump_is_removed_after_the_census(tmp_path, fake_invoke, monkeypatch):
    import os
    from agents.procesio.context import ProcesioContext
    from agents.procesio.handlers import audit as handler
    made = tmp_path / "tmpdump"
    monkeypatch.setattr(handler.tempfile, "mkdtemp", lambda prefix="": (made.mkdir(), str(made))[1])
    fake_invoke.set("workspace-dump", {"errors": []})
    args = handler.argparse.Namespace(process_id=None, all=True, dump=None, out=None,
                                      search=None, profile=None, workspace_id=None)
    rep = handler._audit(ProcesioContext.create(invoke=fake_invoke), args)
    assert not os.path.exists(made)
    assert rep["source"]["kept"] is False and rep["source"]["folder"] is None


def test_the_same_process_read_twice_is_counted_once():
    flow = _workspace_flow()
    form = _form([TARGET])
    rep = audit.census([flow, _workspace_flow()], [form, dict(form)])
    assert rep["totals"]["processes"] == 1 and rep["totals"]["inline_sql_nodes"] == 1
    assert rep["processes"][0]["callers"]["forms"] == 1
    assert rep["duplicate_ids"]["processes"] == [{"id": TARGET, "title": "Census", "copies": 2}]
    assert rep["duplicate_ids"]["forms"][0]["copies"] == 2
