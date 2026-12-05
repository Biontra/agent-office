"""Model layer: key-aware fallback chain over LiteLLM, budget cap, trace."""

import os
import time
from dataclasses import dataclass

import litellm

from office.store import Store

PROVIDER_KEYS = {
    "gemini": ("GEMINI_API_KEY",),
    "groq": ("GROQ_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "cohere": ("COHERE_API_KEY",),
    "cloudflare": ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"),
}
DEFAULT_BUDGET_USD = 5.0
CALL_TIMEOUT_S = 180  # local models on a laptop are slow; a stuck provider must not hang forever


@dataclass
class ModelResult:
    text: str
    model: str
    tokens_in: int
    tokens_out: int
    seconds: float
    cost_usd: float


class NoModelAvailable(RuntimeError):
    def __init__(self, tried: list[str]):
        self.tried = list(tried)
        super().__init__("Hiçbir modele ulaşamadım: " + ", ".join(self.tried))


def provider_of(model: str) -> str:
    return model.split("/", 1)[0]


def is_local(model: str) -> bool:
    return provider_of(model) == "ollama"


def provider_has_key(model: str, env=os.environ) -> bool:
    provider = provider_of(model)
    if provider == "ollama":
        return True
    keys = PROVIDER_KEYS.get(provider)
    if keys is None:
        return False
    return all(env.get(k) for k in keys)


def _get(obj, key):
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _parse(resp) -> tuple[str, int, int]:
    choice = _get(resp, "choices")[0]
    text = _get(_get(choice, "message"), "content") or ""
    usage = _get(resp, "usage") or {}
    return text, int(_get(usage, "prompt_tokens") or 0), int(_get(usage, "completion_tokens") or 0)


def _cost(resp) -> float:
    try:
        return float(litellm.completion_cost(completion_response=resp) or 0.0)
    except Exception:
        return 0.0


def _call_kwargs(model: str, env) -> dict:
    provider = provider_of(model)
    if provider == "ollama":
        return {"api_base": env.get("OLLAMA_HOST", "http://localhost:11434")}
    if provider == "cloudflare":
        return {"api_key": env.get("CLOUDFLARE_API_TOKEN"), "account_id": env.get("CLOUDFLARE_ACCOUNT_ID")}
    keys = PROVIDER_KEYS.get(provider)
    return {"api_key": env.get(keys[0])} if keys else {}


def _budget(env) -> float:
    try:
        return float(env.get("OFFICE_MONTHLY_BUDGET_USD") or DEFAULT_BUDGET_USD)
    except ValueError:
        return DEFAULT_BUDGET_USD


def complete(chain: list[str], messages: list[dict], *, store: Store, task_id: str, agent: str,
             call=None, env=None) -> ModelResult:
    call = call or litellm.completion
    env = os.environ if env is None else env
    candidates = list(chain)
    if store.month_cost() >= _budget(env):
        candidates = [m for m in candidates if is_local(m)]
    attempted = False
    for model in candidates:
        if not provider_has_key(model, env):
            continue
        attempted = True
        start = time.monotonic()
        try:
            resp = call(model=model, messages=messages, timeout=CALL_TIMEOUT_S, **_call_kwargs(model, env))
            text, tin, tout = _parse(resp)
        except Exception:
            store.log_trace(task_id, agent, model, 0, 0, time.monotonic() - start, 0.0, "error")
            continue
        seconds = time.monotonic() - start
        cost = _cost(resp)
        store.log_trace(task_id, agent, model, tin, tout, seconds, cost, "ok")
        return ModelResult(text, model, tin, tout, seconds, cost)
    if not attempted:
        store.log_trace(task_id, agent, ",".join(chain), 0, 0, 0.0, 0.0, "error")
    raise NoModelAvailable(chain)
