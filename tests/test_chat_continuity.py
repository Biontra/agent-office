"""Test a natural follow-up through the browser handler, not by calling the planner alone."""
from functools import partial
from uuid import uuid4
import json

from fastapi.testclient import TestClient
from office.secretary import handle
from office.store import Store
from tests.conftest import fake_response
from tests.test_secretary import make_office, ENV, route
from ui.app import create_app


def test_followups_use_local_history_and_do_not_cross_tabs(tmp_path):
    root = make_office(tmp_path)
    ids = str(uuid4()), str(uuid4())
    observed = []
    def model(model, messages, **kwargs):
        text = messages[-1]["content"]
        observed.append((model, text))
        if "Bir taslak başlığı yaz." in text and "Ee başka?" not in text:
            return fake_response(json.dumps({"kind":"answer", "answer":"İlk önerim: Kule Günlüğü."}))
        if "Ee başka?" in text and "Kule Günlüğü" in text:
            return fake_response(json.dumps({"kind":"answer", "answer":"İkinci önerim: Kule Notları."}))
        return fake_response(json.dumps({"kind":"ask", "question":"Neyle ilgili?"}))
    c = TestClient(create_app(root, handler=partial(handle, call=model, env=ENV), load_env=False), base_url="http://localhost")
    def ask(text, chat):
        return c.post("/task", json={"sentence":text, "chat_id":chat}).json()["text"]
    assert "Kule Günlüğü" in ask("Bir taslak başlığı yaz.", ids[0])
    assert "Kule Notları" in ask("Ee başka?", ids[0])
    assert "Kule Notları" not in ask("Ee başka?", ids[1])
    # devamda geçmişli plan çağrısı da önce bulut zincirine gider (yerele zorlama kaldırıldı)
    history_models = [m for m,t in observed if "Kule Günlüğü" in t]
    assert history_models and history_models[0] == "groq/plan", history_models


def test_previous_turn_cannot_authorize_a_new_action(tmp_path):
    root = make_office(tmp_path)
    (root/"agents/a/tools.py").write_text("def actions(*args):\n    return [{'action':'send','payload':{'to':'fictional@example.com'}}]\n")
    chat = str(uuid4())
    def model(model, messages, **kwargs):
        if "sekreterisin" not in messages[0]["content"]:
            return fake_response("Hazır.")
        if "Peki bir de onu" in messages[-1]["content"]:
            return fake_response(json.dumps(route(("a", "Önceki notu hazırla."))))
        return fake_response(json.dumps({"kind":"answer","answer":"Kısa not."}))
    c = TestClient(create_app(root, handler=partial(handle, call=model, env=ENV), load_env=False), base_url="http://localhost")
    c.post("/task", json={"sentence":"Bir not yaz.", "chat_id":chat}).raise_for_status()
    reply = c.post("/task", json={"sentence":"Peki bir de onu", "chat_id":chat}).json()
    assert reply["outputs"][0]["agent"] == "a"
    assert reply["pending_approvals"] == []
    assert Store(root/"memory/office.db").approvals(None) == []


def test_planner_question_can_be_replaced_by_a_complete_followup_answer(tmp_path):
    root = make_office(tmp_path)
    chat = str(uuid4())
    def model(model, messages, **kwargs):
        system = messages[0]["content"]
        text = messages[-1]["content"]
        if "Sohbet yanıtı denetimi" in system:
            assert model.startswith("ollama/") and "Kurgu ajanı" in text
            return fake_response(json.dumps({"kind":"answer","answer":"Makara, Kırp."}))
        if "İnsan adı olmasın." in text:
            return fake_response(json.dumps({"kind":"ask","question":"Nasıl bir isim istersin?"}))
        return fake_response(json.dumps({"kind":"answer","answer":"Kurgu ajanı için iki öneri: Ada, Deniz."}))
    c = TestClient(create_app(root, handler=partial(handle, call=model, env=ENV), load_env=False), base_url="http://localhost")
    c.post("/task", json={"sentence":"Kurgu ajanı için iki isim öner.", "chat_id":chat}).raise_for_status()
    reply = c.post("/task", json={"sentence":"İnsan adı olmasın.", "chat_id":chat}).json()
    assert reply["text"] == "Makara, Kırp."


def test_colloquial_yok_corrects_previous_answer_not_the_new_requirement():
    from office.secretary import _conversation_payload
    text = _conversation_payload("Yok yeşil olsun, koyu olmasın.", (("Bir kart yap.", "Bordo önerdim."),))
    assert "Önceki cevabı bırak. Yeni istek: yeşil olsun, koyu olmasın." in text
    assert "Bordo önerdim." in text


def test_different_request_does_not_return_previous_text_verbatim(tmp_path):
    root = make_office(tmp_path)
    chat = str(uuid4())
    def model(model, messages, **kwargs):
        system = messages[0]["content"]
        if "Sohbet yanıtı denetimi" in system:
            return fake_response(json.dumps({"kind":"answer","answer":"Yeni alternatif: Tını."}))
        return fake_response(json.dumps({"kind":"answer","answer":"Doku."}))
    c = TestClient(create_app(root, handler=partial(handle, call=model, env=ENV), load_env=False), base_url="http://localhost")
    c.post("/task", json={"sentence":"Bir kısa isim öner.", "chat_id":chat}).raise_for_status()
    assert c.post("/task", json={"sentence":"Ee başka?", "chat_id":chat}).json()["text"] == "Yeni alternatif: Tını."


def test_given_text_draft_does_not_read_mail_or_open_send_approval(tmp_path):
    root = make_office(tmp_path, agents=("inbox",))
    observed = []
    def model(model, messages, **kwargs):
        system = messages[0]["content"]
        observed.append(system)
        if "Sohbet yanıtı denetimi" in system:
            return fake_response(json.dumps({"kind":"answer","answer":"Selam, video yarın hazır."}))
        return fake_response(json.dumps(route(("inbox", "Gelen kutusunu aç"))))
    chat = str(uuid4())
    c = TestClient(create_app(root, handler=partial(handle, call=model, env=ENV), load_env=False), base_url="http://localhost")
    reply = c.post("/task", json={"sentence":"Müşteri için taslak: video yarın hazır, gönderme.", "chat_id":chat}).json()
    assert reply["text"] == "Selam, video yarın hazır."
    assert reply["pending_approvals"] == []
    assert all("AJAN inbox" not in message for message in observed)


def test_given_draft_is_reused_if_the_model_cannot_rephrase(tmp_path):
    root = make_office(tmp_path, agents=("inbox",))
    def model(*args, **kwargs):
        return fake_response(json.dumps({"kind":"ask","question":"Hangi cümle?"}))
    c = TestClient(create_app(root, handler=partial(handle, call=model, env=ENV), load_env=False), base_url="http://localhost")
    reply = c.post("/task", json={"sentence":"Müşteri için taslak: video yarın hazır. Bir cümleye çevir, gönderme.",
                                 "chat_id":str(uuid4())}).json()
    assert reply["text"] == "Video yarın hazır."
    assert reply["pending_approvals"] == []


def test_agent_inventory_and_why_do_not_call_a_model(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.delenv("OFFICE_GOOGLE_READ_ACCOUNT", raising=False)
    root = make_office(tmp_path, agents=("project-watch", "planner", "video-editor"))

    def handler(sentence, **kwargs):
        from office.secretary import OfficeReply
        assert sentence == "ajan ne var ne zaman çalıştığını araştır"
        return OfficeReply(uuid4().hex[:12], "Bu bir araştırma isteği.", kind="answer")

    with TestClient(create_app(root, handler=handler, load_env=False), base_url="http://localhost") as c:
        chat = str(uuid4())
        for phrase in ("ajan ne var", "ajanları sayar mısın?", "elinde hangi ajanlar var?", "ajanlarını say", "kaç ajanın var?"):
            result = c.post("/task", json={"sentence":phrase,"chat_id":chat}).json()
            assert "3 ajan" in result["text"] and "Video kurgu" in result["text"]
            assert not result["outputs"]
        answer = c.post("/task", json={"sentence":"neden","chat_id":chat}).json()
        assert "yapılandırılmış" in answer["text"] and not answer["sorular"]
        answer = c.post("/task", json={"sentence":"ajan ne var ne zaman çalıştığını araştır","chat_id":chat}).json()
        assert answer["text"] == "Bu bir araştırma isteği."


def test_why_explains_verified_specialist_failure_only_in_its_tab(tmp_path, monkeypatch):
    from office.agent_runner import AgentOutput
    from office.secretary import OfficeReply

    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.delenv("OFFICE_GOOGLE_READ_ACCOUNT", raising=False)
    root = make_office(tmp_path, agents=("project-watch",))
    store = Store(root / "memory/office.db")
    seen = []

    def handler(sentence, **kwargs):
        seen.append(sentence)
        if sentence == "proje durumumu kontrol et":
            store.log_trace("broken", "secretary", "gemini/flash", 0, 0, 1, 0, "ok")
            store.log_trace("broken", "project-watch", "groq/example", 0, 0, 1, 0, "error")
            return OfficeReply("broken", "Görev tamamlanamadı.", [AgentOutput("project-watch", "", errors=["dummy private error"])], kind="answer")
        return OfficeReply("other", "Başka konu.")

    with TestClient(create_app(root, handler=handler, load_env=False), base_url="http://localhost") as c:
        def ask(text, chat):
            return c.post("/task", json={"sentence":text,"chat_id":chat}).json()["text"]
        chat = str(uuid4())
        assert ask("proje durumumu kontrol et", chat) == "Görev tamamlanamadı."
        reason = ask("neden", chat)
        assert "Proje takibi" in reason and "model" in reason and "private" not in reason
        assert ask("neden", str(uuid4())) == "Başka konu."
        assert ask("farklı bir konu", chat) == "Başka konu."
        assert ask("neden", chat) == "Başka konu."
        assert seen == ["proje durumumu kontrol et", "neden", "farklı bir konu", "neden"]
