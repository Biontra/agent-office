import asyncio
import json
from types import SimpleNamespace

from mcp.shared.memory import create_connected_server_and_client_session

from office.mcp_server import build_server
from office.store import Store


def _run(server, fn):
    async def go():
        async with create_connected_server_and_client_session(server) as client:
            return await fn(client)
    return asyncio.run(go())


def _text(result) -> str:
    return result.content[0].text


def _setup(tmp_path):
    (tmp_path / "office.yaml").write_text("db_path: office.db\n")
    return Store(tmp_path / "office.db")


def test_tool_list(tmp_path):
    server = build_server(tmp_path, handler=lambda s, **kw: SimpleNamespace(text="x"))
    tools = _run(server, lambda c: c.list_tools())
    assert {t.name for t in tools.tools} == {"sekretere_gorev_ver", "bekleyen_onaylar"}


def test_task_goes_to_secretary(tmp_path):
    seen = []

    def fake(sentence, **kw):
        seen.append((sentence, kw.get("office_dir")))
        return SimpleNamespace(text="Cuma'ya 2 iş kaldı.")

    server = build_server(tmp_path, handler=fake)
    res = _run(server, lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": "Cuma teslimine ne kaldı?"}))
    assert _text(res) == "Cuma'ya 2 iş kaldı."
    assert seen == [("Cuma teslimine ne kaldı?", tmp_path)]


def test_pending_approvals_have_no_payload(tmp_path):
    store = _setup(tmp_path)
    store.add_approval("t1", "secretary", "send_email", {"gizli": "icerik"}, "Mail gidecek", "user")
    server = build_server(tmp_path, handler=lambda s, **kw: SimpleNamespace(text="x"))
    res = _run(server, lambda c: c.call_tool("bekleyen_onaylar", {}))
    rows = [json.loads(b.text) for b in res.content]
    assert len(rows) == 1
    assert "payload" not in rows[0]
    assert set(rows[0]) == {"id", "action", "agent", "reason"}
    assert rows[0]["action"] == "send_email"
    assert "icerik" not in _text(res)


def test_empty_sentence_rejected(tmp_path):
    calls = []
    server = build_server(tmp_path, handler=lambda s, **kw: calls.append(s))
    for s in ("", "   \n"):
        res = _run(server, lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": s}))
        assert _text(res) == "Boş görev verilemez."
    assert calls == []


def test_handler_runs_off_event_loop_thread(tmp_path):
    import threading
    seen = {}

    def fake(sentence, **kw):
        seen["handler"] = threading.current_thread().ident
        return SimpleNamespace(text="ok")

    async def go(client):
        seen["loop"] = threading.current_thread().ident
        return await client.call_tool("sekretere_gorev_ver", {"cumle": "merhaba"})

    res = _run(build_server(tmp_path, handler=fake), go)
    assert _text(res) == "ok"
    assert seen["handler"] != seen["loop"]


def test_handler_error_gives_short_message(tmp_path):
    def boom(sentence, **kw):
        raise RuntimeError("gizli ayrıntı")

    res = _run(build_server(tmp_path, handler=boom),
               lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": "merhaba"}))
    assert _text(res) == "Sekreter şu an cevap veremedi."
    assert "gizli" not in _text(res)


def _office_with_agents(tmp_path):
    _setup(tmp_path)
    for name, sensitive in (("inbox", True), ("planner", False)):
        d = tmp_path / "agents" / name
        d.mkdir(parents=True)
        (d / "agent.yaml").write_text(
            f"role: x\nmodel: ollama/qwen3:4b\nsensitive: {'true' if sensitive else 'false'}\n")


def test_sensitive_contribution_never_reaches_mcp_client(tmp_path):
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    reply = SimpleNamespace(text="Mentor'dan mail: gizli@example.com notu",
                            outputs=[AgentOutput(agent="inbox", text="gizli içerik")], task_id="t1")
    server = build_server(tmp_path, handler=lambda s, **kw: reply)
    res = _run(server, lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak"}))
    assert _text(res) == "Yeni sonuç hazır, panele bak."
    assert "gizli" not in _text(res)


def test_non_sensitive_reply_unchanged_over_mcp(tmp_path):
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    reply = SimpleNamespace(text="Plan hazır.", outputs=[AgentOutput(agent="planner", text="x")], task_id="t1")
    server = build_server(tmp_path, handler=lambda s, **kw: reply)
    res = _run(server, lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": "planla"}))
    assert _text(res) == "Plan hazır."
