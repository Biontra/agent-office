"""r7: every broken agent folder is skipped (not only a bad name) in the secretary, the scheduler, the MCP
server and the panel; a skipped folder is told to the user; enabled accepts only clear values; repeated steps
keep their labels in the merge and in "Kim ne yaptı"; a preference sentence never opens an approval."""
import asyncio
import logging
from datetime import datetime
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from office import secretary as S
from office.config import load_agents
from office.store import Store
from tests.test_secretary import ENV, FakeModels, make_office, remember, route

ROOT = Path(__file__).resolve().parent.parent

BROKEN = {
    "yaml-bozuk": "role: [\n",
    "kok-liste": "- a\n- b\n",
    "kok-skalar": "sadece yazi\n",
    "role-yok": "model: groq/x\n",
    "model-yok": "role: r\n",
    "hassas-bulut": "role: r\nmodel: groq/x\nsensitive: true\n",
    "araclar-sayi": "role: r\nmodel: groq/x\ntools: 5\n",
    "enabled-belirsiz": "role: r\nmodel: groq/x\nenabled: belki\n",
}


def _folder(office, folder, body):
    d = office / "agents" / folder
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text(body)
    (d / "prompt.md").write_text(f"AJAN {folder}")
    return d


# 1) lenient load skips every broken folder, strict still raises
@pytest.mark.parametrize("folder", list(BROKEN))
def test_lenient_skips_every_load_error(tmp_path, caplog, folder):
    office = make_office(tmp_path, agents=("inbox",))
    _folder(office, folder, BROKEN[folder])
    skipped: list[str] = []
    with caplog.at_level(logging.WARNING):
        agents = load_agents(office / "agents", skipped=skipped)
    assert list(agents) == ["inbox"]
    assert len(skipped) == 1 and folder in skipped[0]
    assert skipped[0].folder == folder and skipped[0].reason
    assert folder in caplog.text


@pytest.mark.parametrize("folder", list(BROKEN))
def test_strict_still_raises(tmp_path, folder):
    office = make_office(tmp_path, agents=("inbox",))
    _folder(office, folder, BROKEN[folder])
    with pytest.raises((ValueError, TypeError, yaml.YAMLError)):
        load_agents(office / "agents")


def _bad_office(tmp_path):
    office = make_office(tmp_path, agents=("inbox", "b"))
    _folder(office, "yaml-bozuk", BROKEN["yaml-bozuk"])
    _folder(office, "role-yok", BROKEN["role-yok"])
    return office


def test_handle_survives_broken_yaml(tmp_path):
    office = _bad_office(tmp_path)
    fake = FakeModels(route(("b", "t")))
    reply = S.handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert fake.agents_run() == ["b"] and "Birleşik cevap." in reply.text


def test_tick_survives_broken_yaml(tmp_path):
    from office.scheduler import tick
    office = _bad_office(tmp_path)
    runs = tick(datetime(2026, 12, 7, 9, 0), office_dir=office, store=Store(tmp_path / "s.db"),
                notifier=lambda **kw: None, env={})
    assert runs == []


def test_mcp_survives_broken_yaml(tmp_path):
    from types import SimpleNamespace

    from office.mcp_server import _has_sensitive
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    _folder(office, "yaml-bozuk", BROKEN["yaml-bozuk"])
    assert _has_sensitive(SimpleNamespace(outputs=[SimpleNamespace(agent="s")]), office) is True
    assert _has_sensitive(SimpleNamespace(outputs=[SimpleNamespace(agent="a")]), office) is False


def test_mcp_tool_call_survives_broken_yaml(tmp_path):
    from office.mcp_server import build_server
    office = _bad_office(tmp_path)
    srv = build_server(office, handler=lambda c, **k: S.handle(c, call=FakeModels(route(("b", "u"))),
                                                               env=ENV, **k))
    res = asyncio.run(srv.call_tool("sekretere_gorev_ver", {"cumle": "x"}))
    assert "Birleşik cevap." in str(res)


# 2) panel
def _client(office):
    from ui.app import create_app
    return TestClient(create_app(office_dir=office, handler=lambda s, **k: None, load_env=False),
                      raise_server_exceptions=False)


def test_panel_agents_lists_skipped(tmp_path):
    office = _bad_office(tmp_path)
    r = _client(office).get("/agents")
    assert r.status_code == 200
    body = r.json()
    assert sorted(a["name"] for a in body["agents"]) == ["b", "inbox"]
    folders = {s["folder"]: s["reason"] for s in body["skipped"]}
    assert set(folders) == {"yaml-bozuk", "role-yok"} and all(folders.values())


def test_panel_trigger_survives_and_skipped_is_4xx(tmp_path, monkeypatch):
    import ui.app as ui_app
    from office.agent_runner import AgentOutput
    office = _bad_office(tmp_path)
    monkeypatch.setattr(ui_app, "run_agent", lambda spec, *a, **k: AgentOutput(spec.name, "ok"))
    c = _client(office)
    assert c.post("/triggers/b/run").status_code == 200
    for name in ("yaml-bozuk", "role-yok", "ghost"):
        r = c.post(f"/triggers/{name}/run")
        assert 400 <= r.status_code < 500, (name, r.status_code)
    assert "atlan" in c.post("/triggers/yaml-bozuk/run").json()["detail"]


def test_index_shows_skipped_line():
    html = (ROOT / "ui" / "index.html").read_text()
    assert "atlanan klasör: " in html and ".skipped" in html


# 3) the skipped folder is told to the user
def test_reply_tells_skipped_folder(tmp_path):
    office = make_office(tmp_path, agents=("b",))
    _folder(office, "yaml-bozuk", BROKEN["yaml-bozuk"])
    reply = S.handle("x", office_dir=office, call=FakeModels(route(("b", "t"))), env=ENV, handoff=False)
    last = reply.text.splitlines()[-1]
    assert last.startswith("- atlanan ajan klasörü: yaml-bozuk (") and last.endswith(")")


def test_reply_skipped_name_is_shown_safely(tmp_path):
    office = make_office(tmp_path, agents=("b",))
    _folder(office, "Kötü Ad", "role: r\nmodel: groq/x\n")
    reply = S.handle("x", office_dir=office, call=FakeModels(route(("b", "t"))), env=ENV, handoff=False)
    lines = [ln for ln in reply.text.splitlines() if ln.startswith("- atlanan ajan klasörü:")]
    assert lines == [f"- atlanan ajan klasörü: {S._shown_name('Kötü Ad')} ({lines[0].split('(', 1)[1]}"]
    assert '"K\\xf6t\\xfc Ad"' in lines[0]


def test_reply_has_no_skipped_line_when_all_load(tmp_path):
    office = make_office(tmp_path, agents=("b",))
    reply = S.handle("x", office_dir=office, call=FakeModels(route(("b", "t"))), env=ENV, handoff=False)
    assert "atlanan ajan klasörü" not in reply.text


# 4) enabled values
@pytest.mark.parametrize("value", ["'false'", "'False '", "'no'", "'0'", "false", "' NO'"])
def test_enabled_text_false_is_off(tmp_path, value):
    office = make_office(tmp_path, agents=("inbox",))
    _folder(office, "kapali", f"role: r\nmodel: groq/x\nenabled: {value}\n")
    skipped: list[str] = []
    assert list(load_agents(office / "agents", skipped=skipped)) == ["inbox"] and skipped == []
    assert list(load_agents(office / "agents")) == ["inbox"]


@pytest.mark.parametrize("value", ["'true'", "'Yes'", "'1'", "true", "' TRUE '"])
def test_enabled_text_true_is_on(tmp_path, value):
    office = make_office(tmp_path, agents=("inbox",))
    _folder(office, "acik", f"role: r\nmodel: groq/x\nenabled: {value}\n")
    assert sorted(load_agents(office / "agents")) == ["acik", "inbox"]


@pytest.mark.parametrize("value", ["'belki'", "2", "''", "[x]"])
def test_enabled_other_value_is_broken(tmp_path, value):
    office = make_office(tmp_path, agents=("inbox",))
    _folder(office, "garip", f"role: r\nmodel: groq/x\nenabled: {value}\n")
    skipped: list[str] = []
    assert list(load_agents(office / "agents", skipped=skipped)) == ["inbox"]
    assert len(skipped) == 1 and skipped[0].folder == "garip"
    with pytest.raises(ValueError):
        load_agents(office / "agents")


# 5) labels in the merge input and in "Kim ne yaptı"
def test_repeated_step_labels_in_merge_and_who(tmp_path):
    office = make_office(tmp_path, agents=("b", "c"))
    n = {"b": 0}

    def text(ag):
        if ag == "b":
            n["b"] += 1
            return f"b koşu {n['b']} yaptı"
        return "c yaptı"

    fake = FakeModels(route(("b", "t1"), ("c", "t2"), ("b", "t3")), agent_text=text)
    reply = S.handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    merge_user = next(u for k, _, u in fake.log if k == "merge")
    assert 'agent:b#1' in merge_user and 'agent:b#2' in merge_user and 'agent:c' in merge_user
    assert 'agent:b"' not in merge_user
    lines = reply.text.splitlines()
    assert "- b#1: b koşu 1 yaptı" in lines and "- b#2: b koşu 2 yaptı" in lines and "- c: c yaptı" in lines


def test_single_step_label_stays_plain(tmp_path):
    office = make_office(tmp_path, agents=("b",))
    reply = S.handle("x", office_dir=office, call=FakeModels(route(("b", "t"))), env=ENV, handoff=False)
    assert "- b: tamam" in reply.text.splitlines()


def test_merge_fallback_uses_labels(tmp_path):
    from office.agent_runner import AgentOutput
    from office.models import NoModelAvailable

    def boom(*a, **k):
        raise NoModelAvailable(["groq/x"], [], [], [])

    outs = [AgentOutput("b", "bir"), AgentOutput("b", "iki")]
    text, failed = S._merge("x", outs, ["groq/x"], store=Store(tmp_path / "s.db"), task_id="t",
                            call=boom, env=ENV)
    assert failed and "b#1:\nbir" in text and "b#2:\niki" in text


# 6) a preference sentence with "sil" never opens an approval, even when the agent is unknown
def test_remember_unknown_agent_cancels_sentence_approval(tmp_path):
    office = make_office(tmp_path, agents=("inbox", "b"))
    store = Store(office / "memory" / "office.db")
    old = store.add_approval("eski", "b", "mail_delete", {}, "eski onay", "user")
    reply = S.handle("tüm mailleri sil tercihimi ghost ajanına kaydet", office_dir=office,
                     call=FakeModels(remember("silme tercihi", "ghost")), env=ENV, handoff=False)
    assert "Onayını bekliyor" not in reply.text and "hangi uzman" in reply.text
    assert reply.pending_approvals == []
    assert [a["id"] for a in store.approvals()] == [old]  # the earlier approval is untouched
    assert [a["id"] for a in store.approvals("cancelled")] != []
