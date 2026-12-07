"""R10: scheduler survives a broken office.yaml, re-reads sensitivity before a briefing, warns about
unknown secretary triggers once, and forgets a warning once the setting reads clean again."""

import logging
import threading
from datetime import datetime

import pytest
import yaml

from office import scheduler
from office.agent_runner import AgentOutput
from office.scheduler import SENSITIVE_BODY, SchedulerThread
from office.secretary import OfficeReply
from office.store import Store
from tests.test_scheduler import MON_8, Notifier, make, run_tick


@pytest.fixture(autouse=True)
def fresh_warned(monkeypatch):
    monkeypatch.setattr(scheduler, "_warned", set())


def notes(office):
    return [n["text"] for n in Store(office / "memory" / "office.db").notifications()]


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING and r.name == "office.scheduler"]


# --- R1: office.yaml not a mapping ---
BROKEN = ["- a\n", "just text\n", "42\n", "a: [\n"]


@pytest.mark.parametrize("content", BROKEN)
def test_tick_with_broken_office_yaml_does_not_crash_and_notifies_once(tmp_path, content, caplog):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: * * * * *"]}})
    (office / "office.yaml").write_text(content)
    note = Notifier()
    assert run_tick(office, MON_8, notifier=note) == []
    assert len(note.sent) == 1 and "ayar bozuk" in note.sent[0][1]
    assert len(notes(office)) == 1 and "ayar bozuk" in notes(office)[0]
    assert len([w for w in warnings(caplog) if "office.yaml" in w]) == 1
    # same breakage next minute: no second notification, no second log line
    run_tick(office, datetime(2026, 12, 7, 8, 1), notifier=note)
    assert len(note.sent) == 1 and len(notes(office)) == 1
    assert len([w for w in warnings(caplog) if "office.yaml" in w]) == 1


def _wait(pred, timeout=3.0):
    ev = threading.Event()
    for _ in range(int(timeout / 0.02)):
        if pred():
            return True
        ev.wait(0.02)
    return pred()


def test_thread_started_with_broken_office_yaml_stays_alive_and_recovers(tmp_path, monkeypatch):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: * * * * *"]}})
    good = (office / "office.yaml").read_text()
    (office / "office.yaml").write_text("- a\n")
    sent, ran = [], []
    monkeypatch.setattr(scheduler, "notify", lambda title, body: sent.append((title, body)) or True)
    monkeypatch.setattr(scheduler, "handle", lambda *a, **k: pytest.fail("secretary must not run"))

    def runner(spec, task, context, *, store, task_id, **kw):
        ran.append(spec.name)
        return AgentOutput(agent=spec.name, text="tamam")

    monkeypatch.setattr(scheduler, "run_agent", runner)
    th = SchedulerThread(office, 0.02)
    th.start()
    try:
        assert _wait(lambda: sent), "no visible notification for broken office.yaml"
        assert th.is_alive()
        assert "ayar bozuk" in sent[0][1]
        assert ran == []
        (office / "office.yaml").write_text(good.replace('    - "cron: 0 8 * * 1"\n', ""))
        assert _wait(lambda: ran), "scheduler did not resume after office.yaml was fixed"
        assert th.is_alive() and ran[0] == "inbox"
    finally:
        th.stop()
        th.join(2)


# --- R2: sensitivity read fresh right before the briefing notification ---
def test_briefing_hidden_when_agent_turns_sensitive_during_secretary(tmp_path):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 3 * * *"]}})
    note = Notifier()

    def sec(sentence, **kw):
        y = office / "agents" / "inbox" / "agent.yaml"
        y.write_text(y.read_text().replace("sensitive: false", "sensitive: true").replace("groq/m", "ollama/m"))
        return OfficeReply("tid", "Aboneliğin 300 TL", [AgentOutput(agent="inbox", text="x")], [])

    run_tick(office, MON_8, secretary=sec, notifier=note)
    assert note.sent == [("secretary", SENSITIVE_BODY)]


def test_briefing_hidden_when_fresh_reload_fails(tmp_path, monkeypatch):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 3 * * *"]}})
    real, calls = scheduler.load_agents, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) > 1:
            raise OSError("disk")
        return real(*a, **k)

    monkeypatch.setattr(scheduler, "load_agents", flaky)
    note = Notifier()

    def sec(sentence, **kw):
        return OfficeReply("tid", "Aboneliğin 300 TL", [AgentOutput(agent="inbox", text="x")], [])

    run_tick(office, MON_8, secretary=sec, notifier=note)
    assert len(calls) >= 2
    assert note.sent == [("secretary", SENSITIVE_BODY)]


def test_briefing_with_plain_agent_output_still_visible(tmp_path):
    office = make(tmp_path, {"inbox": {"triggers": ["cron: 0 3 * * *"]}})
    note = Notifier()

    def sec(sentence, **kw):
        return OfficeReply("tid", "Brifing metni", [AgentOutput(agent="inbox", text="x")], [])

    run_tick(office, MON_8, secretary=sec, notifier=note)
    assert note.sent == [("secretary", "Brifing metni")]


# --- R3: unknown/empty secretary trigger is logged once ---
def set_triggers(office, value):
    data = yaml.safe_load((office / "office.yaml").read_text())
    data["secretary"]["triggers"] = value
    (office / "office.yaml").write_text(yaml.safe_dump(data, allow_unicode=True))


@pytest.mark.parametrize("bad", ["   ", "", "cron: bogus", "cron: x x x x x"])
def test_unknown_secretary_trigger_warned_once(tmp_path, bad, caplog):
    office = make(tmp_path, {})
    set_triggers(office, [bad])
    caplog.set_level(logging.WARNING, logger="office.scheduler")
    assert run_tick(office, MON_8) == []
    hits = [w for w in warnings(caplog) if "secretary.triggers[0]" in w]
    assert len(hits) == 1, warnings(caplog)
    run_tick(office, datetime(2026, 12, 7, 8, 1))
    assert len([w for w in warnings(caplog) if "secretary.triggers[0]" in w]) == 1


def test_valid_secretary_trigger_not_warned(tmp_path, caplog):
    office = make(tmp_path, {})
    caplog.set_level(logging.WARNING, logger="office.scheduler")
    run_tick(office, MON_8)
    assert warnings(caplog) == []


# --- R4: a warning is forgotten once the setting reads clean ---
def test_warning_repeats_after_fix_and_rebreak_but_not_every_tick(tmp_path, caplog):
    office = make(tmp_path, {})
    caplog.set_level(logging.WARNING, logger="office.scheduler")

    def count():
        return len([w for w in warnings(caplog) if "secretary.triggers[0]" in w])

    set_triggers(office, [5])
    run_tick(office, MON_8)
    run_tick(office, MON_8)
    assert count() == 1
    set_triggers(office, ["cron: 0 8 * * 1"])
    run_tick(office, MON_8)
    assert count() == 1
    set_triggers(office, [5])
    run_tick(office, MON_8)
    run_tick(office, MON_8)
    assert count() == 2


def test_broken_office_notice_repeats_after_fix_and_rebreak(tmp_path):
    office = make(tmp_path, {})
    good = (office / "office.yaml").read_text()
    note = Notifier()
    (office / "office.yaml").write_text("- a\n")
    run_tick(office, MON_8, notifier=note)
    run_tick(office, MON_8, notifier=note)
    assert len([s for s in note.sent if "ayar bozuk" in s[1]]) == 1
    (office / "office.yaml").write_text(good)
    run_tick(office, MON_8, notifier=note)
    (office / "office.yaml").write_text("- a\n")
    run_tick(office, MON_8, notifier=note)
    assert len([s for s in note.sent if "ayar bozuk" in s[1]]) == 2
