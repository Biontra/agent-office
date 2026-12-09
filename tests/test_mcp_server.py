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
            f"role: x\nmodel: ollama/qwen3:4b-instruct\nsensitive: {'true' if sensitive else 'false'}\n")


def _sensitive_server(tmp_path):
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    reply = SimpleNamespace(text="Mentor'dan mail: gizli@example.com notu",
                            outputs=[AgentOutput(agent="inbox", text="gizli içerik")], task_id="t1")
    return build_server(tmp_path, handler=lambda s, **kw: reply)


def test_sensitive_result_hidden_by_default_over_mcp(tmp_path):
    res = _run(_sensitive_server(tmp_path), lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak"}))
    assert "göster" in _text(res) and "panele bak" not in _text(res)
    assert "gizli" not in _text(res)


def test_sensitive_result_shown_with_show_sensitive_true(tmp_path):
    res = _run(_sensitive_server(tmp_path), lambda c: c.call_tool(
        "sekretere_gorev_ver", {"cumle": "maillerime bak", "show_sensitive": True}))
    assert _text(res) == "Mentor'dan mail: gizli@example.com notu"


def test_tool_description_tells_claude_how_to_show(tmp_path):
    tools = _run(_sensitive_server(tmp_path), lambda c: c.list_tools())
    t = next(t for t in tools.tools if t.name == "sekretere_gorev_ver")
    assert "show_sensitive" in t.description and "göster" in t.description


def test_non_sensitive_reply_unchanged_over_mcp(tmp_path):
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    reply = SimpleNamespace(text="Plan hazır.", outputs=[AgentOutput(agent="planner", text="x")], task_id="t1")
    server = build_server(tmp_path, handler=lambda s, **kw: reply)
    res = _run(server, lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": "planla"}))
    assert _text(res) == "Plan hazır."


def test_show_sensitive_does_not_rerun_the_task(tmp_path):
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    calls = []

    def handler(sentence, **kw):
        calls.append(sentence)
        return SimpleNamespace(text="Mentor'dan mail: gizli@example.com notu",
                               outputs=[AgentOutput(agent="inbox", text="gizli içerik")], task_id="t1")

    server = build_server(tmp_path, handler=handler)

    async def go(c):
        a = await c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak"})
        b = await c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak", "show_sensitive": True})
        return a, b

    a, b = _run(server, go)
    assert "gizli" not in _text(a) and _text(b) == "Mentor'dan mail: gizli@example.com notu"
    assert calls == ["maillerime bak"]  # ikinci çağrıda görev yeniden çalışmadı


def test_show_sensitive_without_cached_result_runs_once_as_fallback(tmp_path):
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    calls = []

    def handler(sentence, **kw):
        calls.append(sentence)
        return SimpleNamespace(text="gizli metin", outputs=[AgentOutput(agent="inbox", text="x")], task_id="t")

    res = _run(build_server(tmp_path, handler=handler), lambda c: c.call_tool(
        "sekretere_gorev_ver", {"cumle": "yeni cümle", "show_sensitive": True}))
    assert _text(res) == "gizli metin" and calls == ["yeni cümle"]


def _counting_server(tmp_path, texts_sensitive):
    """handler her çağrıda sıradaki (metin, hassas mı) çiftini döner; çağrılar sayılır."""
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    calls = []

    def handler(sentence, **kw):
        text, sens = texts_sensitive[min(len(calls), len(texts_sensitive) - 1)]
        calls.append(sentence)
        agent = "inbox" if sens else "planner"
        return SimpleNamespace(text=text, outputs=[AgentOutput(agent=agent, text="x")], task_id="t")

    return build_server(tmp_path, handler=handler), calls


def _clock(monkeypatch):
    import office.mcp_server as m
    t = [1000.0]
    monkeypatch.setattr(m, "_now", lambda: t[0])
    return t


def test_cached_sensitive_result_used_within_15_minutes(tmp_path, monkeypatch):
    t = _clock(monkeypatch)
    server, calls = _counting_server(tmp_path, [("gizli 1", True), ("gizli 2", True)])

    async def go(c):
        await c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak"})
        t[0] += 14 * 60
        return await c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak", "show_sensitive": True})

    assert _text(_run(server, go)) == "gizli 1" and len(calls) == 1


def test_cached_sensitive_result_expires_after_15_minutes(tmp_path, monkeypatch):
    t = _clock(monkeypatch)
    server, calls = _counting_server(tmp_path, [("gizli 1", True), ("gizli 2", True)])

    async def go(c):
        await c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak"})
        t[0] += 16 * 60
        return await c.call_tool("sekretere_gorev_ver", {"cumle": "maillerime bak", "show_sensitive": True})

    assert _text(_run(server, go)) == "gizli 2" and len(calls) == 2  # eski kayıt kullanılmadı, görev yeniden çalıştı


def test_non_sensitive_new_result_drops_old_cache_entry(tmp_path):
    server, calls = _counting_server(tmp_path, [("gizli eski", True), ("Plan hazır.", False), ("yeni", False)])

    async def go(c):
        await c.call_tool("sekretere_gorev_ver", {"cumle": "bak"})
        b = await c.call_tool("sekretere_gorev_ver", {"cumle": "bak"})
        s = await c.call_tool("sekretere_gorev_ver", {"cumle": "bak", "show_sensitive": True})
        return b, s

    b, s = _run(server, go)
    assert _text(b) == "Plan hazır."
    assert _text(s) == "yeni" and len(calls) == 3  # eski hassas kayıt silindi, "göster" bayat metni vermedi


def test_has_sensitive_fails_closed_when_agents_cannot_load(tmp_path, monkeypatch):
    import office.mcp_server as m
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("bozuk")

    monkeypatch.setattr(m, "load_agents", boom)
    reply = SimpleNamespace(text="t", outputs=[AgentOutput(agent="planner", text="x")])
    assert m._has_sensitive(reply, tmp_path) is True


def test_unknown_agent_output_counts_as_sensitive_over_mcp(tmp_path):
    from office.agent_runner import AgentOutput
    _office_with_agents(tmp_path)
    reply = SimpleNamespace(text="hayalet metin", outputs=[AgentOutput(agent="hayalet", text="x")], task_id="t")
    res = _run(build_server(tmp_path, handler=lambda s, **kw: reply),
               lambda c: c.call_tool("sekretere_gorev_ver", {"cumle": "bak"}))
    assert "hayalet" not in _text(res) and "göster" in _text(res)
