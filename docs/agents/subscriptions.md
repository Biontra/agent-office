# Agent card: subscriptions (AI ve abonelik)

**What it does:** Finds subscriptions (Claude, ChatGPT, Gemini, Higgsfield, Cursor, GitHub and any charge that repeats in 2+ months within 10% of the same amount) from card statements, computes the next renewal (last charge + 1 month, clamped to month end), lists renewals due in the next 3 days, shows token and call counts, and lists invoice mails. All numbers and dates are computed in code.

**Model:** `ollama/tutar-qwen-q4km` (fallback `ollama/qwen3:4b-instruct`). `sensitive: true`: the chain is local only and the output is never shown to a cloud model.

**Tools:** statement files (CSV `tarih,aciklama,tutar,para`, or PDF lines `DD.MM.YYYY <açıklama> <-1.234,56>`), `.eml` invoice mails, usage counters (`office/usage.py`).

**Permissions:** read-only. It proposes no actions (no `actions` function): cancelling and paying appear only as advice in the text.

**Inputs:** `STATEMENT_DIR` (default `examples/statement`), `INBOX_DIR` (default `examples/inbox`). Usage: `~/.claude/projects/**/*.jsonl` (`message.usage` token numbers) and `~/.codex/sessions/**/*.jsonl` (`token_count` events), records dated in the last 7 days (each line by its own timestamp); only numbers are read, never message text. Missing folder gives `kayıt yok`.

**Proactive:** `cron: 0 9 * * *`; `has_news` is true only when a renewal is due soon.

**Example tasks:**
1. "Bu ay hangi abonelikler yenileniyor?"
2. "AI aboneliklerime ne kadar ödüyorum?"

**Known limits:**
- The model name `ollama/tutar-qwen-q4km` must exist locally; otherwise the fallback runs.
- Renewal is estimated from the last charge; if the statement is old, the date may be in the past.
- Amounts are not converted between currencies. PDF lines are assumed to be TRY.
- Codex token_count format is read as running totals (last event per file); other log formats show 0.
- Provider call counts need the office store and count only calls the office made.
