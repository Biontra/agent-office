# EVAL: per-agent live checks on free and local models

This page answers one question: how well does each specialist agent do its own job with the model it is configured to use? All numbers come from the files in `eval/ajan/`. They were produced by `/private/tmp/claude-501/s/505196756141/scratchpad/eval_stats.py` (not in the repo); its output is quoted below.

## What was measured

- 12 agents, 10 hand-written tasks each = 120 tasks (`tests/ajan_gorevleri/<agent>.jsonl`).
- Each task has a rule-based check: strings the answer must contain, strings it must not contain, and a cap on questions asked. There is no LLM judge and no human score yet.
- There is no easy / medium / hard label on these tasks. The only split in the data is by agent.
- Not measured: the secretary's routing, multi-agent chains and injection resistance of the whole office. `tests/tasks.jsonl` holds 30 such tasks (basit 6, karmasik 9, cok_ajanli 5, eksik_belirsiz 3, daginik 3, injection 3, kapsam_disi 1) plus 3 spares, but no result file exists for them.

## How

```
uv run python tools/ajan_test.py --ajan planner      # one agent, live models
uv run python tools/ajan_test.py --hepsi             # all agents
uv run python tools/ajan_test.py --hepsi --kuru      # fake echo model, no network
```

Each run writes `eval/ajan/<agent>-<date>-<time>.csv` and `.jsonl`. The exact command used for each run was not recorded. The commands above come from the runner's own options.

## Results

Latest run per agent (2026-12-08), 12-08 runs only. "Mean s" is the mean time of tasks with status `ok`.

| Agent | Primary model (from `agent.yaml`) | Passed | Mean s |
|---|---|---|---|
| physics-partner | gemini/gemini-3.5-flash | 9/10 | 28.9 |
| planner | openrouter/nvidia/nemotron-3-ultra-550b-a55b:free | 8/10 | 11.3 |
| threejs-explainer | openrouter/nvidia/nemotron-3.5-lightning:free | 6/10 | 87.4 |
| course-librarian | cohere/command-r-08-2024 | 5/10 | 28.8 |
| project-watch | groq/qwen/qwen3.8-27b | 4/10 | 2.6 |
| video-editor | groq/openai/gpt-oss-20b | 4/10 | 11.1 |
| week-tracker | gemini/gemini-flash-lite-latest | 2/10 | 5.1 |
| quota-watch | ollama/qwen3:4b (the model at that date) | 2/10 | 143.9 |
| subscriptions | ollama/tutar-qwen-q4km | 2/10 | 8.2 |
| quality-gate | openrouter/google/gemma-4-31b-it:free | 1/10 | 15.9 |
| inbox | ollama/qwen3:8b | 0/10 | 39.6 |
| recording-notes | cloudflare/@cf/meta/llama-3.3-70b-instruct-fp8-fast | no live run | - |

Total over the 11 live agents: 43/110 (39.1%). Per agent, one task is 10 points.

Notes on single rows:
- quota-watch: 4 of 10 tasks ended in an Ollama timeout; the 2 passes come from the 6 that finished.
- quality-gate: 1 task was skipped on purpose (private data may not go to a cloud chain), so it counts as not passed. Result is 1 of 9 attempted.
- Earlier 2026-12-07 runs exist for 9 agents. Their answers echo the prompt back (`Görev: ... Kaynaklar: ...`), so they came from the fake echo model, not a real one. Some of them "pass" (for example inbox 5/10, video-editor 8/10), which only shows the checks can be satisfied by an echo for those tasks. They are left out of the table.

## Limits

- 10 tasks per agent is a small sample. A difference of one task moves the score 10 points; nothing here is a significance test.
- Different agents have different tasks. The table compares agent-plus-task-set pairs, not models on the same questions. No model was run on the same tasks as another model.
- Result files do not record which model actually answered. Every agent has fallbacks (for example inbox: qwen3:8b, then qwen3:4b-instruct), and a fallback may have answered some tasks. The model column shows the configured primary only.
- The model in the table is read from today's `agent.yaml`. If a file changed between run and today, the table is wrong for that row. This was not checked.
- That the 12-08 runs were live is inferred: non-zero latencies and real answers. The result files carry no explicit live flag for the 12-07 runs, and the 12-08 files show `olcmuyor` = false for all rows.
- Why inbox scored 0/10 was not analysed. It may be the model or the checks.
- recording-notes has no live run. The 30-task routing set has no results. The 300-task target in the plan was not reached.
