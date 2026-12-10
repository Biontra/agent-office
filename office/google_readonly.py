"""Mac-only Google Workspace reads. No secrets, prompts, writes, or stored results."""
from datetime import datetime, time, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from .calendar_ics import TZ

_MAIL = re.compile(r"\b(?:gelen kutu\w*|gelen mail\w*|gelen e[- ]?posta\w*|son mail\w*|son e[- ]?posta\w*|maillerim\w*)\b")
_READ = re.compile(r"\b(?:ozet\w*|liste\w*|goster\w*|ne var|ne gel\w*|getir\w*)\b")
_WRITE = re.compile(r"\b(?:sil\w*|gonder\w*|iptal\w*|arsivle\w*|yanitla\w*|ekle\w*|tasi\w*)\b")


_AGENDA_WORDS = frozenset("bu hafta haftaki haftanin haftalik bugun yarin ne neler var nasil takvimde takvimimde takvimim programim programda isim islerim hangi yapacagim".split())
_TOMORROW = re.compile(r"yarin (?:ne var|takvimde ne var|programim ne|ne isim var)")


def _one_edit(word, goal):
    """Bounded deletion/substitution/transposition, not open-ended fuzzy routing."""
    if abs(len(word) - len(goal)) > 1:
        return False
    if len(word) != len(goal):
        short, long = sorted((word, goal), key=len)
        return any(long[:i] + long[i+1:] == short for i in range(len(long)))
    delta = [i for i, pair in enumerate(zip(word, goal)) if pair[0] != pair[1]]
    return len(delta) == 1 or (len(delta) == 2 and delta[1] == delta[0] + 1
                              and word[delta[0]] == goal[delta[1]] and word[delta[1]] == goal[delta[0]])


def _agenda_period(query):
    from .daily_chat import _DAY_REQUEST, _WEEK_REQUEST

    # Fixed meaning rather than fixed utterance: a short agenda question and a time window.
    words = query.split()
    if not 2 <= len(words) <= 8 or not re.fullmatch(r"[a-z ]+", query):
        return None
    def exact(text):
        text = " ".join({"neler": "ne", "takvimimde": "takvimde", "programda": "takvimde"}.get(w, w) for w in text.split())
        if _WEEK_REQUEST.fullmatch(text):
            return "week"
        if _DAY_REQUEST.fullmatch(text):
            return "today"
        if _TOMORROW.fullmatch(text):
            return "tomorrow"
        if re.fullmatch(r"(bugun|yarin) (?:takvimim|programim) (?:ne|nasil)", text):
            return "today" if text.startswith("bugun") else "tomorrow"
        return None

    if period := exact(query):
        return period
    # Only recover unambiguous close spellings within the read-only agenda vocabulary.
    fixed = []
    for word in words:
        if word in _AGENDA_WORDS:
            fixed.append(word)
            continue
        candidates = [w for w in _AGENDA_WORDS if len(word) >= 2 and _one_edit(word, w)]
        if len(candidates) != 1:
            return None
        fixed.append(candidates[0])
    if not any(word.startswith(("takvim", "program")) for word in fixed):
        return None
    return exact(" ".join(fixed))


def _text(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _stamp(value):
    if not isinstance(value, dict):
        return None
    if value.get("dateTime"):
        return datetime.fromisoformat(value["dateTime"]).astimezone(TZ)
    if value.get("date"):
        return datetime.fromisoformat(value["date"]).replace(tzinfo=TZ)
    return None


class GoogleReadOnly:
    def __init__(self, account):
        self.account = account

    def _json(self, *args):
        command = shutil.which("gog")
        if not command and Path("/opt/homebrew/bin/gog").is_file():
            command = "/opt/homebrew/bin/gog"
        if not command:
            raise OSError("gog missing")
        env = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LOGNAME", "TMPDIR", "XDG_CONFIG_HOME") if k in os.environ}
        result = subprocess.run([command, "--client=agent-office-readonly", "--no-input", "--json",
                                 "--account", self.account, *args], env=env, check=True, capture_output=True,
                                timeout=18)
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict):
            raise ValueError("unexpected Google response")
        return payload

    def respond(self, sentence):
        from .daily_chat import _fold, istanbul_today

        query = _fold(sentence)
        if _WRITE.search(query):
            return None
        if period := _agenda_period(query):
            week = period == "week"
            first = istanbul_today()
            first = first - timedelta(days=first.weekday()) if week else first + timedelta(days=int(period == "tomorrow"))
            start = datetime.combine(first, time.min, TZ)
            stop = start + timedelta(days=7 if week else 1)
            try:
                data = self._json("calendar", "events", "primary", "--from", start.isoformat(),
                                  "--to", stop.isoformat(), "--max", "24",
                                  "--fields", "items(summary,start,end,status),nextPageToken")
                rows = data.get("events", data.get("items"))
                if not isinstance(rows, list):
                    raise ValueError("event list missing")
                items = []
                for row in rows:
                    if row.get("status") == "cancelled":
                        continue
                    when, end = _stamp(row.get("start")), _stamp(row.get("end"))
                    if when is None:
                        continue
                    period = "tüm gün" if row["start"].get("date") else (
                        when.strftime("%H:%M") + (f"–{end:%H:%M}" if end and end > when else ""))
                    items.append((when, f"• {when:%d.%m} {period} {_text(row.get('summary') or 'Başlıksız etkinlik', 140)}"))
                title = f"Google Takvim · {start:%d.%m}–{stop - timedelta(days=1):%d.%m}"
                lines = [s for _, s in sorted(items)] or ["Bu tarihlerde ana takviminde etkinlik yok."]
                if data.get("nextPageToken"):
                    lines.append("Daha fazla etkinlik var; ilk 24’ü gösterdim.")
                return "\n".join((title, *lines))
            except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                return "Google Takvim’e ulaşamadım. Boş olduğunu varsaymadım."
        if _MAIL.search(query) and _READ.search(query):
            try:
                data = self._json("gmail", "messages", "search", "in:inbox", "--max", "5")
                rows = data.get("messages")
                if not isinstance(rows, list):
                    raise ValueError("message list missing")
                lines = [f"• {_text(row.get('subject') or 'Konusuz e-posta', 130)} | {_text(row.get('from'), 110)}"
                         for row in rows]
                return "\n".join(("Gmail · son gelenler (konu ve gönderen)",
                                  *(lines or ["Gelen kutunda e-posta yok."])))
            except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                return "Gmail’e ulaşamadım. Gelen kutunun boş olduğunu varsaymadım."
        return None
