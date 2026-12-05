import smtplib
from datetime import datetime

from office.calendar_ics import calendar_path, read_events
from office.executors import execute


def _approval(aid, action, payload):
    return {"id": aid, "action": action, "payload": payload, "agent": "x", "status": "approved"}


def test_calendar_write_adds_event(tmp_path):
    env = {"CALENDAR_ICS": str(tmp_path / "cal.ics")}
    (tmp_path / "cal.ics").write_text("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//t//EN\nEND:VCALENDAR\n")
    result = execute(_approval(1, "calendar_write", {
        "summary": "Mentor görüşmesi", "start": "2026-12-10T10:00:00", "end": "2026-12-10T11:00:00"}),
        tmp_path, env)
    assert result == "takvime eklendi: Mentor görüşmesi 2026-12-10T10:00:00"
    events = read_events(calendar_path(tmp_path, env), datetime(2026, 12, 10), datetime(2026, 12, 11))
    assert [e.summary for e in events] == ["Mentor görüşmesi"]


def test_calendar_write_rejects_bad_times(tmp_path):
    env = {"CALENDAR_ICS": str(tmp_path / "cal.ics")}
    for payload in (
        {"summary": "x", "start": "yarın", "end": "2026-12-10T11:00:00"},
        {"summary": "x", "start": "2026-12-10T12:00:00", "end": "2026-12-10T11:00:00"},
        {"summary": "x", "start": "2026-12-10T10:00:00"},
        {"start": "2026-12-10T10:00:00", "end": "2026-12-10T11:00:00"},
    ):
        assert execute(_approval(2, "calendar_write", payload), tmp_path, env) == "uygulanmadı: eksik bilgi"
    assert not calendar_path(tmp_path, env).exists()


def test_send_writes_eml_never_sends(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("smtplib.SMTP called")

    monkeypatch.setattr(smtplib, "SMTP", boom)
    monkeypatch.setattr(smtplib, "SMTP_SSL", boom)
    result = execute(_approval(7, "send", {"to": "mentor@nexa.org", "subject": "Merhaba", "body": "Selam"}),
                     tmp_path)
    assert result == "gönderilmedi; taslak outbox/7.eml dosyasında"
    eml = (tmp_path / "outbox" / "7.eml").read_text()
    assert "To: mentor@nexa.org" in eml and "Subject: Merhaba" in eml and "Selam" in eml


def test_cancel_not_executed(tmp_path):
    for action in ("cancel_subscription", "delete", "pay", "bilinmeyen"):
        assert execute(_approval(3, action, {"a": 1}), tmp_path) == "uygulanmadı: ofis bu eylemi yapmaz"
    assert (tmp_path / "outbox" / "3.json").exists()


def test_send_header_newline_not_written(tmp_path):
    result = execute(_approval(4, "send", {"to": "a@b.c", "subject": "x\nBcc: z@z.z", "body": "b"}), tmp_path)
    assert result == "uygulanmadı: eksik bilgi"
    assert not (tmp_path / "outbox").exists() or list((tmp_path / "outbox").iterdir()) == []


GOOD = {"summary": "x", "start": "2026-12-10T10:00:00", "end": "2026-12-10T11:00:00"}


def test_calendar_missing_file_reports_unwritable(tmp_path):
    env = {"CALENDAR_ICS": str(tmp_path / "yok" / "cal.ics")}
    assert execute(_approval(5, "calendar_write", GOOD), tmp_path, env) == "uygulanmadı: takvim yazılamadı"


def test_calendar_broken_file_reports_unwritable(tmp_path):
    cal = tmp_path / "cal.ics"
    cal.write_text("bu bir takvim değil")
    env = {"CALENDAR_ICS": str(cal)}
    assert execute(_approval(6, "calendar_write", GOOD), tmp_path, env) == "uygulanmadı: takvim yazılamadı"


def test_send_without_recipient_writes_no_draft(tmp_path):
    for payload in ({"istek": "Remzi'ye mail gönder"}, {"to": "  ", "subject": "x", "body": "b"}):
        assert execute(_approval(5, "send", payload), tmp_path) == "uygulanmadı: eksik bilgi"
    assert not (tmp_path / "outbox").exists() or list((tmp_path / "outbox").iterdir()) == []
