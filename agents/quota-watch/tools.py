"""quota-watch: provider request quotas and monthly budget, computed in code from the trace log."""

from datetime import date

from office.store import Store
from office.usage import cli_usage, grand_total_line, provider_calls_month, provider_calls_today

USAGE_DAYS = 30


def over_threshold(store: Store, limits: dict, budget: float, ratio: float = 0.8,
                   today: date | None = None) -> list[str]:
    day = today or date.today()
    daily, monthly = provider_calls_today(store, day), provider_calls_month(store, day)
    out = []
    for provider, cfg in sorted((limits or {}).items()):
        if not isinstance(cfg, dict):
            continue
        for key, calls, label in (("daily_requests", daily, "istek"), ("monthly_requests", monthly, "istek/ay")):
            limit = cfg.get(key)
            used = calls.get(provider, 0)
            if isinstance(limit, int) and limit > 0 and used / limit >= ratio:
                out.append(f"{provider}: {used}/{limit} {label} (%{round(used / limit * 100)})")
    cost = store.month_cost()
    if budget and cost / budget >= ratio:
        out.append(f"aylık bütçe: {cost:.2f}/{budget:.2f} $ (%{round(cost / budget * 100)})")
    return out


def has_news(sources: dict) -> bool:
    return bool(str(sources.get("esik") or "").strip())


def gather(task: str, context: dict) -> dict[str, str]:
    store = context.get("store")
    if store is None:
        return {"esik": "", "bugun_cagrilar": "okunamadı", "ay_maliyet": "okunamadı", "cli": "okunamadı"}
    today = context.get("today") or date.today()
    limits = context.get("quota") or {}
    budget = context.get("budget")
    budget = float(budget) if isinstance(budget, (int, float)) else 5.0
    calls = provider_calls_today(store, today)
    usage = cli_usage(date.fromordinal(today.toordinal() - USAGE_DAYS), context.get("usage_roots"))
    cli_lines = [f"{n}: " + ", ".join(f"{k} {v}" for k, v in vals.items()) for n, vals in usage.items()]
    total_line = grand_total_line(usage)
    if total_line:
        cli_lines.append(total_line)
    return {
        "esik": "\n".join(over_threshold(store, limits, budget, today=today)),
        "bugun_cagrilar": ", ".join(f"{k} {v}" for k, v in sorted(calls.items())) or "yok",
        "ay_maliyet": f"{store.month_cost():.2f}/{budget:.2f} $",
        "cli": "\n".join(cli_lines),
    }
