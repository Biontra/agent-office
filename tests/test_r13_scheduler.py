"""r13: the panel step and the phone step of a warning are independent; a broken panel must not hold the phone."""
import logging
from datetime import datetime

import pytest

from office import scheduler
from office.store import Store
from tests.test_scheduler import make


@pytest.fixture(autouse=True)
def fresh_warned(monkeypatch):
    monkeypatch.setattr(scheduler, "_warned", set())


def minute(i):
    return datetime(2026, 12, 7, 8, i)


def errors(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR and r.name == "office.scheduler"]


class Steps:
    """Fake panel (store) and phone (notifier); each fails while its counter is above zero (-1 = always)."""

    def __init__(self, tmp_path, monkeypatch, panel_fails=0, phone_fails=0):
        self.office = make(tmp_path, {})
        (self.office / "office.yaml").write_text("- a\n")  # broken office.yaml -> one warning per tick
        self.store = Store(self.office / "memory" / "office.db")
        self.panel_fails, self.phone_fails = panel_fails, phone_fails
        self.panel_calls, self.phone_calls, self.sent = 0, 0, []
        real_add = self.store.add_notification

        def add(*a, **k):
            self.panel_calls += 1
            if self.panel_fails:
                self.panel_fails -= 1 if self.panel_fails > 0 else 0
                raise OSError("db kilitli")
            return real_add(*a, **k)

        monkeypatch.setattr(self.store, "add_notification", add)

    def notifier(self, title, body):
        self.phone_calls += 1
        if self.phone_fails:
            self.phone_fails -= 1 if self.phone_fails > 0 else 0
            raise RuntimeError("bildirim yok")
        self.sent.append((title, body))
        return True

    def tick(self, i):
        return scheduler.tick(minute(i), office_dir=self.office, store=self.store, runner=None,
                              secretary=None, notifier=self.notifier, env={})

    def rows(self):
        return [n["text"] for n in Store(self.office / "memory" / "office.db").notifications()]


def test_panel_always_fails_phone_sent_once(tmp_path, monkeypatch, caplog):
    s = Steps(tmp_path, monkeypatch, panel_fails=-1)
    for i in range(10):
        assert s.tick(i) == []
    assert len(s.sent) == 1 and "ayar bozuk" in s.sent[0][1]
    assert s.phone_calls == 1  # not repeated once delivered
    assert s.panel_calls == 10  # the panel is retried every tick
    errs = errors(caplog)
    assert len(errs) == 1 and "panel" in errs[0] and "OSError" in errs[0], errs


def test_panel_recovers_after_3_ticks(tmp_path, monkeypatch):
    s = Steps(tmp_path, monkeypatch, panel_fails=3)
    s.tick(0)
    assert len(s.sent) == 1 and s.rows() == []  # the phone does not wait for the panel
    for i in range(1, 8):
        s.tick(i)
    assert len(s.sent) == 1
    assert s.phone_calls == 1
    assert len(s.rows()) == 1, s.rows()
    assert s.panel_calls == 4  # 3 failures + 1 success, then never again


def test_phone_always_fails_panel_row_once(tmp_path, monkeypatch, caplog):
    s = Steps(tmp_path, monkeypatch, phone_fails=-1)
    for i in range(10):
        s.tick(i)
    assert len(s.rows()) == 1, s.rows()
    assert s.panel_calls == 1
    assert s.phone_calls == 10
    errs = errors(caplog)
    assert len(errs) == 1 and "phone" in errs[0], errs


def test_both_fail_then_both_recover(tmp_path, monkeypatch, caplog):
    s = Steps(tmp_path, monkeypatch, panel_fails=4, phone_fails=2)
    for i in range(3):
        s.tick(i)
    assert s.phone_calls == 3 and len(s.sent) == 1 and s.rows() == []  # phone retried while the panel fails
    for i in range(3, 10):
        s.tick(i)
    assert len(s.rows()) == 1, s.rows()
    assert len(s.sent) == 1
    assert s.panel_calls == 5 and s.phone_calls == 3
    errs = errors(caplog)
    assert len(errs) == 2 and any("panel" in e for e in errs) and any("phone" in e for e in errs), errs


def test_fixed_setting_forgets_both_steps(tmp_path, monkeypatch):
    s = Steps(tmp_path, monkeypatch, panel_fails=-1)
    s.tick(0)
    assert s.sent and s.panel_calls == 1
    (s.office / "office.yaml").write_text(
        "budget_usd_month: 5\nagents_dir: agents\ndb_path: memory/office.db\n")
    s.tick(1)  # clean tick: warning and its delivery steps are forgotten
    (s.office / "office.yaml").write_text("- a\n")
    s.tick(2)
    assert len(s.sent) == 2 and s.panel_calls == 2
