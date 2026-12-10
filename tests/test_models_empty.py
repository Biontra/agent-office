"""Boş (yalnız boşluk) model cevabı başarı sayılmaz; sıradaki yedeğe geçilir."""
import pytest

from office.models import NoModelAvailable, complete
from tests.conftest import fake_response
from tests.test_models import MSG, recorder


def test_bos_ilk_model_yedege_gecer(store):
    call, calls = recorder({"groq/a": fake_response("  \n"), "ollama/b": fake_response("ikinci")})
    r = complete(["groq/a", "ollama/b"], MSG, store=store, task_id="t", agent="x", call=call,
                 env={"GROQ_API_KEY": "k"})
    assert r.text == "ikinci" and r.model == "ollama/b" and calls == ["groq/a", "ollama/b"]
    assert [t["status"] for t in store.traces("t")] == ["error", "ok"]


def test_hepsi_bos_hata(store):
    call, calls = recorder({"groq/a": fake_response(""), "ollama/b": fake_response(" ")})
    with pytest.raises(NoModelAvailable) as e:
        complete(["groq/a", "ollama/b"], MSG, store=store, task_id="t", agent="x", call=call,
                 env={"GROQ_API_KEY": "k"})
    assert e.value.errors == ["groq/a", "ollama/b"]


# --- tur 6 (Gemini iddiası): açılış etiketi olmadan kapanan düşünce bloğu da cevaba sızmaz --------------
def test_acilissiz_think_sizmaz(store):
    call, _ = recorder({"groq/a": fake_response("düşünce\n</think>\nCevap")})
    r = complete(["groq/a"], MSG, store=store, task_id="t", agent="x", call=call, env={"GROQ_API_KEY": "k"})
    assert r.text.strip() == "Cevap"


def test_acilissiz_think_qwen3_de_sizmaz(store):
    call, _ = recorder({"ollama/qwen3:8b": fake_response("düşünce\n</think>\nCevap")})
    r = complete(["ollama/qwen3:8b"], MSG, store=store, task_id="t", agent="x", call=call, env={})
    assert r.text.strip() == "Cevap"


def test_yalniz_kapanis_etiketi_varsa_ve_hepsi_dusunceyse_bos_sayilir(store):
    call, _ = recorder({"groq/a": fake_response("düşünce\n</think>\n  "), "ollama/b": fake_response("ikinci")})
    r = complete(["groq/a", "ollama/b"], MSG, store=store, task_id="t", agent="x", call=call,
                 env={"GROQ_API_KEY": "k"})
    assert r.text == "ikinci"


# --- tur 7 (Gemini iddiası): düşünmeyen modelde satır içi "</think>" metnin parçasıdır, kesilmez -------------
def test_satir_ici_kapanis_etiketi_duz_modelde_korunur(store):
    call, _ = recorder({"groq/a": fake_response("Etiket </think> budur.")})
    r = complete(["groq/a"], MSG, store=store, task_id="t", agent="x", call=call, env={"GROQ_API_KEY": "k"})
    assert r.text == "Etiket </think> budur."


def test_satir_basi_kapanis_etiketi_duz_modelde_yine_kesilir(store):
    call, _ = recorder({"groq/a": fake_response("düşünce satırı\nikinci düşünce </think>\nCevap")})
    r = complete(["groq/a"], MSG, store=store, task_id="t", agent="x", call=call, env={"GROQ_API_KEY": "k"})
    assert r.text.strip() == "Cevap"


def test_qwen3_satir_ici_kapanis_etiketi_yine_kesilir(store):
    call, _ = recorder({"ollama/qwen3:8b": fake_response("düşünce </think> Cevap")})
    r = complete(["ollama/qwen3:8b"], MSG, store=store, task_id="t", agent="x", call=call, env={})
    assert r.text.strip() == "Cevap"
