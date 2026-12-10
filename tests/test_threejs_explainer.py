import shutil
import subprocess
from pathlib import Path

import pytest

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent

# Smallest scene that passes the content rule: three visible objects and one canvas text label.
GOOD_JS = """
let cube;
function makeLabel(THREE, text) {
  const canvas = document.createElement("canvas");
  canvas.width = 256; canvas.height = 64;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff"; ctx.font = "40px sans-serif"; ctx.fillText(text, 8, 48);
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(canvas) }));
  sprite.scale.set(1, 0.25, 1);
  return sprite;
}
function buildScene(THREE, scene, camera, renderer) {
  cube = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshNormalMaterial());
  scene.add(cube);
  scene.add(new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, 0), 1.2, 0xffcc00));
  const label = makeLabel(THREE, "küp");
  label.position.set(0, 0.9, 0);
  scene.add(label);
  camera.position.z = 3;
}
function update(t) {
  cube.rotation.y = t;
}
"""


@pytest.fixture
def spec():
    return load_agents(ROOT / "agents")["threejs-explainer"]


@pytest.fixture
def mod(spec):
    return load_tools(spec)


def test_card_values(spec):
    assert spec.model == "openrouter/nvidia/nemotron-3.5-lightning:free"
    assert spec.fallback == ["gemini/gemini-3.6-flash", "ollama/qwen3:8b"]
    assert spec.skills == []
    assert spec.triggers == ["event: new_file:${COURSE_DIR:-examples/courses}"]


def test_extract_scene_js(mod):
    assert "buildScene" in mod.extract_scene_js(f"Sahne:\n```js\n{GOOD_JS}\n```\nbitti")
    assert mod.extract_scene_js("kod yok") is None


def test_check_accepts_valid_scene_js(mod):
    assert mod.check_scene_js(GOOD_JS) == []


def test_check_rejects_import_and_fetch(mod):
    js = GOOD_JS + '\nimport x from "https://unpkg.com/x.js";\nfetch("/x");\n'
    findings = mod.check_scene_js(js, run=lambda *a, **k: type("R", (), {"returncode": 0, "stderr": ""})())
    assert len(findings) >= 2
    assert any("import" in f for f in findings) and any("fetch" in f for f in findings)


def test_check_requires_build_and_update(mod):
    findings = mod.check_scene_js("let a = 1;")
    assert any("buildScene" in f for f in findings) and any("update" in f for f in findings)


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_check_rejects_syntax_error(mod):
    findings = mod.check_scene_js(GOOD_JS + "\nfunction broken( {\n")
    assert any("sözdizimi" in f for f in findings)


def test_render_page_has_pinned_three_and_record_button(mod):
    page = mod.render_page(GOOD_JS, "Dönen küp", 20)
    assert mod.THREE_URL in page and "MediaRecorder" in page and "Videoya kaydet" in page
    assert "1080" in page and "1920" in page
    import re
    urls = re.findall(r"https://[^\s\"'`]+", page)
    assert urls and all(u.startswith(mod.THREE_URL) for u in urls)
    assert "SCENE_SECONDS = 60" in mod.render_page(GOOD_JS, "x", 300)
    assert "SCENE_SECONDS = 10" in mod.render_page(GOOD_JS, "x", 1)
    assert "function buildScene" in page


def test_gather_topic_duration_and_course_note(mod, tmp_path):
    src = mod.gather("Newton'un üçüncü yasasını 30 saniyelik anlat", {"office_dir": str(tmp_path)})
    assert src["sure"] == "30" and "Newton" in src["konu"]
    assert mod.gather("kuvvet", {})["sure"] == "20"
    note = tmp_path / "FENS111_Lecture_3.txt"
    note.write_text("Kinematics of projectile motion\nsecond line\f page two")
    src = mod.gather("", {"office_dir": str(tmp_path), "trigger": "event: new_file:x", "new_files": [str(note)]})
    assert "Kinematics" in src["ders_notu"] and "page two" not in src["ders_notu"]
    assert src["konu"]


def _run(spec, tmp_path, store, reply):
    ctx = {"office_dir": str(tmp_path)}
    return run_agent(spec, "dönen küp anlat", ctx, store=store, task_id="t1",
                     call=lambda **k: fake_response(reply))


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_bad_scene_not_saved(spec, tmp_path, store):
    out = _run(spec, tmp_path, store, "```js\nfetch('/x'); function buildScene(){}\n```")
    assert out.errors
    assert not (tmp_path / "outbox" / "scenes").exists()


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_good_scene_saved_under_outbox(spec, tmp_path, store):
    out = _run(spec, tmp_path, store,
               f"Dönen küp, dönme hareketini tek bir nesne üzerinde gösterir. Küp y ekseninde zamanla döner.\n```js\n{GOOD_JS}\n```")
    assert out.errors == []
    files = list((tmp_path / "outbox" / "scenes").glob("*.html"))
    assert len(files) == 1 and files[0].name in out.text
    assert str(tmp_path) not in out.text and out.saved_scene == f"outbox/scenes/{files[0].name}"
    assert "function buildScene" in files[0].read_text()


@pytest.mark.parametrize("snippet", [
    "// </SCRIPT>", "const a = '</Script >';", "// <!-- x", "new WebSocket('x')", "navigator.sendBeacon('x')",
    "new EventSource('x')", "new Worker('x')", "sessionStorage.a", "indexedDB.open('x')", "document.cookie",
    "eval('1')", "new Function('1')", "img.src = '//evil.example/x'",
])
def test_check_rejects_breakout_and_network_apis(mod, snippet):
    ok = lambda *a, **k: type("R", (), {"returncode": 0, "stderr": ""})()
    assert mod.check_scene_js(GOOD_JS + "\n" + snippet + "\n", run=ok), snippet


def test_render_page_escapes_breakout_and_has_csp(mod):
    page = mod.render_page(GOOD_JS + "\nconst s = '</SCRIPT><!--';\n", "x", 20)
    assert page.count("</script>") == 2 and "</SCRIPT" not in page
    assert "<\\/SCRIPT" in page and "<\\!--" in page
    assert 'http-equiv="Content-Security-Policy"' in page
    assert "connect-src 'none'" in page and "default-src 'none'" in page


COLLIDING_JS = """
const canvas = null, scene = 1, camera = 2, renderer = 3, start = 4, frame = 5, fit = 6, stage = 7;
const fixed = 8, recorder = 9, TITLE = 10;
function buildScene(THREE, s, c, r) {
  s.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial()));
  s.add(new THREE.ArrowHelper(new THREE.Vector3(0, 1, 0), new THREE.Vector3(), 1, 0xffffff));
  const cv = document.createElement("canvas"); cv.getContext("2d").fillText("a", 0, 10);
  s.add(new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(cv) })));
  c.position.z = 3;
}
function update(t) {}
"""


def _node_check_module(page: str, tmp_path) -> int:
    import re
    import subprocess
    body = re.search(r'<script type="module">(.*?)</script>', page, re.S).group(1)
    f = tmp_path / "page.mjs"
    f.write_text(body)
    return subprocess.run(["node", "--check", str(f)], capture_output=True, text=True).returncode


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_model_names_cannot_collide_with_shell(mod, tmp_path):
    page = mod.render_page(COLLIDING_JS, "çakışma", 20)
    assert _node_check_module(page, tmp_path) == 0  # the rendered page really parses
    assert mod.check_scene_js(COLLIDING_JS) == []


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_check_runs_inside_the_page_wrapper(mod):
    # the model code is checked inside the same wrapper the page puts it in
    dup = GOOD_JS + "\nlet cube;\n"
    assert any("sözdizimi" in f for f in mod.check_scene_js(dup))


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_syntax_error_gets_one_repair_attempt(spec, tmp_path, store):
    calls = []
    good = f"Küpün dönüşü kameradan adım adım izlenebilir.\n```js\n{GOOD_JS}\n```"
    bad = good.replace("camera.position.z = 3;", "camera.position.z = ;")

    def call(**kwargs):
        calls.append(kwargs)
        return fake_response(bad if len(calls) == 1 else good)

    out = run_agent(spec, "Dönen küp animasyonu oluştur.", {"office_dir": str(tmp_path)},
                    store=store, task_id="repair", call=call)
    assert len(calls) == 2
    assert out.saved_scene and (tmp_path / out.saved_scene).is_file()
    assert not any("sözdizimi hatası" in error for error in out.errors)


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_cone_demo_does_not_depend_on_model_generated_scene(spec, tmp_path, store):
    def offline(**kwargs):
        pytest.fail("Hazır koni sahnesi için model çağrılmamalı.")

    out = run_agent(spec, "Koninin tabanını ve yüksekliğini gösteren Three.js sahnesi oluştur.",
                    {"office_dir": str(tmp_path)}, store=store, task_id="cone",
                    call=offline)
    assert out.saved_scene
    page = (tmp_path / out.saved_scene).read_text()
    assert "ConeGeometry" in page and "ArrowHelper" in page and "baseRadius" in page


# Black-page regressions seen in real chat output: these parse fine but throw (or draw nothing) on the first frame.
LOCAL_IN_UPDATE_JS = """
function buildScene(THREE, scene, camera, renderer) {
  const cube = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshNormalMaterial());
  scene.add(cube);
}
function update(t) { cube.rotation.y = t; }
"""
WRONG_API_JS = """
let arrow;
function buildScene(THREE, scene, camera, renderer) {
  arrow = new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(), 1, 0xffffff);
  scene.add(arrow);
}
function update(t) { arrow.update(t); }
"""
OWN_SCENE_JS = """
const myScene = new THREE.Scene();
const cube = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial());
myScene.add(cube);
function buildScene(THREE, scene, camera, renderer) {}
function update(t) { cube.rotation.x = t; }
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
@pytest.mark.parametrize("js, expected", [
    (LOCAL_IN_UPDATE_JS, "ReferenceError"),
    (WRONG_API_JS, "is not a function"),
    (OWN_SCENE_JS, "görünür nesne"),
])
def test_runtime_check_rejects_black_page_scenes(mod, js, expected):
    findings = mod.check_scene_js(js)
    assert any(f.startswith("çalışma hatası:") and expected in f for f in findings), findings


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_runtime_check_sees_no_host_objects(mod):
    js = GOOD_JS.replace("cube.rotation.y = t;", "cube.rotation.y = t; if (typeof process !== 'undefined') throw 1;")
    assert mod.check_scene_js(js) == []


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_runtime_error_gets_one_repair_attempt(spec, tmp_path, store):
    calls = []
    good = f"Küpün dönüşü kameradan adım adım izlenebilir.\n```js\n{GOOD_JS}\n```"
    bad = f"Küpün dönüşü kameradan adım adım izlenebilir.\n```js\n{LOCAL_IN_UPDATE_JS}\n```"

    def call(**kwargs):
        calls.append(kwargs)
        return fake_response(bad if len(calls) == 1 else good)

    out = run_agent(spec, "Dönen küp animasyonu oluştur.", {"office_dir": str(tmp_path)},
                    store=store, task_id="repair-run", call=call)
    assert len(calls) == 2
    assert "ReferenceError" in calls[1]["messages"][-1]["content"]
    assert out.saved_scene and (tmp_path / out.saved_scene).is_file()


# Gemini review (10 Ara): the runtime check must fail closed, and "passes the check but black" cases.
def test_runtime_check_fails_closed_when_checker_is_missing(mod, monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "RUNTIME_CHECK", tmp_path / "yok" / "scene_check.cjs")
    findings = mod.check_scene_js(GOOD_JS)
    assert any(f.startswith("çalışma hatası:") for f in findings), findings


@pytest.mark.parametrize("stdout, code", [("", 134), ("", 0), ("bozuk", 0), ('{"ok": true, "shown": 1}', 1)])
def test_runtime_check_fails_closed_on_crash_or_bad_output(mod, stdout, code):
    real = subprocess.run

    def run(cmd, **kw):
        if "--permission" in cmd:
            return type("R", (), {"returncode": code, "stdout": stdout, "stderr": "FATAL"})()
        return real(cmd, **kw)
    findings = mod.check_scene_js(GOOD_JS, run=run)
    assert any(f.startswith("çalışma hatası:") for f in findings), findings


def test_runtime_check_timeout_is_an_error(mod):
    real = subprocess.run

    def run(cmd, **kw):
        if "--permission" in cmd:
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        return real(cmd, **kw)
    assert any("süre sınırı" in f for f in mod.check_scene_js(GOOD_JS, run=run))


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_runtime_check_stops_infinite_loop(mod):
    js = GOOD_JS.replace("camera.position.z = 3;", "camera.position.z = 3; while (true) {}")
    findings = mod.check_scene_js(js)
    assert any("timed out" in f for f in findings), findings


HIDDEN_PARENT_JS = """
let g;
function buildScene(THREE, scene, camera, renderer) {
  g = new THREE.Group(); g.visible = false;
  g.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshNormalMaterial()));
  scene.add(g); camera.position.z = 3;
}
function update(t) { g.rotation.y = t; }
"""
BEYOND_FAR_JS = GOOD_JS.replace("camera.position.z = 3;", "camera.position.z = 3; scene.position.z = -500;")
BEHIND_CAMERA_JS = GOOD_JS.replace("camera.position.z = 3;", "camera.position.z = 3; scene.position.z = 10;")
NO_CAMERA_MOVE_JS = GOOD_JS.replace("camera.position.z = 3;", "")


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
@pytest.mark.parametrize("js", [HIDDEN_PARENT_JS, BEYOND_FAR_JS, BEHIND_CAMERA_JS])
def test_runtime_check_rejects_objects_the_camera_cannot_see(mod, js):
    assert any("görünür nesne" in f for f in mod.check_scene_js(js))


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_scene_without_camera_move_passes_with_shell_default(mod):
    assert mod.check_scene_js(NO_CAMERA_MOVE_JS) == []


def test_shell_adds_default_light_and_camera(mod):
    page = mod.render_page(GOOD_JS, "x", 10)
    head, tail = page.split("buildScene(THREE, scene, camera, renderer);", 1)
    assert "camera.position.set(0, 0, 5)" in head  # before buildScene: model may override it
    assert "isLight" in tail and "HemisphereLight" in tail  # only when the model added no light


# Browser acceptance (10 Ara): "vektör çarpımı 3D" passed the check but opened fully black. The model passed an
# Object3D as ArrowHelper's origin: position.copy(Object3D) gives undefined -> NaN world matrix, which the GPU
# drops but Frustum.intersectsObject reports as "inside" (every comparison with NaN is false). Its only other
# object, a plane lying in the xz plane, is seen edge-on from the default camera: zero pixels.
NAN_ORIGIN_JS = """
let a, b, c, basePlane;
function buildScene(THREE, scene, camera, renderer) {
  scene.add(new THREE.AmbientLight(0xffffff, 0.9));
  a = new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Object3D(), 1, 0xff0000); scene.add(a);
  b = new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Object3D(), 1, 0x00ff00); scene.add(b);
  c = new THREE.ArrowHelper(new THREE.Vector3(0, 0, 1), new THREE.Object3D(), 1, 0x0000ff); scene.add(c);
  basePlane = new THREE.Mesh(new THREE.PlaneGeometry(2, 2),
    new THREE.MeshBasicMaterial({ color: 0xffffff, opacity: 0.2, transparent: true }));
  basePlane.rotation.x = -Math.PI / 2;
  scene.add(basePlane);
}
function update(t) { b.setDirection(new THREE.Vector3(Math.cos(t / 20), Math.sin(t / 20), 0)); }
"""
EDGE_ON_PLANE_JS = """
let p;
function buildScene(THREE, scene, camera, renderer) {
  p = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ color: 0xffffff }));
  p.rotation.x = -Math.PI / 2;
  scene.add(p);
}
function update(t) {}
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
@pytest.mark.parametrize("js", [NAN_ORIGIN_JS, EDGE_ON_PLANE_JS])
def test_runtime_check_counts_only_objects_that_reach_pixels(mod, js):
    findings = mod.check_scene_js(js)
    assert any(f.startswith("çalışma hatası:") and "görünür nesne" in f for f in findings), findings


# Acceptance: "tork 3D" and two long physics sentences opened with 1-2 lines and no text at all.
BARE_JS = """
let rod;
function buildScene(THREE, scene, camera, renderer) {
  rod = new THREE.Mesh(new THREE.BoxGeometry(2, 0.1, 0.1), new THREE.MeshNormalMaterial());
  scene.add(rod);
  scene.add(new THREE.ArrowHelper(new THREE.Vector3(0, 1, 0), new THREE.Vector3(1, 0, 0), 1, 0xffcc00));
}
function update(t) { rod.rotation.z = t * 0.1; }
"""
NO_LABEL_JS = BARE_JS.replace("scene.add(rod);", "scene.add(rod); scene.add(new THREE.Mesh("
                              "new THREE.SphereGeometry(0.2), new THREE.MeshNormalMaterial()));")
UNWRITTEN_LABEL_JS = GOOD_JS.replace('ctx.fillText(text, 8, 48);', '')
TOO_FEW_JS = GOOD_JS.replace(
    'scene.add(new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, 0), 1.2, 0xffcc00));', '')


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
@pytest.mark.parametrize("js, expected", [
    (BARE_JS, "etiket"), (NO_LABEL_JS, "etiket"), (UNWRITTEN_LABEL_JS, "etiket"), (TOO_FEW_JS, "nesne"),
])
def test_content_rule_rejects_bare_scenes(mod, js, expected):
    findings = mod.check_scene_js(js)
    assert any(f.startswith("içerik eksik:") and expected in f for f in findings), findings


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_bare_scene_gets_one_repair_attempt(spec, tmp_path, store):
    calls = []
    text = "Tork, kuvvetin bir noktaya göre döndürme etkisidir ve N·m birimiyle ölçülür.\n```js\n{}\n```"

    def call(**kwargs):
        calls.append(kwargs)
        return fake_response(text.format(BARE_JS if len(calls) == 1 else GOOD_JS))

    out = run_agent(spec, "tork 3D", {"office_dir": str(tmp_path)}, store=store, task_id="bare", call=call)
    assert len(calls) == 2
    assert "içerik eksik" in calls[1]["messages"][-1]["content"]
    assert out.saved_scene and (tmp_path / out.saved_scene).is_file()


def test_prompt_shows_a_labelled_scene(spec):
    prompt = (ROOT / "agents" / "threejs-explainer" / "prompt.md").read_text()
    for needle in ("fillText", "CanvasTexture", "Sprite", "etiket", "new THREE.Vector3("):
        assert needle in prompt, needle


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_built_in_cone_scene_meets_the_content_rule(mod):
    assert mod.check_scene_js(mod.CONE_EXAMPLE) == []


# Dış inceleme (10 Ara): (1) CanvasTexture'lı Mesh etiketi haksız yere reddediliyordu; (2) görünmez malzemeli
# nesneler görünür nesne/etiket sayılıyordu.
PLANE_LABEL_JS = GOOD_JS.replace(
    "const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(canvas) }));\n"
    "  sprite.scale.set(1, 0.25, 1);\n  return sprite;",
    "const sprite = new THREE.Mesh(new THREE.PlaneGeometry(1, 0.25), new THREE.MeshBasicMaterial("
    "{ map: new THREE.CanvasTexture(canvas), transparent: true }));\n  return sprite;")


def _invisible(js):
    return js.replace("new THREE.MeshNormalMaterial()", "new THREE.MeshNormalMaterial({ opacity: 0, transparent: true })") \
             .replace("new THREE.CanvasTexture(canvas) }", "new THREE.CanvasTexture(canvas), opacity: 0, transparent: true }")


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_plane_with_canvas_texture_counts_as_label(mod):
    assert "PlaneGeometry" in PLANE_LABEL_JS
    assert mod.check_scene_js(PLANE_LABEL_JS) == []


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
@pytest.mark.parametrize("prop", ["opacity: 0", "opacity: 0.04", "opacity: 0, transparent: true",
                                  "visible: false", "colorWrite: false"])
def test_invisible_materials_do_not_count(mod, prop):
    key, _, val = prop.split(",")[0].partition(": ")
    js = GOOD_JS.replace("new THREE.MeshNormalMaterial()", "new THREE.MeshNormalMaterial({ %s })" % prop)
    js = js.replace("new THREE.CanvasTexture(canvas) }", "new THREE.CanvasTexture(canvas), %s }" % prop)
    arrow = "scene.add(new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, 0), 1.2, 0xffcc00));"
    assert arrow in js
    js = js.replace(arrow, "const ar = new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, 0), 1.2, "
                    "0xffcc00); ar.line.material.%s = %s; ar.cone.material.%s = %s; scene.add(ar);" % (key, val, key, val))
    if "transparent" in prop:
        js = js.replace("ar.line.material.opacity = 0;", "ar.line.material.opacity = 0; ar.line.material.transparent = true;")
    findings = mod.check_scene_js(js)
    assert any("görünür nesne" in f for f in findings), findings  # nothing left that draws pixels


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
@pytest.mark.parametrize("prop", ["opacity: 0", "opacity: 0.04", "opacity: 0, transparent: true",
                                  "visible: false", "colorWrite: false"])
def test_invisible_label_does_not_count(mod, prop):
    js = GOOD_JS.replace("new THREE.CanvasTexture(canvas) }", "new THREE.CanvasTexture(canvas), %s }" % prop)
    findings = mod.check_scene_js(js)
    assert any(f.startswith("içerik eksik:") and "etiket" in f for f in findings), findings


@pytest.mark.skipif(shutil.which("node") is None, reason="node yok")
def test_slightly_visible_opacity_still_counts(mod):
    assert mod.check_scene_js(GOOD_JS.replace("new THREE.MeshNormalMaterial()",
                                              "new THREE.MeshNormalMaterial({ opacity: 0.3, transparent: true })")) == []



def test_builtin_cross_product_does_not_replace_user_coordinates(mod):
    assert mod._cross_example_for("20 saniyelik vektör çarpımı 3B")
    assert not mod._cross_example_for("vektör çarpımı: 2 0 0 ile 0 3 0")
    assert not mod._cross_example_for("verdiğim iki vektörün vektörel çarpımını 3D çiz")


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js unavailable")
def test_canvas_labels_fit_film_frame_without_changing_scene_state(tmp_path):
    folder = ROOT / "agents/threejs-explainer"
    shell = (folder / "scene_shell.html").read_text()
    fit = shell.split("function fitSceneLabels", 1)[1].split("const fixed =", 1)[0]
    script = tmp_path / "fit-labels.cjs"
    script.write_text(
        "const THREE = require(process.argv[2]);\n"
        "const assert = require('node:assert/strict');\n"
        f"function fitSceneLabels{fit}\n"
        """
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(50, 1080/1920, 0.1, 100);
camera.position.set(0, 0, 5);
const parent = new THREE.Group();
parent.position.set(1, 0, 0);
parent.scale.set(2, 2, 2);
scene.add(parent);
const label = new THREE.Sprite(new THREE.SpriteMaterial({map:new THREE.CanvasTexture({})}));
label.position.set(-1.2, 1.05, 0);
label.scale.set(0.5, 0.15, 1);
parent.add(label);
const ordinary = new THREE.Sprite(new THREE.SpriteMaterial());
ordinary.position.x = 100;
scene.add(ordinary);
const oldPos = label.position.clone();
const oldScale = label.scale.clone();
const undo = fitSceneLabels(scene,camera);
const screen = label.getWorldPosition(new THREE.Vector3()).project(camera);
const size = label.getWorldScale(new THREE.Vector3());
assert.ok(Math.abs(screen.x) + size.x * camera.projectionMatrix.elements[0]/10 <= 0.941);
assert.ok(Math.abs(screen.y) + size.y * camera.projectionMatrix.elements[5]/10 <= 0.941);
assert.equal(ordinary.position.x, 100);
assert.equal(label.material.depthTest, false);
undo();
assert.ok(label.position.equals(oldPos));
assert.ok(label.scale.equals(oldScale));
assert.equal(label.material.depthTest, true);
"""
    )
    subprocess.run(["node", str(script), str(folder / "vendor/three.cjs")], check=True)
