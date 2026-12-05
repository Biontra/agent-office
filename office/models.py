"""Model layer: key-aware fallback chain over LiteLLM, budget cap, trace."""

import os
import time
from contextlib import nullcontext
from dataclasses import dataclass

import litellm

from office.heavy import HEAVY_LOCK
from office.store import Store
from office.usage import provider_calls_month, provider_calls_today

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
    def __init__(self, tried: list[str], no_key: list[str] | None = None, quota: list[str] | None = None,
                 errors: list[str] | None = None):
        self.tried = list(tried)
        self.no_key = list(no_key or [])
        self.quota = list(quota or [])
        self.errors = list(errors or [])
        parts = []
        if self.no_key:
            parts.append("atlandı (anahtar yok): " + ", ".join(self.no_key))
        if self.quota:
            parts.append("atlandı (kota): " + ", ".join(self.quota))
        if self.errors:
            parts.append("hata: " + ", ".join(self.errors))
        super().__init__("Hiçbir modele ulaşamadım: " + ("; ".join(parts) if parts else ", ".join(self.tried)))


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


def _quota_spent(model: str, limits: dict | None, today: dict[str, int], month: dict[str, int]) -> bool:
    provider = provider_of(model)
    cfg = (limits or {}).get(provider)
    if not isinstance(cfg, dict):
        return False
    daily, monthly = cfg.get("daily_requests"), cfg.get("monthly_requests")
    if isinstance(daily, int) and today.get(provider, 0) >= daily:
        return True
    return isinstance(monthly, int) and month.get(provider, 0) >= monthly


def complete(chain: list[str], messages: list[dict], *, store: Store, task_id: str, agent: str,
             call=None, env=None, limits: dict | None = None, budget: float | None = None) -> ModelResult:
    call = call or litellm.completion
    env = os.environ if env is None else env
    candidates = list(chain)
    if store.month_cost() >= (budget if budget is not None else _budget(env)):
        candidates = [m for m in candidates if is_local(m)]
    today_calls = provider_calls_today(store) if limits else {}
    month_calls = provider_calls_month(store) if limits else {}
    no_key: list[str] = []
    skipped_quota: list[str] = []
    errors: list[str] = []
    attempted = False
    for model in candidates:
        if not provider_has_key(model, env):
            no_key.append(model)
            continue
        if _quota_spent(model, limits, today_calls, month_calls):
            skipped_quota.append(model)
            continue
        attempted = True
        start = time.monotonic()
        try:
            with HEAVY_LOCK if is_local(model) else nullcontext():  # local model and Whisper never overlap
                resp = call(model=model, messages=messages, timeout=CALL_TIMEOUT_S, **_call_kwargs(model, env))
            text, tin, tout = _parse(resp)
        except Exception:
            store.log_trace(task_id, agent, model, 0, 0, time.monotonic() - start, 0.0, "error")
            errors.append(model)
            continue
        seconds = time.monotonic() - start
        cost = _cost(resp)
        store.log_trace(task_id, agent, model, tin, tout, seconds, cost, "ok")
        return ModelResult(text, model, tin, tout, seconds, cost)
    if not attempted:
        store.log_trace(task_id, agent, ",".join(chain), 0, 0, 0.0, 0.0, "error")
    raise NoModelAvailable(chain, no_key, skipped_quota, errors)
