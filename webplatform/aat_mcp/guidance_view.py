"""The build guidance, as the caller of ONE declared surface reads it.

The guidance topics were written for the command line: they name actions (`form-create`), their
flags (`--dry-run`) and the scripts that run them. A caller that has only named tools cannot
call any of those. It reads `form-create`, looks for a tool of that name, and finds none.

This module rewrites a topic for a surface, from that surface's own declaration:

  - an action that a named tool runs is written as the tool (`procesio_create_form`), and a
    flag the tool offers as its argument (`dry_run`);
  - a script line that runs such an action becomes the tool and its arguments;
  - an action no tool of the surface runs stays as it is written, and the note put at the top
    of the topic lists every such name, so the caller knows not to look for it.

Nothing here is a copy of the guidance or of the tool list: the text comes from the topic, the
names from the declaration and the registry. It changes how a topic reads, never what it says.

Only code is rewritten: an inline code span, and a script line inside a code block. A name in
running prose is left alone, because an action name there is also an English word.
"""
from __future__ import annotations

import re

# An agent action whose name is also a word the guidance uses for something else (a field, a
# column). It is read as an action only where a script line runs it.
_AMBIGUOUS = frozenset({"status"})

_FENCE = re.compile(r"^\s*(```|~~~)")
_SPAN = re.compile(r"`([^`\n]+)`")
# python scripts/run-tool.py <tool> <action> ...   (the `python` is optional)
_SCRIPT = re.compile(r"(?:python3?\s+)?scripts/run-(tool|agent)\.py\s+([\w-]+)\s+([\w-]+)")
_FLAG = re.compile(r"(?<![\w-])--([a-z][\w-]*)")


class Names:
    """What the surface calls the actions of one tool and of the agent beside it.

    `declaration` is the surface served. `tool` / `agent` name the two the guidance is about.
    `tool_actions` and `agent_actions` are every action each of them has, served or not: a name
    is only read as an action when it is one."""

    def __init__(self, declaration: dict, *, tool: str, agent: str,
                 tool_actions, agent_actions):
        self.tool, self.agent = tool, agent
        self.tool_actions = frozenset(tool_actions)
        self.agent_actions = frozenset(agent_actions)
        self.by_tool: dict[str, dict] = {}
        self.by_agent: dict[str, dict] = {}
        for spec in declaration["tools"]:
            target = spec["target"]
            if target.get("tool") == tool:
                self.by_tool.setdefault(target.get("action"), spec)
            elif target.get("agent") == agent:
                self.by_agent.setdefault(target.get("action"), spec)
        self._common = {(v or {}).get("flag"): k
                        for k, v in (declaration.get("common_args") or {}).items()}

    def spec_of(self, kind: str, action: str) -> dict | None:
        return (self.by_tool if kind == "tool" else self.by_agent).get(action)

    def arguments(self, spec: dict) -> dict:
        """{flag: the argument a caller of `spec` passes for it}."""
        out = {a["flag"]: (a.get("expose") or a["flag"].replace("-", "_"))
               for a in spec.get("args") or []}
        for key in spec.get("common") or []:
            flag = next((f for f, k in self._common.items() if k == key), None)
            if flag:
                out[flag] = key
        return out


def _with_arguments(text: str, names: Names, spec: dict) -> str:
    """`text` with each flag the tool offers written as the tool's argument. A flag the tool
    does not offer keeps its two dashes: that is how the note at the top tells them apart."""
    offered = names.arguments(spec)
    return _FLAG.sub(lambda m: offered.get(m.group(1), m.group(0)), text)


def _leading_action(text: str, names: Names) -> tuple[str, str] | None:
    """(kind, action) when `text` starts with an action name: the whole text, or the name
    followed by a space."""
    head = text.split(" ", 1)[0]
    if head in names.tool_actions and "-" in head:
        return "tool", head
    if head in names.agent_actions and head not in _AMBIGUOUS:
        # a one-word agent action: only as the whole span, or with a flag after it
        rest = text[len(head):]
        if not rest or rest.startswith(" --") or head in names.by_agent:
            return "agent", head
    return None


def _rewrite_command(text: str, names: Names, missing: set) -> tuple[str, dict | None] | None:
    """A script line as this surface runs it: (the text, the tool's spec), or None when `text`
    holds no script line. The spec is None for a command this surface cannot run."""
    m = _SCRIPT.search(text)
    if m is None:
        return None
    kind, who, action = m.group(1), m.group(2), m.group(3)
    ours = who == (names.tool if kind == "tool" else names.agent)
    spec = names.spec_of(kind, action) if ours else None
    if spec is None:
        known = names.tool_actions if kind == "tool" else names.agent_actions
        if not ours:
            missing.add(f"{who} {action}")
        elif action in known:
            missing.add(action)
        return text, None
    rest = _with_arguments(text[m.end():], names, spec)
    return text[:m.start()] + spec["name"] + rest, spec


def _rewrite_span(text: str, names: Names, missing: set) -> str:
    command = _rewrite_command(text, names, missing)
    if command is not None:
        return command[0]
    found = _leading_action(text, names)
    if found is None:
        return text
    kind, action = found
    spec = names.spec_of(kind, action)
    if spec is None:
        missing.add(action)
        return text
    return spec["name"] + _with_arguments(text[len(action):], names, spec)


def _note(missing: set) -> str:
    lines = [
        "> **Reading this guide on this server.** It was written for PROCESIO's command-line "
        "tool. Here the actions are tools: where the guide named an action that a tool runs, "
        "this text names the tool (for example `procesio_create_form`), followed by its "
        "arguments without dashes (`dry_run`). An argument still written with two dashes "
        "(`--out`) is not offered here. A path to a file (`tools/...`, `scripts/...`) is a file "
        "of the command-line tool, which you cannot open: use the guidance topics instead.",
    ]
    if missing:
        lines += [
            ">",
            "> **Not offered on this server:** " + ", ".join(f"`{n}`" for n in sorted(missing))
            + ". Do not look for a tool with one of these names. When a step needs one, skip "
              "it, do what the tools here can do, and tell the user which step is left for "
              "PROCESIO itself or for the command-line tool.",
        ]
    return "\n".join(lines) + "\n\n"


def render(content: str, names: Names) -> str:
    """`content` (one guidance topic, or a part of one) rewritten for the surface, with the
    note at its top. A text that names no action comes back unchanged, without a note."""
    if not isinstance(content, str) or not content:
        return content
    missing: set = set()
    out: list[str] = []
    fenced = False
    running: dict | None = None          # the tool of a script line that continues on the next
    changed = False
    for line in content.splitlines(keepends=True):
        if _FENCE.match(line):
            fenced, running = not fenced, None
            out.append(line)
            continue
        if fenced:
            new = line
            if running is not None:
                new = _with_arguments(line, names, running)
            else:
                command = _rewrite_command(line, names, missing)
                if command is not None:
                    new, running = command
            if not line.rstrip().endswith("\\"):
                running = None
        else:
            new = _SPAN.sub(lambda m: "`" + _rewrite_span(m.group(1), names, missing) + "`", line)
        changed = changed or new != line
        out.append(new)
    if not changed and not missing:
        return content
    return _note(missing) + "".join(out)
