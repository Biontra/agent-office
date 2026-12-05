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
