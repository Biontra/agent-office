"""r9: the scheduler survives a broken secretary.triggers and hides an unknown agent's text (fail closed);
agent.yaml list fields refuse empty items; a wrong-typed required field is reported as a type error."""

import logging
from datetime import datetime
from types import SimpleNamespace as N

import pytest
import yaml

from office.config import load_agents
from office.scheduler import SENSITIVE_BODY, tick
from office.store import Store
from tests.test_secretary import make_office

NOW = datetime(2026, 12, 7, 9, 0)


def _office(tmp_path, sec_triggers=None):
    (tmp_path / "o").mkdir()
    off = make_office(tmp_path / "o", agents=("a", "gizli"), sensitive=("gizli",))
    (off / "agents" / "a" / "agent.yaml").write_text("role: r\nmodel: groq/a\ntriggers: ['cron: * * * * *']\n")
    if sec_triggers is not None:
        o = yaml.safe_load((off / "office.yaml").read_text()) or {}
        o["secretary"] = {**(o.get("secretary") or {}), "triggers": sec_triggers}
        (off / "office.yaml").write_text(yaml.safe_dump(o))
    return off


def _tick(tmp_path, off, outputs=(), text="brif"):
    ran, notes, briefs = [], [], []
    store = Store(tmp_path / "s.db")

    def runner(spec, *a, **k):
        ran.append(spec.name)
        return N(agent=spec.name, text="ok", pending_approvals=[], sources=[])

    def secretary(*a, **k):
        briefs.append(1)
        return N(outputs=[N(agent=x) for x in outputs], text=text, task_id="t")

    runs = tick(NOW, office_dir=off, store=store, runner=runner, secretary=secretary,
                notifier=lambda **kw: notes.append(kw), env={})
    return runs, ran, notes, briefs


# G1: broken secretary.triggers never crash tick, valid ones still run, bad ones are logged
@pytest.mark.parametrize("bad", [5, None, {"cron": "x"}])
def test_g1_non_text_secretary_trigger_is_skipped_and_logged(tmp_path, caplog, bad):
    off = _office(tmp_path, [bad, "cron: * * * * *"])
    with caplog.at_level(logging.WARNING, logger="office.scheduler"):
        runs, ran, notes, briefs = _tick(tmp_path, off)
    assert "a" in ran  # other agents still run
    assert briefs == [1]  # the valid trigger still runs the briefing
    assert not any("zamanlayıcı hatası" in (n.get("body") or "") for n in notes)
    assert [r.agent for r in runs].count("secretary") == 1
    msgs = [r.getMessage() for r in caplog.records if "secretary.triggers" in r.getMessage()]
    assert len(msgs) == 1, msgs


def test_g1_bad_trigger_logged_once_across_ticks(tmp_path, caplog):
    off = _office(tmp_path, [5])
    with caplog.at_level(logging.WARNING, logger="office.scheduler"):
        _tick(tmp_path, off)
        _tick(tmp_path, off)
    msgs = [r.getMessage() for r in caplog.records if "secretary.triggers" in r.getMessage()]
    assert len(msgs) == 1, msgs


def test_g1_single_string_is_one_trigger(tmp_path):
    off = _office(tmp_path, "cron: * * * * *")
    runs, ran, notes, briefs = _tick(tmp_path, off)
    assert briefs == [1]
    assert [r.trigger for r in runs if r.agent == "secretary"] == ["cron: * * * * *"]


def test_g1_non_list_triggers_is_logged_not_crash(tmp_path, caplog):
    off = _office(tmp_path, {"cron": "* * * * *"})
    with caplog.at_level(logging.WARNING, logger="office.scheduler"):
        runs, ran, notes, briefs = _tick(tmp_path, off)
    assert "a" in ran and briefs == []
    assert any("secretary.triggers" in r.getMessage() for r in caplog.records)


def test_g1_parse_trigger_error_is_contained(tmp_path, monkeypatch):
    import office.scheduler as S

    def boom(raw, env=None):
        raise RuntimeError("x")
    off = _office(tmp_path, ["cron: * * * * *"])
    real = S.parse_trigger
    calls = {"n": 0}

    def maybe_boom(raw, env=None):
        # agent triggers go through parse_trigger too; break only the secretary's call
        calls["n"] += 1
        if calls["n"] > 1:
            boom(raw)
        return real(raw, env)
    monkeypatch.setattr(S, "parse_trigger", maybe_boom)
    runs, ran, notes, briefs = _tick(tmp_path, off)  # must not raise
    assert "a" in ran


# G2: an agent missing from specs counts as sensitive (fail closed)
def test_g2_unknown_agent_output_is_hidden(tmp_path):
    off = _office(tmp_path, ["cron: * * * * *"])
    p = off / "agents" / "gizli" / "agent.yaml"
    p.write_text(p.read_text() + "tools: web\n")  # folder broken at tick time -> skipped
    runs, ran, notes, briefs = _tick(tmp_path, off, outputs=("gizli",), text="GIZLI MAIL ICERIGI")
    sec = [n for n in notes if n.get("title") == "secretary"]
    assert sec and all("GIZLI" not in (n.get("body") or "") for n in sec)
    assert sec[0]["body"] == SENSITIVE_BODY


def test_g2_sensitive_agent_output_is_hidden(tmp_path):
    off = _office(tmp_path, ["cron: * * * * *"])
    runs, ran, notes, briefs = _tick(tmp_path, off, outputs=("gizli",), text="GIZLI MAIL ICERIGI")
    sec = [n for n in notes if n.get("title") == "secretary"]
    assert sec and sec[0]["body"] == SENSITIVE_BODY


def test_g2_normal_agent_output_is_shown(tmp_path):
    off = _office(tmp_path, ["cron: * * * * *"])
    runs, ran, notes, briefs = _tick(tmp_path, off, outputs=("a",), text="normal brif")
    sec = [n for n in notes if n.get("title") == "secretary"]
    assert sec and "normal brif" in sec[0]["body"]


# G3: empty or blank list items are refused, the reason names the field
def _one(tmp_path, text, strict=False):
    d = tmp_path / "agents" / "x"
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text(text)
    if strict:
        return load_agents(tmp_path / "agents")
    skipped: list[str] = []
    agents = load_agents(tmp_path / "agents", skipped=skipped)
    return agents, skipped


@pytest.mark.parametrize("field", ["fallback", "tools", "needs_approval", "skills", "triggers"])
@pytest.mark.parametrize("item", ["''", "'   '"])
def test_g3_blank_list_item_skips_folder(tmp_path, field, item):
    agents, skipped = _one(tmp_path, f"role: r\nmodel: groq/x\n{field}: [{item}]\n")
    assert agents == {} and len(skipped) == 1 and skipped[0].folder == "x"
    assert field in skipped[0].reason and field in str(skipped[0])


def test_g3_blank_list_item_strict_raises(tmp_path):
    with pytest.raises(ValueError, match="fallback"):
        _one(tmp_path, "role: r\nmodel: groq/x\nfallback: ['']\n", strict=True)


def test_g3_nonblank_list_still_loads(tmp_path):
    agents, skipped = _one(tmp_path, "role: r\nmodel: groq/x\nfallback: [groq/y]\n")
    assert skipped == [] and agents["x"].chain == ["groq/x", "groq/y"]


# G4: wrong type is "türü hatalı", absent/None is "eksik"
@pytest.mark.parametrize("text,field", [
    ("name: 5\nrole: r\nmodel: groq/x\n", "name"),
    ("role: no\nmodel: groq/x\n", "role"),
    ("role: 0\nmodel: groq/x\n", "role"),
    ("role: []\nmodel: groq/x\n", "role"),
    ("role: r\nmodel: 7\n", "model"),
])
def test_g4_wrong_type_is_type_error(tmp_path, text, field):
    agents, skipped = _one(tmp_path, text)
    assert agents == {} and len(skipped) == 1
    reason = skipped[0].reason
    assert field in reason and "türü hatalı" in reason and "metin" in reason, reason
    assert "eksik" not in reason and "geçersiz ajan adı" not in reason


@pytest.mark.parametrize("text", ["model: groq/x\n", "role:\nmodel: groq/x\n", "role: null\nmodel: groq/x\n"])
def test_g4_absent_or_none_is_missing(tmp_path, text):
    agents, skipped = _one(tmp_path, text)
    assert agents == {} and len(skipped) == 1 and skipped[0].reason == "role eksik"
