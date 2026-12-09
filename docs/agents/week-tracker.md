# Agent card: week-tracker (Hafta takipçisi)

**What it does:** Finds the newest weekly task sheet (`*Week*Tasks*.pdf|txt`), extracts the task list and deadlines, counts the commit rule (min 6 commits, 3 different days, no commits between 00:00 and 05:59) and says what is left before the deadline.

**Model:** `gemini/gemini-flash-lite-latest` (fallback `groq/openai/gpt-oss-120b` → `ollama/qwen3:4b-instruct`). Why: long document reading at a free tier. Dates and commit counts are computed in code, so the model cannot invent them.

**Tools:** file system (pdf via `pypdf`, txt), `git log` for the commit rule.

**Permissions:** read-only. `needs_approval: []`.

**Inputs:** `WEEK_PDF_DIR` (folder where task PDFs land), `WEEK_REPO` (repo the rule is counted on) in `.env`, or `week_tracker.week_dir` / `week_tracker.repo` in `office.local.yaml`. Default demo folder: `examples/week/` (fake sheet).

**Proactive:** `event: new_file:${WEEK_PDF_DIR}` (new sheet arrives) and `cron: 0 18 * * *` (evening check, missing items 48 h before the deadline). Panel has a "run now" button.

**Example tasks:**
1. "Cuma teslimine ne kaldı?"
2. "Bu hafta commit kuralına uyuyor muyum?"
3. "Yeni haftanın görevlerini listele."

**Known limits:**
- Deadlines are found only in the `GÜN DD.MM · HH.MM` shape used by the fellowship sheets (e.g. `TESLİM CUMA 11.12 · 18.00`). The year comes from today.
- Only the newest sheet is read. A broken PDF is reported as `okunamadı: <file>: <reason>`.
- A day name without a label (table header rows) is listed as `tarih`.
