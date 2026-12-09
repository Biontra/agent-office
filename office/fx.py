"""fx.usd_try: TCMB today.xml'den USD ForexSelling; ağ/XML hatasında "kur alınamadı", uydurma yok."""

import json
import math
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
TIMEOUT = 5
DISK_PATH = Path(__file__).resolve().parent.parent / "memory" / "fx_son_kur.json"
FAIL = {"ok": False, "text": "kur alınamadı"}
_CACHE: dict[str, dict] = {}  # gün -> başarılı sonuç (hata önbelleklenmez)


def fetch_xml() -> str:
    req = urllib.request.Request(URL, headers={"User-Agent": "agent-office"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", "replace")


def parse_usd(xml_text: str) -> tuple[float, str] | None:
    try:
        root = ET.fromstring(xml_text)
        when = root.get("Tarih") or ""
        if not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", when):
            return None
        for cur in root.iter("Currency"):
            if cur.get("Kod") == "USD" or cur.get("CurrencyCode") == "USD":
                sell = float((cur.findtext("ForexSelling") or "").strip())
                unit = float((cur.findtext("Unit") or "").strip())
                if not (math.isfinite(sell) and math.isfinite(unit)) or unit <= 0:
                    return None
                rate = sell / unit
                return (rate, when) if math.isfinite(rate) and rate > 0 else None
    except (ET.ParseError, ValueError, TypeError):
        return None
    return None


def _save(rate: float, when: str) -> None:
    try:
        DISK_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = DISK_PATH.with_name(DISK_PATH.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"rate": rate, "date": when}))
        os.replace(tmp, DISK_PATH)
    except OSError:
        pass


def _load() -> dict | None:
    try:
        d = json.loads(DISK_PATH.read_text())
        rate, when = d["rate"], d["date"]
        if (isinstance(rate, bool) or not isinstance(rate, (int, float)) or not rate > 0 or rate == float("inf")
                or not isinstance(when, str) or not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", when)):
            return None
        return {"ok": True, "rate": float(rate), "date": when, "eski": True}
    except Exception:
        return None


def usd_try(fetch=None, today=None) -> dict:
    day = str(today or date.today())
    if day in _CACHE:
        return _CACHE[day]
    try:
        parsed = parse_usd((fetch or fetch_xml)())
    except Exception:
        parsed = None
    if parsed is None:
        return _load() or dict(FAIL)
    _save(*parsed)
    _CACHE[day] = {"ok": True, "rate": parsed[0], "date": parsed[1]}
    return _CACHE[day]


def to_try(amount_usd: float, result: dict) -> str | None:
    if not result.get("ok"):
        return None
    tl = f"{amount_usd * result['rate']:.2f}"
    if result.get("eski"):
        return f"{amount_usd:.2f} USD ≈ {tl} TL (internet yok; TCMB {result['date']} son bilinen satış kuru {result['rate']:.4f})"
    return f"{amount_usd:.2f} USD ≈ {tl} TL, TCMB {result['date']} satış kuru {result['rate']:.4f}"
