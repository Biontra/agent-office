"""subscriptions: renewals found in code from statements and invoice mails; it proposes no actions."""

import calendar
import csv
import os
import re
from dataclasses import dataclass
from datetime import date, datetime
from email import message_from_bytes, policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from office.fx import to_try, usd_try
from office.usage import cli_usage, grand_total_line, provider_calls_today

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
KNOWN_VENDORS = {
    r"anthropic|claude": "Claude",
    r"openai|chatgpt": "ChatGPT",
    r"google one|gemini": "Gemini",
    r"higgsfield": "Higgsfield",
    r"cursor": "Cursor",
    r"github": "GitHub",
}
STATEMENT_LINE = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{4})\s+(.+?)\s+(-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2})\s*$")
INVOICE_SUBJECT = re.compile(r"receipt|fatura|invoice", re.IGNORECASE)
AMOUNT = re.compile(r"(?:amount|tutar)\s*:\s*([\d.,]+)\s*([A-Za-z]{3})?", re.IGNORECASE)
USAGE_DAYS = 7


@dataclass
class Txn:
    date: date
    desc: str
    amount: float
    currency: str


@dataclass
class Sub:
    vendor: str
    amount: float
    currency: str
    last_date: date
    next_renewal: date


def _amount(text: str) -> float:
    text = text.strip().replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return float(text)


def parse_lines(text: str, currency: str = "TRY") -> list[Txn]:
    out = []
    for line in text.splitlines():
        m = STATEMENT_LINE.match(line)
        if m:
            out.append(Txn(datetime.strptime(m.group(1), "%d.%m.%Y").date(), m.group(2), _amount(m.group(3)), currency))
    return out


def parse_statement(path: Path) -> list[Txn]:
    return read_statement(path)[0]


def read_statement(path: Path) -> tuple[list[Txn], int]:
    """Transactions and the number of CSV rows that could not be read (they were silently dropped,
    and an all-broken statement read as "abonelik yok")."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return parse_lines("\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)), 0
    out, bad = [], 0
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                out.append(Txn(datetime.strptime(row["tarih"].strip(), "%d.%m.%Y").date(), row["aciklama"].strip(),
                               _amount(row["tutar"]), (row.get("para") or "TRY").strip() or "TRY"))
            except (KeyError, ValueError, AttributeError, TypeError):
                bad += 1
    return out, bad


def _vendor(desc: str) -> str | None:
    low = desc.lower()
    return next((name for rx, name in KNOWN_VENDORS.items() if re.search(rx, low)), None)


def _normalize(desc: str) -> str:
    return " ".join(re.sub(r"[\d\W_]+", " ", desc).split()).upper()


def _add_month(d: date) -> date:
    year, month = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def find_subscriptions(txns: list[Txn]) -> list[Sub]:
    groups: dict[str, list[Txn]] = {}
    known: set[str] = set()
    for t in txns:
        if t.amount >= 0:
            continue
        vendor = _vendor(t.desc)
        if vendor:
            known.add(vendor)
        key = vendor or _normalize(t.desc)
        if key:
            groups.setdefault(key, []).append(t)
    subs = []
    for key, items in groups.items():
        items.sort(key=lambda t: t.date)
        if key not in known:
            months = {(t.date.year, t.date.month) for t in items}
            amounts = [abs(t.amount) for t in items]
            if len(months) < 2 or (max(amounts) - min(amounts)) / max(amounts) > 0.10:
                continue
        last = items[-1]
        subs.append(Sub(key, abs(last.amount), last.currency, last.date, _add_month(last.date)))
    return sorted(subs, key=lambda s: s.next_renewal)


def due_soon(subs: list[Sub], today: date, days: int = 3) -> list[Sub]:
    return [s for s in subs if 0 <= (s.next_renewal - today).days <= days]


def this_week(subs: list[Sub], today: date) -> str:
    """Renewals from today to Sunday, as one ready sentence: the model misread "bu hafta"."""
    sunday = date.fromordinal(today.toordinal() + 6 - today.weekday())
    span = f"{today:%d.%m}-{sunday:%d.%m}"
    due = [s for s in subs if today <= s.next_renewal <= sunday]
    if not due:
        return f"Bu hafta ({span}) yenileme yok."
    return f"Bu hafta ({span}) yenilenecek: " + ", ".join(
        f"{s.vendor} {s.amount:.2f} {s.currency} {s.next_renewal:%d.%m.%Y}" for s in due)


NONE_SAID = re.compile(r"(yenilen\w*|abonelik\w*)[^.\n]{0,40}\byok\b|\bhiç(bir)?\b[^.\n]{0,30}yenilen", re.I)


def postcheck(text: str, sources: dict) -> list[str]:
    week = str(sources.get("bu_hafta") or "")
    if "yenilenecek:" in week and NONE_SAID.search(text):
        return ["bu hafta yenileme var ama cevap yok diyor: " + week.split("yenilenecek: ", 1)[1]]
    return []


def after_run(out, sources: dict, context: dict) -> None:
    """The week line comes from code, not the model: it skipped it once and the answer said "yok"."""
    week = str(sources.get("bu_hafta") or "").strip()
    if week:
        text = out.text.replace("bu_hafta: " + week, week)
        if week not in text:
            text = f"{week}\n\n{text}"
            out.errors[:] = [e for e in out.errors if not e.startswith("bu hafta yenileme var")]
        out.text = text
    # what could not be read must reach the user even when the model left it out
    for key in ("okunamayan_satir", "faturalar"):
        note = str(sources.get(key) or "").strip()
        if note.startswith("okunamadı:") and note not in out.text:
            out.text = f"{out.text}\n\n{note}"
    summary = _fallback_summary(out.text, sources, str((context or {}).get("task") or ""))
    if summary:
        out.text = f"{out.text.rstrip()}\n\n{summary}"
        out.errors.append("model cevabı eksik kaldı; sorulan abonelik bilgisi kaynaktan kodla (yedek özet) eklendi")
    sample = str(sources.get("veri_kaynagi") or "").strip()
    if sample and not out.text.startswith(sample):
        out.text = f"{sample}\n\n{out.text}"


def _asked_vendors(rows: list[str], task: str) -> list[str]:
    """Rows whose vendor the question names ("Higgsfield ne zaman?"); empty = a general question."""
    q = _fold(task)  # "GEMINI" and "Gemini" alike (a Turkish lower() made "gemını")
    asked = []
    for r in rows:
        vendor = _fold(r.split(" | ", 1)[0].strip())
        words = [w for w in re.split(r"\W+", vendor) if len(w) >= 3]
        if vendor and (vendor in q or any(re.search(rf"\b{re.escape(w)}", q) for w in words)):
            asked.append(r)
    return asked


def _covered(row: str, text: str) -> bool:
    """The answer names the vendor AND gives its amount or next renewal date (a bare name is not an answer)."""
    vendor, amount, _last, nxt = (x.strip() for x in row.split(" | ")[:4])
    number = amount.split()[0] if amount else ""
    currency = amount.split()[1] if len(amount.split()) > 1 else ""
    day = nxt.replace("sonraki", "").strip()
    return _fold(vendor) in _fold(text) and bool((number and _has_amount(number, text, currency))
                                                 or (day and day in text))


_CURRENCY = r"(?:USD|EUR|GBP|TRY|TL|\$|€|£|₺|dolar\w*|euro\w*|avro\w*|lira\w*|sterlin\w*)"


def _has_amount(number: str, text: str, currency: str = "") -> bool:
    """"20.00" is also written "20", "20,00", "20.0": the same value, not a missing amount. Only a number
    next to a currency is an amount: the 20 in "bugün 20 Aralık" is a date, not the 20.00 USD."""
    try:
        want = float(number.replace(",", "."))
    except ValueError:
        return number in text
    cur = rf"(?:{_CURRENCY}|{re.escape(currency)})" if currency else _CURRENCY
    num = r"(?<![\d.,])(\d+(?:[.,]\d+)?)(?![\d]|[.,]\d)"
    pattern = re.compile(rf"{num}\s*{cur}(?!\w)|(?<!\w){cur}\s*{num}", re.I)
    for m in pattern.finditer(text):
        if float((m.group(1) or m.group(2)).replace(",", ".")) == want:
            return True
    return False


def _fold(s: str) -> str:
    """Case-insensitive, Turkish dotted/dotless i folded together ("CLAUDE", "GİTHUB", "gıthub")."""
    return s.replace("İ", "i").replace("I", "i").replace("ı", "i").lower()


def _fallback_summary(text: str, sources: dict, task: str = "") -> str:
    """Live the answer stopped at the header line (187 chars, no list). When a subscription the question is
    about is missing from the text, its line comes from the sources instead of a second model call. A question
    naming vendors gets only those vendors; the full list, total and rate only answer a general question."""
    rows = [ln.strip() for ln in str(sources.get("abonelikler") or "").splitlines() if ln.count(" | ") >= 3]
    asked = _asked_vendors(rows, task)
    if asked:
        rows = asked
    if not rows or all(_covered(r, text) for r in rows):
        return ""
    soon = {ln.split(" | ", 1)[0] for ln in str(sources.get("yaklasan") or "").splitlines() if " | " in ln}
    lines = ["Yenilemeler:"]
    for r in rows:
        vendor, amount, _last, nxt = (x.strip() for x in r.split(" | ")[:4])
        lines.append(f"- {vendor}: {amount}, {nxt}" + (" (yakında)" if vendor in soon else ""))
    if not asked:
        if sources.get("aylik_toplam"):
            lines.append(f"Aylık toplam: {sources['aylik_toplam']}")
        kur = str(sources.get("kur") or "").strip()
        if kur and kur != "USD abonelik yok":
            lines.append(kur)
    lines.append("Yenileme tarihleri son ödemeye göre tahminidir.")
    return "\n".join(lines)


def has_news(sources: dict) -> bool:
    return bool(str(sources.get("yaklasan") or "").strip())


def invoice_lines(folder: Path) -> list[str]:
    out = []
    for path in sorted(Path(folder).glob("*.eml")):
        msg = message_from_bytes(path.read_bytes(), policy=policy.default)
        if not INVOICE_SUBJECT.search(str(msg["Subject"] or "")):
            continue
        sender = parseaddr(str(msg["From"] or ""))
        name = sender[0] or sender[1] or "?"
        part = msg.get_body(preferencelist=("plain",))
        try:
            body = part.get_content() if part is not None else ""
        except (LookupError, ValueError):
            body = ""
        m = AMOUNT.search(body)
        amount = f"{m.group(1)} {m.group(2) or ''}".strip() if m else "?"
        try:
            when = f"{parsedate_to_datetime(str(msg['Date'])):%Y-%m-%d}"
        except (TypeError, ValueError):
            when = "?"
        out.append(f"{name} · {amount} · {when}")
    return out


def _table(subs: list[Sub]) -> str:
    return "\n".join(f"{s.vendor} | {s.amount:.2f} {s.currency} | son {s.last_date:%d.%m.%Y} | sonraki {s.next_renewal:%d.%m.%Y}"
                     for s in subs)


def _totals(subs: list[Sub]) -> str:
    sums: dict[str, float] = {}
    for s in subs:
        sums[s.currency] = sums.get(s.currency, 0.0) + s.amount
    return ", ".join(f"{v:.2f} {k}" for k, v in sorted(sums.items()))


def unreadable(reason: str) -> dict[str, str]:
    """A missing statement folder is not "no subscriptions": the answer is this sentence, the model never runs."""
    return {"_skip_model": "1", "_metin": f"okunamadı: {reason}"}


def _focused_prices(task: str, context: dict) -> list[str]:
    q = _fold(str(context.get("sentence") or task))
    if context.get("trigger") or re.search(r"toplam|yenile|kullanım|kullanim|token|fatura|kaç tl|kac tl|kaç lira|planlarını", q):
        return []
    if not re.search(r"kaç para|kac para|fiyat|ücret|ucret|tutar|kaç usd|kac usd|kaç dolar|kac dolar", q):
        return []
    return [vendor for rx, vendor in KNOWN_VENDORS.items() if re.search(r"\b(?:" + rx + r")\b", q)]


def _recorded_prices(folder: Path, vendors: list[str], today: date) -> str:
    rows, bad = _read_folder(folder)
    subs = {s.vendor: s for s in find_subscriptions([t for t in rows if t.date <= today])}
    lines = []
    for vendor in vendors:
        sub = subs.get(vendor)
        if sub is None:
            lines.append(f"{vendor}: ekstrede doğrulayabildiğim bir ödeme yok.")
        else:
            amount = f"{sub.amount:.2f}".rstrip("0").rstrip(".").replace(".", ",")
            lines.append(f"{vendor} için ekstredeki son ödeme {amount} {sub.currency} ({sub.last_date:%d.%m.%Y}).")
    if bad:
        lines.append("Bazı ekstre satırları okunamadı.")
    return "\n".join(lines + ["Güncel liste fiyatı bu kayıtlardan doğrulanamaz."])


def gather(task: str, context: dict) -> dict[str, str]:
    env = context.get("env") if context.get("env") is not None else os.environ
    vendors = _focused_prices(task, context)
    if vendors:
        names = " ve ".join(vendors)
        configured = env.get("STATEMENT_DIR")
        if not configured or not Path(configured).is_dir():
            answer = f"{names} için erişebildiğim bir ödeme kaydı yok. Güncel fiyatı doğrulayamadım."
        else:
            try:
                answer = _recorded_prices(Path(configured), vendors, context.get("today") or date.today())
            except Exception:
                answer = f"{names} tutarını doğrulayamadım; ekstreyi okuyamadım."
        return {"_skip_model": "1", "recorded_price_verified": "1", "_metin": answer}
    if (os.getenv("OFFICE_GOOGLE_READ_ACCOUNT") and os.getenv("OFFICE_SHARED_GEMINI_MODEL")
            and not env.get("STATEMENT_DIR") and not env.get("INBOX_DIR")):
        return {"_skip_model": "1", "_metin": "Banka ekstresi veya fatura kaynağı bağlı değil. "
                "Bu ay aboneliklerimi listele dersen yalnız elle eklediğin kayıtları gösterebilirim."}
    sample = [name for name, key in (("ekstre", "STATEMENT_DIR"), ("fatura", "INBOX_DIR")) if not env.get(key)]
    folder = Path(env.get("STATEMENT_DIR") or REPO_ROOT / "examples" / "statement")
    if not folder.is_dir():
        return unreadable("ekstrelere erişemedim; abonelik tutarları doğrulanamadı")
    try:
        out = _gather(context, env, folder)
        if sample:  # sample data may be shown, but never as the user's own: the answer is labelled
            # the label names only the part that is sample: a real statement with sample invoices is still real
            parts = {"ekstre": "abonelik tutarları", "fatura": "faturalar"}
            out["veri_kaynagi"] = ("ÖRNEK VERİ: " + " ve ".join(parts[n] for n in sample)
                                   + " örnektir, senin gerçek verin değil.")
        return out
    except Exception:
        return unreadable("ekstre veya fatura kayıtları okunamadı")


def _read_folder(folder: Path) -> tuple[list[Txn], int]:
    txns, bad = [], 0
    for path in sorted(folder.glob("*")):
        if path.suffix.lower() in (".csv", ".pdf"):
            rows, n = read_statement(path)
            txns += rows
            bad += n
    return txns, bad


def _gather(context: dict, env, folder: Path) -> dict[str, str]:
    today = context.get("today") or date.today()
    txns, bad = _read_folder(folder)
    # A row dated after today is not a charge yet (sample statements run ahead); counting it
    # pushed renewals a month too far ("Gemini 09.01" while it renews on 09.12).
    subs = find_subscriptions([t for t in txns if t.date <= today])
    usage = cli_usage(date.fromordinal(today.toordinal() - (USAGE_DAYS - 1)), context.get("usage_roots"))
    usage_lines = [f"Dönem: son {USAGE_DAYS} gün"]
    usage_lines += [f"{name}: " + ", ".join(f"{k} {v}" for k, v in vals.items()) for name, vals in usage.items()]
    total_line = grand_total_line(usage)
    if total_line:
        usage_lines.append(total_line)
    store = context.get("store")
    if store is not None:
        calls = provider_calls_today(store, today)
        usage_lines.append("bugünkü çağrılar: " + (", ".join(f"{k} {v}" for k, v in sorted(calls.items())) or "yok"))
    inbox = Path(env.get("INBOX_DIR") or REPO_ROOT / "examples" / "inbox")
    invoices = invoice_lines(inbox) if inbox.is_dir() else None
    rate = usd_try(context.get("fx_fetch"), today)
    kur = "\n".join(to_try(s.amount, rate) for s in subs if s.currency == "USD") if rate["ok"] else rate["text"]
    out = {
        "kur": kur or "USD abonelik yok",
        "abonelikler": _table(subs) or "abonelik bulunamadı",
        "yaklasan": _table(due_soon(subs, today)),
        "bu_hafta": this_week(subs, today),
        "aylik_toplam": _totals(subs) or "abonelik yok",
        "kullanim": "\n".join(usage_lines),
        "faturalar": "okunamadı: fatura kayıtlarına erişemedim" if invoices is None
        else "\n".join(invoices) or "fatura yok",
    }
    if bad:
        out["okunamayan_satir"] = f"okunamadı: {bad} satır (ekstrede); bu satırlardaki abonelikler bilinmiyor"
        if not subs:
            out["abonelikler"] = out["aylik_toplam"] = f"bilinmiyor; okunamadı: {bad} satır"
    return out
