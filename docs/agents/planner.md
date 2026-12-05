# Agent card: planner (Planlayıcı)

**What it does:** Reads the calendar and the exams (events with `sınav|midterm|final|quiz|vize` in the title) and proposes study blocks for the next 7 days: 90 minutes each, at most 2 per day, between 09:00 and 22:00, never over a lecture and never inside a window Kaan said to avoid. The course with the nearest exam gets blocks first, on the days before the exam. Blocks never start before the current time, so re-running after a missed day plans from today.

**Model:** `openrouter/deepseek/deepseek-chat-v3.1:free` (fallback `groq/openai/gpt-oss-120b` → `ollama/qwen3:4b`). Why: short Turkish summary of a list that code already computed. Times are computed in code, so the model cannot invent them.

**Tools:** calendar (office's own ICS server) via MCP `list_events`; if the MCP server is down it reads the ICS file directly and says `MCP kapalı: calendar`.

**Permissions:** read-only on its own. `needs_approval: [calendar_write]`: blocks go to the calendar only after Kaan approves, and only when the request itself asks to write to the calendar (for example "planı takvime ekle"). The model text is never a source of times.

**Inputs:** `CALENDAR_ICS` (path to the ICS file; default `memory/calendar.ics`, seeded from `examples/calendar/kaan.ics`). Kaan's saved preferences such as "Pazartesi sabah toplantı koyma" become avoid windows (day + sabah/öğle/öğleden sonra/akşam + koyma/istemiyorum/olmasın).

**Proactive:** `cron: 0 21 * * *` (evening plan for the coming days). Panel has a "run now" button.

**Example tasks:**
1. "Bu hafta ne çalışayım?"
2. "Midterm'e kadar çalışma planı çıkar ve takvime ekle."
3. "Perşembe sınavım için hangi gün boşum?"

**Known limits:**
- The model name `openrouter/deepseek/deepseek-chat-v3.1:free` is unverified: it could not be checked offline and must be confirmed at setup.
- Course codes are read from titles like `MATH101 Calculus`; a title without such a code is not planned for (only exams use the first word as a fallback).
- Preferences are understood only in the shape day + period + a negation word; other preferences are ignored.
- Block titles are only the course code (for example `MATH101`); the reason is in the answer text.
- Free time ignores travel time and breaks between blocks; all-day events block the whole day.
