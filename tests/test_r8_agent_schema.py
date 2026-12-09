"""r8: agent.yaml is checked field by field against one type table; a folder that breaks it is skipped
(lenient) or raises (strict), never loaded. One yes/no reader for enabled/sensitive/handoff_only. The MCP
server hides output of an agent it cannot find. A remember plan with an empty answer still cancels the
sentence's approvals. A non-string trigger never reaches the scheduler."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from office import secretary as S
from office.config import load_agents
from office.store import Store
from tests.test_r7_office_safety import _client, _folder
from tests.test_secretary import ENV, FakeModels, make_office, remember, route

BAD_TYPES = {
    "model-sayi": ("role: r\nmodel: 5\n", "model"),
    "role-liste": ("role: [a]\nmodel: groq/x\n", "role"),
    "tools-metin": ("role: r\nmodel: groq/x\ntools: web\n", "tools"),
    "triggers-sayi": ("role: r\nmodel: groq/x\ntriggers: [5]\n", "triggers"),
    "fallback-metin": ("role: r\nmodel: groq/x\nfallback: ollama/x\n", "fallback"),
    "skills-sozluk": ("role: r\nmodel: groq/x\nskills: {a: 1}\n", "skills"),
    "onay-ic-liste": ("role: r\nmodel: groq/x\nneeds_approval: [[send]]\n", "needs_approval"),
    "hassas-belirsiz": ("role: r\nmodel: ollama/x\nsensitive: belki\n", "sensitive"),
    "hassas-iki": ("role: r\nmodel: ollama/x\nsensitive: 2\n", "sensitive"),
    "devir-liste": ("role: r\nmodel: groq/x\nhandoff_only: [x]\n", "handoff_only"),
}


def _office(tmp_path, folder):
    office = make_office(tmp_path, agents=("inbox", "b"))
    _folder(office, folder, BAD_TYPES[folder][0])
    return office


# 1) + 2) the type table: lenient skips with the field name, strict raises, nothing is loaded
@pytest.mark.parametrize("folder", list(BAD_TYPES))
def test_bad_type_is_skipped_with_field_name(tmp_path, folder):
    office = _office(tmp_path, folder)
    skipped: list[str] = []
    agents = load_agents(office / "agents", skipped=skipped)
    assert sorted(agents) == ["b", "inbox"]
    assert len(skipped) == 1 and skipped[0].folder == folder
    field = BAD_TYPES[folder][1]
    assert field in skipped[0].reason and field in str(skipped[0])


@pytest.mark.parametrize("folder", list(BAD_TYPES))
def test_bad_type_strict_raises(tmp_path, folder):
    office = _office(tmp_path, folder)
    with pytest.raises(ValueError):
        load_agents(office / "agents")


def test_tools_string_is_never_split_into_letters(tmp_path):
    office = _office(tmp_path, "tools-metin")
    agents = load_agents(office / "agents", skipped=[])
    assert "tools-metin" not in agents
    assert all(t != "w" for spec in agents.values() for t in spec.tools)


@pytest.mark.parametrize("folder", list(BAD_TYPES))
def test_handle_survives_bad_type(tmp_path, folder):
    office = _office(tmp_path, folder)
    fake = FakeModels(route(("b", "t")))
    reply = S.handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert fake.agents_run() == ["b"] and "Birleşik cevap." in reply.text
    assert folder in reply.text  # told to the user as a skipped folder


@pytest.mark.parametrize("folder", list(BAD_TYPES))
def test_panel_survives_bad_type(tmp_path, folder, monkeypatch):
    import ui.app as ui_app
    from office.agent_runner import AgentOutput
    office = _office(tmp_path, folder)
    monkeypatch.setattr(ui_app, "run_agent", lambda spec, *a, **k: AgentOutput(spec.name, "ok"))
    c = _client(office)
    assert c.get("/agents").status_code == 200
    assert c.post("/triggers/b/run").status_code == 200
    r = c.post(f"/triggers/{folder}/run")
    assert 400 <= r.status_code < 500, r.status_code


# 6) a non-string trigger never reaches parse_trigger: the tick runs the rest
def test_tick_survives_non_string_trigger(tmp_path):
    from office.scheduler import tick
    office = make_office(tmp_path, agents=("inbox",))
    _folder(office, "triggers-sayi", BAD_TYPES["triggers-sayi"][0])
    _folder(office, "triggers-sozluk", "role: r\nmodel: groq/x\ntriggers: [{cron: x}]\n")
    _folder(office, "saatli", "role: r\nmodel: groq/x\ntriggers: ['cron: * * * * *']\n")
    ran = []
    runs = tick(datetime(2026, 12, 7, 9, 0), office_dir=office, store=Store(tmp_path / "s.db"),
                runner=lambda spec, *a, **k: ran.append(spec.name) or SimpleNamespace(
                    agent=spec.name, text="ok", pending_approvals=[], sources=[]),
                secretary=lambda *a, **k: None, notifier=lambda **kw: None, env={})
    assert ran == ["saatli"]
    assert len(runs) == 1


# 3) one yes/no reader
def _one(tmp_path, body):
    tmp_path.mkdir(parents=True, exist_ok=True)
    office = make_office(tmp_path, agents=("inbox",))
    _folder(office, "x", body)
    skipped: list[str] = []
    agents = load_agents(office / "agents", skipped=skipped)
    return agents.get("x"), skipped


@pytest.mark.parametrize("value", ["'false'", "'no'", "'0'", "0", "false", "'hayır'", "'HAYIR'"])
def test_sensitive_text_false_is_off(tmp_path, value):
    spec, skipped = _one(tmp_path, f"role: r\nmodel: groq/x\nsensitive: {value}\n")
    assert skipped == [] and spec is not None and spec.sensitive is False


@pytest.mark.parametrize("value", ["'true'", "'yes'", "'1'", "1", "true", "'evet'", "' Evet '"])
def test_sensitive_text_true_is_on(tmp_path, value):
    spec, skipped = _one(tmp_path, f"role: r\nmodel: ollama/x\nsensitive: {value}\n")
    assert skipped == [] and spec is not None and spec.sensitive is True


@pytest.mark.parametrize("value", ["'false'", "'hayır'", "0", "false"])
def test_handoff_only_text_false_is_off(tmp_path, value):
    spec, skipped = _one(tmp_path, f"role: r\nmodel: groq/x\nhandoff_only: {value}\n")
    assert skipped == [] and spec is not None and spec.handoff_only is False


@pytest.mark.parametrize("value", ["'true'", "'evet'", "1"])
def test_handoff_only_text_true_is_on(tmp_path, value):
    spec, skipped = _one(tmp_path, f"role: r\nmodel: groq/x\nhandoff_only: {value}\n")
    assert skipped == [] and spec is not None and spec.handoff_only is True


def test_enabled_int_one_is_on_zero_is_off(tmp_path):
    spec, skipped = _one(tmp_path, "role: r\nmodel: groq/x\nenabled: 1\n")
    assert skipped == [] and spec is not None and spec.enabled is True
    spec, skipped = _one(tmp_path / "z", "role: r\nmodel: groq/x\nenabled: 0\n")
    assert skipped == [] and spec is None


@pytest.mark.parametrize("value", ["2", "'belki'", "1.0", "''", "[x]"])
def test_yes_no_other_values_skip_every_flag(tmp_path, value):
    for i, key in enumerate(("enabled", "sensitive", "handoff_only")):
        spec, skipped = _one(tmp_path / str(i), f"role: r\nmodel: ollama/x\n{key}: {value}\n")
        assert spec is None and len(skipped) == 1 and key in skipped[0].reason, (key, value)


def test_one_yes_no_reader_for_every_flag():
    import inspect

    from office import config
    src = inspect.getsource(config._load_one)
    assert "bool(" not in src  # bool("false") is True: no flag is read that way


# 4) MCP: an agent the server cannot find counts as sensitive
def test_mcp_hides_output_of_sensitive_agent_whose_folder_broke(tmp_path):
    from office.mcp_server import _has_sensitive
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    reply = SimpleNamespace(outputs=[SimpleNamespace(agent="s")])
    assert _has_sensitive(reply, office) is True
    (office / "agents" / "s" / "agent.yaml").write_text("role: r\nmodel: 5\nsensitive: true\n")
    assert _has_sensitive(reply, office) is True
    assert _has_sensitive(SimpleNamespace(outputs=[SimpleNamespace(agent="a")]), office) is False


def test_mcp_hides_output_of_unknown_agent(tmp_path):
    from office.mcp_server import _has_sensitive
    office = make_office(tmp_path, agents=("a",))
    assert _has_sensitive(SimpleNamespace(outputs=[SimpleNamespace(agent="ghost")]), office) is True


def test_mcp_tool_hides_text_when_folder_broke_after_run(tmp_path):
    import asyncio

    from office.agent_runner import AgentOutput
    from office.mcp_server import SENSITIVE_REPLY, build_server
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))

    def handler(c, **k):
        (office / "agents" / "s" / "agent.yaml").write_text("role: r\nmodel: ollama/s\nsensitive: true\ntools: 5\n")
        return S.OfficeReply("t", "GIZLI METIN", [AgentOutput("s", "GIZLI METIN")], [])

    srv = build_server(office, handler=handler)
    res = str(asyncio.run(srv.call_tool("sekretere_gorev_ver", {"cumle": "x"})))
    assert "GIZLI METIN" not in res and SENSITIVE_REPLY[:20] in res


# 5) remember with an empty answer: the sentence's keyword approvals are cancelled too
@pytest.mark.parametrize("answer", ["", "   ", None])
def test_remember_empty_answer_cancels_sentence_approval(tmp_path, answer):
    office = make_office(tmp_path, agents=("inbox", "b"))
    store = Store(office / "memory" / "office.db")
    old = store.add_approval("eski", "b", "mail_delete", {}, "eski onay", "user")
    reply = S.handle("tüm mailleri sil tercihimi kaydet", office_dir=office,
                     call=FakeModels(remember(answer, "b")), env=ENV, handoff=False)
    assert reply.pending_approvals == []
    assert "Onayını bekliyor" not in reply.text
    assert [a["id"] for a in store.approvals()] == [old]
    assert store.approvals("cancelled") != []


def test_valid_real_agents_still_load():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    skipped: list[str] = []
    agents = load_agents(root / "agents", skipped=skipped)
    assert skipped == [] and agents
