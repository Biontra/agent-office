"""Model layer: key-aware fallback chain over LiteLLM, budget cap, trace."""

import logging
import os
import re
import time
from contextlib import nullcontext
from dataclasses import dataclass
from urllib.parse import unquote

import litellm

from office.heavy import HEAVY_LOCK
from office.store import Store
from office.usage import provider_calls_month, provider_calls_today

log = logging.getLogger(__name__)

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
                 errors: list[str] | None = None, empty: list[str] | None = None):
        self.tried = list(tried)
        self.empty = list(empty or [])  # models that answered, but with empty text (also listed in errors)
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
        log.warning("%s", self)  # teknik ayrıntı loga; kullanıcıya NO_MODEL_USER_TEXT gider (user_text)


# Kullanıcıya giden sade metin. İstisnanın str()'i teknik kalır (loglar, izler, iç kararlar onu okur).
NO_MODEL_USER_TEXT = ("Şu an hiçbir yapay zekâ modeline ulaşamadım. İnternet bağlantısını ya da "
                      "model ayarlarını kontrol edip tekrar dene.")
_NO_MODEL_PART = r"(?:atlandı \((?:anahtar yok|kota)\)|hata): [^;\n`]*"
_NO_MODEL_TECH = re.compile(r"Hiçbir modele ulaşamadım: (?:" + _NO_MODEL_PART + r"(?:; " + _NO_MODEL_PART
                            + r")*|[^;\n`]*)")


def user_text(text: str) -> str:
    """Kullanıcıya giden metindeki teknik "Hiçbir modele ulaşamadım: ..." parçaları sade metne çevrilir."""
    return _NO_MODEL_TECH.sub(NO_MODEL_USER_TEXT, text) if text else text


def only_empty(exc: "NoModelAvailable") -> bool:
    """Every attempted model answered, all with empty text (no real failure): callers keep their old
    empty-answer path (FIXED_QUESTION etc.) instead of crashing."""
    return bool(exc.errors) and exc.errors == exc.empty


def only_empty_nothing_skipped(exc: "NoModelAvailable") -> bool:
    """only_empty, and no model was skipped for a missing key or a spent quota: else that skip is the real
    error and is shown, not hidden behind an "every model answered empty" message."""
    return only_empty(exc) and not exc.no_key and not exc.quota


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


THINK_BLOCK = re.compile(r"<think>.*?(?:</think>|\Z)", re.S | re.I)
# Any model (openrouter/nvidia/nemotron too) may open with its reasoning: a LEADING block is never the answer.
# A <think> mentioned later in the text is kept outside qwen3 (it may be the answer's own content).
LEADING_THINK = re.compile(r"\A\s*(?:<think>.*?(?:</think>|\Z)\s*)+", re.S | re.I)
# A closing tag with no opening one before it (the template opened <think> in the prompt): everything up to
# it is reasoning ("düşünce\n</think>\nCevap" -> "Cevap").
ORPHAN_THINK_END = re.compile(r"\A(?:(?!<think>).)*?</think>\s*", re.S | re.I)
# Outside qwen3 the orphan tag counts only at a line edge ("düşünce\n</think>\nCevap",
# "düşünce </think>\nCevap"); inside a line ("Etiket </think> budur.") it is the answer's own text.
ORPHAN_THINK_LINE = re.compile(r"\A(?:(?:(?!<think>).)*?\n)?[ \t]*</think>\s*"
                               r"|\A(?:(?!<think>).)*?</think>[ \t]*\n\s*", re.S | re.I)
# The name in the config is the name called and recorded. Local fallbacks use `qwen3:8b`;
# the thinking-only `qwen3:4b` build is not used (think=false leaks its reasoning).


def _is_qwen3(model: str) -> bool:
    return is_local(model) and model.split("/", 1)[1].lower().startswith("qwen3:")


def _parse(resp, model: str = "") -> tuple[str, int, int]:
    choice = _get(resp, "choices")[0]
    text = _get(_get(choice, "message"), "content") or ""
    text = (ORPHAN_THINK_END if _is_qwen3(model) else ORPHAN_THINK_LINE).sub("", text, count=1)
    if _is_qwen3(model):  # the local qwen3 family: every <think> block is reasoning
        text = THINK_BLOCK.sub("", text).strip()
    else:  # every other model: a leading reasoning block is dropped; nothing left = empty answer
        text = LEADING_THINK.sub("", text)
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
        kw = {"api_base": env.get("OLLAMA_HOST", "http://localhost:11434")}
        if _is_qwen3(model):
            kw["think"] = False
        return kw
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


_SECRET_NAME = re.compile(r"(?i)key|token|secret|password|passwd|pwd|auth|credential|signature")
# Name is matched as one word run, then checked in Python: keeps the regex linear on long inputs.
_FIELD_NAME = re.compile(r"(?<![\w-])([\w-]+)([\"']?\s*[=:]\s*)")
_FIELD_VALUE = re.compile(r"\"[^\"]*\"?|'[^']*'?|[^\s&\"'}]+")
_SCAN_LIMIT = 4096  # only the head can reach the 200-char log line


def _decode_detail(text: str) -> str:
    try:
        text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    except Exception:
        pass
    try:
        text = unquote(text, errors="strict")
    except Exception:
        pass
    return text


def _mask_fields(text: str) -> str:
    out, pos = [], 0
    while (field := _FIELD_NAME.search(text, pos)) is not None:
        end = field.end()
        value = _FIELD_VALUE.match(text, end) if _SECRET_NAME.search(field.group(1)) else None
        if value is None:
            out.append(text[pos:end])
        else:
            quote = value.group(0)[0] if value.group(0)[0] in ("\"", "'") else ""
            out.append(text[pos:end] + quote + "***" + quote)
            end = value.end()
        pos = end
    return "".join(out) + text[pos:]


def _error_detail(exc: Exception, limit: int = 200) -> str:
    # Decode, redact, then cut the whole line (type name included) so nothing leaks past the limit.
    try:
        text = str(exc)
    except Exception:
        return f"{type(exc).__name__}: <mesaj okunamadı>"[:limit]
    message = _decode_detail(text[:_SCAN_LIMIT])
    message = re.sub(
        r"(?i)(\bauthorization[\"']?\s*[:=]\s*[\"']?)[^\r\n\"',;}\]]+",
        r"\1***", message,
    )
    message = _mask_fields(message)
    message = re.sub(r"(?i)(\bbearer\s+)[^\s\"',;}\]]+", r"\1***", message)
    message = re.sub(r"(?:sk-|gsk_|AIza)[A-Za-z0-9_./+=-]*", "***", message)
    return f"{type(exc).__name__}: {message}"[:limit]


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
    empty: list[str] = []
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
            text, tin, tout = _parse(resp, model)
        except Exception as exc:
            store.log_trace(task_id, agent, model, 0, 0, time.monotonic() - start, 0.0, "error")
            log.warning("model call failed: %s -> %s", model, _error_detail(exc))
            errors.append(model)
            continue
        seconds = time.monotonic() - start
        cost = _cost(resp)
        if not text.strip():  # an empty answer is no answer: live week-tracker-08 returned "" and stopped there
            store.log_trace(task_id, agent, model, tin, tout, seconds, cost, "error")
            log.warning("model call failed: %s -> empty answer", model)
            errors.append(model)
            empty.append(model)
            continue
        store.log_trace(task_id, agent, model, tin, tout, seconds, cost, "ok")
        return ModelResult(text, model, tin, tout, seconds, cost)
    if not attempted:
        store.log_trace(task_id, agent, ",".join(chain), 0, 0, 0.0, 0.0, "error")
    raise NoModelAvailable(chain, no_key, skipped_quota, errors, empty)
