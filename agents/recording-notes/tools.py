"""recording-notes: local Whisper transcript of a lecture recording, linked to a course, saved as a note."""

import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path

import yaml

from office.heavy import HEAVY_LOCK

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
EXTENSIONS = {".m4a", ".mp3", ".wav", ".aiff", ".mp4", ".mov"}
MAX_CHARS = 20000
NO_COURSE = "ders bulunamadı"


def file_sha1(path: Path, chunk: int = 1 << 20) -> str:
    """Stream the file: a 3 GB lecture recording is never held in memory."""
    digest = hashlib.sha1()
    with open(path, "rb") as fh:
        while block := fh.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def transcribe(path: Path, *, cache_dir: Path, run=subprocess.run, model: str = "small",
               whisper_bin: str = "whisper", output_format: str = "txt", word_timestamps: bool = False) -> str:
    path = Path(path)
    cache_dir = Path(cache_dir)
    tag = ".words" if word_timestamps else ""
    cached = cache_dir / f"{file_sha1(path)}{tag}.{output_format}"
    if cached.exists():
        return cached.read_text()
    with HEAVY_LOCK, tempfile.TemporaryDirectory() as tmp:
        cmd = [whisper_bin, str(path), "--model", model, "--language", "Turkish",
               "--output_format", output_format, "--output_dir", tmp]
        if word_timestamps:
            cmd += ["--word_timestamps", "True"]
        proc = run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            lines = (proc.stderr or "").strip().splitlines()
            raise RuntimeError(f"whisper başarısız: {lines[-1] if lines else 'bilinmeyen hata'}")
        produced = Path(tmp) / f"{path.stem}.{output_format}"
        if not produced.exists():
            raise RuntimeError("whisper başarısız: çıktı dosyası yok")
        text = produced.read_text()
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_text(text)
    return text


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-]+", "", s).lower()


def match_course(filename: str, courses: dict[str, str]) -> str | None:
    name = _norm(filename)
    for code in courses:
        if _norm(code) in name:
            return code
    return None


def _courses() -> dict[str, str]:
    path = Path(os.environ.get("COURSES_FILE") or "examples/courses.yaml")
    path = path if path.is_absolute() else REPO_ROOT / path
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _pick(folder: Path, task: str) -> Path | None:
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    low = task.lower()
    for p in files:
        if p.name.lower() in low:
            return p
    return files[0] if files else None


def gather(task: str, context: dict) -> dict[str, str]:
    folder = os.environ.get("RECORDINGS_DIR")
    if not folder or not Path(folder).is_dir():
        return {"kayit": "okunamadı: RECORDINGS_DIR tanımlı değil ya da klasör yok"}
    target = _pick(Path(folder), task)
    if target is None:
        return {"kayit": "kayıt yok"}
    office = Path(context.get("office_dir") or REPO_ROOT)
    out = {"kayit": target.name, "ders": match_course(target.name, _courses()) or NO_COURSE}
    try:
        text = transcribe(target, cache_dir=office / "memory" / "transcripts",
                          run=context.get("run") or subprocess.run,
                          model=os.environ.get("WHISPER_MODEL") or "small",
                          whisper_bin=os.environ.get("WHISPER_BIN") or "whisper")
    except Exception as exc:
        out["metin"] = f"okunamadı: {exc}"
        return out
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"[kesildi: {len(text) - MAX_CHARS} karakter]"
    out["metin"] = text
    return out


def save_note(text: str, sources: dict, office_dir: Path) -> Path:
    course = re.sub(r"[^\w\-]", "_", sources.get("ders") or NO_COURSE) if sources.get("ders") != NO_COURSE else "diger"
    stem = re.sub(r"[/\\]", "_", Path(sources["kayit"]).stem)
    path = Path(office_dir) / "memory" / "notes" / course / f"{stem}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {sources['kayit']}\n\n{text.strip()}\n")
    return path


def after_run(out, sources: dict, context: dict) -> None:
    if sources.get("metin", "okunamadı").startswith("okunamadı") or not sources.get("kayit"):
        return
    save_note(out.text, sources, Path(context.get("office_dir") or REPO_ROOT))
