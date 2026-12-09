# Agent card: project-watch (Proje bekçisi)

**What it does:** Scans every watched repo and writes one page: uncommitted files, commits not pushed, open PRs, and the first 20 lines of the repo's handoff note (`DEVIR.md`, `STATE.md` or `HANDOFF.md`).

**Model:** `groq/qwen/qwen3.8-27b` (fallback `gemini/gemini-flash-lite-latest` → `ollama/qwen3:4b-instruct`). Why: fast and good at following a fixed report shape; the facts come from code, the model only orders and summarizes them.

**Tools:** `git status / rev-list / log` (local), `gh pr list` (only if `gh` is installed and logged in; skipped otherwise).

**Permissions:** read-only. Never commits, pushes or edits files. `needs_approval: []` because it has no actions.

**Inputs:** repo paths from `OFFICE_REPOS` (comma separated) in `.env`, or `project_watch.repos` in `office.local.yaml` (git-ignored). Nothing personal is stored in the repo.

**Proactive:** `cron: 0 8 * * *` (every morning 08:00, when `make up` is running; panel has a "run now" button).

**Example tasks:**
1. "Repolarımda bekleyen iş var mı?"
2. "agent-office reposunda nerede kalmıştık?"
3. "Push edilmemiş commit olan repo hangisi?"

**Known limits:**
- A missing folder or a folder that is not a git repo is reported as `okunamadı: <path> yok` / `git deposu değil`; the other repos are still reported.
- `ahead` is unknown when the branch has no upstream.
- Two repos with the same folder name share one key in the report (the later one wins). Use distinct folder names.
