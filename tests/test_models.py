import pytest
from litellm.exceptions import RateLimitError

from office.models import NoModelAvailable, complete, provider_has_key
from tests.conftest import fake_response

MSG = [{"role": "user", "content": "gizli cümle"}]


def recorder(responses):
    calls = []

    def call(model, messages, **kw):
        calls.append(model)
        r = responses[model]
        if isinstance(r, Exception):
            raise r
        return r

    return call, calls


def test_provider_has_key():
    env = {"GROQ_API_KEY": "x", "CLOUDFLARE_API_TOKEN": "y"}
    assert provider_has_key("groq/a", env)
    assert not provider_has_key("gemini/a", env)
    assert not provider_has_key("cloudflare/a", env)  # account id missing
    assert provider_has_key("ollama/a", {})


def test_fallback_skips_provider_without_key(store):
    call, calls = recorder({"ollama/b": fake_response("hi")})
    r = complete(["groq/a", "ollama/b"], MSG, store=store, task_id="t", agent="x", call=call, env={})
    assert calls == ["ollama/b"]
    assert r.text == "hi" and r.model == "ollama/b" and r.tokens_in == 10


def test_fallback_on_error(store):
    err = RateLimitError("limit", llm_provider="groq", model="groq/a")
    call, calls = recorder({"groq/a": err, "ollama/b": fake_response("ikinci")})
    r = complete(["groq/a", "ollama/b"], MSG, store=store, task_id="t", agent="x",
                 call=call, env={"GROQ_API_KEY": "k"})
    assert r.text == "ikinci"
    assert [t["status"] for t in store.traces("t")] == ["error", "ok"]


def test_all_models_unavailable(store):
    chain = ["groq/a", "ollama/b"]
    call, _ = recorder({m: RuntimeError("down") for m in chain})
    with pytest.raises(NoModelAvailable) as e:
        complete(chain, MSG, store=store, task_id="t", agent="x", call=call, env={"GROQ_API_KEY": "k"})
    assert e.value.tried == chain
    assert "Hiçbir modele ulaşamadım" in str(e.value)


def test_budget_exceeded_forces_local(store):
    store.log_trace("old", "a", "groq/a", 0, 0, 0, 9.0, "ok")
    call, calls = recorder({"groq/a": fake_response("x"), "ollama/b": fake_response("yerel")})
    r = complete(["groq/a", "ollama/b"], MSG, store=store, task_id="t", agent="x", call=call,
                 env={"GROQ_API_KEY": "k", "OFFICE_MONTHLY_BUDGET_USD": "5"})
    assert calls == ["ollama/b"] and r.text == "yerel"


def test_trace_has_no_message_content(store):
    call, _ = recorder({"ollama/b": fake_response("cevap metni")})
    complete(["ollama/b"], MSG, store=store, task_id="t", agent="x", call=call, env={})
    assert "gizli" not in str(store.traces()) and "cevap metni" not in str(store.traces())


def test_no_attempt_still_writes_error_trace(store):
    with pytest.raises(NoModelAvailable):
        complete(["groq/a"], MSG, store=store, task_id="t", agent="x", call=lambda **k: None, env={})
    rows = store.traces("t")
    assert len(rows) == 1 and rows[0]["status"] == "error" and rows[0]["model"] == "groq/a"


def test_call_gets_timeout(store):
    seen = {}

    def call(model, messages, **kw):
        seen.update(kw)
        return fake_response("x")

    complete(["ollama/b"], MSG, store=store, task_id="t", agent="x", call=call, env={})
    assert seen.get("timeout") and seen["timeout"] <= 300


def test_provider_over_daily_quota_skipped(store):
    for _ in range(50):
        store.log_trace("old", "a", "openrouter/x", 0, 0, 0, 0.0, "ok")
    call, calls = recorder({"openrouter/x": fake_response("bulut"), "ollama/y": fake_response("yerel")})
    r = complete(["openrouter/x", "ollama/y"], MSG, store=store, task_id="t", agent="x", call=call,
                 env={"OPENROUTER_API_KEY": "k"}, limits={"openrouter": {"daily_requests": 50}})
    assert calls == ["ollama/y"] and r.text == "yerel"


def test_under_quota_still_used(store):
    for _ in range(49):
        store.log_trace("old", "a", "openrouter/x", 0, 0, 0, 0.0, "ok")
    call, calls = recorder({"openrouter/x": fake_response("bulut")})
    complete(["openrouter/x"], MSG, store=store, task_id="t", agent="x", call=call,
             env={"OPENROUTER_API_KEY": "k"}, limits={"openrouter": {"daily_requests": 50}})
    assert calls == ["openrouter/x"]


def test_monthly_quota_skipped(store):
    for _ in range(3):
        store.log_trace("old", "a", "cohere/c", 0, 0, 0, 0.0, "ok")
    call, calls = recorder({"cohere/c": fake_response("x"), "ollama/y": fake_response("yerel")})
    complete(["cohere/c", "ollama/y"], MSG, store=store, task_id="t", agent="x", call=call,
             env={"COHERE_API_KEY": "k"}, limits={"cohere": {"monthly_requests": 3}})
    assert calls == ["ollama/y"]


def test_budget_from_office_yaml(store):
    store.log_trace("old", "a", "groq/a", 0, 0, 0, 0.02, "ok")
    call, calls = recorder({"groq/a": fake_response("x"), "ollama/b": fake_response("yerel")})
    complete(["groq/a", "ollama/b"], MSG, store=store, task_id="t", agent="x", call=call,
             env={"GROQ_API_KEY": "k", "OFFICE_MONTHLY_BUDGET_USD": "5"}, budget=0.01)
    assert calls == ["ollama/b"]


def test_no_model_message_separates_skipped(store):
    for _ in range(2):
        store.log_trace("old", "a", "openrouter/x", 0, 0, 0, 0.0, "ok")
    chain = ["gemini/g", "openrouter/x", "groq/a"]
    call, _ = recorder({"groq/a": RuntimeError("down")})
    with pytest.raises(NoModelAvailable) as e:
        complete(chain, MSG, store=store, task_id="t", agent="x", call=call,
                 env={"OPENROUTER_API_KEY": "k", "GROQ_API_KEY": "k"},
                 limits={"openrouter": {"daily_requests": 2}})
    assert str(e.value) == ("Hiçbir modele ulaşamadım: atlandı (anahtar yok): gemini/g; "
                            "atlandı (kota): openrouter/x; hata: groq/a")
