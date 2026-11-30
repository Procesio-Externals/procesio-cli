"""Behaviour of the form kit's JavaScript runtime (assets/form-kit core.js + effects.js), run in a
real headless Chromium through Playwright.

test_form_kit_asset.py checks that the pieces compose and parse; this file checks what they DO: the
effects tiers gating loops and motion through the generated CSS, the scope copied to <html>, the
critical fallback injected once, toasts that leave on time, the network monitor and runOf(), the
frame monitor stepping down, the viewer's saved choice, and the composed runtime booting through
its installer.

Two ways in:
- the HARNESS pastes core.js + effects.js where runtime.template.js puts them (after W, D, HTML,
  CRITICAL_CSS and CFG exist; schedule() is stubbed) and exposes the closure's functions on
  window.__kit, so each helper can be driven directly;
- the COMPOSED runtime is the template with the kit inserted, installed the way a form installs it.

Chromium is a declared prerequisite of the procesio tool (tool.yaml `requires: playwright-chromium`,
install: `uv run playwright install chromium`). Without it the module skips with that reason.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "assets" / "form-kit"
ORIGIN = "https://kit.test"
PID = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
INST = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"


def _read(name: str) -> str:
    return (KIT / name).read_text(encoding="utf-8")


def _gate():
    spec = importlib.util.spec_from_file_location("effects_gate", KIT / "effects_gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HARNESS = """(function () {
  var W = window, D = document, HTML = D.documentElement;
  var CRITICAL_CSS = 'html{--kit-test-fallback:1}';
  var CFG = { FX_KEY: 'kit-test-fx' };
  window.__sched = 0;
  function schedule() { window.__sched++; }
  /*@@KIT@@*/
  window.__kit = { q: q, all: all, byId: byId, make: make, setText: setText, setAttr: setAttr,
    toast: toast, propagateScope: propagateScope, ensureCritical: ensureCritical, runOf: runOf,
    NET: NET, FX: FX, classify: classify };
})();"""


def _harness() -> str:
    return HARNESS.replace("/*@@KIT@@*/", _read("core.js") + _read("effects.js"))


def _composed() -> str:
    return _read("runtime.template.js").replace("/*@@KIT@@*/", _read("core.js") + _read("effects.js"))


# a looping animation, an entrance that must keep running, a transition with a reduced-motion rule
TEST_CSS = ("@keyframes pulse{to{opacity:.5}}@keyframes rise{to{opacity:1}}"
            ".pulse{animation:pulse 1s infinite}.both{animation:rise .3s ease 1,pulse 1s infinite}"
            ".mover{transition:opacity 1s}"
            "@media (prefers-reduced-motion: reduce){.mover{transition:none}}")


def _strip(css: str) -> str:
    """The build's minify step (form-kit README): the gate reads stripped CSS."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    return re.sub(r"\s*([{};,>])\s*", r"\1", css).replace(";}", "}").strip()


def _page_html(body: str = "", css: str = "") -> str:
    css = _strip(css)
    loop, motion = _gate().gates(css) if css else ("", "")
    return ("<!doctype html><html><head><style>" + css + loop + motion + "</style></head>"
            "<body>" + body + "</body></html>")


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed (uv sync)")
    pw = sync_playwright().start()
    try:
        b = pw.chromium.launch()
    except Exception as e:  # noqa: BLE001 - the binary is a separate install
        pw.stop()
        pytest.skip(f"no Playwright Chromium on this box (uv run playwright install chromium): {e}")
    yield b
    b.close()
    pw.stop()


@pytest.fixture
def open_page(browser):
    """open_page(body, css, storage=None, reduced=False) -> a page on https://kit.test with the
    harness installed. The origin is served by a route, so localStorage behaves as on a site."""
    contexts = []

    def _open(body="", css="", storage=None, reduced=False, harness=True, routes=None,
              storage_key="kit-test-fx"):
        ctx = browser.new_context(reduced_motion="reduce" if reduced else "no-preference")
        contexts.append(ctx)
        page = ctx.new_page()
        html = _page_html(body, css)

        def serve(route):
            url = route.request.url
            for prefix, answer in (routes or {}).items():
                if prefix in url:
                    status, text = answer
                    return route.fulfill(status=status, body=text, content_type="application/json")
            return route.fulfill(status=200, body=html, content_type="text/html")

        page.route(ORIGIN + "/**", serve)
        if storage is not None:
            page.add_init_script("localStorage.setItem(" + json.dumps(storage_key) + ", "
                                 + json.dumps(json.dumps(storage)) + ")")
        page.goto(ORIGIN + "/")
        if harness:
            page.add_script_tag(content=_harness())
        return page

    yield _open
    for ctx in contexts:
        ctx.close()


def _fx(page) -> dict:
    return page.evaluate("""() => { const h = document.documentElement;
      return { fx: h.getAttribute('data-kit-fx'), bg: h.getAttribute('data-kit-fx-bg'),
               blur: h.getAttribute('data-kit-fx-blur'), loop: h.getAttribute('data-kit-fx-loop'),
               motion: h.getAttribute('data-kit-fx-motion') }; }""")


# -- helpers ---------------------------------------------------------------------------------

def test_set_attr_and_set_text_write_only_a_change(open_page):
    page = open_page('<div id="t"></div>')
    n = page.evaluate("""() => { const el = document.getElementById('t'); let n = 0;
      new MutationObserver(m => { n += m.length; }).observe(el, { attributes: true, childList: true, characterData: true });
      __kit.setAttr(el, 'data-x', '1'); __kit.setAttr(el, 'data-x', '1');
      __kit.setText(el, 'hi'); __kit.setText(el, 'hi');
      return new Promise(r => setTimeout(() => r([n, el.getAttribute('data-x'), el.textContent]), 0)); }""")
    assert n == [2, "1", "hi"]


def test_make_builds_one_node_and_by_id_finds_a_platform_element(open_page):
    page = open_page()
    found = page.evaluate("""() => {
      const el = __kit.make('  <div data-element-id="e1"><button class="pds-c-button">Go</button></div> ');
      document.body.appendChild(el);
      return [el.tagName, __kit.byId('e1') === el, __kit.byId('nope'), __kit.q('button', el).textContent]; }""")
    assert found == ["DIV", True, None, "Go"]


def test_propagate_scope_copies_the_form_scope_to_html_once(open_page):
    page = open_page('<div class="host" data-form-css-scope="form-a"></div>')
    seen = page.evaluate("""() => { const h = document.documentElement;
      const before = h.getAttribute('data-form-css-scope');
      __kit.propagateScope(); const first = h.getAttribute('data-form-css-scope');
      document.querySelector('.host').setAttribute('data-form-css-scope', 'form-b');
      __kit.propagateScope(); return [before, first, h.getAttribute('data-form-css-scope')]; }""")
    assert seen == [None, "form-a", "form-a"]


def test_propagate_scope_waits_while_no_host_carries_one(open_page):
    page = open_page("<div></div>")
    assert page.evaluate("() => { __kit.propagateScope(); return document.documentElement.hasAttribute('data-form-css-scope'); }") is False


def test_ensure_critical_injects_the_fallback_exactly_once(open_page):
    page = open_page()
    got = page.evaluate("""() => { __kit.ensureCritical(); __kit.ensureCritical(); __kit.ensureCritical();
      const st = document.querySelectorAll('#kit-critical-fallback');
      return [st.length, st[0] && st[0].textContent]; }""")
    assert got == [1, "html{--kit-test-fallback:1}"]


def test_ensure_critical_does_nothing_when_the_critical_sheet_is_live(open_page):
    page = open_page(css=_read("critical.css"))
    assert page.evaluate("() => { __kit.ensureCritical(); return document.querySelectorAll('#kit-critical-fallback').length; }") == 0


def test_a_toast_appears_then_leaves_after_its_timeout(open_page):
    page = open_page()
    page.evaluate("() => __kit.toast('Saved', 'ok', 300)")
    toast = page.locator(".kit-toasts .kit-toast")
    assert toast.count() == 1
    assert {"kit-toast", "kit-toast--ok"} <= set(toast.get_attribute("class").split())
    assert toast.inner_text().endswith("Saved")
    page.wait_for_function("() => document.querySelector('.kit-toast.is-in')", timeout=2000)
    page.wait_for_function("() => !document.querySelector('.kit-toast')", timeout=3000)
    # the box stays, and a second toast reuses it
    page.evaluate("() => __kit.toast('Again', 'err', 200)")
    assert page.locator(".kit-toasts").count() == 1
    assert "kit-toast--err" in page.locator(".kit-toast").get_attribute("class")


def test_a_toast_message_is_text_never_markup(open_page):
    page = open_page()
    page.evaluate("() => __kit.toast('<img src=x onerror=window.__pwned=1>', 'info', 5000)")
    assert page.locator(".kit-toast img").count() == 0
    assert page.evaluate("() => window.__pwned") is None


# -- effects tiers and the generated CSS gate --------------------------------------------------

def test_reduced_motion_picks_the_lowest_tier(open_page):
    page = open_page(reduced=True)
    assert _fx(page) == {"fx": "min", "bg": "0", "blur": "0", "loop": "0", "motion": "0"}
    assert page.evaluate("() => FormKitFx.state().why") == "reduced"


def test_a_manual_choice_sets_every_part_and_reads_custom(open_page):
    page = open_page()
    page.evaluate("() => FormKitFx.set('min')")
    assert _fx(page) == {"fx": "custom", "bg": "0", "blur": "0", "loop": "0", "motion": "0"}
    page.evaluate("() => FormKitFx.set({bg: 0, blur: 1, loop: 0, motion: 1})")
    assert _fx(page) == {"fx": "custom", "bg": "0", "blur": "1", "loop": "0", "motion": "1"}
    assert page.evaluate("() => [__kit.FX.on('blur'), __kit.FX.on('bg')]") == [True, False]


def test_listeners_hear_every_change_and_one_failing_listener_blocks_none(open_page):
    page = open_page()
    heard = page.evaluate("""() => { const got = [];
      __kit.FX.listen(() => { throw new Error('bad listener'); });
      __kit.FX.listen(P => got.push(P.loop));
      FormKitFx.set('min'); FormKitFx.set('full'); return got; }""")
    assert heard == [0, 1]


def test_the_gate_stops_a_loop_and_restoring_resumes_it(open_page):
    page = open_page('<i class="pulse"></i><i class="both"></i>', css=TEST_CSS)
    anim = "() => [getComputedStyle(document.querySelector('.pulse')).animationName, getComputedStyle(document.querySelector('.both')).animationName]"
    page.evaluate("() => FormKitFx.set('full')")
    assert page.evaluate(anim) == ["pulse", "rise, pulse"]
    page.evaluate("() => FormKitFx.set({bg: 1, blur: 1, loop: 0, motion: 1})")
    # the loop stops; the finite entrance of a mixed animation keeps running
    assert page.evaluate(anim) == ["none", "rise"]
    page.evaluate("() => FormKitFx.set('full')")
    assert page.evaluate(anim) == ["pulse", "rise, pulse"]


def test_motion_off_applies_the_forms_own_reduced_motion_rules(open_page):
    page = open_page('<i class="mover"></i>', css=TEST_CSS)
    dur = "() => getComputedStyle(document.querySelector('.mover')).transitionDuration"
    page.evaluate("() => FormKitFx.set('full')")
    assert page.evaluate(dur) == "1s"
    page.evaluate("() => FormKitFx.set('lite')")             # lite keeps motion
    assert page.evaluate(dur) == "1s"
    page.evaluate("() => FormKitFx.set('min')")
    assert page.evaluate(dur) == "0s"


def test_a_manual_choice_survives_a_reload_on_the_same_site(open_page):
    page = open_page()
    page.evaluate("() => FormKitFx.set('min')")
    page.reload()
    page.add_script_tag(content=_harness())
    state = page.evaluate("() => FormKitFx.state()")
    assert state["mode"] == "manual" and state["parts"] == {"bg": 0, "blur": 0, "loop": 0, "motion": 0}
    page.evaluate("() => FormKitFx.set('auto')")
    assert page.evaluate("() => FormKitFx.state().saved.mode") is None


def _feed_frames(page, gap_ms: float, until_ms: int = 5200) -> None:
    page.evaluate("""([gap, until]) => { __kit.FX.frame(0);
      for (let t = 2000; t <= until; t += gap) { __kit.FX.frame(t); } }""", [gap_ms, until_ms])


def test_slow_frames_step_auto_down_to_lite_and_say_so(open_page):
    # a fresh measurement of "full" makes auto start at full whatever this box's hardware hints say
    page = open_page(storage={"v": 1, "measured": {"tier": "full", "at": 9e15}})
    assert page.evaluate("() => FormKitFx.state().tier") == "full"
    _feed_frames(page, 50)                                   # 20 fps: slow
    state = page.evaluate("() => FormKitFx.state()")
    assert (state["tier"], state["why"], state["saved"]["measured"]["tier"]) == ("lite", "slow", "lite")
    assert _fx(page)["fx"] == "lite"
    assert "Effects were reduced" in page.locator(".kit-toast").inner_text()


def test_smooth_frames_keep_full_and_remember_it(open_page):
    page = open_page(storage={"v": 1, "measured": {"tier": "full", "at": 9e15}})
    _feed_frames(page, 16)                                   # 60 fps
    state = page.evaluate("() => FormKitFx.state()")
    assert state["tier"] == "full" and state["saved"]["measured"]["tier"] == "full"
    assert page.locator(".kit-toast").count() == 0


def test_a_manual_choice_is_never_stepped_down(open_page):
    page = open_page(storage={"v": 1, "mode": "manual", "parts": {"bg": 1, "blur": 1, "loop": 1, "motion": 1}})
    _feed_frames(page, 50)
    assert page.evaluate("() => FormKitFx.state().mode") == "manual"
    assert _fx(page) == {"fx": "custom", "bg": "1", "blur": "1", "loop": "1", "motion": "1"}


# -- network monitor and runOf() ---------------------------------------------------------------

def _run(page, *, launch_query="", result=(200, '{"status":50,"variables":{"out":"ok"}}')):
    """publish (fetch), launch (XHR, body names the process), then the result poll (fetch)."""
    page.evaluate("""async ([pid, inst, q]) => {
      await fetch('/api/formProcess/' + pid + '/publish', {method: 'POST', body: '{}'});
      await new Promise(r => { const x = new XMLHttpRequest();
        x.open('POST', '/api/formProcess/form/' + inst + '/launch' + q);
        x.addEventListener('loadend', r); x.send(JSON.stringify({flowTemplateId: pid})); });
      await fetch('/api/formProcess/' + pid + '/' + inst + '/variables'); }""", [PID, INST, launch_query])
    page.wait_for_function("() => __kit.NET.list.filter(r => r.kind !== 'asset').every(r => r.t1)", timeout=3000)


def _routes(result=(200, '{"status":50}')):
    return {"/publish": (200, "{}"), "/launch": (200, "{}"), "/variables": result}


def test_the_monitor_classifies_and_keeps_the_answers_the_runtime_reads(open_page):
    page = open_page(routes=_routes())
    _run(page)
    rows = page.evaluate("() => __kit.NET.list.filter(r => r.kind !== 'asset').map(r => [r.kind, r.method, r.status, !!r.body])")
    assert rows == [["publish", "POST", 200, True], ["launch", "POST", 200, True], ["result", "GET", 200, True]]
    assert page.evaluate("() => window.__sched") > 0          # every request asks for a refresh


def test_run_of_reads_an_async_run_to_its_end(open_page):
    page = open_page(routes=_routes())
    _run(page)
    run = page.evaluate("pid => { const r = __kit.runOf(pid, -1); return [r.inst, r.done, r.failed, r.sync]; }", PID)
    assert run == [INST, True, False, False]


def test_run_of_sees_a_failed_poll(open_page):
    page = open_page(routes=_routes(result=(500, '{"message":"boom"}')))
    _run(page)
    assert page.evaluate("pid => { const r = __kit.runOf(pid, -1); return [r.done, r.failed]; }", PID) == [True, True]


def test_run_of_an_async_run_still_going_is_not_done(open_page):
    page = open_page(routes=_routes(result=(200, '{"status":20}')))
    _run(page)
    assert page.evaluate("pid => __kit.runOf(pid, -1).done", PID) is False


def test_run_of_a_sync_run_is_done_when_the_launch_answers(open_page):
    page = open_page(routes=_routes())
    _run(page, launch_query="?runSynchronous=true")
    assert page.evaluate("pid => { const r = __kit.runOf(pid, -1); return [r.sync, r.done]; }", PID) == [True, True]


def test_run_of_ignores_runs_before_since_and_other_processes(open_page):
    page = open_page(routes=_routes())
    _run(page)
    later = page.evaluate("() => performance.now() + 1000")
    assert page.evaluate("([pid, t]) => __kit.runOf(pid, t)", [PID, later]) is None
    assert page.evaluate("() => __kit.runOf('cccccccc-3333-4333-8333-cccccccccccc', -1)") is None


# -- the composed runtime, installed the way a form installs it --------------------------------

MAIN = "<element id of the section only a signed-in user gets>"


def test_the_composed_runtime_boots_mounts_the_switch_and_follows_the_form(open_page):
    # a fresh "full" measurement under the template's own key, so auto starts at full on any box
    page = open_page('<div id="app"><div data-form-css-scope="form-a"></div></div>',
                     css=_read("effects.css") + TEST_CSS, harness=False, storage_key="<site>-fx",
                     storage={"v": 1, "measured": {"tier": "full", "at": 9e15}})
    page.add_script_tag(content=_composed())
    page.wait_for_function("() => window.FormKit && document.documentElement.getAttribute('data-view')")
    html = page.evaluate("""() => { const h = document.documentElement;
      return [h.getAttribute('data-form-css-scope'), h.getAttribute('data-view'), !!h.getAttribute('data-kit-fx'),
              document.querySelectorAll('#form-kit-runtime').length, window.__formRuntime]; }""")
    assert html == ["form-a", "loading", True, 1, "1.0.0"]
    # the viewer's switch: open the panel, turn the repeating animation off
    page.click(".kit-bar .kit-fx-btn")
    assert page.get_attribute(".kit-fx-btn", "aria-expanded") == "true"
    assert page.locator("#kit-fx-panel").is_visible()
    assert _fx(page) == {"fx": "full", "bg": "1", "blur": "1", "loop": "1", "motion": "1"}
    assert page.is_checked('#kit-fx-panel input[data-fx="loop"]')
    page.click('#kit-fx-panel input[data-fx="loop"] + i')
    assert _fx(page)["loop"] == "0" and _fx(page)["fx"] == "custom"
    page.keyboard.press("Escape")
    assert page.locator("#kit-fx-panel").is_hidden()
    # the section a signed-in user gets appears: the MutationObserver drives refresh() to ready
    page.evaluate("m => { const d = document.createElement('div'); d.setAttribute('data-element-id', m); document.getElementById('app').appendChild(d); }", MAIN)
    page.wait_for_function("() => document.documentElement.getAttribute('data-view') === 'ready'", timeout=2000)


def test_the_installer_installs_the_runtime_once(open_page):
    page = open_page('<div id="app"></div>', harness=False)
    page.add_script_tag(content=_composed())
    page.add_script_tag(content=_composed())
    page.wait_for_function("() => window.FormKit")
    assert page.evaluate("() => [document.querySelectorAll('#form-kit-runtime').length, document.querySelectorAll('.kit-bar').length]") == [1, 1]


def test_the_runtime_stays_out_of_the_designer_preview(open_page):
    page = open_page('<div id="app"></div>', harness=False)
    page.evaluate("() => history.replaceState(null, '', '/admin/forms/x')")
    page.add_script_tag(content=_composed())
    page.wait_for_timeout(300)
    assert page.evaluate("() => [window.__formRuntime, !!window.FormKit, document.documentElement.getAttribute('data-kit-fx')]") == ["1.0.0", False, None]
