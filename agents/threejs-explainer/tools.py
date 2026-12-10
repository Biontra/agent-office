"""threejs-explainer: model writes buildScene/update; code checks it, wraps it in a fixed shell, saves it locally."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SHELL = Path(__file__).resolve().parent / "scene_shell.html"
RUNTIME_CHECK = Path(__file__).resolve().parent / "scene_check.cjs"  # vendor/three.cjs = same revision as THREE_URL
THREE_URL = "https://cdn.jsdelivr.net/npm/three@0.180.0/"
RUNTIME_TIMEOUT_S = 20
MIN_SHOWN = 3  # content rule: a student needs several visible objects ...
MIN_LABELS = 1  # ... and at least one text label (canvas fillText -> CanvasTexture -> Sprite)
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
        if not findings:  # forbidden or unparsable code is never executed
            findings.extend(_runtime_findings(js, Path(tmp), run))
    return findings


def _runtime_findings(js: str, tmp: Path, run) -> list[str]:
    """Run buildScene/update once with the real three.js (scene_check.cjs, isolated vm context). A scene that
    passes the syntax check can still throw on the first frame (undefined name, wrong three API) or add
    nothing to the page's scene: both open as a black page in the browser."""
    path = tmp / "scene.js"
    path.write_text(js)
    folder = RUNTIME_CHECK.parent
    command = ["node", "--permission", f"--allow-fs-read={folder}", f"--allow-fs-read={tmp}",
               str(RUNTIME_CHECK), str(path), str(DEFAULT_SECONDS)]
    try:
        proc = run(command, capture_output=True, text=True, timeout=RUNTIME_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return ["çalışma hatası: sahne kodu süre sınırında bitmedi"]
    except FileNotFoundError:
        return []  # node yok: sözdizimi adımı bunu zaten "denetlenemedi" diye raporladı
    # Fail closed: a crashed checker (OOM, missing three.cjs, no --permission support) or an unreadable
    # verdict must never let the scene through as if it had run cleanly.
    lines = [ln for ln in (getattr(proc, "stdout", "") or "").strip().splitlines() if ln.strip()]
    verdict = None
    if lines:
        try:
            verdict = json.loads(lines[-1])
        except ValueError:
            verdict = None
    if getattr(proc, "returncode", 1) != 0 or not isinstance(verdict, dict):
        err = [ln for ln in (getattr(proc, "stderr", "") or "").strip().splitlines() if ln.strip()]
        detail = (err[-1] if err else "çıktı yok")[:200]
        return [f"çalışma hatası: denetim çalıştırılamadı ({detail})"]
    if not verdict.get("ok"):
        return [f"çalışma hatası: {verdict.get('error') or 'bilinmeyen hata'}"]
    shown = int(verdict.get("shown") or 0)
    if not shown:
        return ["çalışma hatası: buildScene verilen scene'e görünür nesne eklemiyor (sayfa siyah kalır); "
                "ArrowHelper'ın 2. parametresi new THREE.Vector3(...) olmalı, düzlem kameraya yan durmamalı"]
    found = []
    if shown < MIN_SHOWN:
        found.append(f"içerik eksik: ekranda {shown} nesne görünüyor, en az {MIN_SHOWN} görünür nesne gerekli "
                     "(her vektör/nicelik ayrı nesne)")
    if int(verdict.get("labels") or 0) < MIN_LABELS or not verdict.get("texts"):
        found.append("içerik eksik: görünür yazı etiketi yok; canvas'a ctx.fillText ile yaz, "
                     "THREE.CanvasTexture + THREE.Sprite ile sahneye ekle (prompt'taki makeLabel örneği)")
    return found


def render_page(js: str, title: str, seconds: int, *, offline: bool = False) -> str:
    seconds = max(MIN_SECONDS, min(MAX_SECONDS, int(seconds)))
    safe_title = title.replace("<", "").replace(">", "").replace("&", "")
    page = SHELL.read_text()
    if offline:
        # Keep the built-in artifact usable after download and when an embedded browser blocks the CDN.
        # The vendored MIT-licensed CJS build has no require() dependencies; only its exports object is needed.
        library = SHELL.parent / "vendor"
        vendor = (library / "three.cjs").read_text(encoding="utf-8").replace("</", "<\\/")
        license_text = (library / "LICENSE").read_text(encoding="utf-8")
        page = page.replace('import * as THREE from "three";',
                            "const THREE = (() => { const exports = {};\n/*\n" + license_text +
                            "\n*/\n" + vendor + "\nreturn exports; })();", 1)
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


MIN_SENTENCE_WORDS = 5


def _explanation(text: str) -> str:
    """Prose before the first code block (the prompt asks for the explanation first)."""
    return re.split(r"```", text or "", maxsplit=1)[0].split("Sahne kaydedildi:")[0].strip()


def check_explanation(text: str, topic: str = "") -> list[str]:
    """Honest check only: report what is missing, never invent or patch the model's answer. The test is
    structural (at least one real sentence before the code); whether the physics/math is right is not
    guessed from keywords: synonyms ("bileşke türevi" for "zincir kuralı") failed it, nonsense passed it."""
    sentences = re.split(r"[.!?;:\n]+", _explanation(text))
    if not any(len(re.findall(r"[^\W\d_]{2,}", s)) >= MIN_SENTENCE_WORDS for s in sentences):
        return ["eksik: kod bloğundan önce anlamlı bir açıklama cümlesi yok"]
    return []


# Built-in, deliberately narrow geometry example. Radius is measured in the base plane;
# height is perpendicular from its center to the apex. No model-generated code enters this scene.
CONE_EXAMPLE = """
let coneCamera;
let coneAim;
function makeLabel(THREE, text, color) {
  const canvas = document.createElement("canvas");
  canvas.width = 512; canvas.height = 128;
  const ctx = canvas.getContext("2d");
  ctx.font = "bold 72px sans-serif"; ctx.fillStyle = color; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText(text, 256, 64);
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({map: new THREE.CanvasTexture(canvas), transparent: true}));
  sprite.scale.set(2.4, 0.6, 1);
  return sprite;
}
function buildScene(THREE, scene, camera, renderer) {
  const baseRadius = 2;
  const height = 4;
  const center = new THREE.Vector3(0, 0, 0);
  const cone = new THREE.Mesh(
    new THREE.ConeGeometry(baseRadius, height, 64, 1, true),
    new THREE.MeshStandardMaterial({color: 0x4978ff, transparent: true, opacity: 0.51, side: THREE.DoubleSide})
  );
  cone.position.y = height / 2;
  scene.add(cone);
  const edge = new THREE.Mesh(
    new THREE.TorusGeometry(baseRadius, 0.045, 10, 72),
    new THREE.MeshBasicMaterial({color: 0x84c3ff})
  );
  edge.rotation.x = Math.PI / 2;
  scene.add(edge);
  scene.add(new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), center, baseRadius, 0xffd560, 0.29, 0.16));
  scene.add(new THREE.ArrowHelper(new THREE.Vector3(0, 1, 0), center, height, 0xff776f, 0.36, 0.20));
  const radiusLabel = makeLabel(THREE, "yarıçap r", "#ffd560");
  radiusLabel.position.set(baseRadius / 2, -0.45, 0);
  scene.add(radiusLabel);
  const heightLabel = makeLabel(THREE, "yükseklik h", "#ff776f");
  heightLabel.position.set(-1.4, height / 2, 0);
  scene.add(heightLabel);
  const light = new THREE.DirectionalLight(0xffffff, 2);
  light.position.set(4, 6, 5);
  scene.add(light);
  scene.add(new THREE.HemisphereLight(0xcfe6ff, 0x191c31, 1.6));
  scene.background = new THREE.Color(0x101a31);
  coneCamera = camera;
  coneAim = new THREE.Vector3(0, 1.65, 0);
  update(0);
}
function update(t) {
  const angle = 0.52 + Math.sin(t * 0.42) * 0.38;
  coneCamera.position.set(12 * Math.sin(angle), 5.8, 12 * Math.cos(angle));
  coneCamera.lookAt(coneAim);
}
"""


# Show the fixed example a=(2,0,0), b=(0,2,0), a×b=(0,0,4), to scale.
# Use an oblique orbit to keep the base plane and its normal visible simultaneously.
CROSS_PRODUCT_EXAMPLE = CONE_EXAMPLE[CONE_EXAMPLE.index("function makeLabel"):CONE_EXAMPLE.index("function buildScene")] + """
let view, aim;
function buildScene(THREE, scene, camera) {
  scene.background = new THREE.Color(0x101a31);
  const origin = new THREE.Vector3(0, 0, 0);
  const a = new THREE.Vector3(2, 0, 0);
  const b = new THREE.Vector3(0, 2, 0);
  const c = a.clone().cross(b);
  function arrow(vec, name, color, labelAt) {
    const dir = vec.clone().normalize();
    const arrow = new THREE.ArrowHelper(dir, origin, vec.length(), color, 0.32, 0.20);
    arrow.line.visible = false;
    scene.add(arrow);
    const length = vec.length() - 0.29;
    const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.031, 0.031, length, 12),
                                 new THREE.MeshBasicMaterial({color}));
    shaft.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
    shaft.position.copy(dir).multiplyScalar(length / 2);
    scene.add(shaft);
    const label = makeLabel(THREE, name, "#" + color.toString(16));
    label.position.copy(labelAt);
    scene.add(label);
  }
  arrow(a, "a = (2,0,0)", 0xffc85f, new THREE.Vector3(2.2, -0.55, 0));
  arrow(b, "b = (0,2,0)", 0x5ee6b0, new THREE.Vector3(0, 2.6, 0));
  arrow(c, "a × b = (0,0,4)", 0x85c7ff, new THREE.Vector3(0.22, -0.58, 3.8));
  const square = new THREE.Mesh(new THREE.PlaneGeometry(2, 2),
    new THREE.MeshBasicMaterial({color: 0x6c88ee, opacity: 0.26, transparent: true, side: THREE.DoubleSide}));
  square.position.set(1, 1, 0);
  scene.add(square);
  view = camera;
  aim = new THREE.Vector3(0.7, 0.8, 1.65);
  update(0);
}
function update(t) {
  const angle = 0.82 + 0.16 * Math.sin(t * 0.34);
  view.position.set(13 * Math.sin(angle), 7.3, 13 * Math.cos(angle));
  view.lookAt(aim);
}
"""


def _cross_example_for(topic: str) -> bool:
    q = _duration(topic.lower())[0]
    q = re.sub(r"\b(?:3\s*[bd]|1080\s*[x×]\s*1920)\b", "", q)
    # Do not replace requested custom math, different vectors or dot-product comparisons with this demo.
    if re.search(r"skal[eâ]r|noktasal|iç çarp|dot product|karma|üçlü|karşılaştır|verdiğim|önceki|=|\d", q):
        return False
    return bool(re.search(r"vekt[öo]r(?:el)?\s+çarp[ıi]m|cross product", q))


def _cone_example_for(topic: str) -> bool:
    q = topic.lower()
    return ("koni" in q and "taban" in q and "yüksekli" in q
            and not re.search(r"\d+\s*(?:mm|cm|metre|m)\b", q))


def built_in_scene(out, sources: dict, context: dict) -> bool:
    topic = sources.get("konu", "")
    original = str(context.get("sentence") or context.get("task") or "")
    if _cross_example_for(topic) and _cross_example_for(original):
        out.text = ("Sarı a ve yeşil b aynı düzlemde; mavi a × b oku ikisine de dik. "
                    "Bu örnekte a × b = (0, 0, 4). Yönü sağ el kuralı, uzunluğu ise "
                    "a ve b'nin oluşturduğu karenin alanı (2 × 2 = 4) verir.")
        _save_scene(out, {**sources, "konu": "Vektörel çarpım"}, context, CROSS_PRODUCT_EXAMPLE, offline=True)
        return True
    if not _cone_example_for(topic) or not _cone_example_for(original):
        return False
    out.text = ("Sarı ok, tabanın merkezinden kenarına uzanan yarıçapı gösterir. "
                "Mercan renkli ok, taban merkezinden tepeye çıkan dik yüksekliği gösterir.")
    _save_scene(out, {**sources, "konu": "Koninin tabanı ve yüksekliği"}, context, CONE_EXAMPLE, offline=True)
    return True


def after_run(out, sources: dict, context: dict) -> None:
    js = extract_scene_js(out.text)
    if js is None:
        out.errors.append("sahne kodu bulunamadı: yanıtta ```js bloğu yok")
        return
    _save_scene(out, sources, context, js)


def _save_scene(out, sources: dict, context: dict, js: str, *, offline: bool = False) -> None:
    topic = sources.get("konu") or "sahne"
    out.errors.extend(check_explanation(out.text, sources.get("konu") or ""))
    findings = check_scene_js(js)
    if findings:
        out.errors.extend(findings)
        return
    page = render_page(js, topic, int(sources.get("sure") or DEFAULT_SECONDS), offline=offline)
    folder = Path(context.get("office_dir") or REPO_ROOT) / "outbox" / "scenes"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{_slug(topic)}.html"
    path.write_text(page, encoding="utf-8")
    out.saved_scene = f"outbox/scenes/{path.name}"
    out.text = f"{out.text.rstrip()}\n\nSahne kaydedildi: {path.name}"
