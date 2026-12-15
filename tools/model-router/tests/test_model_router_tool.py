"""The model-router command: manifest and runtime agree, the config and a provider's list are read."""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

from tools._lib.manifest import load_tool

TOOL_ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("model_router_main", TOOL_ROOT / "main.py")
mr = importlib.util.module_from_spec(spec)
sys.modules["model_router_main"] = mr
spec.loader.exec_module(mr)


@pytest.fixture(autouse=True)
def userdata(tmp_path, monkeypatch):
    monkeypatch.setenv("AAT_USERDATA_DIR", str(tmp_path))
    return tmp_path


def _providers(root, **entries):
    folder = root / "config" / "llm"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "providers.json").write_text(json.dumps({"providers": entries}), encoding="utf-8")


def test_the_manifest_and_the_runtime_agree():
    manifest = load_tool(TOOL_ROOT / "tool.yaml")
    assert manifest.secrets == [] and set(manifest.action_names()) == set(mr.ACTIONS)
    for action in manifest.actions:
        parser = argparse.ArgumentParser()
        mr.ACTIONS[action.name].add_args(parser)
        flags = {o[2:] for a in parser._actions for o in a.option_strings if o.startswith("--")} - {"help"}
        assert flags == {a.name for a in action.args}, action.name
        required = {a.option_strings[0][2:] for a in parser._actions if a.required}
        assert required == {a.name for a in action.args if a.required}, action.name


def test_the_kinds_in_the_manifest_are_the_policys():
    text = (TOOL_ROOT / "tool.yaml").read_text(encoding="utf-8")
    for kind in mr.policy.KINDS:
        assert kind in text, kind


def test_pick_gives_claude_code_its_parameter():
    out = mr.dispatch("pick", ["--main-model", "claude-opus-5-5", "--host", "claude-code", "--kind", "implement"])
    assert out["model"] == "sonnet" and out["host_params"]["params"] == {"model": "sonnet"}


def test_live_intelligence_is_told_the_client_owns_the_model():
    out = mr.dispatch("pick", ["--main-model", "gpt-6.2-sol", "--host", "live-intelligence", "--kind", "explore"])
    assert out["launch"] is False and out["mode"] == "host-managed" and out["host_params"] is None


def test_plan_counts_what_runs_where():
    tasks = [{"title": "Run the test suite"}, {"title": "Implement the parser"}, {"kind": "review"},
             {"title": "Find one file", "tool_calls": 2}]
    out = mr.dispatch("plan", ["--main-model", "claude-opus-5-5", "--host", "claude-code", "--tasks", json.dumps(tasks)])
    assert out["by_model"] == {"haiku": 1, "sonnet": 1, "opus": 1} and out["inline"] == 1


def test_plan_reads_a_file(tmp_path):
    f = tmp_path / "t.json"; f.write_text('[{"title": "Rulează testele"}]', encoding="utf-8")
    assert mr.dispatch("plan", ["--main-model", "claude-opus-5-5", "--tasks", f"@{f}"])["by_model"] == {"haiku": 1}


@pytest.mark.parametrize("argv, says", [
    (["pick", "--main-model", "x"], "--task"), (["pick", "--kind", "lookup"], "main-model"),
    (["pick", "--main-model", "claude-opus-5-5", "--kind", "nope"], "unknown kind"),
    (["plan", "--main-model", "x", "--tasks", "{}"], "list of objects"), (["plan", "--main-model", "x", "--tasks", "[{}]"], "needs a title"),
    (["nope"], "unknown action")])
def test_bad_arguments_say_what_is_wrong(argv, says):
    with pytest.raises(mr.UsageError, match=says):
        mr.dispatch(argv[0], argv[1:])


def test_the_users_config_is_read(userdata):
    folder = userdata / "config" / "model-router"; folder.mkdir(parents=True)
    (folder / "config.json").write_text((TOOL_ROOT / "config.template.json").read_text(encoding="utf-8"), encoding="utf-8")
    out = mr.dispatch("levels", ["--models", "my-company-small-2,unplaced,claude-haiku-5-5"])
    assert out["config"]["exists"] and out["placed"]["my-company-small-2"]["level"] == "light"
    assert out["placed"]["unplaced"] is None and out["placed"]["claude-haiku-5-5"]["level"] == "light"


# -- a provider's own list ---------------------------------------------------------------------

class _Answer(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_an_openai_compatible_provider_is_asked_for_its_models(monkeypatch):
    seen = {}

    def opener(request, timeout):
        seen.update(url=request.full_url, auth=request.get_header("Authorization"))
        return _Answer(json.dumps({"data": [{"id": "gpt-6-luna"}, {"id": "gpt-6.2-sol"}, {}]}).encode())
    from tools._lib import creds
    monkeypatch.setattr(creds, "get_optional", lambda tool, name: "k")
    got = mr.models_of("openai", {"base_url": "https://api.example.com/v1/", "adapter": "openai_compat"}, opener=opener)
    assert got == ["gpt-6-luna", "gpt-6.2-sol"]
    assert seen == {"url": "https://api.example.com/v1/models", "auth": "Bearer k"}


def test_the_anthropic_api_is_asked_its_own_way(monkeypatch):
    seen = {}

    def opener(request, timeout):
        seen.update(url=request.full_url, key=request.get_header("X-api-key"), ver=request.get_header("Anthropic-version"))
        return _Answer(b'{"data": [{"id": "claude-haiku-5-5"}]}')
    from tools._lib import creds
    monkeypatch.setattr(creds, "get_optional", lambda tool, name: "k")
    mr.models_of("anthropic", {"base_url": "https://api.anthropic.com", "adapter": "claude_api", "auth_style": "api-key"}, opener=opener)
    assert seen == {"url": "https://api.anthropic.com/v1/models", "key": "k", "ver": "2023-06-01"}


def test_a_provider_that_does_not_answer_never_shows_the_key(monkeypatch):
    def opener(request, timeout):
        raise urllib.error.URLError("refused, Bearer SECRET")
    from tools._lib import creds
    monkeypatch.setattr(creds, "get_optional", lambda tool, name: "SECRET")
    with pytest.raises(mr.ProviderError) as e:
        mr.models_of("p", {"base_url": "https://x.example.com"}, opener=opener)
    assert "SECRET" not in str(e.value) and "--available" in str(e.value)


def test_a_provider_on_this_machine_is_a_local_server_and_is_not_asked(userdata):
    _providers(userdata, mine={"base_url": "http://127.0.0.1:8080/v1", "model": "qwen3:30b"})
    out = mr.dispatch("pick", ["--main-model", "qwen3:30b", "--provider", "mine", "--kind", "lookup"])
    assert out["mode"] == "inherit" and out["parallel"] == 1


def test_a_missing_provider_names_the_configured_ones(userdata):
    _providers(userdata, openai={"base_url": "https://x"})
    with pytest.raises(mr.UsageError, match="configured: openai"):
        mr.dispatch("pick", ["--main-model", "gpt-6.2-sol", "--provider", "nope", "--kind", "lookup"])


def test_errors_are_json_with_an_exit_code(capsys):
    with pytest.raises(SystemExit) as e:
        mr.main(["pick", "--main-model", "x"])
    assert e.value.code == 2 and json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_argument"
