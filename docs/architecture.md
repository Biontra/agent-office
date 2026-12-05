# Architecture

agent-office is one Python process: a FastAPI panel (`ui/app.py`), a secretary (`office/secretary.py`),
a folder of agents (`agents/`) and a SQLite store (`memory/office.db`). Prompts and the panel are in Turkish.

## One sentence, step by step

1. **Secretary plans.** The sentence goes to the secretary model. It answers with a plan: a direct answer,
   or a list of steps (`agent` + `task`), run in order or in parallel. If the sentence is unclear it asks
   one fixed question instead of guessing.
2. **Agents run.** `office/agent_runner.py` loads the agent's `prompt.md`, its skills (`skills/`) and the
   sources its tools return (files, calendar, git, mail). Sources are wrapped as untrusted text, so an
   instruction hidden in a mail or a PDF is treated as data.
3. **Guard decides, not the model.** `office/guard.py` checks the sentence and every output. Irreversible
   actions (`send`, `delete`, `pay`, `calendar_write`, `cancel_subscription`, `video_cut`) are never run
   directly: they become rows in the approval queue.
4. **Quality gate.** Before the merged answer reaches you, `quality-gate` checks it for made-up numbers,
   unknown recipients and hidden instructions.
5. **You approve.** In the panel each queued action has Approve / Reject. Only an approved row is handed to
   `office/executors.py`. There is no approve tool over MCP.

## Models

`office/models.py` sits on LiteLLM. Each agent has a `model` and a `fallback` list.

- A provider without a key in `.env` is skipped.
- An error or timeout moves to the next model in the chain.
- When the month's spend reaches `budget_usd_month` (`office.yaml`), only local (Ollama) models are used.
- Agents marked `sensitive: true` (inbox, subscriptions) refuse to load unless every model in the chain is local.
- Every call writes one trace row: agent, model, tokens in/out, seconds, cost, status. The prompt and the
  answer are not stored.

The panel lists every agent with its model and triggers:

<img src="media/panel-agents.png" width="700" alt="Agents table in the panel: model and trigger per agent">

## Triggers

`office/scheduler.py` reads each agent's `triggers`:

- `cron: 0 8 * * *` runs on a schedule (the secretary also gives a Monday briefing at 08:00).
- `event: new_file:${DIR}` runs when a new file lands in a folder. If the folder variable is empty, the
  trigger is shown as off in the panel.
- `event: before_event:...`, `event: threshold`, `event: before_output` are fired by the office itself.

`make once` runs a single scheduler tick, for a demo.

## MCP

- The office **uses** MCP servers listed in `mcp/servers.yaml` (filesystem, fetch, its own read-only calendar,
  optional GitHub).
- The office **is** an MCP server (`office/mcp_server.py`): give the secretary a task, list pending approvals.
  See [mcp/README.md](../mcp/README.md).

## Adding an agent

```
agents/my-agent/
  agent.yaml   # required: role, model
  prompt.md    # the system prompt
  tools.py     # optional: code that gathers sources for the prompt
```

`agent.yaml` fields:

| Field | Meaning |
|---|---|
| `role` | one line, shown to the secretary when it routes |
| `model` | `provider/model` as LiteLLM names it |
| `fallback` | list of models tried in order |
| `tools` | source tools the runner calls before the model |
| `needs_approval` | irreversible actions this agent may propose |
| `skills` | folders in `skills/` added to the prompt |
| `sensitive` | `true` forces local-only models |
| `triggers` | `cron:` or `event:` lines |
| `enabled` | `false` hides the agent |

Add a card in `docs/agents/<name>.md` and a test in `tests/`. Run `make test`.

## Tests

`make test` runs 308 tests with stub models and no network. `tests/test_demo_chain.py` runs the demo
sentence through five agents and checks that nothing was sent or written.
