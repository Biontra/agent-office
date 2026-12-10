"""Exercise source-backed outcomes through the chat endpoint with only the router stubbed."""
import functools
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from office.secretary import handle
from tests.test_secretary import ENV, FakeModels, make_office, route
from ui.app import create_app

AGENTS = Path(__file__).resolve().parents[1] / "agents"


def chat(root, name, task, env=None):
    make_office(root, agents=())
    target = root / "agents" / name
    shutil.copytree(AGENTS / name, target)
    (target / "agent.yaml").write_text("role: Test ajanı\nmodel: groq/fallback\nsensitive: false\n")
    fake = FakeModels(route((name, task)), agent_text="İlgisiz veya doğrulanmamış metin.")
    client = TestClient(create_app(root, handler=functools.partial(handle, call=fake, env={**ENV, **(env or {})}),
                                   load_env=False), base_url="http://localhost:8765")
    return client, fake


def send(client, sentence):
    response = client.post("/task", json={"sentence": sentence})
    assert response.status_code == 200
    return response.json()


def test_missing_named_audio_never_transcribes_unrelated_audio(tmp_path, monkeypatch):
    recordings = tmp_path / "recordings"
    recordings.mkdir()
    (recordings / "başka_ders.wav").write_bytes(b"synthetic")
    monkeypatch.setenv("RECORDINGS_DIR", str(recordings))
    client, fake = chat(tmp_path, "recording-notes", "Ders kaydını özetle")
    reply = send(client, "Kral olmayan-kayıt.wav kaydını özetler misin?")
    assert "dosyasını bulamadım" in reply["text"]
    assert "başka_ders" not in reply["text"] and not fake.agents_run()
    assert not list((tmp_path / "memory").glob("**/*.md"))


def test_multiple_recordings_ask_instead_of_using_latest(tmp_path, monkeypatch):
    recordings = tmp_path / "recordings"
    recordings.mkdir()
    for name in ("ders-1.wav", "ders-2.wav"):
        (recordings / name).write_bytes(b"synthetic")
    monkeypatch.setenv("RECORDINGS_DIR", str(recordings))
    client, fake = chat(tmp_path, "recording-notes", "Ders kaydını özetle")
    reply = send(client, "Ders kaydını özetler misin?")
    assert "Birden fazla kayıt var" in reply["text"]
    assert not fake.agents_run()


def test_missing_remaining_quota_is_not_reported_as_token_total(tmp_path):
    client, fake = chat(tmp_path, "quota-watch", "Kota durumunu oku")
    reply = send(client, "Codex'te ne kadar kotam kalmış?")
    assert "kalan abonelik kotasını doğrulayamıyorum" in reply["text"]
    assert "Codex" in reply["text"] and not fake.agents_run()


def test_colloquial_price_uses_a_dated_charge_not_current_price(tmp_path, monkeypatch):
    statements = tmp_path / "statements"
    statements.mkdir()
    (statements / "sample.csv").write_text("tarih,aciklama,tutar,para\n01.10.2026,CLAUDE,-20,USD\n")
    monkeypatch.setenv("STATEMENT_DIR", str(statements))
    client, fake = chat(tmp_path, "subscriptions", "Claude aboneliğinin fiyatını bul.")
    reply = send(client, "Claude kaç para?")
    assert "son ödeme 20 USD (01.10.2026)" in reply["text"]
    assert "Güncel liste fiyatı" in reply["text"] and not fake.agents_run()


def test_price_without_real_statement_never_substitutes_demo_price(tmp_path, monkeypatch):
    monkeypatch.delenv("STATEMENT_DIR", raising=False)
    client, fake = chat(tmp_path, "subscriptions", "Claude aboneliğinin fiyatını bul.")
    reply = send(client, "Claude kaç para?")
    assert "ödeme kaydı yok" in reply["text"]
    assert "20 USD" not in reply["text"] and not fake.agents_run()


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_cross_product_opens_a_downloadable_offline_scene(tmp_path):
    client, fake = chat(tmp_path, "threejs-explainer", "Vektörel çarpım 3B sahnesi")
    reply = send(client, "Kral vektör çarpımını 3D göster")
    scene = client.get(reply["artifacts"][0]["url"])
    assert scene.status_code == 200 and "text/html" in scene.headers["content-type"]
    assert "<title>Vektörel çarpım</title>" in scene.text
    assert 'import * as THREE from "three"' not in scene.text
    assert 'a × b = (0,0,4)' in scene.text and "c = a.clone().cross(b)" in scene.text
    assert not fake.agents_run()
