"""form-replica: a form's own DTO drawn locally and its real chains run against a mock server.

Python parts (the model, mocks, plan, inventory, the server's answers) run everywhere. The engine
runs in headless Chromium (the tool's declared playwright-chromium prerequisite); without it those
tests skip, naming the install. The fixture is the shape of a login-gated stepper form: a
FORM_LOAD login check (a process), an agent-only section behind it, a validator script on an
input, a step-flow MAP that unlocks the next step, and a second script that can collide with the
validator over one shared run-once guard.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from argparse import Namespace

import pytest

from tools.procesio.errors import UsageError
from tools.procesio.flowmodel import replica as R
from tools.procesio.handlers import form_replica as H

FIELDS = "11223344-5566-7788-99aa-aabbccddeeff"
FORM = "f0000000-0000-4000-8000-000000000001"
ROOT = "d0000000-0000-4000-8000-000000000001"
CHECK = "c0000000-0000-4000-8000-00000000c4ec"          # the login check process
SAVE = "c0000000-0000-4000-8000-0000000005ae"
V_AGENT, V_EMAIL, V_REF = "a0000000-0000-4000-8000-0000000000a1", "a0000000-0000-4000-8000-0000000000a2", "a0000000-0000-4000-8000-0000000000a3"

_n = [0]


def _cid():
    _n[0] += 1
    return f"cf{_n[0]:06d}-0000-4000-8000-000000000000"


def el(eid, typ, parent=None, **configs):
    cfgs = [{"id": _cid(), "key": k, "value": v} for k, v in configs.items()]
    return {"id": eid, "type": typ, "parentId": parent, "configs": cfgs}


def path(element, key="value"):
    c = next(c for c in element["configs"] if c["key"] == key)
    return f"{ROOT}.{FIELDS}.{element['id']}.{c['id']}"


def chain(*events):
    return {"debounce": 0, "events": list(events)}


def js(code, conditions=None):
    e = {"id": _cid(), "type": "INPUT", "action": "RUN_JAVASCRIPT", "config": {"code": code}}
    if conditions:
        e["config"]["conditions"] = conditions
    return e


def mapping(rows, conditions=None):
    e = {"id": _cid(), "type": "INPUT", "action": "MAP_FORM_DATA",
         "config": {"mapping": [{"id": i, "left": l, "right": r} for i, (l, r) in enumerate(rows)]}}
    if conditions:
        e["config"]["conditions"] = conditions
    return e


def cond(left, op, right=None, logic=0, value=None):
    return {"id": 0, "leftOperator": {"value": left} if left else None, "operator": op,
            "rightOperator": {"value": right} if right is not None else None, "logicOperator": logic,
            "value": value}


def run_process(pid, inputs=(), outputs=(), sync=True, conditions=None):
    e = {"id": _cid(), "type": "CLICK", "action": "RUN_PROCESS",
         "config": {"processId": pid, "syncRun": sync,
                    "inputMap": [{"id": i, "left": {"value": v}, "right": {"value": f}} for i, (v, f) in enumerate(inputs)],
                    "outputMap": [{"id": i, "left": {"value": v}, "right": {"value": f}} for i, (v, f) in enumerate(outputs)],
                    "conditions": conditions or []}}
    return e


# The run-once guard both scripts use: the validator returns early when the guard is set, and a
# FORM_LOAD helper sets the same guard, so with `collide=True` the validator can never run.
VALIDATOR = r"""
var G = '__onceVALIDATE';
if (!window.parent[G]) {
  var f = ProcesioForm.data.fields;              // keyed by the element name, lower case
  var ok = /^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(String(f.email.value || ''));
  f.emailok.value = ok ? 'yes' : '';
}
""".strip()
HELPER = "var G = '__onceHELPER'; if (!window.parent[G]) { window.parent[G] = 1; }"


def fixture(collide=False):
    _n[0] = 0
    stepper = el("e0000000-0000-4000-8000-0000000000s1", "stepper", name="wizard")
    s1 = el("e0000000-0000-4000-8000-0000000000p1", "step", stepper["id"], name="details", label="Details")
    s2 = el("e0000000-0000-4000-8000-0000000000p2", "step", stepper["id"], name="confirm", label="Confirm", visible=False)
    email = el("e0000000-0000-4000-8000-0000000000em", "input", s1["id"], name="email", label="Email", required=True, value="")
    ok = el("e0000000-0000-4000-8000-0000000000ok", "input", s1["id"], name="emailOk", label="ok", visible=False, value="")
    plan = el("e0000000-0000-4000-8000-0000000000pl", "radiobox", s1["id"], name="plan", label="Plan", value="",
              options=[{"name": "Basic", "value": "basic"}, {"name": "Pro", "value": "pro"}])
    ref = el("e0000000-0000-4000-8000-0000000000rf", "input", s2["id"], name="reference", label="Reference", value="")
    agent = el("e0000000-0000-4000-8000-0000000000ag", "checkbox", None, name="isAgent", label="agent", visible=False, value=False)
    staff = el("e0000000-0000-4000-8000-0000000000st", "section", None, name="staffOnly", visible=False)
    note = el("e0000000-0000-4000-8000-0000000000nt", "paragraph", staff["id"], name="staffNote", label="Staff tools")
    save = el("e0000000-0000-4000-8000-0000000000sv", "button", None, name="save", label="Save")
    validator = VALIDATOR.replace("__onceVALIDATE", "__onceHELPER" if collide else "__onceVALIDATE")
    email["configs"].append({"id": _cid(), "key": "onInputEvents", "value": chain(
        js(validator),
        mapping([(path(s2, "visible"), "true")], [cond(path(ok), "EQUALS", "yes")]))})
    save["configs"].append({"id": _cid(), "key": "onClickEvents", "value": chain(
        run_process(SAVE, inputs=[(V_EMAIL, path(email))], outputs=[(V_REF, path(ref))],
                    conditions=[cond(path(agent), "IS_TRUE")]))})
    for e in (s2,):
        next(c for c in e["configs"] if c["key"] == "visible")["value"] = False
    s2_visible = next(c for c in s2["configs"] if c["key"] == "visible")
    s2_visible["value"] = False
    events = [{"id": _cid(), "type": "FORM_LOAD", "action": "RUN_JAVASCRIPT", "config": {"code": HELPER}},
              {"id": _cid(), "type": "FORM_LOAD", "action": "RUN_PROCESS",
               "config": {"processId": CHECK, "syncRun": True, "inputMap": [],
                          "outputMap": [{"id": 0, "left": {"value": V_AGENT}, "right": {"value": path(agent)}}],
                          "conditions": []}},
              {"id": _cid(), "type": "FORM_LOAD", "action": "MAP_FORM_DATA",
               "config": {"mapping": [{"id": 0, "left": path(staff, "visible"), "right": "true"}],
                          "conditions": [cond(path(agent), "IS_TRUE")]}}]
    elements = [stepper, s1, s2, email, ok, plan, ref, agent, staff, note, save]
    form = {"id": FORM, "name": "Signup", "data": {"dataModel": {"id": ROOT}, "elements": elements,
                                                   "events": events, "variables": []}}
    processes = {CHECK: {"id": CHECK, "title": "Login check",
                         "variables": [{"id": V_AGENT, "name": "isAgent", "type": 30}]},
                 SAVE: {"id": SAVE, "title": "Save signup",
                        "variables": [{"id": V_EMAIL, "name": "email", "type": 10},
                                      {"id": V_REF, "name": "reference", "type": 30}]}}
    return form, processes


AGENT_MOCKS = {"Login check": {"isAgent": True}, "Save signup": {"reference": "REF-1"}}


# -- the model ---------------------------------------------------------------------------------

def test_the_model_lists_processes_and_what_is_mocked():
    form, procs = fixture()
    model = R.build(form, procs, {"Login check": {"isAgent": True}})
    s = model["summary"]
    assert s["elements"] == 11 and s["processes"] == 2
    assert [p["title"] for p in s["mocked"]] == ["Login check"]
    assert [p["title"] for p in s["unmocked"]] == ["Save signup"]
    check = model["server"]["processes"][CHECK]
    assert check["values"] == {V_AGENT: {"name": "isAgent", "value": True, "type": 30}}


def test_the_inventory_lists_every_chain_in_order():
    form, procs = fixture()
    inv = R.inventory(R.build(form, procs, AGENT_MOCKS))
    load = next(c for c in inv if c["owner"] == "(form)")
    assert [e["action"] for e in load["events"]] == ["RUN_JAVASCRIPT", "RUN_PROCESS", "MAP_FORM_DATA"]
    assert load["events"][1]["process"] == "Login check" and load["events"][2]["conditions"] == 1
    email = next(c for c in inv if c["owner"] == "email")
    assert email["trigger"] == "Input"


def test_a_plan_sets_config_values_first_and_refuses_unknown_names():
    form, procs = fixture()
    model = R.build(form, procs, {}, plan={"email": {"value": "a@example.com"}})
    email = next(e for e in model["engine"]["elements"] if e["id"].endswith("0em"))
    assert next(c for c in email["configs"] if c["key"] == "value")["value"] == "a@example.com"
    assert form["data"]["elements"][3]["configs"][3]["value"] == ""     # the input form is not changed
    with pytest.raises(ValueError):
        R.build(form, procs, {}, plan={"nope": {"value": 1}})


def test_the_server_answers_a_failed_run_with_status_40_and_a_delayed_one_later():
    form, procs = fixture()
    model = R.build(form, procs, {**AGENT_MOCKS, "scenario": {"Login check": "fail", "Save signup": "delay:300"}})
    state = H.ReplicaState(model)
    assert state.answer(CHECK, "i1")["status"] == 40
    state.instances["i2"] = {"launched": time.time()}
    assert state.answer(SAVE, "i2")["status"] == 20
    time.sleep(0.35)
    assert state.answer(SAVE, "i2") == {"status": 50, "variables": [
        {"id": V_REF, "name": "reference", "type": 30, "defaultValue": "REF-1"}]}
    pub = state.publish(SAVE, [{"id": V_EMAIL, "value": "a"}])
    assert pub["id"] in state.instances and {v["name"] for v in pub["variables"]} == {"email", "reference"}
    sync = state.launch_sync(SAVE, pub["id"])
    assert sync["variable"] == {"reference": "REF-1"} and sync["status"] == 50 and sync["error"] == []


def test_a_mistyped_scenario_is_refused_when_the_model_is_built():
    form, procs = fixture()
    with pytest.raises(ValueError):
        R.build(form, procs, {"scenario": {"Login check": "delay:1s"}})


def _args(tmp_path, **kw):
    form, procs = fixture()
    (tmp_path / "form.json").write_text(json.dumps(form), encoding="utf-8")
    (tmp_path / "procs").mkdir()
    for pid, flow in procs.items():
        (tmp_path / "procs" / f"{pid}.json").write_text(json.dumps({"flow": {**flow, "actions": []}}), encoding="utf-8")
    (tmp_path / "mocks.json").write_text(json.dumps(AGENT_MOCKS), encoding="utf-8")
    base = dict(in_path=str(tmp_path / "form.json"), procs=str(tmp_path / "procs"),
                mocks=str(tmp_path / "mocks.json"), code_css=None, code_js=None, plan=None, port=0,
                offline=True, dry_run=True, profile=None, workspace_id=None, environment=None)
    base.update(kw)
    return Namespace(**base)


def test_dry_run_prints_the_inventory_without_serving(tmp_path):
    out = H.form_replica(_args(tmp_path))
    assert out["url"] is None and out["processes"] == 2 and out["unmocked"] == []
    assert any(c["owner"] == "save" for c in out["chains"])


def test_a_sibling_code_file_and_overrides_are_picked_up(tmp_path):
    args = _args(tmp_path)
    (tmp_path / "form.code.json").write_text(json.dumps({"css": ".x{}", "javascript": "var a=1;"}), encoding="utf-8")
    (tmp_path / "built.js").write_text("var built=1;", encoding="utf-8")
    inputs = H.load_inputs(Namespace(**{**vars(args), "code_js": str(tmp_path / "built.js")}))
    assert inputs["code"] == {"css": ".x{}", "js": "var built=1;"}


def test_offline_with_a_live_form_id_is_a_usage_error(tmp_path):
    with pytest.raises(UsageError):
        H.load_inputs(_args(tmp_path, in_path=FORM))


def test_the_action_is_registered_and_in_the_manifest():
    from pathlib import Path
    from tools._lib.manifest import load_tool
    from tools.procesio import main
    assert "form-replica" in main.collect_actions()
    manifest = load_tool(Path(main.__file__).resolve().parent / "tool.yaml")
    spec = manifest.get_action("form-replica")
    assert {a.name for a in spec.args} >= {"in", "procs", "mocks", "code-css", "code-js", "plan", "port", "dry-run"}


# -- the engine, in a real browser ----------------------------------------------------------------

@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed (uv sync)")
    pw = sync_playwright().start()
    try:
        b = pw.chromium.launch()
    except Exception as e:  # noqa: BLE001
        pw.stop()
        pytest.skip(f"no Playwright Chromium on this box (uv run playwright install chromium): {e}")
    yield b
    b.close()
    pw.stop()


@pytest.fixture
def replica(browser):
    servers, contexts = [], []

    def _open(collide=False, mocks=AGENT_MOCKS, **build):
        form, procs = fixture(collide=collide)
        server, state = H.start(R.build(form, procs, mocks, **build), 0)
        servers.append(server)
        ctx = browser.new_context()
        contexts.append(ctx)
        page = ctx.new_page()
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
        page.wait_for_function("() => window.__replica && window.__replica.ready", timeout=10000)
        page.state = state
        return page

    yield _open
    for c in contexts:
        c.close()
    for s in servers:
        s.shutdown()
        s.server_close()


def _value(page, ref):
    return page.evaluate("r => __replica.value(r)", ref)


def _type(page, text):
    page.fill('[data-element-id="e0000000-0000-4000-8000-0000000000em"] input', text)
    page.wait_for_timeout(650)                                   # the 500 ms debounce, then the chain
    page.evaluate("() => __replica.settle()")


def test_the_login_check_opens_the_staff_section_for_an_agent(replica):
    page = replica()
    assert _value(page, "isAgent") is True
    assert page.locator('[data-element-id="e0000000-0000-4000-8000-0000000000st"]').count() == 1
    paths = [r["path"] for r in page.state.requests]
    assert any(p.endswith(f"/{CHECK}/publish") for p in paths) and any("/launch" in p for p in paths)


def test_a_failed_login_check_gives_the_form_nothing(replica):
    page = replica(mocks={**AGENT_MOCKS, "scenario": {"Login check": "fail"}})
    assert any(r["path"].endswith(f"/{CHECK}/publish") for r in page.state.requests)
    assert any("/launch" in r["path"] for r in page.state.requests)
    assert _value(page, "isAgent") is False
    assert page.locator('[data-element-id="e0000000-0000-4000-8000-0000000000st"]').count() == 0


def test_a_valid_email_unlocks_the_next_step_and_next_advances(replica):
    page = replica()
    assert page.locator(".form-builder--stepper--buttons--next").count() == 0      # no later visible step yet
    _type(page, "ana@example.com")
    assert _value(page, "emailOk") == "yes"
    page.click(".form-builder--stepper--buttons--next button")
    page.evaluate("() => __replica.settle()")
    assert page.get_attribute(".form-builder--stepper--nav--item[active=true]", "data-element-id").endswith("0p2")
    assert page.locator('.form-builder--stepper--container [data-element-id="e0000000-0000-4000-8000-0000000000rf"]').count() == 1


def test_the_seeded_guard_collision_keeps_the_step_locked(replica):
    page = replica(collide=True)
    _type(page, "ana@example.com")
    assert _value(page, "emailOk") == ""                   # the validator returned early, every time
    assert page.locator(".form-builder--stepper--buttons--next").count() == 0


def test_the_model_gets_a_typed_value_only_after_the_debounce(replica):
    page = replica()
    page.fill('[data-element-id="e0000000-0000-4000-8000-0000000000em"] input', "x@example.org")
    assert _value(page, "email") == ""
    page.wait_for_timeout(650)
    assert _value(page, "email") == "x@example.org"


def test_next_checks_no_required_field_as_the_live_stepper_does(replica):
    page = replica()
    page.evaluate(f"() => __replica.run([{{action: 'MAP_FORM_DATA', config: {{mapping: [{{left: '{path_of('p2', 'visible')}', right: 'true'}}]}}}}])")
    page.evaluate("() => __replica.settle()")
    assert _value(page, "email") == ""                              # required and empty
    page.click(".form-builder--stepper--buttons--next button")
    page.evaluate("() => __replica.settle()")
    assert page.get_attribute(".form-builder--stepper--nav--item[active=true]", "data-element-id").endswith("0p2")


def path_of(which, key="value"):
    form, _ = fixture()
    els = {e["id"][-2:]: e for e in form["data"]["elements"]}
    return path(els[which], key)


def test_a_radio_reads_as_the_live_one_does(replica):
    page = replica()
    radios = page.locator('[data-element-id="e0000000-0000-4000-8000-0000000000pl"] input[type=radio]')
    assert radios.first.get_attribute("modelvalue") == "basic"
    assert radios.first.get_attribute("value") is None
    assert page.evaluate("() => document.querySelector('[data-element-id=\"e0000000-0000-4000-8000-0000000000pl\"] input').value") == "on"
    radios.nth(1).check()
    page.evaluate("() => __replica.settle()")
    assert _value(page, "plan") == "pro"
    model = page.evaluate("() => document.querySelector('[data-element-id=\"e0000000-0000-4000-8000-0000000000pl\"] .form-builder--radiobox')._vnode.component.props.modelValue")
    assert model == "pro"


def test_a_click_process_runs_only_when_its_condition_holds_and_maps_its_output(replica):
    page = replica()
    page.click('[data-element-id="e0000000-0000-4000-8000-0000000000sv"] button')
    page.evaluate("() => __replica.settle()")
    assert _value(page, "reference") == "REF-1"
    publish = [r for r in page.state.requests if r["path"].endswith(f"/{SAVE}/publish")]
    assert publish and publish[0]["body"] == [{"id": V_EMAIL, "value": ""}]   # [{id, value}], as the runtime sends


def test_a_click_process_whose_condition_fails_is_skipped(replica):
    page = replica(mocks={"Login check": {"isAgent": False}, "Save signup": {"reference": "REF-1"}})
    page.click('[data-element-id="e0000000-0000-4000-8000-0000000000sv"] button')
    page.evaluate("() => __replica.settle()")
    assert not [r for r in page.state.requests if r["path"].endswith(f"/{SAVE}/publish")]
    assert any(x["kind"] == "skip" for x in page.evaluate("() => __replica.log"))


def test_a_running_chain_locks_controls_in_place_but_not_the_stepper_buttons(replica):
    page = replica(mocks={**AGENT_MOCKS, "scenario": {"Save signup": "delay:600"}})
    page.evaluate("() => { const s = document.createElement('div'); s.className = 'kit-mark'; document.querySelector('[data-element-id=\"e0000000-0000-4000-8000-0000000000em\"] .pds-c-input-group').appendChild(s); }")
    page.click('[data-element-id="e0000000-0000-4000-8000-0000000000sv"] button')
    page.wait_for_timeout(200)
    assert page.evaluate("() => document.querySelector('[data-element-id=\"e0000000-0000-4000-8000-0000000000em\"] input').disabled") is True
    page.evaluate("() => __replica.settle()")
    assert page.evaluate("() => document.querySelector('[data-element-id=\"e0000000-0000-4000-8000-0000000000em\"] input').disabled") is False
    # the process wrote a value elsewhere: the DOM was patched, so a node a script added survives
    assert page.locator(".kit-mark").count() == 1


def test_conditions_follow_the_runtime(replica):
    page = replica()
    agent = path_of("ag")
    ok = path_of("ok")
    cases = page.evaluate("""([agent, ok]) => {
      const c = (l, op, r, logic, value) => ({leftOperator: l ? {value: l} : null, operator: op,
        rightOperator: r == null ? null : {value: r}, logicOperator: logic || 0, value: value || null});
      const met = x => __replica.conditionsMet(x);
      return [
        met([c(agent, 'IS_TRUE')]),                                   // true
        met([c(agent, 'IS_FALSE', null, 2), c(ok, 'IS_EMPTY')]),      // false OR true -> true
        met([c(agent, 'IS_FALSE', null, 1), c(ok, 'IS_EMPTY')]),      // false AND true -> false
        met([c(null, null), c(agent, 'IS_TRUE')]),                    // an unconfigured condition is skipped
        met([{value: [c(agent, 'IS_FALSE'), c(ok, 'IS_EMPTY')], logicOperator: 2}, c(agent, 'IS_FALSE')]),  // nested group
        met([c('some text', 'IS_TRUE')]),                             // any non-empty text is true
        met([c(agent, 'EQUALS', 'true')]),                            // a Boolean left casts "true"
        met([c('10', 'GREATER_THAN', '9')]),                          // text compares as text: false
        met([c('2026-11-30', 'GREATER_THAN', '2026-01-01')]),         // ISO dates as text: true
      ]; }""", [agent, ok])
    assert cases == [True, True, False, True, False, True, True, False, True]


def test_paths_resolve_by_element_and_config_even_when_config_ids_repeat(replica):
    page = replica()
    # give two elements the same value-config id, then write through one path
    done = page.evaluate("""([fields, root]) => {
      const m = __replica.model();
      const a = m.elements.find(e => e.id.endsWith('0em')), b = m.elements.find(e => e.id.endsWith('0rf'));
      const ca = a.configs.find(c => c.key === 'value'), cb = b.configs.find(c => c.key === 'value');
      cb.id = ca.id;
      return __replica.run([{action: 'MAP_FORM_DATA', config: {mapping: [
        {left: root + '.' + fields + '.' + b.id + '.' + cb.id, right: 'only-b'}]}}])
        .then(() => [__replica.value('email'), __replica.value('reference')]); }""", [FIELDS, ROOT])
    assert done == ["", "only-b"]


def test_removing_a_file_empties_the_value_and_runs_the_input_chain(browser, tmp_path):
    _n[0] = 0
    up = el("e0000000-0000-4000-8000-0000000000up", "file-upload", None, name="doc", label="Document", value=None)
    seen = el("e0000000-0000-4000-8000-0000000000sn", "input", None, name="seen", value="")
    up["configs"].append({"id": _cid(), "key": "onInputEvents",
                          "value": chain(mapping([(path(seen), "changed")]))})
    form = {"id": FORM, "name": "Upload", "data": {"dataModel": {"id": ROOT}, "elements": [up, seen], "events": []}}
    server, _ = H.start(R.build(form, {}, {}), 0)
    try:
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
        page.wait_for_function("() => window.__replica && window.__replica.ready")
        f = tmp_path / "a.pdf"
        f.write_bytes(b"%PDF-1.4")
        page.set_input_files("input.replica-file", str(f))
        page.evaluate("() => __replica.settle()")
        assert page.locator(".pds-c-modal--dialog--content--action--first").inner_text() == "a.pdf"
        page.evaluate("() => __replica.run([{action: 'MAP_FORM_DATA', config: {mapping: [{left: '" + path(seen) + "', right: ''}]}}])")
        page.click('[aria-label="Delete file"]')
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('doc')") is None
        assert page.evaluate("() => __replica.value('seen')") == "changed"
        ctx.close()
    finally:
        server.shutdown()
        server.server_close()


def test_nothing_leaves_for_the_platform_even_when_the_form_code_tries(replica):
    page = replica(code={"css": "@import url('https://example.org/x.css'); .x{background:url(https://example.org/b.png)}",
                         "js": "fetch('https://example.org/y').catch(() => {}); new Image().src = 'https://example.org/z.png';"})
    local = ("http://127.0.0.1:", "data:", "blob:", "about:")
    outside, failed, answered = [], {}, []
    page.on("request", lambda r: outside.append(r.url) if not r.url.startswith(local) else None)
    page.on("requestfailed", lambda r: failed.__setitem__(r.url, r.failure))
    page.on("response", lambda r: answered.append(r.url) if not r.url.startswith(local) else None)
    page.reload()
    page.wait_for_function("() => window.__replica && window.__replica.ready", timeout=10000)
    _type(page, "ana@example.com")
    page.click('[data-element-id="e0000000-0000-4000-8000-0000000000sv"] button')
    page.evaluate("() => __replica.settle()")
    # the browser reports each attempt, and the page's CSP refuses it before it reaches the network
    assert outside and answered == []
    assert all(failed.get(u) == "csp" for u in outside), failed


def test_a_dynamic_table_is_nested_as_live(browser):
    _n[0] = 0
    table = el("e0000000-0000-4000-8000-0000000000tb", "table", None, name="orders",
               columns=[{"key": "name", "label": "Name"}, {"key": "qty", "label": "Qty"}])
    row = el("e0000000-0000-4000-8000-0000000000rw", "dynamic-table-row", table["id"], name="orderRow",
             sourceValue=[{"name": "Apples", "qty": 2}, {"name": "Pears", "qty": 5}])
    button = el("e0000000-0000-4000-8000-0000000000bt", "button", row["id"], name="pick", label="Pick", columnKey="")
    form = {"id": FORM, "name": "Orders", "data": {"dataModel": {"id": ROOT}, "elements": [table, row, button], "events": []}}
    server, _ = H.start(R.build(form, {}, {}), 0)
    try:
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
        page.wait_for_function("() => window.__replica && window.__replica.ready")
        shape = page.evaluate("""() => {
          const items = [...document.querySelectorAll('.form-builder--table-dynamic-row--container--item[data-row-index]')];
          const chain = items.map(i => !!i.querySelector(':scope > td.form-builder--table-static-row > tr.form-builder--table-static-row--container > tr.pds-c-table--row > td.pds-c-table--cell'));
          const text = [...document.querySelectorAll('.form-builder--table-cell > div > .form-builder--table-cell--container--text')].map(t => t.textContent);
          const heads = [...document.querySelectorAll('.form-builder--table th')].map(t => t.id);
          const helpers = document.querySelectorAll('tr.pds-c-table--row--before, tr.pds-c-table--row--after').length;
          const buttons = [...document.querySelectorAll('[data-element-id="e0000000-0000-4000-8000-0000000000bt"]')].length;
          const outerTbody = document.querySelector('.form-builder--table > .pds-c-table--container > table.pds-c-table > tbody');
          return { items: items.length, chain, text, heads, helpers, buttons,
                   rowInTbody: !!outerTbody.querySelector(':scope > div.form-builder--element[data-element-id="e0000000-0000-4000-8000-0000000000rw"]') }; }""")
        assert shape["items"] == 2 and shape["chain"] == [True, True]
        assert shape["text"] == ["Apples", "2", "Pears", "5"]
        # the table's header and the row's hidden one; an unnamed trailing column is still drawn
        assert shape["heads"] == ["thname", "thqty", "th", "thname", "thqty", "th"]
        assert shape["helpers"] == 6 and shape["buttons"] == 2 and shape["rowInTbody"] is True
        ctx.close()
    finally:
        server.shutdown()
        server.server_close()



# -- what the live runtime does, read in its source (the review of the first version) ------------

def _mini(browser, elements, events=(), mocks=None, procs=None, **build):
    _n[0] = 0
    form = {"id": FORM, "name": "Mini", "data": {"dataModel": {"id": ROOT}, "elements": elements,
                                                 "events": list(events), "variables": build.pop("variables", [])}}
    server, state = H.start(R.build(form, procs or {}, mocks or {}, **build), 0)
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
    page.wait_for_function("() => window.__replica && window.__replica.ready", timeout=15000)
    page.state, page.server, page.ctx = state, server, ctx
    return page


def _close(page):
    page.ctx.close()
    page.server.shutdown()
    page.server.server_close()


def test_event_payloads_are_the_raw_value_for_input_null_for_a_click(browser):
    _n[0] = 0
    box = el("e0000000-0000-4000-8000-00000000000a", "input", None, name="box", value="")
    seen = el("e0000000-0000-4000-8000-00000000000b", "input", None, name="seen", value="")
    btn = el("e0000000-0000-4000-8000-00000000000c", "button", None, name="go", label="Go")
    box["configs"].append({"id": _cid(), "key": "onInputEvents", "value": chain(
        js("ProcesioForm.data.fields.seen.value = 'input:' + JSON.stringify($event);"))})
    btn["configs"].append({"id": _cid(), "key": "onClickEvents", "value": chain(
        js("ProcesioForm.data.fields.seen.value = 'click:' + JSON.stringify($event);"))})
    page = _mini(browser, [box, seen, btn])
    try:
        page.fill('[data-element-id="e0000000-0000-4000-8000-00000000000a"] input', "abc")
        page.wait_for_timeout(650)
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('seen')") == 'input:"abc"'
        page.click('[data-element-id="e0000000-0000-4000-8000-00000000000c"] button')
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('seen')") == "click:null"
    finally:
        _close(page)


def test_a_trigger_waits_its_own_debounce(browser):
    _n[0] = 0
    btn = el("e0000000-0000-4000-8000-00000000000c", "button", None, name="go", label="Go")
    seen = el("e0000000-0000-4000-8000-00000000000b", "input", None, name="seen", value="")
    btn["configs"].append({"id": _cid(), "key": "onClickEvents", "value": {"debounce": 400, "events": [
        mapping([(path(seen), "fired")])]}})
    page = _mini(browser, [btn, seen])
    try:
        page.click('[data-element-id="e0000000-0000-4000-8000-00000000000c"] button')
        page.wait_for_timeout(150)
        assert page.evaluate("() => __replica.value('seen')") == ""
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('seen')") == "fired"
    finally:
        _close(page)


def _stepper_form(on_next=None, second_child_visible=True):
    _n[0] = 0
    st = el("e0000000-0000-4000-8000-0000000000s1", "stepper", None, name="wiz", activeStepIndex=0)
    # a real stepper carries its functions as exposed configs of type "function" (the golden)
    st["configs"] += [{"id": _cid(), "key": k, "label": k, "type": "function", "exposed": True, "value": ""}
                      for k in ("goToPreviousStep", "goToNextStep")]
    a = el("e0000000-0000-4000-8000-0000000000a1", "step", st["id"], name="one", label="One")
    b = el("e0000000-0000-4000-8000-0000000000b1", "step", st["id"], name="two", label="Two")
    c = el("e0000000-0000-4000-8000-0000000000c1", "step", st["id"], name="three", label="Three")
    a1 = el("e0000000-0000-4000-8000-0000000000a2", "input", a["id"], name="first", value="")
    b1 = el("e0000000-0000-4000-8000-0000000000b2", "input", b["id"], name="second", value="",
            visible=second_child_visible)
    c1 = el("e0000000-0000-4000-8000-0000000000c2", "input", c["id"], name="third", value="")
    seen = el("e0000000-0000-4000-8000-0000000000sn", "input", None, name="seen", value="")
    if on_next:
        st["configs"].append({"id": _cid(), "key": "onNextStepEvents", "value": chain(js(on_next))})
    return [st, a, b, c, a1, b1, c1, seen]


def test_a_step_whose_children_are_all_hidden_is_not_a_step(browser):
    page = _mini(browser, _stepper_form(second_child_visible=False))
    try:
        assert page.evaluate("() => [...document.querySelectorAll('.form-builder--stepper--nav--item')].map(i => i.textContent)") == ["1One", "2Three"]
    finally:
        _close(page)


def test_next_moves_first_then_its_trigger_sees_the_new_step(browser):
    page = _mini(browser, _stepper_form(on_next=(
        "ProcesioForm.data.fields.seen.value = $event + ':' + "
        "window.parent.document.querySelector('.form-builder--stepper--nav--item[active=true]').textContent;")))
    try:
        page.click(".form-builder--stepper--buttons--next button")
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('seen')") == "1:2Two"
    finally:
        _close(page)


def test_go_to_next_step_moves_at_once_from_a_script(browser):
    elements = _stepper_form()
    btn = el("e0000000-0000-4000-8000-0000000000bt", "button", None, name="skip", label="Skip")
    btn["configs"].append({"id": _cid(), "key": "onClickEvents", "value": chain(
        js("ProcesioForm.data.fields.wiz.goToNextStep(); ProcesioForm.data.fields.wiz.goToNextStep();"))})
    page = _mini(browser, elements + [btn])
    try:
        page.click('[data-element-id="e0000000-0000-4000-8000-0000000000bt"] button')
        page.evaluate("() => __replica.settle()")
        assert page.get_attribute(".form-builder--stepper--nav--item[active=true]", "data-element-id").endswith("0c1")
    finally:
        _close(page)


def test_an_event_that_throws_ends_its_chain(browser):
    _n[0] = 0
    btn = el("e0000000-0000-4000-8000-00000000000c", "button", None, name="go", label="Go")
    seen = el("e0000000-0000-4000-8000-00000000000b", "input", None, name="seen", value="")
    btn["configs"].append({"id": _cid(), "key": "onClickEvents", "value": chain(
        mapping([(path(seen), "x")], [cond("abc", "REGEX", "(")]),
        mapping([(path(seen), "after")]))})
    page = _mini(browser, [btn, seen])
    try:
        page.click('[data-element-id="e0000000-0000-4000-8000-00000000000c"] button')
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('seen')") == ""
        assert any(x["kind"] == "chain-failed" for x in page.evaluate("() => __replica.log"))
    finally:
        _close(page)


def test_a_map_casts_no_to_false_for_a_boolean_config(browser):
    _n[0] = 0
    box = el("e0000000-0000-4000-8000-00000000000a", "input", None, name="box", value="", visible=True)
    btn = el("e0000000-0000-4000-8000-00000000000c", "button", None, name="go", label="Go")
    btn["configs"].append({"id": _cid(), "key": "onClickEvents", "value": chain(mapping([(path(box, "visible"), "no")]))})
    page = _mini(browser, [box, btn])
    try:
        page.click('[data-element-id="e0000000-0000-4000-8000-00000000000c"] button')
        page.evaluate("() => __replica.settle()")
        assert page.locator('[data-element-id="e0000000-0000-4000-8000-00000000000a"]').count() == 0
    finally:
        _close(page)


def test_outputs_map_only_from_a_finished_run_and_only_output_variables(browser):
    _n[0] = 0
    out = el("e0000000-0000-4000-8000-00000000000b", "input", None, name="out", value="")
    side_in = el("e0000000-0000-4000-8000-00000000000d", "input", None, name="side", value="")
    btn = el("e0000000-0000-4000-8000-00000000000c", "button", None, name="go", label="Go")
    btn["configs"].append({"id": _cid(), "key": "onClickEvents", "value": chain(
        run_process(SAVE, outputs=[(V_REF, path(out)), (V_EMAIL, path(side_in))], sync=False))})
    procs = {SAVE: {"id": SAVE, "title": "Save signup", "variables": [
        {"id": V_EMAIL, "name": "email", "type": 10}, {"id": V_REF, "name": "reference", "type": 30}]}}
    mocks = {"Save signup": {"reference": "REF-9", "email": "never-mapped"}}
    page = _mini(browser, [out, side_in, btn], mocks=mocks, procs=procs)
    try:
        page.click('[data-element-id="e0000000-0000-4000-8000-00000000000c"] button')
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => [__replica.value('out'), __replica.value('side')]") == ["REF-9", ""]
    finally:
        _close(page)
    page = _mini(browser, [out, side_in, btn], mocks={**mocks, "scenario": {"Save signup": "status:6"}}, procs=procs)
    try:
        page.click('[data-element-id="e0000000-0000-4000-8000-00000000000c"] button')
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('out')") == ""                  # not finished: nothing
    finally:
        _close(page)


def test_a_login_gate_reads_the_instance_and_deserialze_takes_variables_only(browser):
    _n[0] = 0
    seen = el("e0000000-0000-4000-8000-00000000000b", "input", None, name="seen", value="")
    var = {"id": "b0000000-0000-4000-8000-0000000000v1", "name": "role", "defaultValue": "agent"}
    code = ("var r = deserialze(role);\n"
            "ProcesioForm.data.fields.seen.value = ProcesioForm.data.instance.currentUser.email + '|' + r;")
    page = _mini(browser, [seen], events=[{"id": _cid(), "type": "FORM_LOAD", "action": "RUN_JAVASCRIPT",
                                           "config": {"code": code}}],
                 mocks={"instance": {"currentUser": {"id": "u1", "name": "Ana", "email": "ana@example.com"}}},
                 variables=[var])
    try:
        assert page.evaluate("() => __replica.value('seen')") == "ana@example.com|agent"
    finally:
        _close(page)


def test_a_script_that_throws_holds_the_run_until_the_idle_timeout(browser):
    _n[0] = 0
    seen = el("e0000000-0000-4000-8000-00000000000b", "input", None, name="seen", value="")
    page = _mini(browser, [seen], events=[{"id": _cid(), "type": "FORM_LOAD", "action": "RUN_JAVASCRIPT",
                                           "config": {"code": "throw new Error('boom');"}}], sandbox_idle_ms=800)
    try:
        log = page.evaluate("() => __replica.log")
        assert any(x["kind"] == "js-error" for x in log) and any(x["kind"] == "js-idle" for x in log)
    finally:
        _close(page)


def test_a_value_change_patches_a_radio_in_place_and_a_label_write_shows(browser):
    _n[0] = 0
    plan = el("e0000000-0000-4000-8000-0000000000pl", "radiobox", None, name="plan", label="Plan", value="",
              options=[{"name": "Basic", "value": "basic"}, {"name": "Pro", "value": "pro"}])
    title = el("e0000000-0000-4000-8000-0000000000ti", "input", None, name="title", label="Title", value="")
    btn = el("e0000000-0000-4000-8000-00000000000c", "button", None, name="go", label="Go")
    btn["configs"].append({"id": _cid(), "key": "onClickEvents", "value": chain(
        mapping([(path(plan), "pro"), (path(title, "label"), "Job title")]))})
    page = _mini(browser, [plan, title, btn])
    try:
        page.evaluate("() => document.querySelector('[data-element-id=\"e0000000-0000-4000-8000-0000000000pl\"] .form-builder--radiobox').appendChild(Object.assign(document.createElement('span'), {className: 'mark'}))")
        page.click('[data-element-id="e0000000-0000-4000-8000-00000000000c"] button')
        page.evaluate("() => __replica.settle()")
        assert page.locator(".mark").count() == 1
        assert page.locator('[data-element-id="e0000000-0000-4000-8000-0000000000pl"] input').nth(1).is_checked()
        assert page.locator('[data-element-id="e0000000-0000-4000-8000-0000000000ti"] .pds-c-input-group--label').inner_text() == "Job title"
    finally:
        _close(page)


def test_the_server_refuses_odd_requests_and_other_hosts():
    form, procs = fixture()
    server, _ = H.start(R.build(form, procs, AGENT_MOCKS), 0)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        def call(path, method="GET", body=None, headers=None):
            req = urllib.request.Request(base + path, data=body, method=method, headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        assert call(f"/api/FormProcess/{FORM}/nope/launch", "POST", b"{not json",
                    {"Content-Type": "application/json"}) == 400
        assert call("/model.json", headers={"Host": "evil.example"}) == 403
        assert call("/model.json") == 200
    finally:
        server.shutdown()
        server.server_close()


def test_focus_and_blur_wait_half_a_second_before_their_trigger(browser):
    _n[0] = 0
    box = el("e0000000-0000-4000-8000-00000000000a", "input", None, name="box", value="")
    seen = el("e0000000-0000-4000-8000-00000000000b", "input", None, name="seen", value="")
    box["configs"].append({"id": _cid(), "key": "onFocusEvents", "value": chain(mapping([(path(seen), "focused")]))})
    page = _mini(browser, [box, seen])
    try:
        page.focus('[data-element-id="e0000000-0000-4000-8000-00000000000a"] input')
        page.wait_for_timeout(200)
        assert page.evaluate("() => __replica.value('seen')") == ""
        page.evaluate("() => __replica.settle()")
        assert page.evaluate("() => __replica.value('seen')") == "focused"
    finally:
        _close(page)
