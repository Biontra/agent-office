import re
from pathlib import Path

import pytest
import yaml

from office.config import load_agents, load_office
from office.models import PROVIDER_KEYS, is_local, provider_of

ROOT = Path(__file__).resolve().parent.parent
TWELVE = {"physics-partner", "week-tracker", "project-watch", "course-librarian", "planner", "quota-watch",
          "recording-notes", "subscriptions", "inbox", "quality-gate", "video-editor", "threejs-explainer"}
COMPANIES = (  # fixed in the test on purpose: a new model must be added here knowingly
    ("gpt-oss", "OpenAI"), ("gemini", "Google"), ("gemma", "Google"), ("tutar-qwen", "Alibaba"), ("qwen", "Alibaba"),
    ("llama", "Meta"), ("command", "Cohere"), ("deepseek", "DeepSeek"), ("mistral", "Mistral"), ("nemotron", "NVIDIA"), ("ernie", "Baidu"),
)
CARD_HEADINGS = ("What it does", "Model", "Tools", "Permissions", "Proactive", "Example tasks", "Known limits")


def company(model: str) -> str:
    name = model.split("/", 1)[1]
    for needle, firm in COMPANIES:
        if needle in name:
            return firm
    pytest.fail(f"firma tablosunda yok: {model}")


def default_models() -> list[str]:
    office = load_office(ROOT / "office.yaml")
    agents = load_agents(ROOT / "agents")
    return [office["secretary"]["model"], *(a.model for a in agents.values())]


def test_twelve_specialists_enabled():
    assert set(load_agents(ROOT / "agents")) == TWELVE  # handoff_only physics-partner is included


def test_model_diversity():
    models = default_models()
    assert len(set(models)) >= 10
    assert len({provider_of(m) for m in models}) >= 6
    firms = [company(m) for m in models]
    top = max(firms.count(f) for f in set(firms))
    assert top / len(firms) <= 0.40
    assert any(is_local(m) for m in models)
    assert len({provider_of(m) for m in models if provider_of(m) in PROVIDER_KEYS}) >= 2


def test_every_agent_has_card_trigger_integration():
    for name, spec in load_agents(ROOT / "agents").items():
        card = ROOT / "docs" / "agents" / f"{name}.md"
        assert card.exists(), f"{name}: kart yok"
        text = card.read_text()
        for heading in CARD_HEADINGS:
            assert re.search(rf"(?m)^(#+\s*|\*\*){re.escape(heading)}\b", text), f"{name}: '{heading}' yok"
        assert spec.triggers, f"{name}: tetik yok"


def test_sensitive_agents_local_only():
    agents = load_agents(ROOT / "agents")
    sensitive = {n for n, a in agents.items() if a.sensitive}
    assert sensitive == {"inbox", "subscriptions"}
    for name in sensitive:
        assert all(is_local(m) for m in agents[name].chain), name
        raw = yaml.safe_load((ROOT / "agents" / name / "agent.yaml").read_text())
        assert all(m.startswith("ollama/") for m in [raw["model"], *raw.get("fallback", [])])


def test_memory_personal_data_is_gitignored():
    import subprocess
    for name in ("calendar.ics", "heavy.lock", "office.db", "office.db-wal", "courses.db-shm",
                 "transcripts/a.txt", "notes/x/y.md"):
        res = subprocess.run(["git", "check-ignore", "-q", f"memory/{name}"], cwd=ROOT)
        assert res.returncode == 0, f"memory/{name} is not ignored"
    assert subprocess.run(["git", "check-ignore", "-q", "memory/.gitkeep"], cwd=ROOT).returncode == 1
