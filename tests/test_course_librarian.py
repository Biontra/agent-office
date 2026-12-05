import json
import shutil
from pathlib import Path

import pytest

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from office.heavy import HEAVY_LOCK
from office.mcp_client import McpUnavailable
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "courses"


@pytest.fixture
def spec():
    return load_agents(ROOT / "agents")["course-librarian"]


@pytest.fixture
def mod(spec):
    return load_tools(spec)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    d = tmp_path / "courses"
    shutil.copytree(EXAMPLES, d)
    monkeypatch.setenv("COURSE_DIR", str(d))
    monkeypatch.setenv("COURSE_DB", str(tmp_path / "courses.db"))
    return d


def test_card_values(spec):
    assert spec.model == "cohere/command-r-08-2024"
    assert spec.fallback == ["gemini/gemini-flash-lite-latest", "ollama/qwen3:4b"]
    assert not spec.sensitive
    assert any(t.startswith("event: new_file:") for t in spec.triggers)


def test_heavy_lock_is_a_lock():
    assert HEAVY_LOCK.acquire(blocking=False)
    HEAVY_LOCK.release()


def test_gather_finds_page_via_mcp(mod, monkeypatch):
    monkeypatch.setattr(mod, "call_tool", lambda *a, **k: "[FILE] FENS111_Lecture_3.txt\n[FILE] MATH101_Week_5.txt\n[DIR] x")
    src = mod.gather("Newton üçüncü yasa nedir?", {"preferences": []})
    assert src["mcp"] == "filesystem"
    assert "FENS111_Lecture_3.txt s.3" in src["sayfalar"]
    assert json.loads(src["hits_json"])[0]["page"] == 3


def test_falls_back_when_mcp_unavailable(mod, monkeypatch):
    def down(*a, **k):
        raise McpUnavailable("filesystem", "kapalı")

    monkeypatch.setattr(mod, "call_tool", down)
    src = mod.gather("Newton üçüncü yasa nedir?", {"preferences": []})
    assert src["mcp"] == "MCP kapalı: filesystem"
    assert "FENS111_Lecture_3.txt" in src["sayfalar"]


def test_postcheck_flags_bad_citation(mod):
    sources = {"hits_json": json.dumps([{"file": "FENS111_Lecture_3.txt", "page": 3, "snippet": "x"}])}
    assert mod.postcheck("FENS111_Lecture_3.txt s.3", sources) == []
    assert mod.postcheck("FENS111_Lecture_3.txt s.8", sources) == ["kaynakta yok: s.8"]


def test_runner_appends_postcheck_errors(spec, store, mod, monkeypatch):
    monkeypatch.setattr(mod, "call_tool", lambda *a, **k: "[FILE] FENS111_Lecture_3.txt")
    import office.agent_runner as runner
    monkeypatch.setattr(runner, "load_tools", lambda s: mod)
    out = run_agent(spec, "Newton üçüncü yasa", {}, store=store, task_id="t",
                    call=lambda *a, **k: fake_response("Bkz. FENS111_Lecture_3.txt s.7"))
    assert "kaynakta yok: s.7" in out.errors


def test_trigger_run_skips_model(spec, store, mod, monkeypatch):
    monkeypatch.setattr(mod, "call_tool", lambda *a, **k: "[FILE] FENS111_Lecture_3.txt\n[FILE] MATH101_Week_5.txt")
    import office.agent_runner as runner
    monkeypatch.setattr(runner, "load_tools", lambda s: mod)

    def boom(*a, **k):
        raise AssertionError("model must not be called")

    out = run_agent(spec, "yeni dosya", {"trigger": "new_file:x"}, store=store, task_id="t", call=boom)
    assert out.text.endswith("yeni sayfa") and out.text.split()[0].isdigit() and int(out.text.split()[0]) > 0
    assert out.errors == []
