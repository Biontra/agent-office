"""Private, manually entered subscription expenses. Never sends or pays anything."""
from dataclasses import dataclass
from uuid import uuid4
from collections import OrderedDict, defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from threading import Lock
from time import monotonic

from .daily_chat import _fold, istanbul_today
from .google_readonly import _one_edit

_VENDORS = {"claude": "Claude", "chatgpt": "ChatGPT", "gemini": "Gemini",
            "github copilot": "GitHub Copilot", "cursor": "Cursor", "netflix": "Netflix",
            "spotify": "Spotify", "adobe": "Adobe", "openrouter": "OpenRouter", "figma": "Figma"}
_NUM = r"\d{1,6}(?:[,.]\d{1,2})?"
_AMOUNT = re.compile(rf"(?<![\w.,+$−-])(?:\$[ ]*(?P<prefix>{_NUM})(?![\d,.])"
                     rf"|(?P<value>{_NUM})\s*(?P<unit>dolar|usd|tl|try|eur|euro|\$)(?!\w))")
_SUB = r"(?:abon[e]?lik|abonel[iğg])\w*"
_READ = re.compile(rf"(?=.*\b{_SUB}\b)(?=.*\b(?:durumda|nasil|listele|goster|gosterir misin|ne|kac|harcadim|verdim|ozetle)\b)")
_MONTH = re.compile(r"\b(?:bu|su) ay(?:a|in)?\b")
_PAID = re.compile(r"\b(?:odedim|verdim|harcadim)\b")
_WRITE = re.compile(r"\b(?:ekle|kaydet|kayda al|isle|yaz)(?:r misin|ar misin|er misin|sana|sene)?[.!?]*$")
_PREVIEW = re.compile(r"\b(?:taslagini|taslak|onizleme)\s*(?:goster|hazirla)?\b")
_PREVIEW_ONLY = re.compile(r"\b(?:kaydetme|ekleme|sadece taslak|sadece onizleme)\b")
_OTHER_PERIOD = re.compile(r"\b(?:gecen|onceki|gelecek|sonraki) aya?\b|\byarin\b")
_OTHER_ACTION = re.compile(r"\b(?:gonder\w*|iptal\w*|sil\w*|odeme\w* yap|satin al\w*|para aktar\w*|degistir\w*)\b")
_CONFIRM = re.compile(r"abon[e]?lik kaydini (onayla|iptal et)")


def _short_expense(query, write, amounts, vendors):
    """A terse explicit monthly write, not a price question, draft, or payment."""
    if not (write and len(amounts) == len(vendors) == 1 and _MONTH.search(query)):
        return False
    head = _AMOUNT.sub(" ", query[:write.start()])
    head = re.sub(rf"\b{re.escape(vendors[0][0])}\b", " ", head)
    head = _MONTH.sub(" ", head)
    words = set(re.findall(r"\w+", head))
    return words <= {"a", "e", "icin", "adina", "harcama", "harcamaya", "harcamalar", "harcamalarina",
                     "harcamalarima", "harcamalarin", "gider", "gidere", "giderlere", "giderlerine", "giderlerime", "da", "de"}


def _amount(cents):
    return f"{cents // 100},{cents % 100:02}" if cents % 100 else str(cents // 100)


@dataclass(frozen=True)
class SubscriptionDraft:
    text: str
    token: str


class LocalSubscriptions:
    def __init__(self, directory: Path):
        self.path = directory / "subscriptions-local.db"
        self._drafts = OrderedDict()
        self._lock = Lock()

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=3)
        try:
            db.execute("CREATE TABLE IF NOT EXISTS expenses (month TEXT, vendor TEXT, cents INTEGER, currency TEXT,"
                       " UNIQUE(month,vendor,cents,currency))")
        except Exception:
            db.close()
            raise
        return db

    def _rows(self, month):
        if not self.path.exists():
            return []
        with closing(self._connect()) as db:
            return db.execute("SELECT vendor,cents,currency FROM expenses WHERE month=? ORDER BY rowid",
                              (month,)).fetchall()

    def respond(self, key, sentence, expected_draft=None):
        q = _fold(sentence).replace("'", " ").replace("’", " ")
        q = " ".join(q.split())
        month = istanbul_today().strftime("%Y-%m")
        if decision := _CONFIRM.fullmatch(q):
            with self._lock:
                draft = self._drafts.get(key)
                if expected_draft is not None and (not draft or draft[2] != expected_draft):
                    return "Bu onay eski bir taslağa ait; güncel kayıt değişmedi."
                self._drafts.pop(key, None)
            if not draft or monotonic() - draft[0] >= 600:
                return "Bu sohbette bekleyen bir abonelik kaydı bulamadım."
            if decision[1] == "iptal et":
                return "Abonelik taslağını iptal ettim; bir şey kaydetmedim."
            period, vendor, cents, currency = draft[1]
            try:
                with closing(self._connect()) as db, db:
                    changed = db.execute("INSERT OR IGNORE INTO expenses VALUES (?,?,?,?)",
                                         (period, vendor, cents, currency)).rowcount
            except (sqlite3.Error, OSError):
                return "Yerel kaydı yazamadım; bir şey kaydedildiğini doğrulayamadım."
            if not changed:
                return "Bu harcama zaten kayıtlı; ikinci kez eklemedim."
            return f"Kaydettim: {vendor}, {_amount(cents)} {currency} ({period}). Ödeme yapmadım."

        if _PREVIEW.search(q) and _PREVIEW_ONLY.search(q) and _MONTH.search(q) and not _OTHER_ACTION.search(q):
            # An explicit preview with "do not save" must not leave a confirmable draft.
            clean = re.sub(r"\b(?:gecen|onceki) aya (?:sayma|yazma|ekleme)\b", "", q)
            amounts = list(_AMOUNT.finditer(clean))
            vendors = [name for raw, name in _VENDORS.items()
                       if re.search(rf"\b{re.escape(raw)}(?:ya|ye|a|e)?\b", clean)]
            with self._lock:
                self._drafts.pop(key, None)
            if _OTHER_PERIOD.search(clean) or len(amounts) != 1 or len(vendors) != 1:
                return "Taslak hazırlamadım. Bu ay için tek servis, tutar ve para birimi yaz."
            prefix, value, unit = amounts[0].groups()
            cents = int(Decimal((prefix or value).replace(",", ".")) * 100)
            if not cents:
                return "Tutar sıfırdan büyük olmalı; bir şey kaydetmedim."
            currency = {"$":"USD", "dolar":"USD", "usd":"USD", "tl":"TRY", "try":"TRY", "eur":"EUR", "euro":"EUR"}[
                "$" if prefix else unit]
            return f"Önizleme: {vendors[0]} · {_amount(cents)} {currency} ({month}). Bir şey kaydetmedim."
        # A negative payment instruction is compatible with drafting a record, never with taking payment.
        q = re.sub(r"[,;]?\s+para cekme(?:\s+(?:yalniz|yanliz))?\s*$", "", q)
        q = re.sub(r"\bysana$", "yazsana", q)
        write = _WRITE.search(q)
        amounts = list(_AMOUNT.finditer(q)) if write else []
        vendors = [(raw, name) for raw, name in _VENDORS.items() if re.search(rf"\b{re.escape(raw)}\b", q)] if write else []
        if not vendors and write and len(amounts) == 1 and _MONTH.search(q):
            close = {(word, name) for word in re.findall(r"[a-z]{5,}", q)
                     for raw, name in _VENDORS.items() if " " not in raw and _one_edit(word, raw)}
            if len(close) == 1:
                vendors = list(close)  # Only a draft; the corrected vendor is shown before approval.
        shorthand = _short_expense(q, write, amounts, vendors)
        if not re.search(rf"\b{_SUB}\b", q) and not shorthand:
            return None
        if _OTHER_ACTION.search(q):
            return "Bu sohbet yalnızca daha önce ödediğin abonelik harcamalarını kaydeder; işlem yapılmadı."
        if write:
            with self._lock:
                self._drafts.pop(key, None)
            if not key:
                return "Kayıt hazırlamak için sohbeti yenileyip tekrar yaz."
            if len(amounts) != 1 or len(vendors) != 1 or not (shorthand or _PAID.search(q)):
                return "Kayıt hazırlamadım. Servisi, ödediğin tek tutarı ve para birimini yaz."
            if re.search(r"\b(?:gecen ay|gelecek ay|yarin|sonraki ay)\b", q):
                return "Bu ekrandan yalnızca bu aya ait ödemeleri kaydedebiliyorum; bir şey kaydetmedim."
            prefix, value, unit = amounts[0].groups()
            if prefix is not None:
                value, unit = prefix, "$"
            cents = int(Decimal(value.replace(",", ".")) * 100)
            if cents <= 0:
                return "Tutar sıfırdan büyük olmalı; bir şey kaydetmedim."
            currency = {"$":"USD", "dolar":"USD", "usd":"USD", "tl":"TRY", "try":"TRY", "eur":"EUR", "euro":"EUR"}[unit]
            vendor = vendors[0][1]
            try:
                if (vendor, cents, currency) in self._rows(month):
                    return "Bu harcama zaten kayıtlı; ikinci kez eklemedim."
            except (sqlite3.Error, OSError):
                return "Yerel kaydı okuyamadım; bir şey kaydetmedim."
            token = uuid4().hex
            with self._lock:
                self._drafts[key] = (monotonic(), (month, vendor, cents, currency), token)
                while len(self._drafts) > 128:
                    self._drafts.popitem(last=False)
            return SubscriptionDraft(
                f"{vendor} · {_amount(cents)} {currency} ({month}) için taslak hazırladım; henüz kaydetmedim. "
                "Onaylarsan sadece harcama kaydına eklenir, ödeme yapılmaz.", token)

        if _READ.search(q):
            try:
                rows = self._rows(month)
            except (sqlite3.Error, OSError):
                return "Yerel abonelik kayıtlarını okuyamadım."
            note = "Banka/ekstre bağlı değil; sadece elle eklenen kayıtları görüyorum."
            if not rows:
                return "Bu ay için elle girilmiş abonelik kaydı yok. " + note
            totals = defaultdict(int)
            lines = [f"Bu ay elle kaydedilen abonelik harcamaları ({month}):"]
            for vendor, cents, currency in rows:
                lines.append(f"• {vendor}: {_amount(cents)} {currency}")
                totals[currency] += cents
            lines.append("Toplam: " + " + ".join(f"{_amount(cents)} {unit}" for unit, cents in sorted(totals.items())))
            return "\n".join((*lines, note))
        return None
