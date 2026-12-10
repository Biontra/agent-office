"""Narrow read-only intent and deadline parsing for comparing a class and inbox."""
import re
from datetime import date
from .daily_chat import _fold

_DAY = re.compile(r"\b(bugun(?:ku)?|yarin(?:ki)?|yarna|yrn|yarinki)\b")
_CLASS = re.compile(r"\bilk (?:ders\w*|lecture|sinif\w*)\b")
_LATEST_MAIL = re.compile(r"\b(?:(?:en yeni|son|en son)(?: gelen)? (?:mail|e[- ]?posta|ileti)\w*|gelen son (?:mail|e[- ]?posta|ileti)\w*)\b")
_DEADLINE = re.compile(r"\b(?:teslim\w*|deadline|due date)\b")
_COMPARE = re.compile(r"\b(?:karsilast\w*|kiyasla\w*|once mi|sonra mi|ayni gun|hangisi once)\b")
_EXCLUDED = re.compile(r"\b(?:iptal|hatirlatma\w*|duyuru\w*|degisiklik\w*|yer saat|yer/saat|teslim\w*|quiz\w*|sinav\w*)\b")
_COURSE = re.compile(r"\b[a-z]{2,8}[ -]?\d{3,4}\b|^(?:ders|lecture)\s*:")

_MONTHS = (
    ("january", "ocak"), ("february", "subat"), ("march", "mart"),
    ("april", "nisan"), ("may", "mayis"), ("june", "haziran"),
    ("july", "temmuz"), ("august", "agustos"), ("september", "eylul"),
    ("october", "ekim"), ("november", "kasim"), ("december", "aralik"),
)
_MONTH = {name: i for i, variants in enumerate(_MONTHS, 1) for name in variants}
_MONTH_WORD = "|".join(_MONTH)
_LABEL = (
    r"(?:due(?: date| on| by)|deadline|(?:son )?teslim(?: tarihi| gunu)?"
    r"|son tarih(?:i)?)(?:\s*[:=\-·]\s*|\s+)"
    r"(?:(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|pazartesi|sali|carsamba|persembe|cuma|cumartesi|pazar),?\s+)?"
)
_DATE = re.compile(
    r"\b" + _LABEL +
    r"(?:(?P<iy>20\d{2})-(?P<im>\d{2})-(?P<id>\d{2})"
    r"|(?P<nd>\d{1,2})[./](?P<nm>\d{1,2})[./](?P<ny>20\d{2})"
    r"|(?P<wd>\d{1,2}) (?P<wm>" + _MONTH_WORD + r") (?P<wy>20\d{2})"
    r"|(?P<vm>" + _MONTH_WORD + r") (?P<vd>\d{1,2}),? (?P<vy>20\d{2}))\b"
)


def compare_day(query):
    """Do not handle a single source request or guess a missing class date."""
    if not all(p.search(query) for p in (_CLASS, _LATEST_MAIL, _DEADLINE, _COMPARE)):
        return None
    days = {"today" if m[1].startswith("bugun") else "tomorrow" for m in _DAY.finditer(query)}
    return days.pop() if len(days) == 1 else "ask"


def is_class(title):
    q = _fold(title)
    return bool(_COURSE.search(q) and not _EXCLUDED.search(q))


def deadline_days(text):
    """Explicit labeled dates only; dates in sent headers and quoted replies don't count."""
    results = set()
    for line in str(text or "")[:8000].splitlines()[:100]:
        line = line.strip()
        if line.startswith(">") or re.match(r"^(?:on .+ wrote:|-----original message-----)", line, flags=re.I):
            break
        for match in _DATE.finditer(_fold(line)):
            g = match.groupdict()
            try:
                month = g["im"] or g["nm"] or _MONTH[g["wm"] or g["vm"]]
                results.add(date(int(g["iy"] or g["ny"] or g["wy"] or g["vy"]),
                                 int(month), int(g["id"] or g["nd"] or g["wd"] or g["vd"])))
            except (ValueError, KeyError):
                continue
    return results
