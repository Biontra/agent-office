"""R12: a warning's panel row is written once while only the phone delivery is retried, the thread logs one
repeating error once even when the store is down, cron ranges (`1-5`, `1-5/2`), unrecognised agent triggers
are warned once with the missing variable named, and a failed briefing reload is not re-logged every minute."""

import logging
import threading
from datetime import datetime

import pytest
import yaml

from office import scheduler
from office.agent_runner import AgentOutput
from office.scheduler import SchedulerThread, _cron_fields, cron_due
from office.secretary import OfficeReply
from office.store import Store
from tests.test_scheduler import MON_8, Notifier, make, run_tick


@pytest.fixture(autouse=True)
def fresh_warned(monkeypatch):
    monkeypatch.setattr(scheduler, "_warned", set())


def notes(office, db="memory/office.db"):
    return [n["text"] for n in Store(office / db).notifications()]


def records(caplog, level=logging.WARNING):
    return [r.getMessage() for r in caplog.records if r.levelno >= level and r.name == "office.scheduler"]


def minute(i):
    return datetime(2026, 12, 7, 8, i)


# --- H1: panel row once, phone retried, log bounded ---
def test_failing_notifier_10_ticks_one_panel_row(tmp_path, caplog):
    office = make(tmp_path, {})
    (office / "office.yaml").write_text("- a\n")
    calls = []

    def bad_notifier(title, body):
        calls.append(body)
        raise RuntimeError("bildirim yok")

    for i in range(10):
        assert run_tick(office, minute(i), notifier=bad_notifier) == []
    rows = [n for n in notes(office) if "ayar bozuk" in n]
    assert len(rows) == 1, notes(office)
    assert len(calls) == 10  # the phone is retried every tick
    assert len(records(caplog)) <= 2, records(caplog)  # one warning + one delivery error, not 10
    note = Notifier()
    run_tick(office, minute(10), notifier=note)
    run_tick(office, minute(11), notifier=note)
    assert len(note.sent) == 1 and "ayar bozuk" in note.sent[0][1]
    assert len(notes(office)) == 1


def test_failing_store_retried_and_logged_once(tmp_path, monkeypatch, caplog):
    office = make(tmp_path, {})
    (office / "office.yaml").write_text("- a\n")
    store = Store(office / "memory" / "office.db")
    real_add, fails = store.add_notification, [1, 1, 1, 1]

    def flaky_add(*a, **k):
        if fails:
            fails.pop()
            raise OSError("db kilitli")
        return real_add(*a, **k)

    monkeypatch.setattr(store, "add_notification", flaky_add)
    note = Notifier()
    kw = dict(office_dir=office, store=store, runner=None, secretary=None, notifier=note, env={})
    for i in range(6):
        scheduler.tick(minute(i), **kw)
    assert len(notes(office)) == 1
    assert len(note.sent) == 1
    assert len([m for m in records(caplog, logging.ERROR) if "OSError" in m]) == 1, records(caplog)


# --- H2: thread catch-all logs once even when Store cannot be opened ---
def _quiet(monkeypatch):
    monkeypatch.setattr(scheduler, "notify", lambda title, body: True)
    monkeypatch.setattr(scheduler, "handle", lambda *a, **k: pytest.fail("secretary must not run"))
    monkeypatch.setattr(scheduler, "run_agent",
                        lambda spec, task, context, **kw: AgentOutput(agent=spec.name, text="tamam"))


def _run_thread(office, interval, seconds):
    th = SchedulerThread(office, interval)
    th.start()
    try:
        threading.Event().wait(seconds)
        assert th.is_alive()
    finally:
        th.stop()
        th.join(2)


def test_thread_store_always_fails_logs_once(tmp_path, monkeypatch, caplog):
    office = make(tmp_path, {})
    _quiet(monkeypatch)

    def no_store(*a, **k):
        raise OSError("disk yok")

    monkeypatch.setattr(scheduler, "Store", no_store)
    _run_thread(office, 0.2, 2)
    errors = records(caplog, logging.ERROR)
    assert len([m for m in errors if "OSError" in m]) == 1, errors


def test_thread_store_fails_new_error_logged_again(tmp_path, monkeypatch, caplog):
    office = make(tmp_path, {})
    _quiet(monkeypatch)
    kind = [OSError]

    def no_store(*a, **k):
        raise kind[0]("x")

    monkeypatch.setattr(scheduler, "Store", no_store)
    th = SchedulerThread(office, 0.02)
    th.start()
    try:
        threading.Event().wait(0.3)
        kind[0] = PermissionError
        threading.Event().wait(0.3)
    finally:
        th.stop()
        th.join(2)
    errors = records(caplog, logging.ERROR)
    assert len([m for m in errors if "OSError" in m]) == 1, errors
    assert len([m for m in errors if "PermissionError" in m]) == 1, errors


def test_thread_add_notification_fails_logs_once(tmp_path, monkeypatch, caplog):
    office = make(tmp_path, {})
    _quiet(monkeypatch)
    monkeypatch.setattr(scheduler, "tick", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(Store, "add_notification", lambda *a, **k: (_ for _ in ()).throw(OSError("kilit")))
    _run_thread(office, 0.02, 0.4)
    errors = records(caplog, logging.ERROR)
    assert len([m for m in errors if "RuntimeError" in m]) == 1, errors


# --- H3: cron ranges ---
MON_9, SAT_9, SUN_9 = datetime(2026, 12, 7, 9, 0), datetime(2026, 12, 12, 9, 0), datetime(2026, 12, 13, 9, 0)


def test_weekday_range():
    assert cron_due("0 9 * * 1-5", MON_9, None)
    assert cron_due("0 9 * * 1-5", datetime(2026, 12, 11, 9, 0), None)  # Friday
    assert not cron_due("0 9 * * 1-5", SAT_9, None)
    assert not cron_due("0 9 * * 1-5", SUN_9, None)


def test_range_up_to_7_includes_sunday():
    assert cron_due("0 9 * * 5-7", SUN_9, None)
    assert cron_due("0 9 * * 5-7", SAT_9, None)
    assert cron_due("0 9 * * 5-7", datetime(2026, 12, 11, 9, 0), None)
    assert not cron_due("0 9 * * 5-7", MON_9, None)


def test_hour_range_and_list():
    expr = "0,30 8-9 * * *"
    assert _cron_fields(expr) == [{0, 30}, {8, 9}, None, None, None]
    assert cron_due(expr, datetime(2026, 12, 7, 8, 30), None)
    assert cron_due(expr, datetime(2026, 12, 7, 9, 0), None)
    assert not cron_due(expr, datetime(2026, 12, 7, 10, 0), None)
    assert not cron_due(expr, datetime(2026, 12, 7, 9, 15), None)


def test_range_with_step():
    assert _cron_fields("0 0 * * 1-5/2")[4] == {1, 3, 5}
    assert _cron_fields("0-30/10 * * * *")[0] == {0, 10, 20, 30}


@pytest.mark.parametrize("expr", ["0 9 * * 5-1", "0 25-26 * * *", "0 0 * * 0-8", "0 0 0-5 * *", "0 0 * 1-13 *",
                                  "1- * * * *", "-5 * * * *", "1-5/0 * * * *", "1-2-3 * * * *", "1-5/ * * * *"])
def test_bad_ranges_invalid(expr):
    assert _cron_fields(expr) is None


@pytest.mark.parametrize("expr,now,want", [
    ("*/5 * * * *", datetime(2026, 12, 7, 9, 5), True), ("*/5 * * * *", datetime(2026, 12, 7, 9, 6), False),
    ("0 8 * * 7", datetime(2026, 12, 13, 8, 0), True), ("0 8 * * 7", MON_8, False),
    ("0,30 9 * * *", datetime(2026, 12, 7, 9, 30), True), ("0,30 9 * * *", datetime(2026, 12, 7, 9, 15), False),
    ("59 23 31 12 7", datetime(2026, 12, 31, 23, 59), True), ("59 23 31 12 7", datetime(2026, 12, 27, 23, 59), True),
    ("59 23 31 12 7", datetime(2026, 12, 30, 23, 59), False)])
def test_old_cron_forms_still_right(expr, now, want):
    assert cron_due(expr, now, None) is want


def test_reverse_range_warned_once(tmp_path, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 9 * * 5-1"]}})
    for i in range(3):
        run_tick(office, minute(i))
    assert len([w for w in records(caplog) if "inbox" in w and "5-1" in w]) == 1, records(caplog)


# --- H4: unrecognised agent triggers ---
@pytest.mark.parametrize("raw", ["cron: bogus", "0 25 * * *"])
def test_unrecognised_agent_trigger_warned_once(tmp_path, caplog, raw):
    office = make(tmp_path, {"inbox": {"triggers": [raw]}})
    for i in range(3):
        run_tick(office, minute(i))
    hits = [w for w in records(caplog) if "inbox" in w]
    assert len(hits) == 1, records(caplog)


def test_agent_missing_variable_named(tmp_path, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 8 * * ${GUN}"]}})
    run_tick(office, MON_8, env={"X": "1"})
    run_tick(office, minute(1), env={"X": "1"})
    hits = [w for w in records(caplog) if "inbox" in w]
    assert len(hits) == 1 and "GUN" in hits[0].replace("${GUN}", ""), hits


def test_secretary_missing_variable_named(tmp_path, caplog):
    office = make(tmp_path, {})
    data = yaml.safe_load((office / "office.yaml").read_text())
    data["secretary"]["triggers"] = ["cron: 0 8 * * ${GUN}"]
    (office / "office.yaml").write_text(yaml.safe_dump(data, allow_unicode=True))
    run_tick(office, MON_8, env={"X": "1"})
    hits = [w for w in records(caplog) if "triggers[0]" in w]
    assert len(hits) == 1 and "GUN" in hits[0].replace("${GUN}", ""), hits


def test_before_output_not_warned(tmp_path, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["event: before_output"]}})
    run_tick(office, MON_8)
    assert [w for w in records(caplog) if "inbox" in w] == []


# --- H5: briefing reload failure ---
def test_briefing_reload_failure_not_relogged_each_trigger(tmp_path, monkeypatch, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 3 * * *"]}})
    data = yaml.safe_load((office / "office.yaml").read_text())
    data["secretary"]["triggers"] = ["cron: 0 8 * * *"]
    (office / "office.yaml").write_text(yaml.safe_dump(data, allow_unicode=True))
    real, broken, armed = scheduler.load_agents, [True], [False]

    def flaky(*a, **k):
        if armed[0]:  # only the re-read inside _briefing_hidden (right after the secretary) fails
            armed[0] = False
            if broken[0]:
                raise OSError("disk")
        return real(*a, **k)

    monkeypatch.setattr(scheduler, "load_agents", flaky)

    def sec(sentence, **kw):
        armed[0] = True
        return OfficeReply("tid", "metin", [AgentOutput(agent="inbox", text="x")], [])

    def hits():
        return [w for w in records(caplog) if "yeniden okunamadı" in w]

    for day in (7, 8, 9):  # three briefing minutes with non-briefing minutes in between
        run_tick(office, datetime(2026, 12, day, 8, 0), secretary=sec)
        run_tick(office, datetime(2026, 12, day, 8, 1), secretary=sec)
    assert len(hits()) == 1, records(caplog)
    broken[0] = False
    run_tick(office, datetime(2026, 12, 10, 8, 0), secretary=sec)
    broken[0] = True
    run_tick(office, datetime(2026, 12, 11, 8, 0), secretary=sec)
    assert len(hits()) == 2, records(caplog)
