"""Which model a sub-agent runs on: never above the main thread, light only on clear evidence."""
from __future__ import annotations

import json

import pytest

from tools._lib import modelpolicy as mp

CLAUDE = {"light": "claude-haiku-5-5", "standard": "claude-sonnet-5-5", "strong": "claude-opus-5-5",
          "frontier": "claude-fable-5-2"}
OPENAI = ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-5.6-luna",
          "gpt-6.3-astra-healthcare", "gpt-4o-mini-transcribe", "gpt-5-search-api", "text-embedding-3-large"]


# -- the scale ---------------------------------------------------------------------------------

@pytest.mark.parametrize("model, level", [
    *[(m, lv) for lv, m in CLAUDE.items()], ("us.anthropic.claude-sonnet-5-5-v1:0", "standard"),
    ("openai/gpt-6.2-sol", "standard"), ("gpt-6-luna", "light"), ("gpt-6.1-terra", "standard"),
    ("gpt-6.3-astra", "strong"), ("gpt-5.4-nano-2026-03-17", "light"), ("gpt-5.4-mini", "light"),
    ("gpt-5.5-pro", "frontier"), ("gpt-4o-mini", "light"), ("gpt-4o", "standard"),
    ("gemini-3-flash", "light"), ("mistral-large-latest", "strong"),
    ("qwen3:8b", "light"), ("llama-3.3-70b-instruct", "strong"), ("gemma-3-27b-it", "standard")])
def test_where_a_model_sits(model, level):
    assert mp.place(model).level == level


@pytest.mark.parametrize("model", ["", None, "glm-5.3-flash", "my-company-model", "unknown"])
def test_a_model_no_family_matches_is_not_guessed(model):
    assert mp.place(model) is None


# -- the ceiling -------------------------------------------------------------------------------

@pytest.mark.parametrize("main", CLAUDE.values())
@pytest.mark.parametrize("kind", [k for k, lv in mp.KINDS.items() if lv])
def test_no_choice_is_ever_above_the_main_thread(main, kind):
    out = mp.pick(main, kind=kind, host="claude-code")
    assert mp.place(out["model"]).rank <= mp.place(main).rank
    assert out["escalate_to"] is None or mp.place(out["escalate_to"]).rank <= mp.place(main).rank


@pytest.mark.parametrize("main", OPENAI[:6])
@pytest.mark.parametrize("kind", ["lookup", "implement", "review"])
def test_no_choice_from_a_list_is_above_the_main_thread_or_a_special_model(main, kind):
    out = mp.pick(main, kind=kind, available=OPENAI)
    assert mp.place(out["model"]).rank <= mp.place(main).rank
    assert not mp._SPECIAL.search(out["model"])


@pytest.mark.parametrize("kind, expected", [("lookup", "haiku"), ("run", "haiku"), ("implement", "sonnet"),
                                            ("analyze", "sonnet"), ("review", "opus"), ("design", "opus")])
def test_what_an_opus_session_launches(kind, expected):
    assert mp.pick(CLAUDE["strong"], kind=kind)["model"] == expected


def test_a_light_main_thread_says_when_the_work_is_above_it():
    out = mp.pick(CLAUDE["light"], kind="review")
    assert out["model"] == "haiku" and out["mode"] == "same" and "check its answer here" in out["why"]


def test_openai_takes_the_newest_of_the_level():
    assert mp.pick("gpt-6.3-astra", kind="implement", available=OPENAI)["model"] == "gpt-6.2-sol"
    assert mp.pick("gpt-6.3-astra", kind="lookup", available=OPENAI)["model"] == "gpt-6-luna"
    assert mp.pick("gpt-6.3-astra", kind="review", available=OPENAI)["model"] == "gpt-6.3-astra"


def test_an_older_generation_still_on_sale_is_not_taken():
    """What one OpenAI account really lists (2026-12): gpt-5.4-mini and gpt-5.5 sit higher in their
    families than gpt-6-luna and the current line, and are a generation behind it."""
    offered = ["gpt-5.4-nano", "gpt-5.3-codex", "gpt-5.4-mini", "gpt-5.4", "gpt-5.5-2026-04-23", "gpt-5.5",
               "gpt-5.6-luna", "gpt-5.6-sol", "gpt-6-luna", "gpt-6-luna-healthcare", "gpt-6.1-terra",
               "gpt-6.2-sol", "gpt-6-astra", "gpt-6.3-astra"]
    light = mp.pick("gpt-6.3-astra", kind="run", available=offered)
    assert (light["model"], light["escalate_to"]) == ("gpt-6-luna", "gpt-6.1-terra")
    standard = mp.pick("gpt-6.3-astra", kind="implement", available=offered)
    assert (standard["model"], standard["escalate_to"]) == ("gpt-6.2-sol", "gpt-6.3-astra")
    assert mp.pick("gpt-6.3-astra", kind="review", available=offered)["model"] == "gpt-6.3-astra"


def test_the_plain_id_comes_before_its_dated_copy():
    out = mp.pick("gpt-6.3-astra", kind="extract", available=["gpt-5.4-nano-2026-03-17", "gpt-5.4-nano"])
    assert out["model"] == "gpt-5.4-nano"


def test_a_missing_level_goes_up_to_the_next_one_not_down():
    out = mp.pick("gpt-6.3-astra", kind="implement", available=["gpt-6-luna", "gpt-6.3-astra"])
    assert out["model"] == "gpt-6.3-astra" and out["mode"] == "same"


def test_escalation_is_one_model_up():
    assert mp.pick(CLAUDE["strong"], kind="lookup")["escalate_to"] == "sonnet"
    assert mp.pick(CLAUDE["strong"], kind="implement")["escalate_to"] == "opus"
    assert mp.pick(CLAUDE["strong"], kind="review")["escalate_to"] is None


# -- when nothing is chosen --------------------------------------------------------------------

def test_an_unknown_main_model_is_inherited():
    out = mp.pick("glm-5.3-flash", kind="lookup")
    assert out["mode"] == "inherit" and out["model"] == "glm-5.3-flash" and mp.host_params("claude-code", out) is None


def test_a_vendor_whose_models_are_not_known_inherits_and_asks_for_the_list():
    out = mp.pick("gpt-6.2-sol", kind="lookup")
    assert out["mode"] == "needs-list" and out["model"] == "gpt-6.2-sol" and "--available" in out["why"]


@pytest.mark.parametrize("host", mp.MCP_CLIENTS)
def test_a_client_that_owns_the_model_gets_advice_and_no_model(host):
    out = mp.pick(CLAUDE["strong"], kind="implement", host=host)
    assert out["launch"] is False and out["mode"] == "host-managed" and out["model"] is None


def test_a_local_server_keeps_its_loaded_model_and_one_agent_at_a_time():
    out = mp.pick("qwen3:30b", kind="lookup", host="ollama", available=["qwen3:4b", "qwen3:30b"])
    assert out["model"] == "qwen3:30b" and out["parallel"] == 1


def test_a_handful_of_calls_and_a_decision_stay_here():
    assert mp.pick(CLAUDE["strong"], kind="lookup", tool_calls=3)["mode"] == "inline"
    assert mp.pick(CLAUDE["strong"], kind="lookup", tool_calls=30)["launch"]
    assert mp.pick(CLAUDE["strong"], kind="decide")["mode"] == "main-thread"


def test_an_unknown_kind_is_refused():
    with pytest.raises(ValueError, match="unknown kind"):
        mp.pick(CLAUDE["strong"], kind="magic")


# -- reading a task ----------------------------------------------------------------------------

@pytest.mark.parametrize("title, kind", [
    ("Find where webhooks are created", "lookup"), ("List the changed files", "lookup"),
    ("Run the test suite", "run"), ("Extract the invoice numbers from these files", "extract"),
    ("Găsește fișierele care citesc configurația", "lookup"), ("Rulează testele", "run"),
    ("Review the diff", "review"), ("Security audit of the login", "review"),
    ("Root cause of the flaky upload", "debug"), ("De ce pică exportul", "debug"),
    ("Architecture options for the queue", "design"),
    ("Analyze Web-Api release", "analyze"), ("Implement audit log actions", "analyze"),
    ("Update stale platform notes", "analyze"), ("Scrie testele pentru export", "analyze")])
def test_a_title_says_what_kind_of_work_it_is(title, kind):
    assert mp.classify(None, title)[0] == kind


@pytest.mark.parametrize("prompt", [
    "Find the path of the file named build-router.py. Reply with the path only.",
    "List the files under src/write/ and tools/plan.", "Count the rows of update.log and fix_list.txt."])
def test_a_verb_inside_a_file_name_is_not_a_request(prompt):
    assert mp.classify(prompt, prompt)[0] == "lookup"


@pytest.mark.parametrize("title, prompt", [
    ("Find the webhook code", "Find the webhook code and fix the retry."),
    ("Find the webhook code", "Find the webhook code, then fix."),
    ("List the endpoints", "List the endpoints, then explain which ones break older clients."),
    ("Check whether notes are current", "Check whether the notes are current and update the stale ones."),
    ("Caută endpoint-urile", "Caută endpoint-urile și analizează ce s-a schimbat.")])
def test_a_light_title_over_heavier_work_is_not_light(title, prompt):
    assert mp.KINDS[mp.classify(prompt, title)[0]] == "standard"


# -- the user's own changes --------------------------------------------------------------------

def test_the_config_places_a_model_and_moves_a_kind(tmp_path):
    f = tmp_path / "config.json"
    f.write_text(json.dumps({"families": [{"match": "acme-small", "provider": "acme", "level": "light"},
                                          {"match": "acme-big", "provider": "acme", "level": "strong"}],
                             "kinds": {"lookup": "standard", "review": "nonsense"}}), encoding="utf-8")
    o = mp.load_overrides(f)
    offer = ["acme-small-1", "acme-big-1"]
    assert mp.pick("acme-big-1", kind="extract", available=offer, overrides=o)["model"] == "acme-small-1"
    assert mp.pick("acme-big-1", kind="lookup", available=offer, overrides=o)["model"] == "acme-big-1"
    assert mp.pick(CLAUDE["strong"], kind="review", overrides=o)["model"] == "opus"     # a bad level is ignored


@pytest.mark.parametrize("text", ["", "{not json", "[]"])
def test_an_unreadable_config_changes_nothing(tmp_path, text):
    f = tmp_path / "c.json"; f.write_text(text, encoding="utf-8")
    assert not (mp.load_overrides(f) or {}).get("families")
    assert mp.load_overrides(tmp_path / "missing.json") == {}


# -- what each host is given -------------------------------------------------------------------

def test_the_launch_parameter_in_the_hosts_words():
    out = mp.pick(CLAUDE["strong"], kind="implement")
    assert mp.host_params("claude-code", out) == {"tool": "Agent", "params": {"model": "sonnet"}}
    gpt = mp.pick("gpt-6.3-astra", kind="lookup", available=OPENAI)
    assert mp.host_params("codex", gpt) == {"config": {"model": "gpt-6-luna", "model_reasoning_effort": "low"}}
    assert mp.host_params("opencode", gpt) == {"agent": {"model": "openai/gpt-6-luna"}}
    assert mp.host_params("llm", gpt)["run"][-1] == "gpt-6-luna"


def test_the_module_needs_nothing_installed():
    """The hook imports it with any Python: standard library only."""
    import ast
    tree = ast.parse(open(mp.__file__, encoding="utf-8").read())
    names = {(n.module or "") if isinstance(n, ast.ImportFrom) else a.name
             for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
             for a in (n.names if isinstance(n, ast.Import) else [n])
             if isinstance(n, ast.ImportFrom) or a.name}
    assert names <= {"__future__", "json", "re", "dataclasses"}
