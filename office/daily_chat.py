"""Read-only quick answers and a small per-tab memory of verified dates."""
from collections import OrderedDict
from datetime import date, datetime, time, timedelta
import os
from pathlib import Path
import re
from threading import Lock
from time import monotonic
import unicodedata
from uuid import UUID, uuid4

from pypdf.errors import PdfReadError

from .agent_runner import AgentOutput, load_tools
from .calendar_ics import TZ, read_events
from .config import load_agents
from .mcp_client import McpUnavailable
from . import mcp_client
from .secretary import OfficeReply
from .study_plan import StudyPlan

_DAY_REQUEST = re.compile(r"(?:selam(?: kral)?[ ,]+)?bugun (?:ne var|takvimde ne var|programim ne)")
_WEEK_REQUEST = re.compile(
    r"(?:bu hafta(?:ki)? (?:ne(?:ler)? var|ne(?:ler)? yapacagim|(?:ne|hangi) is(?:im|lerim) var|"
    r"takvimde ne var|(?:programim|takvimim) (?:ne|nasil))|"
    r"(?:haftalik|bu haftanin) (?:programim|takvimim) (?:ne|nasil))"
)
_PRICE = re.compile(r"(claude|chatgpt)(?: abonelik ucreti| aboneligi)? kac (para|tl|usd|dolar)")
_COUNT = re.compile(r"(?:(?:peki|peki de) )?(?:(?:nexa )?(sunuma|teslime|sunumdan once|teslimden once) )?kac gun(?:um)? (?:var|kaldi)")
_DATE_LINE = re.compile(r"^(SUNUM|TESLİM): (\d{4}-\d{2}-\d{2})(?: \d{2}:\d{2})?(?: \(.*\))?$")
_TTL = 30 * 60
_LIMIT = 128


def istanbul_today():
    return datetime.now(TZ).date()


def _fold(text):
    text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return " ".join(text.replace("ı", "i").split()).rstrip(".!?")


def chat_key(value):
    if isinstance(value, str) and len(value) == 36:
        try:
            parsed = UUID(value)
        except ValueError:
            return None
        if parsed.version == 4:
            return str(parsed)
    return None


def _answer(text, agent=None):
    return OfficeReply(uuid4().hex[:12], text, [AgentOutput(agent, text)] if agent else [], [], "answer")


class DailyChat:
    def __init__(self, office_dir, agents_dir):
        self.office_dir = office_dir
        self.agents_dir = agents_dir
        self._dates = OrderedDict()
        self._study = StudyPlan()
        self._lock = Lock()

    def _tool(self, name):
        spec = load_agents(self.agents_dir, skipped=[]).get(name)
        return load_tools(spec) if spec is not None else None

    def respond(self, key, sentence):
        q = _fold(sentence) if len(sentence) < 140 else ""
        if plan := self._study.respond(key, q):
            self._forget(key)
            return _answer(plan, "planner")
        if _DAY_REQUEST.fullmatch(q):
            self._forget(key)
            return self._agenda()
        if _WEEK_REQUEST.fullmatch(q):
            self._forget(key)
            return self._agenda(weekly=True)
        if re.search(r"\b(?:gelen kutu|gelen mail|gelen e[- ]?posta|son mail|son e[- ]?posta)", q) and re.search(r"ozet|liste|goster|ne var", q):
            imap = all(os.environ.get(k) for k in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"))
            folder = os.environ.get("INBOX_DIR")
            if not imap and (not folder or not any(Path(folder).glob("*.eml"))):
                return _answer("Canlı e-posta hesabı bağlı değil ve yerel posta dosyası yok. Gelen kutunun boş olduğunu doğrulayamıyorum.", "inbox")
        if price := _PRICE.fullmatch(q):
            self._forget(key)
            return self._price(price[1], price[2])
        if count := _COUNT.fullmatch(q):
            return self._count(key, count[1])
        return None

    def _forget(self, key):
        with self._lock:
            self._dates.pop(key, None)

    def remember(self, key, reply):
        if not key:
            return
        rows = {}
        sample = False
        if reply.kind == "answer" and not reply.pending_approvals:
            for out in reply.outputs:
                if out.agent != "week-tracker" or out.errors:
                    continue
                sample |= bool(out.sources.get("veri_kaynagi"))
                for line in out.sources.get("tarihler", "").splitlines():
                    m = _DATE_LINE.fullmatch(line)
                    if m:
                        try:
                            rows.setdefault(m[1], set()).add(date.fromisoformat(m[2]))
                        except ValueError:
                            pass
        with self._lock:
            # Ordinary tasks start a new topic. Only keep known dates in the result of the current topic.
            self._dates.pop(key, None)
            if rows:
                self._dates[key] = (monotonic(), rows, sample)
                while len(self._dates) > _LIMIT:
                    self._dates.popitem(last=False)

    def _agenda(self, *, weekly=False):
        tool = self._tool("planner")
        if tool is None:
            return _answer("Takvim ajanı açık değil.")
        today = istanbul_today()
        first = today - timedelta(days=today.weekday()) if weekly else today
        start = datetime.combine(first, time.min)
        end = start + timedelta(days=7 if weekly else 1)
        label = f"Takvimde bu hafta ({start:%d.%m}–{end - timedelta(days=1):%d.%m})" if weekly else "Bugün takviminde"
        try:
            try:
                raw = mcp_client.call_tool(
                    "calendar", "list_events", {"start": start.isoformat(), "end": end.isoformat()}, timeout=6
                )
                events = tool._parse_events(raw)
                for event in events:
                    for name in ("start", "end"):
                        stamp = getattr(event, name)
                        if stamp.tzinfo is not None:
                            setattr(event, name, stamp.astimezone(TZ).replace(tzinfo=None))
            except (McpUnavailable, FileNotFoundError):
                path = Path(os.environ.get("CALENDAR_ICS") or self.office_dir / "memory/calendar.ics")
                if not path.is_file():
                    return _answer("Takvim kaynağı bağlı değil.", "planner")
                events = read_events(path, start, end)
            events = sorted((e for e in events if e.start < end and (e.start >= start or e.end > start)), key=lambda e: e.start)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return _answer("Bu haftanın takvimini okuyamadım." if weekly else "Bugünkü takvimi okuyamadım.", "planner")
        if not events:
            return _answer(f"{label} etkinlik yok." if weekly else "Bugün takvimde etkinlik yok.", "planner")
        def line(e):
            summary = " ".join(e.summary.split())[:110]
            period = "Tüm gün" if (e.start.time() == e.end.time() == time.min) else (
                f"{e.start:%H:%M}" if e.end <= e.start else f"{e.start:%H:%M}–{e.end:%H:%M}")
            day = f"{e.start:%d.%m} " if weekly else ""
            return f"• {day}{period} {summary}"
        limit = 24 if weekly else 5
        preview = [f"{label}:", *(line(e) for e in events[:limit])]
        if len(events) > limit:
            preview.append(f"• {len(events)-limit} etkinlik daha var.")
        return _answer("\n".join(preview), "planner")

    def _price(self, vendor, wanted):
        name = {"claude": "Claude", "chatgpt": "ChatGPT"}[vendor]
        tool = self._tool("subscriptions")
        if tool is None:
            return _answer("Abonelik ajanı açık değil.")
        path = os.getenv("STATEMENT_DIR")
        if not path:
            return _answer("Abonelik kaynağı bağlı değil; ödediğin tutarı doğrulayamadım.", "subscriptions")
        today = istanbul_today()
        try:
            txns = []
            for item in sorted(Path(path).iterdir()):
                if item.is_file() and item.suffix.lower() in (".csv", ".pdf"):
                    found, _ = tool.read_statement(item)
                    txns.extend(t for t in found if t.date <= today)
            matches = [s for s in tool.find_subscriptions(txns) if s.vendor.casefold() == vendor]
        except (OSError, TypeError, ValueError, RuntimeError, PdfReadError):
            return _answer("Ekstreyi okuyamadım; tutarı doğrulayamadım.", "subscriptions")
        if len(matches) != 1:
            return _answer(f"Ekstrede {name} için tek bir aylık ücret doğrulayamadım.", "subscriptions")
        sub = matches[0]
        amount = f"{sub.amount:.2f}".replace(".", ",")
        text = f"Kayıtlı {name} aboneliği aylık {amount} {sub.currency}."
        expected = {"tl": "TRY", "usd": "USD", "dolar": "USD"}.get(wanted)
        if expected and sub.currency != expected:
            text += f" {expected} karşılığını doğrulamadım."
        return _answer(text, "subscriptions")

    def _count(self, key, field):
        label = ("SUNUM" if field.startswith("sunum") else "TESLİM") if field else None
        today = istanbul_today()
        with self._lock:
            last = self._dates.get(key)
        if last and monotonic() - last[0] < _TTL:
            _, stored, sample = last
            if label is None and len(stored) == 1:
                label = next(iter(stored))
            if label in stored:
                dates = stored[label]
                if len(dates) == 1:
                    return self._days(label, next(iter(dates)), today, sample)
                return _answer("Aynı türde birden fazla tarih var. Hangisini kastediyorsun?")
        if label is None:
            return _answer("Sunuma mı, teslime mi?")
        tool = self._tool("week-tracker")
        if tool is None:
            return _answer("Hafta takipçisi açık değil.")
        source = tool._setting({}, "week_dir", "WEEK_PDF_DIR")
        if not source:
            return _answer("NEXA görev belgesi bağlı değil; gün sayısını doğrulayamadım.", "week-tracker")
        try:
            files = tool.find_task_files(Path(source).expanduser())
            rows = tool.extract_deadlines(tool.read_task_file(files[0]), year=today.year) if files else []
            dates = {date.fromisoformat(r["date"]) for r in rows if tool._upper_tr(r["label"]) == label}
        except (OSError, ValueError, RuntimeError, PdfReadError):
            dates = set()
        if len(dates) != 1:
            return _answer("NEXA görev belgesinde tek bir tarih doğrulayamadım.", "week-tracker")
        selected = next(iter(dates))
        # Only retain verified dates, never the raw document or the model's text.
        self.remember(key, OfficeReply("", "", [AgentOutput("week-tracker", "", sources={
            "tarihler": f"{label}: {selected.isoformat()}"})], [], "answer"))
        return self._days(label, selected, today, False)

    @staticmethod
    def _days(label, when, today, sample):
        days = (when - today).days
        title = "NEXA sunumu" if label == "SUNUM" else "NEXA teslimi"
        dative = "NEXA sunumuna" if label == "SUNUM" else "NEXA teslimine"
        text = f"{dative} {days} gün kaldı." if days > 0 else (
            f"{title} bugün." if days == 0 else f"{title} {-days} gün önceydi.")
        return _answer(("Örnek görev belgesine göre: " if sample else "") + text, "week-tracker")
