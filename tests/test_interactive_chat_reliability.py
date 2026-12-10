"""Exercise the same /task flow as the composer using synthetic data and mocked models."""
from functools import partial
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from office.secretary import handle
from tests.conftest import fake_response
from tests.test_secretary import ENV, make_office
from ui.app import create_app


def _client(root, model, env=ENV):
    c = TestClient(create_app(root, handler=partial(handle, call=model, env=env), load_env=False),
                   base_url="http://localhost")
    key = str(uuid4())

    def say(text):
        r = c.post("/task", json={"sentence": text, "chat_id": key})
        r.raise_for_status()
        return r.json()
    return say


def _answer(text):
    return fake_response(json.dumps({"kind": "answer", "answer": text}))


def test_social_detour_does_not_restart_task_or_break_followup(tmp_path):
    root = make_office(tmp_path)
    calls = []

    def model(model, messages, **kwargs):
        system = messages[0]["content"]
        user = messages[-1]["content"]
        latest = user.rsplit("Son kullanıcı mesajı:\n", 1)[-1]
        calls.append(user)
        if "Sohbet yanıtı denetimi" in system:
            assert "Çekim listesini yaz." in user
            return _answer("Sıradaki adım: İlk sahne için planladığın açıyı dene.")
        if "Türev nedir?" in latest:
            assert "Çekim listesi" not in user
            return _answer("Türev, bir şeyin anlık değişim hızıdır.")
        if "20 dakikam var." in latest:
            assert "Türev, bir şeyin anlık değişim hızıdır." in user and "Çekim listesi" not in user
            return _answer("20 dakikada 5 dakika tanıma, 15 dakika örneğe ayır.")
        return _answer("Çekim listesini yaz.")

    say = _client(root, model)
    assert say("Yarınki video için en kısa planı yaz.")["text"] == "Çekim listesini yaz."
    assert say("kral napiyosun ya")["text"] == "Buradayım. Sende ne var ne yok?"
    assert len(calls) == 1
    assert "İlk sahne" in say("Peki sırada ne var?")["text"]
    assert "anlık değişim" in say("Türev nedir?")["text"]
    assert "20 dakika" in say("Yok 20 dakikam var.")["text"]


class Throttled(Exception):
    status_code = 429


def test_rate_limited_provider_not_retried_or_exposed_in_chat(tmp_path):
    root = make_office(tmp_path)
    (root / "office.yaml").write_text(
        "secretary:\n  model: groq/first\n  fallback: [groq/second, gemini/third]\n")
    calls = []

    def model(model, messages, **kwargs):
        calls.append(model)
        assert kwargs["num_retries"] == 0 and kwargs["timeout"] <= 12
        raise Throttled("raw provider response, quota of private-account")

    reply = _client(root, model, {"GROQ_API_KEY": "test"})("Yarınki çekim için bir plan çıkar.")
    assert calls == ["groq/first"]
    assert reply["text"] == "Model kullanım sınırına takıldım. Biraz sonra tekrar dene."
    assert reply["outputs"] == [] and not reply["pending_approvals"]


def test_missing_cloud_configuration_does_not_invent_local_fallback(tmp_path):
    root = make_office(tmp_path)
    (root / "office.yaml").write_text("secretary:\n  model: gemini/only\n")
    def should_not_run(*args, **kwargs):
        raise AssertionError("No model should run when the only configured provider lacks its key")

    reply = _client(root, should_not_run, {})("İki farklı giriş cümlesi öner.")
    assert reply["text"] == "Bu sohbet için bağlı bir model yok. Model bağlantısı kurulunca tekrar dene."


def test_rate_limit_still_tries_a_different_configured_provider(tmp_path):
    root = make_office(tmp_path)
    (root / "office.yaml").write_text(
        "secretary:\n  model: groq/first\n  fallback: [groq/second, gemini/third]\n")
    calls = []

    def model(model, messages, **kwargs):
        calls.append(model)
        if model == "groq/first":
            raise Throttled()
        return _answer("Önce kurgu sırasını seç.")

    say = _client(root, model, {"GROQ_API_KEY": "test", "GEMINI_API_KEY": "test"})
    assert say("Nereden başlayayım, üç kısa sahne çekeceğim?")["text"] == "Önce kurgu sırasını seç."
    assert calls == ["groq/first", "gemini/third"]


def test_busy_local_fallback_does_not_block_followup(tmp_path, monkeypatch):
    from office.models import HEAVY_LOCK

    root = make_office(tmp_path)
    calls = []
    lock_attempts = []

    def busy(*, blocking):
        lock_attempts.append(blocking)
        return False

    monkeypatch.setattr(HEAVY_LOCK, "acquire", busy)

    def model(model, messages, **kwargs):
        calls.append(model)
        if "Sohbet yanıtı denetimi" in messages[0]["content"]:
            return _answer("Çekim listesinden ilk sahneyi seç ve dene.")
        return _answer("Çekim listesini yaz.")

    say = _client(root, model)
    assert "Çekim listesini yaz." in say("Yarınki video için plan yaz.")["text"]
    assert "ilk sahneyi seç" in say("Peki sırada ne var?")["text"]
    assert lock_attempts == [False]
    assert calls == ["groq/plan"] * 3
