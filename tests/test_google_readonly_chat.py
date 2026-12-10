from uuid import uuid4
from fastapi.testclient import TestClient
from ui.app import create_app


def test_google_replies_are_local_and_not_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")
    (tmp_path / "agents").mkdir()
    monkeypatch.setenv("OFFICE_GOOGLE_READ_ACCOUNT", "owner@example.invalid")
    seen = []

    def lookup(text):
        seen.append(text)
        return "Google'dan doğrudan okundu: Özel test başlığı"

    def no_model(*args, **kwargs):
        raise AssertionError("Google data must not be sent to the model")

    app = create_app(tmp_path, handler=no_model, load_env=False, google_read=lookup)
    payload = {"sentence": "bu hafta ne işim var", "chat_id": str(uuid4())}
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        blocked = client.post("/task", json=payload, headers={"X-Forwarded-For": "203.0.113.4"})
        assert blocked.status_code == 403 and not seen
        result = client.post("/task", json=payload)
    assert result.json()["text"] == "Google'dan doğrudan okundu: Özel test başlığı"
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json()["pending_approvals"] == []
    assert seen == [payload["sentence"]]
    assert b"Google'dan" not in (tmp_path / "memory/office.db").read_bytes()


def test_calendar_question_is_not_sent_to_video_or_model_when_old_attachment_remains(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")
    (tmp_path / "agents").mkdir()

    def read(sentence):
        assert sentence == "bu hafta takvimde ne var"
        return "Google Takvim · gerçek kaynak"

    def fail(*args, **kwargs):
        raise AssertionError("no model for this request")

    app = create_app(tmp_path, handler=fail, load_env=False, google_read=read)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        result = client.post("/task", json={"sentence":"bu hafta takvimde ne var",
                                           "chat_id":str(uuid4()), "attachment":"old-video-id"})
    assert result.json()["text"] == "Google Takvim · gerçek kaynak"


def test_agent_inventory_does_not_need_a_model(tmp_path, monkeypatch):
    from tests.test_secretary import make_office
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.delenv("OFFICE_GOOGLE_READ_ACCOUNT", raising=False)
    make_office(tmp_path, agents=("video-editor", "planner"))

    def fail(*args, **kwargs):
        raise AssertionError("no model for listing enabled agents")

    app = create_app(tmp_path, handler=fail, load_env=False)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        result = client.post("/task", json={"sentence": "ajanlar ne var", "chat_id":str(uuid4())})
    assert "Video kurgu" in result.json()["text"]
    assert "Takvim ve plan" in result.json()["text"]


def test_agenda_intent_tolerates_typing_errors_but_not_unrelated_requests(monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    reader = GoogleReadOnly("owner@example.invalid")
    queried = []

    def fetch(*args):
        queried.append(args[args.index("--from") + 1][:10])
        return {"events": []}

    monkeypatch.setattr(reader, "_json", fetch)
    for sentence, expected in {
        "bu hafta takvimde ne va?": "2026-12-07",
        "bu hafta takvmde ne va?": "2026-12-07",
        "yarın takvmd e ne var": None,
        "bu hfta ne va?": None,
        "bu hfta takvimde neler var": "2026-12-07",
        "yarın takvimim nasl?": "2026-12-11",
        "bugn programım ne": "2026-12-10",
        "bu hafta takvimde ne var, toplantıyı sil": None,
        "yarın takvime sınav ekle": None,
        "bu hafta fizik dersinde ne işledik": None,
        "bu hafta ne var diye sormuyorum": None,
    }.items():
        queried.clear()
        assert bool(reader.respond(sentence)) == bool(expected), sentence
        assert queried == ([expected] if expected else [])
