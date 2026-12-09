# Agent card: quota-watch (Kota bekçisi)

**What it does:** Counts today's calls per provider (from the trace log), this month's cost, and the Claude/Codex token counters (numbers only). Reports every provider or the monthly budget that passed 80% of its limit, for example `openrouter: 41/50 istek (%82)`. Changes nothing.

**Model:** `ollama/qwen3:4b-instruct` (fallback `gemini/gemini-flash-lite-latest`). Why: the numbers are computed in code; the model only writes one short Turkish paragraph. Local first, so a spent cloud quota cannot stop it.

**Tools:** none outside the office: `office/usage.py` (trace log, local Claude/Codex session files).

**Permissions:** read-only, no approvals.

**Skipping spent providers:** `office.yaml` `quota:` sets limits. In `complete()` a provider whose count (today for `daily_requests`, this month for `monthly_requests`) has reached its limit is skipped like a provider without a key, and the chain moves on (the local model has no limit). `budget_usd_month` from `office.yaml` replaces `OFFICE_MONTHLY_BUDGET_USD`. The error text separates `atlandı (anahtar yok)`, `atlandı (kota)` and `hata`.

**Quota values: doğrulanmadı.** The limits in `office.yaml` (openrouter 50/day, groq 1000/day, gemini 250/day, cohere 1000/month, cloudflare 300/day) were taken from the plan and have not been checked against the provider pages; check them at setup and edit `office.yaml`.

**Proactive:** `event: threshold`, `cron: 0 20 * * *`. Panel has a "run now" button.

**Example tasks:**
1. "Kotalarım nasıl?"
2. "Bu ay bütçenin ne kadarını harcadım?"

**Known limits:**
- Counts only calls made through this office (trace log); usage on the provider side from other tools is not seen.
- Error traces count as calls too (a failed request usually still uses quota).
- The day and month are the local calendar day/month, not the provider's reset time.
- `cohere` is enforced monthly from the same trace log.
