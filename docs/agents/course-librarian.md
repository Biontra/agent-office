# Agent card: course-librarian (Ders kütüphanecisi)

**What it does:** Answers questions from the user's course notes (`.pdf` and `.txt`) and cites every claim as `<file> s.<page>`. Code checks the citations after the model answers: a file/page that was not among the retrieved pages is added to the output errors as `kaynakta yok: s.<n>`.

**Model:** `cohere/command-r-08-2024` (fallback `gemini/gemini-flash-lite-latest` -> `ollama/qwen3:4b-instruct`). Why: grounded answers with citations from supplied passages. The model name is unverified offline and must be confirmed from the setup trial list.

**Search (decision, spec section 11):** first version is SQLite FTS5 keyword search (`unicode61 remove_diacritics 2`, prefix match, bm25 ranking), not embeddings: nothing is downloaded, data never leaves the machine, tests are deterministic. Embeddings are added only if the Plan 3 measurement turns out poor.

**Tools:** filesystem MCP `list_directory` on `COURSE_DIR` (default `examples/courses`); if MCP is down it lists the folder directly and says `MCP kapalı: filesystem`. Pages are indexed into `memory/courses.db`; unchanged files (same mtime) are skipped, broken files are skipped and reported as `okunamadı: <name>: <reason>`. Indexing runs under `HEAVY_LOCK` (`office/heavy.py`).

**Permissions:** read-only, no approvals.

**Proactive:** `event: new_file:${COURSE_DIR:-examples/courses}` - a trigger run only re-indexes and answers `<n> yeni sayfa` without calling a model.

**Example tasks:**
1. "Newton'un üçüncü yasası nedir?"
2. "Zincir kuralı hangi derste, kaçıncı sayfada?"
3. "MATH101 Hafta 5 notlarında limit tanımı var mı?"

**Known limits:**
- Keyword search only: a question with no shared words with the page finds nothing; Turkish suffixes are handled by prefix matching, not stemming.
- Scanned PDFs without a text layer give empty pages and are not searchable.
- Page numbers for `.txt` come from form-feed (`\f`) separators.
