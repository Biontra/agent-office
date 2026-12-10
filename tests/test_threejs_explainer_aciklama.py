import shutil
from pathlib import Path

import pytest

from office.agent_runner import run_agent
from office.config import load_agents
from tests.conftest import fake_response
from tests.test_threejs_explainer import GOOD_JS

ROOT = Path(__file__).resolve().parent.parent
PROMPT = (ROOT / "agents" / "threejs-explainer" / "prompt.md").read_text()
NODE = pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
EXPL = "Küp kendi ekseni etrafında döner ve açısal momentum vektörü dönme ekseni boyunca uzanır."


@pytest.fixture
def spec():
    return load_agents(ROOT / "agents")["threejs-explainer"]


def _run(spec, tmp_path, store, reply, task="dönen küple açısal momentumu göster"):
    return run_agent(spec, task, {"office_dir": str(tmp_path)}, store=store, task_id="t1",
                     call=lambda **k: fake_response(reply))


def test_prompt_asks_for_explanation_with_key_terms():
    low = PROMPT.lower()
    assert "2-4 cümle" in low and "anahtar terim" in low
    for term in ("dalga boyu", "frekans", "manyetik alan", "teğet"):
        assert term in low
    # 10 Ara: örnek terimler eval görevlerinin kabul kelimeleri olmasın (kütle/ivme/tepki/ε/δ/türev cevabı verirdi)
    for term in ("kütle", "ivme", "tepki kuvveti", "ε", "δ", "türev", "bileşke"):
        assert term not in low


def test_prompt_requires_visible_objects_for_quantities():
    assert "ArrowHelper" in PROMPT and "koni" in PROMPT
    assert "yarı saydam bant" in PROMPT and "teğet" in PROMPT.lower()  # "Teğet: çizgi" (örnek listesi çıktı)
    assert "değişken adları" in PROMPT and "yorum" in PROMPT


def test_prompt_no_longer_limits_text_to_two_sentences():
    assert "en çok iki cümle" not in PROMPT


@NODE
def test_missing_explanation_is_reported_not_faked(spec, tmp_path, store):
    out = _run(spec, tmp_path, store, f"```js\n{GOOD_JS}\n```")
    assert any("açıklama" in e for e in out.errors)
    assert out.text.count("Küp") == 0  # nothing invented


@NODE
def test_explanation_only_after_the_code_is_reported(spec, tmp_path, store):
    # konu doğruluğu sezgiyle ölçülmez; ölçüt yalnız "koddan önce anlamlı bir açıklama cümlesi var mı"
    out = _run(spec, tmp_path, store, f"```js\n{GOOD_JS}\n```\n{EXPL}")
    assert any("açıklama" in e for e in out.errors)


@NODE
def test_explanation_with_concept_passes(spec, tmp_path, store):
    out = _run(spec, tmp_path, store, f"{EXPL}\n```js\n{GOOD_JS}\n```")
    assert out.errors == []
    assert "Sahne kaydedildi" in out.text


T = __import__("office.agent_runner", fromlist=["load_tools"]).load_tools(
    load_agents(ROOT / "agents")["threejs-explainer"])
CODE = "\n```js\nconst a = 1;\n```"


@pytest.mark.parametrize("expl,topic", [
    ("Cisme etki eden net kuvvet kütle×ivme kadardır, ok bu kuvveti gösterir.", "Newton'un ikinci yasası"),
    ("Bileşke türevi dıştakinin türevi ile içtekinin türevinin çarpımıdır.", "Zincir kuralı"),
    ("Kırmızı ok net kuvveti, mavi ok ivmeyi gösterir; ikisi aynı yöndedir.", "Newton'un ikinci yasası"),
])
def test_dogru_aciklama_konu_kelimesi_gecmese_de_eksik_sayilmaz(expl, topic):
    assert T.check_explanation(expl + CODE, topic) == []


@pytest.mark.parametrize("expl", ["Momentumdan bahsetmeyeceğim.", "Momentum.", "", "Açısal momentum sahnesi"])
def test_anlamli_cumle_yoksa_eksik_sayilir(expl):
    assert any("açıklama" in e for e in T.check_explanation(expl + CODE, "açısal momentum"))


def test_aciklama_kod_blogundan_sonra_ise_eksik_sayilir():
    assert T.check_explanation(CODE + "\n" + EXPL, "açısal momentum")
