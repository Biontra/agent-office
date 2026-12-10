"""quota-watch: provider request quotas and monthly budget, computed in code from the trace log."""

import re
from datetime import date

from office.store import Store
from office.usage import cli_usage, grand_total_line, provider_calls_month, provider_calls_today

USAGE_DAYS = 7


def _percent(used: float, limit: float) -> int:
    rounded = round(100 * used / limit)
    # Never let display rounding label an unfilled quota as full.
    return min(rounded, 99) if used < limit else max(rounded, 100)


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
                out.append(f"{provider}: {used}/{limit} {label} (%{_percent(used, limit)})")
    cost = store.month_cost()
    if budget and cost / budget >= ratio:
        out.append(f"aylık bütçe: {cost:.2f}/{budget:.2f} $ (%{_percent(cost, budget)})")
    return out


def has_news(sources: dict) -> bool:
    return bool(str(sources.get("esik") or "").strip())


def gather(task: str, context: dict) -> dict[str, str]:
    store = context.get("store")
    if store is None:
        return {"esik": "", "_skip_model": "1",
                "_metin": "okunamadı: bugünkü çağrı sayıları, aylık maliyet ve Claude/Codex kullanımı "
                          "(kayıt veritabanı yok). Kota durumu bilinmiyor."}
    today = context.get("today") or date.today()
    limits = context.get("quota") or {}
    budget = context.get("budget")
    budget = float(budget) if isinstance(budget, (int, float)) else 5.0
    calls = provider_calls_today(store, today)
    sentence = str(context.get("sentence") or task).casefold()
    sentence = sentence.replace("ı", "i").replace("ç", "c").replace("ö", "o").replace("ü", "u")
    if not context.get("trigger") and re.search(r"\b(?:claude|codex)\b", sentence) and re.search(
        r"kota|limit|\bhakkim|\bhaklarim|ne kadar kal|yuzde", sentence
    ) and not re.search(r"dolarsa|doldugunda|bitince|degistir|artir|azalt", sentence):
        names = [name for name in ("Claude", "Codex") if re.search(rf"\b{name.lower()}\b", sentence)]
        return {"_skip_model": "1", "_metin": (
            f"{' ve '.join(names)} için kalan abonelik kotasını doğrulayamıyorum. "
            "Buradaki kayıtlar geçmiş kullanımı gösteriyor, kalan hak veya sıfırlanma saatini değil."
        )}
    usage = cli_usage(date.fromordinal(today.toordinal() - (USAGE_DAYS - 1)), context.get("usage_roots"))
    cli_lines = [f"Dönem: son {USAGE_DAYS} gün"]
    cli_lines += [f"{n}: " + ", ".join(f"{k} {v}" for k, v in vals.items()) for n, vals in usage.items()]
    total_line = grand_total_line(usage)
    if total_line:
        cli_lines.append(total_line)
    return {
        "esik": "\n".join(over_threshold(store, limits, budget, today=today)),
        "bugun_cagrilar": ", ".join(f"{k} {v}" for k, v in sorted(calls.items())) or "yok",
        "ay_maliyet": f"{store.month_cost():.2f}/{budget:.2f} $",
        "cli": "\n".join(cli_lines),
    }


# the source key names are ours (esik, bugun_cagrilar, ay_maliyet, cli): a user never reads them
RAW_LABEL = {"esik": "Eşik", "bugun_cagrilar": "Bugün", "ay_maliyet": "Aylık maliyet", "cli": "Kullanım"}
# a key line in any list/bold dress: "esik:", "- esik:", "**esik**:", "* **esik:**"
RAW_LINE = re.compile(r"^(\s*(?:[-*+•]\s+)?)(?:\*\*|__)?(esik|bugun_cagrilar|ay_maliyet|cli)(?:\*\*|__)?\s*:"
                      r"(?:\*\*|__)?\s*(.*)$", re.I)


def clean_raw_keys(text: str, sources: dict) -> str:
    """`esik: 0.00/5.00 $` was the monthly cost under the threshold's name. A key line whose source is empty is
    dropped (no threshold crossed, so there is no such line); the others lose the raw key for a plain label."""
    lines = []
    for line in str(text or "").splitlines():
        m = RAW_LINE.match(line)
        if m is None:
            lines.append(line)
        elif m.group(2).lower() == "esik" and not str(sources.get("esik") or "").strip():
            continue
        else:
            lines.append(f"{m.group(1)}{RAW_LABEL[m.group(2).lower()]}: {m.group(3)}".rstrip())
    return "\n".join(lines)


PERCENT = re.compile(r"\(%(\d+)\)")
# what only a full quota allows the model to say; the router's switch is not something it can see
FULL_CLAIM = re.compile(r"\bdolu\b|\bdoldu\b|\bdolmuş\b|\bgeçildi\b|\bdüşüldü\b|\batlandı\b"
                        r"|\bdeğiştirildi\b|\byerel\s+model\w*\s+kullanıl", re.I)
# "dolu değil" / "dolarsa ..." / "dolduğunda ...": a negation or the general rule, not a claim
NOT_CLAIM = re.compile(r"\bdeğil\b|\bdolma(dı|mış|z)\b|\beğer\b|\w+r(sa|se)\b"
                       r"|\w+(dığı|diği|duğu|düğü|tığı|tiği|tuğu|tüğü)nda\b", re.I)
CLAUSE = re.compile(r"[^.!?;,\n]+")


def full(esik: str) -> list[str]:
    """The lines of `esik` at 100% or more: whether a quota is full is decided here, never by the model."""
    return [ln for ln in str(esik or "").splitlines()
            if (m := PERCENT.search(ln)) and int(m.group(1)) >= 100]


def summary(sources: dict) -> str:
    esik = [ln for ln in str(sources.get("esik") or "").splitlines() if ln.strip()]
    dolu = full("\n".join(esik))
    near = [ln for ln in esik if ln not in dolu]
    lines = []
    if dolu:
        lines.append("Kota dolu: " + "; ".join(dolu))
    if near:
        lines.append("Sınıra yaklaştı: " + "; ".join(near))
    if not esik:
        lines.append("Kayıtlı limitlerde eşik aşımı görünmüyor; canlı abonelik kotası doğrulanmadı.")
    for key, label in (("bugun_cagrilar", "Bugün"), ("ay_maliyet", "Aylık maliyet")):
        if sources.get(key):
            lines.append(f"{label}: {sources[key]}")
    if sources.get("cli"):
        lines.append(str(sources["cli"]))
    return "\n".join(lines)


def _name(line: str) -> str:
    return line.split(":", 1)[0].strip().split()[-1].lower() if line.split(":", 1)[0].strip() else ""


def wrong_full_claims(text: str, sources: dict) -> list[str]:
    """Clauses of `text` that call a quota full (or switched) while the code's numbers say it is not."""
    esik = str(sources.get("esik") or "")
    dolu = {_name(ln) for ln in full(esik)} - {""}
    known = {_name(ln) for ln in esik.splitlines() if ln.strip()}
    known |= {p.split()[0].lower() for p in str(sources.get("bugun_cagrilar") or "").split(",") if p.split()}
    known.discard("")
    bad = []
    for clause in CLAUSE.findall(str(text or "")):
        if not FULL_CLAIM.search(clause) or NOT_CLAIM.search(clause):
            continue
        named = {n for n in known if re.search(rf"\b{re.escape(n)}\b", clause.lower())}
        if not dolu or any(n not in dolu for n in named):
            bad.append(clause.strip())
    return bad


def after_run(out, sources: dict, context: dict) -> None:
    """Live: groq 85/100 came back as "kota dolu, yerel modele geçildi". Only a provider at 100% or more
    is full; an answer that calls another one full (or says something switched) is replaced by the
    code's own summary. Negations ("dolu değil") and the general rule ("dolarsa ...") are left alone."""
    if sources.get("esik") is None:
        return
    cleaned = clean_raw_keys(out.text, sources)
    if cleaned != str(out.text or ""):  # recorded only when a line really changed
        out.errors.append("model ham kaynak anahtarı yazdı (esik/ay_maliyet...); satırlar kodca düzeltildi")
        out.text = cleaned
    bad = wrong_full_claims(out.text, sources)
    if not bad:
        return
    out.errors.append("model dolu olmayan kotaya dolu dedi; cevap kodun özetiyle değiştirildi: " + "; ".join(bad))
    out.text = summary(sources)
