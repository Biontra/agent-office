import functools
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import office.secretary as secretary
from office.agent_runner import run_agent
from tests.test_secretary import ENV, FakeModels, make_office, route
from ui.app import create_app


@pytest.mark.parametrize("name,sources,agent_text,expected,sentence", [
    ("video-editor", {"video": "ornek.mp4", "sure": "5", "sessizlik_json": "[[1.4,3.4]]",
     "kesimler_json": "[[1.55,3.25]]", "metin": "okunamadı: döküm boş"},
     "Sessizlik bulunmadı.", "1.40–3.40 sn", "Örnek işi yap."),
    ("week-tracker", {"tarihler": "TESLİM: 18.12.2026 18:00\nSUNUM: 20.12.2026 19:00"},
     "Sunum tarihi yok.", "SUNUM: 20.12.2026 19:00", "Son teslim ve sunum tarihini ve saatini yaz."),
    ("quota-watch", {"bugun_cagrilar": "ollama 3", "ay_maliyet": "0.00/5.00 $", "esik": ""},
     "Sağlayıcı bilinmiyor.", "Bugünkü kayıtlı model çağrıları: ollama 3", "Bugünkü model sağlayıcısını ve aylık maliyeti yaz."),
    ("subscriptions", {"abonelikler": "Claude | 20.00 USD | son 01.12 | sonraki 01.01\n"
      "ChatGPT | 20.00 USD | son 01.12 | sonraki 01.01\nGitHub | 18.99 USD | son 01.12 | sonraki 01.01"},
     "Toplam 58.99 USD.", "Claude: 20.00 USD", "Claude ve ChatGPT aboneliklerini ve USD tutarlarını listele."),
    ("threejs-explainer", {"konu": "Fizik", "sure": "30"},
     "Sahne üretildi.", "Sahne dosyası oluşturulamadı.", "Örnek işi yap."),
])
def test_verified_media_chat(tmp_path, monkeypatch, name, sources, agent_text, expected, sentence):
    root = make_office(tmp_path)
    source = Path(__file__).resolve().parents[1] / "agents" / name
    target = root / "agents" / name
    shutil.copytree(source, target)
    (target / "agent.yaml").write_text("role: Deneme\nmodel: groq/fixture\nsensitive: false\n")

    def run(spec, task, context, **kw):
        return run_agent(spec, task, context, sources_override=sources, **kw)

    monkeypatch.setattr(secretary, "run_agent", run)
    fake = FakeModels(route((name, "Örnek işi yap")), agent_text=agent_text)
    handler = functools.partial(secretary.handle, call=fake, env=ENV)
    client = TestClient(create_app(root, handler=handler, load_env=False), base_url="http://localhost:8765")
    reply = client.post("/task", json={"sentence": sentence}).json()
    assert expected in reply["text"]
    assert "Sahne üretildi." not in reply["text"]
    assert "Birleşik cevap." not in reply["text"]
    assert not list((root / "outbox").glob("**/*"))
    assert "58.99" not in reply["text"]


def test_multi_agent_chat_keeps_measured_video_and_failed_scene(tmp_path, monkeypatch):
    root = make_office(tmp_path)
    agents = Path(__file__).resolve().parents[1] / "agents"
    for name in ("video-editor", "threejs-explainer"):
        shutil.copytree(agents / name, root / "agents" / name)
        (root / "agents" / name / "agent.yaml").write_text("role: Deneme\nmodel: groq/fixture\nsensitive: false\n")

    previous = []
    def run(spec, task, context, **kw):
        if spec.name == "video-editor":
            sources = {"video":"test.mp4","sure":"5","sessizlik_json":"[[1.4,3.4]]","kesimler_json":"[]",
                       "metin":"okunamadı: döküm boş"}
        else:
            previous.extend(context["previous"])
            sources = {"konu":"Fizik","sure":"30"}
        return run_agent(spec, task, context, sources_override=sources, **kw)

    monkeypatch.setattr(secretary, "run_agent", run)
    fake = FakeModels(route(("video-editor","Sessizliği ölç"),("threejs-explainer","Sahne hazırla")),
                      agent_text="Video sessiz değil. Sahne üretildi.")
    handler = functools.partial(secretary.handle, call=fake, env=ENV)
    client = TestClient(create_app(root, handler=handler, load_env=False), base_url="http://localhost:8765")
    reply = client.post("/task", json={"sentence":"Örnek videoda sessizliği ölç, sonra bir HTML sahnesi üret."}).json()
    assert "1.40–3.40 sn" in reply["text"] and "1.40–3.40 sn" in previous[0]["text"]
    assert "Sahne dosyası oluşturulamadı." in reply["text"]
    assert "Sahne üretildi." not in reply["text"] and "Birleşik cevap." not in reply["text"]
