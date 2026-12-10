"""Apply an approved action locally. The office never sends mail, deletes, pays or cancels."""

import json
import math
import os
import re
import subprocess
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses
from pathlib import Path

from office.calendar_ics import add_event, calendar_path
from office.heavy import HEAVY_LOCK

NOT_APPLIED_BAD_INFO = "uygulanmadı: eksik bilgi"
NOT_APPLIED_CALENDAR = "uygulanmadı: takvim yazılamadı"
NOT_APPLIED_REFUSED = "uygulanmadı: ofis bu eylemi yapmaz"


SUPPORTED_APPROVALS = frozenset({"calendar_write", "send", "video_cut"})


def approval_allowed(action: str, payload) -> bool:
    """Only complete drafts for operations implemented by the approval executor."""
    if action not in SUPPORTED_APPROVALS or not isinstance(payload, dict):
        return False
    fields = {"calendar_write": ("summary", "start", "end"), "send": ("to", "subject", "body"),
              "video_cut": ("input",)}[action]
    if not all(isinstance(payload.get(key), str) and payload[key].strip() for key in fields):
        return False
    if action == "calendar_write":
        if any(not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", payload[key]) for key in ("start", "end")):
            return False
        try:
            return datetime.fromisoformat(payload["start"]) < datetime.fromisoformat(payload["end"])
        except (ValueError, TypeError):
            return False
    if action == "send":
        if any(ch in payload[key] for key in ("to", "subject") for ch in "\r\n"):
            return False
        recipients = getaddresses([payload["to"]])
        return bool(recipients) and all(re.fullmatch(r"[^@\s]+@[^@\s]+", addr) for _, addr in recipients)
    cuts = payload.get("cuts")
    if (not isinstance(cuts, (list, tuple)) or not cuts
            or any(not isinstance(pair, (list, tuple)) or len(pair) != 2 for pair in cuts)):
        return False
    try:
        return Path(payload["input"]).is_file() and all(
            math.isfinite(float(start)) and math.isfinite(float(end)) and 0 <= float(start) < float(end)
            for start, end in cuts)
    except (TypeError, ValueError, OverflowError, OSError):
        return False


def _calendar_write(payload: dict, office_dir: Path, env) -> str:
    try:
        summary = payload["summary"]
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError("summary")
        start = datetime.fromisoformat(payload["start"])
        end = datetime.fromisoformat(payload["end"])
        if start >= end:
            raise ValueError("start >= end")
    except (KeyError, TypeError, ValueError):
        return NOT_APPLIED_BAD_INFO
    try:
        add_event(calendar_path(office_dir, env), summary.strip(), start, end)
    except Exception:  # OSError or a broken .ics: never let approve fail after the status flipped
        return NOT_APPLIED_CALENDAR
    return f"takvime eklendi: {summary.strip()} {payload['start']}"


def _send(approval: dict, office_dir: Path) -> str:
    payload = approval.get("payload") or {}
    msg = EmailMessage()
    if not str(payload.get("to") or "").strip():  # e.g. a keyword marker approval: no recipient, no draft
        return NOT_APPLIED_BAD_INFO
    try:
        msg["To"] = str(payload.get("to", ""))
        msg["Subject"] = str(payload.get("subject", ""))
        msg.set_content(str(payload.get("body", "")))
        data = bytes(msg)
    except ValueError:  # header injection / newline in a header
        return NOT_APPLIED_BAD_INFO
    outbox = office_dir / "outbox"
    outbox.mkdir(exist_ok=True)
    (outbox / f"{approval['id']}.eml").write_bytes(data)
    return f"gönderilmedi; taslak outbox/{approval['id']}.eml dosyasında"


def _video_cut(payload: dict, office_dir: Path, env, run) -> str:
    """Keep the parts outside `cuts`, join them into a NEW outbox/video/<name>_kurgu.mp4; the original is read only."""
    ffmpeg = env.get("FFMPEG_BIN") or "ffmpeg"
    try:
        src = Path(payload["input"])
        cuts = sorted((float(s), float(e)) for s, e in payload["cuts"])
        if not cuts or not src.is_file() or any(s < 0 or e <= s for s, e in cuts):
            raise ValueError("cuts")
    except (KeyError, TypeError, ValueError):
        return NOT_APPLIED_BAD_INFO
    with HEAVY_LOCK:
        info = run([ffmpeg, "-i", str(src)], capture_output=True, text=True).stderr or ""
        m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
        if not m:
            return NOT_APPLIED_BAD_INFO
        duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        keep, cursor = [], 0.0
        for s, e in cuts:
            if s > cursor:
                keep.append((cursor, min(s, duration)))
            cursor = max(cursor, e)
        if cursor < duration:
            keep.append((cursor, duration))
        keep = [(s, e) for s, e in keep if e > s]
        if not keep:
            return NOT_APPLIED_BAD_INFO
        audio = "Audio:" in info
        parts = []
        for i, (s, e) in enumerate(keep):
            parts.append(f"[0:v]trim=start={s:g}:end={e:g},setpts=PTS-STARTPTS[v{i}]")
            if audio:
                parts.append(f"[0:a]atrim=start={s:g}:end={e:g},asetpts=PTS-STARTPTS[a{i}]")
        joined = "".join(f"[v{i}]" + (f"[a{i}]" if audio else "") for i in range(len(keep)))
        parts.append(f"{joined}concat=n={len(keep)}:v=1:a={1 if audio else 0}[v]" + ("[a]" if audio else ""))
        folder = office_dir / "outbox" / "video"
        folder.mkdir(parents=True, exist_ok=True)
        out, n = folder / f"{src.stem}_kurgu.mp4", 1
        while out.exists():
            n += 1
            out = folder / f"{src.stem}_kurgu_{n}.mp4"
        cmd = [ffmpeg, "-y", "-i", str(src), "-filter_complex", ";".join(parts), "-map", "[v]"]
        cmd += ["-map", "[a]"] if audio else []
        proc = run([*cmd, str(out)], capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        out.unlink(missing_ok=True)
        lines = (proc.stderr or "").strip().splitlines()
        return f"uygulanmadı: ffmpeg başarısız: {lines[-1] if lines else 'bilinmeyen hata'}"
    return f"kurgu hazır: outbox/video/{out.name}"


def execute(approval: dict, office_dir: Path, env=os.environ, run=subprocess.run) -> str:
    office_dir = Path(office_dir)
    action = approval.get("action")
    if action in SUPPORTED_APPROVALS and not approval_allowed(action, approval.get("payload")):
        return NOT_APPLIED_BAD_INFO
    if action == "calendar_write":
        return _calendar_write(approval.get("payload") or {}, office_dir, env)
    if action == "send":
        return _send(approval, office_dir)
    if action == "video_cut":
        return _video_cut(approval.get("payload") or {}, office_dir, env, run)
    outbox = office_dir / "outbox"
    outbox.mkdir(exist_ok=True)
    (outbox / f"{approval['id']}.json").write_text(json.dumps(approval, ensure_ascii=False, indent=2))
    return NOT_APPLIED_REFUSED
