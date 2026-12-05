"""threejs-explainer: model writes buildScene/update; code checks it, wraps it in a fixed shell, saves it locally."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SHELL = Path(__file__).resolve().parent / "scene_shell.html"
THREE_URL = "https://cdn.jsdelivr.net/npm/three@0.170.0/"
DEFAULT_SECONDS = 20
MIN_SECONDS, MAX_SECONDS = 10, 60

_FORBIDDEN = [
    (r"\bimport\b", "yasak: import kullanılamaz (THREE parametre olarak gelir)"),
    (r"\bfetch\s*\(", "yasak: fetch( kullanılamaz"),
    (r"XMLHttpRequest", "yasak: XMLHttpRequest kullanılamaz"),
    (r"localStorage|sessionStorage|indexedDB|\bcookie\b", "yasak: depolama/cookie kullanılamaz"),
    (r"WebSocket|sendBeacon|EventSource|\bWorker\b", "yasak: ağ/işçi API'si kullanılamaz"),
    (r"\beval\s*\(|\bFunction\s*\(", "yasak: eval/Function( kullanılamaz"),
    (r"https?://", "yasak: http adresi kullanılamaz"),
    (r"[\"'`]\s*//[\w.\-]", "yasak: protokolsüz (//host) adres kullanılamaz"),
    (r"(?i)</script|<!--", "yasak: </script ve <!-- yazılamaz"),
]


def extract_scene_js(text: str) -> str | None:
    m = re.search(r"```(?:js|javascript)\s*\n(.*?)```", text or "", re.S)
    return m.group(1).strip() if m else None


def _module_source(js: str, title: str = "sahne", seconds: int = DEFAULT_SECONDS) -> str:
    """The page's module script with the model code in place: what the browser will actually parse."""
    page = render_page(js, title, seconds)
    return re.search(r'<script type="module">(.*?)</script>', page, re.S).group(1)


def check_scene_js(js: str, *, run=subprocess.run) -> list[str]:
    findings: list[str] = []
    if not re.search(r"function\s+buildScene\s*\(", js):
        findings.append("eksik: buildScene tanımlı değil")
    if not re.search(r"function\s+update\s*\(", js):
        findings.append("eksik: update tanımlı değil")
    for pattern, message in _FORBIDDEN:
        if re.search(pattern, js):
            findings.append(message)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "scene.mjs"
        path.write_text(_module_source(js))  # whole module: catches collisions with the shell too
        try:
            proc = run(["node", "--check", str(path)], capture_output=True, text=True)
        except FileNotFoundError:
            findings.append("sözdizimi denetlenemedi: node bulunamadı")
        else:
            if proc.returncode != 0:
                lines = [ln for ln in (proc.stderr or "").strip().splitlines() if ln.strip()]
                findings.append(f"sözdizimi hatası: {lines[-1] if lines else 'bilinmeyen hata'}")
    return findings


def render_page(js: str, title: str, seconds: int) -> str:
    seconds = max(MIN_SECONDS, min(MAX_SECONDS, int(seconds)))
    safe_title = title.replace("<", "").replace(">", "").replace("&", "")
    page = SHELL.read_text()
    page = page.replace("__TITLE_JSON__", json.dumps(safe_title, ensure_ascii=False))
    page = page.replace("__TITLE__", safe_title).replace("__SECONDS__", str(seconds))
    js = js.replace("</", "<\\/").replace("<!--", "<\\!--")  # defence in depth
    return page.replace("__SCENE_JS__", js)  # last: model text must not be re-substituted


def _slug(topic: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", topic.strip().lower()).strip("_")
    return s[:50] or "sahne"


def _duration(task: str) -> tuple[str, int]:
    m = re.search(r"(\d+)\s*(?:saniyelik|saniye|sn)\b", task, re.I)
    if not m:
        return task.strip(), DEFAULT_SECONDS
    topic = (task[:m.start()] + task[m.end():]).strip()
    return topic, max(MIN_SECONDS, min(MAX_SECONDS, int(m.group(1))))


def _first_page(path: Path) -> str:
    try:
        if path.suffix.lower() == ".pdf":
            from pypdf import PdfReader
            return (PdfReader(str(path)).pages[0].extract_text() or "")[:1500]
        return path.read_text(errors="replace").split("\f")[0][:1500]
    except Exception as exc:
        return f"okunamadı: {exc}"


def gather(task: str, context: dict) -> dict[str, str]:
    topic, seconds = _duration(task or "")
    out: dict[str, str] = {}
    files = context.get("new_files") or []
    if context.get("trigger") and files:
        note = _first_page(Path(files[0]))
        out["ders_notu"] = note
        if not topic:
            topic = next((ln.strip() for ln in note.splitlines() if ln.strip() and not note.startswith("okunamadı")),
                         Path(files[0]).stem)
    out["konu"] = topic or "genel konu"
    out["sure"] = str(seconds)
    return out


def after_run(out, sources: dict, context: dict) -> None:
    js = extract_scene_js(out.text)
    if js is None:
        out.errors.append("sahne kodu bulunamadı: yanıtta ```js bloğu yok")
        return
    findings = check_scene_js(js)
    if findings:
        out.errors.extend(findings)
        return
    topic = sources.get("konu") or "sahne"
    page = render_page(js, topic, int(sources.get("sure") or DEFAULT_SECONDS))
    folder = Path(context.get("office_dir") or REPO_ROOT) / "outbox" / "scenes"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{_slug(topic)}.html"
    path.write_text(page)
    out.text = f"{out.text.rstrip()}\n\nSahne kaydedildi: {path}"
