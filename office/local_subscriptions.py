"""Private, manually entered subscription expenses. Never sends or pays anything."""
from collections import OrderedDict, defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from threading import Lock
from time import monotonic

from .daily_chat import _fold, istanbul_today

_VENDORS = {"claude": "Claude", "chatgpt": "ChatGPT", "gemini": "Gemini",
            "github copilot": "GitHub Copilot", "cursor": "Cursor", "netflix": "Netflix",
            "spotify": "Spotify", "adobe": "Adobe", "openrouter": "OpenRouter"}
_AMOUNT = re.compile(r"(?<![\w.,+−-])(\d{1,6}(?:[,.]\d{1,2})?)\s*(dolar|usd|tl|try|eur|euro)(?!\w)")
_SUB = r"abon[e]?lik\w*"
_READ = re.compile(rf"(?=.*\b{_SUB}\b)(?=.*\b(?:durumda|nasil|listele|goster|gosterir misin|ne|kac|harcadim|verdim|ozetle)\b)")
_WRITE = re.compile(r"\b(?:ekle|kaydet|kayda al|isle)(?:r misin|sene)?[.!?]*$")
_OTHER_ACTION = re.compile(r"\b(?:gonder\w*|iptal\w*|sil\w*|odeme\w* yap|satin al\w*|para aktar\w*|degistir\w*)\b")
_CONFIRM = re.compile(r"abon[e]?lik kaydini (onayla|iptal et)")


def _amount(cents):
    return f"{cents // 100},{cents % 100:02}" if cents % 100 else str(cents // 100)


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

    def respond(self, key, sentence):
        q = _fold(sentence).replace("'", " ").replace("’", " ")
        q = " ".join(q.split())
        month = istanbul_today().strftime("%Y-%m")
        if decision := _CONFIRM.fullmatch(q):
            with self._lock:
                draft = self._drafts.pop(key, None)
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

        if not re.search(rf"\b{_SUB}\b", q):
            return None
        if _OTHER_ACTION.search(q):
            return "Bu sohbet yalnızca daha önce ödediğin abonelik harcamalarını kaydeder; işlem yapılmadı."
        if _WRITE.search(q):
            with self._lock:
                self._drafts.pop(key, None)
            if not key:
                return "Kayıt hazırlamak için sohbeti yenileyip tekrar yaz."
            amounts = list(_AMOUNT.finditer(q))
            vendors = [name for raw, name in _VENDORS.items() if re.search(rf"\b{re.escape(raw)}\b", q)]
            if len(amounts) != 1 or len(vendors) != 1 or not re.search(r"\b(?:odedim|verdim|harcadim)\b", q):
                return "Kayıt hazırlamadım. Servisi, ödediğin tek tutarı ve para birimini yaz."
            if re.search(r"\b(?:gecen ay|gelecek ay|yarin|sonraki ay)\b", q):
                return "Bu ekrandan yalnızca bu aya ait ödemeleri kaydedebiliyorum; bir şey kaydetmedim."
            value, unit = amounts[0].groups()
            cents = int(Decimal(value.replace(",", ".")) * 100)
            if cents <= 0:
                return "Tutar sıfırdan büyük olmalı; bir şey kaydetmedim."
            currency = {"dolar":"USD", "usd":"USD", "tl":"TRY", "try":"TRY", "eur":"EUR", "euro":"EUR"}[unit]
            vendor = vendors[0]
            try:
                if (vendor, cents, currency) in self._rows(month):
                    return "Bu harcama zaten kayıtlı; ikinci kez eklemedim."
            except (sqlite3.Error, OSError):
                return "Yerel kaydı okuyamadım; bir şey kaydetmedim."
            with self._lock:
                self._drafts[key] = (monotonic(), (month, vendor, cents, currency))
                while len(self._drafts) > 128:
                    self._drafts.popitem(last=False)
            return (f"{vendor} · {_amount(cents)} {currency} ({month}) için taslak hazırladım; henüz kaydetmedim. "
                    "Kaydetmek için “abonelik kaydını onayla” yaz. Herhangi bir ödeme yapılmaz.")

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
