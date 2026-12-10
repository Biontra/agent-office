"""Chat approvals are offered only for complete operations and cannot be reused after a correction."""
import functools
from datetime import date, datetime

from office.calendar_ics import read_events

from fastapi.testclient import TestClient

from office.agent_runner import approval_allowed
from office.secretary import handle
from tests.test_secretary import ENV, FakeModels, make_office
from ui.app import create_app


def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    office = make_office(tmp_path)
    fixture = FakeModels({"kind": "answer", "answer": "Tamam, yaptım."})
    handler = functools.partial(handle, call=fixture, env=ENV, handoff=False)
    return TestClient(create_app(office, handler=handler, load_env=False), base_url="http://localhost:8765")


def test_cannot_offer_missing_or_unimplemented_actions():
    assert not approval_allowed("calendar_write", {"summary": "x", "start": "yarın", "end": "salı"})
    assert not approval_allowed("send", {"to": "a@example.test", "subject": "x"})
    assert not approval_allowed("video_cut", {"istek": "kes"})
    assert not approval_allowed("pay", {"amount": 20})
    assert not approval_allowed("cancel_subscription", {"name": "x"})
    assert approval_allowed("send", {"to": "a@example.test", "subject": "x", "body": "Deneme"})


def test_chat_does_not_offer_payment_or_cancel(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as c:
        for message, word in (("Claude aboneliğini iptal et", "iptal"), ("20 TL ödeme yap", "ödeme")):
            response = c.post("/task", json={"sentence": message, "chat_id": "11111111-1111-4111-8111-111111111111"}).json()
            assert response["pending_approvals"] == []
            assert word in response["text"].lower() and "yaptım" not in response["text"].lower()
        assert c.get("/approvals").json() == []


def test_calendar_revision_replaces_card_and_rejects_stale_approval(tmp_path, monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    ics = tmp_path / "sample.ics"
    ics.write_text("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//fixture//EN\nEND:VCALENDAR\n")
    monkeypatch.setenv("CALENDAR_ICS", str(ics))

    def events():
        return read_events(ics, datetime(2026, 12, 10), datetime(2027, 2, 1))

    with client(tmp_path, monkeypatch) as c:
        def say(message):
            return c.post("/task", json={"sentence": message, "chat_id": "11111111-1111-4111-8111-111111111111"}).json()
        before, = say("14 ocakta 10:00'da mat quizimi ekle")["pending_approvals"]
        assert say("onu saat 10:00'a al")["pending_approvals"] == [before]
        after, = say("ya onu yarına al yanlis okumusum")["pending_approvals"]
        assert before != after
        assert [a["id"] for a in c.get("/approvals").json()] == [after]
        rejected = c.post(f"/approvals/{before}", json={"approved": True})
        assert rejected.status_code == 409 and "superseded" in rejected.json()["detail"]
        assert c.post(f"/approvals/{after}", json={"approved": "false"}).status_code == 422
        assert [a["id"] for a in c.get("/approvals").json()] == [after]
        assert events() == []
        assert c.post(f"/approvals/{after}", json={"approved": True}).json()["result"].startswith("takvime eklendi")
        assert len(events()) == 1 and "mat quiz" in events()[0].summary.lower()
        assert events()[0].start.replace(tzinfo=None) == datetime(2026, 12, 11, 10, 0)
        assert c.post(f"/approvals/{after}", json={"approved": True}).status_code == 409
        assert len(events()) == 1


def test_colloquial_no_moves_the_described_calendar_card(tmp_path, monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    with client(tmp_path, monkeypatch) as c:
        def say(message):
            return c.post("/task", json={"sentence": message,
                                        "chat_id": "11111111-1111-4111-8111-111111111111"}).json()
        before, = say("cumartesi saat 16:30 tasarım provasını takvime ekler misin")["pending_approvals"]
        after, = say("yok bunu yarına al")["pending_approvals"]
        assert before != after
        row, = c.get("/approvals").json()
        assert row["id"] == after and row["payload"]["start"] == "2026-12-11T16:30:00"
        assert row["payload"]["summary"] == "tasarım provası"
        assert c.post(f"/approvals/{before}", json={"approved": True}).status_code == 409
