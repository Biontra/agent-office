"""Read (and, for approved executors only, append to) a local ICS calendar.

All datetimes are naive local time (Europe/Istanbul).
"""

import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events


@dataclass
class Event:
    summary: str
    start: datetime
    end: datetime
    location: str = ""
    uid: str = ""


def calendar_path(office_dir: Path, env=os.environ) -> Path:
    custom = env.get("CALENDAR_ICS")
    if custom:
        return Path(custom)
    office_dir = Path(office_dir)
    target = office_dir / "memory" / "calendar.ics"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(office_dir / "examples" / "calendar" / "ornek.ics", target)
    return target


TZ = ZoneInfo("Europe/Istanbul")


def _naive(value) -> datetime:
    if not isinstance(value, datetime):  # all-day event
        return datetime(value.year, value.month, value.day)
    if value.tzinfo is not None:
        return value.astimezone(TZ).replace(tzinfo=None)
    return value


def read_events(path: Path, start: datetime, end: datetime) -> list[Event]:
    cal = icalendar.Calendar.from_ical(Path(path).read_bytes())
    found = recurring_ical_events.of(cal).between(start, end)
    events = []
    for comp in found:
        s = _naive(comp.get("DTSTART").dt)
        e = comp.get("DTEND")
        e = _naive(e.dt) if e is not None else s
        events.append(
            Event(
                summary=str(comp.get("SUMMARY", "")),
                start=s,
                end=e,
                location=str(comp.get("LOCATION", "")),
                uid=str(comp.get("UID", "")),
            )
        )
    return sorted(events, key=lambda ev: ev.start)


def add_event(path: Path, summary: str, start: datetime, end: datetime) -> str:
    if start >= end:
        raise ValueError("başlangıç bitişten önce olmalı")
    path = Path(path)
    cal = icalendar.Calendar.from_ical(path.read_bytes())
    uid = f"{uuid.uuid4()}@agent-office"
    ev = icalendar.Event()
    ev.add("uid", uid)
    ev.add("summary", summary)
    ev.add("dtstart", start)
    ev.add("dtend", end)
    ev.add("dtstamp", datetime.now(timezone.utc))
    cal.add_component(ev)
    data = cal.to_ical()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return uid


def free_slots(
    events: list[Event],
    day: date,
    start_hour: int = 9,
    end_hour: int = 22,
    min_minutes: int = 60,
) -> list[tuple[datetime, datetime]]:
    day_start = datetime(day.year, day.month, day.day, start_hour)
    day_end = datetime(day.year, day.month, day.day, end_hour)
    slots = []
    cursor = day_start
    for ev in sorted(events, key=lambda e: e.start):
        if ev.end <= cursor or ev.start >= day_end:
            continue
        if ev.start > cursor and ev.start - cursor >= timedelta(minutes=min_minutes):
            slots.append((cursor, ev.start))
        cursor = max(cursor, ev.end)
    if day_end > cursor and day_end - cursor >= timedelta(minutes=min_minutes):
        slots.append((cursor, day_end))
    return slots
