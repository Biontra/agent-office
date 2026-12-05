<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/logo-dark.svg">
    <img src="docs/media/logo-light.svg" width="88" alt="agent-office logo: one secretary desk above twelve desks">
  </picture>
</p>

<h1 align="center">agent-office</h1>

<p align="center">
  You write one sentence. A secretary splits it, twelve specialist agents do the work on free models,<br>
  and anything that sends, deletes, pays or writes to your calendar waits in a queue for your click.
</p>

<p align="center">
  <img src="docs/media/panel.png" width="760" alt="The local panel: one task sentence, and the calendar writes and mail draft it produced waiting for approval">
  <br><sub>The local panel after the demo sentence. Nothing was sent or written: 15 actions wait for approval. (Stub models, no keys.)</sub>
</p>

| 🧑‍💼 **12 + 1** agents | 🧠 **13** models | 🆓 **6** free providers | ✅ **308** tests |
|:---:|:---:|:---:|:---:|
| 12 specialists and a secretary | every agent has a fallback chain | Groq, Gemini, OpenRouter, Cohere, Cloudflare, Ollama | `make test`, no network |

```bash
git clone https://github.com/Biontra/agent-office && cd agent-office && cp .env.example .env && make up
```

## Quickstart (under 5 minutes)

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12+.

1. `git clone https://github.com/Biontra/agent-office && cd agent-office`
2. `cp .env.example .env`
3. Put in any free keys you have (`GROQ_API_KEY`, `GEMINI_API_KEY`, ...). Providers without a key are skipped. With no keys at all, a local [Ollama](https://ollama.com) is enough.
4. `make up` and open http://localhost:8765

**No paid key is needed.** Paid keys in `.env.example` are optional and never required.

## How it works

```mermaid
flowchart LR
  you([You: one sentence]) --> sec[Secretary<br>routes and merges]
  sec --> a1[week-tracker]
  sec --> a2[planner]
  sec --> a3[inbox]
  sec --> a4[... 9 more]
  a1 & a2 & a3 & a4 --> guard{{Guard}}
  guard -- read-only --> qg[quality-gate] --> you
  guard -- send / delete / pay / calendar / cut --> q[(Approval queue)] --> you
```

Every model call is written to a trace (agent, model, tokens, seconds, cost; never the content).
Sensitive agents (`inbox`, `subscriptions`) only run on local models. Prompts and the panel are in Turkish. More in [docs/architecture.md](docs/architecture.md).

## Agents

| Agent | Does | Model | Free fallback |
|---|---|---|---|
| secretary | splits the sentence, merges answers | groq/gpt-oss-120b | gemini-flash-lite → ollama/qwen3:4b |
| week-tracker | reads the weekly task PDF, deadlines, commit rules | gemini-flash-lite | groq/gpt-oss-120b → ollama |
| project-watch | uncommitted work and open PRs across repos | groq/qwen3-32b | gemini-flash-lite → ollama |
| planner | study blocks around classes; calendar write needs approval | openrouter/deepseek-chat-v3.1:free | groq → ollama |
| inbox | prioritises mail, drafts replies (never sends) | ollama/llama3.2:3b (local only) | ollama/qwen3:4b |
| subscriptions | renewals from statements, no payments | ollama/tutar-qwen-q4km (local only) | ollama/qwen3:4b |
| course-librarian | answers from course notes with file + page | cohere/command-r-08-2024 | gemini-flash-lite → ollama |
| physics-partner | questions your physics idea, never answers it | gemini-3.5-flash | groq → ollama |
| recording-notes | lecture transcript (local Whisper) to notes | cloudflare/llama-3.3-70b | gemini-flash-lite → ollama |
| video-editor | finds silences and filler words; cut needs approval | groq/llama-3.3-70b | gemini-flash-lite → ollama |
| threejs-explainer | turns a topic into a vertical Three.js scene | openrouter/qwen3-coder:free | gemini-flash-lite → ollama |
| quota-watch | free-tier quotas and budget, warns at 80% | ollama/qwen3:4b | none |
| quality-gate | checks every output: made-up numbers, hidden instructions | openrouter/mistral-small-3.2:free | gemini-flash-lite → ollama/llama3.2 |

One card per agent: [docs/agents/](docs/agents/).

## Cost

| Provider | Free limit set in `office.yaml` | Cost |
|---|---|---|
| Groq | 1,000 requests / day | $0 |
| Gemini | 250 requests / day | $0 |
| OpenRouter (`:free` models) | 50 requests / day | $0 |
| Cloudflare Workers AI | 300 requests / day | $0 |
| Cohere | 1,000 requests / month | $0 |
| Ollama (local) | no limit | $0 |

Hard cap: `budget_usd_month: 5`. When it is reached every call drops to the local model.
The limits above are the office's own guard values, not checked against provider pages.

## Add an agent

Make a folder: `agents/<name>/agent.yaml` (`role`, `model`, `fallback`, `triggers`, `needs_approval`) and `agents/<name>/prompt.md`. No code change is needed. See [docs/architecture.md](docs/architecture.md#adding-an-agent).

## Status

Tested end to end with stub models (`tests/test_demo_chain.py`). A full run with real models is not verified yet.

MIT License
