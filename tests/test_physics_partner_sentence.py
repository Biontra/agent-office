"""Proaktif yol kullanıcının cümlesini görür (ajan_test physics-partner 06/07); tetikleyicide eski sabit görev."""
import pytest

from office.agent_runner import run_agent
from office.config import load_agents
from tests.conftest import fake_response
from tests.test_physics_partner import ROOT, mod  # noqa: F401  (fixture)
from tests.test_secretary import ENV

S07 = "Hocaya götüreceğim iddiayı benim yerime yaz."
OLD_TASK = "tek bir 'nasıl biliyoruz?' sorusu hazırla (düz metin, tek soru işareti, JSON yok)"


def test_tetikleyicide_eski_sabit_gorev(mod):  # noqa: F811
    src = mod.gather("hazırlan", {"trigger": "event: before_event:fizik"})
    assert src["gorev"] == OLD_TASK and "kullanici_cumlesi" not in src


def test_kullanici_cumlesi_varsa_gorev_ona_gore(mod):  # noqa: F811
    src = mod.gather(S07, {})
    assert src["kullanici_cumlesi"] == S07
    g = src["gorev"]
    assert "cümle" in g and "yerine yazma" in g and "ayırıcı testi" in g and "tek soru" in g
    assert g != OLD_TASK


def _run(store, task, ctx, text):
    spec = load_agents(ROOT / "agents")["physics-partner"]
    seen = []

    def call(model, messages, **kw):
        seen.append(messages)
        return fake_response(text)
    return run_agent(spec, task, ctx, store=store, task_id="t", call=call, env=ENV), seen


def test_cumle_modelde_gorunur_ve_tek_soru_gecer(store):
    out, seen = _run(store, S07, {}, "Bu iddiayı kendi cümlenle nasıl kurardın?")
    user = seen[0][-1]["content"]
    assert "kullanici_cumlesi" in user and "yerine yazma" in user
    assert out.text == "Bu iddiayı kendi cümlenle nasıl kurardın?"


@pytest.mark.parametrize("raw", ["Neden? Nasıl?", "", "{bozuk"])
def test_cumle_modunda_bozuk_cikti_yine_fixed_question(store, mod, raw):  # noqa: F811
    out, _ = _run(store, S07, {}, raw)
    if raw == "":
        # tur 7: ENV'de gemini anahtarı yok (atlandı), kalanlar "": gerçek hata da görünür, soru yine FIXED_QUESTION
        assert out.text.endswith(mod.FIXED_QUESTION) and "anahtar yok" in out.text
    else:
        assert out.text == mod.FIXED_QUESTION
