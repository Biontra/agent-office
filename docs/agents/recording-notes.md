# Agent card: recording-notes (Kayıt özetleyici)

**What it does:** Takes the newest lecture recording in `RECORDINGS_DIR` (or the file named in the task; `.m4a .mp3 .wav .aiff .mp4 .mov`), transcribes it locally with Whisper, links it to a course by the course code in the file name (`FENS-111` = `FENS111`, case-insensitive; codes come from `COURSES_FILE`, default `examples/courses.yaml`), and writes a summary note.

**Model:** `cloudflare/@cf/meta/llama-3.3-70b-instruct-fp8-fast` (fallback `gemini/gemini-flash-lite-latest` -> `ollama/qwen3:4b-instruct`). Only the transcript text goes to the model; audio never leaves the machine.

**Tools:** none (`tools: []` in `agent.yaml`); the agent lists the recordings folder with its own code and uses local Whisper. No network tool.

**Permissions:** `needs_approval: []`. The only write is the summary note under `memory/notes/`, which is local and reversible; the agent never sends, deletes or changes the calendar.

**Whisper:** `WHISPER_BIN` (default `whisper`), `WHISPER_MODEL` (default `small`), language Turkish. Runs under `HEAVY_LOCK`. Transcripts are cached at `memory/transcripts/<sha1 of file bytes>.txt`, so the same file is never transcribed twice.

**Output:** the runner's `after_run` hook calls the agent's `save_note`, which writes `memory/notes/<course>/<recording name>.md` (`diger` when no course matched). Local and reversible, so no approval.

**Sources:** `kayit` (file name), `ders` (course code or `ders bulunamadı`), `metin` (up to 20000 chars; if cut, ends with `[kesildi: <n> karakter]`). A Whisper failure becomes `metin = okunamadı: whisper başarısız: <last stderr line>`; the agent does not crash and no note is saved.

**Proactive:** `event: new_file:${RECORDINGS_DIR}`.

**Example tasks:**
1. "Son kaydı özetle"
2. "FENS111_hafta4.m4a kaydından not çıkar"

**Known limits:**
- Long recordings take minutes on CPU; the heavy lock blocks the local model meanwhile.
- Only the first 20000 characters are summarized.
- Course matching is by file name only.
