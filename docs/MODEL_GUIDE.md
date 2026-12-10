# MODEL_GUIDE: which model for which job

Every line cites a number from [EVAL.md](EVAL.md). A line with no number is marked **untested**.

Historical measurement caveat: the rows below describe the earlier test
configuration, not the current agent YAML or the personal Mac runtime. For
private sources, explicitly use a local-only specialist or a direct local
reader. The shared and default cloud configurations must be tested with
examples only. Local model storage needs depend on the selected weights.

Caveat for all rows: each agent was measured on its own 10 tasks, so these are not head-to-head model comparisons.

| Job | Use | Evidence | Status |
|---|---|---|---|
| Question-style study partner, physics | gemini/gemini-3.5-flash | 9/10, 28.9 s mean (physics-partner) | measured |
| Study planning | openrouter nemotron-3-ultra `:free` | 8/10, 11.3 s mean (planner); free | measured |
| Short Three.js scene explanations | openrouter nemotron-3.5-lightning `:free` | 6/10 but 87.4 s mean (threejs-explainer); slow | measured, slow |
| Citing course notes with page numbers | cohere/command-r-08-2024 | 5/10, 28.8 s (course-librarian) | measured, middling |
| Fast summaries where speed matters | groq/qwen/qwen3.8-27b | 2.6 s mean but 4/10 (project-watch) | measured, fast and mediocre |
| Video edit summaries | groq/openai/gpt-oss-20b | 4/10, 11.1 s (video-editor) | measured, mediocre |
| Date and deadline lookup | gemini-flash-lite | 2/10, 5.1 s (week-tracker) | measured, weak; do not rely on it |
| Private data: subscriptions | ollama/tutar-qwen-q4km | 2/10, 8.2 s (subscriptions) | measured, weak; local is required here |
| Private data: mail | ollama/qwen3:8b | 0/10, 39.6 s (inbox) | measured, failing; cause unknown |
| Quota monitoring | ollama/qwen3:4b (the model at that date) | 2/10; 4 of 10 timed out; 143.9 s mean (quota-watch) | measured, weak |
| Output check before delivery | openrouter gemma-4-31b `:free` | 1/10 (1 of 9 attempted) (quality-gate) | measured, weak |
| Meeting-recording notes | cloudflare llama-3.3-70b | no live run | untested |
| Routing user sentences to agents | any | no result file for `tests/tasks.jsonl` | untested |
| Multi-agent chains, injection resistance of the office | any | not run | untested |
| Turkish writing quality, judged by a model | any | no judge run, no human score | untested |
| Whether a fallback model does better than the primary | any | results do not record which model answered | untested |

## What the numbers support

- The best measured results are with cloud free-tier or Gemini models on explanation and planning jobs (9/10 and 8/10).
- The local models did worst: 0/10, 2/10 and 2/10, plus timeouts. This only holds for these agents and tasks. For mail and subscriptions the local-only rule is a privacy requirement, so the weak scores mean the checks or the prompts need work before swapping models.
- Swapping a model would need a new run on the same task file. Nothing in the data says model A beats model B on the same tasks.
