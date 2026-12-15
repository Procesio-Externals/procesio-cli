"""Which model a sub-agent runs on: the cheapest one that does the task well, never above the
model of the main thread.

Standard library only, because a Claude Code hook imports it with whatever Python the machine has.
Nothing here calls a model or the network: the same input gives the same answer.

The four levels are what the choice is about; model names only map to them:

    light      a checkable answer: find, list, extract, run and report
    standard   reading a subsystem, writing code and tests
    strong     review, design, a cause nobody sees yet
    frontier   nothing asks for it; a main thread on it lowers everything else to strong at most

Names are matched by family, so a new version of a family needs no release. A name no family
matches is never guessed: the sub-agent inherits the main thread's model. The user's own levels go
in `config/model-router/config.json` (`families`, `kinds`, `text`), read by `load_overrides`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

LEVELS = ("light", "standard", "strong", "frontier")
_FLOOR = {"light": 0, "standard": 20, "strong": 35, "frontier": 50}

# (pattern on the lower-cased id, provider, rank, alias). First match wins. The rank orders models
# inside one provider and places them on a level; it says nothing about one vendor against another.
# OpenAI: their models page, 2026-12, gives Astra as the flagship, Sol as the one for everyday
# coding and agents, Terra and Luna as the efficient ones, with prices in that order.
FAMILIES: list[tuple[str, str, int, str]] = [
    (r"haiku", "anthropic", 10, "haiku"),
    (r"sonnet", "anthropic", 30, "sonnet"),
    (r"opus", "anthropic", 40, "opus"),
    (r"fable", "anthropic", 50, "fable"),
    (r"gpt-[\d.]+-nano", "openai", 6, ""),
    (r"gpt-[\d.]+-luna", "openai", 10, ""),
    (r"gpt-(?:[\d.]+o?)-mini|\bo\d-mini", "openai", 12, ""),
    (r"gpt-[\d.]+-terra", "openai", 22, ""),
    (r"gpt-[\d.]+-sol", "openai", 30, ""),
    (r"gpt-[\d.]+-astra", "openai", 45, ""),
    (r"gpt-[\d.]+-pro", "openai", 50, ""),
    (r"gpt-[\d.]+-codex", "openai", 36, ""),
    (r"gpt-4(?:o|\.1|\.5)?\b", "openai", 24, ""),
    (r"gpt-[\d.]+(?:-\d{4}-\d\d-\d\d)?$", "openai", 36, ""),
    (r"gemini-[\d.]+-flash-lite", "google", 8, ""),
    (r"gemini-[\d.]+-flash", "google", 18, ""),
    (r"gemini-[\d.]+-pro", "google", 40, ""),
    (r"ministral|mistral-small", "mistral", 12, ""),
    (r"mistral-medium", "mistral", 28, ""),
    (r"mistral-large", "mistral", 38, ""),
]
# Ids that are not a general text model, or that a vendor sells for one field only. Never chosen;
# a main thread on one is still placed by its family.
_SPECIAL = re.compile(r"audio|realtime|transcri|tts|image|embed|moderation|search|whisper|vision-only|"
                      r"healthcare|guard|rerank|dall-e|sora")
_SNAPSHOT = re.compile(r"-\d{4}-\d\d-\d\d$|-\d{8}$")
# open-weight models say their size: `qwen3:8b`, `llama-3.3-70b-instruct`
_SIZE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)b\b")

# vendors whose version numbers run across all their families
_ONE_LINE = ("anthropic", "openai", "google")

# kind -> level. `None` means the main thread does it itself.
KINDS: dict[str, str | None] = {
    "lookup": "light", "extract": "light", "run": "light",
    "explore": "standard", "summarize": "standard", "edit": "standard", "implement": "standard",
    "analyze": "standard",
    "review": "strong", "design": "strong", "debug": "strong",
    "decide": None,
}
DEFAULT_KIND = "analyze"
# At or below this many calls an agent costs more than it saves: it reads its context from zero.
# Measured in Claude Code, 2026-12-15: an agent that made ONE call used about 100,000 tokens.
INLINE_CALLS = 5

# Hosts where somebody else starts the agents and owns the model.
MCP_CLIENTS = ("mcp", "mcp-client", "live-intelligence", "chatgpt", "claude-ai", "claude-desktop", "jira")
LOCAL_HOSTS = ("local", "ollama", "llama.cpp", "lm-studio", "vllm")

# Evidence in words, English and Romanian. Strong words win over light ones, and light needs the
# text to hold none of the heavier ones: a wrong "light" lowers quality where nobody looks.
TEXT = {
    "strong": {
        "review": r"\b(?:code |security |peer )?review(?:er)?\b|adversarial|red[- ]team|find (?:bugs|flaws|holes)"
                  r"|security (?:audit|check)|\brevizui|verific\w* critic|caut\w* (?:bug|greșel|gresel)",
        "design": r"\barchitect|\bdesign (?:a|an|the|how|options)|trade-?offs?\b|\barhitectur|\bproiecteaz",
        "debug": r"root cause|why (?:does|is|did|do)\b|\bflaky\b|race condition|deadlock|\bdebug|\bcauza\b|\bde ce\b",
    },
    # verbs that ask for work: not their participles ("find where it is created" is a lookup) and not a
    # piece of a name or a path (`build-router.py`, `src/write/`)
    "heavy": r"(?<![\w./\\-])(?:implement|write|fix|refactor|build|create|change|update|add|migrate|analy[sz]e|audit|investigate"
             r"|compare|evaluate|assess|explain|summari[sz]e|judge|plan|decide|propose|recommend"
             r"|implementing|writing|fixing|refactoring|building|creating|analy[sz]ing)(?![\w/\\-]|\.\w)"
             r"|\b(?:implementeaz|scrie|repar[aă]|corecteaz|construi|creeaz|modific[aă]|adaug|analizeaz|evalueaz|compar[aă]"
             r"|explic|rezum|propune|recomand|decide)",
    "light": {
        "run": r"^\W*(?:run|re-?run|execute) (?:the |all )?(?:\w+ )?(?:tests?|suite|lint|build|checks?)\b"
               r"|^\W*ruleaz\w* (?:testele|suita)",
        "extract": r"^\W*(?:extract|pull out|collect|copy out|parse)\b|^\W*extrage",
        "lookup": r"^\W*(?:find|locate|look ?up|list|count|check (?:if|whether|that)|get|grep|search for|which|where)\b"
                  r"|^\W*(?:găsește|gaseste|caută|cauta|listeaz|număr|numar|verific\w* dac|unde)",
    },
}


@dataclass(frozen=True)
class Placed:
    """A model id on the scale."""
    id: str
    provider: str
    rank: int
    alias: str = ""

    @property
    def level(self) -> str:
        return level_of(self.rank)


def level_of(rank: int) -> str:
    return [lv for lv in LEVELS if rank >= _FLOOR[lv]][-1]


def _short(model_id: str) -> str:
    """The id without a vendor path or a cloud prefix: `openai/gpt-6.2-sol`, `us.anthropic.claude-...`."""
    return str(model_id).strip().lower().rsplit("/", 1)[-1]


def place(model_id: str | None, families=None) -> Placed | None:
    """Where a model sits, or None when no family matches. Never a guess."""
    name = _short(model_id or "")
    if not name:
        return None
    for pattern, provider, rank, alias in [*(families or []), *FAMILIES]:
        if re.search(pattern, name):
            return Placed(str(model_id).strip(), provider, int(rank), alias)
    size = _SIZE.search(name)
    if size:
        billions = float(size.group(1))
        return Placed(str(model_id).strip(), "open-weights", 10 if billions < 15 else 25 if billions < 70 else 36)
    return None


def _version(model_id: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", _SNAPSHOT.sub("", _short(model_id)))[:3])


def classify(text: str | None, lead: str | None = None) -> tuple[str, str]:
    """(kind, why) of a task described in words. `lead` is its one-line title, when there is one.
    What is not clearly light or strong is standard work."""
    title = (lead if lead is not None else str(text or "")[:160]).strip().lower()
    body = f"{title}\n{str(text or '')[:1500].lower()}"
    for kind, pattern in TEXT["strong"].items():
        if re.search(pattern, title):
            return kind, f"the title asks for {kind}"
    if not re.search(TEXT["heavy"], body):
        for kind, pattern in TEXT["light"].items():
            if re.search(pattern, title):
                return kind, f"a {kind} with a checkable answer, and nothing heavier in the text"
    return DEFAULT_KIND, "nothing says clearly that it is a lookup or a review"


def load_overrides(path) -> dict:
    """The user's config, or {} when there is none or it cannot be read."""
    try:
        data = json.loads(open(path, encoding="utf-8").read())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    families = []
    for row in data.get("families") or []:
        level = str(row.get("level") or "")
        if row.get("match") and level in LEVELS:
            families.append((str(row["match"]).lower(), str(row.get("provider") or "custom"),
                             int(row.get("rank") or _FLOOR[level] + 5), str(row.get("alias") or "")))
    kinds = {k: v for k, v in (data.get("kinds") or {}).items() if v in LEVELS}
    return {"families": families, "kinds": kinds, "enabled": data.get("enabled", True) is not False}


def _answer(**kw) -> dict:
    base = {"launch": True, "model": None, "level": None, "kind": None, "ceiling": None,
            "escalate_to": None, "why": ""}
    return {**base, **kw}


def _generation(m: Placed) -> int:
    """The major version, for a vendor that numbers its whole line together. Open-weight models come
    from many vendors, so their numbers say nothing about each other."""
    version = _version(m.id)
    return version[0] if version and m.provider in _ONE_LINE else 0


def _choose(want: str, main: Placed, offered: list[Placed]) -> Placed | None:
    """The model for level `want` among `offered`: the best of that level, else the nearest above
    it, never above the main thread. None when nothing offered is a better choice than the main
    thread's own model."""
    eligible = [m for m in offered if m.rank <= main.rank]
    for level in LEVELS[LEVELS.index(want):]:
        at = [m for m in eligible if m.level == level]
        if at:
            # a provider keeps old models on sale, so its newest generation goes first (gpt-6-luna
            # before gpt-5.4-mini); then the better family, its newest version, and the plain id
            # before a dated copy of it
            return max(at, key=lambda m: (_generation(m), m.rank, _version(m.id), not _SNAPSHOT.search(_short(m.id))))
    return None


def _next_up(above: list[Placed]) -> Placed | None:
    """One step up: the lowest family of the newest generation, in its newest version."""
    if not above:
        return None
    generation = max(_generation(m) for m in above)
    above = [m for m in above if _generation(m) == generation]
    rank = min(m.rank for m in above)
    return max((m for m in above if m.rank == rank),
               key=lambda m: (_version(m.id), not _SNAPSHOT.search(_short(m.id))))


def pick(main_model: str, *, kind: str | None = None, task: str | None = None, title: str | None = None,
         host: str | None = None, available: list[str] | None = None, tool_calls: int | None = None,
         overrides: dict | None = None) -> dict:
    """The model one sub-agent should run on. See the module docstring for the rules."""
    overrides = overrides or {}
    families, host = overrides.get("families"), (host or "").strip().lower()
    kinds = {**KINDS, **(overrides.get("kinds") or {})}
    why_kind = f"{kind} was asked for"
    if kind is None:
        kind, why_kind = classify(task, title)
    if kind not in kinds:
        raise ValueError(f"unknown kind {kind!r}; known: {', '.join(kinds)}")
    level = kinds[kind]
    main = place(main_model, families)
    ceiling = main and {"model": main.id, "level": main.level}

    if host in MCP_CLIENTS:
        return _answer(launch=False, mode="host-managed", kind=kind, level=level, ceiling=ceiling,
                       why="the client that called us runs its own model and starts its own agents, so there "
                           "is nothing to choose here. Keep the calls cheap instead: ask for one thing with a "
                           "narrow filter, put several edits of one resource in one batch call, and read an "
                           "outline before a whole definition.")
    if level is None:
        return _answer(launch=False, mode="main-thread", kind=kind, ceiling=ceiling,
                       why="a decision that cannot be taken back, or that others see, stays with the main thread")
    if tool_calls is not None and tool_calls <= INLINE_CALLS:
        return _answer(launch=False, mode="inline", kind=kind, level=level, ceiling=ceiling,
                       why=f"about {tool_calls} calls: cheaper here, because an agent starts by reading the "
                           "context this thread already has")
    if main is None:
        return _answer(mode="inherit", model=main_model, kind=kind, level=level,
                       why=f"{main_model!r} belongs to no family this policy knows, so nothing is guessed: the "
                           "agent inherits it. Add it under `families` in config/model-router/config.json")
    if host in LOCAL_HOSTS:
        return _answer(mode="inherit", model=main.id, kind=kind, level=level, ceiling=ceiling, parallel=1,
                       why="a local server keeps one model loaded: swapping it costs more time than a smaller "
                           "one saves. Run the agents one at a time")

    want = LEVELS[min(LEVELS.index(level), LEVELS.index(main.level))]
    if available:
        offered = [p for p in (place(m, families) for m in available)
                   if p and (p.id == main.id or not _SPECIAL.search(_short(p.id)))]
    elif main.provider == "anthropic":
        offered = [Placed(alias, "anthropic", rank, alias) for _, prov, rank, alias in FAMILIES if prov == "anthropic"]
    else:
        return _answer(mode="needs-list", model=main.id, kind=kind, level=want, ceiling=ceiling,
                       why=f"a {want} model would do, but which ones this provider offers is not known. Pass "
                           "--available (or --provider) to get a name; until then the agent inherits")
    chosen = _choose(want, main, offered) or main
    same = chosen.rank == main.rank
    model = main.id if same and not chosen.alias else chosen.id
    above = [m for m in offered if chosen.rank < m.rank <= main.rank and m.level != chosen.level]
    nxt = _next_up(above)
    why = f"{why_kind}: {level} work"
    if want != level:
        why += f", and the main thread is {main.level}, so it goes no higher: check its answer here"
    elif same:
        why += ", which is the main thread's own level"
    return _answer(model=model, mode="same" if same else "lower", kind=kind, level=chosen.level, ceiling=ceiling,
                   escalate_to=nxt.id if nxt else None, why=why)


# How each host takes the answer.
def host_params(host: str | None, answer: dict) -> dict | None:
    """The launch parameter in the host's own words, or None when there is nothing to set."""
    if not answer.get("launch") or not answer.get("model") or answer.get("mode") in ("inherit", "needs-list"):
        return None
    host, model = (host or "").strip().lower(), answer["model"]
    placed = place(model)
    if host in ("claude-code", "claude"):
        alias = placed.alias if placed else ""
        return {"tool": "Agent", "params": {"model": alias}} if alias else None
    if host == "codex":
        effort = {"light": "low", "standard": "medium"}.get(answer["level"], "high")
        return {"config": {"model": model, "model_reasoning_effort": effort}}
    if host == "opencode":
        return {"agent": {"model": model if "/" in model else f"{placed.provider if placed else ''}/{model}".lstrip("/")}}
    if host in ("llm", "api"):
        return {"run": ["llm", "complete", "--model", model]}
    return {"model": model}
