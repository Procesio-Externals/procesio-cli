"""The surgical save gate on sql-parameterize, sql-convert, rename-actions and relayout-process.

These writers once saved a process their own checks called broken: the sql-* pair answered
`put: false` with exit 0 on a runtime-validator rejection, and all four saved a NEW designer
error with nothing but an invalid mark. They now share the node-* writers' gate
(fevalidate.gate_save): a save that ADDS a blocking finding is refused (validation_failed,
exit 2, nothing written) unless --force; findings the stored process already had do not block;
a dry run reports `blocked` / `blocked_reasons` / `would_save` instead of raising.

No live HTTP: the validators and the save are stubbed; the edits themselves (SQL conversion,
renaming, the layout engine) run for real.
"""
from __future__ import annotations

import argparse
import copy
from types import SimpleNamespace

import pytest

from tools.procesio.errors import UsageError, ValidationBlocked, classify
from tools.procesio.handlers import fevalidate, process_layout, process_naming, sqlactions
from tools.procesio.tests.test_process_layout import _flow as _layout_flow
from tools.procesio.tests.test_sqlconvert import _command_node
from tools.procesio.tests.test_sqlparam import _inline_eq_node

OLD = {"severity": "error", "code": "EXECQUERY_OUTPUT_TYPE", "action": "Read", "text": "output type"}
PLACEHOLDER = {"kind": "CUSTOMDATA_PLACEHOLDER", "action": "Get X", "detail": "still holds <%0%>"}


def _new(action):
    return {"severity": "error", "code": "EXECQUERY_NO_OUTPUT", "action": action,
            "text": "Execute Query Output subsection is null"}


@pytest.fixture
def gate(monkeypatch):
    """Stubbed oracles. A flow equal to the stored one gets `before` / `lint_before`; the
    edited flow gets `after` / `lint_after`. `saved` records every save the writer made."""
    seen = SimpleNamespace(stored=None, before=[], after=[], valid=True,
                           lint_before=[], lint_after=[], saved=[])

    def edited(flow):
        return flow != seen.stored

    def fe(client, flow):
        errs = list(seen.after if edited(flow) else seen.before)
        return {"clean": not errs, "errors": errs, "warnings": [],
                "error_count": len(errs), "warning_count": 0}

    def save(client, flow, *, flow_id, valid, layout=None):
        seen.saved.append({"valid": valid, "layout": layout})
        return {"isValid": valid, "stamped": valid, "layout": "kept"}

    monkeypatch.setattr(fevalidate, "run_fe_validation", fe)
    monkeypatch.setattr(fevalidate, "designer_lint",
                        lambda c, f: list(seen.lint_after if edited(f) else seen.lint_before))
    monkeypatch.setattr(fevalidate, "runtime_validate",
                        lambda c, f: (seen.valid, None if seen.valid else ["bad runtime"]))
    for mod in (sqlactions, process_naming, process_layout):
        monkeypatch.setattr(mod, "save_flow", save)
    return seen


class _Client:
    """Serves the stored process; any other call means a stub was bypassed."""
    workspace_id = "ws-1"
    profile: dict = {}

    def __init__(self, seen):
        self.seen = seen

    def get(self, path, query=None):
        assert path.startswith("/api/Projects/"), path
        return {"flow": copy.deepcopy(self.seen.stored)}

    def post(self, path, body=None, query=None):
        raise AssertionError(f"unexpected POST {path}: the runtime validator is stubbed")

    def put(self, path, body=None, query=None):
        raise AssertionError(f"unexpected PUT {path}: the save is stubbed")


def _process(*actions):
    return {"id": "p1", "title": "T", "isValid": True, "variables": [], "actions": list(actions)}


# -- one runner per writer: (stored process, the label its edited node carries, call) ---------

def _sql_parameterize(seen, **kw):
    seen.stored = _process(_inline_eq_node())
    args = SimpleNamespace(id="p1", node="Get X", all=False, dry_run=False, force=False)
    vars(args).update(kw)
    return sqlactions.sql_parameterize(_Client(seen), args)


def _sql_convert(seen, **kw):
    seen.stored = _process(_command_node())
    args = SimpleNamespace(id="p1", node="meet.sp_BookMeeting", to="query", output_variable=None,
                           dry_run=False, force=False, allow_undocumented=True, doc=None,
                           doc_file=None)
    vars(args).update(kw)
    return sqlactions.sql_convert(_Client(seen), args)


def _rename_actions(seen, **kw):
    seen.stored = _process(
        {"id": "aaaa1111", "actionName": "Node", "actionTemplateName": "Node",
         "customData": {"name": "Node"}, "ports": []})
    args = SimpleNamespace(id="p1", map='{"aaaa1111": "Read the offer"}', map_file=None,
                           no_validate=False, dry_run=False, force=False)
    vars(args).update(kw)
    return process_naming.rename_actions(_Client(seen), args)["result"]


def _relayout_process(seen, **kw):
    seen.stored = _layout_flow("p1")
    seen.stored["isValid"] = True
    args = SimpleNamespace(id="p1", no_validate=False, dry_run=False, force=False, cluster=True)
    vars(args).update(kw)
    return process_layout.relayout_process(_Client(seen), args)["result"]


WRITERS = {"sql-parameterize": (_sql_parameterize, "Get X"),
           "sql-convert": (_sql_convert, "meet.sp_BookMeeting"),
           "rename-actions": (_rename_actions, "Read the offer"),
           "relayout-process": (_relayout_process, "Map Data")}


@pytest.fixture(params=sorted(WRITERS))
def writer(request):
    return WRITERS[request.param]


# -- the rule, for every writer -----------------------------------------------------------

def test_a_new_designer_error_refuses_the_save_and_writes_nothing(gate, writer):
    run, label = writer
    gate.after = [_new(label)]
    with pytest.raises(ValidationBlocked) as exc:
        run(gate)
    assert gate.saved == []
    report = exc.value.report
    assert report["put"] is False and report["blocked"] is True and report["forced"] is False
    assert report["fe_new"] == [_new(label)]
    assert "EXECQUERY_NO_OUTPUT" in str(exc.value) and "--force" in str(exc.value)
    code, _msg, details, exit_code = classify(exc.value)
    assert (code, exit_code) == ("validation_failed", 2) and details["put"] is False


def test_force_saves_it_stamped_invalid(gate, writer):
    run, label = writer
    gate.after = [_new(label)]
    res = run(gate, force=True)
    assert [s["valid"] for s in gate.saved] == [False]
    assert res["put"] is True and res["forced"] is True and res["blocked"] is True
    assert res["isValid"] is False


def test_a_dry_run_reports_the_refusal_instead_of_raising(gate, writer):
    run, label = writer
    gate.after = [_new(label)]
    res = run(gate, dry_run=True)
    assert gate.saved == []
    assert res["put"] is False and res["dry_run"] is True
    assert res["blocked"] is True and res["would_save"] is False and res["blocked_reasons"]
    assert run(gate, dry_run=True, force=True)["would_save"] is True
    assert gate.saved == []


def test_a_finding_the_stored_process_already_had_does_not_block(gate, writer):
    run, _label = writer
    gate.before, gate.after = [OLD], [OLD]
    res = run(gate)
    assert res["put"] is True and res["blocked"] is False and res["fe_preexisting"] == 1
    assert [s["valid"] for s in gate.saved] == [True]   # stored valid, nothing added: kept


def test_a_runtime_rejection_blocks_and_force_overrides_it(gate, writer):
    run, _label = writer
    gate.valid = False
    with pytest.raises(ValidationBlocked) as exc:
        run(gate)
    assert exc.value.report["errors"] == ["bad runtime"] and gate.saved == []
    assert classify(exc.value)[3] == 2
    res = run(gate, force=True)
    assert res["put"] is True and [s["valid"] for s in gate.saved] == [False]


def test_only_a_new_leftover_placeholder_blocks(gate, writer):
    run, _label = writer
    gate.lint_before = gate.lint_after = [PLACEHOLDER]
    assert run(gate)["put"] is True
    gate.lint_before, gate.saved = [], []
    with pytest.raises(ValidationBlocked) as exc:
        run(gate)
    assert exc.value.report["blocked_by"] == [PLACEHOLDER] and gate.saved == []


def test_an_advisory_lint_finding_does_not_block(gate, writer):
    """sql-convert used to refuse (put:false, exit 0) on ANY lint finding, a one-line statement
    included. Only the save-blockers block now; the rest is reported."""
    run, _label = writer
    advisory = {"kind": "UNREADABLE_STATEMENT", "action": "x", "detail": "one long line"}
    gate.lint_after = [advisory]
    res = run(gate)
    assert res["put"] is True and res["lint_problems"] == [advisory]


# -- per writer ---------------------------------------------------------------------------

def test_every_gated_writer_takes_force_and_states_the_rule():
    actions = {**sqlactions.ACTIONS, **process_naming.ACTIONS, **process_layout.ACTIONS}
    for name in WRITERS:
        p = argparse.ArgumentParser()
        actions[name].add_args(p)
        assert "force" in {a.dest for a in p._actions}, name
        assert "unless --force" in actions[name].description, name


def test_the_writers_share_the_gate_rather_than_copy_it():
    """A copy is where a fix stops arriving: these writers once held their own validate step."""
    import pathlib
    root = pathlib.Path(fevalidate.__file__).resolve().parent
    for name in ("sqlactions.py", "process_naming.py", "process_layout.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert "gate_save(" in src, name
        assert "/api/Projects/validate\"," not in src and "def _validate" not in src, name


def test_rename_compares_findings_without_the_node_label(gate):
    """A fault the node already had is reported under its NEW name after a rename; it is not a
    fault the rename added."""
    gate.before = [dict(OLD, action="Node")]
    gate.after = [dict(OLD, action="Read the offer")]
    res = _rename_actions(gate)
    assert res["put"] is True and res["fe_new"] == [] and res["fe_preexisting"] == 1
    assert fevalidate.added_findings(gate.before, gate.after) == gate.after   # default key


def test_rename_no_validate_skips_only_the_runtime_validator(gate):
    gate.valid = False
    res = _rename_actions(gate, no_validate=True)
    assert res["put"] is True and res["validated"] is None
    gate.after = [_new("Read the offer")]
    with pytest.raises(ValidationBlocked):
        _rename_actions(gate, no_validate=True)


def test_rename_one_force_overrides_the_concurrency_check_and_the_gate(gate):
    """rename-actions' --force kept its old meaning (skip the optimistic-concurrency check) and
    also overrides the gate: one flag, both protections."""
    gate.after = [_new("Read the offer")]
    tokens = iter(["T1", "T2", "T2"])

    class Moving(_Client):
        def get(self, path, query=None):
            r = super().get(path, query)
            r["flow"]["updatedOn"] = next(tokens)
            return r

    def call(force):
        gate.stored = _process({"id": "aaaa1111", "actionName": "Node",
                                "actionTemplateName": "Node", "customData": {"name": "Node"}})
        gate.stored["updatedOn"] = "T1"
        args = SimpleNamespace(id="p1", map='{"aaaa1111": "Read the offer"}', map_file=None,
                               no_validate=False, dry_run=False, force=force)
        return process_naming.rename_actions(Moving(gate), args)["result"]

    res = call(force=True)
    assert res["put"] is True and res["concurrency"]["forced"] is True
    assert [s["valid"] for s in gate.saved] == [False]

    gate.after, gate.saved, tokens = [], [], iter(["T1", "T2"])
    with pytest.raises(UsageError, match="changed since it was read"):
        call(force=False)                 # the gate passes; the moved token still stops it
    assert gate.saved == []


def test_relayout_keeps_the_canvas_it_computed(gate):
    _relayout_process(gate)
    assert gate.saved == [{"valid": True, "layout": False}]


def test_sql_convert_asks_for_documentation_before_the_gate(gate):
    """Documentation comes first, as in the node-* writers: a refused convert never got that
    far before, and a documented one must not be validated twice."""
    from tools.procesio.errors import DocumentationMissing
    gate.valid = False
    with pytest.raises(DocumentationMissing):
        _sql_convert(gate, allow_undocumented=False)
    assert gate.saved == []
