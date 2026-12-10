"""Tur 7: anahtarsız/kotalı model atlanıp kalan model "" dönünce after_run'ın yedek metni gerçek hatayı örtmez.
Kural agent_runner'da tek yerde: atlanan model varsa kullanıcı hatayı metinde görür; atlama yoksa eski davranış."""
from dataclasses import replace
from pathlib import Path

import pytest

from office.agent_runner import run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
AGENTS = load_agents(ROOT / "agents")

CASES = {
    "subscriptions": {"bu_hafta": "Bu hafta yenileme yok."},
    "physics-partner": {"gorev": "tek bir 'nasıl biliyoruz?' sorusu hazırla"},
    "week-tracker": {"bugun": "2026-12-14", "tarihler": "TESLİM: 2026-12-18 18:00"},
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_atlanan_model_varsa_gercek_hata_metinde(name, store):
    spec = replace(AGENTS[name], model="gemini/x", fallback=["ollama/y"])
    out = run_agent(spec, "Bu hafta ne var?", {}, store=store, task_id="t", env={},
                    call=lambda **k: fake_response(""), sources_override=CASES[name])
    assert "anahtar yok" in out.text and "gemini/x" in out.text, out.text
    assert any("anahtar yok" in e for e in out.errors)


@pytest.mark.parametrize("name", sorted(CASES))
def test_atlama_yoksa_eski_davranis(name, store):
    spec = replace(AGENTS[name], model="ollama/y", fallback=[])
    out = run_agent(spec, "Bu hafta ne var?", {}, store=store, task_id="t", env={},
                    call=lambda **k: fake_response(""), sources_override=CASES[name])
    assert "Hiçbir modele ulaşamadım" not in out.text and out.text.strip()
    if name == "physics-partner":
        from office.agent_runner import load_tools
        assert out.text == load_tools(spec).FIXED_QUESTION


def test_hata_metne_bir_kez_yazilir(store):
    spec = replace(AGENTS["week-tracker"], model="gemini/x", fallback=["ollama/y"])
    out = run_agent(spec, "Teslim ne zaman?", {}, store=store, task_id="t", env={},
                    call=lambda **k: fake_response(""), sources_override=CASES["week-tracker"])
    assert out.text.count("anahtar yok") == 1, out.text
