from __future__ import annotations

from pathlib import Path

import pytest

from agents.procesio import knowledge


def test_topics_present():
    assert set(knowledge.topics()) == {
        "playbook", "best-practices", "visual-organization", "datastore",
        "scheduling", "environments", "reliability", "boundary",
        "forms", "forms-anatomy", "forms-code", "forms-dom", "forms-interaction",
        "forms-motion", "forms-process", "forms-deploy", "forms-pitfalls", "forms-redesign",
        "patterns", "patterns-processes", "patterns-forms", "patterns-integrations",
        "patterns-database", "patterns-optimizing",
        "process-config", "form-config", "webhook-config", "document-config",
        "datatype-config"}


def test_each_topic_loads_real_content():
    for t in knowledge.topics():
        doc = knowledge.load(t)
        assert doc["content"].strip(), f"{t} empty"
        # a path inside the repository, never the absolute one of the machine that answered
        assert not Path(doc["source"]).is_absolute() and "\\" not in doc["source"]
        assert (knowledge.REPO_ROOT / doc["source"]).exists()
        assert doc["topic"] == t


def test_all_excludes_the_form_chapters_but_keeps_their_index():
    """`topic=all` is a payload a run carries forward under a character budget. The
    form guide is ~100 KB across nine files; folding it in would evict the process
    guidance most callers asked for. The index is small and advertises the rest."""
    served = {d["topic"] for d in knowledge.load_all()}
    assert "forms" in served
    assert not [t for t in served if t.startswith(("forms-", "patterns-"))]
    assert "patterns" in served
    assert sum(len(d["content"]) for d in knowledge.load_all()) < 100_000


def test_the_form_chapters_are_reachable_one_at_a_time():
    for t in ("forms-anatomy", "forms-process", "forms-pitfalls"):
        assert knowledge.load(t)["content"].strip()


def test_the_form_index_names_the_chapters_a_caller_must_ask_for():
    """The index is the only form topic in `all`, so it has to be the map: a caller
    that lands there must learn the sub-topics exist without a second guess."""
    body = knowledge.load("forms")["content"]
    for chapter in ("ANATOMY", "PROCESS-INTEGRATION", "PITFALLS"):
        assert chapter in body


def test_the_process_integration_chapter_carries_the_map_row_contract():
    """This is the fact the gap actually cost: a RUN_PROCESS map row's two sides are
    objects with DIFFERENT shapes, and the form side's path is a four-GUID chain, not
    a readable pseudo-path. If this ever stops being served, the guide is not doing
    the one job it was registered for."""
    body = knowledge.load("forms-process")["content"]
    assert "inputMap" in body and "outputMap" in body
    assert "11223344-5566-7788-99aa-aabbccddeeff" in body       # the FIELDS_NS constant
    assert "isList" in body                                      # the row object shape


def test_a_config_topic_serves_the_schema_and_a_config_that_works():
    """A whole-definition writer takes one `config` object. A caller that reaches it through
    a named tool sees a bare object, so this topic is the only place it can read the shape.
    Served from the files the component validates and tests against, never from a copy."""
    import json
    from tools.procesio.dto import framework, registry
    for topic, name in (("process-config", "process"), ("form-config", "form")):
        component = registry.all_components()[name]
        shape = knowledge.config_shape(topic)
        assert shape["schema"] == component.load_schema()
        framework.validate_config(component, shape["example"])     # the example is accepted
        content = knowledge.load(topic)["content"]
        assert json.dumps(shape["schema"], ensure_ascii=False, separators=(",", ":")) in content
        assert json.dumps(shape["example"], ensure_ascii=False, indent=2) in content
        assert "NOT the object that reading" in content


def test_the_process_config_topic_names_the_properties_a_caller_guesses_wrong():
    """The guesses measured without it: `name` for the title, `data_type` / `dataType` for a
    variable's type, `is_list` for isList, an action without its id."""
    schema = knowledge.config_shape("process-config")["schema"]
    assert schema["required"] == ["title"] and schema["additionalProperties"] is False
    variable, action = schema["$defs"]["variable"], schema["$defs"]["action"]
    assert {"name", "type", "isList", "direction"} <= set(variable["properties"])
    assert variable["additionalProperties"] is False
    assert action["required"] == ["id", "action"]


def test_all_leaves_the_config_shapes_out():
    assert not {d["topic"] for d in knowledge.load_all()} & set(knowledge.CONFIG_TOPICS)


def test_unknown_topic_raises():
    with pytest.raises(KeyError):
        knowledge.load("nope")


def test_implementation_patterns_carry_no_workspace_data():
    """Hard rule 10: the patterns are framework files read by other teams. They were
    distilled from one client's workspace, so guard the obvious leaks: GUIDs, e-mail
    addresses and connection strings."""
    import re
    for t in ("patterns", "patterns-processes", "patterns-forms", "patterns-integrations",
              "patterns-database", "patterns-optimizing", "forms-redesign"):
        text = knowledge.load(t)["content"]
        assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text), t
        assert not re.search(r"[\w.-]+@[\w-]+\.[a-z]{2,}", text), t
        assert not re.search(r"(?i)password\s*=|pwd=\w", text), t


# --- reading a topic by section ----------------------------------------------------------------

_DOC = """# Title

Intro line.

## First

alpha

```
## not a heading
```

## Second: recipes

beta

### Recipe one

one

### Recipe two

two
"""


def test_sections_split_on_headings_and_skip_code_fences():
    intro, found = knowledge.sections(_DOC)
    assert intro.startswith("# Title") and "Intro line." in intro
    assert [(s["id"], s["title"]) for s in found] == [("1", "First"), ("2", "Second: recipes")]
    assert "## not a heading" in found[0]["text"]
    assert [(p["id"], p["title"]) for p in found[1]["parts"]] == [("2.1", "Recipe one"),
                                                                 ("2.2", "Recipe two")]
    assert intro + "".join(s["text"] for s in found) == _DOC        # nothing lost, nothing twice


def test_pick_by_number_by_part_and_by_heading_text():
    assert [s["id"] for s in knowledge.pick(_DOC, "2, 1")] == ["2", "1"]
    (part,) = knowledge.pick(_DOC, "2.2")
    assert part["text"].startswith("### Recipe two") and "one" not in part["text"]
    assert knowledge.pick(_DOC, "recipes")[0]["id"] == "2"
    with pytest.raises(KeyError):
        knowledge.pick(_DOC, "9")
    assert knowledge.pick(_DOC, "Recipe")[0]["id"] == "2"       # a section and its own parts
    with pytest.raises(KeyError, match="4 headings"):
        knowledge.pick(_DOC, "r")


def test_every_topic_splits_without_losing_a_byte():
    for t in knowledge.topics():
        content = knowledge.load(t)["content"]
        intro, found = knowledge.sections(content)
        assert intro + "".join(s["text"] for s in found) == content, t
        for sec in found:
            if sec["parts"]:
                assert sec["text"].endswith("".join(p["text"] for p in sec["parts"])), (t, sec["id"])


def test_no_part_a_caller_can_ask_for_is_larger_than_a_chapter_used_to_be():
    """The point of sections: the largest piece a caller must take in one answer. Measured
    before sections existed, the largest topic was 70 KB."""
    worst = 0
    for t in knowledge.topics():
        for row in knowledge.outline(knowledge.load(t)["content"])["sections"]:
            worst = max([worst] + ([p["bytes"] for p in row["parts"]] if row.get("parts")
                                   else [row["bytes"]]))
    assert worst < 16_000, worst


def _run(**kw):
    import argparse
    from agents.procesio.handlers import guidance
    base = {"topic": "all", "section": None, "outline": False, "outline_over": None}
    return guidance._guidance(argparse.Namespace(**{**base, **kw}))


def test_the_action_serves_an_outline_then_the_sections_asked_for():
    mapped = _run(topic="forms-pitfalls", outline=True)
    assert "content" not in mapped and mapped["bytes"] > 60_000
    assert mapped["sections"] and "section" in mapped["hint"]
    first = mapped["sections"][0]["section"]
    doc = _run(topic="forms-pitfalls", section=first)
    assert doc["sections"][0]["section"] == first
    assert len(doc["content"].encode()) < mapped["bytes"]


def test_outline_over_maps_only_the_topics_larger_than_the_limit():
    assert "content" not in _run(topic="forms-pitfalls", outline_over=30_000)
    assert "content" in _run(topic="forms", outline_over=30_000)
    assert "content" in _run(topic="forms-pitfalls", outline_over=30_000, section="1")


def test_a_section_that_does_not_exist_answers_with_the_ones_that_do():
    from agents._lib.errors import AgentError
    with pytest.raises(AgentError) as e:
        _run(topic="forms", section="99")
    assert e.value.code == "unknown_section"
    with pytest.raises(AgentError):
        _run(topic="all", outline=True)
