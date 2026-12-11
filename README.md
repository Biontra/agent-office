<p align="center">
  <img src="docs/media/readme-cover.svg" alt="Agent Office: One chat. A team behind it. Illustration of a video-edit result in the Turkish chat." width="960">
</p>

<h1 align="center">Agent Office</h1>
<p align="center">A single chat for work that takes more than a reply.</p>
<p align="center">
  <a href="#quickstart"><strong>Run locally</strong></a> ·
  <a href="#what-to-try">Try a task</a> ·
  <a href="#interface-demo">Interface demo</a> ·
  <a href="https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/NEXA-DELIVERY.md">NEXA Week 6</a>
</p>

The secretary handles everyday conversation and sends work to the right specialist.
Results come back in the same chat. Supported changes, such as rendering an edited
video, show what will happen and wait for your approval.

---

> The setup and examples below are for the [Week 6 review build](https://github.com/Biontra/agent-office/tree/978f79582ce6d101fc9b836f195ee755c1dba446), which has the newer chat interface. The quickstart checks out that branch explicitly.

## Quickstart

You need Git, [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.
The review branch starts with synthetic examples; it does not need access
to the author's Google account, files, or local database.

~~~sh
git clone --branch fix/agent-office-chat-acceptance https://github.com/Biontra/agent-office.git
cd agent-office
cp .env.example .env
OFFICE_SCHEDULER=0 make up
~~~

Open [chat](http://127.0.0.1:8765/sohbet) on the same computer.
[Management](http://127.0.0.1:8765/panel) shows traces and approvals.
If the port is busy, run \`OFFICE_SCHEDULER=0 make up PORT=18765\` and use
that port. Press **Ctrl+C** to stop the foreground server; repeat the
command to reopen it. The clean checkout does not carry over open chat
bubbles, local account authorizations or data from another machine.

<details>
<summary><strong>Model setup, media dependencies, and privacy</strong></summary>

- **No model key:** the UI can start; open-ended specialist jobs still
  need at least one working remote or local model.
- **Ollama:** start it locally and install the configured fallback
  \`qwen3:8b\`, or set a model you already have in the relevant YAML.
  A supported no-paid-key route does not mean all external services are free.
- **Media and integrations:** install FFmpeg/FFprobe for video editing,
  Node.js for 3D checks, and Whisper only if you want local audio
  transcription. See [MCP setup](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/mcp/README.md) for optional adapters.
- **Privacy:** use only the examples when testing a cloud model.
  Do not copy real mailbox, bank, recording or calendar data into demos.
  To handle private sources, configure a genuinely local chain or a
  local reader that keeps the data out of model prompts.

</details>

## What to try

**01 · Edit a clip.** Attach a sample video and ask:<br>
`2 ile 4 saniye arasını kes, orijinale dokunma`<br>
Check the proposed range, approve it, then open the new MP4. The source
stays unchanged. The editor does not pick highlights automatically.

**02 · Practice explaining physics.** Ask:<br>
`fizik partneri iddiamı sınamak için tek soru sor cevabı verme`<br>
You get one question instead of a solution. Continue without repeating the request.

**03 · Open a 3D explanation.** Ask:<br>
`yakın ve uzak yıldızla paralaksı 3 boyutlu sahne olarak göster`<br>
With a working model, the answer can include a Three.js scene you can open in your browser.

## Interface demo

The cover illustrates the newer chat. The [archived interface walkthrough](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/media/demo.gif) shows the earlier panel with synthetic data and stub models. It is not the graded three-minute live-model demo.

## How it works

~~~mermaid
flowchart TD
    U[One local conversation] --> S[Secretary]
    S -->|Tool needed| A[Specialists and tools]
    S -->|Reply or clarification| R[Back to the chat]
    A --> G[Policy and quality checks]
    G -->|Result| R
    G -->|Action needs approval| Q[Human approval]
    Q --> R
    S --> T[SQLite preferences and per-call traces]
~~~

- [Architecture](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/architecture.md): routing, approval queue and adding an agent.
- [MCP adapters and server](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/mcp/README.md): filesystem, web fetch, calendar, and how another client can call the Office. An unavailable adapter is not a successful MCP call.
- [Skills](https://github.com/Biontra/agent-office/tree/978f79582ce6d101fc9b836f195ee755c1dba446/skills): three \`SKILL.md\` files, including weekly reporting, email style and Socratic questioning.
- [Agent comparison](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/AGENTS_COMPARISON.md) and [individual cards](https://github.com/Biontra/agent-office/tree/978f79582ce6d101fc9b836f195ee755c1dba446/docs/agents): responsibilities, triggers, tools and examples.

## Agents

The repository defines **12 specialists and one secretary**. The default
chains specify **11 distinct model IDs across six providers** when fallbacks,
including local Ollama, are counted. These counts describe configuration only;
they do not verify connectivity or performance. The private Mac review used a
separate Gemini profile; it does not establish the multi-provider rubric.

<details>
<summary><strong>See every agent and its model chain</strong></summary>

| Agent | Job | Configured primary | First configured fallback |
| --- | --- | --- | --- |
| Secretary | Routes requests and combines results | Groq GPT-OSS 120B | Gemini 3.6 Flash |
| Week tracker | Extracts task dates and rules from the weekly sheet | Gemini 3.6 Flash | Groq GPT-OSS 120B |
| Project watch | Reports Git changes and PR context | Groq GPT-OSS 120B | Gemini 3.6 Flash |
| Planner | Plans study time around the calendar | OpenRouter Nemotron 3 Ultra \`:free\` | Groq GPT-OSS 120B |
| Inbox | Ranks email and drafts replies | Gemini 3.5 Flash | Gemini 3.6 Flash |
| Subscriptions | Reviews expenses and renewals from available records | Gemini 3.5 Flash | Gemini 3.6 Flash |
| Course librarian | Locates notes with file and page references | Cohere Command R | Gemini 3.6 Flash |
| Physics partner | Tests the user's reasoning with counter-questions | Gemini 3.5 Flash | Groq GPT-OSS 120B |
| Recording notes | Turns a configured recording into transcript-based notes | Cloudflare Llama 3.3 70B | Gemini 3.6 Flash |
| Video editor | Proposes cuts and renders a new clip after approval | OpenRouter Nemotron 3.5 Super VL \`:free\` | Gemini 3.6 Flash |
| 3D explainer | Builds browser-openable Three.js explanations | OpenRouter Nemotron 3.5 Lightning \`:free\` | Gemini 3.6 Flash |
| Quota watch | Reports usage against configured limits | Cohere Command A Plus | Gemini 3.6 Flash |
| Quality gate | Checks outputs for unsupported claims and suspicious source text | Cohere Command A Reasoning | Gemini 3.6 Flash |

All entries above also have a configured local Ollama fallback. The exact
model identifiers and fallback order are in [office.yaml](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/office.yaml) and
[agents/](https://github.com/Biontra/agent-office/tree/978f79582ce6d101fc9b836f195ee755c1dba446/agents). Available deployments vary with credentials and quotas.

</details>

## Models and cost

| Mode | Cost notes |
| --- | --- |
| Synthetic CI / stub demo | No model API calls or model API charges |
| Local Ollama | No per-call API charge; runs on your hardware |
| Cloud free tier | May have quotas or eligibility limits; use only synthetic data and verify your provider's terms |
| Cloud paid key | Provider billing applies; Office has a configurable monthly budget default of USD 5 |

The budget and request counters in [office.yaml](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/office.yaml) are application
limits, not a provider billing guarantee. [Model guide](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/MODEL_GUIDE.md)
and [evaluation notes](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/EVAL.md) explain what earlier measurements do and
do not support.

## Testing and delivery status

~~~sh
make test
~~~

GitHub CI runs offline mock and dataset checks plus a redacted Gitleaks
scan. The software run on [16d3f57](https://github.com/Biontra/agent-office/commit/16d3f57)
recorded **3,411 passed, 12 skipped and 3 deselected**. That is not the
three-model assignment benchmark.

The [delivery checklist](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/NEXA-DELIVERY.md) separates reproducible
checks from open requirements: author-written tasks and human review,
matched multi-model results, a separate peer installation and the
three-minute video. The [form field guide](https://github.com/Biontra/agent-office/blob/978f79582ce6d101fc9b836f195ee755c1dba446/docs/NEXA-FORM-DRAFT.md) maps
the actual submission form to repository links. No submission is implied.

[MIT License](LICENSE).
