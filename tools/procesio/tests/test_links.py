"""The link to what an action created or changed: which actions get one, where its id and name
come from, and that dispatch puts it first in the result."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pytest
import yaml

from tools.procesio import links, main
from tools.procesio.actiondef import ActionDef
from tools.procesio.client import ProcesioClient
from tools.procesio.tests.conftest import FakeSession

ROOT = Path(__file__).resolve().parents[3]
WS = "11111111-2222-3333-4444-555555555555"
ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
APP = "https://qa.procesio.app"


class _Client:
    def __init__(self, workspace_id=WS):
        self.workspace_id = workspace_id
        self.profile = {"app_base": APP}


def _args(**values):
    return argparse.Namespace(**values)


# -- which actions -------------------------------------------------------------

def test_the_manifest_describes_the_link_with_the_kinds_and_changes_it_can_carry():
    output = yaml.safe_load((ROOT / "tools/procesio/tool.yaml").read_text("utf-8"))["output_schema"]
    assert '"kind": "' + " | ".join(kind.value for kind in links.ResourceKind) + '"' in output
    assert '"change": "' + " | ".join(change.value for change in links.ResourceChange) + '"' in output


def test_every_linked_action_is_one_the_tool_has():
    assert set(links.ACTIONS) <= set(main.ACTIONS)
    assert {rule["kind"] for rule in links.ACTIONS.values()} <= set(links.ResourceKind)
    assert {rule["change"] for rule in links.ACTIONS.values()} == set(links.ResourceChange)


def test_the_kinds_and_changes_are_the_contract_the_app_reads():
    """AAT-Orchestration and the app read these values: renaming one breaks them."""
    assert [kind.value for kind in links.ResourceKind] == [
        "process", "form", "data-store", "credential", "data-model", "document", "webhook",
        "schedule", "custom-action"]
    assert [change.value for change in links.ResourceChange] == ["created", "updated", "deleted"]


def test_every_named_write_tool_links_what_it_touched():
    """A named tool that changes PROCESIO either links what it changed or changes nothing that
    has a page: a new write tool without a rule fails here instead of answering without a link."""
    surface = yaml.safe_load((ROOT / "webplatform/aat_mcp/platform_surface.yaml").read_text("utf-8"))
    no_page = {"run-process", "stop-instance"}        # a run is not a resource with a page
    unlinked = [tool["name"] for tool in surface["tools"]
                if not tool.get("read_only") and tool["target"].get("tool") == "procesio"
                and tool["target"]["action"] not in links.ACTIONS
                and tool["target"]["action"] not in no_page]
    assert unlinked == []


@pytest.mark.parametrize("action", ["run-process", "get-process", "form-duplicate", "datatype-clone"])
def test_an_action_that_changes_nothing_or_does_not_name_its_copy_gets_no_rule(action):
    assert action not in links.ACTIONS


# -- the link --------------------------------------------------------------------

def test_a_created_process_links_its_designer_in_the_workspace_with_its_title():
    out = links.attach("process-create", _args(config=json.dumps({"title": "Invoice approval"}),
                                               dry_run=False),
                       _Client(), {"created": True, "component": "process", "id": ID})
    assert list(out)[0] == "link"
    assert out["link"] == {
        "kind": "process", "id": ID, "change": "created", "name": "Invoice approval",
        "workspaceId": WS,
        "path": f"/admin/process/designer/{ID}#{WS}",
        "url": f"{APP}/admin/process/designer/{ID}#{WS}",
    }
    assert out["created"] is True and out["id"] == ID


def test_an_edit_links_the_resource_named_by_its_argument():
    out = links.attach("node-edit-batch", _args(id=ID), _Client(), {"saved": True})
    assert out["link"]["path"] == f"/admin/process/designer/{ID}#{WS}"
    assert out["link"]["change"] == "updated"
    assert "name" not in out["link"]


@pytest.mark.parametrize("action,kind", [
    ("process-delete", "process"), ("form-delete", "form"), ("credential-delete", "credential"),
    ("datastore-delete", "data-store"), ("datatype-delete", "data-model"),
    ("document-delete", "document"), ("webhook-delete", "webhook"), ("delete-schedule", "schedule"),
    ("customaction-delete", "custom-action"),
])
def test_a_delete_reports_what_it_deleted_without_a_page_to_open(action, kind):
    out = links.attach(action, _args(id=ID), _Client(), {"result": None})
    assert out["link"] == {"kind": kind, "id": ID, "change": "deleted", "workspaceId": WS}


@pytest.mark.parametrize("action,args,result,kind,change", [
    ("webhook-create", _args(config=json.dumps({"name": "Orders in"}), dry_run=False),
     {"created": True, "id": ID}, "webhook", "created"),
    ("webhook-edit", _args(id=ID, config=None, dry_run=False), {"edited": True}, "webhook", "updated"),
    ("create-schedule", _args(payload=json.dumps({"name": "Nightly"})), {"result": {"id": ID}},
     "schedule", "created"),
    ("update-schedule", _args(payload=json.dumps({"id": ID})), {"result": True}, "schedule", "updated"),
    ("update-schedule", _args(payload=json.dumps({"Id": ID, "Name": "Nightly"})), {"result": True},
     "schedule", "updated"),
    ("set-schedule-status", _args(id=ID, active="false"), {"result": None}, "schedule", "updated"),
    ("customaction-upload", _args(), {"uploaded": True, "id": ID, "actionName": "Pdf"},
     "custom-action", "created"),
])
def test_a_resource_without_a_page_is_reported_without_one(action, args, result, kind, change):
    out = links.attach(action, args, _Client(), result)
    assert out["link"]["kind"] == kind and out["link"]["change"] == change
    assert out["link"]["id"] == ID
    assert "path" not in out["link"] and "url" not in out["link"]


@pytest.mark.parametrize("payload", [{"id": ID, "name": "Orders"}, {"Id": ID, "Name": "Orders"}])
def test_a_data_store_metadata_update_names_the_store_from_its_payload_in_either_case(payload):
    out = links.attach("datastore-update", _args(payload=json.dumps(payload)), _Client(), {"result": True})
    assert out["link"]["change"] == "updated" and out["link"]["name"] == "Orders"
    assert out["link"]["path"] == f"/admin/data-store/{ID}#{WS}"


# -- the generated actions and request ----------------------------------------------

@pytest.mark.parametrize("action,args,result,kind,change", [
    ("delete-projects-by-id", _args(id=ID), {"result": None}, "process", "deleted"),
    ("put-formtemplate", _args(body=json.dumps({"id": ID, "name": "Leave"})), {"result": None},
     "form", "updated"),
    ("post-credentials", _args(body="{}"), {"result": {"id": ID, "name": "SMTP"}}, "credential",
     "created"),
    ("patch-projects-by-id-toggle-activation", _args(id=ID), {"result": None}, "process", "updated"),
    ("delete-datatypes-attribute-by-rootdatatypeid-by-attributeid",
     _args(rootDataTypeId=ID, attributeId=ID), {"result": None}, "data-model", "updated"),
    ("delete-schedules-by-scheduleid", _args(scheduleId=ID), {"result": None}, "schedule", "deleted"),
])
def test_a_generated_write_reports_the_resource_of_its_route(action, args, result, kind, change):
    out = links.attach(action, args, _Client(), result, main.ACTIONS[action].route)
    assert (out["link"]["kind"], out["link"]["change"], out["link"]["id"]) == (kind, change, ID)


def test_request_reports_the_resource_of_the_route_it_called():
    out = links.attach("request", _args(method="DELETE", path=f"/api/FormTemplate/{ID}", body=None),
                       _Client(), {"method": "DELETE", "path": f"/api/FormTemplate/{ID}", "result": None})
    assert out["link"] == {"kind": "form", "id": ID, "change": "deleted", "workspaceId": WS}


@pytest.mark.parametrize("action,args,result", [
    ("post-projects-validate", _args(body="{}"), {"result": {"valid": True}}),
    ("post-projects-by-id-run", _args(id=ID, body="{}"), {"result": {"instanceId": ID}}),
    ("post-projects-by-id-duplicate", _args(id=ID), {"result": {"id": ID}}),
    ("delete-projects-instances-by-id-dataretention", _args(id=ID, flowTemplateId=ID), {"result": None}),
    ("post-datastore-by-datastoreid-rows-filter", _args(dataStoreId=ID, body="{}"), {"result": []}),
    ("get-projects-by-id", _args(id=ID), {"result": {"id": ID}}),
    ("put-formtemplate", _args(body=json.dumps({"name": "no id"})), {"result": None}),
])
def test_a_generated_call_that_changes_no_resource_reports_none(action, args, result):
    assert "link" not in links.attach(action, args, _Client(), result, main.ACTIONS[action].route)


def test_a_generated_action_is_matched_by_its_route_whatever_its_name():
    """autogen renames an action whose name is taken; the route it carries still says what it wrote."""
    out = links.attach("put-formtemplate-put", _args(body=json.dumps({"Id": ID})), _Client(), {"result": None},
                       ("PUT", "/api/FormTemplate"))
    assert (out["link"]["kind"], out["link"]["change"], out["link"]["id"]) == ("form", "updated", ID)


def test_every_generated_action_carries_its_route_and_no_curated_one_does():
    from tools.procesio import swagger
    routes = {(ep["method"], ep["path"]) for ep in swagger.all_endpoints()}
    carried = {defn.route for defn in main.ACTIONS.values() if defn.route}
    assert carried <= routes
    assert all(main.ACTIONS[action].route is None for action in links.ACTIONS)


def test_every_route_of_the_table_is_one_the_web_api_has():
    from tools.procesio import swagger
    routes = {(ep["method"], ep["path"].lower()) for ep in swagger.all_endpoints()}
    for method, path, _ in links.API_WRITES:
        if "{collection}" in path:
            continue
        template = re.sub(r"\{[^}]+\}", "{}", path.lower())
        assert any(m == method and re.sub(r"\{[^}]+\}", "{}", p) == template for m, p in routes), path


def test_a_form_query_links_the_form_it_belongs_to():
    out = links.attach("form-set-saved-statement", _args(form_id=ID, query_id="q"), _Client(), {})
    assert out["link"]["path"] == f"/admin/forms/designer/{ID}#{WS}"


@pytest.mark.parametrize("action,kind,page", [
    ("credential-edit", "credential", f"/admin/credentials-manager/{ID}"),
    ("datatype-add-attribute", "data-model", f"/admin/data-model/{ID}"),
    ("document-edit", "document", f"/admin/document-designer/edit/{ID}"),
])
def test_a_page_that_does_not_check_the_workspace_out_gets_no_hash(action, kind, page):
    out = links.attach(action, _args(id=ID, config=None), _Client(), {"edited": True})
    assert out["link"]["kind"] == kind and out["link"]["path"] == page


def test_without_a_known_workspace_the_hash_is_left_out():
    out = links.attach("process-edit", _args(id=ID, dry_run=False), _Client(workspace_id=None), {})
    assert out["link"]["path"] == f"/admin/process/designer/{ID}"


def test_a_copy_links_the_copy_not_its_source():
    source = "99999999-8888-7777-6666-555555555555"
    out = links.attach("duplicate-process", _args(id=source), _Client(),
                       {"result": {"source_id": source, "copy_id": ID, "title": "Copy of A"}})
    assert out["link"]["id"] == ID and out["link"]["name"] == "Copy of A"


@pytest.mark.parametrize("answer", [ID, {"id": ID, "name": "Orders"}])
def test_a_new_data_store_is_linked_from_what_the_web_api_answered(answer):
    out = links.attach("datastore-create", _args(), _Client(), {"result": answer})
    assert out["link"]["path"] == f"/admin/data-store/{ID}#{WS}"


def test_the_name_comes_from_a_config_file_too(tmp_path):
    cfg = tmp_path / "form.json"
    cfg.write_text(json.dumps({"name": "Leave request", "elements": []}), encoding="utf-8")
    out = links.attach("form-create", _args(config=None, config_file=str(cfg), dry_run=False),
                       _Client(), {"created": True, "id": ID})
    assert out["link"]["name"] == "Leave request"


# -- no link ------------------------------------------------------------------------

@pytest.mark.parametrize("args,result", [
    (_args(config="{}", dry_run=True), {"dry_run": True, "dto": {}}),
    (_args(config="{}", dry_run=False), {"dry_run": True}),
    (_args(id=ID), {"result": {"saved": False, "dry_run": True}}),
])
def test_a_dry_run_saved_nothing_and_gets_no_link(args, result):
    assert "link" not in links.attach("relayout-process" if "result" in result else "process-create",
                                      args, _Client(), result)


@pytest.mark.parametrize("result", [
    {"created": True, "id": None},
    {"created": True, "id": "Process created"},
    {"created": True},
])
def test_an_id_that_is_not_one_gets_no_link(result):
    assert "link" not in links.attach("process-create", _args(config="{}", dry_run=False),
                                      _Client(), result)


def test_a_result_is_left_as_it_is_when_it_already_links_or_is_not_an_object():
    own = {"link": "elsewhere", "id": ID}
    assert links.attach("process-edit", _args(id=ID), _Client(), own) is own
    assert links.attach("process-edit", _args(id=ID), _Client(), [ID]) == [ID]
    assert links.attach("get-process", _args(id=ID), _Client(), {"id": ID}) == {"id": ID}


# -- dispatch ------------------------------------------------------------------------

def test_dispatch_puts_the_link_first(monkeypatch):
    def add_args(p):
        p.add_argument("--id")
        p.add_argument("--workspace-id", dest="workspace_id")
        p.add_argument("--profile")

    monkeypatch.setitem(main.ACTIONS, "process-edit", ActionDef(
        func=lambda client, args: {"edited": True, "id": args.id}, add_args=add_args,
        needs_client=True, description="edit"))
    profile = {"type": "apikey", "key": "N", "value": "V", "app_base": APP}
    out = main.dispatch("process-edit", ["--id", ID, "--workspace-id", WS],
                        client_builder=lambda prof: ProcesioClient(profile=profile, name="t",
                                                                   session=FakeSession()))
    assert list(out) == ["link", "edited", "id"]
    assert out["link"]["url"] == f"{APP}/admin/process/designer/{ID}#{WS}"


def test_dispatch_hands_a_generated_action_its_route(monkeypatch):
    def add_args(p):
        p.add_argument("--id")
        p.add_argument("--profile")

    monkeypatch.setitem(main.ACTIONS, "delete-something-renamed", ActionDef(
        func=lambda client, args: {"result": None}, add_args=add_args, needs_client=True,
        description="delete", route=("DELETE", "/api/Webhooks/{id}")))
    profile = {"type": "apikey", "key": "N", "value": "V", "app_base": APP}
    out = main.dispatch("delete-something-renamed", ["--id", ID],
                        client_builder=lambda prof: ProcesioClient(profile=profile, name="t",
                                                                   session=FakeSession()))
    assert out["link"] == {"kind": "webhook", "id": ID, "change": "deleted"}


# -- an installation whose app host is not known ---------------------------------------------

def test_a_profile_with_its_own_web_api_and_no_app_host_gets_the_path_and_no_address():
    client = _Client()
    client.own_urls = {"web_base": "http://web-api.cluster"}
    out = links.attach("process-rename", _args(id=ID, dry_run=False), client, {"ok": True})
    assert out["link"]["path"] == f"/admin/process/designer/{ID}#{WS}" and "url" not in out["link"]
    client.own_urls["app_base"] = APP
    assert links.attach("process-rename", _args(id=ID, dry_run=False), client,
                        {"ok": True})["link"]["url"].startswith(APP)


def test_the_address_a_form_opens_at_does_not_take_the_place_of_its_record():
    out = links.attach("form-create", _args(config='{"name": "F"}', dry_run=False), _Client(),
                       {"created": True, "id": ID, "form_link": {"url": "https://forms.example.com/x"}})
    assert out["link"]["kind"] == "form" and out["form_link"]["url"] == "https://forms.example.com/x"
