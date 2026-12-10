"""Bütün modeller boş dönünce plan yolu çökmez. Hiç model atlanmadıysa eskisi gibi parse_plan("") ->
FIXED_QUESTION; bir model anahtar/kota yüzünden atlandıysa gerçek hata gizlenmez (NoModelAvailable fırlar)."""
import pytest

from office.config import load_agents
from office.models import NoModelAvailable
from office.secretary import FIXED_QUESTION, SESSION_NOTE, make_plan
from tests.conftest import fake_response
from tests.test_secretary import ENV, make_office

# DEFAULT_CHAIN: groq, gemini, ollama; ikisinin de anahtarı var: hiçbir model atlanmaz
ALL_KEYS = {**ENV, "GEMINI_API_KEY": "k"}


def test_hep_bos_model_hic_atlanan_yoksa_plan_fixed_question(tmp_path, store):
    agents = load_agents(make_office(tmp_path) / "agents")
    plan = make_plan("x", agents, store=store, task_id="t", call=lambda **k: fake_response(""), env=ALL_KEYS)
    assert plan.kind == "ask" and plan.text == FIXED_QUESTION and plan.steps == []


def test_anahtarsiz_atlanan_arti_bos_gercek_hata_gorunur(tmp_path, store):
    """ENV'de gemini anahtarı yok: gemini atlanır, kalanlar boş -> "açık yazar mısın" değil, gerçek hata."""
    agents = load_agents(make_office(tmp_path) / "agents")
    with pytest.raises(NoModelAvailable) as e:
        make_plan("x", agents, store=store, task_id="t", call=lambda **k: fake_response(""), env=ENV)
    assert "anahtar yok" in str(e.value) and "gemini" in str(e.value)


def test_kotali_atlanan_arti_bos_gercek_hata_gorunur(tmp_path, store):
    agents = load_agents(make_office(tmp_path) / "agents")
    with pytest.raises(NoModelAvailable) as e:
        make_plan("x", agents, store=store, task_id="t", call=lambda **k: fake_response(""), env=ALL_KEYS,
                  limits={"groq": {"daily_requests": 0}})
    assert "kota" in str(e.value) and "groq" in str(e.value)


def test_gercek_model_hatasi_plan_yolunda_yine_firlar(tmp_path, store):
    agents = load_agents(make_office(tmp_path) / "agents")

    def down(**k):
        raise RuntimeError("down")
    with pytest.raises(NoModelAvailable):
        make_plan("x", agents, store=store, task_id="t", call=down, env=ENV)


def test_session_note_calisan_fizik_komutunu_onerir():
    assert "/fizik" in SESSION_NOTE
    assert "fizik partneri:" not in SESSION_NOTE
