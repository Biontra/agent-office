"""video-editor: silence and filler-word cut list computed in code; cutting only after approval, into a new file."""

import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

from office.heavy import HEAVY_LOCK

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
MAX_CHARS = 20000
MIN_CUT = 0.3
FILLER = re.compile(r"^(e{2,}|ı{2,}|şey|yani)$")
CUT_REQUEST = re.compile(r"\b(?:kes|kesin|kesip|kurgula|montajla|kırp|kesmeni\s+istiyorum|"
                         r"sessizlik\w*\s+at)\b", re.I)
ANALYZE_ONLY = re.compile(r"\b(?:kesme|kırpma|dokunma|değiştirme|sadece\s+(?:ölç|raporla|analiz)|"
                          r"yalnız(?:ca)?\s+(?:ölç|raporla|analiz))\b", re.I)
_SIL_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SIL_END = re.compile(r"silence_end:\s*(-?[\d.]+)")
_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+)")


def _recording_tools():
    path = REPO_ROOT / "agents" / "recording-notes" / "tools.py"
    spec = importlib.util.spec_from_file_location("office_video_editor_recording_tools", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def silences(path: Path, *, run=subprocess.run, noise_db: int = -35, min_seconds: float = 0.8,
             ffmpeg_bin: str = "ffmpeg") -> list[tuple[float, float]]:
    with HEAVY_LOCK:
        proc = run([ffmpeg_bin, "-i", str(path), "-af", f"silencedetect=n={noise_db}dB:d={min_seconds}",
                    "-f", "null", "-"], capture_output=True, text=True)
    out: list[tuple[float, float]] = []
    start = None
    for line in (proc.stderr or "").splitlines():
        m = _SIL_START.search(line)
        if m:
            start = float(m.group(1))
            continue
        m = _SIL_END.search(line)
        if m and start is not None:
            out.append((start, float(m.group(1))))
            start = None
    if proc.returncode != 0 and not out:  # a failed run that printed no silence at all is not "no silence"
        raise RuntimeError(f"ffmpeg çıkış kodu {proc.returncode}: {(proc.stderr or '').strip()[-200:]}")
    return out


def probe(path: Path, *, run=subprocess.run, ffmpeg_bin: str = "ffmpeg") -> tuple[float | None, bool]:
    """(duration seconds, has audio stream) from `ffmpeg -i` stderr (it exits non-zero without an output)."""
    proc = run([ffmpeg_bin, "-i", str(path)], capture_output=True, text=True)
    err = proc.stderr or ""
    m = _DURATION.search(err)
    duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None
    return duration, "Audio:" in err


def _is_filler(text: str) -> bool:
    token = re.sub(r"[^\w]", "", text.replace("İ", "i").replace("I", "ı").lower())
    return bool(FILLER.match(token))


def filler_spans(segments: list[dict]) -> list[tuple[float, float]]:
    """Whisper json segments: word timings when present, else a segment made only of filler words."""
    out: list[tuple[float, float]] = []
    for seg in segments or []:
        words = seg.get("words")
        if words:
            out += [(float(w["start"]), float(w["end"])) for w in words if _is_filler(w.get("word", ""))]
            continue
        tokens = (seg.get("text") or "").split()
        if tokens and all(_is_filler(t) for t in tokens):
            out.append((float(seg["start"]), float(seg["end"])))
    return out


def cut_list(silences, fillers, duration: float, pad: float = 0.15) -> list[tuple[float, float]]:
    """Ranges to REMOVE: merged, sorted, `pad` inside each edge, none shorter than 0.3 s."""
    spans = sorted((max(0.0, s), min(duration, e)) for s, e in [*silences, *fillers] if e > s)
    merged: list[list[float]] = []
    for s, e in spans:
        if s >= e:
            continue
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    out = []
    for s, e in merged:
        s2, e2 = round(s + pad, 3), round(e - pad, 3)
        if e2 - s2 >= MIN_CUT:
            out.append((s2, e2))
    return out


def _pick(folder: Path, task: str, context: dict) -> Path | None:
    for raw in context.get("new_files") or []:
        if Path(raw).suffix.lower() in EXTENSIONS and Path(raw).is_file():
            return Path(raw)
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    low = task.lower()
    for p in files:
        if p.name.lower() in low:
            return p
    return files[0] if files else None


def gather(task: str, context: dict) -> dict[str, str]:
    folder = os.environ.get("VIDEO_DIR")
    if not folder or not Path(folder).is_dir():
        return {"gorev": task, "video": "okunamadı: VIDEO_DIR tanımlı değil ya da klasör yok"}
    target = _pick(Path(folder), task, context)
    if target is None:
        return {"gorev": task, "video": "video yok"}
    run = context.get("run") or subprocess.run
    ffmpeg = os.environ.get("FFMPEG_BIN") or "ffmpeg"
    office = Path(context.get("office_dir") or REPO_ROOT)
    out = {"gorev": task, "video": target.name}
    try:
        with HEAVY_LOCK:
            duration, _ = probe(target, run=run, ffmpeg_bin=ffmpeg)
    except Exception as exc:
        out["sure"] = f"okunamadı: {exc}"
        out["kesimler_json"] = "[]"
        return out
    if duration is None:
        out["sure"] = "okunamadı: süre bulunamadı"
        out["kesimler_json"] = "[]"
        return out
    out["sure"] = str(duration)
    try:
        found = silences(target, run=run, ffmpeg_bin=ffmpeg)
    except Exception as exc:
        found = []
        out["sessizlik"] = f"okunamadı: {exc}"
    else:
        out["sessizlik_json"] = json.dumps(found)
    request = str(context.get("sentence") or task)
    if (not context.get("trigger") and ANALYZE_ONLY.search(request)
            and re.search(r"\bsessiz\w*", task, re.I)
            and re.search(r"\bsessiz\w*", request, re.I)
            and not re.search(r"konuş|transkr|dolgu|altyazı|yazıya dök|döküm|ne anlat|videoyu özet", request, re.I)):
        # A read-only silence measurement doesn't require transcription, a model, or an approval.
        out["yalniz_sessizlik"] = "1"
        out["kesimler_json"] = "[]"
        out["_skip_model"] = "1"
        if "sessizlik_json" in out:
            out["_metin"] = "Sessizlik: " + ", ".join(f"{a:.2f}–{b:.2f} sn" for a, b in found) if found else "Sessizlik bulunmadı."
            out["sessizlik_olcumu"] = "; ".join(f"{a:.2f} sn, {b:.2f} sn" for a, b in found)
        else:
            out["_metin"] = "Videodaki sessizlik ölçülemedi."
        return out
    fillers: list[tuple[float, float]] = []
    try:
        raw = _recording_tools().transcribe(
            target, cache_dir=office / "memory" / "transcripts", run=run,
            model=os.environ.get("WHISPER_MODEL") or "small",
            whisper_bin=os.environ.get("WHISPER_BIN") or "whisper", output_format="json", word_timestamps=True)
        data = json.loads(raw)
        fillers = filler_spans(data.get("segments") or [])
        text = str(data.get("text") or "")
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS] + f"[kesildi: {len(text) - MAX_CHARS} karakter]"
        out["metin"] = text if text.strip() else "okunamadı: döküm boş (whisper metin döndürmedi)"
    except Exception as exc:
        out["metin"] = f"okunamadı: {exc}"
    cuts = cut_list(found, fillers, duration)
    out["kesimler_json"] = json.dumps(cuts)
    # Give the auditor the same display precision as the user-facing report.
    if found:
        out["sessizlik_olcumu"] = "; ".join(f"{a:.2f} sn, {b:.2f} sn" for a, b in found)
    if cuts:
        out["kesim_olcumu"] = "; ".join(f"{a:.2f} sn, {b:.2f} sn" for a, b in cuts)
        out["kesim_suresi"] = f"{sum(b - a for a, b in cuts):.1f} sn"
    return out


def _input_path(name: str, context: dict) -> Path | None:
    for raw in context.get("new_files") or []:
        if Path(raw).name == name:
            return Path(raw)
    folder = os.environ.get("VIDEO_DIR")
    if folder and (Path(folder) / name).is_file():
        return Path(folder) / name
    return None


def actions(text: str, sources: dict, context: dict) -> list[dict]:
    """One proposal at most; the cut list comes from code (kesimler_json), never from the model text."""
    triggered = str(context.get("trigger") or "").startswith("event:")
    # A model-generated subtask cannot add editing rights to a report-only user request.
    request = str(context.get("sentence") or sources.get("gorev") or "")
    if not triggered and (ANALYZE_ONLY.search(request) or not CUT_REQUEST.search(request)):
        return []
    try:
        cuts = json.loads(sources.get("kesimler_json") or "[]")
    except json.JSONDecodeError:
        return []
    path = _input_path(sources.get("video", ""), context)
    if not cuts or path is None:
        return []
    return [{"action": "video_cut", "payload": {"input": str(path), "cuts": cuts}}]


def after_run(out, sources: dict, context: dict) -> None:
    """Live: Whisper failed ("okunamadı: ...") and the model still invented a topic. Without a transcript the
    answer is written by code from the cut list: no topic, and the filler-word cuts are known to be missing."""
    sil = str(sources.get("sessizlik") or "")
    sil_note = f"Sessizlik okunamadı ({sil[len('okunamadı:'):].strip()}); sessizlik kesimleri eksik." \
        if sil.startswith("okunamadı") else ""
    if not str(sources.get("metin") or "").startswith("okunamadı"):
        if sil_note and sil_note not in out.text:
            out.text = f"{out.text}\n\n{sil_note}"
        return
    try:
        cuts = json.loads(sources.get("kesimler_json") or "[]")
    except json.JSONDecodeError:
        cuts = []
    total = sum(max(0.0, end - start) for start, end in cuts)
    lines = [f"Döküm okunamadı ({str(sources['metin'])[len('okunamadı:'):].strip() or 'neden belirsiz'}); "
             "videonun konusu söylenemez.",
             "Dolgu sözcük (eee, ıı, şey, yani) kesimleri hesaplanamadı; kesim listesi yalnız sessizliklerden oluşuyor."]
    if sil_note:
        lines[1] = "Dolgu sözcük (eee, ıı, şey, yani) kesimleri hesaplanamadı."
        lines.append(sil_note)
    lines.append(f"{len(cuts)} kesim, toplam {total:.1f} sn atılacak." if cuts
                 else "Kesim yok." if sil_note else "Sessizlik kesimi yok.")
    lines.append("Kesimi ben yapmam; onaylanırsa yeni bir dosyaya yapılır, özgün video değişmez.")
    out.text = "\n".join(lines)
