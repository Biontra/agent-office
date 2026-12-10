from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient
from ui.app import create_app


def test_calendar_commands_keep_user_dates_and_require_approval(tmp_path, monkeypatch):
    (tmp_path / "office.yaml").write_text("{}\n")
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.setenv("CALENDAR_ICS", str(tmp_path / "isolated.ics"))
    (tmp_path / "isolated.ics").write_bytes(
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"
    )
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    def no_model(*a, **k):
        raise AssertionError("A direct calendar request must not need a model")
    with TestClient(create_app(tmp_path, handler=no_model, load_env=False), base_url="http://localhost") as c:
        def ask(text, key):
            r = c.post("/task", json={"sentence": text, "chat_id": key})
            assert r.status_code == 200
            return r.json()
        k = str(uuid4())
        result = ask("yarına fizik quizi ekle", k)
        assert "11.12.2026" in result["text"] and "saat" in result["text"].lower()
        assert result["pending_approvals"] == []
        k = str(uuid4())
        result = ask("29 aralığa tarih dersi için final kaydet", k)
        assert "29.12.2026" in result["text"] and "saat" in result["text"].lower()
        assert result["pending_approvals"] == []
        assert c.get("/approvals").json() == []
        result = ask("14.30", k)
        assert len(result["pending_approvals"]) == 1
        approval = c.get("/approvals").json()[0]
        assert approval["action"] == "calendar_write"
        assert approval["payload"]["start"] == "2026-12-29T14:30:00"
        assert approval["payload"]["summary"] == "tarih dersi için final"
        assert b"VEVENT" not in (tmp_path / "isolated.ics").read_bytes()
        r = c.post(f"/approvals/{approval['id']}", json={"approved": True})
        assert r.json()["result"].startswith("takvime eklendi:")
        assert b"DTSTART:20261229T143000" in (tmp_path / "isolated.ics").read_bytes()


def test_relative_date_and_natural_verb_do_not_call_model(tmp_path, monkeypatch):
    (tmp_path / "office.yaml").write_text("{}\n")
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    def no_model(*a, **k):
        raise AssertionError("Relative dates do not require the model")
    with TestClient(create_app(tmp_path, handler=no_model, load_env=False), base_url="http://localhost") as c:
        for phrase in ("iki gün sonraya matematik quizi ekle", "matematik quizini 2 gün sonraya kaydet"):
            r = c.post("/task", json={"sentence":phrase,"chat_id":str(uuid4())})
            assert "12.12.2026" in r.json()["text"]
            assert not r.json()["pending_approvals"]
