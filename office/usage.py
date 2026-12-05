"""usage: usage counters only (numbers, never message text) for the AI providers."""

import json
from datetime import date, datetime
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


def _lines(path: Path):
    try:
        with path.open(errors="replace") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _num(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _changed_since(root: Path, since: date) -> list[Path]:
    cutoff = datetime.combine(since, datetime.min.time()).timestamp()
    out = []
    for path in sorted(root.rglob("*.jsonl")):
        try:
            if path.is_file() and path.stat().st_mtime >= cutoff:
                out.append(path)
        except OSError:
            continue
    return out


def _claude(root: Path, since: date) -> dict:
    tin = tout = 0
    files = _changed_since(root, since)
    for path in files:
        for obj in _lines(path):
            msg = obj.get("message")
            usage = msg.get("usage") if isinstance(msg, dict) else None
            if isinstance(usage, dict):
                tin += _num(usage.get("input_tokens"))
                tout += _num(usage.get("output_tokens"))
    return {"input_tokens": tin, "output_tokens": tout, "dosya": len(files)}


def _codex(root: Path, since: date) -> dict:
    """token_count events carry running totals per session, so the last one of each file counts."""
    tin = tout = 0
    files = _changed_since(root, since)
    for path in files:
        last = None
        for obj in _lines(path):
            event = obj.get("payload") if isinstance(obj.get("payload"), dict) else obj
            if event.get("type") != "token_count":
                continue
            info = event.get("info")
            total = info.get("total_token_usage") if isinstance(info, dict) else None
            if isinstance(total, dict):
                last = total
        if last:
            tin += _num(last.get("input_tokens"))
            tout += _num(last.get("output_tokens"))
    return {"input_tokens": tin, "output_tokens": tout, "dosya": len(files)}


def cli_usage(since: date, roots: dict[str, Path] | None = None) -> dict[str, dict]:
    roots = roots if roots is not None else {k: v.expanduser() for k, v in DEFAULT_ROOTS.items()}
    readers = {"claude": _claude, "codex": _codex}
    out = {}
    for name, reader in readers.items():
        root = roots.get(name)
        out[name] = reader(Path(root), since) if root and Path(root).is_dir() else dict(NO_RECORD)
    return out
