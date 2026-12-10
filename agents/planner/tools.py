"""planner: study blocks computed in code from the ICS calendar; calendar writes only via approval."""

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from office.calendar_ics import Event, calendar_path, free_slots, read_events
from office.guard import risky_actions_in
from office.mcp_client import McpUnavailable, call_tool

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LOOKAHEAD_DAYS = 28
MAX_PER_DAY = 2

DAYS = {"pazartesi": 0, "salı": 1, "çarşamba": 2, "perşembe": 3, "cuma": 4, "cumartesi": 5, "pazar": 6}
DAY_NAMES = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
PERIODS = [  # longest phrase first
    ("öğleden sonra", (time(12), time(18))),
    ("öğle", (time(12), time(14))),
    ("sabah", (time(6), time(12))),
    ("akşam", (time(18), time(23))),
]
NEGATION = re.compile(r"koyma(yın)?|istemiyorum|olmasın")
SUFFIX = r"(ler|lar|leri|ları|den|dan|de|da|ye|ya|e|a|yi|yı|i|ı|nin|nın|in|ın|ları|leri)?"
DAY_RX = re.compile("(" + "|".join(sorted(DAYS, key=len, reverse=True)) + ")" + SUFFIX)
PERIOD_WORDS = {"öğledensonra": (time(12), time(18)), "öğle": (time(12), time(14)),
                "sabah": (time(6), time(12)), "akşam": (time(18), time(23))}
PERIOD_RX = re.compile("(" + "|".join(sorted(PERIOD_WORDS, key=len, reverse=True)) + ")" + SUFFIX)
EXAM = re.compile(r"\b(s[ıi]nav|midterm|final(?!iz)|quiz|vize)", re.IGNORECASE)
COURSE = re.compile(r"\b[A-Za-z]{2,}\s?\d{2,}[A-Za-z]?\b")


@dataclass
class Block:
    summary: str
    start: datetime
    end: datetime
    reason: str


def _lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def avoid_windows(prefs: list[str]) -> list[tuple[int, time, time]]:
    """Each period applies to the day names read since the previous period."""
    out: list[tuple[int, time, time]] = []
    for pref in prefs or []:
        low = _lower(pref).replace("öğleden sonra", "öğledensonra")
        tokens = re.findall(r"\w+", low)
        if not any(NEGATION.fullmatch(t) for t in tokens):
            continue
        pending: list[int] = []
        for token in tokens:
            day = DAY_RX.fullmatch(token)
            period = PERIOD_RX.fullmatch(token)
            if day:
                pending.append(DAYS[day.group(1)])
            elif period:
                for wd in pending:
                    item = (wd, *PERIOD_WORDS[period.group(1)])
                    if item not in out:
                        out.append(item)
                pending = []
    return out


def exams(events: list[Event]) -> list[Event]:
    return [e for e in events if EXAM.search(e.summary)]


def _course(summary: str) -> str:
    m = COURSE.search(summary)
    return m.group(0).replace(" ", "") if m else (summary.split() or [""])[0]


def _avoid_events(avoid: list, first: date, days: int) -> list[Event]:
    out = []
    for i in range(days):
        d = first + timedelta(days=i)
        for wd, s, e in avoid:
            if d.weekday() == wd:
                out.append(Event("kaçın", datetime.combine(d, s), datetime.combine(d, e)))
    return out


def plan_blocks(events: list[Event], now: datetime, days: int = 7, block_minutes: int = 90,
                avoid: list | None = None) -> list[Block]:
    avoid = avoid or []
    exam_list = sorted((e for e in exams(events) if e.start > now), key=lambda e: e.start)
    exam_day: dict[str, date] = {}
    for e in exam_list:
        exam_day.setdefault(_course(e.summary), e.start.date())
    others = []
    for e in events:
        if EXAM.search(e.summary) or not COURSE.search(e.summary):
            continue
        code = _course(e.summary)
        if code not in exam_day and code not in others:
            others.append(code)
    count: dict[str, int] = {}
    blocks: list[Block] = []
    busy = list(events) + _avoid_events(avoid, now.date(), days)
    need = timedelta(minutes=block_minutes)
    for i in range(days):
        day = now.date() + timedelta(days=i)
        placed = 0
        for s, e in free_slots(busy, day, min_minutes=block_minutes):
            cursor = max(s, now)
            if cursor.minute % 5 or cursor.second or cursor.microsecond:
                cursor = cursor.replace(second=0, microsecond=0) + timedelta(minutes=5 - cursor.minute % 5)
            while placed < MAX_PER_DAY and e - cursor >= need:
                eligible = [c for c, d in exam_day.items() if d > day]
                if eligible:
                    code = min(eligible, key=lambda c: (count.get(c, 0), exam_day[c]))
                    reason = f"{exam_day[code].isoformat()} sınavından önce"
                elif others:
                    code = min(others, key=lambda c: count.get(c, 0))
                    reason = "düzenli tekrar"
                else:
                    return blocks
                count[code] = count.get(code, 0) + 1
                blocks.append(Block(code, cursor, cursor + need, reason))
                placed += 1
                cursor = cursor + need
    return blocks


def _parse_events(text: str) -> list[Event]:
    """One list, or JSON objects back to back (one per line or indented, as the MCP sends them)."""
    decoder, items, pos = json.JSONDecoder(), [], 0
    text = text.strip()
    while pos < len(text):
        data, pos = decoder.raw_decode(text, pos)
        items.extend(data if isinstance(data, list) else [data])
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return [Event(i["summary"], datetime.fromisoformat(i["start"]), datetime.fromisoformat(i["end"]),
                  i.get("location", ""), i.get("uid", "")) for i in items]


def _load_events(start: datetime, end: datetime) -> tuple[list[Event], str]:
    try:
        text = call_tool("calendar", "list_events", {"start": start.isoformat(), "end": end.isoformat()})
        return _parse_events(text), "calendar"
    except McpUnavailable:
        events = read_events(calendar_path(REPO_ROOT), start, end)
        return events, "MCP kapalı: calendar"


def _fmt(e: Event) -> str:
    return f"{DAY_NAMES[e.start.weekday()]} {e.start:%d.%m %H:%M}-{e.end:%H:%M} {e.summary}"


def this_week(events: list[Event], today: date) -> str:
    """Exams from today through Sunday; the model must not calculate the boundary."""
    sunday = today + timedelta(days=6 - today.weekday())
    span = f"{today:%d.%m}-{sunday:%d.%m}"
    upcoming = sorted((e for e in exams(events) if e.start.date() >= today), key=lambda e: e.start)
    due = [e for e in upcoming if e.start.date() <= sunday]

    def label(e):
        return f"{_course(e.summary)} {DAY_NAMES[e.start.weekday()]} {e.start:%d.%m %H:%M}"

    if due:
        return f"Bu hafta ({span}) sınav: " + "; ".join(label(e) for e in due) + "."
    text = f"Bu hafta ({span}) sınav yok."
    if upcoming:
        e = upcoming[0]
        text += f" Sonraki: {label(e)} ({(e.start.date() - today).days} gün sonra)."
    return text


WEEK_ERROR = "bu hafta sınav yok ama cevap haftadışı sınavı bu hafta diyor"
EXAM_DATE = re.compile(r"(?<!\d)\d{2}\.\d{2}(?!\d)")
# A date's dots are not sentence boundaries.
SENTENCE_END = re.compile(r"(?<=[!?])\s*|(?<!\d)\.\s*|\.(?!\d)\s*|\n+")


def _wrong_week_sentences(text: str, sources: dict) -> list[str]:
    if "sınav yok." not in str(sources.get("bu_hafta_sinav") or ""):
        return []
    dates = set(EXAM_DATE.findall(str(sources.get("sinavlar") or "")))
    return [s for s in SENTENCE_END.split(text)
            if "bu hafta" in _lower(s) and dates.intersection(EXAM_DATE.findall(s))]


def postcheck(text: str, sources: dict) -> list[str]:
    return [WEEK_ERROR] if _wrong_week_sentences(text, sources) else []


def after_run(out, sources: dict, context: dict) -> None:
    request = f"{sources.get('gorev', '')} {context.get('sentence', '')}"
    week = str(sources.get("bu_hafta_sinav") or "").strip()
    if "bu hafta" not in _lower(request) or not week:
        return
    text = out.text.replace("bu_hafta_sinav: " + week, week)
    # Remove the detected false claim before clearing its error.
    for sentence in _wrong_week_sentences(text, sources):
        text = text.replace(sentence + ".", "").replace(sentence, "")
    if week not in text:
        text = f"{week}\n\n{text.strip()}"
    out.text = text
    out.errors[:] = [e for e in out.errors if not e.startswith(WEEK_ERROR)]


def gather(task: str, context: dict) -> dict[str, str]:
    if os.getenv("OFFICE_GOOGLE_READ_ACCOUNT") and os.getenv("OFFICE_SHARED_GEMINI_MODEL"):
        # This Mac has a private, direct Google reader, not the sample ICS used in demos.
        # Do not expose private schedule or pretend an example is the user's calendar.
        return {"_skip_model": "1", "_metin": "Bu istekte gerçek takvim kaynağını kullanamadım. "
                "İstediğin günü açıkça yazarsan Google Takvim’den bakabilirim.", "takvim": "okunamadı: doğrulanmış Google okuması yok"}
    now = context.get("now") or datetime.now().replace(second=0, microsecond=0)
    out: dict[str, str] = {"gorev": task}
    start = datetime(now.year, now.month, now.day)
    try:
        events, mcp = _load_events(start, start + timedelta(days=LOOKAHEAD_DAYS))
    except Exception as exc:
        out["takvim"] = f"okunamadı: {exc}"
        out["mcp"] = "okunamadı: calendar"
        return out
    out["mcp"] = mcp
    out["bu_hafta_sinav"] = this_week(events, now.date())
    today = [_fmt(e) for e in events if e.start.date() == now.date()]
    out["bugun"] = f"{DAY_NAMES[now.weekday()]} {now:%d.%m.%Y}: " + ("; ".join(today) if today else "olay yok")
    week_end = start + timedelta(days=7)
    out["takvim"] = "\n".join(_fmt(e) for e in events if e.start < week_end) or "olay yok"
    out["sinavlar"] = "\n".join(_fmt(e) for e in sorted(exams(events), key=lambda e: e.start) if e.end > now) or "sınav yok"
    avoid = avoid_windows(context.get("preferences") or [])
    blocks = plan_blocks(events, now, avoid=avoid)
    out["bloklar_json"] = json.dumps(
        [{"summary": b.summary, "start": b.start.isoformat(), "end": b.end.isoformat(), "reason": b.reason}
         for b in blocks], ensure_ascii=False)
    return out


def actions(text: str, sources: dict, context: dict) -> list[dict]:
    """Only computed blocks, only on an explicit write request. The model text is never a time source."""
    request = f"{context.get('sentence', '')} {sources.get('gorev', '')}"
    if "calendar_write" not in risky_actions_in(request):
        return []
    try:
        blocks = json.loads(sources.get("bloklar_json") or "[]")
    except json.JSONDecodeError:
        return []
    return [{"action": "calendar_write",
             "payload": {"summary": b["summary"], "start": b["start"], "end": b["end"]}} for b in blocks]
