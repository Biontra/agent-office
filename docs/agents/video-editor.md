# Agent card: video-editor (Video kurgu)

**What it does:** Finds silences and filler words in a video and prepares a cut list in code. Silences come from `ffmpeg silencedetect` (-35 dB, at least 0.8 s); filler words (`eee`, `ıı`, `şey`, `yani`, standing alone) come from the Whisper json transcript. `cut_list` merges both into the ranges to remove: sorted, 0.15 s inside each edge, none shorter than 0.3 s. The model only explains the list; it never produces or changes cut times.

**Model:** `openrouter/nvidia/nemotron-3.5-super-vl:free` (fallback `gemini/gemini-3.6-flash`, `ollama/qwen3:8b`). Why: it only summarizes a code-computed list, so a fast free model is enough; the video itself never leaves the Mac.

**Tools:** local `ffmpeg` (`FFMPEG_BIN`, default `ffmpeg`) and local Whisper through the `recording-notes` `transcribe` (same cache, `output_format="json"`, cache file `<sha1>.json`). Both run under `HEAVY_LOCK`, one at a time. Sources: `video`, `sure`, `kesimler_json`, `metin` (cut at 20000 characters).

**Permissions:** `needs_approval: [video_cut]`; `video_cut` is also in the guard's `IRREVERSIBLE` set. A task with a cut request (`kes|kurgula|sessizlikleri at|edit`) makes one proposal `{"action": "video_cut", "payload": {"input": <path>, "cuts": <kesimler_json>}}`; it waits in the panel. After approval the office keeps the parts outside the cuts, joins them and writes a NEW file `outbox/video/<name>_kurgu.mp4` (`_kurgu_2`, ... when it exists). The original is only read, never touched. Empty `cuts`, a missing input or an unreadable duration gives `uygulanmadı: eksik bilgi`.

**Inputs:** `VIDEO_DIR` in `.env` (newest video there, or the file named in the task); optional `WHISPER_BIN`, `WHISPER_MODEL`, `FFMPEG_BIN`.

**Proactive:** `event: new_file:${VIDEO_DIR}`. A trigger run only prepares the cut proposal for the new file; it never cuts.

**Example tasks:**
1. "Son videodaki sessizlikleri kes."
2. "ders.mp4 dosyasını kurgula."
3. "Videoda kaç saniyelik sessizlik var?" (no proposal, just the summary)

**Known limits:**
- Filler detection needs Whisper; without word timings only a segment made purely of filler words is found. If Whisper fails, the list has silences only.
- Silence threshold is fixed (-35 dB, 0.8 s); a noisy room can hide silences.
- Cutting re-encodes the video, so it is slow on long files and the result is a new, re-encoded mp4.
- No `silence_end` at the very end of a file means that last silence is not cut.
