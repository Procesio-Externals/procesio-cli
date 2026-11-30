"""workspace-dump + process-callers: who starts a process, from the definitions of one workspace.

Zero live calls: a fake client answers the list and read routes from in-memory DTOs.
"""
from __future__ import annotations

import json
from argparse import Namespace

import pytest

from tools.procesio.errors import UsageError
from tools.procesio.flowmodel import callers
from tools.procesio.handlers import census

TARGET = "11111111-1111-1111-1111-111111111111"
CALLER = "22222222-2222-2222-2222-222222222222"
OTHER = "44444444-4444-4444-4444-444444444444"
GHOST = "33333333-3333-3333-3333-333333333333"
CRED = "55555555-5555-5555-5555-555555555555"


def _flow(fid, title, actions, webhooks=None):
    f = {"id": fid, "title": title, "actions": actions}
    if webhooks:
        f["webhooks"] = webhooks
    return f


def _sub(template, target, name="run it"):
    return {"id": "a-" + name, "actionName": name, "actionTemplateName": template,
            "parameters": [{"value": CRED}],
            "customData": {"configuration": [{"settings": [
                {"label": "Side", "type": "side-pannel", "value": [
                    {"label": "Process", "type": "flow-list", "value": target}]}]}]}}


def _script(text):
    return {"id": "js", "actionName": "Call it by API", "actionTemplateName": "Call API",
            "parameters": [{"value": text}]}


def _form(fid, name, element_runs, form_runs=(), nested=()):
    events = [{"action": "RUN_PROCESS", "type": "load", "config": {"processId": p, "syncRun": False}}
              for p in form_runs]
    chain = [{"action": "MAP_FORM_DATA", "events": [
        {"action": "RUN_PROCESS", "config": {"processId": p, "syncRun": True}} for p in nested]}]
    return {"id": fid, "name": name, "data": json.dumps({"events": events, "elements": [
        {"configs": [{"key": "name", "value": "Submit"},
                     {"key": "onClickEvents", "value": {"events": [
                         {"action": "RUN_PROCESS", "config": {"processId": p, "syncRun": True}}
                         for p in element_runs] + chain}}]}]})}


def _workspace():
    flows = [
        _flow(TARGET, "Shared utility", [], webhooks=[{"webhookId": "w1", "name": "inbound"}]),
        _flow(CALLER, "Order flow", [_sub("Call Subprocess", TARGET),
                                     _sub("Trigger Subprocess", GHOST, name="ghost")]),
        _flow(OTHER, "Script caller", [_script(f"POST /api/Projects/{TARGET}/run")]),
    ]
    forms = [_form("f1", "Order form", [TARGET], nested=[TARGET]),
             _form("f2", "Status page", [], form_runs=[CALLER]),
             {"id": "f3", "name": "Note", "data": {"elements": [
                 {"configs": [{"key": "text", "value": f"ask ops about {TARGET}"}]}]}}]
    return flows, forms


def test_forms_processes_and_mentions_are_told_apart():
    flows, forms = _workspace()
    found = callers.process_callers(TARGET, flows, forms)
    assert [(r["form"], r["element"], r["trigger"], r["sync"]) for r in found["forms"]] == \
        [("Order form", "Submit", "Click", True), ("Order form", "Submit", "Click", True)]
    assert [(r["process"], r["kind"]) for r in found["processes"]] == [("Order flow", "call")]
    assert sorted((r.get("process") or r.get("form"), r["kind"]) for r in found["mentions"]) == \
        [("Note", "mention"), ("Script caller", "mention")]
    assert found["count"] == 3                    # mentions are reported, never counted


def test_a_form_level_event_carries_its_own_trigger():
    flows, forms = _workspace()
    found = callers.process_callers(CALLER, flows, forms)
    assert [(r["form"], r["element"], r["trigger"], r["sync"]) for r in found["forms"]] == \
        [("Status page", "(form)", "load", False)]


def test_a_call_to_a_process_that_is_not_in_the_workspace_is_unresolved():
    flows, forms = _workspace()
    graph = callers.call_graph(flows, forms)
    assert [(u["target"], u["kind"]) for u in graph["unresolved"]] == [(GHOST, "trigger")]


def test_a_credential_guid_in_a_parameter_is_not_a_call():
    flows, forms = _workspace()
    graph = callers.call_graph(flows, forms)["callers"]
    assert CRED not in graph


def test_export_pascal_case_is_read_the_same():
    flows, forms = _workspace()
    pascal = {"Flows": [{k[:1].upper() + k[1:]: v for k, v in f.items()} for f in flows]}
    assert callers.process_callers(TARGET, callers.flows_of(pascal), forms)["count"] == 3


class FakeClient:
    """Answers the routes the census reads, from in-memory DTOs."""

    def __init__(self, flows, forms, schedules=()):
        self.workspace_id = "ws-1"
        self.flows = {f["id"]: f for f in flows}
        self.forms = {f["id"]: f for f in forms}
        self.schedules = list(schedules)
        self.calls = []

    def get(self, path, query=None):
        self.calls.append(path)
        if path == "/api/Projects":
            items = [{"id": f["id"], "title": f["title"]} for f in self.flows.values()]
            return {"pageItems": items, "totalItemCount": len(items)}
        if path.startswith("/api/Projects/"):
            return {"flow": self.flows[path.rsplit("/", 1)[1]]}
        if path == "/api/FormTemplate/all/basic":
            return [{"id": f["id"], "name": f["name"]} for f in self.forms.values()]
        if path.startswith("/api/FormTemplate/"):
            return self.forms[path.rsplit("/", 1)[1]]
        if path == "/api/Schedules":
            titles = {f["id"]: f["title"] for f in self.flows.values()}
            return {"pageItems": [{"id": s["id"], "processName": titles.get(s["targetProcess"])}
                                  for s in self.schedules],
                    "totalItemCount": len(self.schedules)}
        if path.startswith("/api/Schedules/"):
            return next(s for s in self.schedules if s["id"] == path.rsplit("/", 1)[1])
        raise AssertionError(path)


SCHEDULE = {"id": "s1", "name": "nightly", "status": 1, "targetProcess": TARGET,
            "recurrence": "0 2 * * *", "processInputs": [{"name": "token", "value": "do-not-keep"}]}


def _dump_args(out, **kw):
    base = dict(out=str(out), search=None, limit=1000, no_forms=False, no_schedules=False)
    base.update(kw)
    return Namespace(**base)


def test_workspace_dump_writes_raw_files_and_keeps_no_schedule_inputs(tmp_path):
    flows, forms = _workspace()
    res = census.workspace_dump(FakeClient(flows, forms, [SCHEDULE]), _dump_args(tmp_path))
    assert (res["processes"], res["forms"], res["schedules"]) == (3, 3, 1)
    assert json.loads((tmp_path / "processes" / f"{TARGET}.json").read_text("utf-8"))["flow"]["id"] == TARGET
    sched = json.loads((tmp_path / "SCHEDULES.json").read_text("utf-8"))
    assert sched == [{"id": "s1", "name": "nightly", "status": 1, "targetProcess": TARGET,
                      "recurrence": "0 2 * * *"}]
    assert "do-not-keep" not in "".join(p.read_text("utf-8") for p in tmp_path.rglob("*.json"))
    index = json.loads((tmp_path / "INDEX.json").read_text("utf-8"))
    assert index["workspace_id"] == "ws-1" and len(index["files"]) == 6


def _callers_args(**kw):
    base = dict(id=TARGET, in_path=None, limit=1000)
    base.update(kw)
    return Namespace(**base)


def test_process_callers_live_reads_the_workspace_and_the_targets_schedules():
    flows, forms = _workspace()
    res = census.process_callers(FakeClient(flows, forms, [SCHEDULE]), _callers_args())
    assert res["count"] == 3 and res["title"] == "Shared utility"
    assert res["schedules"] == [{"id": "s1", "name": "nightly", "status": 1, "targetProcess": TARGET,
                                 "recurrence": "0 2 * * *"}]
    assert res["webhooks"] == [{"name": "inbound"}]            # the id is a bearer capability: never printed
    assert res["read"] == {"processes": 3, "forms": 3, "source": "live", "truncated": {}, "errors": []}


def test_live_schedules_are_read_only_for_the_process_named_in_the_list_row():
    flows, forms = _workspace()
    other = {**SCHEDULE, "id": "s2", "targetProcess": CALLER}
    client = FakeClient(flows, forms, [SCHEDULE, other])
    res = census.process_callers(client, _callers_args())
    assert [s["id"] for s in res["schedules"]] == ["s1"]
    assert "/api/Schedules/s2" not in client.calls          # another process's row: not read


def test_process_callers_offline_from_a_dump_gives_the_same_answer(tmp_path):
    flows, forms = _workspace()
    census.workspace_dump(FakeClient(flows, forms, [SCHEDULE]), _dump_args(tmp_path))
    offline = census.process_callers(None, _callers_args(in_path=str(tmp_path)))
    live = census.process_callers(FakeClient(flows, forms, [SCHEDULE]), _callers_args())
    for key in ("forms", "processes", "mentions", "count", "webhooks", "schedules"):
        assert offline[key] == live[key], key


def test_an_unknown_process_is_a_usage_error(tmp_path):
    flows, forms = _workspace()
    census.workspace_dump(FakeClient(flows, forms), _dump_args(tmp_path, no_schedules=True))
    with pytest.raises(UsageError):
        census.process_callers(None, _callers_args(id=GHOST, in_path=str(tmp_path)))


def test_the_actions_are_registered_and_in_the_manifest():
    from tools.procesio import main
    from tools._lib.manifest import load_tool
    from pathlib import Path
    actions = main.collect_actions()
    assert {"workspace-dump", "process-callers"} <= set(actions)
    manifest = load_tool(Path(main.__file__).resolve().parent / "tool.yaml")
    names = {a.name for a in manifest.actions}
    assert {"workspace-dump", "process-callers"} <= names


# -- review of the census: identity, limits, reused folders, bundles, webhooks --------------------

def test_a_nameless_subprocess_is_a_call_not_a_mention():
    flows, forms = _workspace()
    sub = _sub("?", TARGET, name="nameless")
    sub["actionTemplateName"] = None
    sub["templateId"] = "c37e56fe-d924-4604-a86f-7c93f863fcdf"
    flows[2]["actions"].append(sub)
    found = callers.process_callers(TARGET, flows, forms)
    assert ("Script caller", "call") in [(r["process"], r["kind"]) for r in found["processes"]]


def test_a_call_to_one_of_its_webhooks_is_a_webhook_mention():
    flows, forms = _workspace()
    flows[2]["actions"].append(_script("POST /api/Webhooks/launch/w1-0000-0000-0000-000000000000"))
    flows[0]["webhooks"] = [{"webhookId": "abcdef01-2345-4678-9abc-def012345678", "name": "inbound"}]
    flows[2]["actions"].append(_script("POST /api/Webhooks/launch/abcdef01-2345-4678-9abc-def012345678"))
    found = callers.process_callers(TARGET, flows, forms)
    assert ("Script caller", "webhook") in [(r.get("process"), r["kind"]) for r in found["mentions"]]


def test_the_target_past_the_limit_still_gets_its_callers():
    flows, forms = _workspace()
    client = FakeClient(list(reversed(flows)), forms)       # the target is listed last
    res = census.process_callers(client, _callers_args(limit=2))
    assert res["count"] == 3
    assert res["read"]["truncated"] == {"processes": True, "forms": True}
    assert "cut short" in res["not_seen"]


def test_a_reused_dump_folder_counts_only_the_latest_dump(tmp_path):
    flows, forms = _workspace()
    census.workspace_dump(FakeClient(flows, forms, [SCHEDULE]), _dump_args(tmp_path))
    census.workspace_dump(FakeClient(flows[:1], [], []), _dump_args(tmp_path, no_forms=True))
    read = census.load_dump(str(tmp_path))
    assert (len(read["flows"]), len(read["forms"]), read["index"]) == (1, 0, True)


def test_a_folder_of_export_bundles_gives_flows_and_forms(tmp_path):
    flows, forms = _workspace()
    pascal = {"Flows": [{k[:1].upper() + k[1:]: v for k, v in f.items()} for f in flows],
              "Forms": [{k[:1].upper() + k[1:]: v for k, v in f.items()} for f in forms]}
    (tmp_path / "bundle.procesio.json").write_text(json.dumps(pascal), encoding="utf-8")
    read = census.load_dump(str(tmp_path))
    assert (len(read["flows"]), len(read["forms"])) == (3, 3)
    assert callers.process_callers(TARGET, read["flows"], read["forms"])["count"] == 3


def test_a_corrupt_schedules_file_is_an_error_not_a_crash(tmp_path):
    flows, forms = _workspace()
    census.workspace_dump(FakeClient(flows, forms), _dump_args(tmp_path, no_schedules=True))
    (tmp_path / "SCHEDULES.json").write_text("{broken", encoding="utf-8")
    read = census.load_dump(str(tmp_path))
    assert read["schedules"] == [] and any("SCHEDULES" in e["file"] for e in read["errors"])


def test_a_form_whose_data_is_not_json_is_skipped():
    flows, _ = _workspace()
    found = callers.process_callers(TARGET, flows, [{"id": "f9", "name": "Broken", "data": "{nope"}])
    assert found["count"] == 1 and found["skipped"][0]["form"] == "Broken"
