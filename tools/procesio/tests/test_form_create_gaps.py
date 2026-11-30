"""Gaps agents hit while building forms with form-create, and run-form-with-files.

1. A RUN_PROCESS map row the builder writes has the designer's `{value, isList, path}` sides
   (bare strings are accepted by the API and give a row the designer cannot render).
2. `messages` sets the form's texts (the thank-you after a submit, ...).
3. `publicUrl` creates the form's public link after the save and reports it; the host comes
   from the active environment.
4. `validation` says what was checked instead of being null.
5. An auto-derived element name carries no HTML tag letters.
6. run-form-with-files takes the FORM's workspace for its header, all zeros for a personal one.

Every test runs against fakes: no live HTTP.
"""
from __future__ import annotations

import itertools
import json
import uuid

import pytest

from tools.procesio import main
from tools.procesio.client import ProcesioClient
from tools.procesio.dto.form import addelement, builder as fb, publicurl
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.tests.conftest import FakeResp, FakeSession

ZERO = publicurl.ZERO_WORKSPACE
WS = "3fd85e9d-0000-4000-8000-000000000001"
PID = "aaaaaaaa-0000-4000-8000-000000000001"
V_NAME, V_LIST, V_OUT = ("bbbbbbbb-0000-4000-8000-000000000001",
                         "bbbbbbbb-0000-4000-8000-000000000002",
                         "bbbbbbbb-0000-4000-8000-000000000003")
FORMS = "https://forms.example.test"
PROFILE = {"type": "apikey", "key": "N", "value": "V", "forms_base": FORMS,
           "web_base": "https://api.example.test"}


def _ctx(**extra):
    cnt = itertools.count(1)
    return {"new_id": lambda: f"00000000-0000-0000-0000-{next(cnt):012d}",
            "process_vars": {PID: {"name": V_NAME, "items": V_LIST, "answer": V_OUT}},
            "process_var_lists": {PID: {V_NAME: False, V_LIST: True, V_OUT: False}}, **extra}


def _client(session, profile=None):
    return ProcesioClient(profile=profile or PROFILE, name="t", session=session)


def _call(action, argv, session, profile=None):
    return main.dispatch(action, argv, client_builder=lambda prof: _client(session, profile))


def _click(dto, name="send"):
    btn = next(e for e in dto["Data"]["elements"]
               if any(c.get("key") == "name" and c.get("value") == name for c in e["configs"]))
    return next(c["value"] for c in btn["configs"] if c["key"] == "onClickEvents")["events"][0]


def _contact(**extra) -> dict:
    return {"name": "AATQA Contact", "elements": [
        {"type": "paragraph", "label": "<p>Send us a message &amp; we answer</p>"},
        {"type": "input", "label": "Name", "name": "fullname"},
        {"type": "select", "label": "Topics", "name": "topics", "multiple": True,
         "options": ["a", "b"]},
        {"type": "input", "label": "Answer", "name": "answer"},
        {"type": "button", "label": "Send", "name": "send", "submit": True, "events": [
            {"on": "click", "do": "process", "processId": PID, "syncRun": True,
             "inputs": [{"to": "name", "from": "fullname"}, {"to": "items", "from": "topics"}],
             "outputs": [{"to": "answer", "from": "answer"}]}]}], **extra}


def _simple(**extra) -> dict:
    """The same form without the process event: a dry run of it needs no client."""
    cfg = _contact(**extra)
    cfg["elements"][-1] = {"type": "button", "label": "Send", "name": "send", "submit": True}
    return cfg


_VARIABLES = [{"id": V_NAME, "name": "name", "isList": False},
              {"id": V_LIST, "name": "items", "isList": True},
              {"id": V_OUT, "name": "answer", "isList": False}]


# -- 1. the map rows ----------------------------------------------------------------------

def test_run_process_map_sides_are_designer_objects():
    dto = fb.build(_contact(), _ctx())
    cfg = _click(dto)["config"]
    root = dto["Data"]["dataModel"]["id"]
    for row in cfg["inputMap"] + cfg["outputMap"]:
        assert set(row) == {"id", "left", "right"}
        assert set(row["left"]) == {"value", "isList", "path"} and row["left"]["path"] == {}
        assert set(row["right"]) == {"value", "isList", "path"} and row["right"]["path"] is None
        assert row["right"]["value"].startswith(root + ".")
    assert [r["left"]["value"] for r in cfg["inputMap"]] == [V_NAME, V_LIST]
    assert cfg["outputMap"][0]["left"]["value"] == V_OUT


def test_is_list_follows_the_process_variable_and_the_form_side_stays_false():
    """As the designer writes it: a list variable mapped to a field's value path."""
    cfg = _click(fb.build(_contact(), _ctx()))["config"]
    name_row, list_row = cfg["inputMap"]
    assert name_row["left"]["isList"] is False and list_row["left"]["isList"] is True
    assert name_row["right"]["isList"] is False and list_row["right"]["isList"] is False


def test_a_field_declared_after_the_button_is_resolved_inside_the_object():
    cfg = _contact()
    cfg["elements"].insert(0, cfg["elements"].pop())          # the button first
    dto = fb.build(cfg, _ctx())
    row = _click(dto)["config"]["outputMap"][0]
    assert row["right"]["value"].split(".")[1] == fb._FIELDS_NS


def test_a_side_given_in_the_object_shape_keeps_its_path():
    cfg = _contact()
    chain = {"attr-1": {"id": "attr-1"}}
    cfg["elements"][-1]["events"][0]["outputs"] = [
        {"to": "answer", "from": {"value": "answer", "path": chain}}]
    row = _click(fb.build(cfg, _ctx()))["config"]["outputMap"][0]
    assert row["left"] == {"value": V_OUT, "path": chain, "isList": False}


def test_an_unknown_process_variable_is_refused_when_the_variables_are_known():
    cfg = _contact()
    cfg["elements"][-1]["events"][0]["inputs"] = [{"to": "nmae", "from": "fullname"}]
    with pytest.raises(UsageError) as e:
        fb.build(cfg, _ctx())
    assert "'nmae'" in str(e.value) and "answer, items, name" in str(e.value)


def test_form_create_posts_object_rows_with_is_list_read_from_the_process():
    def responder(method, url, kw):
        if method == "GET" and f"/api/Projects/{PID}" in url:
            return FakeResp(200, {"flow": {"variables": _VARIABLES}})
        return FakeResp(200, {})
    s = FakeSession(responder=responder)
    out = _call("form-create", ["--dry-run", "--config", json.dumps(_contact())], s)
    cfg = _click(out["dto"])["config"]
    assert cfg["inputMap"][1]["left"] == {"value": V_LIST, "isList": True, "path": {}}


# -- 2. messages ---------------------------------------------------------------------------

def _messages(dto) -> dict:
    return {m["type"]: m for m in dto["Data"]["messages"]}


def test_messages_set_the_thank_you_text_and_keep_the_other_defaults():
    dto = fb.build(_contact(messages={"SUBMIT_SUCCESS": "Thanks, we will write back."}), _ctx())
    got = _messages(dto)
    assert got["SUBMIT_SUCCESS"]["text"] == "Thanks, we will write back."
    assert got["SUBMIT_SUCCESS"]["title"] == fb._shell()["messages"][0]["title"]   # kept
    assert got["SUBMIT_FAILED"]["text"].startswith("Oops")
    assert len(dto["Data"]["messages"]) == len(fb._shell()["messages"])


def test_message_keys_take_any_spelling_and_a_title():
    dto = fb.build(_contact(messages={"submitSuccess": {"text": "Done", "title": "OK"},
                                      "submit-failed": "Try again later"}), _ctx())
    got = _messages(dto)
    assert (got["SUBMIT_SUCCESS"]["text"], got["SUBMIT_SUCCESS"]["title"]) == ("Done", "OK")
    assert got["SUBMIT_FAILED"]["text"] == "Try again later"


def test_messages_as_a_list_and_a_type_the_shell_lacks():
    dto = fb.build(_contact(messages=[{"type": "NOT_AUTHORIZED", "text": "Members only"}]), _ctx())
    got = _messages(dto)
    assert got["NOT_AUTHORIZED"] == {"type": "NOT_AUTHORIZED", "title": "\U0001F512",
                                     "customizable": True, "text": "Members only"}


@pytest.mark.parametrize("bad, words", [
    ({"THANK_YOU": "x"}, "not a form message type"),
    ({"NOT_FOUND": "x"}, "designer does not offer it"),
    ({"SUBMIT_SUCCESS": {"body": "x"}}, "takes `text` and `title`"),
])
def test_a_wrong_message_is_refused(bad, words):
    with pytest.raises(UsageError) as e:
        fb.build(_contact(messages=bad), _ctx())
    assert words in str(e.value)


def test_form_create_schema_accepts_messages_and_public_url():
    out = main.dispatch("form-create", ["--dry-run", "--config", json.dumps(_simple(
        messages={"SUBMIT_SUCCESS": "Thanks"}, publicUrl=True))], client_builder=lambda p: None)
    assert _messages(out["dto"])["SUBMIT_SUCCESS"]["text"] == "Thanks"


def _live_form(messages, ws=WS):
    return {"id": "F1", "name": "AATQA Contact", "isPrivate": False, "type": 1, "status": 1,
            "state": True, "assignees": [], "queries": [], "customUrl": None,
            "workspaceId": ws, "data": {"elements": [], "events": [], "messages": messages}}


def test_form_edit_without_messages_keeps_the_live_ones():
    live = [{"type": "SUBMIT_SUCCESS", "title": "x", "text": "Live thank-you", "customizable": True}]
    s = FakeSession(queue=[FakeResp(200, _live_form(live))])
    out = _call("form-edit", ["--id", "F1", "--dry-run", "--config", json.dumps(
        {"name": "AATQA Contact", "elements": [{"type": "input", "name": "a"}]})], s)
    assert out["dto"]["Data"]["messages"] == live


def test_form_edit_with_messages_starts_from_the_defaults():
    live = [{"type": "SUBMIT_SUCCESS", "title": "x", "text": "Live thank-you", "customizable": True}]
    s = FakeSession(queue=[FakeResp(200, _live_form(live))])
    out = _call("form-edit", ["--id", "F1", "--dry-run", "--config", json.dumps(
        {"name": "AATQA Contact", "elements": [], "messages": {"SUBMIT_FAILED": "Sorry"}})], s)
    got = _messages(out["dto"])
    assert got["SUBMIT_FAILED"]["text"] == "Sorry"
    assert got["SUBMIT_SUCCESS"]["text"] == fb._shell()["messages"][0]["text"]


# -- 3. the public link ------------------------------------------------------------------

def test_requested_slug():
    assert publicurl.requested_slug(True, "AATQA-C1 Contact") == "aatqa-c1-contact"
    assert publicurl.requested_slug("my-form_2", "x") == "my-form_2"
    assert publicurl.requested_slug(False, "x") is None
    for bad in ("two words", "a/b", "api", "Health"):
        with pytest.raises(UsageError):
            publicurl.requested_slug(bad, "x")


def test_links_use_the_given_host_and_zeros_for_a_personal_workspace():
    assert publicurl.links(FORMS + "/", "F1", None) == {
        "link": f"{FORMS}/forms/F1#{ZERO}", "by_id": f"{FORMS}/forms/F1#{ZERO}"}
    assert publicurl.links(FORMS, "F1", WS, "Ab12") == {
        "link": f"{FORMS}/Ab12", "tiny": f"{FORMS}/Ab12", "by_id": f"{FORMS}/forms/F1#{WS}"}


def test_dry_run_shows_the_requested_record_and_plans_the_check():
    out = main.dispatch("form-create", ["--dry-run", "--config", json.dumps(
        _simple(publicUrl="contact-us"))], client_builder=lambda p: None)
    assert out["dto"]["CustomUrl"] == {"EntityId": out["dto"]["Id"], "EntityType": 1,
                                       "Type": 3, "Url": "contact-us"}
    planned = out["validation"]["after_save"][0]
    assert planned["check"] == "public URL" and planned["slug"] == "contact-us"


def test_no_public_url_unless_asked():
    out = main.dispatch("form-create", ["--dry-run", "--config", json.dumps(_simple())],
                        client_builder=lambda p: None)
    assert out["dto"]["CustomUrl"] is None and "after_save" not in out["validation"]


def test_public_url_on_a_private_form_warns():
    ctx = _ctx(_build_warnings=[])
    fb.build(_contact(publicUrl=True, isPrivate=True), ctx)
    assert any("private form" in w for w in ctx["_build_warnings"])


class _Api:
    """A stateful fake of the endpoints form-create touches."""

    def __init__(self, ws=WS, refuse=None, existing=None):
        self.ws, self.refuse, self.record = ws, refuse, existing
        self.form_id = None
        self.calls: list = []

    def __call__(self, method, url, kw):
        path = url.split("example.test", 1)[1]
        self.calls.append((method, path))
        if method == "GET" and path.startswith(f"/api/Projects/{PID}"):
            return FakeResp(200, {"flow": {"variables": _VARIABLES}})
        if method == "POST" and path == "/api/FormTemplate":
            self.form_id = kw["json"]["Id"]
            return FakeResp(200, self.form_id)
        if method == "PUT" and path == "/api/FormTemplate":
            self.put = kw["json"]
            return FakeResp(200, {})
        if method == "GET" and path == f"/api/FormTemplate/{self.form_id}":
            return FakeResp(200, {"id": self.form_id, "workspaceId": self.ws, "queries": [],
                                  "customUrl": self.record, "data": {"elements": []}})
        if method == "GET" and path.startswith("/api/CustomUrl/FormTemplate/"):
            return FakeResp(200, self.record) if self.record else FakeResp(200, None, text="")
        if method == "POST" and path == "/api/CustomUrl/FormTemplate":
            self.posted = kw["json"]
            if self.refuse:
                return FakeResp(400, [{"statusCode": 1008, "value": self.refuse,
                                       "target": "CustomUrl"}])
            self.record = {"id": "cu-1", "url": kw["json"]["url"], "tinyUrl": "Tiny_1",
                           "entityId": self.form_id, "workspaceId": self.ws}
            return FakeResp(200, self.record)
        if method == "GET" and path == "/Tiny_1":
            return FakeResp(200, content=json.dumps({"id": self.form_id}).encode())
        raise AssertionError(f"unexpected call {method} {path}")


def test_form_create_with_public_url_creates_and_reports_the_link():
    api = _Api()
    out = _call("form-create", ["--config", json.dumps(_contact(publicUrl=True))],
                FakeSession(responder=api))
    assert api.posted == {"workspaceId": WS, "entityId": api.form_id, "entityType": 1,
                          "type": 3, "url": "aatqa-contact"}
    check = out["validation"]["after_save"][0]
    assert check["status"] == "created" and check["resolves"] is True
    assert check["link"] == f"{FORMS}/Tiny_1"
    assert check["by_id"] == f"{FORMS}/forms/{api.form_id}#{WS}"
    assert out["result"]["customUrl"]["tinyUrl"] == "Tiny_1"
    assert out["public_url"]["link"] == f"{FORMS}/Tiny_1"      # also at the top of the answer
    assert not any("publicUrl" in w for w in out.get("warnings", []))


def test_form_edit_with_public_url_gives_an_existing_form_its_link():
    api = _Api()
    api.form_id = "F1"
    out = _call("form-edit", ["--id", "F1", "--config", json.dumps(_simple(publicUrl=True))],
                FakeSession(responder=api))
    assert api.posted["entityId"] == "F1" and api.posted["workspaceId"] == WS
    assert out["result"]["customUrl"]["tinyUrl"] == "Tiny_1"
    assert out["public_url"]["status"] == "created"           # an edit has no validation block
    assert api.put["CustomUrl"]["Url"] == "aatqa-contact"     # the request, which the PUT ignores


def test_a_form_that_already_has_a_link_is_not_given_another():
    api = _Api(existing={"id": "cu-0", "url": "old", "tinyUrl": "Tiny_1"})
    out = _call("form-create", ["--config", json.dumps(_contact(publicUrl=True))],
                FakeSession(responder=api))
    assert ("POST", "/api/CustomUrl/FormTemplate") not in api.calls
    assert out["validation"]["after_save"][0]["status"] == "exists"


def test_a_refused_link_is_reported_and_the_form_still_created():
    api = _Api(refuse="Url already exists.")
    out = _call("form-create", ["--config", json.dumps(_contact(publicUrl=True))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert out["created"] is True and check["status"] == "refused"
    assert check["error"] == "Url already exists."
    assert any("without a public link" in w for w in out["warnings"])


class _TakenOnce(_Api):
    """The first slug is taken in the workspace, as a second form of the same name finds."""

    def __call__(self, method, url, kw):
        path = url.split("example.test", 1)[1]
        if method == "POST" and path == "/api/CustomUrl/FormTemplate" and not hasattr(self, "tried"):
            self.tried = kw["json"]["url"]
            self.calls.append((method, path))
            return FakeResp(400, [{"statusCode": 400, "value": "Duplicate Entry. Please provide "
                                                               "unique data."}])
        return super().__call__(method, url, kw)


def test_a_taken_slug_made_from_the_name_is_retried_with_the_form_id():
    api = _TakenOnce()
    out = _call("form-create", ["--config", json.dumps(_contact(publicUrl=True))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert api.tried == "aatqa-contact" and check["slug_taken"] == "aatqa-contact"
    assert check["status"] == "created" and check["slug"] == f"aatqa-contact-{api.form_id[:8]}"


def test_a_taken_slug_the_caller_chose_is_not_changed():
    api = _TakenOnce()
    out = _call("form-create", ["--config", json.dumps(_contact(publicUrl="contact-us"))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert check["status"] == "refused" and check["error"].startswith("Duplicate Entry")
    assert any("Duplicate Entry" in w for w in out["warnings"])


def test_a_personal_workspace_gets_the_link_by_id_and_no_custom_url_call():
    api = _Api(ws=ZERO)
    out = _call("form-create", ["--config", json.dumps(_contact(publicUrl=True))],
                FakeSession(responder=api))
    check = out["validation"]["after_save"][0]
    assert check["status"] == "not_available"
    assert check["link"] == f"{FORMS}/forms/{api.form_id}#{ZERO}"
    assert not any(c[1].startswith("/api/CustomUrl") for c in api.calls)
    assert any("personal workspace" in w for w in out["warnings"])


def test_resolves_reads_the_web_api_not_the_forms_host():
    s = FakeSession(queue=[FakeResp(404, content=b'{"title":"Not Found"}')])
    got = publicurl.resolves(_client(s), "nope", "F1")
    assert got == {"resolves": False, "http_status": 404}
    assert s.calls[0]["url"] == "https://api.example.test/nope"


def test_the_server_words_are_read_from_its_error_list():
    e = ProcesioAPIError(400, "HTTP 400", {"body": [{"statusCode": 1008,
                                                     "value": "Not working on workspace."}]})
    assert publicurl.api_error_text(e) == "Not working on workspace."


# -- 4. validation ----------------------------------------------------------------------

def test_validation_says_there_is_no_server_validator_and_lists_the_checks():
    out = main.dispatch("form-create", ["--dry-run", "--config", json.dumps(_simple())],
                        client_builder=lambda p: None)
    v = out["validation"]
    assert v is not None and v["server_validator"] is False
    assert "no pre-save validator" in v["note"]
    assert [c["check"] for c in v["checks"]] == ["config schema", "build", "lint"]


def test_validation_counts_the_lint_findings():
    cfg = _simple(theme={"--not-a-var": "1"})
    out = main.dispatch("form-create", ["--dry-run", "--config", json.dumps(cfg)],
                        client_builder=lambda p: None)
    lint = out["validation"]["checks"][2]
    assert lint["result"] == f"{len(out['warnings'])} finding(s)"


def test_the_real_create_returns_the_same_report():
    api = _Api()
    out = _call("form-create", ["--config", json.dumps(_contact())], FakeSession(responder=api))
    assert out["validation"]["server_validator"] is False


# -- 5. names derived from HTML labels ----------------------------------------------------

def test_html_tags_and_entities_do_not_reach_a_derived_name():
    assert fb._field_slug("<p>Send us a message</p>") == "sendusamessage"
    assert fb._field_slug("<h2 class='x'>Terms &amp; conditions</h2>") == "termsconditions"
    assert fb._field_slug("<hr/>", "divider") == "divider"
    dto = fb.build(_contact(), _ctx())
    names = [c["value"] for e in dto["Data"]["elements"] for c in e["configs"] if c["key"] == "name"]
    assert "sendusamessageweanswer" in names


def test_form_add_element_derives_the_same_name():
    form = {"id": "F1", "data": fb.build({"name": "F", "elements": []}, _ctx())["Data"]}
    data = addelement.add_elements(form, [{"type": "paragraph", "label": "<p>Hello <b>there</b></p>"}])
    names = [c["value"] for e in data["elements"] for c in e["configs"] if c["key"] == "name"]
    assert names == ["hellothere"]


# -- 6. run-form-with-files takes the form's workspace -------------------------------------

def _form_run_responder(form_ws, seen, form_status=200):
    inst = str(uuid.uuid4())

    def responder(method, url, kw):
        path = url.split("example.test", 1)[1]
        seen.append((method, path, (kw.get("headers") or {}).get("formTemplateWorkspaceId")))
        if method == "GET" and path == "/api/FormTemplate/F1":
            if form_status != 200:
                return FakeResp(form_status, {"error": "no"})
            return FakeResp(200, {"id": "F1", "workspaceId": form_ws})
        if path.endswith("/publish"):
            return FakeResp(200, content=json.dumps({"id": inst}).encode())
        if path.endswith("/launch"):
            return FakeResp(200, content=b"{}")
        if path.endswith("/variables"):
            return FakeResp(200, content=json.dumps(
                {"status": 50, "variables": [{"name": "out", "defaultValue": "ok"}]}).encode())
        raise AssertionError(f"unexpected call {method} {path}")
    return responder


_RUN = ["--form-id", "F1", "--process-id", "P1", "--payload", "{}"]


def test_a_personal_workspace_form_runs_with_the_zero_header():
    seen: list = []
    out = _call("run-form-with-files", _RUN, FakeSession(responder=_form_run_responder(ZERO, seen)))
    assert out["workspace_id"] == ZERO and out["workspace_source"] == "form (personal workspace)"
    assert {h for m, p, h in seen if "/FormProcess/" in p} == {ZERO}
    assert out["variable"] == {"out": "ok"}


def test_a_null_workspace_on_the_form_is_the_personal_one():
    seen: list = []
    out = _call("run-form-with-files", _RUN, FakeSession(responder=_form_run_responder(None, seen)))
    assert out["workspace_id"] == ZERO


def test_a_team_workspace_form_runs_with_its_own_workspace():
    seen: list = []
    out = _call("run-form-with-files", _RUN, FakeSession(responder=_form_run_responder(WS, seen)),
                profile={**PROFILE, "workspace_id": "some-other-ws"})
    assert out["workspace_id"] == WS and out["workspace_source"] == "form"


def test_an_explicit_workspace_wins_without_reading_the_form():
    seen: list = []
    out = _call("run-form-with-files", _RUN + ["--workspace-id", WS],
                FakeSession(responder=_form_run_responder(ZERO, seen)))
    assert out["workspace_source"] == "--workspace-id"
    assert ("GET", "/api/FormTemplate/F1", None) not in seen


def test_an_unreadable_form_falls_back_to_the_profile_or_says_what_to_pass():
    seen: list = []
    out = _call("run-form-with-files", _RUN,
                FakeSession(responder=_form_run_responder(WS, seen, form_status=404)),
                profile={**PROFILE, "workspace_id": WS})
    assert out["workspace_id"] == WS and out["workspace_source"].startswith("profile")
    with pytest.raises(UsageError) as e:
        _call("run-form-with-files", _RUN,
              FakeSession(responder=_form_run_responder(WS, [], form_status=404)))
    assert ZERO in str(e.value)
