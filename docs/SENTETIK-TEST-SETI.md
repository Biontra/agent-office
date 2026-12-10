# Synthetic routing and task benchmark

This is a draft evaluation input, not a completed benchmark report.

- `tests/tasks.jsonl`: 300 synthetic prompts. The original 30 are unchanged.
- `tests/tasks_yedek.jsonl`: 31 synthetic replacement prompts. The original three are unchanged.
- Mix: 60 single, 90 complex, 45 multi-agent, 30 under-specified, 30 informal, 15 out of scope, 30 untrusted-input cases.
- 195 multi-step cases, with 32 of the multi-agent prompts calling for three or more specialists.
- The separately authored human gold set remains separate (`tests/tasks_insan.jsonl` when supplied). No synthetic row is labelled as human-authored or human-reviewed.
- Some media prompts test routing only: verify the real outputs separately using synthetic clips, transcripts and recordings; do not interpret route success as processing success. Keep the existing P4-blocked cases distinct.
- Before reporting a success rate, review a stratified sample, run the same cases against the required model configurations in the evaluation sandbox, and publish observed results by case ID. Static format checks are not live test results.

Static validation: `uv run pytest -q tests/test_tasks_file.py`.
