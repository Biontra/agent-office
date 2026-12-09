"""Scheduler: cron, new-file, calendar and quota triggers; desktop notifications; Monday briefing.

One `tick` evaluates every trigger in order (never in parallel: heavy jobs run one at a time).
"""

import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from office.agent_runner import load_tools, run_agent
from office.calendar_ics import Event, calendar_path, read_events
from office.config import load_agents, load_office
from office.notify import notify
from office.secretary import handle
from office.sorular import azami_of, blok, duz_soru_uyar, son_kapi
from office.store import Store

SENSITIVE_BODY = "Yeni sonuç hazır."
BRIEFING = "Pazartesi brifingi: bu haftanın teslimleri, repolar, takvim ve yaklaşan abonelik yenilemeleri."
PROACTIVE_TASK = "Proaktif kontrol: kullanıcıya bugün bilmesi gerekeni söyle."
BODY_LIMIT = 120
LOOKBACK = timedelta(hours=24)
BEFORE_OUTPUT_REASON = "her çıktıdan önce sekreter çalıştırır"
log = logging.getLogger(__name__)
_warned: set[str] = set()  # a bad setting is logged once while it stays bad, not every minute
DEFAULT_DB = "memory/office.db"
BROKEN_SPELL = "zamanlayıcı: office.yaml bir süre okunamadı, zamanlayıcı o sürede çalışmadı."


# Panelde örtüsüz gösterilen sistem satırları: kaynak sabit, metin yalnız zamanlayıcının kendi kalıbı.
# Brifing ("secretary" + ajan sonucu) ve ajan satırları buraya girmez (_announce kalıba benzeyeni detail'e alır); kalıba uymayan her metin örtülü kalır.
_EXC_NAME = r"zamanlayıcı hatası: [A-Za-z_][A-Za-z0-9_]*"
SYSTEM_NOTICES = {
    "scheduler": re.compile(rf"{_EXC_NAME}|zamanlayıcı hatası: office\.yaml ayar bozuk, [^\n]*|{re.escape(BROKEN_SPELL)}"),
    "secretary": re.compile(_EXC_NAME),  # yalnız fail("secretary", exc): istisna sınıf adı, içerik yok
}


def is_system_notice(agent, text) -> bool:
    """Satır zamanlayıcının kendi uyarısı mı (ajan sonucu taşıyamaz). detail ve ajan çakışması panelde bakılır."""
    pattern = SYSTEM_NOTICES.get(agent)
    return pattern is not None and isinstance(text, str) and pattern.fullmatch(text) is not None


_STEP = "\x00"  # marks a delivery step of a warning key inside _warned


def _warn_once(where, text: str, current: set[str] | None = None, panel=None, phone=None) -> bool:
    """Log `text` once; True when it was logged now. `current` collects this tick's warnings so the ones that
    no longer happen can be forgotten (`_forget_fixed`). `panel` (store row) and `phone` (notifier) run once
    each: a failed step is retried next tick, a step that already succeeded is never repeated (no duplicate
    panel rows), and each step's failure is logged once while it keeps failing. The steps are independent:
    a failing panel (office.db not writable) does not hold back the phone, and vice versa."""
    key = f"{where}|{text}"
    if current is not None:
        current.add(key)
    if key in _warned:
        return False
    logged_now = key + _STEP + "log" not in _warned
    if logged_now:
        log.warning("%s (%s)", text, where)
        _warned.add(key + _STEP + "log")
    all_done = True
    for name, step in (("panel", panel), ("phone", phone)):
        done = key + _STEP + name
        if step is None or done in _warned:
            continue
        try:
            step()
        except Exception as exc:
            failed = f"{done}{_STEP}{type(exc).__name__}"
            if failed not in _warned:
                _warned.add(failed)
                log.error("uyarı teslim edilemedi (%s), sonraki turda yeniden denenecek: %s (%s)",
                          name, type(exc).__name__, where)
            all_done = False
            continue  # the other step is still tried this tick
        _warned.add(done)
    if all_done:
        _warned.add(key)
    return logged_now


def _forget_fixed(where, current: set[str]) -> None:
    """A setting that read clean this tick loses its warning (and its delivery steps): if it breaks again,
    it is logged again."""
    prefix = f"{where}|"
    for key in [k for k in _warned if k.startswith(prefix) and k.split(_STEP)[0] not in current]:
        _warned.discard(key)


def _why(trigger: "Trigger") -> str:
    """The parse reason worth showing in a warning (a missing variable), else empty."""
    return f", {trigger.reason}" if not trigger.enabled and trigger.reason.endswith(" yok") else ""


def _secretary_triggers(office: dict, where: Path, current: set[str] | None = None) -> list[tuple[int, str]]:
    """The secretary's trigger texts with their list index. A single text is one trigger (never split into
    letters); a value that is not a list, or an item that is not text, is left out and logged once."""
    sec = office.get("secretary")
    if sec is None:
        return []
    if not isinstance(sec, dict):
        _warn_once(where, f"office.yaml secretary.triggers okunamadı: secretary bir sözlük değil ({type(sec).__name__})",
                   current)
        return []
    raw = sec.get("triggers")
    if raw is None:
        return []
    if isinstance(raw, str):
        return [(0, raw)]
    if not isinstance(raw, list):
        _warn_once(where, f"office.yaml secretary.triggers bir liste değil ({type(raw).__name__}), yok sayıldı", current)
        return []
    good = []
    for i, item in enumerate(raw):
        if isinstance(item, str):
            good.append((i, item))
        else:
            _warn_once(where, f"office.yaml secretary.triggers[{i}] metin değil ({type(item).__name__}: {item!r:.40}), atlandı",
                       current)
    return good


def _path_value(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


# office.yaml values the scheduler reads: key -> (is the value usable, what it should be); a missing key is fine
_OFFICE_VALUES = {
    "agents_dir": (_path_value, "boş olmayan metin"),
    "db_path": (_path_value, "boş olmayan metin"),
    "quota": (lambda v: v is None or isinstance(v, dict), "sözlük"),
    "budget_usd_month": (lambda v: v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)), "sayı"),
}


def _office_problem(office_dir: Path) -> tuple[dict, str | None]:
    """office.yaml and what is wrong with it (None when usable): unreadable, not a mapping, or a value the
    scheduler reads has the wrong type."""
    try:
        office = load_office(Path(office_dir) / "office.yaml")
    except Exception as exc:  # unreadable or not YAML
        return {}, f"okunamadı ({type(exc).__name__})"
    if not isinstance(office, dict):
        return {}, f"bir sözlük değil ({type(office).__name__})"
    for key, (usable, want) in _OFFICE_VALUES.items():
        if key in office and not usable(office[key]):
            return {}, f"{key} {want} olmalı ({type(office[key]).__name__}: {office[key]!r:.40})"
    return office, None


_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


@dataclass
class Trigger:
    kind: str
    arg: str
    raw: str
    enabled: bool
    reason: str


@dataclass
class Run:
    agent: str
    trigger: str
    task_id: str
    notified: bool


def parse_trigger(raw: str, env=os.environ) -> Trigger:
    missing: list[str] = []
    parsed = _parse(raw, env, missing)
    if missing:
        return replace(parsed, enabled=False, reason=f"{missing[0]} yok")
    return parsed


def _parse(raw: str, env, missing: list[str]) -> Trigger:

    def expand(m: re.Match) -> str:
        value = env.get(m.group(1)) or m.group(2)  # unset or empty -> default
        if not value:
            missing.append(m.group(1))
            return ""
        return value

    text = _VAR.sub(expand, raw.strip())

    def bad(reason="anlaşılmadı", kind="?"):
        return Trigger(kind, "", raw, False, reason)

    if text.startswith("cron:"):
        expr = text[5:].strip()
        if len(expr.split()) != 5:
            return bad()
        return Trigger("cron", expr, raw, True, "")
    if not text.startswith("event:"):
        return bad()
    event = text[6:].strip()
    if event == "threshold":
        return Trigger("threshold", "", raw, True, "")
    if event == "before_output":
        return Trigger("before_output", "", raw, True, BEFORE_OUTPUT_REASON)
    if event.startswith("new_file:"):
        folder = event[len("new_file:"):].strip()
        return Trigger("new_file", folder, raw, True, "") if folder or missing else bad()
    if event.startswith("before_event:"):
        words, _, minutes = event[len("before_event:"):].rpartition(":")
        if not words.strip() or not minutes.strip().isdigit():
            return bad()
        return Trigger("before_event", f"{words.strip()}:{int(minutes)}", raw, True, "")
    return bad()


# --- cron ---
def _field(spec: str, lo: int, hi: int) -> set[int] | None:
    """Allowed values of one cron field; None means a bare `*` (unrestricted). Parts are `N`, `A-B`, `*/S`
    or `A-B/S`, every bound inside [lo, hi] and A <= B."""
    if spec == "*":
        return None
    values: set[int] = set()
    for part in spec.split(","):
        base, slash, step_text = part.partition("/")
        step = int(step_text) if slash else 1
        if step <= 0:
            raise ValueError(spec)
        if base == "*" and slash:
            first, last = lo, hi
        elif "-" in base:
            a, b = base.split("-")  # "1-2-3" -> ValueError
            first, last = int(a), int(b)
        elif not slash:
            first = last = int(base)
        else:  # "5/2": no range to step through
            raise ValueError(spec)
        if not (lo <= first <= last <= hi):
            raise ValueError(spec)
        values.update(range(first, last + 1, step))
    return values


def _matches(fields, when: datetime) -> bool:
    minute, hour, dom, month, dow = fields
    cron_dow = (when.weekday() + 1) % 7  # Monday=1 ... Sunday=0

    def ok(allowed, value):
        return allowed is None or value in allowed

    if not (ok(minute, when.minute) and ok(hour, when.hour) and ok(month, when.month)):
        return False
    dow_ok = dow is None or cron_dow in dow or (cron_dow == 0 and 7 in dow)
    dom_ok = ok(dom, when.day)
    if dom is not None and dow is not None:  # classic cron: either one matches
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def _cron_fields(expr: str) -> list | None:
    """The five parsed cron fields, or None when the expression cannot be read."""
    parts = expr.split()
    if len(parts) != 5:
        return None
    try:
        return [_field(p, lo, hi) for p, (lo, hi) in zip(parts, ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7)))]
    except ValueError:
        return None


def cron_due(expr: str, now: datetime, last_run: datetime | None) -> bool:
    fields = _cron_fields(expr)
    if fields is None:
        return False
    now = now.replace(second=0, microsecond=0)
    if last_run is None:
        return _matches(fields, now)
    start = max(last_run.replace(second=0, microsecond=0), now - LOOKBACK) + timedelta(minutes=1)
    when = start
    while when <= now:
        if _matches(fields, when):
            return True
        when += timedelta(minutes=1)
    return False


# --- file / calendar triggers ---
def new_files(trigger: Trigger, store: Store) -> list[Path]:
    folder = Path(trigger.arg)
    if not folder.is_dir():
        return []
    keys: dict[str, Path] = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if not path.is_file() or any(part.startswith(".") for part in rel.parts):
            continue
        keys[f"file:{folder}:{rel}:{int(path.stat().st_mtime)}"] = path
    if store.mark_seen(f"folder:{folder}"):  # first scan: everything already there is the baseline
        for key in keys:
            store.mark_seen(key)
        return []
    return [path for key, path in keys.items() if store.mark_seen(key)]


def _words_minutes(trigger: Trigger) -> tuple[list[str], int]:
    words, _, minutes = trigger.arg.rpartition(":")
    return [w.strip().lower() for w in words.split("|") if w.strip()], int(minutes)


def events_soon(trigger: Trigger, events: list[Event], now: datetime, store: Store | None = None) -> list[Event]:
    words, minutes = _words_minutes(trigger)
    horizon = now + timedelta(minutes=minutes)
    found = []
    for event in events:
        if not (now < event.start <= horizon) or not any(w in event.summary.lower() for w in words):
            continue
        if store is not None and not store.mark_seen(f"event:{event.uid}:{event.start.isoformat()}"):
            continue
        found.append(event)
    return found


# --- tick ---
def _lastrun(store: Store, agent: str, raw: str) -> datetime | None:
    return store.seen_at(f"lastrun:{agent}:{raw}")


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:BODY_LIMIT]
    return ""


def _has_news(spec, out) -> bool:
    tools = load_tools(spec)
    if tools is not None and hasattr(tools, "has_news"):
        return bool(tools.has_news(out.sources))
    return bool(out.text.strip())  # no has_news: any non-empty answer counts as news


def _announce(store: Store, notifier, agent: str, text: str, task_id: str, sensitive: bool,
              sorular=()) -> None:
    """Tek bildirim: metnin ilk satırı ve (varsa) son kapıdan geçen soruların "Sorular:" bölümü; soru düşmez.
    Hassas metin ve soruları bildirimde gösterilmez: bildirim yalnız soru sayısını söyler, sonuç ve soruları
    konuşma kaydına (conversations tablosu) yazılır."""
    sorular = list(sorular)
    ek = blok(sorular)
    detail = None
    if sensitive:
        try:  # kayıt hatası bildirimi düşürmez; hata görünür loga gider
            store.add_conversation(f"zamanlayıcı: {agent}", "zamanlayici", text, 0)
        except Exception:
            log.exception("hassas sonuç konuşma kaydına yazılamadı: %s (%d soru)", agent, len(sorular))
        body = SENSITIVE_BODY if not sorular else f"Yeni sonuç hazır, {len(sorular)} soru var."
        detail = text  # panel bunu örtülü gösterir; masaüstü bildirimi yalnız body'yi alır
    else:
        if ek and text.endswith(ek):
            text = text[:-len(ek)]
        body = "\n\n".join(p for p in (_first_line(text), ek) if p)
    if detail is None and is_system_notice(agent, body):
        detail = text  # ajan çıktısı sistem uyarısı kalıbına benzese de örtülü kalır; yalnız fail() satırı açıktır
    store.add_notification(agent, body, task_id, detail=detail)
    notifier(title=agent, body=body)


def _over_threshold(specs: dict, store: Store, office: dict) -> list[str]:
    tools = load_tools(specs["quota-watch"]) if "quota-watch" in specs else None
    if tools is None or not hasattr(tools, "over_threshold"):
        return []
    budget = office.get("budget_usd_month")
    budget = float(budget) if isinstance(budget, (int, float)) else 5.0
    return tools.over_threshold(store, office.get("quota") or {}, budget)


def _resolve(trigger: Trigger, office_dir: Path) -> Trigger:
    if trigger.kind == "new_file" and not Path(trigger.arg).is_absolute():
        return replace(trigger, arg=str(office_dir / trigger.arg))
    return trigger


def tick(now: datetime, *, office_dir: Path, store: Store, runner=run_agent, secretary=handle,
         notifier=notify, env=os.environ) -> list[Run]:
    office_dir = Path(office_dir)
    current: set[str] = set()  # warnings raised this tick; the rest are forgotten at the end
    office, problem = _office_problem(office_dir)
    if problem:  # nothing runs on a broken office.yaml; one notice while it stays broken
        text = f"zamanlayıcı hatası: office.yaml ayar bozuk, {problem}"

        _warn_once(office_dir, text, current, panel=lambda: store.add_notification("scheduler", text, ""),
                   phone=lambda: notifier(title="scheduler", body=text))
        _forget_fixed(office_dir, current)
        return []
    skipped: list[str] = []  # a folder breaking the name rule is left out and logged, the rest still runs
    agents_dir = office_dir / office.get("agents_dir", "agents")
    specs = load_agents(agents_dir, skipped=skipped)
    runs: list[Run] = []

    def fail(owner: str, exc: Exception) -> None:
        text = f"zamanlayıcı hatası: {type(exc).__name__}"
        store.add_notification(owner, text, "")
        notifier(title=owner, body=text)

    def due(owner: str, trigger: Trigger) -> bool:
        key = f"lastrun:{owner}:{trigger.raw}"
        if not cron_due(trigger.arg, now, store.seen_at(key)):
            return False
        store.touch_seen(key, now.isoformat(timespec="seconds"))  # also on failure: no retry storm
        return True

    base_ctx = {"previous": [], "year": date.today().year, "quota": office.get("quota") or {},
                "budget": office.get("budget_usd_month"), "office_dir": str(office_dir)}

    for spec in specs.values():
        for raw in spec.triggers:
            trigger = _resolve(parse_trigger(raw, env), office_dir)
            if trigger.kind == "cron" and _cron_fields(trigger.arg) is None:
                _warn_once(office_dir, f"{spec.name} tetiği geçersiz cron ({raw!r:.40}{_why(trigger)}), atlandı",
                           current)
                continue
            if trigger.kind == "?":
                _warn_once(office_dir, f"{spec.name} tetiği tanınmadı ({raw!r:.40}{_why(trigger)}), atlandı", current)
                continue
            if not trigger.enabled or trigger.kind in ("before_output", "?"):
                continue
            try:
                task, extra = PROACTIVE_TASK, {}
                if trigger.kind == "cron":
                    if not due(spec.name, trigger):
                        continue
                elif trigger.kind == "new_file":
                    files = new_files(trigger, store)
                    if not files:
                        continue
                    extra = {"new_files": [str(p) for p in files]}
                    task = "Yeni dosya geldi: " + ", ".join(p.name for p in files)
                elif trigger.kind == "before_event":
                    _, minutes = _words_minutes(trigger)
                    events = read_events(calendar_path(office_dir, env), now, now + timedelta(minutes=minutes))
                    soon = events_soon(trigger, events, now, store)
                    if not soon:
                        continue
                    task = "Yaklaşan etkinlik: " + "; ".join(f"{e.summary} {e.start:%H:%M}" for e in soon)
                elif trigger.kind == "threshold":
                    over = _over_threshold(specs, store, office)
                    if not over or not store.mark_seen(f"threshold:{now.date().isoformat()}:{'|'.join(over)}"):
                        continue
                    task = "Eşik aşıldı: " + "; ".join(over)
                else:
                    continue
                task_id = uuid.uuid4().hex[:12]
                context = {**base_ctx, "trigger": trigger.raw, **extra}
                out = runner(spec, task, context, store=store, task_id=task_id, env=env)
                news = _has_news(spec, out)
                if news:
                    # son kapı: metin uzmanın kendisi, yalnız SORU satırları "Sorular:" bölümüne girer;
                    # questions.max bu turun office.yaml'ından; model çağrılmaz
                    if spec.handoff_only:  # devir ajanı (physics-partner) kapı dışı: tek sorusu olduğu gibi gider
                        _announce(store, notifier, spec.name, out.text, task_id, spec.sensitive)
                    else:
                        duz_soru_uyar(spec.name, out.text)
                        toplam = son_kapi(out.text, [(spec.name, getattr(out, "sorular", []))], azami_of(office),
                                          metin_kaynagi=spec.name)
                        _announce(store, notifier, spec.name, toplam.metin, task_id, spec.sensitive, toplam.sorular)
                runs.append(Run(spec.name, trigger.raw, task_id, news))
            except Exception as exc:  # one broken trigger must not stop the others
                fail(spec.name, exc)

    for i, raw in _secretary_triggers(office, office_dir, current):
        try:
            trigger = parse_trigger(raw, env)
            if trigger.kind == "?" or (trigger.kind == "cron" and _cron_fields(trigger.arg) is None):
                _warn_once(office_dir, f"office.yaml secretary.triggers[{i}] tanınmadı ({raw!r:.40}{_why(trigger)}), atlandı", current)
                continue
            if trigger.kind != "cron" or not trigger.enabled:
                continue
            if not due("secretary", trigger):
                continue
            reply = secretary(BRIEFING, office_dir=office_dir, handoff=False, from_user=True)
            outputs = getattr(reply, "outputs", None) or []
            hidden = _briefing_hidden(outputs, specs, agents_dir, office_dir, current)
            _announce(store, notifier, "secretary", reply.text, reply.task_id, hidden,
                      getattr(reply, "questions", None) or [])
            runs.append(Run("secretary", trigger.raw, reply.task_id, True))
        except Exception as exc:
            fail("secretary", exc)
    _forget_fixed(office_dir, current)
    return runs


def _briefing_hidden(outputs, specs: dict, agents_dir: Path, where: Path | None = None,
                     current: set[str] | None = None) -> bool:
    """Fail closed, as mcp_server._has_sensitive: the briefing text is hidden when any agent behind it is
    unknown or not clearly sensitive: false, in the settings read at tick start OR re-read now (the secretary
    may have run for minutes and agent.yaml may have turned sensitive meanwhile). A failed re-read hides it."""
    if not outputs:
        return False
    scope = f"{where or agents_dir}#brifing"  # not forgotten by ticks without a briefing, only by a clean re-read
    try:
        fresh = load_agents(agents_dir, skipped=[])
    except Exception as exc:
        _warn_once(scope, f"brifing öncesi ajan ayarları yeniden okunamadı ({type(exc).__name__}), "
                   "brifing gizli gönderildi")
        return True
    _forget_fixed(scope, set())

    def unsafe(table: dict, agent: str) -> bool:
        return agent not in table or table[agent].sensitive is not False

    return any(unsafe(specs, o.agent) or unsafe(fresh, o.agent) for o in outputs)


class SchedulerThread(threading.Thread):
    def __init__(self, office_dir: Path, interval: float):
        super().__init__(daemon=True, name="office-scheduler")
        self.office_dir, self.interval = Path(office_dir), interval
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def _db_path(self) -> tuple[Path, bool]:
        """db_path from office.yaml and whether office.yaml is broken; the default db while it is broken
        (tick reports that itself, into that db)."""
        office, problem = _office_problem(self.office_dir)
        db = None if problem else office.get("db_path")
        return self.office_dir / (db if _path_value(db) else DEFAULT_DB), problem is not None

    def run(self) -> None:
        store, db = None, None
        broken_db = None  # the db the "ayar bozuk" notice went to, while office.yaml is broken
        last_error = None  # the catch-all logs one error once while it repeats
        last_noted = None  # ... and writes it to the panel once, retrying while the store cannot
        while not self._stop_event.is_set():
            try:
                path, broken = self._db_path()
                if store is None or path != db:  # also picks up the real db once a broken office.yaml is fixed
                    store, db = Store(path), path
                if broken:
                    broken_db = path
                elif broken_db is not None:
                    if path != broken_db:  # the panel reads this db and never saw the notice
                        store.add_notification("scheduler", BROKEN_SPELL, "")
                    broken_db = None
                tick(datetime.now(), office_dir=self.office_dir, store=store, runner=run_agent, secretary=handle,
                     notifier=notify)
                last_error = last_noted = None
            except Exception as exc:
                text = f"zamanlayıcı hatası: {type(exc).__name__}"
                if text != last_error:
                    log.error("%s (%s)", text, self.office_dir)
                    last_error = text
                if text != last_noted and store is not None:
                    try:
                        store.add_notification("scheduler", text, "")
                        last_noted = text
                    except Exception:
                        pass
            self._stop_event.wait(self.interval)


def start(office_dir: Path, interval: float = 60) -> SchedulerThread:
    thread = SchedulerThread(office_dir, interval)
    thread.start()
    return thread
