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
from office.store import Store

SENSITIVE_BODY = "Yeni sonuç hazır, panele bak."
BRIEFING = "Pazartesi brifingi: bu haftanın teslimleri, repolar, takvim ve yaklaşan abonelik yenilemeleri."
PROACTIVE_TASK = "Proaktif kontrol: Kaan'a bugün bilmesi gerekeni söyle."
BODY_LIMIT = 120
LOOKBACK = timedelta(hours=24)
BEFORE_OUTPUT_REASON = "her çıktıdan önce sekreter çalıştırır"
log = logging.getLogger(__name__)
_warned: set[str] = set()  # a bad secretary.triggers value is logged once per process, not every minute


def _warn_once(where: Path, text: str) -> None:
    key = f"{where}|{text}"
    if key not in _warned:
        _warned.add(key)
        log.warning("%s (%s)", text, where)


def _secretary_triggers(office: dict, where: Path) -> list[str]:
    """The secretary's trigger texts. A single text is one trigger (never split into letters); a value that
    is not a list, or an item that is not text, is left out and logged once."""
    sec = office.get("secretary")
    if sec is None:
        return []
    if not isinstance(sec, dict):
        _warn_once(where, f"office.yaml secretary.triggers okunamadı: secretary bir sözlük değil ({type(sec).__name__})")
        return []
    raw = sec.get("triggers")
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    if not isinstance(raw, list):
        _warn_once(where, f"office.yaml secretary.triggers bir liste değil ({type(raw).__name__}), yok sayıldı")
        return []
    good = []
    for i, item in enumerate(raw):
        if isinstance(item, str):
            good.append(item)
        else:
            _warn_once(where, f"office.yaml secretary.triggers[{i}] metin değil ({type(item).__name__}: {item!r:.40}), atlandı")
    return good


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
    """Allowed values of one cron field; None means a bare `*` (unrestricted)."""
    if spec == "*":
        return None
    values: set[int] = set()
    for part in spec.split(","):
        if part.startswith("*/"):
            step = int(part[2:])
            if step <= 0:
                raise ValueError(spec)
            values.update(range(lo, hi + 1, step))
        else:
            values.add(int(part))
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


def cron_due(expr: str, now: datetime, last_run: datetime | None) -> bool:
    parts = expr.split()
    if len(parts) != 5:
        return False
    try:
        fields = [_field(p, lo, hi) for p, (lo, hi) in zip(parts, ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7)))]
    except ValueError:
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


def _announce(store: Store, notifier, agent: str, text: str, task_id: str, sensitive: bool) -> None:
    body = SENSITIVE_BODY if sensitive else _first_line(text)
    store.add_notification(agent, body, task_id)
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
    office = load_office(office_dir / "office.yaml")
    skipped: list[str] = []  # a folder breaking the name rule is left out and logged, the rest still runs
    specs = load_agents(office_dir / office.get("agents_dir", "agents"), skipped=skipped)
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
                    _announce(store, notifier, spec.name, out.text, task_id, spec.sensitive)
                runs.append(Run(spec.name, trigger.raw, task_id, news))
            except Exception as exc:  # one broken trigger must not stop the others
                fail(spec.name, exc)

    for raw in _secretary_triggers(office, office_dir):
        try:
            trigger = parse_trigger(raw, env)
            if trigger.kind != "cron" or not trigger.enabled:
                continue
            if not due("secretary", trigger):
                continue
            reply = secretary(BRIEFING, office_dir=office_dir, handoff=False)
            # fail closed, as mcp_server._has_sensitive: an agent unknown now (folder skipped or removed after
            # it ran) or not clearly sensitive: false counts as sensitive, its text stays in the panel
            hidden = any(o.agent not in specs or specs[o.agent].sensitive is not False
                         for o in getattr(reply, "outputs", None) or [])
            _announce(store, notifier, "secretary", reply.text, reply.task_id, hidden)
            runs.append(Run("secretary", trigger.raw, reply.task_id, True))
        except Exception as exc:
            fail("secretary", exc)
    return runs


class SchedulerThread(threading.Thread):
    def __init__(self, office_dir: Path, interval: float):
        super().__init__(daemon=True, name="office-scheduler")
        self.office_dir, self.interval = Path(office_dir), interval
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        office = load_office(self.office_dir / "office.yaml")
        store = Store(self.office_dir / office.get("db_path", "memory/office.db"))
        while not self._stop_event.is_set():
            try:
                tick(datetime.now(), office_dir=self.office_dir, store=store)
            except Exception as exc:
                text = f"zamanlayıcı hatası: {type(exc).__name__}"
                try:
                    store.add_notification("scheduler", text, "")
                except Exception:
                    pass
            self._stop_event.wait(self.interval)


def start(office_dir: Path, interval: float = 60) -> SchedulerThread:
    thread = SchedulerThread(office_dir, interval)
    thread.start()
    return thread
