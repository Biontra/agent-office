<p align="center">
  <img src="docs/media/readme-cover.svg" alt="Agent Office. One chat, with a team behind it." width="960">
</p>

<h1 align="center">Agent Office</h1>
<p align="center">Ask in Turkish. Get a plan, a source, or a finished file back in the same chat.</p>
<p align="center">
  <a href="https://agent-office.kaanyunusemre.com/sohbet"><strong>Live review demo</strong></a> ·
  <a href="#live-workflows">See the output</a> ·
  <a href="#nexa-week-6">Tasks 1–8</a> ·
  <a href="#quickstart">Run locally</a>
</p>

One secretary routes requests to specialists for study planning, research in
course notes, project tracking and media work. It returns results in the same
conversation. For supported changes, such as cutting a clip, you see the plan
and approve it before a new file is made.

## Live workflows

The [live review demo](https://agent-office.kaanyunusemre.com/sohbet) is
password-protected and runs on the presenter’s Mac, which must be online. It
offers the two workflows below, not the full desktop office. No personal Gmail
or Google Calendar account is connected to it.

| Ask in chat | What you get |
| --- | --- |
| `yarına fizik quizim var yarım saatim var nasıl çalışayım` → `yok 15 dk olsun` | The same physics plan revised from 30 to 15 minutes. No calendar write. |
| Upload the [6-second basketball clip](docs/media/court-drill-input.mp4) → `ilk 2 saniyeyi kes` → approve | The [4-second MP4](docs/media/court-drill-output.mp4) starts directly with the play, without the countdown. The source is unchanged. |

<p align="center">
  <img src="docs/media/court-drill-output.gif" alt="The trimmed clip starts immediately with an animated pick-and-roll diagram" width="480">
</p>
<p align="center"><em>Actual Agent Office output: the prep countdown is gone and the play starts on the first frame. The basketball animation was made for this demo.</em></p>

These are verified workflows, not a single 3–4-agent run. The
[older panel recording](docs/media/demo.gif) uses synthetic data and stub models.

## NEXA Week 6

Presentation: **13 December 2026, 19:00 Türkiye time**. This index distinguishes
what to show from what has not been verified.

| Task | What to show | Evidence and scope |
| --- | --- | --- |
| **1 · Local office** | A single chat, a secretary, and configurable specialists. | [Architecture](https://github.com/Biontra/agent-office/blob/969a058/docs/architecture.md) · [Model configuration](https://github.com/Biontra/agent-office/blob/969a058/office.yaml). The review branch defines 12 specialist cards; 11 are enabled in the Mac profile. Six providers are represented when fallbacks are counted, not six verified connections. |
| **2 · Specialists** | Show a specialist’s input and its returned result, then explain one configured trigger. | [Agent cards](https://github.com/Biontra/agent-office/tree/969a058/docs/agents) · [Checks by agent](https://github.com/Biontra/agent-office/blob/969a058/docs/ACTIVE-AGENT-CHECK.md). The checks distinguish normal chat from isolated runs. They do not prove every trigger ran. |
| **3 · MCP, skills, memory** | Show how a tool supplies evidence, where preferences are stored, and how an approval protects a write. | [MCP setup](https://github.com/Biontra/agent-office/blob/969a058/mcp/README.md) · [Three skills](https://github.com/Biontra/agent-office/tree/969a058/skills). Filesystem and read-only Calendar worked in the build environment; Web Fetch was not verified in that same setup. The office also exposes an MCP server. |
| **4 · Model choices** | Explain why the model depends on the job; separate configured fallbacks from measured performance. | [Model guide](https://github.com/Biontra/agent-office/blob/969a058/docs/MODEL_GUIDE.md). The complete matched three-model comparison, including the Week 5 fine-tune, was not established. |
| **5 · Stress tests** | Show the task mix and explain why routing alone does not prove task completion. | [300-task dataset](https://github.com/Biontra/agent-office/blob/969a058/tests/tasks.jsonl) · [Evaluation notes](https://github.com/Biontra/agent-office/blob/969a058/docs/EVAL.md). The committed set is synthetic, with 31 additional synthetic cases. It does not establish 40 human-authored rows, a completed human review, or the full results CSV. |
| **6 · Reproduce and demo** | Show the quickstart and the actual file from the demo. | [CI](https://github.com/Biontra/agent-office/actions/workflows/nexa-checks.yml) · [Delivery checklist](https://github.com/Biontra/agent-office/blob/969a058/docs/NEXA-DELIVERY.md). A clean setup on the build Mac is not a separate peer installation; the graded three-minute video is not verified. |
| **7 · Readings** | Explain which steps are fixed in code, which need a specialist, and which skills load only when relevant. | [Architecture](https://github.com/Biontra/agent-office/blob/969a058/docs/architecture.md) · [Skills](https://github.com/Biontra/agent-office/tree/969a058/skills). Individual reading responses are not published here. |
| **8 · Commits and submission** | Show the repository’s commit history and distinguish it from submitting the form. | [Commit history](https://github.com/Biontra/agent-office/commits/fix/agent-office-chat-acceptance/) · [Delivery checklist](https://github.com/Biontra/agent-office/blob/969a058/docs/NEXA-DELIVERY.md). This README is not a form receipt. |

## Specialists

The secretary is the entry point, not another destination the user has to
choose. These are the **11 specialists enabled on the Mac**. Availability
depends on the connected source and model; the hosted demo intentionally
exposes only study planning and video cutting.

| Area | Specialists and jobs |
| --- | --- |
| Study | **Planner** reads schedules and proposes study blocks. **Course librarian** finds sources by file and page. **Physics partner** asks reasoning questions. **Recording notes** summarizes a supplied transcript. |
| Work | **Inbox** prioritizes mail and drafts replies. **Project watch** reads Git and PR state. **Week tracker** extracts deadlines and remaining work. **Subscriptions** summarizes available records without paying or cancelling. |
| Media | **Video editor** renders approved cuts to a separate file. **3D explainer** returns browser-openable Three.js scenes; video export is not verified. |
| Review | **Quality gate** checks for unsupported claims and unsafe instructions in source material. |

## Quickstart

You need Git, Python 3.12+, and [uv](https://docs.astral.sh/uv/). Use the
review branch for the chat interface. A fresh checkout starts with example
data, not the presenter’s accounts or local database.

~~~bash
git clone --branch fix/agent-office-chat-acceptance https://github.com/Biontra/agent-office.git
cd agent-office
cp .env.example .env
OFFICE_SCHEDULER=0 make up
~~~

Open [localhost:8765/sohbet](http://127.0.0.1:8765/sohbet). If the port is
taken, use `OFFICE_SCHEDULER=0 make up PORT=18765`. Install FFmpeg/FFprobe
for video work. Open-ended tasks need a working local or cloud model; the page
opening does not prove model or integration access. See the
[model guide](https://github.com/Biontra/agent-office/blob/969a058/docs/MODEL_GUIDE.md)
before configuring credentials. To run the code tests, use `make test`.

## How results and approvals flow

~~~mermaid
flowchart LR
    User[One chat] --> Secretary
    Secretary --> Specialists[Specialists and tools]
    Specialists --> Check[Policy and quality checks]
    Check -->|Read or answer| Result[Result in chat]
    Check -->|Supported change| Approval[Human approval]
    Approval -->|Approved| Result
    Secretary -.-> Trace[SQLite preferences and traces]
~~~

The video workflow keeps the original and waits for approval before rendering
a copy. Gmail and calendar access are not required for the live review demo.
Do not copy account credentials, personal mail, recordings or calendar data into
a shared demo. Offline CI and historical model measurements are separate from
the live workflows shown above.

[MIT License](LICENSE)
