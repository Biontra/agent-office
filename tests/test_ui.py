import functools
import json

from fastapi.testclient import TestClient

from office.secretary import OfficeReply, handle
from office.store import Store
from tests.test_secretary import ENV, FakeModels, make_office, route
from ui.app import create_app


def client_for(office, handler):
    return TestClient(create_app(office_dir=office, handler=handler, load_env=False))


def test_post_task_returns_reply(tmp_path):
    office = make_office(tmp_path)
    seen = []

    def fake_handle(sentence, *, office_dir):
        seen.append((sentence, office_dir))
        return OfficeReply("abc", "Cevap", [], [])

    r = client_for(office, fake_handle).post("/task", json={"sentence": "teslime ne kaldı"})
    assert r.status_code == 200
    assert r.json() == {"task_id": "abc", "text": "Cevap", "outputs": [], "pending_approvals": []}
    assert seen == [("teslime ne kaldı", office)]


def test_empty_sentence_rejected(tmp_path):
    office = make_office(tmp_path)
    r = client_for(office, lambda s, **k: None).post("/task", json={"sentence": "  "})
    assert r.status_code == 400


def test_approve_send_writes_outbox_not_network(tmp_path, monkeypatch):
    office = make_office(tmp_path)
    store = Store(office / "memory" / "office.db")
    aid = store.add_approval("t", "inbox", "send", {"to": "mentor@nexa.org"}, "taslak", "agent")

    import socket

    def no_network(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "create_connection", no_network)
    c = client_for(office, lambda s, **k: None)
    assert [a["id"] for a in c.get("/approvals").json()] == [aid]
    r = c.post(f"/approvals/{aid}", json={"approved": True})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    written = json.loads((office / "outbox" / f"{aid}.json").read_text())
    assert written["action"] == "send" and written["payload"] == {"to": "mentor@nexa.org"}
    assert c.get("/approvals").json() == []


def test_reject_writes_nothing(tmp_path):
    office = make_office(tmp_path)
    aid = Store(office / "memory" / "office.db").add_approval("t", "a", "delete", {}, "r", "user")
    c = client_for(office, lambda s, **k: None)
    assert c.post(f"/approvals/{aid}", json={"approved": False}).json()["status"] == "rejected"
    assert not (office / "outbox").exists()
    assert c.post(f"/approvals/{aid}", json={"approved": True}).status_code == 409


def test_trace_has_no_message_content(tmp_path):
    office = make_office(tmp_path)
    fake = FakeModels(route(("a", "gizli alt görev")), agent_text="ajan cevabı")
    handler = functools.partial(handle, call=fake, env=ENV)
    c = client_for(office, handler)
    task_id = c.post("/task", json={"sentence": "çok özel cümle"}).json()["task_id"]
    trace = c.get("/trace", params={"task_id": task_id}).json()
    assert len(trace) >= 3
    dumped = json.dumps(trace, ensure_ascii=False)
    assert "çok özel cümle" not in dumped and "ajan cevabı" not in dumped and "gizli" not in dumped


def test_index_served(tmp_path):
    r = client_for(make_office(tmp_path), lambda s, **k: None).get("/")
    assert r.status_code == 200 and "<form" in r.text


def test_trigger_unknown_agent_404(tmp_path):
    r = client_for(make_office(tmp_path), lambda s, **k: None).post("/triggers/ghost/run")
    assert r.status_code == 404
