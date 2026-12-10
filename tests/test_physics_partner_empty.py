"""Bütün modeller boş dönünce sohbet yolu çökmez; eskisi gibi FIXED_QUESTION (models.py boş cevabı yedeğe devreder)."""
import pytest

from tests.conftest import fake_response
from tests.test_physics_partner import mod  # noqa: F401  (fixture)
from tests.test_secretary import ENV


def test_hep_bos_model_sohbet_yolu_fixed_question(mod, store):  # noqa: F811
    msg, state, hamle = mod.take_turn("Bence Dünya dönüyor", mod.new_state("Bence Dünya dönüyor"), store=store,
                                      task_id="t", call=lambda **k: fake_response("  "), env=ENV,
                                      chain=["groq/x", "ollama/y"])
    assert msg == mod.FIXED_QUESTION and hamle == "soru"


def test_gercek_model_hatasi_yine_firlar(mod, store):  # noqa: F811
    from office.models import NoModelAvailable

    def down(**k):
        raise RuntimeError("down")
    with pytest.raises(NoModelAvailable):
        mod.take_turn("x", mod.new_state("x"), store=store, task_id="t", call=down, env=ENV, chain=["groq/x"])


def test_anahtarsiz_atlanan_arti_bos_gercek_hata_gorunur(mod, store):  # noqa: F811
    """gemini anahtarı yok (atlandı), kalan boş: FIXED_QUESTION ile örtülmez, gerçek hata fırlar."""
    from office.models import NoModelAvailable
    with pytest.raises(NoModelAvailable) as e:
        mod.take_turn("Bence Dünya dönüyor", mod.new_state("Bence Dünya dönüyor"), store=store, task_id="t",
                      call=lambda **k: fake_response(""), env=ENV, chain=["gemini/x", "ollama/y"])
    assert "anahtar yok" in str(e.value) and "gemini/x" in str(e.value)
