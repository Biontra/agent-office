"""R11: wrong-typed office.yaml values behave like a broken office.yaml, the thread does not repeat one error
every loop, cron fields are range-checked, the real db learns about a broken spell, a failed fresh reload is
logged, and a warning whose delivery failed is retried next tick."""

import logging
import threading
from datetime import datetime

import pytest
import yaml

from office import scheduler
from office.agent_runner import AgentOutput
from office.scheduler import SENSITIVE_BODY, SchedulerThread, _cron_fields
from office.secretary import OfficeReply
from office.store import Store
from tests.test_scheduler import MON_8, Notifier, make, run_tick


@pytest.fixture(autouse=True)
def fresh_warned(monkeypatch):
    monkeypatch.setattr(scheduler, "_warned", set())


def notes(office, db="memory/office.db"):
    return [n["text"] for n in Store(office / db).notifications()]


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING and r.name == "office.scheduler"]


def set_key(office, key, value):
    data = yaml.safe_load((office / "office.yaml").read_text())
    data[key] = value
    (office / "office.yaml").write_text(yaml.safe_dump(data, allow_unicode=True))


def pause(seconds):
    threading.Event().wait(seconds)


def _wait(pred, timeout=15.0):  # condition-based: returns as soon as pred holds; the bound only matters on a loaded box
    for _ in range(int(timeout / 0.02)):
        if pred():
            return True
        pause(0.02)
    return pred()


def quiet_thread(monkeypatch):
    """No real notification, model or secretary inside a SchedulerThread."""
    sent = []
    monkeypatch.setattr(scheduler, "notify", lambda title, body: sent.append((title, body)) or True)
    monkeypatch.setattr(scheduler, "handle", lambda *a, **k: pytest.fail("secretary must not run"))
    monkeypatch.setattr(scheduler, "run_agent",
                        lambda spec, task, context, **kw: AgentOutput(agent=spec.name, text="tamam"))
    return sent


# --- A: wrong-typed values ---
BAD_VALUES = [("agents_dir", None), ("agents_dir", 5), ("agents_dir", ["a"]), ("agents_dir", ""),
              ("db_path", 5), ("db_path", None), ("db_path", ["a"]), ("quota", ["a"]), ("quota", "x"),
              ("budget_usd_month", "beş"), ("budget_usd_month", True)]


@pytest.mark.parametrize("key,value", BAD_VALUES)
def test_wrong_typed_office_value_acts_like_broken_office_yaml(tmp_path, key, value, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: * * * * *"]}})
    set_key(office, key, value)
    note = Notifier()
    assert run_tick(office, MON_8, notifier=note) == []
    run_tick(office, datetime(2026, 12, 7, 8, 1), notifier=note)
    assert len(note.sent) == 1 and "ayar bozuk" in note.sent[0][1] and key in note.sent[0][1]
    assert len(notes(office)) == 1
    assert len([w for w in warnings(caplog) if key in w]) == 1


def test_wrong_typed_value_fixed_then_runs(tmp_path):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: * * * * *"]}})
    set_key(office, "agents_dir", 5)
    assert run_tick(office, MON_8) == []
    set_key(office, "agents_dir", "agents")
    assert [r.agent for r in run_tick(office, datetime(2026, 12, 7, 8, 1))] == ["inbox"]


def test_thread_with_agents_dir_5_writes_one_notification(tmp_path, monkeypatch):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: * * * * *"]}})
    set_key(office, "agents_dir", 5)
    quiet_thread(monkeypatch)
    th = SchedulerThread(office, 0.02)
    th.start()
    try:
        pause(0.5)
        assert th.is_alive()
    finally:
        th.stop()
        th.join(2)
    assert len(notes(office)) == 1, notes(office)


def test_thread_catch_all_reports_same_error_once(tmp_path, monkeypatch):
    office = make(tmp_path, {})
    quiet_thread(monkeypatch)
    error = ["birinci"]

    def boom(*a, **k):
        raise RuntimeError(error[0])

    monkeypatch.setattr(scheduler, "tick", boom)
    th = SchedulerThread(office, 0.02)
    th.start()
    try:
        pause(0.3)
        assert len(notes(office)) == 1, notes(office)
        error[0] = "ikinci"
        monkeypatch.setattr(scheduler, "tick", lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
        assert _wait(lambda: len(notes(office)) == 2)
        pause(0.2)
        assert len(notes(office)) == 2, notes(office)
    finally:
        th.stop()
        th.join(2)


# --- B: cron range ---
@pytest.mark.parametrize("expr", ["61 * * * *", "0 25 * * *", "0 25 32 13 9", "0 0 0 * *", "0 0 * 0 *",
                                  "0 0 * * 8", "-1 * * * *", "0 0 1,32 * *", "60 * * * *"])
def test_cron_out_of_range_is_invalid(expr):
    assert _cron_fields(expr) is None


@pytest.mark.parametrize("expr", ["59 23 31 12 7", "0 0 1 1 0", "*/15 * * * *", "0 8 * * 1"])
def test_cron_in_range_is_valid(expr):
    assert _cron_fields(expr) is not None


def set_sec_triggers(office, value):
    data = yaml.safe_load((office / "office.yaml").read_text())
    data["secretary"]["triggers"] = value
    (office / "office.yaml").write_text(yaml.safe_dump(data, allow_unicode=True))


def test_secretary_out_of_range_cron_warned_once(tmp_path, caplog):
    office = make(tmp_path, {})
    set_sec_triggers(office, ["cron: 61 * * * *"])
    run_tick(office, MON_8)
    run_tick(office, datetime(2026, 12, 7, 8, 1))
    assert len([w for w in warnings(caplog) if "triggers[0]" in w]) == 1


def test_agent_out_of_range_cron_warned_once(tmp_path, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 25 * * *"]}})
    run_tick(office, MON_8)
    run_tick(office, datetime(2026, 12, 7, 8, 1))
    hits = [w for w in warnings(caplog) if "inbox" in w and "0 25" in w]
    assert len(hits) == 1, warnings(caplog)


def test_disabled_secretary_trigger_with_bad_cron_warned(tmp_path, caplog):
    office = make(tmp_path, {})
    set_sec_triggers(office, ["cron: 0 25 * * 1${YOK_BU_DEGISKEN}"])
    run_tick(office, MON_8, env={"X": "1"})
    assert len([w for w in warnings(caplog) if "triggers[0]" in w]) == 1


def test_disabled_agent_trigger_with_bad_cron_warned(tmp_path, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 25 * * 1${YOK_BU_DEGISKEN}"]}})
    run_tick(office, MON_8, env={"X": "1"})
    assert len([w for w in warnings(caplog) if "inbox" in w and "0 25" in w]) == 1


def test_null_secretary_triggers_not_warned(tmp_path, caplog):
    office = make(tmp_path, {})
    set_sec_triggers(office, None)
    run_tick(office, MON_8)
    assert [w for w in warnings(caplog) if "triggers" in w] == []


# --- C: the real db hears about a broken spell ---
def _office_without_secretary_trigger(tmp_path, db):
    office = make(tmp_path, {})
    set_sec_triggers(office, [])
    set_key(office, "db_path", db)
    return office


def test_fixed_office_yaml_with_other_db_gets_one_notice(tmp_path, monkeypatch):
    office = _office_without_secretary_trigger(tmp_path, "data/real.db")
    good = (office / "office.yaml").read_text()
    (office / "office.yaml").write_text("- a\n")
    quiet_thread(monkeypatch)
    th = SchedulerThread(office, 0.02)
    th.start()
    try:
        assert _wait(lambda: len(notes(office)) == 1)
        (office / "office.yaml").write_text(good)
        assert _wait(lambda: len(notes(office, "data/real.db")) == 1), "real db never told"
        pause(0.2)
    finally:
        th.stop()
        th.join(2)
    real = notes(office, "data/real.db")
    assert len(real) == 1 and "okunamadı" in real[0] and "çalışmadı" in real[0]
    assert len(notes(office)) == 1


def test_fixed_office_yaml_with_same_db_no_extra_notice(tmp_path, monkeypatch):
    office = _office_without_secretary_trigger(tmp_path, "memory/office.db")
    good = (office / "office.yaml").read_text()
    (office / "office.yaml").write_text("- a\n")
    quiet_thread(monkeypatch)
    th = SchedulerThread(office, 0.02)
    th.start()
    try:
        assert _wait(lambda: len(notes(office)) == 1)
        (office / "office.yaml").write_text(good)
        pause(0.3)
    finally:
        th.stop()
        th.join(2)
    assert len(notes(office)) == 1, notes(office)


# --- D: failed fresh reload is logged ---
def test_briefing_fresh_reload_failure_logged_once(tmp_path, monkeypatch, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 3 * * *"]}})
    real, calls = scheduler.load_agents, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) % 2 == 0:  # every re-read inside _briefing_hidden fails
            raise OSError("disk")
        return real(*a, **k)

    monkeypatch.setattr(scheduler, "load_agents", flaky)
    note = Notifier()

    def sec(sentence, **kw):
        return OfficeReply("tid", "Aboneliğin 300 TL", [AgentOutput(agent="inbox", text="x")], [])

    run_tick(office, MON_8, secretary=sec, notifier=note)
    assert note.sent == [("secretary", SENSITIVE_BODY)]
    hits = [w for w in warnings(caplog) if "OSError" in w]
    assert len(hits) == 1, warnings(caplog)


# --- E: a warning is kept only once delivered ---
def test_broken_notice_retried_when_notifier_fails(tmp_path, caplog):
    office = make(tmp_path, {})
    (office / "office.yaml").write_text("- a\n")

    def bad_notifier(title, body):
        raise RuntimeError("bildirim yok")

    assert run_tick(office, MON_8, notifier=bad_notifier) == []
    assert any("RuntimeError" in r.getMessage() for r in caplog.records if r.name == "office.scheduler")
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 8, 1), notifier=note)
    assert len(note.sent) == 1 and "ayar bozuk" in note.sent[0][1]
    run_tick(office, datetime(2026, 12, 7, 8, 2), notifier=note)
    assert len(note.sent) == 1


def test_broken_notice_retried_when_store_fails(tmp_path, monkeypatch, caplog):
    office = make(tmp_path, {})
    (office / "office.yaml").write_text("- a\n")
    store = Store(office / "memory" / "office.db")
    real_add, fails = store.add_notification, [1]

    def flaky_add(*a, **k):
        if fails:
            fails.pop()
            raise OSError("db kilitli")
        return real_add(*a, **k)

    monkeypatch.setattr(store, "add_notification", flaky_add)
    note = Notifier()
    kw = dict(office_dir=office, store=store, runner=None, secretary=None, notifier=note, env={})
    assert scheduler.tick(MON_8, **kw) == []
    assert notes(office) == []
    assert any("OSError" in r.getMessage() for r in caplog.records if r.name == "office.scheduler")
    scheduler.tick(datetime(2026, 12, 7, 8, 1), **kw)
    assert len(notes(office)) == 1
    scheduler.tick(datetime(2026, 12, 7, 8, 2), **kw)
    assert len(notes(office)) == 1
