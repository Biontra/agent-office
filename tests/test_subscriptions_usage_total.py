import pytest
from pathlib import Path

from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent


def test_gather_adds_code_computed_grand_total(tmp_path, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["subscriptions"])
    fake = {"claude": {"input_tokens": 2_000_000_000, "output_tokens": 100_000_000, "dosya": 3},
            "codex": {"input_tokens": 40_000_000, "output_tokens": 6_261_041, "dosya": 1},
            "gemini": {"durum": "kayıt yok"}}
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: fake)
    src = tools.gather("token", {"env": {"STATEMENT_DIR": str(tmp_path), "INBOX_DIR": str(tmp_path)}})
    assert "Genel toplam: 2.146.261.041" in src["kullanim"].splitlines()


def test_no_total_line_when_no_records(tmp_path, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["subscriptions"])
    fake = {"claude": {"durum": "kayıt yok"}, "codex": {"durum": "kayıt yok"}}
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: fake)
    src = tools.gather("token", {"env": {"STATEMENT_DIR": str(tmp_path), "INBOX_DIR": str(tmp_path)}})
    assert src["kullanim"].splitlines() == ["Dönem: son 7 gün", "claude: durum kayıt yok", "codex: durum kayıt yok"]


@pytest.mark.parametrize("bad", [None, "abc", "12a", 1.5])
def test_unreadable_value_marks_total_missing(bad, tmp_path, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["subscriptions"])
    fake = {"claude": {"input_tokens": bad, "output_tokens": 5},
            "codex": {"input_tokens": 1000, "output_tokens": 0}}
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: fake)
    lines = tools.gather("token", {"env": {"STATEMENT_DIR": str(tmp_path), "INBOX_DIR": str(tmp_path)}})["kullanim"].splitlines()
    assert lines[-1] == "Genel toplam: eksik (okunamayan alan var)"
    assert not any(ln.startswith("Genel toplam:") and ln[-1].isdigit() for ln in lines)


def test_turkish_thousands_text_is_read(tmp_path, monkeypatch):
    tools = load_tools(load_agents(ROOT / "agents")["subscriptions"])
    fake = {"claude": {"input_tokens": "1.234.567", "output_tokens": 5},
            "codex": {"input_tokens": 1000, "output_tokens": "1.234.567"}}
    monkeypatch.setattr(tools, "cli_usage", lambda since, roots=None: fake)
    assert tools.gather("token", {"env": {"STATEMENT_DIR": str(tmp_path), "INBOX_DIR": str(tmp_path)}})["kullanim"].splitlines()[-1] == "Genel toplam: 2.470.139"
