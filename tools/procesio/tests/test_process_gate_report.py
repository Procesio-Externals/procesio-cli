"""The validation block that `process-create` and `process-edit` return, dry run or not.

Two gaps this pins, both reported by agents building processes:
  * `process-create --dry-run` said `validation.forced: true` although --force was not
    passed: the preview forced the gate open to show the report and the report then said so.
  * `process-edit` (also `--dry-run`) returned no validation block at all, so a caller could
    not see from the edit what the gate found, the way it can from a create.
No live HTTP: a fake client serves the validators.
"""
from __future__ import annotations

import argparse

import pytest

from tools.procesio.dto import framework
from tools.procesio.dto.process import builder as pb
from tools.procesio.errors import ValidationBlocked
from tools.procesio.handlers import dto_actions, fevalidate


class _Client:
    def __init__(self, be_valid=True):
        self.be_valid = be_valid
        self.puts = []

    def get(self, path, query=None, **kw):
        if path.startswith("/api/DataTypes"):
            return {"pageItems": []}
        if path.startswith("/api/Projects/"):
            return {"flow": {"id": "p1", "title": "P", "variables": [], "actions": []}}
        return {}

    def post(self, path, body=None, query=None, **kw):
        if path == "/api/Projects/validate":
            return {"raw_text": ""} if self.be_valid else {"errors": ["bad runtime"]}
        return {}

    def put(self, path, body=None, **kw):
        self.puts.append(path)
        return {}


def _act(aid, name, tmpl, ports):
    return {"id": aid, "actionName": name, "actionTemplateName": tmpl,
            "customData": {"type": "square", "name": name, "configuration": []}, "ports": ports}


def _valid_dto():
    return {"Title": "P", "variables": [], "actions": [
        _act("start", "Start", "Start", [{"sourceId": "start", "destinationId": "mid"}]),
        _act("mid", "Mid", "Concatenate", [{"sourceId": "mid", "destinationId": "stop"}]),
        _act("stop", "Stop", "Stop", [])]}


def _broken_dto():
    dto = _valid_dto()
    dto["actions"] = [_act("start", "Start", "Start", [])]   # no Stop, nothing connected
    return dto


def _component(dto_factory, *, edit=None):
    return framework.Component(
        name="process", description="", dir=pb.DIR, build=lambda config, ctx: dto_factory(),
        create_endpoint=("POST", "/api/Projects"), get_path="/api/Projects/{id}",
        extract_id=lambda r, d: "p1", save_gate=pb._save_gate, edit=edit,
        edit_ctx=lambda client, rid, config, ctx: dict(ctx))


def _args(**kw):
    base = dict(id="p1", config='{"title": "P"}', config_file=None, dry_run=True, brief=False,
                force=False, no_types=True, allow_undocumented=True, allow_remove=False,
                keep_layout=False)
    base.update(kw)
    return argparse.Namespace(**base)


def test_the_gate_preview_reports_instead_of_raising_and_keeps_forced_truthful():
    rep = fevalidate.pre_save_validate(_Client(), _broken_dto(), preview=True)
    assert rep["blocked"] is True and rep["forced"] is False and rep["would_save"] is False
    rep = fevalidate.pre_save_validate(_Client(), _broken_dto(), force=True, preview=True)
    assert rep["forced"] is True and rep["would_save"] is True


def test_create_dry_run_says_forced_false_without_force():
    out = dto_actions._make_create(_component(_broken_dto))(_Client(), _args())
    v = out["validation"]
    assert v["forced"] is False and v["blocked"] is True and v["would_save"] is False


def test_create_dry_run_with_force_says_forced_true():
    out = dto_actions._make_create(_component(_broken_dto))(_Client(), _args(force=True))
    assert out["validation"]["forced"] is True and out["validation"]["would_save"] is True


def test_edit_dry_run_returns_the_same_validation_block():
    out = dto_actions._make_edit(_component(_broken_dto))(_Client(), _args())
    v = out["validation"]
    assert v["blocked"] is True and v["forced"] is False and v["would_save"] is False
    assert {"fe", "be"} <= set(v)


def test_a_real_edit_returns_the_gate_report_it_saved_under():
    def edit(client, rid, config, ctx):          # what pb._edit does: gate, then save
        pb._save_gate(client, _valid_dto(), dict(ctx))
        return {"flow": {"id": rid}}

    out = dto_actions._make_edit(_component(_valid_dto, edit=edit))(_Client(), _args(dry_run=False))
    assert out["edited"] is True
    assert out["validation"]["blocked"] is False and out["validation"]["be"]["valid"] is True


def test_the_process_edit_itself_fills_the_report(monkeypatch):
    monkeypatch.setattr(pb, "build", lambda config, ctx: _valid_dto())
    monkeypatch.setattr(pb.selfdoc, "gate", lambda ctx: {"documented": True})
    holder: dict = {}
    client = _Client()
    pb._edit(client, "p1", {"title": "P", "actions": []}, {"_force": False, "_gate_report": holder})
    assert client.puts and holder["blocked"] is False and holder["forced"] is False


def test_a_blocked_real_edit_still_raises():
    def edit(client, rid, config, ctx):
        pb._save_gate(client, _broken_dto(), dict(ctx))
        return {}

    with pytest.raises(ValidationBlocked):
        dto_actions._make_edit(_component(_broken_dto, edit=edit))(_Client(), _args(dry_run=False))
