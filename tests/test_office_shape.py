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
    # 9 Ara karari: ana modellerin hepsi bulut; her anahtarli bulut saglayici en az bir ajanin ana modeli
    assert {provider_of(m) for m in models} == set(PROVIDER_KEYS)
    firms = [company(m) for m in models]
    top = max(firms.count(f) for f in set(firms))
    assert top / len(firms) <= 0.40
    assert not any(is_local(m) for m in models)
    # yerel model ana model degil ama yedekte durur: bulut + yerel ile en az 6 saglayici zincirlerde
    chains = [m for a in load_agents(ROOT / "agents").values() for m in a.chain]
    assert any(is_local(m) for m in chains) and len({provider_of(m) for m in chains}) >= 6


def test_every_agent_has_card_trigger_integration():
    for name, spec in load_agents(ROOT / "agents").items():
        card = ROOT / "docs" / "agents" / f"{name}.md"
        assert card.exists(), f"{name}: kart yok"
        text = card.read_text()
        for heading in CARD_HEADINGS:
            assert re.search(rf"(?m)^(#+\s*|\*\*){re.escape(heading)}\b", text), f"{name}: '{heading}' yok"
        assert spec.triggers, f"{name}: tetik yok"


def test_mail_agents_strong_cloud_no_small_main_model():
    # 9 Ara karari: "dusuk versiyon yok", mail zaten Google'in -> inbox/subscriptions bulut, sensitive: false
    agents = load_agents(ROOT / "agents")
    assert {n for n, a in agents.items() if a.sensitive} == set()
    for name in ("inbox", "subscriptions"):
        raw = yaml.safe_load((ROOT / "agents" / name / "agent.yaml").read_text())
        assert raw["sensitive"] is False and raw["model"] == "gemini/gemini-3.5-flash", name
        assert raw["fallback"][-1] == "ollama/qwen3:8b", name  # internet yoksa son halka yerel
    for name, a in agents.items():
        assert not is_local(a.model), name
        assert not re.search(r"[:\-]([34])b\b", a.model), name  # hicbir ajanin ana modeli 4b/3b degil


def test_memory_personal_data_is_gitignored():
    import subprocess
    for name in ("calendar.ics", "heavy.lock", "office.db", "office.db-wal", "courses.db-shm",
                 "transcripts/a.txt", "notes/x/y.md"):
        res = subprocess.run(["git", "check-ignore", "-q", f"memory/{name}"], cwd=ROOT)
        assert res.returncode == 0, f"memory/{name} is not ignored"
    assert subprocess.run(["git", "check-ignore", "-q", "memory/.gitkeep"], cwd=ROOT).returncode == 1
