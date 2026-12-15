"""The Claude Code hook that sets a sub-agent's model: real input in, and never in the way."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / "scripts" / "hook-subagent-model.py"
spec = importlib.util.spec_from_file_location("hook_subagent_model", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def _row(model, *, side=False, kind="assistant"):
    return json.dumps({"type": kind, "isSidechain": side, "message": {"role": kind, "model": model}})


@pytest.fixture()
def call(tmp_path, monkeypatch):
    monkeypatch.setenv("AAT_USERDATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("CLAUDE_CODE_SUBAGENT_MODEL", raising=False)

    def make(main="claude-opus-5-5", rows=None, tool="Agent", **tool_input):
        transcript = tmp_path / "t.jsonl"
        transcript.write_text("\n".join(rows if rows is not None else [_row(main)]) + "\n", encoding="utf-8")
        return {"session_id": "s", "transcript_path": str(transcript), "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": {"description": "Do it", "prompt": "Do the thing.", **tool_input}}
    return make


def test_a_launch_without_a_model_gets_one_and_keeps_everything_else(call):
    payload = call(description="Implement the parser", prompt="Write it.", subagent_type="general-purpose",
                   isolation="worktree", run_in_background=True)
    changed, log = hook.decide(payload, env={})
    assert changed == {**payload["tool_input"], "model": "sonnet"}       # updatedInput replaces the input whole
    assert log["main"] == "claude-opus-5-5" and "prompt" not in json.dumps(log)


def test_a_lookup_gets_the_light_model_and_a_review_the_main_one(call):
    assert hook.decide(call(description="Find the config loader", prompt="Find it."), env={})[0]["model"] == "haiku"
    assert hook.decide(call(description="Review the diff for bugs"), env={})[0] is None      # inherits opus


@pytest.mark.parametrize("payload_args, why", [
    ({"subagent_type": "fork"}, "fork"), ({"subagent_type": "statusline-setup"}, "its own rule"),
    ({"model": "haiku"}, "chosen by the caller"), ({"model": "opus"}, "chosen by the caller"),
    ({"tool": "Bash"}, "not a sub-agent"), ({"main": "some-gateway-model"}, "unknown")])
def test_what_it_leaves_alone(call, payload_args, why):
    changed, log = hook.decide(call(**payload_args), env={})
    assert changed is None and why in log["skip"]


def test_an_explicit_choice_above_the_main_thread_is_lowered_to_it(call):
    changed, log = hook.decide(call(main="claude-sonnet-5-5", model="opus"), env={})
    assert changed["model"] == "sonnet" and log["lowered_from"] == "opus"


def test_the_users_own_setting_wins(call):
    assert hook.decide(call(), env={"CLAUDE_CODE_SUBAGENT_MODEL": "opus"})[0] is None


def test_the_config_switches_it_off(call, tmp_path):
    folder = tmp_path / "data" / "config" / "model-router"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text('{"enabled": false}', encoding="utf-8")
    changed, log = hook.decide(call(), env={})
    assert changed is None and "switched off" in log["skip"]


def test_the_main_model_is_the_newest_one_that_is_not_a_sub_agents(call):
    rows = [_row("claude-sonnet-5-5"), _row("claude-opus-5-5"), _row("claude-haiku-5-5", side=True),
            _row("<synthetic>"), "{broken", _row("claude-haiku-5-5", kind="user")]
    assert hook.main_model(call(rows=rows)["transcript_path"]) == "claude-opus-5-5"
    assert hook.main_model(None) is None and hook.main_model("/no/such/file") is None


def _run(stdin: str, env=None):
    import os
    return subprocess.run([sys.executable, str(HOOK)], input=stdin.encode("utf-8"), capture_output=True, timeout=60,
                          env={**os.environ, **(env or {})})


def test_as_claude_code_runs_it(call, tmp_path):
    payload = call(description="Implement ăâîșț", prompt="Scrie parserul.")
    out = _run(json.dumps(payload), {"AAT_USERDATA_DIR": str(tmp_path / "data"), "CLAUDE_CODE_SUBAGENT_MODEL": ""})
    body = json.loads(out.stdout.decode("utf-8"))["hookSpecificOutput"]
    assert out.returncode == 0 and body["hookEventName"] == "PreToolUse"
    assert body["updatedInput"]["model"] == "sonnet" and body["updatedInput"]["description"] == "Implement ăâîșț"
    assert "permissionDecision" not in body                 # it says nothing about permission
    line = json.loads((tmp_path / "data/state/model-router/decisions.jsonl").read_text(encoding="utf-8"))
    assert line["model"] == "sonnet" and "parserul" not in json.dumps(line)


@pytest.mark.parametrize("stdin", ["", "not json", "[]", '{"tool_name": "Agent"}', '{"tool_name": "Agent", "tool_input": 5}'])
def test_bad_input_never_blocks_a_launch(stdin, tmp_path):
    out = _run(stdin, {"AAT_USERDATA_DIR": str(tmp_path)})
    assert out.returncode == 0 and out.stdout.strip() == b""


def test_the_settings_run_it_on_agent_launches():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    entry = next(e for e in settings["hooks"]["PreToolUse"] if "Agent" in e["matcher"])
    assert "scripts/hook-subagent-model.py" in entry["hooks"][0]["command"] and entry["hooks"][0]["timeout"] <= 15
