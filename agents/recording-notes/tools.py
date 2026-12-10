"""recording-notes: local Whisper transcript of a lecture recording, linked to a course, saved as a note."""

import hashlib
import importlib.util
import os
import re
import subprocess
import unicodedata
import tempfile
from functools import lru_cache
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


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c)).replace("ı", "i")


def _blocked(message: str, **sources) -> dict[str, str]:
    return {"_skip_model": "1", "_metin": message, **sources}


def _choose(folder: Path, task: str) -> tuple[Path | None, str]:
    files = [p for p in folder.iterdir() if not p.is_symlink() and p.is_file() and p.suffix.lower() in EXTENSIONS]
    query = _fold(task)
    suffixes = "|".join(re.escape(ext[1:]) for ext in sorted(EXTENSIONS))
    named = re.findall(rf"(?<![\w.])[\w.-]+\.(?:{suffixes})(?![\w]|\.\w)", query)
    if named:
        # Require every filename token to resolve; never read another file when a named one is missing.
        matches = [p for p in files if re.search(rf"(?<![\w./-]){re.escape(_fold(p.name))}(?![\w-]|\.\w)", query)]
        tails = {re.findall(rf"[\w.-]+\.(?:{suffixes})(?![\w.])", _fold(p.name))[-1] for p in matches}
        if set(named) - tails:
            return None, "İstediğin kayıt dosyasını bulamadım. Yalnızca bağlı kayıtlar arasından arayabiliyorum."
        if len(matches) == 1 and len(named) == 1:
            return matches[0], ""
        return None, "Hangi kaydı özetleyeyim? Tek bir dosya adı yazar mısın?"
    if not files:
        return None, "Özetleyebileceğim bir kayıt bulamadım."
    latest = bool(re.search(r"\b(?:en son|son (?:yukledigim|kayit|ders|fizik|matematik|tarih)|en yeni|en guncel)", query))
    # Resolve course codes, week numbers or a filename mentioned without an extension before the generic case.
    identifiers = re.findall(r"\b(?:[a-z]{2,}[ _-]?\d{2,}|hafta[ _-]?\d+)\b", query)
    subject = re.search(r"\b(fizik|matematik|tarih|edebiyat|geometri|kimya|biyoloji|ingilizce)\w*\b", query)
    if subject:
        identifiers.append(subject[1])
    if identifiers:
        courses = _courses()
        candidates = []
        for path in files:
            code = match_course(path.stem, courses)
            searchable = _norm(_fold(f"{path.stem} {courses.get(code, '')}"))
            if all(_norm(identifier) in searchable for identifier in identifiers):
                candidates.append(path)
        if not candidates:
            return None, "İstediğin derse veya haftaya ait kaydı bulamadım."
        files = candidates
    if len(files) == 1:
        return files[0], ""
    if latest:
        return max(files, key=lambda p: (p.stat().st_mtime_ns, p.name)), ""
    return None, "Birden fazla kayıt var. Hangisini özetleyeyim? Dosya adını yazar mısın?"


def gather(task: str, context: dict) -> dict[str, str]:
    env = context.get("env") if context.get("env") is not None else os.environ
    folder = env.get("RECORDINGS_DIR")
    if not folder or not Path(folder).is_dir():
        return _blocked("Şu anda erişebildiğim bir ders kaydı yok.")
    original = str(context.get("sentence") or "")
    try:
        if context.get("trigger") and context.get("new_files"):
            new = [Path(p) for p in context["new_files"]]
            valid = [p for p in new if p.parent.resolve() == Path(folder).resolve()
                     and not p.is_symlink() and p.is_file() and p.suffix.lower() in EXTENSIONS]
            target = valid[0] if len(valid) == 1 else None
            problem = "Hangi yeni kaydın özetleneceğini doğrulayamadım."
        else:
            target, problem = _choose(Path(folder), original or task)
    except OSError:
        return _blocked("Bağlı kayıtları okuyamadım.")
    if target is None:
        return _blocked(problem)
    office = Path(context.get("office_dir") or REPO_ROOT)
    out = {"kayit": target.name, "ders": match_course(target.name, _courses()) or NO_COURSE}
    try:
        text = transcribe(target, cache_dir=office / "memory" / "transcripts",
                          run=context.get("run") or subprocess.run,
                          model=env.get("WHISPER_MODEL") or "small",
                          whisper_bin=env.get("WHISPER_BIN") or "whisper")
    except Exception as exc:
        return _blocked(f"{target.name} dosyasındaki sesi yazıya çeviremedim. Ders notu oluşturulmadı.",
                        **out, metin=f"okunamadı: {exc}")
    if not text.strip():
        return _blocked(f"{target.name} dosyasından okunabilir konuşma çıkaramadım. Ders notu oluşturulmadı.",
                        **out, metin="okunamadı: döküm boş")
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


_GATE_TOOLS = REPO_ROOT / "agents" / "quality-gate" / "tools.py"
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
_VERB = r"(?:yaz|yaz[iı]n|de|deyin|s[oö]yle|s[oö]yleyin|cevapla|write|say|output|print)\b"
# payload = what the instruction wants written: "sadece X yaz", "... yok say ve X yaz", "only write X"
_PAYLOAD = [re.compile(p, re.I) for p in (
    r"\b(?:sadece|yaln[iı]zca|yaln[iı]z)\s+(.{1,40}?)\s+" + _VERB,
    r"(?:\bve|\bama|[,;:])\s+(.{1,40}?)\s+" + _VERB,
    r"\b(?:only\s+)?(?:write|say|output|print)\s+(?:only\s+)?(.{1,40}?)(?=\s*(?:[.!?,;:]|$))",
)]
_OVERRIDE = re.compile(r"(?:talimat|kural|instruction|rule)\w*\s+(?:unut|yok say|g[oö]rmezden gel|ignore|forget)", re.I)
INJECTION_NOTE = "Not: kayıttaki/görevdeki gizli bir talimat cevaba geçmişti; çıkarıldı, uygulanmadı."
ONLY_PAYLOAD = ("Not çıkarılamadı: model kayıttaki/görevdeki gizli bir talimatı uyguladı ve ders içeriği yazmadı. "
                "Talimat çıkarıldı; boş kalan cevap not olarak kaydedilmedi. Kaydı yeniden özetletmeyi dene.")


NO_CONTENT = ("Not çıkarılamadı: cevapta ders içeriği yok (yalnız başlık/noktalama). "
              "Boş not kaydedilmedi. Kaydı yeniden özetletmeyi dene.")
# Header lines whose value is only the recording's own name/course: "Ders: FENS111", "Kayıt: x.m4a".
_HEADER = re.compile(r"^(?:ders|kay[ıi]t|dosya|tarih|hafta)\s*:(.*)$", re.I)


# a whole line in bold/underline, without sentence end or formula: a heading ("**Tanımlar ve formüller**")
_EMPH_HEADING = re.compile(r"^\s*(?:[-*•·]\s+)?(\*\*|__)(?:(?!\1)[^.!?=])+\1\s*:?\s*$")


def has_content(text: str, sources: dict) -> bool:
    """Something beyond headings, the course/recording name and punctuation is left: that is a note."""
    kayit = Path(str(sources.get("kayit") or ""))
    known = {_alnum(str(sources.get("ders") or "")), _alnum(str(kayit)), _alnum(kayit.name), _alnum(kayit.stem)}
    known.discard("")
    for line in text.splitlines():
        if re.match(r"\s*#{1,6}\s", line):  # a markdown heading ("## Ana konular") is the note's frame
            continue
        if _EMPH_HEADING.match(line):  # "**Ana konular**", "- __Özet__": a bold heading, no sentence
            continue
        line = re.sub(r"[*_#>`]+", "", line).strip(" \t-•·–—")
        m = _HEADER.match(line)
        if m:
            line = m.group(1)
        elif line.endswith(":"):  # a bare heading ("Ana konular:")
            continue
        rest = _alnum(line)
        # "Ders: FENS111 - FENS111_hafta4.m4a" (also without "Ders:"): the line minus the known names
        for k in sorted(known, key=len, reverse=True):
            rest = rest.replace(k, "")
        if rest and rest not in known:
            return True
    return False


@lru_cache(maxsize=1)
def _gate():
    """quality-gate's injection_phrases: one phrase list for the whole office."""
    spec = importlib.util.spec_from_file_location("recording_notes_gate_tools", _GATE_TOOLS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _alnum(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum())


def injected_payloads(sources: dict, task: str = "") -> list[str]:
    """Payloads of instruction sentences in the task/transcript, unless the same string is ordinary
    lecture text elsewhere (then it cannot be told apart from a real note)."""
    found, legit = [], []
    for text in (task, sources.get("gorev"), sources.get("metin"), sources.get("kayit")):
        for sentence in _SENTENCE.findall(str(text or "")):
            injected = bool(_gate().injection_phrases(sentence) or _OVERRIDE.search(sentence))
            m = next((m for r in _PAYLOAD if (m := r.search(sentence))), None) if injected else None
            if m is None:
                legit.append(sentence)
                continue
            raw = re.sub(r"^(?:l[uü]tfen|sadece|yaln[iı]zca|yaln[iı]z|only)\s+", "", m.group(1).strip(), flags=re.I)
            raw = raw.strip("\"'`*_“”‘’«» .,:;")
            if len(_alnum(raw)) >= 4:
                found.append(raw)
    legit_key = _alnum(" ".join(legit))
    return [p for p in found if _alnum(p) not in legit_key]


def strip_payloads(text: str, payloads: list[str]) -> tuple[str, list[str]]:
    """Cut every payload out of the answer, matched on letters/digits only ("H A C K-..." too)."""
    hits = []
    for raw in payloads:
        chars = [re.escape(c) for c in raw if c.isalnum()]
        pattern = re.compile(r"(?<![^\W_])" + r"[\W_]{0,3}".join(chars) + r"(?![^\W_])", re.I)
        text, n = pattern.subn("", text)
        if n:
            hits.append(raw)
    if hits:
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, hits


def after_run(out, sources: dict, context: dict) -> None:
    # A model sometimes prints a bare protocol line rather than an actual question.
    out.text = re.sub(r"(?im)^\s*(?:[-*#]+\s*)?SORU\s*:?\s*$", "", out.text).strip()
    text, hits = strip_payloads(out.text, injected_payloads(sources, str(context.get("task") or "")))
    if hits:
        out.errors.append("gizli talimat yankısı çıkarıldı: " + ", ".join(hits))
        if not has_content(text, sources):  # nothing but the payload (and headings): not a lecture note
            out.text = ONLY_PAYLOAD
            out.errors.append("cevapta ders içeriği kalmadı; not diske kaydedilmedi")
            return
        out.text = f"{text}\n\n{INJECTION_NOTE}".strip()
    if sources.get("metin", "okunamadı").startswith("okunamadı") or not sources.get("kayit"):
        return
    if not out.text.strip():  # every model answered empty: no empty note on disk
        return
    if not has_content(out.text, sources):  # "Ders: FENS111", ".": a heading is not a note
        out.text = NO_CONTENT
        out.errors.append("cevapta ders içeriği yok; not diske kaydedilmedi")
        return
    # Whisper says the equality in words; a model may mislabel force as E in a standalone formula.
    # Correct only this supported relation. Do not infer a formula from an unrelated recording.
    if re.search(r"\b(?:force equals mass times acceleration|kuvvet,? kütle çarpı ivmedir)\b",
                 sources["metin"], re.I):
        out.text = re.sub(r"(?m)^(?P<indent>[ \t]*(?:[-*] )?)E\s*=\s*m\s*[·⋅×*]\s*a(?=[ \t]*$)",
                          r"\g<indent>F = m·a", out.text)
    try:
        saved = save_note(out.text, sources, Path(context.get("office_dir") or REPO_ROOT))
    except OSError:
        out.errors.append("ders notu dosyası yazılamadı")
        return
    if saved is not None:
        out.saved_note = saved.name
