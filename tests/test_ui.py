import functools
import json
from pathlib import Path

from fastapi.testclient import TestClient

from office.secretary import OfficeReply, handle
from office.store import Store
from tests.test_secretary import ENV, FakeModels, make_office, route
from ui.app import create_app


def client_for(office, handler):
    return TestClient(create_app(office_dir=office, handler=handler, load_env=False), base_url="http://127.0.0.1:8765")


def test_post_task_returns_reply(tmp_path):
    office = make_office(tmp_path)
    seen = []

    def fake_handle(sentence, *, office_dir, from_user):
        seen.append((sentence, office_dir))
        return OfficeReply("abc", "Cevap", [], [])

    r = client_for(office, fake_handle).post("/task", json={"sentence": "teslime ne kaldı"})
    assert r.status_code == 200
    assert r.json() == {"task_id": "abc", "text": "Cevap", "sorular": [], "outputs": [], "pending_approvals": []}
    assert seen == [("teslime ne kaldı", office)]


def test_empty_sentence_rejected(tmp_path):
    office = make_office(tmp_path)
    r = client_for(office, lambda s, **k: None).post("/task", json={"sentence": "  "})
    assert r.status_code == 400


def test_approve_send_writes_outbox_not_network(tmp_path, monkeypatch):
    office = make_office(tmp_path)
    store = Store(office / "memory" / "office.db")
    aid = store.add_approval("t", "inbox", "send", {"to": "mentor@nexa.org", "subject": "s", "body": "b"},
                             "taslak", "agent")

    import socket

    def no_network(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "create_connection", no_network)
    c = client_for(office, lambda s, **k: None)
    assert [a["id"] for a in c.get("/approvals").json()] == [aid]
    r = c.post(f"/approvals/{aid}", json={"approved": True})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert "To: mentor@nexa.org" in (office / "outbox" / f"{aid}.eml").read_text()
    assert c.get("/approvals").json() == []


def test_approve_executes_and_returns_result(tmp_path):
    office = make_office(tmp_path)
    store = Store(office / "memory" / "office.db")
    aid = store.add_approval("t", "a", "cancel_subscription", {"x": 1}, "r", "user")
    c = client_for(office, lambda s, **k: None)
    body = c.post(f"/approvals/{aid}", json={"approved": True}).json()
    assert body["status"] == "approved" and body["result"] == "uygulanmadı: ofis bu eylemi yapmaz"
    written = json.loads((office / "outbox" / f"{aid}.json").read_text())
    assert written["action"] == "cancel_subscription"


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


def test_preferences_endpoints(tmp_path):
    office = make_office(tmp_path)
    store = Store(office / "memory" / "office.db")
    pid = store.add_preference("Kısa yaz")
    c = client_for(office, lambda s, **k: None)
    assert [p["text"] for p in c.get("/preferences").json()] == ["Kısa yaz"]
    assert c.delete(f"/preferences/{pid}").status_code == 200
    assert c.get("/preferences").json() == []
    assert c.delete(f"/preferences/{pid}").status_code == 404


def test_notifications_endpoint(tmp_path):
    office = make_office(tmp_path)
    Store(office / "memory" / "office.db").add_notification("a", "Yeni sonuç hazır, panele bak.", "t")
    c = client_for(office, lambda s, **k: None)
    assert c.get("/notifications").json()[0]["text"] == "Yeni sonuç hazır, panele bak."


def test_approve_unwritable_calendar_returns_200(tmp_path, monkeypatch):
    office = make_office(tmp_path)
    monkeypatch.setenv("CALENDAR_ICS", str(tmp_path / "yok" / "cal.ics"))
    payload = {"summary": "x", "start": "2026-12-10T10:00:00", "end": "2026-12-10T11:00:00"}
    aid = Store(office / "memory" / "office.db").add_approval("t", "a", "calendar_write", payload, "r", "agent")
    r = client_for(office, lambda s, **k: None).post(f"/approvals/{aid}", json={"approved": True})
    assert r.status_code == 200 and r.json()["result"] == "uygulanmadı: takvim yazılamadı"


def test_agents_lists_trigger_state(tmp_path, monkeypatch):
    office = make_office(tmp_path)
    (office / "agents" / "a" / "agent.yaml").write_text(
        "role: r\nmodel: groq/a\ntriggers:\n  - \"cron: 0 9 * * *\"\n  - \"event: new_file:${NOPE_DIR}\"\n")
    monkeypatch.delenv("NOPE_DIR", raising=False)
    rows = client_for(office, lambda s, **k: None).get("/agents").json()["agents"]  # r7: skipped folders sit beside it
    trig = [r for r in rows if r["name"] == "a"][0]["triggers"]
    assert trig[0] == {"raw": "cron: 0 9 * * *", "enabled": True, "reason": ""}
    assert trig[1]["enabled"] is False and trig[1]["reason"] == "NOPE_DIR yok"


def test_scheduler_not_started_when_disabled(tmp_path, monkeypatch):
    import ui.app as ui_app
    started = []
    monkeypatch.setattr(ui_app, "start_scheduler", lambda *a, **k: started.append(1))
    office = make_office(tmp_path)
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    with TestClient(create_app(office_dir=office, handler=lambda s, **k: None, load_env=False)):
        pass
    assert started == []
    monkeypatch.setenv("OFFICE_SCHEDULER", "1")
    with TestClient(create_app(office_dir=office, handler=lambda s, **k: None, load_env=False)):
        pass
    assert started == [1]


def test_pending_approvals_carry_what_and_to_whom(tmp_path):
    office = make_office(tmp_path)
    store = Store(office / "memory" / "office.db")
    store.add_approval("t", "inbox", "send", {"to": "mentor@nexa.org", "subject": "Teslim", "body": "Merhaba hoca"},
                       "taslak", "agent")
    store.add_approval("t", "planner", "calendar_write",
                       {"summary": "FENS111 çalış", "start": "2026-12-10T10:00:00", "end": "2026-12-10T11:30:00"},
                       "blok", "agent")
    store.add_approval("t", "video-editor", "video_cut", {"input": "/v/ders.mp4", "cuts": [[1, 2], [5, 9]]},
                       "kesim", "agent")
    store.add_approval("t", "secretary", "send", {"istek": "Remzi'ye mail gönder"}, "işaret", "user")
    rows = client_for(office, lambda s, **k: None).get("/approvals").json()
    summaries = [r["summary"] for r in rows]
    assert "mentor@nexa.org" in summaries[0] and "Teslim" in summaries[0] and "Merhaba hoca" in summaries[0]
    assert "FENS111 çalış" in summaries[1] and "10:00" in summaries[1] and "11:30" in summaries[1]
    assert "/v/ders.mp4" in summaries[2] and "2 kesim" in summaries[2]
    assert "Remzi'ye mail gönder" in summaries[3]


def test_index_shows_summary_and_result():
    html = (Path(__file__).resolve().parent.parent / "ui" / "index.html").read_text()
    assert "a.summary" in html and "r.result" in html


def test_empty_box_sends_the_example_sentence():
    # Gri örnek cümle yalnız placeholder; kutu boşken Gönder "Boş görev" hatası vermesin, örneği göndersin.
    html = (Path(__file__).resolve().parent.parent / "ui" / "index.html").read_text()
    assert '$("sentence").value.trim() || $("sentence").placeholder' in html
    assert '{sentence: $("sentence").value}' not in html


def test_sensitive_task_flagged_and_panel_has_cover(tmp_path):
    from office.agent_runner import AgentOutput
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    c = client_for(office, lambda s, **k: OfficeReply("t", "Aboneliğin 300 TL", [AgentOutput("s", "x")], []))
    r = c.post("/task", json={"sentence": "abonelikler"}).json()
    assert r["sensitive"] is True and r["text"] == "Aboneliğin 300 TL"  # text stays in the response, covered visually
    assert "Hassas yanıtı göster" in c.get("/").text
    page = c.get("/panel").text
    assert ".sansur pre { filter: blur(8px)" in page  # örtü kuralı gerçekten bulanıklaştırıyor
    assert '<div id="reply-box"><pre id="reply" hidden></pre></div>' in page  # sonuç örtü kutusunun içinde
    assert "Hassas - göstermek için bas" in page


def test_non_sensitive_task_not_flagged(tmp_path):
    from office.agent_runner import AgentOutput
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    c = client_for(office, lambda s, **k: OfficeReply("t", "Plan", [AgentOutput("a", "x")], []))
    assert "sensitive" not in c.post("/task", json={"sentence": "planla"}).json()
