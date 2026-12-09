from pathlib import Path

from office.agent_runner import run_agent
from office.config import AgentSpec, load_agents
from office.skills import load_skills, skills_for
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / "agents"
SKILLS = ROOT / "skills"


def make_call(text="tamam"):
    seen = []

    def call(model, messages, **kw):
        seen.append(messages)
        return fake_response(text)

    return call, seen


def test_load_skills_reads_frontmatter():
    skills = load_skills(SKILLS)
    assert {"haftalik-rapor", "mail-uslubu", "sokratik-sorgu"} <= set(skills)
    weekly = skills["haftalik-rapor"]
    assert "haftalık" in weekly.when and "rapor" in weekly.when
    assert weekly.body.strip() and weekly.description


def test_skills_for_case_and_turkish_i_insensitive():
    skills = load_skills(SKILLS)
    found = skills_for("HAFTALIK RAPOR çıkar", ["haftalik-rapor"], skills)
    assert [s.name for s in found] == ["haftalik-rapor"]
    found = skills_for("HAFTALIK Rapor", ["haftalik-rapor"], skills)
    assert [s.name for s in found] == ["haftalik-rapor"]


def test_skill_loaded_only_when_needed(store):
    spec = load_agents(AGENTS)["project-watch"]
    assert spec.skills == ["haftalik-rapor"]
    call, seen = make_call()
    out = run_agent(spec, "repoların durumu", {}, store=store, task_id="t", call=call)
    assert out.skills_used == []
    assert "## Skill:" not in seen[0][0]["content"]

    call, seen = make_call()
    out = run_agent(spec, "haftalık rapor çıkar", {}, store=store, task_id="t", call=call)
    assert out.skills_used == ["haftalik-rapor"]
    system = seen[0][0]["content"]
    body = load_skills(SKILLS)["haftalik-rapor"].body.strip()
    assert "## Skill: haftalik-rapor\n" + body in system


def test_skill_not_listed_in_agent_not_loaded(store):
    spec = load_agents(AGENTS)["project-watch"]
    call, seen = make_call()
    out = run_agent(spec, "mail taslağı", {}, store=store, task_id="t", call=call)
    assert out.skills_used == []
    assert "## Skill:" not in seen[0][0]["content"]


def test_missing_skill_name_ignored(store):
    spec = AgentSpec(name="x", role="rol", model="ollama/echo", skills=["yok"])
    call, seen = make_call()
    out = run_agent(spec, "haftalık rapor", {}, store=store, task_id="t", call=call)
    assert out.skills_used == [] and "## Skill:" not in seen[0][0]["content"]


def test_skills_come_after_preferences(store):
    store.add_preference("Kısa yaz")
    spec = load_agents(AGENTS)["project-watch"]
    call, seen = make_call()
    run_agent(spec, "haftalık rapor", {}, store=store, task_id="t", call=call)
    system = seen[0][0]["content"]
    assert system.index("Kullanıcının kalıcı tercihleri:") < system.index("## Skill:")


def test_handoff_only_default_and_yaml(tmp_path):
    assert AgentSpec(name="a", role="r", model="m").handoff_only is False
    d = tmp_path / "a"
    d.mkdir()
    (d / "agent.yaml").write_text("role: r\nmodel: m\nhandoff_only: true\nskills: [mail-uslubu]\n")
    spec = load_agents(tmp_path)["a"]
    assert spec.handoff_only is True and spec.skills == ["mail-uslubu"]


def test_no_long_dashes_in_skills():
    for path in SKILLS.glob("*/SKILL.md"):
        text = path.read_text()
        assert "—" not in text and "–" not in text, path
