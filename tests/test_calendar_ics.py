import shutil
from datetime import date, datetime
from pathlib import Path

import pytest

from office.calendar_ics import Event, add_event, calendar_path, free_slots, read_events

EXAMPLE = Path("examples/calendar/ornek.ics")


def test_recurring_lecture_expands():
    events = read_events(EXAMPLE, datetime(2026, 12, 7), datetime(2026, 12, 21))
    assert [e.summary for e in events].count("FENS111 Fizik") == 2
    assert events == sorted(events, key=lambda e: e.start)


def test_exam_is_listed():
    events = read_events(EXAMPLE, datetime(2026, 12, 1), datetime(2026, 12, 31))
    assert any(e.summary == "MATH101 Midterm" for e in events)


def _ev(h1, m1, h2, m2):
    d = datetime(2026, 12, 8)
    return Event("x", d.replace(hour=h1, minute=m1), d.replace(hour=h2, minute=m2))


def test_free_slots_skip_events():
    events = [_ev(10, 0, 12, 0), _ev(12, 30, 13, 0)]
    slots = free_slots(events, date(2026, 12, 8), min_minutes=60)
    d = datetime(2026, 12, 8)
    assert slots == [
        (d.replace(hour=9), d.replace(hour=10)),
        (d.replace(hour=13), d.replace(hour=22)),
    ]


def test_add_event_roundtrip(tmp_path):
    ics = tmp_path / "c.ics"
    shutil.copy(EXAMPLE, ics)
    uid = add_event(ics, "Study", datetime(2026, 12, 9, 15), datetime(2026, 12, 9, 16))
    assert uid
    got = read_events(ics, datetime(2026, 12, 9), datetime(2026, 12, 10))
    assert any(e.summary == "Study" and e.uid == uid for e in got)


def test_add_event_rejects_reversed_times(tmp_path):
    ics = tmp_path / "c.ics"
    shutil.copy(EXAMPLE, ics)
    with pytest.raises(ValueError):
        add_event(ics, "Bad", datetime(2026, 12, 9, 16), datetime(2026, 12, 9, 15))


def test_calendar_path_copies_example_once(tmp_path):
    (tmp_path / "examples/calendar").mkdir(parents=True)
    ex = tmp_path / "examples/calendar/ornek.ics"
    shutil.copy(EXAMPLE, ex)
    before = ex.read_bytes()
    p = calendar_path(tmp_path, env={})
    assert p == tmp_path / "memory/calendar.ics"
    assert p.read_bytes() == before
    p.write_text(p.read_text() + "\n")
    changed = p.read_bytes()
    assert calendar_path(tmp_path, env={}) == p
    assert p.read_bytes() == changed
    assert ex.read_bytes() == before


def test_calendar_path_env_wins(tmp_path):
    assert calendar_path(tmp_path, env={"CALENDAR_ICS": "/x/y.ics"}) == Path("/x/y.ics")


def _write_ics(path, body):
    path.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\n" + body + "END:VCALENDAR\r\n"
    )


def test_utc_event_converted_to_istanbul(tmp_path):
    ics = tmp_path / "u.ics"
    _write_ics(ics, "BEGIN:VEVENT\r\nUID:u1\r\nDTSTAMP:20261201T000000Z\r\nSUMMARY:Utc\r\n"
               "DTSTART:20261208T070000Z\r\nDTEND:20261208T080000Z\r\nEND:VEVENT\r\n")
    ev = read_events(ics, datetime(2026, 12, 8), datetime(2026, 12, 9))
    assert [(e.start, e.end) for e in ev] == [(datetime(2026, 12, 8, 10), datetime(2026, 12, 8, 11))]


def test_tzid_event_converted_to_istanbul(tmp_path):
    ics = tmp_path / "t.ics"
    _write_ics(ics, "BEGIN:VEVENT\r\nUID:t1\r\nDTSTAMP:20261201T000000Z\r\nSUMMARY:Berlin\r\n"
               "DTSTART;TZID=Europe/Berlin:20261208T090000\r\nDTEND;TZID=Europe/Berlin:20261208T100000\r\nEND:VEVENT\r\n")
    ev = read_events(ics, datetime(2026, 12, 8), datetime(2026, 12, 9))
    assert [e.start for e in ev] == [datetime(2026, 12, 8, 11)]


def test_add_event_atomic_and_utc_dtstamp(tmp_path):
    ics = tmp_path / "c.ics"
    shutil.copy(EXAMPLE, ics)
    add_event(ics, "Study", datetime(2026, 12, 9, 15), datetime(2026, 12, 9, 16))
    assert list(tmp_path.glob("*.tmp")) == []
    import re

    stamps = re.findall(r"DTSTAMP:(\S+)", ics.read_text())
    assert stamps and stamps[-1].endswith("Z")
