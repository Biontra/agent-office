"""usage: usage counters only (numbers, never message text) for the AI providers."""

import json
import re
from datetime import date, datetime, time, timezone
from pathlib import Path

from office.store import Store

DEFAULT_ROOTS = {"claude": Path("~/.claude/projects"), "codex": Path("~/.codex/sessions")}
NO_RECORD = {"durum": "kayıt yok"}


def _provider_calls(store: Store, prefix: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for trace in store.traces():
        if str(trace.get("ts") or "").startswith(prefix):
            provider = str(trace.get("model") or "").split("/", 1)[0] or "?"
            counts[provider] = counts.get(provider, 0) + 1
    return counts


def provider_calls_today(store: Store, today: date | None = None) -> dict[str, int]:
    """Calls per provider today; the provider is the trace model's part before the first '/'."""
    return _provider_calls(store, (today or date.today()).isoformat())


def provider_calls_month(store: Store, today: date | None = None) -> dict[str, int]:
    """Calls per provider in the month of `today`."""
    return _provider_calls(store, (today or date.today()).strftime("%Y-%m"))


BROKEN = object()  # a line of a usage log that is not a JSON object: the totals it held are unknown


def _lines(path: Path):
    """JSON objects of a usage log; a non-empty line that is not one yields BROKEN (never skipped silently)."""
    try:
        with path.open(errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    yield BROKEN
                    continue
                yield obj if isinstance(obj, dict) else BROKEN
    except OSError:
        yield BROKEN  # a log that cannot be read (no permission): its totals are unknown, not 0


_TR_INT = re.compile(r"\d+|\d{1,3}(?:\.\d{3})+")


def token_value(value) -> int | None:
    """A token count as int; Turkish thousands text ("1.234.567") is read, anything else is None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and _TR_INT.fullmatch(value.strip()):
        return int(value.strip().replace(".", ""))
    return None


MISSING = "eksik"


class _Tally:
    """Sums token fields; a field that is present but unreadable makes its total "eksik", never 0."""

    def __init__(self):
        self.sums = {"input_tokens": 0, "output_tokens": 0}

    def add(self, record: dict) -> None:
        for key in self.sums:
            if key not in record:
                continue
            parsed = token_value(record[key])
            if parsed is None or self.sums[key] == MISSING:
                self.sums[key] = MISSING
            else:
                self.sums[key] += parsed

    def broken(self) -> None:
        """A record that could not be read at all: every total it could have held is unknown."""
        self.sums = {key: MISSING for key in self.sums}


def grand_total_line(usage: dict[str, dict]) -> str | None:
    """'Genel toplam: N' over providers with token fields; any unreadable field marks it missing
    instead of writing a wrong sum. None when no provider has token records."""
    rows = [v for v in usage.values() if "input_tokens" in v or "output_tokens" in v]
    if not rows:
        return None
    values = [token_value(v.get(k)) for v in rows for k in ("input_tokens", "output_tokens")]
    if any(x is None for x in values):
        return "Genel toplam: eksik (okunamayan alan var)"
    return f"Genel toplam: {sum(values):,}".replace(",", ".")


def _line_ts(obj: dict) -> float | None:
    """The record's own time (epoch seconds) from its "timestamp"; an ISO time without an offset is UTC (Claude
    and Codex logs are written in UTC). None when it has none or it is unreadable."""
    raw = obj.get("timestamp")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw) / 1000 if raw > 1e11 else float(raw)
    if isinstance(raw, str):
        try:
            moment = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.timestamp()
    return None


def _in_window(obj: dict, cutoff: float, born_inside: bool) -> bool | None:
    """True/False by the line's own time; a line with no usable time is inside only when its file was created
    inside the window, otherwise its age is unknown (None)."""
    ts = _line_ts(obj)
    if ts is None:
        return True if born_inside else None
    return ts >= cutoff


def _cutoff(since: date) -> float:
    """Local midnight of `since` as an aware time (epoch seconds), so UTC records compare correctly."""
    return datetime.combine(since, time.min).astimezone().timestamp()


def _born(path: Path) -> float | None:
    """File creation time where the system keeps one (macOS st_birthtime); None when unknown."""
    try:
        return getattr(path.stat(), "st_birthtime", None)
    except OSError:
        return None


def _born_inside(path: Path, cutoff: float) -> bool:
    born = _born(path)
    return born is not None and born >= cutoff


def _changed_since(root: Path, since: date) -> list[Path]:
    """Cheap pre-filter only: a file untouched since the cutoff cannot hold newer lines. The window itself
    is decided per line by its own timestamp."""
    cutoff = _cutoff(since)
    out = []
    for path in sorted(root.rglob("*.jsonl")):
        try:
            if path.is_file() and path.stat().st_mtime >= cutoff:
                out.append(path)
        except OSError:
            continue
    return out


def _claude(root: Path, since: date) -> dict:
    tally = _Tally()
    cutoff = _cutoff(since)
    files = _changed_since(root, since)
    used = 0
    for path in files:
        born_inside = _born_inside(path, cutoff)
        # Claude Code writes one line per content block of a message, each with the same usage:
        # a message id is counted once (its last line), not once per block
        by_id: dict[str, dict] = {}
        hit = False
        for obj in _lines(path):
            if obj is BROKEN:
                tally.broken()
                continue
            msg = obj.get("message")
            inside = _in_window(obj, cutoff, born_inside)
            if inside is None:
                if isinstance(msg, dict) and "usage" in msg:
                    tally.broken()  # usage of unknown age: neither counted nor dropped silently
                continue
            if not inside:
                continue
            hit = True
            usage = msg.get("usage") if isinstance(msg, dict) else None
            if isinstance(usage, dict):
                mid = msg.get("id")
                if isinstance(mid, str) and mid:
                    by_id[mid] = usage
                else:
                    tally.add(usage)
            elif isinstance(msg, dict) and "usage" in msg:
                tally.broken()
        for usage in by_id.values():
            tally.add(usage)
        used += hit
    return {**tally.sums, "dosya": used}


def _codex_uncached(total: dict):
    """Codex counts cached input inside input_tokens, Claude does not: the same kind (uncached input)
    is kept so the two are never summed as one total. An unreadable cached count makes it BROKEN."""
    if "cached_input_tokens" not in total:
        return total
    cached, inp = token_value(total["cached_input_tokens"]), token_value(total.get("input_tokens"))
    if cached is None or inp is None or cached > inp:
        return BROKEN
    return {**total, "input_tokens": inp - cached}


def _codex(root: Path, since: date) -> dict:
    """token_count events carry running totals per session: the last one in the window counts, minus the
    last total from before the window (the session's earlier tokens are outside the period). A broken line
    or a total of unknown age anywhere in the file makes the file's share "eksik" (it may be the base)."""
    tally = _Tally()
    cutoff = _cutoff(since)
    files = _changed_since(root, since)
    used = 0
    for path in files:
        born_inside = _born_inside(path, cutoff)
        last, base, hit, unknown = None, None, False, False
        for obj in _lines(path):
            if obj is BROKEN:
                unknown = True
                continue
            event = obj.get("payload") if isinstance(obj.get("payload"), dict) else obj
            if event.get("type") != "token_count":
                continue
            info = event.get("info")
            total = info.get("total_token_usage") if isinstance(info, dict) else None
            if isinstance(total, dict):
                value = _codex_uncached(total)
            elif isinstance(info, dict) and "total_token_usage" in info:
                value = BROKEN  # a running total that cannot be read: the session's sum is unknown
            else:
                continue
            inside = _in_window(obj, cutoff, born_inside)
            if inside is None:
                unknown = True
            elif inside:
                last, hit = value, True
            else:
                base = value
        used += hit
        if unknown or last is BROKEN:
            tally.broken()
        elif last:
            tally.add(_minus(last, base))
    return {**tally.sums, "dosya": used}


def _minus(total: dict, base) -> dict:
    """total less the pre-window running total, field by field. A field that cannot be computed exactly
    (unreadable on either side, an unreadable base, or a base larger than the total) is MISSING, never the
    raw running total."""
    if base is None:
        return total
    out = dict(total)
    for key in ("input_tokens", "output_tokens"):
        if not isinstance(base, dict):
            out[key] = MISSING
            continue
        a, b = token_value(total.get(key)), token_value(base.get(key))
        out[key] = MISSING if a is None or b is None or b > a else a - b
    return out


def cli_usage(since: date, roots: dict[str, Path] | None = None) -> dict[str, dict]:
    roots = roots if roots is not None else {k: v.expanduser() for k, v in DEFAULT_ROOTS.items()}
    readers = {"claude": _claude, "codex": _codex}
    out = {}
    for name, reader in readers.items():
        root = roots.get(name)
        out[name] = reader(Path(root), since) if root and Path(root).is_dir() else dict(NO_RECORD)
    return out


# --- the code's own token total for the secretary: read back only from text that cli_usage's numbers made ---
# agent -> source key whose whole text is written by the agent's code from cli_usage (never mail, web or a
# model); any other source, even one with a "Genel toplam" line in it, is never read for a total
USAGE_SOURCES = {"quota-watch": "cli", "subscriptions": "kullanim"}
_PROVIDER_LINE = re.compile(r"^(claude|codex): (.*)$", re.MULTILINE)
NO_TOTAL = "Genel toplam: eksik (kaynakta token kaydı yok)"


def parse_usage_lines(text: str) -> dict[str, dict]:
    """Inverse of the agents' "<provider>: key value, key value" lines; a token value that is not a
    count stays as written, so grand_total_line reports it as missing."""
    usage: dict[str, dict] = {}
    for name, rest in _PROVIDER_LINE.findall(text or ""):
        fields: dict = {}
        for part in rest.split(", "):
            key, _, value = part.partition(" ")
            if key in ("input_tokens", "output_tokens"):
                parsed = token_value(value)
                fields[key] = parsed if parsed is not None else (value or MISSING)
            elif key:
                fields[key] = value
        usage[name] = fields
    return usage


def code_usage(sources_by_agent: list[tuple[str, dict]]) -> tuple[list[str], set[int]]:
    """(total lines, every count the code knows) from the usage sources of the agents that ran.
    A usage source with no readable record gives NO_TOTAL, never 0."""
    lines: list[str] = []
    known: set[int] = set()
    for agent, sources in sources_by_agent:
        key = USAGE_SOURCES.get(agent)
        if key is None or key not in (sources or {}):
            continue
        usage = parse_usage_lines(str(sources[key]))
        line = grand_total_line(usage) or NO_TOTAL
        if line not in lines:
            lines.append(line)
        for fields in usage.values():
            counts = [fields.get(k) for k in ("input_tokens", "output_tokens")]
            ints = [c for c in counts if isinstance(c, int)]
            known |= set(ints)
            if len(ints) == 2:
                known.add(sum(ints))
        if line.startswith("Genel toplam: ") and token_value(line.removeprefix("Genel toplam: ")) is not None:
            known.add(token_value(line.removeprefix("Genel toplam: ")))
    return lines, known
