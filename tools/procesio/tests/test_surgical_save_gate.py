"""The save gate every surgical writer shares (handlers/nodeparams._gate_and_put).

A surgical writer once saved a process (put: true, exit 0) while its own designer gate
reported a NEW blocking error (a Node bound an error-scope variable), and the live process
stayed designer-invalid until it was fixed by hand. The rule pinned here is the
process-create gate's, applied to what the edit changes: a save that ADDS a blocking
finding is refused with exit 2 and nothing written, unless --force; findings the stored
process already had never block. No live HTTP: the validators are stubbed.
"""
from __future__ import annotations

import argparse
import copy
from types import SimpleNamespace

import pytest

from tools.procesio.errors import ValidationBlocked, classify
from tools.procesio.handlers import fevalidate, nodeparams

CODE_TAB = "1e6a5523-2091-6c4c-94ac-c7984074673d"
SCOPE = {"severity": "error", "code": "CODE_ERROR_SCOPE", "action": "Node (1)",
         "text": "Node (1) binds the error-scope variable call_error"}
OLD = {"severity": "error", "code": "EXECQUERY_OUTPUT_TYPE", "action": "Read", "text": "output type"}


def _stored():
    return {"id": "p1", "title": "T", "isValid": True, "variables": [
        {"id": "var-row", "name": "offer_row", "type": 20},
        {"id": "var-err", "name": "call_error", "type": 20, "isError": True}],
        "actions": [{"id": "n1", "actionName": "Node (1)", "actionTemplateName": "Node",
                     "parameters": [{"tabPropertyId": CODE_TAB, "value": "const o = <%0%>;\nreturn o;",
                                     "variable": [{"id": 0, "variableId": "var-row", "attribute": None}]}],
                     "customData": {"configuration": [{"settings": [
                         {"id": CODE_TAB, "type": "code-editor", "label": "Code",
                          "value": "const o = var-row;\nreturn o;"}]}]}}]}


@pytest.fixture
def gate(monkeypatch):
    """Stubbed validators. `after` is the designer errors of the edited flow (told apart from
    the stored one by the new placeholder); `before` the stored flow's."""
    seen = SimpleNamespace(saved=[], before=[], after=[SCOPE], valid=True,
                           lint_before=[], lint_after=[])

    class Client:
        def get(self, path, *a, **k):
            return copy.deepcopy(_stored())

    def edited(flow):
        return "<%2%>" in flow["actions"][0]["parameters"][0]["value"]

    def fe(client, flow):
        errs = seen.after if edited(flow) else seen.before
        return {"clean": not errs, "errors": errs, "warnings": [],
                "error_count": len(errs), "warning_count": 0}

    def save(client, flow, *, flow_id, valid, layout=None):
        seen.saved.append(valid)
        return {"isValid": valid, "stamped": valid, "layout": "kept"}

    monkeypatch.setattr(nodeparams, "_validate", lambda c, f: (seen.valid, None if seen.valid else ["bad"]))
    monkeypatch.setattr(nodeparams, "_lint",
                        lambda c, f: seen.lint_after if edited(f) else seen.lint_before)
    monkeypatch.setattr(nodeparams, "run_fe_validation", fe)
    monkeypatch.setattr(nodeparams, "save_flow", save)
    seen.client = Client()
    return seen


def _args(**more):
    base = dict(id="p1", node="Node (1)", property="Code", bind=["2=call_error"],
                find="return o;", replace='return o || "<%2%>";', dry_run=False,
                allow_undocumented=True, doc=None, doc_file=None, force=False)
    base.update(more)
    return SimpleNamespace(**base)


def test_a_new_designer_error_refuses_the_save_and_writes_nothing(gate):
    with pytest.raises(ValidationBlocked) as exc:
        nodeparams.node_add_binding(gate.client, _args())
    assert gate.saved == []
    report = exc.value.report
    assert report["put"] is False and report["blocked"] is True and report["forced"] is False
    assert report["fe_new"] == [SCOPE]
    assert "CODE_ERROR_SCOPE" in str(exc.value) and "--force" in str(exc.value)
    code, _msg, details, exit_code = classify(exc.value)
    assert (code, exit_code) == ("validation_failed", 2) and details["put"] is False


def test_force_saves_it_stamped_invalid(gate):
    res = nodeparams.node_add_binding(gate.client, _args(force=True))
    assert gate.saved == [False]
    assert res["put"] is True and res["forced"] is True and res["blocked"] is True


def test_a_dry_run_reports_the_refusal_instead_of_raising(gate):
    res = nodeparams.node_add_binding(gate.client, _args(dry_run=True))
    assert gate.saved == []
    assert res["put"] is False and res["blocked"] is True and res["would_save"] is False
    assert res["blocked_reasons"] and res["fe_new"] == [SCOPE]


def test_a_finding_the_stored_process_already_had_does_not_block(gate):
    gate.before, gate.after = [OLD], [OLD]
    res = nodeparams.node_add_binding(gate.client, _args())
    assert res["put"] is True and res["blocked"] is False and res["fe_preexisting"] == 1
    assert gate.saved == [True]          # stored valid, nothing added: the mark is kept


def test_a_second_identical_finding_is_still_new():
    """Two nodes with the same label and the same fault give the same key; the second one is
    still a fault the edit added."""
    assert fevalidate.added_findings([OLD], [OLD, dict(OLD)]) == [OLD]
    assert fevalidate.added_findings([OLD, OLD], [OLD]) == []


def test_a_runtime_rejection_blocks_and_force_overrides_it(gate):
    gate.valid, gate.after = False, []
    with pytest.raises(ValidationBlocked) as exc:
        nodeparams.node_add_binding(gate.client, _args())
    assert exc.value.report["errors"] == ["bad"] and gate.saved == []
    res = nodeparams.node_add_binding(gate.client, _args(force=True))
    assert res["put"] is True and gate.saved == [False]


def test_only_a_new_leftover_placeholder_blocks(gate):
    placeholder = {"kind": "CUSTOMDATA_PLACEHOLDER", "action": "Node (1)", "detail": "xxxxxxxx"}
    gate.after = []
    gate.lint_before = gate.lint_after = [placeholder]
    assert nodeparams.node_add_binding(gate.client, _args())["put"] is True
    gate.lint_before = []
    with pytest.raises(ValidationBlocked) as exc:
        nodeparams.node_add_binding(gate.client, _args())
    assert exc.value.report["blocked_by"] == [placeholder]


def test_every_surgical_writer_takes_force_and_states_the_rule():
    for name, defn in nodeparams.ACTIONS.items():
        p = argparse.ArgumentParser()
        defn.add_args(p)
        dests = {a.dest for a in p._actions}
        if name == "node-params":
            assert "force" not in dests
            continue
        assert "force" in dests, name
        assert "unless --force" in defn.description, name
