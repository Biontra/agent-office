<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/logo-dark.svg">
    <img src="docs/media/logo-light.svg" width="88" alt="agent-office logo: one secretary desk above twelve desks">
  </picture>
</p>

<h1 align="center">agent-office</h1>

<p align="center">
  You write one sentence. A secretary splits it, twelve specialist agents do the work on free models,
  and anything that sends, deletes, pays or writes to your calendar waits in a queue for your click.
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> · <a href="docs/architecture.md">Architecture</a> ·
  <a href="#agents">Agents</a> · <a href="#cost">Cost</a> · <a href="docs/architecture.md#adding-an-agent">Add an agent</a>
</p>

<p align="center">
  <img src="docs/media/demo.gif" width="760" alt="Typing one sentence into the panel; the secretary routes it to five agents, the quality gate flags a hidden instruction in a mail, calendar writes and a mail draft wait for approval, the mail is rejected, the trace lists every model call">
  <br><sub>One sentence, five agents, 15 actions held for approval, one rejected. Recorded with stub models and no keys: the routing, guard, approval queue and trace are the real code.</sub>
</p>

| 🧑‍💼 [**12+1**](agents/) | 🧠 [**13**](#agents) | 🆓 [**6**](#cost) | ✅ [**329**](tests/) |
|:---:|:---:|:---:|:---:|
| agents | models | free providers | tests |

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12+. **No paid key is needed.**

```bash
git clone https://github.com/Biontra/agent-office && cd agent-office
cp .env.example .env   # add any free keys you have; missing providers are skipped
make up                # chat: http://localhost:8765 • admin: http://localhost:8765/panel
```

With no keys at all, a local [Ollama](https://ollama.com) is enough. `make test` runs every test offline.

## Highlights

- **The model never decides on irreversible actions.** Code does: send, delete, pay, calendar write, cancel and video cut always go to the [approval queue](docs/architecture.md#one-sentence-step-by-step).
- **Hidden instructions are caught.** Mails and PDFs are read as untrusted data; `quality-gate` reports instructions hidden in them.
- **Free by default, local when it matters.** Each agent has a fallback chain; past the monthly cap everything drops to local models; mail and bank statements never leave the machine.
- **Every call is traceable.** Agent, model, tokens, seconds and cost per call, without storing the content.
- **Reachable over MCP.** The office uses MCP servers and is one itself ([mcp/README.md](mcp/README.md)).

## How it works

```mermaid
flowchart TD
  you([You: one sentence]) --> sec[Secretary<br>routes and merges]
  sec --> a1[week-tracker] & a2[planner] & a3[inbox] & a4[... 9 more]
  a1 & a2 & a3 & a4 --> guard{{Guard}}
  guard -- read-only --> qg[quality-gate] --> you
  guard -- send / delete / pay / calendar / cut --> q[(Approval queue)] --> you
```

## Agents

| Agent | Does | Model | Free fallback |
|---|---|---|---|
| secretary | splits the sentence, merges answers | groq/gpt-oss-120b | gemini-3.6-flash → ollama/qwen3:8b |
| week-tracker | weekly task PDF: deadlines, commit rules | gemini-3.6-flash | groq/gpt-oss-120b → ollama/qwen3:8b |
| project-watch | uncommitted work and open PRs across repos | groq/gpt-oss-120b | gemini-3.6-flash → ollama/qwen3:8b |
| planner | study blocks around classes and exams | openrouter/nemotron-3-ultra:free | groq → ollama/qwen3:8b |
| inbox | prioritises mail, drafts replies, never sends | gemini-3.5-flash (cloud, Kaan decision 9 Dec) | gemini-3.6-flash → ollama/qwen3:8b |
| subscriptions | renewals from statements, never pays | gemini-3.5-flash (cloud, Kaan decision 9 Dec) | gemini-3.6-flash → ollama/qwen3:8b |
| course-librarian | answers from course notes with file and page | cohere/command-r-08-2024 | gemini-3.6-flash → ollama/qwen3:8b |
| physics-partner | questions your physics idea, never answers it | gemini-3.5-flash | groq → ollama/qwen3:8b |
| recording-notes | lecture transcript (local Whisper) to notes | cloudflare/llama-3.3-70b | gemini-3.6-flash → ollama/qwen3:8b |
| video-editor | finds silences and filler words to cut | openrouter/nemotron-3.5-super-vl:free | gemini-3.6-flash → ollama/qwen3:8b |
| threejs-explainer | turns a topic into a vertical Three.js scene | openrouter/nemotron-3.5-lightning:free | gemini-3.6-flash → ollama/qwen3:8b |
| quota-watch | free-tier quotas and budget, warns at 80% | cohere/command-a-plus-05-2026 | gemini-3.6-flash → ollama/qwen3:8b |
| quality-gate | checks every output before it reaches you | cohere/command-a-reasoning-08-2025 | gemini-3.6-flash → ollama/qwen3:8b |

One card per agent in [docs/agents/](docs/agents/). Prompts and the panel are in Turkish.

## Cost

| Provider | Free limit the office keeps to | Cost |
|---|---|---|
| Groq · Gemini · OpenRouter `:free` | 1,000 · 250 · 50 requests / day | $0 |
| Cloudflare Workers AI · Cohere | 300 / day · 1,000 / month | $0 |
| Ollama (local) | none | $0 |

Hard cap `budget_usd_month: 5` in [office.yaml](office.yaml). The limits are the office's own guard values, not checked against provider pages.

## Status

Tested end to end with stub models ([tests/test_demo_chain.py](tests/test_demo_chain.py)). A full run with real models is not verified yet. MIT License.
