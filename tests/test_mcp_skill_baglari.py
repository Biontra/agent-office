"""agent.yaml MCP bildirimleri koddaki gerçek çağrılarla, skills alanı modele giden prompt'la eşleşir."""

import ast
from pathlib import Path

import pytest
import yaml

from office.agent_runner import run_agent
from office.config import load_agents
from office.skills import load_skills
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / "agents"
SKILLS = ROOT / "skills"
SERVERS = set(yaml.safe_load((ROOT / "mcp" / "servers.yaml").read_text()))


def _called(agent_dir: Path) -> set[str]:
    path = agent_dir / "tools.py"
    if not path.exists():
        return set()
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "call_tool"
                and len(node.args) > 1 and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[1], ast.Constant)):
            found.add((node.args[0].value, node.args[1].value))
    return found


def _declared(agent_dir: Path) -> set[str]:
    tools = (yaml.safe_load((agent_dir / "agent.yaml").read_text()) or {}).get("tools") or []
    return {tuple(t.split(".", 1)) for t in tools if t.split(".")[0] in SERVERS}


AGENT_DIRS = sorted(p for p in AGENTS.iterdir() if (p / "agent.yaml").exists())


@pytest.mark.parametrize("d", AGENT_DIRS, ids=lambda p: p.name)
def test_declared_mcp_equals_called_mcp(d):
    declared, called = _declared(d), _called(d)
    assert {srv for srv, _ in declared} == {srv for srv, _ in called}  # same servers
    assert called <= declared, f"çağrılıp bildirilmeyen: {called - declared}"
    assert declared <= called, f"bildirilip kodda çağrılmayan: {declared - called}"


def test_every_server_is_used_by_some_agent():
    used = {server for d in AGENT_DIRS for server, _ in _declared(d)}
    assert SERVERS - used == set()


def _marker(skill: str) -> str:
    return load_skills(SKILLS)[skill].body.splitlines()[0]


TASKS = {"haftalik-rapor": "haftalık rapor çıkar", "mail-uslubu": "mail taslağı hazırla"}
WITH_SKILLS = [(n, s) for n, spec in load_agents(AGENTS).items() for s in spec.skills if s in TASKS]


@pytest.mark.parametrize("name,skill", WITH_SKILLS)
def test_skill_text_reaches_model_prompt(store, name, skill):
    spec = load_agents(AGENTS)[name]
    seen = []

    def call(model, messages, **kw):
        seen.append(messages[0]["content"])
        return fake_response("tamam")

    run_agent(spec, TASKS[skill], {}, store=store, task_id="t", call=call, sources_override={})
    assert seen and seen[0].count(_marker(skill)) == 1


@pytest.mark.parametrize("name", [n for n, s in load_agents(AGENTS).items() if not s.skills])
def test_agent_without_skills_has_no_skill_text(store, name):
    spec = load_agents(AGENTS)[name]
    seen = []

    def call(model, messages, **kw):
        seen.append(messages[0]["content"])
        return fake_response("tamam")

    run_agent(spec, "haftalık rapor mail taslağı sokratik", {}, store=store, task_id="t", call=call,
              sources_override={})
    assert seen and "## Skill:" not in seen[0]


def test_physics_partner_skill_exactly_once(store, monkeypatch):
    from office.agent_runner import load_tools
    tools = load_tools(load_agents(AGENTS)["physics-partner"])
    seen = []

    def call(model, messages, **kw):
        seen.append(messages[0]["content"])
        return fake_response("{}")

    monkeypatch.setenv("PHYSICS_DIR", str(ROOT / "examples" / "physics"))
    tools.take_turn("Dünya dönüyor", {}, store=store, task_id="t", call=call)
    assert seen and seen[0].count(_marker("sokratik-sorgu")) == 1
