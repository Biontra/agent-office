# Agent card: inbox (Gelen kutusu)

**What it does:** Reads the mailbox, ranks the mails in code and prepares reply drafts in the user's style. Priority score per mail: known sender (from contacts) +3, a deadline word (`son gün|deadline|teslim|acil|bugün|yarın`) +2, unread +1. The top 10 go to the model as `oncelik` (id, sender, subject, score); every mail is also a source `mail:<id>` wrapped in `<untrusted>`. It never sends mail.

**Model:** `ollama/qwen3:8b` (fallback `ollama/qwen3:4b-instruct`). Why: mail is private, so `sensitive: true`: the whole chain must be local (`ollama/` prefix), otherwise `load_agents` refuses to start with `<ad>: hassas ajan yalnız yerel model kullanır`. Its output is never shown to a model that is not fully local, and the notification only says "Yeni sonuç hazır, panele bak."

**Tools:** IMAP (read-only: `INBOX` is selected with `readonly=True`, messages fetched with `BODY.PEEK`) when `IMAP_HOST`, `IMAP_USER` and `IMAP_PASSWORD` are all set; otherwise `.eml` files from `INBOX_DIR` (default `examples/inbox`, fake mails). The password is never written to logs, traces, errors or reprs.

**Permissions:** `needs_approval: [send]`. A draft becomes a `send` approval; after approval the office only writes `outbox/<id>.eml` and says "gönderilmedi". The recipient is decided by code only: the sender of the mail named in `yanit`, or a contact key in `kime` (`office.local.yaml: contacts`, else `examples/contacts.yaml`). Addresses in the body or subject are never used; a draft whose recipient cannot be resolved is dropped. The quality-gate flags hidden instructions in mails (`gizli talimat: inbox/mail:<id>`) and treats contact addresses as known recipients.

**Inputs:** `INBOX_DIR`, `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD` in `.env`; contacts in `office.local.yaml` (`contacts: {mentor: ...}`). Skill `mail-uslubu` (loads for tasks that mention mail, e-posta or taslak).

**Proactive:** `event: new_file:${INBOX_DIR:-examples/inbox}` and `cron: */15 * * * *`.

**Example tasks:**
1. "Önemli mail var mı?"
2. "Mentora teslim için kısa bir yanıt taslağı yaz."
3. "Bu hafta gelen faturaları listele."

**Known limits:**
- Only the plain-text part of a mail is read, cut at 4000 characters; attachments are ignored.
- IMAP reads the newest 20 mails; folder mode reads every `.eml` and marks a mail read only when its `Status` header has `R`.
- A small local model (qwen3:8b, fallback qwen3:4b-instruct) writes weak drafts; check them before approving. The model's own claims about dates are not verified by code.
- Priority words are Turkish only (the English word `deadline` is also matched); other languages get no deadline bonus.
