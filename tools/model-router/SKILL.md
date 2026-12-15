---
name: model-router
description: 'Choose the AI model a sub-agent should run on: the cheapest one that does the task well, and never above the model of the main thread. Works for Claude, OpenAI, Google, Mistral and open-weight models, for a local model server, and says so when the client (an MCP host such as ChatGPT or Live Intelligence) runs its own models. Deterministic and offline: it calls no model. In Claude Code the same…'
---

# model-router

Choose the AI model a sub-agent should run on: the cheapest one that does the task well, and never above the model of the main thread. Works for Claude, OpenAI, Google, Mistral and open-weight models, for a local model server, and says so when the client (an MCP host such as ChatGPT or Live Intelligence) runs its own models. Deterministic and offline: it calls no model. In Claude Code the same rules run by themselves through the hook in `.claude/settings.json`.

## How to call it

```bash
python scripts/run-tool.py model-router <action> [--args]
# e.g. model-router pick --main-model claude-opus-5-5 --host claude-code --task "Find where webhooks are created" (several at once: plan --tasks '[{"title":"..."}]'; a vendor's list: --available a,b,c or --provider openai; the scale: levels)
```

One JSON object on stdout for success; `{"error": {"code", "message", "details"}}` and a non-zero exit on failure. Progress and logs go to stderr only.

**Start with `pick`.**

## Actions

| action | required args | what it does |
|---|---|---|
| `levels` | — | The scale - the levels, the level of each kind of work, the model families it knows, and the user's own changes. |
| `pick` | `--main-model` | The model for one sub-agent. Answers `launch` (false when the main thread should do it itself), `model`, its `level`, the `ceiling`, the model to `escalate_to`… |
| `plan` | `--main-model`, `--tasks` | The same choice for several sub-agents at once, with how many run on each model. |

---

Generated from `tools/model-router/tool.yaml` by `scripts/build-tool-skill.py`. Do not edit by hand — change the manifest and regenerate.
