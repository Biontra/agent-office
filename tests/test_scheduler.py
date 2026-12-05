from datetime import datetime
from pathlib import Path

import pytest

from office.agent_runner import AgentOutput
from office.scheduler import Trigger, cron_due, events_soon, new_files, parse_trigger, start, tick
from office.secretary import OfficeReply
from office.store import Store
from office.calendar_ics import Event

MON_8 = datetime(2026, 12, 7, 8, 0)  # Monday
TUE_8 = datetime(2026, 12, 8, 8, 0)


# --- cron ---
def test_cron_due_matches_minute():
    assert cron_due("30 14 * * *", datetime(2026, 12, 7, 14, 30), None)
    assert not cron_due("30 14 * * *", datetime(2026, 12, 7, 14, 31), None)
    assert cron_due("1,5 * * * *", datetime(2026, 12, 7, 9, 5), None)


def test_cron_step_and_dow():
    assert cron_due("*/15 * * * *", datetime(2026, 12, 7, 9, 45), None)
    assert not cron_due("*/15 * * * *", datetime(2026, 12, 7, 9, 46), None)
    assert cron_due("0 8 * * 1", MON_8, None)
    assert not cron_due("0 8 * * 1", TUE_8, None)
    sunday = datetime(2026, 12, 6, 8, 0)
    assert cron_due("0 8 * * 0", sunday, None) and cron_due("0 8 * * 7", sunday, None)


def test_cron_catches_up_missed_minute():
    assert cron_due("0 8 * * *", datetime(2026, 12, 7, 8, 1), datetime(2026, 12, 7, 7, 59))
    assert not cron_due("0 8 * * *", datetime(2026, 12, 7, 8, 1), datetime(2026, 12, 7, 8, 0, 20))


def test_cron_lookback_capped_at_24h():
    long_ago = datetime(2026, 12, 1, 0, 0)
    assert not cron_due("0 5 * * 3", datetime(2026, 12, 7, 9, 0), long_ago)  # Wed 2 Dec slot is >24h old
    assert cron_due("0 8 * * *", datetime(2026, 12, 7, 9, 0), long_ago)  # today's slot is within 24h


# --- parsing ---
def test_parse_cron_and_events():
    t = parse_trigger("cron: 0 9 * * *", {})
    assert (t.kind, t.arg, t.enabled) == ("cron", "0 9 * * *", True)
    t = parse_trigger("event: before_event:fizik|fens111:60", {})
    assert t.kind == "before_event" and t.arg == "fizik|fens111:60" and t.enabled
    assert parse_trigger("event: threshold", {}).kind == "threshold"
    assert parse_trigger("bunu anlamadım", {}).enabled is False
    assert parse_trigger("bunu anlamadım", {}).reason == "anlaşılmadı"
    assert parse_trigger("cron: 0 9 *", {}).reason == "anlaşılmadı"


def test_before_output_is_secretary_hook():
    t = parse_trigger("event: before_output", {})
    assert (t.kind, t.enabled, t.reason) == ("before_output", True, "her çıktıdan önce sekreter çalıştırır")


def test_unset_env_disables_trigger():
    t = parse_trigger("event: new_file:${RECORDINGS_DIR}", {})
    assert t.enabled is False and t.reason == "RECORDINGS_DIR yok"
    assert parse_trigger("event: new_file:${RECORDINGS_DIR}", {"RECORDINGS_DIR": ""}).enabled is False
    ok = parse_trigger("event: new_file:${RECORDINGS_DIR}", {"RECORDINGS_DIR": "/x/rec"})
    assert ok.enabled and ok.arg == "/x/rec"


def test_default_expands_when_unset_or_empty():
    raw = "event: new_file:${COURSE_DIR:-examples/courses}"
    assert parse_trigger(raw, {}).arg == "examples/courses"
    assert parse_trigger(raw, {"COURSE_DIR": ""}).arg == "examples/courses"
    assert parse_trigger(raw, {"COURSE_DIR": "/d"}).arg == "/d"
    assert parse_trigger(raw, {}).raw == raw


def test_real_agent_triggers_parse():
    from office.config import load_agents
    specs = load_agents(Path(__file__).resolve().parent.parent / "agents")
    for spec in specs.values():
        for raw in spec.triggers:
            t = parse_trigger(raw, {})
            assert t.kind != "?" and (t.enabled or t.reason), (spec.name, raw)
    assert parse_trigger(specs["course-librarian"].triggers[0], {}).arg == "examples/courses"


# --- new files ---
def test_new_file_first_scan_is_baseline(tmp_path, store):
    folder = tmp_path / "in"
    folder.mkdir()
    for i in range(50):
        (folder / f"f{i}.pdf").write_text("x")
    t = Trigger("new_file", str(folder), "r", True, "")
    assert new_files(t, store) == []
    assert new_files(t, store) == []
    (folder / "yeni.pdf").write_text("y")
    assert [p.name for p in new_files(t, store)] == ["yeni.pdf"]
    assert new_files(t, store) == []


def test_new_file_missing_folder(tmp_path, store):
    assert new_files(Trigger("new_file", str(tmp_path / "yok"), "r", True, ""), store) == []


# --- before_event ---
def ev(summary, start, uid="u1"):
    return Event(summary=summary, start=start, end=start, uid=uid)


def test_before_event_once(store):
    t = Trigger("before_event", "fizik|fens111:60", "r", True, "")
    now = datetime(2026, 12, 7, 9, 0)
    events = [ev("FENS111 Fizik dersi", datetime(2026, 12, 7, 9, 45)), ev("Diş", datetime(2026, 12, 7, 9, 30), "u2"),
              ev("Fizik geç", datetime(2026, 12, 7, 12, 0), "u3")]
    assert [e.uid for e in events_soon(t, events, now, store)] == ["u1"]
    assert events_soon(t, events, now, store) == []


# --- tick ---
def make(tmp_path, agents):
    """agents: name -> dict(triggers=[...], sensitive=bool, news=bool|None)"""
    (tmp_path / "office.yaml").write_text(
        "budget_usd_month: 5\nagents_dir: agents\ndb_path: memory/office.db\n"
        "secretary:\n  model: groq/plan\n  triggers:\n    - \"cron: 0 8 * * 1\"\n"
        "quota:\n  groq: {daily_requests: 10}\n")
    for name, cfg in agents.items():
        d = tmp_path / "agents" / name
        d.mkdir(parents=True)
        local = cfg.get("sensitive")
        trig = "\n".join(f"  - \"{t}\"" for t in cfg["triggers"])
        (d / "agent.yaml").write_text(
            f"role: r\nmodel: {'ollama' if local else 'groq'}/m\nsensitive: {str(bool(local)).lower()}\n"
            f"triggers:\n{trig}\n")
        if cfg.get("news") is not None:
            (d / "tools.py").write_text(f"def has_news(sources):\n    return {cfg['news']}\n")
    return tmp_path


class Recorder:
    def __init__(self, text="Satır bir\nikinci", sources=None):
        self.calls = []
        self.text, self.sources = text, sources or {}

    def __call__(self, spec, task, context, *, store, task_id, **kw):
        self.calls.append((spec.name, task, context))
        return AgentOutput(agent=spec.name, text=self.text, sources=dict(self.sources))


class Notifier:
    def __init__(self):
        self.sent = []

    def __call__(self, title, body):
        self.sent.append((title, body))
        return True


def fake_secretary(calls):
    def secretary(sentence, **kw):
        calls.append((sentence, kw))
        return OfficeReply("tid", "Brifing metni\ndetay", [], [])
    return secretary


def run_tick(office, now, runner=None, notifier=None, secretary=None, env=None):
    store = Store(office / "memory" / "office.db")
    return tick(now, office_dir=office, store=store, runner=runner or Recorder(),
                secretary=secretary or fake_secretary([]), notifier=notifier or Notifier(), env=env or {})


def test_cron_agent_runs_and_notifies(tmp_path):
    office = make(tmp_path, {"planner": {"triggers": ["cron: 0 21 * * *"]}})
    rec, note = Recorder(), Notifier()
    runs = run_tick(office, datetime(2026, 12, 7, 21, 0), rec, note)
    agent_runs = [r for r in runs if r.agent == "planner"]
    assert len(agent_runs) == 1 and agent_runs[0].notified
    assert note.sent == [("planner", "Satır bir")]
    assert rec.calls[0][2]["trigger"] == "cron: 0 21 * * *"
    # same minute again: lastrun recorded, nothing re-runs
    rec2 = Recorder()
    run_tick(office, datetime(2026, 12, 7, 21, 0), rec2, Notifier())
    assert rec2.calls == []
    store = Store(office / "memory" / "office.db")
    assert store.notifications()[0]["agent"] == "planner"
    assert store.was_seen("lastrun:planner:cron: 0 21 * * *")


def test_no_news_no_notification(tmp_path):
    office = make(tmp_path, {"quota-watch": {"triggers": ["cron: 0 20 * * *"], "news": False}})
    note = Notifier()
    runs = run_tick(office, datetime(2026, 12, 7, 20, 0), Recorder(), note)
    assert [r for r in runs if r.agent == "quota-watch"][0].notified is False
    assert note.sent == []
    assert Store(office / "memory" / "office.db").notifications() == []


def test_empty_text_without_has_news_is_no_news(tmp_path):
    office = make(tmp_path, {"planner": {"triggers": ["cron: 0 21 * * *"]}})
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 21, 0), Recorder(text="  "), note)
    assert note.sent == []


def test_sensitive_notification_hides_content(tmp_path):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: */15 * * * *"], "sensitive": True}})
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 15), Recorder(text="Banka: 4000 TL ödeme"), note)
    assert note.sent == [("inbox", "Yeni sonuç hazır, panele bak.")]
    stored = Store(office / "memory" / "office.db").notifications()
    assert "4000" not in stored[0]["text"] and stored[0]["text"] == "Yeni sonuç hazır, panele bak."


def test_long_body_truncated(tmp_path):
    office = make(tmp_path, {"planner": {"triggers": ["cron: 0 21 * * *"]}})
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 21, 0), Recorder(text="a" * 500), note)
    assert len(note.sent[0][1]) == 120


def test_unset_env_trigger_not_run_by_tick(tmp_path):
    office = make(tmp_path, {"recording-notes": {"triggers": ["event: new_file:${RECORDINGS_DIR}"]}})
    rec = Recorder()
    assert run_tick(office, datetime(2026, 12, 7, 9, 0), rec) == []
    assert rec.calls == []


def test_new_file_trigger_passes_files_and_trigger(tmp_path):
    folder = tmp_path / "rec"
    folder.mkdir()
    (folder / "eski.m4a").write_text("x")
    office = make(tmp_path, {"recording-notes": {"triggers": ["event: new_file:${RECORDINGS_DIR}"]}})
    env = {"RECORDINGS_DIR": str(folder)}
    rec = Recorder()
    assert run_tick(office, datetime(2026, 12, 7, 9, 0), rec, env=env) == []  # baseline
    (folder / "yeni.m4a").write_text("y")
    runs = run_tick(office, datetime(2026, 12, 7, 9, 1), rec, env=env)
    assert len(runs) == 1
    ctx = rec.calls[0][2]
    assert ctx["trigger"] == "event: new_file:${RECORDINGS_DIR}"
    assert ctx["new_files"] == [str(folder / "yeni.m4a")]


def test_relative_folder_resolves_against_office_dir(tmp_path):
    (tmp_path / "examples" / "courses").mkdir(parents=True)
    office = make(tmp_path, {"course-librarian": {"triggers": ["event: new_file:${COURSE_DIR:-examples/courses}"]}})
    rec = Recorder()
    run_tick(office, datetime(2026, 12, 7, 9, 0), rec)  # baseline
    (tmp_path / "examples" / "courses" / "ders.pdf").write_text("x")
    run_tick(office, datetime(2026, 12, 7, 9, 1), rec)
    assert rec.calls[0][2]["new_files"] == [str(tmp_path / "examples" / "courses" / "ders.pdf")]


def test_before_event_trigger_runs_once(tmp_path):
    (tmp_path / "cal.ics").write_text(
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//t//t//EN\nBEGIN:VEVENT\nUID:f1\nSUMMARY:FENS111 Fizik\n"
        "DTSTART:20261207T094500\nDTEND:20261207T105500\nEND:VEVENT\nEND:VCALENDAR\n")
    office = make(tmp_path, {"physics-partner": {"triggers": ["event: before_event:fizik|fens111:60"]}})
    env = {"CALENDAR_ICS": str(tmp_path / "cal.ics")}
    rec = Recorder()
    assert len(run_tick(office, datetime(2026, 12, 7, 9, 0), rec, env=env)) == 1
    assert run_tick(office, datetime(2026, 12, 7, 9, 1), rec, env=env) == []
    assert "FENS111 Fizik" in rec.calls[0][1]


def seed_calls(office, n):
    store = Store(office / "memory" / "office.db")
    for _ in range(n):
        store.log_trace("t", "a", "groq/x", 1, 1, 0.1, 0.0, "ok")


def test_threshold_runs_only_when_over_and_once_per_day_per_list(tmp_path):
    from datetime import date
    (tmp_path / "agents").mkdir()
    qw = Path(__file__).resolve().parent.parent / "agents" / "quota-watch"
    office = make(tmp_path, {"quota-watch": {"triggers": ["event: threshold"]}})
    (office / "agents" / "quota-watch" / "tools.py").write_text((qw / "tools.py").read_text())
    rec = Recorder(sources={"esik": "x"})
    now = datetime.combine(date.today(), datetime.min.time()).replace(hour=10)
    assert run_tick(office, now, rec) == []          # below threshold: no run
    seed_calls(office, 9)                             # 9/10 groq calls today
    assert len(run_tick(office, now, rec)) == 1
    assert run_tick(office, now, rec) == []          # same list, same day
    seed_calls(office, 1)                             # list text changes (10/10)
    assert len(run_tick(office, now, rec)) == 1


def test_before_output_skipped(tmp_path):
    office = make(tmp_path, {"quality-gate": {"triggers": ["event: before_output"]}})
    rec = Recorder()
    assert run_tick(office, datetime(2026, 12, 7, 9, 0), rec) == []


def test_monday_briefing_calls_secretary(tmp_path):
    office = make(tmp_path, {})
    calls, note = [], Notifier()
    runs = run_tick(office, MON_8, secretary=fake_secretary(calls), notifier=note)
    assert len(calls) == 1 and calls[0][0].startswith("Pazartesi brifingi")
    assert calls[0][1]["office_dir"] == office
    assert [(r.agent, r.trigger, r.task_id, r.notified) for r in runs] == [("secretary", "cron: 0 8 * * 1", "tid", True)]
    assert note.sent == [("secretary", "Brifing metni")]
    run_tick(office, MON_8, secretary=fake_secretary(calls), notifier=note)
    assert len(calls) == 1
    # Tuesday: nothing
    calls.clear()
    run_tick(office, TUE_8, secretary=fake_secretary(calls))
    assert calls == []


def test_briefing_with_sensitive_output_hides_content(tmp_path):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 3 * * *"], "sensitive": True}})
    note = Notifier()

    def sec(sentence, **kw):
        return OfficeReply("tid", "Aboneliğin 300 TL", [AgentOutput(agent="inbox", text="x")], [])

    run_tick(office, MON_8, secretary=sec, notifier=note)
    assert note.sent == [("secretary", "Yeni sonuç hazır, panele bak.")]


def test_tick_error_becomes_notification(tmp_path):
    office = make(tmp_path, {"planner": {"triggers": ["cron: 0 21 * * *"]}})

    def boom(*a, **k):
        raise RuntimeError("gizli ayrıntı")

    note = Notifier()
    runs = run_tick(office, datetime(2026, 12, 7, 21, 0), boom, note)
    assert runs == []
    texts = [n["text"] for n in Store(office / "memory" / "office.db").notifications()]
    assert texts == ["zamanlayıcı hatası: RuntimeError"]


def test_start_thread_survives_tick_error(tmp_path, monkeypatch):
    import threading
    from office import scheduler
    office = make(tmp_path, {})
    done = threading.Event()

    def bad_tick(*a, **k):
        done.set()
        raise ValueError("x")

    monkeypatch.setattr(scheduler, "tick", bad_tick)
    th = start(office, interval=0.01)
    assert th.daemon and done.wait(2)
    th.stop()
    th.join(2)
    texts = [n["text"] for n in Store(office / "memory" / "office.db").notifications()]
    assert "zamanlayıcı hatası: ValueError" in texts
