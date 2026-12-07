import pytest
from pathlib import Path

from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent


def test_gather_adds_code_computed_grand_total(store, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["quota-watch"])
    fake = {"claude": {"input_tokens": 2_000_000_000, "output_tokens": 100_000_000, "dosya": 3},
            "codex": {"input_tokens": 40_000_000, "output_tokens": 6_261_041, "dosya": 1},
            "gemini": {"durum": "kayıt yok"}}
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: fake)
    src = tools.gather("token", {"store": store})
    assert "Genel toplam: 2.146.261.041" in src["cli"].splitlines()


def test_no_total_line_when_no_records(store, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["quota-watch"])
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: {"claude": {"durum": "kayıt yok"}})
    src = tools.gather("token", {"store": store})
    assert "Genel toplam" not in src["cli"]


def test_prompt_uses_total_line_verbatim():
    text = (ROOT / "agents" / "quota-watch" / "prompt.md").read_text()
    assert "Genel toplam" in text and "kendin toplama" in text


@pytest.mark.parametrize("bad", [None, "abc", "12a", 1.5])
def test_unreadable_value_marks_total_missing(bad, store, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["quota-watch"])
    fake = {"claude": {"input_tokens": bad, "output_tokens": 5},
            "codex": {"input_tokens": 1000, "output_tokens": 0}}
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: fake)
    lines = tools.gather("token", {"store": store})["cli"].splitlines()
    assert lines[-1] == "Genel toplam: eksik (okunamayan alan var)"
    assert not any(ln.startswith("Genel toplam:") and ln[-1].isdigit() for ln in lines)


def test_turkish_thousands_text_is_read(store, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["quota-watch"])
    fake = {"claude": {"input_tokens": "1.234.567", "output_tokens": 5},
            "codex": {"input_tokens": 1000, "output_tokens": "1.234.567"}}
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: fake)
    assert tools.gather("token", {"store": store})["cli"].splitlines()[-1] == "Genel toplam: 2.470.139"
