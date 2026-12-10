from datetime import date
from pathlib import Path

from office.agent_runner import load_tools
from office.config import load_agents

REPO = Path(__file__).resolve().parent.parent
tools = load_tools(load_agents(REPO / "agents")["quota-watch"])
LIMITS = {"openrouter": {"daily_requests": 50}, "cohere": {"monthly_requests": 10}}


def _calls(store, provider, n):
    for _ in range(n):
        store.log_trace("t", "a", f"{provider}/m", 0, 0, 0, 0.0, "ok")


def test_over_threshold_80_percent(store):
    _calls(store, "openrouter", 41)
    assert tools.over_threshold(store, LIMITS, 5.0) == ["openrouter: 41/50 istek (%82)"]


def test_under_threshold_not_listed(store):
    _calls(store, "openrouter", 39)
    assert tools.over_threshold(store, LIMITS, 5.0) == []


def test_budget_and_monthly_listed(store):
    _calls(store, "cohere", 9)
    store.log_trace("t", "a", "groq/x", 0, 0, 0, 4.1, "ok")
    out = tools.over_threshold(store, LIMITS, 5.0)
    assert "cohere: 9/10 istek/ay (%90)" in out and "aylık bütçe: 4.10/5.00 $ (%82)" in out


def test_gather_and_has_news(store, tmp_path):
    _calls(store, "openrouter", 45)
    src = tools.gather("kota", {"store": store, "quota": LIMITS, "budget": 5, "usage_roots": {
        "claude": tmp_path / "yok", "codex": tmp_path / "yok2"}})
    assert set(src) == {"esik", "bugun_cagrilar", "ay_maliyet", "cli"}
    assert tools.has_news(src) and "openrouter 45" in src["bugun_cagrilar"]
    assert "kayıt yok" in src["cli"]
    assert not tools.has_news({"esik": ""})


def test_agent_card_loads():
    spec = load_agents(REPO / "agents")["quota-watch"]
    assert spec.model == "cohere/command-a-plus-05-2026" and spec.fallback == ["gemini/gemini-3.6-flash", "ollama/qwen3:8b"]
    assert spec.triggers == ["event: threshold", "cron: 0 20 * * *"]



def test_rounded_budget_cannot_appear_full_early(store):
    store.log_trace("t", "a", "groq/x", 0, 0, 0, 4.99, "ok")
    crossed = tools.over_threshold(store, {}, 5.0)
    assert crossed == ["aylık bütçe: 4.99/5.00 $ (%99)"]
    assert tools.full("\n".join(crossed)) == []
