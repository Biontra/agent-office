# Agent card: threejs-explainer (Three.js açıklama sahnesi)

**What it does:** Turns a topic (from the task, or from the first page of a new course note) into a vertical 1080x1920 Three.js explainer scene, no Blender. The model writes only two functions, `buildScene(THREE, scene, camera, renderer)` and `update(t)`; the page shell (canvas, pinned three.js, `?t=<seconds>` jump, record button) is fixed in `scene_shell.html`. Code checks the model's JS, wraps it in the shell and saves one self-contained HTML file.

**Model:** `openrouter/nvidia/nemotron-3.5-lightning:free` (live-tested 6 Dec; the earlier Qwen3 Coder free model was withdrawn); fallback `gemini/gemini-flash-lite-latest`, `ollama/qwen3:4b-instruct`. Why: a fast free model is enough for short scene scripts; the output is checked by code anyway.

**Tools:** none through MCP. Local `node --check` (temporary `.mjs`) for syntax. Page loads three.js only from `https://cdn.jsdelivr.net/npm/three@0.170.0/` (import map); no other external resource. Sources: `konu`, `sure` (task duration, default 20 s, clamped to 10-60), `ders_notu` (first page of the new note, trigger runs only).

**Permissions:** `needs_approval: []`. The only side effect is a local file `outbox/scenes/<slug>.html`; nothing is sent, deleted or run. A scene with findings (missing `buildScene`/`update`, `import`, `fetch(`, `XMLHttpRequest`, `localStorage`, `http` address, `</script`, syntax error) is NOT saved; findings go to the run's errors (single attempt, no retry).

**Inputs:** `COURSE_DIR` in `.env` for the trigger (default `examples/courses`).

**Proactive:** `event: new_file:${COURSE_DIR:-examples/courses}`. A new course note produces a 20 s explainer scene draft for a topic taken from its first page. Shares the trigger with `course-librarian`.

**Example tasks:**
1. "Newton'un üçüncü yasasını 30 saniyelik anlat."
2. "Dönen bir küple açısal momentumu göster."
3. (trigger) a new `FENS111_Lecture_3.txt` appears in the course folder.

**Known limits:**
- The scene is never opened in a browser automatically; only format and syntax are checked. Visual quality is judged by the user's own eyes.
- Recording is `.webm` and the user presses the "Videoya kaydet" button (needs a browser with WebGL and MediaRecorder).
- `.webm` to `.mp4` conversion and editing are not this agent's job: `video-editor` picks files up under `outbox/video/`.
- Only one attempt per run; a bad scene is reported, not repaired.
- The model name is not verified online yet; confirm it at setup.
