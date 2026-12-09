import shutil
from pathlib import Path

import pytest

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent

GOOD_JS = """
let cube;
function buildScene(THREE, scene, camera, renderer) {
  cube = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshNormalMaterial());
  scene.add(cube);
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
    assert spec.fallback == ["gemini/gemini-flash-lite-latest", "ollama/qwen3:4b-instruct"]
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
    out = _run(spec, tmp_path, store, f"```js\n{GOOD_JS}\n```")
    assert out.errors == []
    files = list((tmp_path / "outbox" / "scenes").glob("*.html"))
    assert len(files) == 1 and str(files[0]) in out.text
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
function buildScene(THREE, s, c, r) { c.position.z = 3; }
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
