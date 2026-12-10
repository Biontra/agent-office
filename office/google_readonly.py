"""Mac-only Google Workspace reads. No secrets, prompts, writes, or stored results."""
from collections import OrderedDict
from datetime import datetime, time, timedelta
from threading import Lock
from time import monotonic
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from .calendar_ics import TZ
from .class_mail_compare import compare_day, deadline_days, is_class

_MAIL = re.compile(r"\b(?:(?:en yeni|son|en son) e[- ]?posta\w*|gelen kutu\w*|gelen mail\w*|gelen e[- ]?posta\w*|son mail\w*|son e[- ]?posta\w*|maillerim\w*|e[- ]?postalarim\w*)\b")
_READ = re.compile(r"\b(?:kimden|kim gonderdi|gonderen\w*|ozet\w*|liste\w*|goster\w*|ne var|ne gel\w*|getir\w*|ne|hangisi|nedir)\b")
_WRITE = re.compile(r"\b(?:sil\w*|gonder\w*|iptal\w*|arsivle\w*|yanitla\w*|ekle\w*|tasi\w*|degistir\w*|cevap yaz\w*|paylas\w*)\b")


_AGENDA_WORDS = frozenset("bu hafta haftaki haftanin haftalik bugun yarin ne neler var nasil takvimde takvimimde takvimim programim programda isim islerim hangi yapacagim".split())
_CAL_NO_DATE = re.compile(r"(?:takvimde|takvimim(?:de)?|ajandam(?:da)?|programim(?:da)?) (?:ne(?:ler)? var|ne|nasil)")
_WEEK_PLAN = re.compile(r"(?:bu hafta(?:ki)?|haftalik|bu haftanin) (?:planim|programim|ajandam|takvimim) (?:ne(?:ler var)?|nasil(?: gorunuyor)?)")
_BUSY_WEEK = re.compile(r"bu hafta(?:ki)? (?:hangi gunler? (?:doluyum|mesgulum)|hangi gun(?:ler)? (?:islerim|etkinliklerim) var)")
_LATEST = re.compile(r"\b(?:son|en son|en yeni|sonuncu)\b")
_PLURAL_MAIL = re.compile(r"\b(?:mail(?:ler|leri)|e[- ]?posta(?:lar|lari))\w*\b")
_REPOS = re.compile(r"(?:kod |git |yerel )?(?:repo(?:lar(?:im|i)?)?|depolarim) (?:ne(?:ler)?|hangileri|listele|goster|var mi)")
_REPO_INVENTORY = re.compile(
    r"(?:(?:su |bu )?(?:mac[ '’]?te|bilgisayarda) )?(?:hangi )?(?:yerel )?(?:git )?"
    r"(?:repolar(?:im|i)?|depolar(?:im|ini)?) (?:bagli|listele|goster|hangileri|neler var)"
)
_LATEST_COMMIT = re.compile(r"\b(?:en )?son (?:git )?commit\w*\b")
_COMMIT_FILES = re.compile(r"\b(?:dosya\w*|degisenler)\b")
_GIT_WRITE = re.compile(r"\b(?:pushla\w*|push yap|commit at\w*|merge et\w*|rebase et\w*|reset at\w*)\b")
_NOTE_SOURCE = re.compile(r"\b(?:notlar\w*|ders notu\w*|notumda)\b")
_NOTE_PAGE = re.compile(r"\b(?:sayfayi bul|sayfasini bul|sayfa\w* nerede|nerede geciyor)\b")
_MATH_STEMS = ("limit", "turev", "tanim", "integral", "sureklilik", "zincir", "kural")
_DAY_PART = re.compile(
    r"(?:peki )?(ogleden sonra|sabah|aksam)(?: (?:ne(?:ler)? var|peki|nasil|bos muyum))?"
)
_WEEK_SOURCE = re.compile(r"\b(?:nexa|fellowship|hafta\s+\d{1,2})\b")
_WEEK_INFO = re.compile(r"\b(?:teslim\w*|sunum\w*|sahne\w*)\b")
_WEEK_QUESTION = re.compile(r"\b(?:ne zaman|hangi\s+(?:tarih\w*|gun\w*)|saat\w*|ayni gun|kac gun|ne)\b")
_PAGE_ID = r"sayfa (?:no(?:su|sunu)?|numara(?:si|sini)?)"
_PAGE = re.compile(r"\b(?:hangi sayfa(?:da)?|sayfa(?:si)? kac|kacinci sayfada|sayfasini bul|" + _PAGE_ID + r")\b")
_PAGE_FORMAT = re.compile(
    r"(?:[ ,]+(?:nerede|nerde|geciyor|geciyo|gecer)(?: mu)?)?\s*"
    r"(?:[, ]+(?:sadece|yalnizca))?\s+"
    r"(?:" + _PAGE_ID + r")(?: ve dosya adi)?(?: yeter| yaz| soyle| goster| kac)?$"
)
_TOPIC_WORDS = frozenset("hangi sayfa sayfada sayfasi kac kacinci sayfasini bul bana mat matematik matematikte fizik fizikte notlarda notlarimda notlarmda notumda notta ders dersin konu konusu geciyor var bir bu".split())
_TOMORROW = re.compile(r"yarin (?:ne var|takvimde ne var|programim ne|ne isim var)")


_READ_SPELLINGS = {
    "sadce": "sadece", "epsta": "eposta", "epstayi": "epostayi",
    "sunm": "sunum", "teslm": "teslim", "teslmden": "teslimden", "zamn": "zaman",
    "kaytli": "kayitli", "pcde": "bilgisayarda",
}
_DAY_CLAUSE = re.compile(
    r"[,;.!? ]+(?:sadece |yalnizca )?(ogleden sonra|sabah|aksam)(?:si|sini|yi|yu|i|u)?"
    r"(?: (?:yaz|say|soyle|goster|ne var))?$"
)
_DAY_WINDOW = r"ogleden sonra(?:si|yi|sini)?|sabah(?:i)?|aksam(?:i)?"
_IGNORED_DAY_WINDOW = re.compile(r"[ ,;]+(" + _DAY_WINDOW + r") (?:bosver|bos ver|sayma|yazma|gosterme)$")
_DAY_WINDOW_CLAUSE = re.compile(
    r"\b(?:(?:sadece|yalnizca) )?(" + _DAY_WINDOW + r")\b"
)
_CAL_READ_COLLOQUIAL = {"yarna": "yarin", "yrn": "yarin", "takvmde": "takvimde"}
_REPO_LIST = re.compile(
    r"(?:(?:bu |su )?(?:bilgisayarda|mac'te) )?(?:kayitli |bagli )?(?:yerel )?git "
    r"(?:depolari(?:ni)?|repolari(?:ni)?) (?:say|listele)(?:[, ]+(?:klasor |dosya )?"
    r"(?:adreslerini|yollarini) (?:dokme|yazma|gosterme))?"
)


def _read_spelling(query):
    # Fix only a limited vocabulary of read-only nouns and modifiers.
    return re.sub(r"\b[a-z]+\b", lambda m: _READ_SPELLINGS.get(m[0], m[0]), query)


def _agenda_selection(query):
    # Normalize split relative dates before applying the same read-only rules and filters.
    query = re.sub(r"\bbu gun\b", "bugun", query)
    query = re.sub(r"^(?:(?:bi|bir) bak|lutfen|bi baksana)[ ,]+", "", query)
    part = _DAY_CLAUSE.search(query)
    if part and (period := _agenda_period(query[:part.start()].strip(" ,;.!?"))):
        return period, part[1]
    period = _agenda_period(query)
    if period:
        return period, None

    # Parse time-of-day independently from the question so the window can move
    # around. Require the remainder to be an agenda question, not another task.
    q = " ".join(_CAL_READ_COLLOQUIAL.get(w, w) for w in query.split())
    q = re.sub(r"\bogleden sora\b", "ogleden sonra", q)
    ignored = _IGNORED_DAY_WINDOW.search(q)
    if ignored:
        q = q[:ignored.start()]
    parts = list(_DAY_WINDOW_CLAUSE.finditer(q))
    if len(parts) != 1:
        return None, None
    window = parts[0]
    def canonical(part):
        return next((w for w in ("ogleden sonra", "sabah", "aksam") if part.startswith(w)), None)
    day_part = canonical(window[1])
    if ignored and canonical(ignored[1]) == day_part:
        return None, None
    stem = (q[:window.start()] + q[window.end():]).strip(" ,;.!?")
    stem = " ".join(stem.split())
    stem = re.sub(r"\bne (?:cikiyo|cikiyor|gozukuyo|gorunuyor)$", "ne var", stem)
    if period := _agenda_period(stem):
        return period, day_part
    return None, None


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
        if _WEEK_REQUEST.fullmatch(text) or _BUSY_WEEK.fullmatch(text) or _WEEK_PLAN.fullmatch(text):
            return "week"
        if _DAY_REQUEST.fullmatch(text) or _CAL_NO_DATE.fullmatch(text):
            return "today"
        noun = r"(?:takvimde|takvimim|ajandam(?:da)?|programim)"
        ask = r"(?:ne(?: var)?|nasil)"
        reordered = re.fullmatch(noun + r" (bugun|yarin) " + ask, text)
        lookup = re.fullmatch(r"(bugun|yarin) (?:takvime|takvimime|ajandama|programima) "
                              r"(?:bak|baksana|bakabilir misin)(?: " + ask + r")?", text)
        if match := reordered or lookup:
            return "today" if match[1] == "bugun" else "tomorrow"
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
        candidates = {"takvimde" if w == "takvimimde" else w for w in _AGENDA_WORDS
                      if len(word) >= 2 and _one_edit(word, w)}
        if len(candidates) != 1:
            return None
        fixed.append(candidates.pop())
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
        self._agenda_tabs = OrderedDict()
        self._agenda_lock = Lock()

    def clear_chat(self, key):
        if key:
            with self._agenda_lock:
                self._agenda_tabs.pop(key, None)

    def respond_chat(self, key, sentence):
        from .daily_chat import _fold, istanbul_today

        if not key:
            return self.respond(sentence)
        q = _read_spelling(_fold(sentence))
        period, _ = _agenda_selection(q)
        part = _DAY_PART.fullmatch(q)
        with self._agenda_lock:
            previous = self._agenda_tabs.pop(key, None)
            if period:
                anchor = istanbul_today()
                first = anchor + timedelta(days=int(period == "tomorrow"))
                self._agenda_tabs[key] = (monotonic(), period, first)
            elif part and previous and monotonic() - previous[0] < 900:
                self._agenda_tabs[key] = previous
            while len(self._agenda_tabs) > 128:
                self._agenda_tabs.popitem(last=False)
        if period:
            return self.respond(sentence)
        if part and previous and monotonic() - previous[0] < 900:
            if previous[1] == "week":
                return "Bu haftanın hangi günü için bakayım?"
            return self.respond(sentence, calendar_day=previous[2], day_part=part[1])
        return self.respond(sentence)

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

    def _class_and_deadline(self, day):
        start = datetime.combine(day, time.min, TZ)
        first = None
        try:
            data = self._json("calendar", "events", "primary", "--from", start.isoformat(),
                              "--to", (start + timedelta(days=1)).isoformat(), "--max", "100",
                              "--fields", "items(summary,start,status),nextPageToken")
            items = data.get("events", data.get("items"))
            if not isinstance(items, list):
                raise ValueError("event list missing")
            matches = []
            for row in items:
                stamp = row.get("start", {})
                title = _text(row.get("summary"), 140)
                if row.get("status") == "cancelled" or not stamp.get("dateTime") or not is_class(title):
                    continue
                when = _stamp(stamp)
                if when and when.date() == day:
                    matches.append((when, title))
            if data.get("nextPageToken"):
                agenda = "Takvim sonuçları eksik geldi; ilk dersi doğrulayamadım."
            elif matches:
                first, title = min(matches)
                agenda = f"Google Takvim · İlk ders: {title}, {first:%d.%m.%Y %H:%M}."
            else:
                agenda = f"Google Takvim · {day:%d.%m.%Y} için ders olarak tanıyabildiğim bir etkinlik yok."
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            agenda = "Google Takvim’e ulaşamadım; ilk dersi doğrulayamadım."

        due = None
        try:
            data = self._json("gmail", "messages", "search", "in:inbox", "--max", "1")
            rows = data.get("messages")
            if not isinstance(rows, list):
                raise ValueError("message list missing")
            if not rows:
                mail = "Gmail · Gelen kutusunda e-posta yok."
            else:
                dates = deadline_days(rows[0].get("subject"))
                label = "konusunda"
                message_id = rows[0].get("id")
                if not dates and isinstance(message_id, str) and re.fullmatch(r"[a-zA-Z0-9]{5,80}", message_id):
                    message = self._json("gmail", "get", message_id, "--format", "full")
                    body = message.get("body")
                    if isinstance(body, str):
                        dates = deadline_days(body)
                        label = "metninde"
                if len(dates) == 1:
                    due = dates.pop()
                    mail = f"Gmail · Son e-postanın {label} yazan teslim tarihi: {due:%d.%m.%Y}."
                elif dates:
                    mail = f"Gmail · Son e-postanın {label} birden fazla teslim tarihi var; birini seçmedim."
                else:
                    mail = f"Gmail · Son e-postanın {label} doğrulanabilir bir teslim tarihi bulamadım."
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            mail = "Gmail’den son e-postanın teslim bilgisini okuyamadım."
        if first is None or due is None:
            return f"{agenda}\n{mail}\nTarihleri karşılaştıramadım."
        delta = (due - first.date()).days
        difference = (f"Teslim tarihi dersten {abs(delta)} gün {'sonra' if delta > 0 else 'önce'}."
                      if delta else "Ders ve teslim aynı gün; saat sırasını doğrulamadım.")
        return f"{agenda}\n{mail}\n{difference}"

    def respond(self, sentence, *, calendar_day=None, day_part=None):
        from .daily_chat import _fold, istanbul_today

        query = _read_spelling(_fold(sentence))
        if _WRITE.search(re.sub(r"\b(?:kim gonderdi|gonderen\w*)\b", "", query)):
            return None
        compound = compare_day(query)
        if compound == "ask":
            return "İlk ders için hangi güne bakayım?"
        if compound:
            return self._class_and_deadline(istanbul_today() + timedelta(days=int(compound == "tomorrow")))
        period, explicit_part = _agenda_selection(query)
        if period or calendar_day is not None:
            day_part = day_part or explicit_part
            week = period == "week"
            first = istanbul_today()
            first = first - timedelta(days=first.weekday()) if week else first + timedelta(days=int(period == "tomorrow"))
            start = datetime.combine(calendar_day or first, time.min, TZ)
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
                    if day_part:
                        day_start = datetime.combine(when.date(), time.min, TZ) if week else start
                        lo, hi = {"sabah": (0, 12), "ogleden sonra": (12, 18), "aksam": (18, 24)}[day_part]
                        if when >= day_start + timedelta(hours=hi) or (end or when) < day_start + timedelta(hours=lo):
                            continue
                        if end and end == day_start + timedelta(hours=lo) and when < end:
                            continue
                    period = "tüm gün" if row["start"].get("date") else (
                        when.strftime("%H:%M") + (f"–{end:%H:%M}" if end and end > when else ""))
                    items.append((when, f"• {when:%d.%m} {period} {_text(row.get('summary') or 'Başlıksız etkinlik', 140)}"))
                title = f"Google Takvim · {start:%d.%m}–{stop - timedelta(days=1):%d.%m}"
                if day_part:
                    title = (title if week else f"Google Takvim · {start:%d.%m}") + ", " + {
                        "sabah": "sabah", "ogleden sonra": "öğleden sonra", "aksam": "akşam"}[day_part]
                empty = ("İlk 24 etkinlik arasında eşleşme yok." if data.get("nextPageToken")
                         else "Bu saatlerde ana takviminde etkinlik yok." if day_part
                         else "Bu tarihlerde ana takviminde etkinlik yok.")
                lines = [s for _, s in sorted(items)] or [empty]
                if data.get("nextPageToken"):
                    lines.append("Daha fazla etkinlik var; ilk 24’ü gösterdim.")
                return "\n".join((title, *lines))
            except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                return "Google Takvim’e ulaşamadım. Boş olduğunu varsaymadım."
        if _MAIL.search(query) and _READ.search(query):
            try:
                one = bool(_LATEST.search(query) and not _PLURAL_MAIL.search(query)
                           and not re.search(r"\b(?:[2-9]|[1-9][0-9]+)\b", query))
                data = self._json("gmail", "messages", "search", "in:inbox", "--max", "1" if one else "5")
                rows = data.get("messages")
                if not isinstance(rows, list):
                    raise ValueError("message list missing")
                lines = [f"• {_text(row.get('subject') or 'Konusuz e-posta', 130)} | {_text(row.get('from'), 110)}"
                         for row in rows]
                title = "Gmail · son e-posta" if one else "Gmail · son gelenler"
                return "\n".join((title + " (konu ve gönderen)",
                                  *(lines[:1] if one and lines else lines or ["Gelen kutunda e-posta yok."])))
            except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                return "Gmail’e ulaşamadım. Gelen kutunun boş olduğunu varsaymadım."
        if _WEEK_SOURCE.search(query) and _WEEK_INFO.search(query) and _WEEK_QUESTION.search(query):
            return self._week_sheet(query)
        repo_query = re.sub(r"[,; ]+(?:alakasiz |ilgisiz |baska )?(?:klasorleri|klasor adreslerini) (?:sayma|gosterme|dokme)$", "", query)
        if _REPOS.fullmatch(repo_query) or _REPO_INVENTORY.fullmatch(repo_query) or _REPO_LIST.fullmatch(repo_query):
            return self._repos()
        if _LATEST_COMMIT.search(query) and _COMMIT_FILES.search(query) and not _GIT_WRITE.search(query):
            return self._commit_files(query)
        if _PAGE.search(query) or (_NOTE_SOURCE.search(query) and _NOTE_PAGE.search(query)):
            return self._course_pages(query)
        return None

    @staticmethod
    def _week_sheet(query):
        from .agent_runner import load_tools
        from .config import load_agents
        from .daily_chat import _fold, istanbul_today

        folder = os.getenv("OFFICE_LOCAL_READ_WEEK_DIR")
        if not folder:
            return "NEXA görev belgesi bağlı değil; teslim veya sunum tarihi uydurmayacağım."
        wanted = re.search(r"\b(?:(?:hafta|week)\s+(\d{1,2})|(\d{1,2})\.?(?:\s+(?:hafta|week)))\b", query)
        today = istanbul_today()
        try:
            root = Path(__file__).resolve().parent.parent
            worker = load_tools(load_agents(root / "agents")["week-tracker"])
            sources = worker.find_task_files(Path(folder).expanduser())
            if wanted:
                sources = [p for p in sources if worker._week_number(p) == int(wanted[1] or wanted[2])]
            if not sources:
                return "İstenen haftaya ait görev belgesini bağlı klasörde bulamadım."
            dates = worker.extract_deadlines(worker.read_task_file(sources[0]), today.year)
        except Exception:
            return "Bağlı görev belgesini okuyamadım; tarihleri doğrulayamıyorum."
        targets = set()
        if "teslim" in query:
            targets.add("ara teslim" if "ara teslim" in query else "teslim")
        if "sunum" in query or "sahne" in query:
            targets.add("sunum")
        matches = {}
        for row in dates:
            label = _fold(row["label"])
            if label in targets and (label not in matches or (not matches[label]["time"] and row["time"])):
                matches[label] = row
        if not matches:
            return "Bağlı görev belgesinde istenen tarihleri doğrulayamadım."
        lines = ["NEXA görev belgesi:"]
        for label in ("ara teslim", "teslim", "sunum"):
            if label not in targets:
                continue
            row = matches.get(label)
            stamp = (datetime.fromisoformat(row["date"]).strftime("%d.%m") +
                     (f" saat {row['time']}" if row["time"] else "; saat belirtilmemiş")) if row else "belgede doğrulanamadı"
            lines.append(f"• {label.capitalize()}: {stamp}")
        if re.search(r"\bkac gun\s+sonra\b", query) and {"teslim", "sunum"} <= matches.keys():
            gap = (datetime.fromisoformat(matches["sunum"]["date"]) -
                   datetime.fromisoformat(matches["teslim"]["date"])).days
            lines.append(f"Sunum teslimden {abs(gap)} gün " + ("sonra." if gap > 0 else "önce." if gap < 0 else "farkla, aynı gün."))
        if "ayni gun" in query and {"teslim", "sunum"} <= matches.keys():
            lines.append("İkisi aynı gün." if matches["teslim"]["date"] == matches["sunum"]["date"]
                         else "Teslim ve sunum farklı günlerde.")
        return "\n".join(lines)

    @staticmethod
    def _commit_files(query):
        from .daily_chat import _fold

        def alias(text):
            return re.sub(r"[^a-z0-9]+", " ", _fold(text)).strip()

        clean = " " + alias(query) + " "
        configured = os.getenv("OFFICE_LOCAL_READ_REPOS", "")
        folders = []
        for value in configured.split(","):
            if not value.strip():
                continue
            folder = Path(value.strip()).expanduser().absolute()
            stem = alias(folder.name)
            if stem and (" " + stem + " " in clean or " " + stem.replace(" ", "") + " " in clean):
                folders.append(folder)
        folders = list(dict.fromkeys(folders))
        if not folders:
            return "Hangi bağlı repoya bakayım? Bu istekte bağlı bir repo adı bulamadım."
        if len(folders) != 1:
            return "Birden fazla bağlı repo eşleşti. Son commit için hangisine bakayım?"
        folder = folders[0]
        try:
            def git(*args):
                return subprocess.run(["git", "--no-pager", "-C", str(folder), *args],
                                      check=True, capture_output=True, text=True,
                                      errors="replace", timeout=5).stdout

            actual = Path(git("rev-parse", "--show-toplevel").strip()).resolve()
            if actual != folder.resolve():
                raise ValueError("not root")
            revision, subject = git("show", "-s", "--format=%H%x00%s", "HEAD", "--").strip().split("\0", 1)
            if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
                raise ValueError("unexpected revision")
            raw = git("diff-tree", "--root", "--no-commit-id", "--name-only", "-z",
                      "--no-ext-diff", "-r", "--first-parent", "-m", revision, "--")
            files = list(dict.fromkeys(name for name in raw.split("\0") if name))
        except (OSError, ValueError, subprocess.SubprocessError):
            return "Bağlı repodaki son commit’i doğrulayamadım; dosya adı uydurmadım."
        lines = [f"{folder.name} · Yerel son commit ({revision[:7]})",
                 f"Commit mesajı: {_text(subject or 'belirtilmemiş', 180)}"]
        lines.extend(f"• {_text(name, 200)}" for name in files[:15])
        if len(files) > 15:
            lines.append(f"… {len(files) - 15} dosya daha.")
        if not files:
            lines.append("Dosya değişikliği yok.")
        return "\n".join(lines)

    @staticmethod
    def _math_pages(folder, query):
        """Use explicit concept matches close together, not a guessed page or full text disclosure."""
        from .daily_chat import _fold
        from .pdf_index import _pages

        words = re.findall(r"[a-z]+", query)
        terms = {term for term in _MATH_STEMS if any(w.startswith(term) for w in words)}
        if len(terms) < 2:
            return []
        checks = [re.compile(r"\b" + term + r"[a-z]*\b") for term in sorted(terms)]
        scoped = folder / "Mat 1"

        def entries(path):
            if not path.is_dir() or path.is_symlink():
                return []
            return [p for p in path.iterdir() if p.is_file() and not p.is_symlink()
                    and p.suffix.lower() in {".pdf", ".txt"} and p.stat().st_size <= 15 * 1024**2]

        def name_score(path):
            folded = _fold(path.stem)
            return sum(bool(rule.search(folded)) for rule in checks)

        try:
            roots = entries(folder)
            within = entries(scoped) + entries(scoped / "Notlarım")
            # Sample only relevant filenames in the course; prefer original, paginated PDFs.
            candidates = [p for p in within if name_score(p)] + roots
            candidates = sorted(candidates, key=lambda p: (-name_score(p), p.suffix.lower() != ".pdf", str(p)))[:18]
        except OSError:
            return []
        found = []
        preferred_score = 0
        for path in candidates:
            score = name_score(path)
            if preferred_score >= 2 and score < preferred_score:
                break
            try:
                for index, text in enumerate(_pages(path), 1):
                    page = _fold(text)
                    # A short span containing all requested concepts is more useful than isolated mentions.
                    widths = []
                    for start in (m.start() for rule in checks for m in rule.finditer(page)):
                        matches = [rule.search(page, start, start + 100) for rule in checks]
                        if all(matches):
                            widths.append(max(m.end() for m in matches if m) - start)
                    if widths:
                        label = str(path.relative_to(folder))
                        found.append((-score, min(widths), label, index))
                        preferred_score = max(preferred_score, score)
            except Exception:
                continue
        ranked = sorted(found)
        if ranked and ranked[0][0] <= -2:
            # Prefer named topic notes over pages that only mention the subject in passing.
            ranked = [hit for hit in ranked if hit[0] == ranked[0][0]]
        return [f"• {label}, s. {index}" for _, _, label, index in ranked[:4]]

    @staticmethod
    def _repos():
        configured = os.getenv("OFFICE_LOCAL_READ_REPOS", "")
        if not configured.strip():
            return "Yerel repo listesi bağlı değil. Örnek depo göstermiyorum."
        names = []
        missing = 0
        for item in configured.split(","):
            if not item.strip():
                continue
            try:
                folder = Path(item.strip()).expanduser().resolve()
                result = subprocess.run(
                    ["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
                    capture_output=True, text=True, check=True, timeout=3,
                )
                if Path(result.stdout.strip()).resolve() != folder:
                    raise ValueError("not repository root")
                if folder.name not in names:
                    names.append(folder.name)
            except (OSError, ValueError, subprocess.SubprocessError):
                missing += 1
        if not names:
            return "Yapılandırılmış yerel repoları doğrulayamadım."
        note = f" ({missing} kayıt doğrulanamadı.)" if missing else ""
        return "Bu Mac’te Agent Office’e bağlı repolar: " + ", ".join(names) + "." + note

    @staticmethod
    def _course_pages(query):
        from .daily_chat import _fold
        from .pdf_index import _pages

        configured = os.getenv("OFFICE_LOCAL_READ_COURSE_DIR", "")
        if not configured:
            return "Gerçek ders notu klasörü bağlı değil; sayfayı doğrulayamıyorum."
        original_query = query
        # A source check plus an output-format clause should search the topic, not the output instructions.
        query = re.split(r"\b(?:geciyor|geciyo|var) mu\b", query, maxsplit=1)[0]
        query = _PAGE_FORMAT.sub("", query).strip()
        words = [w for w in re.findall(r"[a-z0-9]+", query) if len(w) >= 2 and w not in _TOPIC_WORDS]
        if not words:
            return "Hangi konuyu ders notlarında arayayım?"
        folder = Path(configured).expanduser()
        try:
            files = sorted(x for x in folder.iterdir()
                           if x.is_file() and not x.is_symlink() and x.suffix.lower() in {".pdf", ".txt"})
        except OSError:
            return "Ders notu klasörünü okuyamadım; sayfayı doğrulayamıyorum."
        if _NOTE_SOURCE.search(original_query) and _NOTE_PAGE.search(original_query):
            if related := GoogleReadOnly._math_pages(folder, original_query):
                return "Ders notlarında eşleşen sayfalar:\n" + "\n".join(related)
        if not files:
            return "Bağlı ders notu klasöründe PDF veya metin notu bulamadım."
        phrase = re.compile(r"\b" + r"\s+".join(map(re.escape, words)) + r"\w*\b")
        found = []
        incomplete = len(files) > 32
        for path in files[:32]:
            try:
                if path.stat().st_size > 15 * 1024**2:
                    incomplete = True
                    continue
                for number, text in enumerate(_pages(path), 1):
                    if phrase.search(_fold(text)):
                        found.append(f"• {path.name}, s. {number}")
                        if len(found) == 5:
                            return "Ders notlarında ilk eşleşen sayfalar:\n" + "\n".join(found)
            except Exception:  # broken, unreadable, or encrypted document
                incomplete = True
        if found:
            return "Ders notlarında eşleşen sayfalar:\n" + "\n".join(found)
        suffix = " Bazı dosyaları tarayamadım." if incomplete else ""
        return "Bağlı ders notlarında bu ifadeyi bulamadım; sayfa uydurmayacağım." + suffix
