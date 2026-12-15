"""guidance action - serve the agent's knowledge base (the build-and-test
playbook, best practices, and the tool-vs-agent boundary) from one
registry-discoverable place. The methodology is loaded, never re-derived.
"""
from __future__ import annotations

import argparse

from agents._lib.actiondef import ActionDef
from agents._lib.errors import AgentError
from agents.procesio import knowledge


_OUTLINE_HINT = ("This is the map of the topic, not its content. Ask again with section set to "
                 "the numbers you need (several separated by commas, for example 2,5.1).")


def _outline(doc: dict) -> dict:
    return {**{k: v for k, v in doc.items() if k != "content"},
            **knowledge.outline(doc["content"]), "hint": _OUTLINE_HINT}


def _guidance(args) -> dict:
    section = (getattr(args, "section", None) or "").strip()
    wants_outline = bool(getattr(args, "outline", False))
    outline_over = getattr(args, "outline_over", None)
    if args.topic == "all":
        if section or wants_outline:
            raise AgentError("invalid_argument",
                             "section and outline read ONE topic: name it with topic",
                             {"known": knowledge.topics()})
        return {"topics": knowledge.topics(), "sections": knowledge.load_all()}
    try:
        doc = knowledge.load(args.topic)
    except (KeyError, FileNotFoundError) as e:
        raise AgentError("unknown_topic", str(e),
                         {"known": knowledge.topics() + ["all"]})
    if section:
        try:
            picked = knowledge.pick(doc["content"], section)
        except KeyError as e:
            raise AgentError("unknown_section", f"{args.topic}: {e.args[0]}",
                             {"sections": knowledge.outline(doc["content"])["sections"]})
        return {**doc, "sections": [{"section": sec["id"], "title": sec["title"]} for sec in picked],
                "content": "\n".join(sec["text"] for sec in picked)}
    if wants_outline:
        return _outline(doc)
    if outline_over and len(doc["content"].encode("utf-8")) > outline_over:
        # A topic with no sections has no map to give: then it is served whole.
        mapped = _outline(doc)
        if mapped["sections"]:
            return mapped
    return doc


def _args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--topic", default="all",
                   help="playbook | best-practices | visual-organization | datastore | "
                        "scheduling | environments | boundary | all (default all); "
                        "process-config | form-config | webhook-config | document-config | "
                        "datatype-config for the shape of a writer's config")
    p.add_argument("--section",
                   help="read only these sections of the topic: numbers from its outline "
                        "(3, or 3.2 for a part of section 3), several separated by commas, or "
                        "a piece of one heading's text")
    p.add_argument("--outline", action="store_true",
                   help="the map of the topic in place of its content: the introduction, and "
                        "each section's number, title and size in bytes")
    p.add_argument("--outline-over", dest="outline_over", type=int,
                   help="answer with the outline in place of the content when the topic is "
                        "larger than this many bytes and no section was named. For a caller "
                        "whose context is limited: the largest topics run to tens of kilobytes")


ACTIONS = {
    "guidance": ActionDef(
        func=_guidance, add_args=_args,
        description="Serve the build-and-test playbook + best practices (the agent's "
                    "knowledge base). --topic playbook|best-practices|"
                    "visual-organization|boundary|all. --outline for a topic's sections, "
                    "--section to read only some of them."),
}
