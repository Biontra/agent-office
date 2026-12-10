"""Local qwen3 models must not 'think' for minutes; usage window is 7 days and says so."""
import importlib.util
from datetime import date
from pathlib import Path

from office import models
from office.models import complete
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
MSG = [{"role": "user", "content": "selam"}]


def _kw(model, env=None):
    seen = {}

    def call(model, messages, **kw):
        seen["model"], seen["kw"] = model, kw
        return fake_response("tamam")

    return call, seen


def test_qwen3_8b_gets_think_false(store):
    call, seen = _kw("x")
    complete(["ollama/qwen3:8b"], MSG, store=store, task_id="t", agent="a", call=call, env={})
    assert seen["kw"].get("think") is False


def test_configured_model_name_is_called_and_logged_as_is(store):
    # no hidden rerouting: the name in the config is the name called and recorded
    for name in ("ollama/qwen3:4b-instruct", "ollama/qwen3:4b"):
        call, seen = _kw("x")
        r = complete([name], MSG, store=store, task_id="t", agent="a", call=call, env={})
        assert seen["model"] == name and r.model == name
    assert {t["model"] for t in store.traces()} == {"ollama/qwen3:4b-instruct", "ollama/qwen3:4b"}


def test_cloud_answer_keeps_think_text(store):
    def call(model, messages, **kw):
        return fake_response("Etiket: <think>örnek</think> ve devamı")

    r = complete(["groq/qwen/qwen3.8-27b"], MSG, store=store, task_id="t", agent="a", call=call,
                 env={"GROQ_API_KEY": "k"})
    assert r.text == "Etiket: <think>örnek</think> ve devamı"


def test_missing_local_model_error_names_real_model(store):
    def call(model, messages, **kw):
        raise RuntimeError("model not found")

    try:
        complete(["ollama/qwen3:4b-instruct"], MSG, store=store, task_id="t", agent="a", call=call, env={})
    except models.NoModelAvailable as exc:
        assert "ollama/qwen3:4b-instruct" in str(exc)
    else:
        raise AssertionError("beklenen hata gelmedi")


def test_other_models_untouched(store):
    for m in ("ollama/llama3.2:3b", "groq/llama"):
        call, seen = _kw(m)
        complete([m], MSG, store=store, task_id="t", agent="a", call=call, env={"GROQ_API_KEY": "k"})
        assert "think" not in seen["kw"] and seen["model"] == m


def test_think_block_is_stripped(store):
    def call(model, messages, **kw):
        return fake_response("<think>önce düşünürüm\nuzun</think>\n\nAnkara.")

    r = complete(["ollama/qwen3:8b"], MSG, store=store, task_id="t", agent="a", call=call, env={})
    assert r.text == "Ankara."


def test_unclosed_think_block_is_dropped(store):
    # unclosed <think> = only reasoning, no answer: it is stripped, the empty rest is no answer,
    # so the next fallback answers; the reasoning never reaches the user
    def call(model, messages, **kw):
        return fake_response("<think>yarım kaldı" if model == "ollama/qwen3:8b" else "Ankara.")

    r = complete(["ollama/qwen3:8b", "ollama/llama3.2:3b"], MSG, store=store, task_id="t", agent="a",
                 call=call, env={})
    assert r.text == "Ankara." and r.model == "ollama/llama3.2:3b"
    assert "think" not in r.text and "yarım" not in r.text
    assert [t["status"] for t in store.traces("t")] == ["error", "ok"]


def test_unclosed_think_block_only_model_is_empty_error(store):
    def call(model, messages, **kw):
        return fake_response("<think>yarım kaldı")

    try:
        complete(["ollama/qwen3:8b"], MSG, store=store, task_id="t", agent="a", call=call, env={})
    except models.NoModelAvailable as exc:
        assert exc.empty == ["ollama/qwen3:8b"] and "yarım" not in str(exc)
    else:
        raise AssertionError("beklenen hata gelmedi")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "agents" / name / "tools.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _jl(path, rows):
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def test_usage_window_is_seven_days_and_labelled(store, tmp_path):
    # gerçek gather (quota-watch ve subscriptions): 10 ve 7 gün önceki satır sayılmaz, 6 gün önceki sayılır
    today = date(2026, 12, 9)
    ten, seven, six, one = ("2026-11-29T12:00:00Z", "2026-12-02T12:00:00Z",
                            "2026-12-03T12:00:00Z", "2026-12-08T12:00:00Z")

    def row(ts, n):
        return {"timestamp": ts, "message": {"usage": {"input_tokens": n, "output_tokens": 0}}}

    _jl(tmp_path / "claude" / "a.jsonl", [row(ten, 1000), row(seven, 300), row(six, 20), row(one, 5)])
    roots = {"claude": tmp_path / "claude", "codex": tmp_path / "yok"}
    for name in ("quota-watch", "subscriptions"):
        tools = _load(name)
        assert tools.USAGE_DAYS == 7
        if name == "quota-watch":
            text = tools.gather("token", {"store": store, "today": today, "usage_roots": roots})["cli"]
        else:
            ctx = {"env": {"STATEMENT_DIR": str(tmp_path / "ekstre"), "INBOX_DIR": str(tmp_path / "gelen")},
                   "store": store, "today": today, "usage_roots": roots, "fx_fetch": _no_net}
            (tmp_path / "ekstre").mkdir(exist_ok=True)
            text = tools.gather("abonelikler", ctx)["kullanim"]
        assert text.splitlines()[0] == "Dönem: son 7 gün", name
        assert "input_tokens 25," in text, (name, text)


def _no_net():
    raise OSError("testte ağ yok")


def test_empty_config_falls_back_to_instruct_model():
    # yapılandırma boşken sekreter zinciri qwen3:8b yerel modele düşer
    from office.secretary import local_chain, secretary_chain
    chain = secretary_chain({})
    assert chain[-1] == "ollama/qwen3:8b"
    assert local_chain(chain) == ["ollama/qwen3:8b"]
    assert local_chain(["groq/x"]) == ["ollama/qwen3:8b"]
    assert "ollama/qwen3:4b" not in chain


# --- madde 2: yalnız düşünce bloğu her modelde ayıklanır, kalan boşsa sonraki modele düşülür -------------
def test_cloud_think_only_answer_falls_to_next_model(store):
    def call(model, messages, **kw):
        if model == "openrouter/nvidia/nemotron":
            return fake_response("<think>kullanıcı fizik soruyor, önce\nşunu düşüneyim</think>\n")
        return fake_response("Ankara.")

    r = complete(["openrouter/nvidia/nemotron", "groq/llama"], MSG, store=store, task_id="t", agent="a",
                 call=call, env={"OPENROUTER_API_KEY": "k", "GROQ_API_KEY": "k"})
    assert r.text == "Ankara." and r.model == "groq/llama"
    assert [t["status"] for t in store.traces("t")] == ["error", "ok"]


def test_cloud_leading_think_block_is_stripped(store):
    def call(model, messages, **kw):
        return fake_response("<think>uzun düşünce</think>\n\nCevap: 42.")

    r = complete(["openrouter/nvidia/nemotron"], MSG, store=store, task_id="t", agent="a", call=call,
                 env={"OPENROUTER_API_KEY": "k"})
    assert r.text == "Cevap: 42."


def test_cloud_unclosed_think_only_is_empty_error(store):
    def call(model, messages, **kw):
        return fake_response("<think>yarım kaldı")

    try:
        complete(["openrouter/nvidia/nemotron"], MSG, store=store, task_id="t", agent="a", call=call,
                 env={"OPENROUTER_API_KEY": "k"})
    except models.NoModelAvailable as exc:
        assert exc.empty == ["openrouter/nvidia/nemotron"] and "yarım" not in str(exc)
    else:
        raise AssertionError("beklenen hata gelmedi")
