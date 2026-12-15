"""Process versions: who reads which definition, and the save that must not eat the draft.

The platform answers the ACTIVE version to a plain read and writes the DRAFT on a save, so an
in-place edit that read the plain way replaced the draft with the active version and reported
success (measured on production, 2026-12-15).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tools.procesio import main, processread
from tools.procesio.client import ProcesioClient
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.tests.conftest import FakeResp, FakeSession

ROOT = Path(__file__).resolve().parents[1]
PID = "11111111-1111-1111-1111-111111111111"
V1 = {"id": "aaaaaaaa-0000-0000-0000-000000000001", "number": 1, "name": "first", "isActive": True}
V2 = {"id": "aaaaaaaa-0000-0000-0000-000000000002", "number": 2, "name": "second", "isActive": False}


class Platform:
    """The measured behaviour, small: one process, a draft, saved versions, one of them active."""

    workspace_id = "w"
    profile: dict = {}

    def __init__(self, *, active=V1, versions=(V2, V1), has_versions=True):
        self.draft = {"id": PID, "title": "P", "isValid": True, "variables": [{"id": "d", "name": "only_draft"}],
                      "actions": [{"id": "n1", "actionName": "draft"}]}
        self.saved = {v["id"]: {**self.draft, "variables": [{"id": "a", "name": "only_active"}],
                                "actions": [{"id": "n9", "actionName": v["name"]}]} for v in versions}
        self.active, self.versions, self.has_versions = active, [dict(v) for v in versions], has_versions
        self.calls: list = []

    def _marks(self, version=None):
        a = self.active or {}
        return {"activeVersionId": a.get("id"), "activeVersionNumber": a.get("number"),
                "activeVersionName": a.get("name"), "versionId": version and version["id"],
                "versionNumber": version and version["number"], "versionName": version and version["name"]}

    def get(self, path, query=None):
        self.calls.append(("GET", path, query))
        if path.endswith("/versions"):
            if not self.has_versions:
                raise ProcesioAPIError(404, "HTTP 404", {})
            return self.versions
        if "/versions/" in path:
            vid = path.rsplit("/", 1)[1]
            v = next(x for x in self.versions if x["id"] == vid)
            return {"version": v, "flow": {**self.saved[vid], **self._marks(v)}}
        if (query or {}).get("draft") == "true" or not self.active:
            return {"flow": {**self.draft, **self._marks()}}
        return {"flow": {**self.saved[self.active["id"]], **self._marks(self.active)}}

    def post(self, path, body=None, query=None, **kw):
        self.calls.append(("POST", path, body))
        if "/publish" in path:
            return {"id": "inst"}
        if path.endswith("/launch"):
            return {"instanceId": "inst", "status": 50, "variable": {"o": "draft"}}
        if path.endswith("/run"):
            return {"instanceId": "inst2", "status": 50, "variable": {"o": "active"}}
        return {**V2, "isActive": path.endswith("/set-active")}

    def patch(self, path, body=None, **kw):
        self.calls.append(("PATCH", path, body)); return {**V2, **body}

    def delete(self, path, **kw):
        self.calls.append(("DELETE", path, None)); return {}


def go(platform, action, *argv):
    return main.dispatch(action, ["--id", PID, *argv], client_builder=lambda profile: platform)


# -- the two reads ---------------------------------------------------------------------------

def test_an_editor_reads_the_draft_and_a_caller_the_active_version():
    p = Platform()
    assert processread.flow_in(processread.read_draft(p, PID))["variables"][0]["name"] == "only_draft"
    assert processread.flow_in(processread.read_as_caller(p, PID))["variables"][0]["name"] == "only_active"


def test_a_process_with_no_active_version_reads_the_same_both_ways():
    p = Platform(active=None)
    assert processread.read_draft(p, PID) == processread.read_as_caller(p, PID)
    assert processread.about(processread.read_draft(p, PID)) is None
    assert processread.after_edit(processread.read_draft(p, PID)) is None


# the only modules that may spell the path: the module that owns it, and the ones that call other
# routes under it or only document it
def test_no_module_reads_a_process_by_hand():
    by_hand = re.compile(r"""\.get\(\s*f["']/api/Projects/\{[^}]+\}["']""")
    found = [f"{f.relative_to(ROOT)}:{n}" for f in ROOT.rglob("*.py")
             if "tests" not in f.parts and "docs_info" not in f.parts and f.name != "processread.py"
             for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if by_hand.search(line)]
    assert not found, ("read a process with processread.read_draft (an editor) or read_as_caller (a "
                       f"form, a parent process, a run), never by hand: {found}")


@pytest.mark.parametrize("module, name, wants_draft", [
    ("nodeparams", "_fetch_flow", True), ("nodeparams", "_stored_flow", True),
    ("sqlactions", "_fetch_flow", True), ("process_layout", "_flow_of", True),
    ("process_docs", "_flow", True), ("form_events", "_process_vars", False)])
def test_each_reader_asks_for_the_definition_it_needs(module, name, wants_draft):
    import importlib
    p = Platform()
    getattr(importlib.import_module(f"tools.procesio.handlers.{module}"), name)(p, PID)
    _, path, query = p.calls[0]
    assert path == f"/api/Projects/{PID}"
    assert ((query or {}).get("draft") == "true") is wants_draft


def test_a_desired_state_edit_builds_on_the_draft():
    from tools.procesio.dto.process import builder
    assert builder._read_live_flow(Platform(), PID)["variables"][0]["name"] == "only_draft"


def test_a_form_map_sees_the_variables_of_the_version_the_form_starts():
    from tools.procesio.dto.form import builder

    def rows(variable):
        config = {"elements": [{"type": "button", "name": "go", "events": [
            {"on": "click", "do": "process", "processId": PID, "outputs": [{"to": "x", "from": variable}]}]}]}
        ctx = builder._prepare_ctx(Platform(), config)
        return builder._proc_map([{"to": "x", "from": variable}], {**ctx, "by_name": {}}, ctx["process_vars"][PID], "out", PID)

    assert rows("only_active")[0]["left"]["value"] == "a"
    with pytest.raises(UsageError, match="active version 1, which is what a form runs.*process-version-activate"):
        rows("only_draft")


# -- the stop at the save --------------------------------------------------------------------

def _client(*responses):
    session = FakeSession(queue=list(responses))
    return ProcesioClient(profile={"type": "apikey", "key": "N", "value": "V"}, name="t", session=session), session


@pytest.mark.parametrize("body", [
    {"id": PID, "versionId": V1["id"], "versionNumber": 1, "actions": []},
    {"flow": {"id": PID, "versionId": V1["id"], "actions": []}},
    {"Id": PID, "VersionId": V1["id"], "Actions": []}])
def test_a_definition_read_from_a_version_is_never_saved_over_the_draft(body):
    client, session = _client()
    with pytest.raises(UsageError, match="process-version-restore"):
        client.put("/api/Projects", body)
    assert session.calls == []                       # nothing was sent


def test_the_draft_itself_saves_even_when_a_version_is_active():
    client, session = _client(FakeResp(200, {}))
    client.put("/api/Projects", {"id": PID, "versionId": None, "activeVersionId": V1["id"], "actions": []})
    assert len(session.calls) == 1


# -- get-process -----------------------------------------------------------------------------

def test_get_process_answers_the_draft_and_says_callers_run_something_else():
    out = go(Platform(), "get-process")
    assert out["result"]["flow"]["actions"][0]["actionName"] == "draft"
    assert out["versions"]["shown"] == "draft" and out["versions"]["active"]["number"] == 1


@pytest.mark.parametrize("ref, action_name", [("active", "first"), ("2", "second"), ("v2", "second"),
                                              ("second", "second"), (V2["id"].upper(), "second")])
def test_get_process_reads_the_version_asked_for(ref, action_name):
    out = go(Platform(), "get-process", "--version", ref)
    assert out["result"]["flow"]["actions"][0]["actionName"] == action_name
    assert out["versions"]["shown"]["name"] == action_name


def test_get_process_says_nothing_about_versions_when_there_is_none_active():
    assert "versions" not in go(Platform(active=None), "get-process", "--compact")


def test_an_unknown_version_names_the_saved_ones():
    with pytest.raises(UsageError, match=r"no version '9' \(saved: 2 'second', 1 'first'\)"):
        go(Platform(), "get-process", "--version", "9")


def test_two_versions_with_one_name_are_not_guessed():
    twin = {**V2, "id": "aaaaaaaa-0000-0000-0000-000000000003", "number": 3}
    with pytest.raises(UsageError, match="2 versions are named 'second'"):
        go(Platform(versions=(twin, V2, V1)), "get-process", "--version", "second")


def test_an_installation_without_versions_says_so():
    with pytest.raises(UsageError, match="no process versions"):
        go(Platform(active=None, has_versions=False), "process-version-list")


# -- run-process -----------------------------------------------------------------------------

def test_a_plain_run_names_the_active_version_that_ran():
    out = go(Platform(), "run-process", "--synchronous")
    assert out["result"]["variable"] == {"o": "active"}
    assert out["version"]["number"] == 1 and "--version draft" in out["version"]["note"]


def test_the_draft_runs_by_publishing_the_process_id_as_its_version():
    p = Platform()
    out = go(p, "run-process", "--version", "draft", "--synchronous", "--payload", '{"i": 1}')
    assert out["version"] == "draft" and out["result"]["variable"] == {"o": "draft"}
    posts = [c for c in p.calls if c[0] == "POST"]
    assert posts[0][1:] == (f"/api/Projects/{PID}/instances/publish/{PID}", {"i": 1})
    assert posts[1][1] == "/api/Projects/instances/inst/launch"


def test_a_run_with_no_active_version_is_unchanged():
    p = Platform(active=None)
    out = go(p, "run-process", "--synchronous")
    assert "version" not in out and any(c[1].endswith("/run") for c in p.calls)


def test_a_failed_look_up_after_a_run_does_not_lose_the_run():
    p = Platform()
    p.get = lambda *a, **k: (_ for _ in ()).throw(ProcesioAPIError(500, "down", {}))
    assert go(p, "run-process", "--synchronous")["result"]["status"] == 50


def test_dry_run_shows_the_request_a_chosen_version_would_send():
    out = go(Platform(), "run-process", "--version", "2", "--dry-run")
    assert out["version"] == {"number": 2, "name": "second"} and out["path"].endswith(V2["id"])


# -- the version actions ---------------------------------------------------------------------

def test_list_names_the_active_one():
    out = go(Platform(), "process-version-list")
    assert out["active"]["number"] == 1 and [v["number"] for v in out["versions"]] == [2, 1]


def test_save_refuses_an_invalid_draft_a_long_name_and_a_full_shelf():
    p = Platform(); p.draft["isValid"] = False
    with pytest.raises(UsageError, match="not valid"):
        go(p, "process-version-save", "--name", "x")
    with pytest.raises(UsageError, match="at most 50"):
        go(Platform(), "process-version-save", "--name", "x" * 51)
    full = [{**V2, "id": f"aaaaaaaa-0000-0000-0000-0000000001{i:02d}", "number": i + 2} for i in range(20)]
    with pytest.raises(UsageError, match="already has 20"):
        go(Platform(versions=full), "process-version-save", "--name", "x")


def test_activate_says_what_ran_before_and_does_nothing_twice():
    out = go(Platform(), "process-version-activate", "--version", "2")
    assert out["activated"] and out["previous"] == {"number": 1, "name": "first"}
    p = Platform()
    assert go(p, "process-version-activate", "--version", "1")["activated"] is False
    assert not [c for c in p.calls if c[0] == "POST"]


def test_restore_keeps_a_draft_nobody_saved():
    p = Platform()
    with pytest.raises(UsageError, match="--discard-draft"):
        go(p, "process-version-restore", "--version", "1")
    assert not [c for c in p.calls if c[0] == "POST"]
    assert go(p, "process-version-restore", "--version", "1", "--discard-draft")["restored"]


def test_restore_goes_ahead_when_a_version_already_holds_the_draft():
    p = Platform()
    # the platform copies a design into a version under new node ids
    p.saved[V2["id"]] = {**p.draft, "actions": [{"id": "other", "actionName": "draft"}]}
    assert go(p, "process-version-restore", "--version", "1")["restored"]


def test_the_active_version_is_not_deleted():
    with pytest.raises(UsageError, match="active one"):
        go(Platform(), "process-version-delete", "--version", "first")
    assert go(Platform(), "process-version-delete", "--version", "2")["deleted"]


def test_the_gate_reads_delete_as_irreversible_and_the_rest_as_reversible():
    from agents._lib import reversibility
    assert not reversibility.classify("process-version-delete")["reversible"]
    for a in ("list", "save", "activate", "rename", "restore"):
        assert reversibility.classify(f"process-version-{a}")["reversible"], a


# -- what an edit says -----------------------------------------------------------------------

def test_an_edit_on_a_process_with_an_active_version_says_nobody_runs_it_yet():
    from tools.procesio.handlers.fevalidate import record_save, save_flow

    class Saver(Platform):
        def put(self, path, body=None, **kw):
            self.calls.append(("PUT", path, body)); return {}
    p = Saver()
    flow = processread.flow_in(processread.read_draft(p, PID))
    out = record_save({}, save_flow(p, flow, flow_id=PID, valid=True, layout=False))
    assert out["versions"]["active"]["number"] == 1 and "run-process --version draft" in out["versions"]["next"]
    sent = next(c for c in p.calls if c[0] == "PUT")[2]
    assert sent["versionId"] is None and json.dumps(sent["variables"]).count("only_draft") == 1
