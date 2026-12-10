import pytest

from office.config import load_agents, load_office


def write_agent(root, name, body):
    d = root / name
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text(body)
    return d


def test_load_agents_skips_disabled(tmp_path):
    write_agent(tmp_path, "a", "role: r\nmodel: ollama/x\nenabled: true\n")
    write_agent(tmp_path, "b", "role: r\nmodel: ollama/x\nenabled: false\n")
    agents = load_agents(tmp_path)
    assert list(agents) == ["a"]
    a = agents["a"]
    assert a.name == "a" and a.fallback == [] and a.sensitive is False and a.dir == tmp_path / "a"


def test_load_agents_missing_field_raises(tmp_path):
    write_agent(tmp_path, "x", "role: r\n")
    with pytest.raises(ValueError, match="x: model eksik"):
        load_agents(tmp_path)


def test_load_office_reads_yaml(tmp_path):
    p = tmp_path / "office.yaml"
    p.write_text("budget_usd_month: 5\nsecretary: {model: m, fallback: [f]}\n")
    assert load_office(p)["secretary"]["fallback"] == ["f"]


def test_sensitive_agent_cloud_model_rejected(tmp_path):
    write_agent(tmp_path, "inbox", "role: r\nmodel: ollama/llama3.2:3b\nfallback: [groq/x]\nsensitive: true\n")
    with pytest.raises(ValueError, match="inbox: hassas ajan yalnız yerel model kullanır"):
        load_agents(tmp_path)


def test_sensitive_agent_local_chain_accepted(tmp_path):
    write_agent(tmp_path, "ok", "role: r\nmodel: ollama/a\nfallback: [ollama/b]\nsensitive: true\n")
    agents = load_agents(tmp_path)
    assert agents["ok"].sensitive is True and agents["ok"].chain == ["ollama/a", "ollama/b"]


def test_optional_shared_gemini_applies_only_to_existing_cloud_agents(tmp_path, monkeypatch):
    cloud = write_agent(tmp_path, "project-watch", "role: r\nmodel: groq/old\nfallback: [ollama/old]\n")
    write_agent(tmp_path, "private", "role: r\nmodel: ollama/private\nsensitive: true\n")
    write_agent(tmp_path, "offline", "role: r\nmodel: ollama/other\n")
    write_agent(tmp_path, "disabled", "role: r\nmodel: groq/old\nenabled: false\n")
    monkeypatch.setenv("OFFICE_SHARED_GEMINI_MODEL", "gemini/gemini-flash-lite-latest")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert load_agents(tmp_path)["project-watch"].model == "groq/old"
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-not-used")
    effective = load_agents(tmp_path)
    assert "disabled" not in effective
    assert effective["project-watch"].chain == ["gemini/gemini-flash-lite-latest"]
    assert effective["private"].chain == ["ollama/private"]
    assert effective["offline"].chain == ["ollama/other"]
    assert "groq/old" in (cloud / "agent.yaml").read_text()
