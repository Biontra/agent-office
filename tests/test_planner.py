import json
from datetime import datetime, time
from pathlib import Path

import pytest

from office.agent_runner import load_tools
from office.calendar_ics import Event
from office.config import load_agents
from office.mcp_client import McpUnavailable

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "calendar" / "ornek.ics"
NOW = datetime(2026, 12, 7, 8, 0)  # Monday


@pytest.fixture
def mod():
    return load_tools(load_agents(ROOT / "agents")["planner"])


def _lectures():
    return [
        Event("FENS111 Fizik", datetime(2026, 12, 7, 10), datetime(2026, 12, 7, 11, 50)),
        Event("MATH101 Calculus", datetime(2026, 12, 8, 13), datetime(2026, 12, 8, 14, 30)),
        Event("CMPE113 Programlama", datetime(2026, 12, 9, 9), datetime(2026, 12, 9, 10, 50)),
    ]


def _overlaps(b, e):
    return b.start < e.end and e.start < b.end


def test_avoid_windows_parses_monday_morning(mod):
    assert mod.avoid_windows(["Pazartesi sabah toplantı koyma"]) == [(0, time(6), time(12))]
    assert mod.avoid_windows(["kısa yaz"]) == []


def test_blocks_skip_lectures_and_avoid(mod):
    events = _lectures()
    avoid = mod.avoid_windows(["Pazartesi sabah toplantı koyma"])
    blocks = mod.plan_blocks(events, NOW, avoid=avoid)
    assert blocks
    for b in blocks:
        assert not any(_overlaps(b, e) for e in events)
        if b.start.weekday() == 0:
            assert b.start.time() >= time(12)


def test_exam_subject_first(mod):
    events = _lectures() + [Event("MATH101 Midterm", datetime(2026, 12, 10, 11), datetime(2026, 12, 10, 13))]
    blocks = mod.plan_blocks(events, NOW)
    assert [b.summary for b in blocks[:2]] == ["MATH101", "MATH101"]


def test_blocks_never_in_past(mod):
    now = datetime(2026, 12, 8, 20, 0)  # Tuesday evening
    blocks = mod.plan_blocks(_lectures(), now)
    assert blocks and all(b.start >= now for b in blocks)
    assert all(b.end.hour <= 22 for b in blocks if b.end.date() == now.date())


def test_max_two_blocks_per_day(mod):
    blocks = mod.plan_blocks(_lectures(), NOW, days=3)
    per_day = {}
    for b in blocks:
        per_day[b.start.date()] = per_day.get(b.start.date(), 0) + 1
    assert all(n <= 2 for n in per_day.values())


def test_actions_only_from_computed_blocks(mod):
    blocks = [{"summary": "MATH101", "start": "2026-12-07T13:00:00", "end": "2026-12-07T14:30:00", "reason": "x"}]
    sources = {"bloklar_json": json.dumps(blocks)}
    got = mod.actions("Cuma 03:00'e koydum", sources, {"sentence": "çalışma planını takvime ekle"})
    assert got == [{"action": "calendar_write",
                    "payload": {"summary": "MATH101", "start": "2026-12-07T13:00:00",
                                "end": "2026-12-07T14:30:00"}}]
    assert "03:00" not in json.dumps(got)


def test_no_actions_without_write_request(mod):
    sources = {"bloklar_json": json.dumps([{"summary": "A", "start": "2026-12-07T13:00:00",
                                            "end": "2026-12-07T14:30:00", "reason": ""}])}
    assert mod.actions("Cuma 03:00'e koydum", sources, {"sentence": "bu hafta ne çalışayım?"}) == []


def test_falls_back_to_file_when_calendar_mcp_down(mod, monkeypatch):
    def down(*a, **k):
        raise McpUnavailable("calendar", "kapalı")

    monkeypatch.setattr(mod, "call_tool", down)
    monkeypatch.setenv("CALENDAR_ICS", str(EXAMPLE))
    src = mod.gather("bu hafta ne çalışayım?", {"now": NOW, "preferences": []})
    assert src["mcp"] == "MCP kapalı: calendar"
    assert "FENS111" in src["takvim"]
    assert "MATH101 Midterm" in src["sinavlar"]
    blocks = json.loads(src["bloklar_json"])
    assert blocks and blocks[0]["summary"] == "MATH101"


def test_gather_uses_mcp_when_up(mod, monkeypatch):
    lines = "\n".join(json.dumps({"summary": e.summary, "start": e.start.isoformat(),
                                  "end": e.end.isoformat(), "location": "", "uid": ""})
                      for e in _lectures())
    monkeypatch.setattr(mod, "call_tool", lambda *a, **k: lines)
    src = mod.gather("plan", {"now": NOW, "preferences": []})
    assert src["mcp"] == "calendar"
    assert "FENS111" in src["takvim"]


def test_avoid_windows_period_per_day(mod):
    got = mod.avoid_windows(["Pazartesi sabah, çarşamba akşam koyma"])
    assert got == [(0, time(6), time(12)), (2, time(18), time(23))]
    got = mod.avoid_windows(["Pazartesi ve çarşamba öğleden sonra toplantı olmasın"])
    assert got == [(0, time(12), time(18)), (2, time(12), time(18))]


def test_avoid_windows_ignores_non_negations(mod):
    assert mod.avoid_windows(["Pazartesi sabah toplantı koymak istiyorum"]) == []
    assert mod.avoid_windows(["Pazartesi sabah toplantı koymayı severim"]) == []
    assert mod.avoid_windows(["Pazartesi sabah erken kalkmak istemiyorum"]) == [(0, time(6), time(12))]


def test_avoid_windows_day_word_boundary(mod):
    assert mod.avoid_windows(["pazarlama sabah toplantısı koyma"]) == []
    assert mod.avoid_windows(["Pazar sabah koyma"]) == [(6, time(6), time(12))]
    assert mod.avoid_windows(["Pazartesi sabah koyma"]) == [(0, time(6), time(12))]


def test_exams_word_boundary(mod):
    ev = [Event(n, NOW, NOW) for n in ("Revize toplantısı", "Finalize report", "PHYS Final", "Vize", "SINAV")]
    assert [e.summary for e in mod.exams(ev)] == ["PHYS Final", "Vize", "SINAV"]


def test_block_start_rounded_to_five_minutes(mod):
    blocks = mod.plan_blocks(_lectures(), datetime(2026, 12, 7, 20, 3, 41), days=1, block_minutes=60)
    assert blocks and blocks[0].start == datetime(2026, 12, 7, 20, 5)


def test_gather_reads_pretty_printed_mcp_events(mod, monkeypatch):
    # The real calendar MCP sends one indented JSON object per event, back to back.
    text = "\n".join(json.dumps({"summary": e.summary, "start": e.start.isoformat(),
                                 "end": e.end.isoformat(), "location": "", "uid": ""}, indent=2)
                     for e in _lectures())
    monkeypatch.setattr(mod, "call_tool", lambda *a, **k: text)
    src = mod.gather("fizik dersim ne zaman", {"now": NOW, "preferences": []})
    assert src["mcp"] == "calendar"
    assert "FENS111" in src["takvim"]


def test_gather_lists_todays_events_separately(mod, monkeypatch):
    # "Bugün takvimde ne var" must be answerable without the model working out which day is today.
    text = "\n".join(json.dumps({"summary": e.summary, "start": e.start.isoformat(),
                                 "end": e.end.isoformat()}) for e in _lectures())
    monkeypatch.setattr(mod, "call_tool", lambda *a, **k: text)
    src = mod.gather("bugün takvimde ne var", {"now": NOW, "preferences": []})
    assert src["bugun"].startswith("Pazartesi 07.12.2026")
    assert "FENS111" in src["bugun"] and "MATH101" not in src["bugun"]


def test_gather_says_plainly_when_today_is_empty(mod, monkeypatch):
    monkeypatch.setattr(mod, "call_tool", lambda *a, **k: "")
    src = mod.gather("bugün ne var", {"now": NOW, "preferences": []})
    assert "olay yok" in src["bugun"]


def _exam(day, course="MATH101"):
    return Event(f"{course} Midterm", datetime(2026, 12, day, 11), datetime(2026, 12, day, 13))


def test_this_week_no_exam_reports_next(mod, monkeypatch):
    monkeypatch.setattr(mod, "_load_events", lambda *a: ([_exam(15)], "calendar"))
    src = mod.gather("Bu hafta sınavım var mı?", {"now": NOW})
    assert src["bu_hafta_sinav"] == (
        "Bu hafta (07.12-13.12) sınav yok. Sonraki: MATH101 Salı 15.12 11:00 (8 gün sonra).")


def test_this_week_includes_today_and_sunday_excludes_next_monday(mod, monkeypatch):
    monkeypatch.setattr(mod, "_load_events", lambda *a: (
        [_exam(14, "CMPE113"), _exam(13, "FENS111"), _exam(7)], "calendar"))
    src = mod.gather("bu hafta", {"now": NOW})
    assert src["bu_hafta_sinav"] == (
        "Bu hafta (07.12-13.12) sınav: MATH101 Pazartesi 07.12 11:00; FENS111 Pazar 13.12 11:00.")


def test_this_week_starts_today_not_monday(mod):
    assert mod.this_week([_exam(7), _exam(14)], datetime(2026, 12, 13).date()) == (
        "Bu hafta (13.12-13.12) sınav yok. Sonraki: MATH101 Pazartesi 14.12 11:00 (1 gün sonra).")
    assert mod.this_week([], NOW.date()) == "Bu hafta (07.12-13.12) sınav yok."


def test_postcheck_flags_outside_week_date_in_same_sentence(mod):
    src = {"bu_hafta_sinav": "Bu hafta (07.12-13.12) sınav yok.",
           "sinavlar": "Salı 15.12 11:00-13:00 MATH101 Midterm"}
    assert mod.postcheck("Bu haftaki sınavın MATH101 15.12 saat 11:00.", src)
    assert mod.postcheck("Bu hafta sınav yok. Sonraki sınav 15.12 saat 11:00.", src) == []
    assert mod.postcheck(src["bu_hafta_sinav"], src) == []


def test_after_run_prepends_week_and_clears_only_related_error(mod):
    from office.agent_runner import AgentOutput
    week = "Bu hafta (07.12-13.12) sınav yok."
    src = {"gorev": "Bu hafta sınavım var mı?", "bu_hafta_sinav": week,
           "sinavlar": "Salı 15.12 11:00-13:00 MATH101 Midterm"}
    wrong = "Bu hafta MATH101 sınavı 15.12 saat 11:00."
    out = AgentOutput(agent="planner", text=wrong, errors=mod.postcheck(wrong, src) + ["başka hata"])
    mod.after_run(out, src, {})
    assert out.text.startswith(week + "\n\n")
    assert out.errors == ["başka hata"]
    assert mod.postcheck(out.text, src) == []
    mod.after_run(out, src, {})
    assert out.text.count(week) == 1


def test_after_run_does_not_prepend_for_unrelated_task(mod):
    from office.agent_runner import AgentOutput
    out = AgentOutput(agent="planner", text="Bugün ders yok.")
    mod.after_run(out, {"gorev": "Bugün ne var?", "bu_hafta_sinav": "Bu hafta (07.12-13.12) sınav yok."}, {})
    assert out.text == "Bugün ders yok."
