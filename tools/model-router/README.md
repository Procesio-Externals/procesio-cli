# model-router

Which model a sub-agent should run on: the cheapest one that does the task well, never above the model
of the main thread. It calls no model and, without `--provider`, no network.

```powershell
python scripts/run-tool.py model-router pick --main-model claude-opus-5-5 --host claude-code --task "Find where webhooks are created"
python scripts/run-tool.py model-router pick --main-model gpt-6.3-astra --provider openai --kind implement
python scripts/run-tool.py model-router plan --main-model claude-opus-5-5 --host claude-code --tasks '[{"title":"Run the test suite"},{"title":"Review the diff for security holes"}]'
python scripts/run-tool.py model-router levels --models claude-haiku-5-5,gpt-6-luna,qwen3:8b
```

## The rules

1. Never above the main thread's model.
2. The kind of work decides the level: `lookup`, `extract`, `run` are light; `explore`, `summarize`,
   `edit`, `implement`, `analyze` are standard; `review`, `design`, `debug` are strong; `decide` is not
   delegated.
3. Text that does not clearly say which is treated as standard, not as light.
4. A result that fails its check goes one model up, once (`escalate_to`). Then the main thread does it.
5. A handful of calls (`--tool-calls` up to 5) is done inline: an agent starts by reading context the
   main thread already has.
6. Only models of the provider in use are considered. Moving work to another vendor is a data decision,
   and it belongs to the user.

## In Claude Code it runs by itself

`.claude/settings.json` runs `scripts/hook-subagent-model.py` before every sub-agent launch in this
repository. It sets `model` when the launch does not, and lowers an explicit choice only when it is
above the main thread's model. It leaves alone a fork, an agent type with a model of its own, an unknown
main model, and a session where `CLAUDE_CODE_SUBAGENT_MODEL` is set. Any error leaves the launch as it
was. One line per launch goes to `context-state-knowledge/state/model-router/decisions.jsonl`, without
the prompt or the title.

To launch on a model of your own choice, pass `model`. To switch the hook off, set `"enabled": false`
in the config.

## Your own models

Copy `config.template.json` to `context-state-knowledge/config/model-router/config.json`. `families`
places a model the built-in list does not know (a company gateway, a fine-tune); `kinds` moves a kind
of work to another level. A model nobody placed is never guessed: the sub-agent inherits the main
thread's.

## Who launches, per host

| Host | What the answer is for |
|---|---|
| `claude-code` | `host_params.params.model` for the Agent tool |
| `codex` | `model` and `model_reasoning_effort` |
| `opencode` | `provider/model` for an agent definition |
| `llm` | `llm complete --model` |
| `local` | keep the loaded model, one agent at a time |
| `mcp-client`, `live-intelligence`, `chatgpt`, `claude-ai`, `jira` | nothing: the client runs its own model. The answer says how to keep calls cheap |

Design and the questions it was tested against: `todo/done/subagent-model-selection.md`.
