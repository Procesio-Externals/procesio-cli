"""The platform's typed surface: its gates against the registry, and what a named call does.

platform_surface.yaml declares which actions the platform's assistant gets as named tools.
The registry stays the source of truth for what exists. As for the public surface, the two
may drift, never silently, and never past CI:

    1. conformance  every declared target, argument and fixed flag still exists and still
                    means the same thing, and nothing declared is irreversible.
    2. snapshot     the exact tools/list payload is checked in, so a change to what the
                    assistant is offered arrives as a reviewable diff.
    3. isolation    the two declared surfaces share surface.py and nothing else.

Regenerating the snapshot after a deliberate change:
    python -c "import sys; sys.path.insert(0,'webplatform/aat_mcp'); \
import json, platform_server as p; \
open('webplatform/aat_mcp/platform_surface.snapshot.json','w',newline='\\n').write( \
json.dumps(p.build_tools(p.load_surface()), indent=2, ensure_ascii=False)+'\\n')"
"""
from __future__ import annotations

import ast
import http.client
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import bridge
import chat_server
import gate
import http_server
import metrics
import platform_server
import pytest
import registry
import server
import surface

_HERE = Path(__file__).resolve().parents[1]
SNAPSHOT = _HERE / "platform_surface.snapshot.json"
SPECS = platform_server.SURFACE["tools"]
OK = {"ok": True, "data": {"rows": []}, "error": None, "returncode": 0}


def _action(spec):
    """The manifest action a declared tool runs, or None."""
    kind, who, action = platform_server._target(spec)
    try:
        manifest = registry.get_tool(who) if kind == "tool" else registry.get_agent(who)
    except Exception:  # noqa: BLE001
        return None
    return {a.name: a for a in manifest.actions}.get(action)


# --- gate 1: conformance -------------------------------------------------------------------

def test_every_declared_target_still_exists():
    missing = [f"{s['name']} -> {s['target']}" for s in SPECS if _action(s) is None]
    assert not missing, (
        "declared in platform_surface.yaml but not in the registry (an action was renamed "
        f"or removed; update the declaration deliberately): {missing}")


def test_every_declared_argument_and_fixed_flag_still_exists():
    problems = []
    for spec in SPECS:
        action = _action(spec)
        if action is None:
            continue
        manifest = {a.name for a in action.args}
        for flag in [a["flag"] for a in spec.get("args") or []] + list(spec.get("fixed") or {}):
            if flag not in manifest:
                problems.append(f"{spec['name']}: --{flag} no longer exists")
    assert not problems, problems


def test_a_declared_type_is_one_the_action_can_take():
    """A scalar must be declared as the manifest types it. A JSON argument is declared as an
    object or an array where the manifest says string: the bridge encodes it into the one
    flag. That only works for a flag given ONCE, so a repeatable flag is never declared
    as an object."""
    problems = []
    for spec in SPECS:
        action = _action(spec)
        if action is None:
            continue
        manifest = {a.name: a for a in action.args}
        for arg in spec.get("args") or []:
            have = manifest.get(arg["flag"])
            if have is None:
                continue
            want = arg.get("type", "string")
            if want in ("object", "array"):
                if have.type not in ("string", want) or (want == "object" and have.repeatable):
                    problems.append(f"{spec['name']}: --{arg['flag']} is {have.type}, declared {want}")
            elif want != have.type:
                problems.append(f"{spec['name']}: --{arg['flag']} is {have.type}, declared {want}")
    assert not problems, problems


def test_no_required_argument_is_left_undeclared():
    """A new required argument on a declared action leaves the schema valid and every call
    failing, because the surface has no way to supply it. It has to fail here instead."""
    problems = []
    for spec in SPECS:
        action = _action(spec)
        if action is None:
            continue
        supplied = {a["flag"] for a in spec.get("args") or []} | set(spec.get("fixed") or {})
        for arg in action.args:
            if arg.required and arg.name not in supplied and arg.default is None:
                problems.append(f"{spec['name']}: --{arg.name} is required by {spec['target']} "
                                f"but the surface cannot supply it")
    assert not problems, problems


def test_an_argument_the_action_requires_is_required_here_too():
    """Otherwise the client lets the call through and the tool refuses it: one round trip
    for a mistake the schema could have stopped."""
    problems = []
    for spec in SPECS:
        action = _action(spec)
        if action is None:
            continue
        declared = {a["flag"]: bool(a.get("required")) for a in spec.get("args") or []}
        for arg in action.args:
            if arg.required and arg.name in declared and not declared[arg.name]:
                problems.append(f"{spec['name']}: --{arg.name} is required by the action")
    assert not problems, problems


def test_nothing_declared_is_irreversible():
    """This surface has no confirmed twin, so it must carry nothing that needs one."""
    bad = []
    for spec in SPECS:
        _, who, action = platform_server._target(spec)
        verdict = gate.classify(who, action)
        if not verdict["reversible"]:
            bad.append(f"{spec['name']} ({verdict['verb']}/{verdict['blast_class']})")
    assert not bad, bad


def test_every_tool_that_writes_says_whether_it_overwrites():
    """`destructive` is a decision somebody made for each tool, not a default it fell into: a
    client reads the hint to decide when to ask its user first, so a new write tool must say."""
    undecided = [s["name"] for s in SPECS
                 if not s["read_only"] and not isinstance(s.get("destructive"), bool)]
    assert not undecided, undecided
    contradiction = [s["name"] for s in SPECS if s["read_only"] and s.get("destructive")]
    assert not contradiction, contradiction


def test_the_destructive_hint_is_what_the_declaration_says():
    hints = {t["name"]: t["annotations"] for t in platform_server.TYPED_TOOLS}
    for spec in SPECS:
        a = hints[spec["name"]]
        assert a["destructiveHint"] is bool(spec.get("destructive", False)), spec["name"]
        assert not (a["readOnlyHint"] and a["destructiveHint"]), spec["name"]
    # One of each kind, by name: a replace, a run, a stop, and two that only add.
    assert hints["procesio_edit_process"]["destructiveHint"] is True
    assert hints["procesio_run_process"]["destructiveHint"] is True
    assert hints["procesio_stop_instance"]["destructiveHint"] is True
    assert hints["procesio_create_process"]["destructiveHint"] is False
    assert hints["procesio_add_data_store_rows"]["destructiveHint"] is False


def test_a_tool_declared_read_only_and_destructive_is_refused():
    declaration = {"tools": [{"name": "x", "title": "X", "description": "x",
                              "target": {"tool": "procesio", "action": "list-processes"},
                              "read_only": True, "destructive": True}]}
    with pytest.raises(ValueError, match="read_only and destructive"):
        surface.build_tools(declaration)


def test_no_tool_takes_a_workspace_an_environment_a_profile_or_a_file():
    """A turn runs in one workspace with one credential, and the model's files are not on
    this machine. An argument for any of them is a call that can only fail."""
    for spec in SPECS:
        assert not spec.get("common"), spec["name"]
        for arg in spec.get("args") or []:
            assert arg["flag"] not in ("workspace-id", "environment", "profile"), spec["name"]
            assert not arg["flag"].endswith("-file") and arg["flag"] != "out", (spec["name"], arg["flag"])


def test_a_schema_taken_from_the_manifest_is_the_manifest_s():
    spec = platform_server._BY_NAME["procesio_edit_process_nodes"]
    built = {t["name"]: t for t in platform_server.TYPED_TOOLS}[spec["name"]]
    published = {a.name: a for a in _action(spec).args}["changes"].json_schema
    changes = built["inputSchema"]["properties"]["changes"]
    assert changes["items"] == published["items"]
    assert changes["description"] == "The changes, applied in order."


def _structured_args():
    """(tool, declared argument, schema) for every declared argument whose action publishes a
    schema for it in the manifest."""
    found = []
    for spec in SPECS:
        published = {a.name: a.json_schema for a in _action(spec).args if a.json_schema}
        for arg in spec.get("args") or []:
            if arg["flag"] in published:
                found.append((spec, arg, published[arg["flag"]]))
    return found


def test_a_structured_argument_never_leaves_its_shape_to_a_guess():
    """A named tool is called from the tool list alone. An argument that the action checks
    against a schema, declared here as a bare object, is a shape the caller has to guess: it
    then learns the property names from validation errors, one layer per attempt. So the
    schema is in the tool list, or the argument names the guidance topic that serves it."""
    found = _structured_args()
    assert {s["name"] for s, _, _ in found} >= {
        "procesio_create_process", "procesio_edit_process", "procesio_create_form",
        "procesio_edit_form", "procesio_edit_process_nodes"}
    guessed = [f"{s['name']}.{a['flag']}" for s, a, _ in found
               if not (a.get("schema_from_manifest") or a.get("shape_topic"))]
    assert not guessed, (
        f"{guessed}: the action publishes a schema for this argument and the tool passes none "
        "of it on. Say schema_from_manifest: true (a small schema) or shape_topic: <guidance "
        "topic> (a large one).")


def test_a_shape_topic_serves_the_schema_that_the_action_checks_against():
    from agents.procesio import knowledge
    topics = [(s, a, schema) for s, a, schema in _structured_args() if a.get("shape_topic")]
    assert topics
    for spec, arg, schema in topics:
        shape = knowledge.config_shape(arg["shape_topic"])
        assert shape["schema"] == schema, (spec["name"], arg["shape_topic"])
        content = knowledge.load(arg["shape_topic"])["content"]
        assert json.dumps(schema, ensure_ascii=False, separators=(",", ":")) in content


def test_a_shape_topic_fits_in_the_answer_of_the_tool_that_serves_it():
    """A topic over the cap comes back as a preview, and the shape is lost again."""
    from agents.procesio import knowledge
    cap = platform_server._BY_NAME[platform_server.guidance_tool()]["max_response_bytes"]
    for spec in SPECS:
        for topic in platform_server.shape_topics(spec).values():
            assert len(json.dumps(knowledge.load(topic), ensure_ascii=False)) < cap, topic


def test_a_tool_with_a_shape_topic_tells_the_caller_to_load_it():
    built = {t["name"]: t for t in platform_server.TYPED_TOOLS}
    guidance = platform_server.guidance_tool()
    assert guidance == "procesio_get_guidance"
    offered = built[guidance]["inputSchema"]["properties"]["topic"]["description"]
    seen = 0
    for spec in SPECS:
        for name, topic in platform_server.shape_topics(spec).items():
            seen += 1
            tool = built[spec["name"]]
            assert topic in tool["description"] and guidance in tool["description"], spec["name"]
            assert topic in tool["inputSchema"]["properties"][name]["description"], spec["name"]
            assert topic in offered and topic in built[guidance]["description"], topic
    assert seen == 10


def test_the_platform_s_own_format_is_not_offered_as_a_config():
    """procesio_get_process returns the platform's object, which the edit refuses."""
    built = {t["name"]: t for t in platform_server.TYPED_TOOLS}
    assert "NOT a config" in built["procesio_get_process"]["description"]
    assert "send it back" not in built["procesio_get_process"]["description"]
    assert "procesio_get_process returns is refused" in built["procesio_edit_process"]["description"]


def test_every_tool_is_named_for_its_domain_and_says_what_it_does():
    names = [t["name"] for t in platform_server.TYPED_TOOLS]
    assert len(names) == len(set(names))
    for tool in platform_server.TYPED_TOOLS:
        assert tool["name"].startswith("procesio_"), tool["name"]
        assert tool["title"] and len(tool["description"]) > 40, tool["name"]
    assert not set(names) & {t["name"] for t in server.TOOLS}


def test_the_definitions_stay_small_enough_to_send_with_every_request():
    """Every definition rides in every model request. The limit is a prompt to ask whether a
    new tool earns its place, not a number that is right for ever: raise it when the list
    grows by a choice, and never to let a tool in unasked."""
    # 46,000 since the self-test gate and the audit got a tool each: the build guidance tells
    # every caller to run both, and a caller of named tools could reach neither.
    # 62,000 since schedules, webhooks, data models, document templates, the row and column
    # changes of a Data Store, and the copy, rename and stop of a process got named tools:
    # they were asked for by name, because a model finds an action behind run_tool late or
    # not at all, and a caller of the public server cannot reach one there. The two lists of
    # credential names came with them: an action that connects somewhere takes a credential id.
    # 66,000 since process versions (2026-12): an edit changes the draft and callers run the active
    # version, so a caller that can edit but not list, save and activate can never put an edit in
    # use, and one that cannot run the draft tests the old version.
    assert len(json.dumps(platform_server.TYPED_TOOLS)) < 66_000


# --- gate 2: snapshot ---------------------------------------------------------------------

def test_the_typed_tool_list_matches_the_checked_in_snapshot():
    built = platform_server.build_tools(platform_server.load_surface())
    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert built == saved, (
        "the platform's typed tool list changed. If that was intended, regenerate the "
        "snapshot (command in this module's docstring) and let the diff be reviewed.")


def test_the_public_surface_is_built_the_same_way_as_before():
    """Both declared surfaces now go through surface.py. The public one must not move."""
    saved = json.loads((_HERE / "chat_surface.snapshot.json").read_text(encoding="utf-8"))
    assert surface.build_tools(chat_server.load_surface()) == saved


# --- gate 3: isolation --------------------------------------------------------------------

def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def test_the_shared_surface_module_imports_no_server_and_runs_nothing():
    assert not _imports(_HERE / "surface.py") & {
        "server", "chat_server", "platform_server", "bridge", "gate", "protocol"}


def test_the_platform_surface_and_the_public_one_do_not_import_each_other():
    assert "chat_server" not in _imports(_HERE / "platform_server.py")
    assert "platform_server" not in _imports(_HERE / "chat_server.py")
    assert "platform_server" not in _imports(_HERE / "server.py")


# --- which surface is served --------------------------------------------------------------

@pytest.mark.parametrize("value, served", [
    (None, "generic"), ("", "generic"), ("generic", "generic"), ("typed", "typed"),
    ("both", "both"), (" Both ", "both"), ("everything", "generic")])
def test_the_setting_chooses_the_surface_and_an_unknown_value_is_generic(monkeypatch, value, served):
    if value is None:
        monkeypatch.delenv(platform_server.SURFACE_ENV, raising=False)
        assert platform_server.mode() == served
    else:
        monkeypatch.setenv(platform_server.SURFACE_ENV, value)
        assert platform_server.mode() == served and platform_server.mode(value) == served


def test_each_mode_lists_its_tools_named_ones_first():
    generic = [t["name"] for t in server.TOOLS]
    typed = [t["name"] for t in platform_server.TYPED_TOOLS]
    assert [t["name"] for t in platform_server.tools_for("generic")] == generic
    assert [t["name"] for t in platform_server.tools_for("typed")] == typed
    assert [t["name"] for t in platform_server.tools_for("both")] == typed + generic


def test_the_default_serves_exactly_what_was_served_before():
    assert platform_server.MODE == "generic"
    assert platform_server.TOOLS == server.TOOLS
    assert platform_server.SERVER_INFO == server.SERVER_INFO


@pytest.fixture
def serving(monkeypatch):
    """Serve one mode for a test. Returns a function that sets it."""
    def serve(mode):
        monkeypatch.setattr(platform_server, "MODE", mode)
        monkeypatch.setattr(platform_server, "TOOLS", platform_server.tools_for(mode))
    return serve


@pytest.fixture
def ran(monkeypatch):
    """The bridge, replaced by a recorder. `ran.answer` is what the next call returns."""
    monkeypatch.delenv("AAT_HOST_RUNNER_URL", raising=False)
    seen = type("Ran", (), {"calls": [], "answer": dict(OK)})()

    def run(kind):
        def fake(who, action, args, **kwargs):
            seen.calls.append((kind, who, action, args))
            if isinstance(seen.answer, Exception):
                raise seen.answer
            return seen.answer
        return fake
    monkeypatch.setattr(platform_server.bridge, "run_tool", run("tool"))
    monkeypatch.setattr(platform_server.bridge, "run_agent", run("agent"))
    return seen


def test_a_generic_tool_is_unknown_when_only_named_tools_are_served(serving, ran):
    serving("typed")
    payload, is_error = platform_server.call_tool("run_tool", {"tool": "procesio"})
    assert is_error and "unknown tool" in payload["error"] and ran.calls == []


def test_a_named_tool_is_unknown_when_only_generic_tools_are_served(serving, ran):
    serving("generic")
    payload, is_error = platform_server.call_tool("procesio_list_processes", {})
    assert is_error and "unknown tool" in payload["error"] and ran.calls == []


def test_both_modes_reach_both_kinds_of_tool(serving, ran, monkeypatch):
    serving("both")
    monkeypatch.setattr(server.bridge, "_scan_registry", lambda: ([], [], []))
    _, is_error = platform_server.call_tool("procesio_list_processes", {})
    assert not is_error and ran.calls[-1][:3] == ("tool", "procesio", "list-processes")
    payload, is_error = platform_server.call_tool("capabilities", {})
    assert not is_error and payload == {"count": 0, "capabilities": []}


def test_tools_list_and_tools_call_go_through_the_served_surface(serving, ran):
    serving("both")
    listed = platform_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, modern=False)
    assert listed["result"]["tools"] == platform_server.tools_for("both")
    called = platform_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
        "name": "procesio_list_processes", "arguments": {"search": "invoice"}}}, modern=False)
    assert called["result"]["isError"] is False
    assert ran.calls == [("tool", "procesio", "list-processes", {"search": "invoice"})]


# --- what a named call does -----------------------------------------------------------------

def test_a_named_call_runs_its_action_with_flags_for_the_exposed_names(ran):
    platform_server.call_typed("procesio_list_processes", {"search": "invoice", "page_size": 5})
    assert ran.calls == [("tool", "procesio", "list-processes", {"search": "invoice", "page-size": 5})]


def test_an_exposed_name_that_differs_from_the_flag_is_mapped_back(ran):
    platform_server.call_typed("procesio_read_process", {"id": "11111111-1111-1111-1111-111111111111"})
    platform_server.call_typed("procesio_get_instance_status", {"id": "33333333-3333-3333-3333-333333333333", "process_id": "11111111-1111-1111-1111-111111111111"})
    assert ran.calls[0][3] == {"in": "11111111-1111-1111-1111-111111111111"}
    assert ran.calls[1][3] == {"id": "33333333-3333-3333-3333-333333333333", "flow-template-id": "11111111-1111-1111-1111-111111111111"}


def test_the_stop_of_an_instance_names_the_instance_and_its_process(ran):
    platform_server.call_typed("procesio_stop_instance", {"instance_id": "33333333-3333-3333-3333-333333333333", "process_id": "11111111-1111-1111-1111-111111111111"})
    assert ran.calls == [("tool", "procesio", "stop-instance", {"id": "33333333-3333-3333-3333-333333333333", "flow-template-id": "11111111-1111-1111-1111-111111111111"})]


def test_a_schedule_is_created_from_an_object_with_its_cron_beside_it(ran):
    payload = {"name": "Nightly", "targetProcess": "11111111-1111-1111-1111-111111111111", "processInputs": []}
    platform_server.call_typed("procesio_create_schedule", {
        "payload": payload, "cron": "0 6 * * *", "timezone": "Europe/Bucharest"})
    assert ran.calls == [("tool", "procesio", "create-schedule", {
        "payload": payload, "cron": "0 6 * * *", "timezone": "Europe/Bucharest"})]


def test_a_schedule_is_turned_on_or_off_with_one_of_two_words():
    built = {t["name"]: t for t in platform_server.TYPED_TOOLS}
    active = built["procesio_set_schedule_status"]["inputSchema"]["properties"]["active"]
    assert active["enum"] == ["true", "false"]


def test_rows_are_never_updated_without_a_condition(ran):
    """The action takes the conditions as optional and refuses at run time. The tool asks for
    them in its schema, so a call without one never starts."""
    built = {t["name"]: t for t in platform_server.TYPED_TOOLS}
    assert set(built["procesio_update_data_store_rows"]["inputSchema"]["required"]) == {
        "id", "values", "filters"}
    out, is_error = platform_server.call_typed("procesio_update_data_store_rows",
                                               {"id": "44444444-4444-4444-4444-444444444444", "values": {"Status": "Done"}})
    assert is_error and not ran.calls


@pytest.mark.parametrize("tool, action", [
    ("procesio_create_webhook", "webhook-create"), ("procesio_edit_webhook", "webhook-edit"),
    ("procesio_create_data_model", "datatype-create"), ("procesio_edit_data_model", "datatype-edit"),
    ("procesio_create_document_template", "document-create"),
    ("procesio_edit_document_template", "document-edit")])
def test_a_whole_definition_writer_answers_with_an_outline(ran, tool, action):
    """The saved object is not sent back: the caller wrote it, and it can be large."""
    arguments = {"config": {"name": "x"}}
    if "edit" in tool:
        arguments["id"] = "88888888-8888-8888-8888-888888888888"
    platform_server.call_typed(tool, arguments)
    assert ran.calls[0][:3] == ("tool", "procesio", action)
    assert ran.calls[0][3]["brief"] is True and ran.calls[0][3]["config"] == {"name": "x"}


def test_a_structured_argument_reaches_the_bridge_as_it_was_given(ran):
    """The bridge encodes an object into the one flag. The surface must not do it first."""
    changes = [{"op": "set", "node": "Get rates", "property": "Endpoint", "value": "https://x"}]
    platform_server.call_typed("procesio_edit_process_nodes", {"id": "11111111-1111-1111-1111-111111111111", "changes": changes})
    assert ran.calls[0][:3] == ("tool", "procesio", "node-edit-batch")
    assert ran.calls[0][3] == {"id": "11111111-1111-1111-1111-111111111111", "changes": changes}


def test_a_fixed_flag_is_always_sent_and_cannot_be_changed_by_the_caller(ran):
    platform_server.call_typed("procesio_run_process_and_wait", {"id": "11111111-1111-1111-1111-111111111111", "timeout_seconds": 60})
    assert ran.calls[0][3] == {"id": "11111111-1111-1111-1111-111111111111", "timeout": 60, "synchronous": True}
    payload, is_error = platform_server.call_typed(
        "procesio_run_process_and_wait", {"id": "11111111-1111-1111-1111-111111111111", "synchronous": False})
    assert is_error and "no argument synchronous" in payload["error"]["message"]
    assert len(ran.calls) == 1


def test_the_plain_run_does_not_wait(ran):
    platform_server.call_typed("procesio_run_process", {"id": "11111111-1111-1111-1111-111111111111", "payload": {"year": 2026}})
    assert ran.calls[0][3] == {"id": "11111111-1111-1111-1111-111111111111", "payload": {"year": 2026}}


def test_a_list_of_values_reaches_the_bridge_as_a_list(ran):
    """The bridge turns a list into one flag per item for an argument the manifest marks as
    repeatable. The surface must hand the list on as it is: joined or encoded here, the tool
    would read all of it as one value."""
    platform_server.call_typed("procesio_set_form_element_config", {
        "id": "22222222-2222-2222-2222-222222222222", "element": "firstName", "set": ["label=First name", "required=true"]})
    platform_server.call_typed("procesio_get_form_element", {
        "id": "22222222-2222-2222-2222-222222222222", "element": "firstName", "keys": ["label", "required"]})
    assert ran.calls[0] == ("tool", "procesio", "form-set-element-config", {
        "id": "22222222-2222-2222-2222-222222222222", "element": "firstName", "set": ["label=First name", "required=true"]})
    assert ran.calls[1][3] == {"id": "22222222-2222-2222-2222-222222222222", "element": "firstName", "key": ["label", "required"]}


def test_a_list_of_texts_says_which_of_the_two_ways_the_tool_reads_it():
    """A tool reads a list of texts in one of two ways: a flag given once per item, or one flag
    that takes a JSON list. The bridge sends the first only for a flag the manifest marks as
    repeatable, and the second for any other. A declaration that means the second says so
    (`json: true`), so that a list which reaches the tool as one JSON value is a choice
    someone made and not a repeatable flag the manifest forgot to mark."""
    problems = []
    for spec in SPECS:
        action = _action(spec)
        if action is None:
            continue
        manifest = {a.name: a for a in action.args}
        for arg in spec.get("args") or []:
            have = manifest.get(arg["flag"])
            if have is None or arg.get("type") != "array" or arg.get("items", "string") != "string":
                continue
            if arg.get("json") and have.repeatable:
                problems.append(f"{spec['name']}: --{arg['flag']} is repeatable, not one JSON value")
            if not arg.get("json") and not have.repeatable and have.type != "array":
                problems.append(f"{spec['name']}: --{arg['flag']} is not marked repeatable; "
                                f"declare `json: true` if the tool takes a JSON list in one flag")
    assert not problems, problems


def test_a_json_list_of_texts_reaches_the_bridge_as_a_list_too(ran):
    """The bridge encodes it. The surface hands on what it was given, whichever way it is read."""
    platform_server.call_typed("procesio_set_form_query", {
        "id": "22222222-2222-2222-2222-222222222222", "name": "by status", "sql": "select 1", "parameters": ["status", "owner"]})
    assert ran.calls[0][:3] == ("tool", "procesio", "form-set-saved-statement")
    assert ran.calls[0][3] == {"form-id": "22222222-2222-2222-2222-222222222222", "name": "by status", "sql": "select 1",
                               "parameters": ["status", "owner"]}
    assert bridge._repeatable_args("tool", "procesio", "form-set-saved-statement") == frozenset()


def test_a_choice_of_values_is_in_the_schema():
    """The client then refuses a value outside the choice before the call is made."""
    tools = {t["name"]: t for t in platform_server.TYPED_TOOLS}
    direction = tools["procesio_add_process_variable"]["inputSchema"]["properties"]["direction"]
    state = tools["procesio_set_process_active"]["inputSchema"]["properties"]["state"]
    assert direction["enum"] == ["input", "process", "output"]
    assert state["enum"] == ["true", "false"] and state["type"] == "string"


def test_a_tool_that_changes_what_a_process_does_can_carry_its_documentation():
    """The surgical writers refuse a change without the documentation it needs. A named tool
    over one of them that had no `doc` could only ever be refused."""
    missing = []
    for spec in SPECS:
        action = _action(spec)
        if action is None:
            continue
        takes_doc = any(a.name == "doc" for a in action.args)
        offers_doc = any(a["flag"] == "doc" for a in spec.get("args") or [])
        if takes_doc and not offers_doc and not spec["read_only"]:
            missing.append(spec["name"])
    assert not missing, missing


def test_the_guidance_tool_runs_the_agent(ran):
    platform_server.call_typed("procesio_get_guidance", {"topic": "playbook"})
    assert ran.calls == [("agent", "procesio", "guidance", {"topic": "playbook"})]


def test_an_argument_the_tool_does_not_declare_is_an_error_that_lists_the_valid_ones(ran):
    payload, is_error = platform_server.call_typed(
        "procesio_list_processes", {"search": "x", "workspace_id": "w", "profile": "p"})
    assert is_error and ran.calls == []
    assert payload["error"] == {"code": "invalid_argument",
                                "message": "procesio_list_processes has no argument profile, workspace_id"}
    assert [a["name"] for a in payload["valid_args"]] == ["search", "page", "page_size"]
    assert "Nothing ran" in payload["hint"]


def test_a_missing_required_argument_is_refused_before_anything_runs(ran):
    payload, is_error = platform_server.call_typed("procesio_get_instance_status", {"id": "33333333-3333-3333-3333-333333333333"})
    assert is_error and ran.calls == []
    assert payload["error"]["message"] == "procesio_get_instance_status needs process_id"
    assert {"name": "process_id", "required": True} in payload["valid_args"]


@pytest.mark.parametrize("arguments", [None, [], "text"])
def test_arguments_that_are_not_an_object_are_read_as_none_given(ran, arguments):
    payload, is_error = platform_server.call_typed("procesio_list_workspaces", arguments)
    assert not is_error and ran.calls[0][3] == {}


@pytest.mark.parametrize("name, arguments, read_only, dry_run", [
    ("procesio_list_processes", {}, True, False),
    ("procesio_create_process", {"config": {"title": "x"}}, False, False),
    ("procesio_create_process", {"config": {"title": "x"}, "dry_run": True}, False, True),
    ("procesio_create_process", {"config": {"title": "x"}, "dry_run": False}, False, False),
    ("procesio_edit_process_nodes", {"id": "55555555-5555-5555-5555-555555555555", "changes": [{}], "dry_run": True}, False, True),
])
def test_every_answer_says_whether_the_call_reads_only_and_whether_it_was_a_dry_run(
        ran, name, arguments, read_only, dry_run):
    payload, is_error = platform_server.call_typed(name, arguments)
    assert not is_error
    assert payload["read_only"] is read_only and payload["dry_run"] is dry_run
    assert payload["data"] == OK["data"]          # the tool's answer is still all there


def test_the_two_statements_are_the_first_keys_of_every_answer(ran):
    """A caller that keeps only the head of a long answer must still be able to read them."""
    answers = [platform_server.call_typed("procesio_list_processes", {})[0],
               platform_server.call_typed("procesio_list_processes", {"nope": 1})[0]]
    ran.answer = {"ok": True, "data": {"rows": ["x" * 100] * 1000}}
    answers.append(platform_server.call_typed("procesio_list_processes", {})[0])
    ran.answer = {"ok": False, "error": {"code": "invalid_argument", "message": "bad"}}
    answers.append(platform_server.call_typed("procesio_list_processes", {})[0])
    ran.answer = RuntimeError("boom")
    answers.append(platform_server.call_typed("procesio_list_processes", {})[0])
    for answer in answers:
        assert list(answer)[:2] == ["read_only", "dry_run"], list(answer)
        assert json.dumps(answer).startswith('{"read_only": true, "dry_run": false,')


def test_a_failed_call_says_it_too_and_keeps_the_tool_s_error(ran):
    ran.answer = {"ok": False, "data": None, "returncode": 2,
                  "error": {"code": "invalid_argument", "message": "change 1: node not found"}}
    payload, is_error = platform_server.call_typed(
        "procesio_edit_process_nodes", {"id": "55555555-5555-5555-5555-555555555555", "changes": [{}], "dry_run": True})
    assert is_error and payload["read_only"] is False and payload["dry_run"] is True
    assert payload["error"]["message"] == "change 1: node not found"
    assert "does not mean you lack access" in payload["hint"]
    assert "do not look it up" in payload["hint"]


@pytest.mark.parametrize("name, arguments, topic", [
    ("procesio_create_process", {"config": {"name": "x"}}, "process-config"),
    ("procesio_edit_process", {"id": "55555555-5555-5555-5555-555555555555", "config": {"name": "x"}}, "process-config"),
    ("procesio_create_form", {"config": {"title": "x"}}, "form-config"),
    ("procesio_edit_form", {"id": "66666666-6666-6666-6666-666666666666", "config": {"title": "x"}}, "form-config"),
])
def test_a_failed_call_names_the_topic_when_the_shape_is_not_in_the_tool_list(ran, name, arguments, topic):
    """Sending the model back to the tool list for a shape that is not there leaves it to
    guess the next property name."""
    ran.answer = {"ok": False, "data": None, "returncode": 2,
                  "error": {"code": "invalid_argument",
                            "message": "config does not satisfy the schema:\n  - (root): "
                                       "Additional properties are not allowed"}}
    payload, is_error = platform_server.call_typed(name, arguments)
    assert is_error and "does not mean you lack access" in payload["hint"]
    assert f"`config` is the guidance topic {topic}" in payload["hint"]
    assert "procesio_get_guidance" in payload["hint"]
    assert "do not look it up" not in payload["hint"]
    assert "schema is in the tool list" not in payload["hint"]


def test_a_refused_call_and_a_raised_one_say_it_as_well(ran, monkeypatch):
    payload, _ = platform_server.call_typed("procesio_list_processes", {"nope": 1})
    assert payload["read_only"] is True and payload["dry_run"] is False
    ran.answer = RuntimeError("boom")
    payload, is_error = platform_server.call_typed("procesio_list_processes", {})
    assert is_error and payload["error"] == "RuntimeError: boom" and payload["read_only"] is True


@pytest.mark.parametrize("code", sorted(server._FINAL_REFUSAL_CODES))
def test_a_refusal_that_no_retry_can_fix_reaches_the_model_without_a_retry_hint(ran, code):
    ran.answer = {"ok": False, "error": {"code": code, "message": "stop"}}
    payload, is_error = platform_server.call_typed("procesio_list_processes", {})
    assert is_error and "hint" not in payload and payload["error"]["code"] == code


def test_a_result_over_the_cap_is_cut_with_a_hint_that_names_how_to_ask_for_less(ran):
    ran.answer = {"ok": True, "data": {"rows": ["x" * 100] * 1000}}
    payload, is_error = platform_server.call_typed("procesio_list_processes", {})
    assert not is_error and payload["truncated"] is True
    assert payload["max_response_bytes"] == platform_server.MAX_RESPONSE_BYTES == 24000
    assert "search" in payload["hint"] and len(payload["preview"]) <= 2000
    assert payload["read_only"] is True


def test_a_tool_can_declare_its_own_cap(ran):
    ran.answer = {"ok": True, "data": "x" * 60000}
    payload, _ = platform_server.call_typed("procesio_get_guidance", {"topic": "playbook"})
    assert "truncated" not in payload
    payload, _ = platform_server.call_typed("procesio_list_workspaces", {})
    assert payload["truncated"] is True


def test_a_cut_result_keeps_the_link_to_what_the_call_made(ran):
    link = {"kind": "process", "id": "77777777-7777-7777-7777-777777777777", "path": "/admin/process/designer/x"}
    ran.answer = {"ok": True, "data": {"link": link, "rows": ["x" * 100] * 1000}}
    payload, is_error = platform_server.call_typed("procesio_list_processes", {})
    assert not is_error and payload["truncated"] is True and payload["link"] == link
    ran.answer = {"ok": True, "data": {"rows": ["x" * 100] * 1000}}
    payload, _ = platform_server.call_typed("procesio_list_processes", {})
    assert payload["truncated"] is True and "link" not in payload


def test_an_irreversible_target_is_refused_even_if_it_was_declared(ran, monkeypatch):
    monkeypatch.setattr(platform_server.gate, "classify", lambda who, action: {
        "reversible": False, "verb": "delete", "blast_class": "data", "reason": "x"})
    payload, is_error = platform_server.call_typed("procesio_list_processes", {})
    assert is_error and "irreversible" in payload["refused"] and ran.calls == []


def test_a_named_tool_s_target_is_known_for_the_log_and_no_other_name_s_is():
    assert platform_server.target_of("procesio_edit_process_nodes") == ("procesio", "node-edit-batch")
    assert platform_server.target_of("procesio_get_guidance") == ("procesio", "guidance")
    assert platform_server.target_of("run_tool") is None
    assert platform_server.target_of(None) is None


# --- over HTTP ----------------------------------------------------------------------------

@pytest.fixture
def httpd(serving, ran):
    serving("both")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), http_server._make_handler(None))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def _request(httpd, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
    try:
        conn.request(method, path, body=json.dumps(body) if body is not None else None,
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read() or b"null")
    finally:
        conn.close()


def test_the_health_answer_names_the_surface_and_lists_the_tools_being_served(httpd):
    status, body = _request(httpd, "GET", "/health")
    assert status == 200 and body["surface"] == "both"
    assert body["tools"] == [t["name"] for t in platform_server.tools_for("both")]


def test_a_named_tool_is_listed_and_called_over_http(httpd, ran):
    _, listed = _request(httpd, "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert "procesio_edit_process_nodes" in [t["name"] for t in listed["result"]["tools"]]
    _, called = _request(httpd, "POST", "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                 "params": {"name": "procesio_read_process",
                                                            "arguments": {"id": "11111111-1111-1111-1111-111111111111"}}})
    payload = json.loads(called["result"]["content"][0]["text"])
    assert called["result"]["isError"] is False and payload["read_only"] is True
    assert ran.calls == [("tool", "procesio", "flow-digest", {"in": "11111111-1111-1111-1111-111111111111"})]


def test_the_access_line_names_the_action_behind_a_named_tool(serving):
    serving("both")
    asked = http_server._asked_for({"method": "tools/call", "params": {
        "name": "procesio_edit_process_nodes", "arguments": {"id": "11111111-1111-1111-1111-111111111111", "changes": []}}})
    assert asked == ("tools/call", "procesio_edit_process_nodes", "procesio", "node-edit-batch")
    generic = http_server._asked_for({"method": "tools/call", "params": {
        "name": "run_tool", "arguments": {"tool": "procesio", "action": "list-processes"}}})
    assert generic == ("tools/call", "run_tool", "procesio", "list-processes")


def test_a_named_tool_is_other_on_the_access_line_while_it_is_not_served(serving):
    serving("generic")
    asked = http_server._asked_for({"method": "tools/call", "params": {
        "name": "procesio_edit_process_nodes", "arguments": {"id": "11111111-1111-1111-1111-111111111111"}}})
    assert asked == ("tools/call", "other")


def test_the_metric_label_for_the_mcp_tool_is_the_served_list(serving):
    serving("generic")
    assert http_server._mcp_tool_names() == {t["name"] for t in server.TOOLS}
    serving("both")
    names = http_server._mcp_tool_names()
    assert "procesio_edit_process_nodes" in names and "run_tool" in names
    assert len(names) == len(platform_server.TYPED_TOOLS) + len(server.TOOLS)


def test_a_named_call_is_counted_under_its_own_name(serving, ran, monkeypatch):
    serving("both")
    monkeypatch.setattr(bridge, "_METRIC_NAMES", {})
    metrics.reset()
    metrics.enable()
    try:
        with metrics.mcp_request({"method": "tools/call",
                                  "params": {"name": "procesio_read_process"}},
                                 http_server._mcp_tool_names()) as seen:
            seen.response = {"result": {"isError": False}}
        text = metrics.render()
    finally:
        metrics.enable(False)
        metrics.reset()
    assert 'mcp_tool="procesio_read_process"' in text
