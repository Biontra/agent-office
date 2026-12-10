# NEXA Week 6 delivery

**Delivery:** Friday, 11 December 2026, 18:00 Türkiye time. **Presentation:**
Sunday, 13 December, 19:00. The final form is a separate submission step.

## Reproduce the review branch

1. Install Python 3.12+, uv, and Git. Node is required to validate 3D scenes;
   FFmpeg/FFprobe are required for video edits. Whisper is optional.
2. Clone the review branch and use only example data for the demo:

    git clone -b fix/agent-office-chat-acceptance https://github.com/Biontra/agent-office.git
    cd agent-office
    cp .env.example .env
    OFFICE_SCHEDULER=0 make up

3. Open http://127.0.0.1:8765/sohbet. If that port is occupied, use
   OFFICE_SCHEDULER=0 make up PORT=18765 and open that port instead.
   For open-ended tasks, configure a working model on this computer. Merely
   opening the page is not evidence that a model, Google account, or MCP is connected.

Do not copy another person's environment file, browser session, or private
database. The Mac named Google account and the optional single-provider Gemini
profile are personal deployment settings, not part of the clone or the NEXA
provider benchmark. Do not set the shared Gemini override for multi-provider
measurement. Use the examples and synthetic data for tests or recordings.

A fresh staged snapshot opened the chat in 11 seconds on the build Mac with
dependencies cached and no personal credentials copied. This is a same-Mac
check, not a measured peer cold installation.

## Rubric and evidence

| Task | Available evidence | Not yet verified / incomplete |
| --- | --- | --- |
| 1 — local architecture | Secretary and 12 configured specialist cards; 10 distinct primary model IDs across five providers. Counting the Ollama fallback gives 11 configured IDs across six providers. Local web entry and keys template. | The count is configuration, not proof all providers respond; Ollama is a fallback rather than a distinct primary in this revision. The one-Gemini Mac profile does not meet the diversity measurement. |
| 2 — specialists and triggers | 12 agent cards and 12 agents with configured triggers; 11 enabled on the private Mac (quota watcher disabled there). [Specialist checks](ACTIVE-AGENT-CHECK.md) are scoped to actual inputs tested. | No claim that every configured trigger or live integration fired end to end. The private Mac chat cannot upload recordings. |
| 3 — MCP, skills and memory | Three skill files, SQLite, approvals, traces, and the Office MCP server. Filesystem and read-only calendar responded to actual tool calls on the build Mac. | Fetch was not installed in that environment; a fallback is not a third verified MCP server. A reader should record each live call during peer setup. |
| 4 — model guide | [Historical comparison](MODEL_GUIDE.md) has per-agent pilot results and limits. | Three matched models per job, all four metrics, and a same-run comparison including the Week 5 fine-tune are not established. |
| 5 — stress evaluation | 300 synthetic task rows plus 31 synthetic spares; tests validate dataset structure and exercise the evaluation code. | The committed main set has zero rows labeled human and zero marked reviewed. The author's 40 and the human review of at least 20% of synthetic items must be real, not relabeled. No complete matched free / low-cost / local secretary run or equivalent results CSV. |
| 6 — reproducibility and demo | English README, license, ignore rules, a 43.7-second stub-model GIF, and an offline mock / Gitleaks CI workflow. | A peer must install on a separate computer and record time, blockers, and live MCP results. The portfolio entry and the separate three-minute, three-to-four-agent demonstration video are unverified. CI is not marked green until GitHub reports a result. |
| 7 — reading | [Reviewable Turkish form draft](NEXA-FORM-DRAFT.md), with the original articles and links to this implementation. | The author should review the draft and transfer the answers to the form; writing the draft is not submission. |
| 8 — commits and form | Git history has at least six commits across more than three dates, starting 6 December. | Some commits are outside the recommended hours; do not claim otherwise. A submission receipt has not been verified. |

## Restart and privacy checks

The running Mac service was stopped and restarted; the process changed, the
chat page answered again, read-only Calendar and Gmail worked without a new
sign-in, and an existing test MP4's bytes were unchanged. A subscription
preview still returned without recording a transaction. That demonstrates
an application restart on the same Mac, not a Mac reboot or a peer setup.
Private read results are not stored in the conversation log, and nothing
here promises that open chat bubbles or unsent drafts survive reloading
or closing a browser tab. Keep the artifact links separately if needed.

## Rehearse before recording

- Use a clean clone with only the example files. In the existing synthetic
  chain test, one request routes to several specialists and creates approvals;
  check which provider ran in the trace and label a mock as a mock.
- To show a verified local write workflow without touching private data, attach
  a public or sample video, say which range to remove, approve the proposed
  cut, and play the resulting MP4. The source is not changed. This is not
  automatic visual highlight selection.
- Open the physics partner with a natural question-only request and then a
  follow-up; it should give one counter-question per turn, not the solution.
  For 3D, open the generated scene and check labels in a narrow window.
- Before recording the graded three-minute demo, rehearse one actual request
  that completes with three or four specialists and no unexplained failures.
  Do not substitute a montage of independent checks for that requirement.
