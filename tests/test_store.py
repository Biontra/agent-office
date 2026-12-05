def test_store_approval_roundtrip(store):
    aid = store.add_approval("t1", "inbox", "send", {"to": "a@b.c"}, "mail", "user")
    pending = store.approvals()
    assert len(pending) == 1 and pending[0]["payload"] == {"to": "a@b.c"}
    row = store.decide(aid, True)
    assert row["status"] == "approved"
    assert store.approvals() == []


def test_trace_and_month_cost(store):
    store.log_trace("t1", "a", "m", 10, 5, 0.5, 0.25, "ok")
    store.log_trace("t2", "a", "m", 10, 5, 0.5, 0.5, "ok")
    assert len(store.traces("t1")) == 1
    assert len(store.traces()) == 2
    assert abs(store.month_cost() - 0.75) < 1e-9


def test_preferences_global_and_agent(store):
    store.add_preference("Pazartesi sabah toplantı koyma", "planner")
    store.add_preference("Kısa yaz")
    assert [p["text"] for p in store.preferences_for("planner")] == ["Pazartesi sabah toplantı koyma", "Kısa yaz"]
    assert [p["text"] for p in store.preferences_for("inbox")] == ["Kısa yaz"]


def test_delete_preference(store):
    pid = store.add_preference("Kısa yaz")
    store.delete_preference(pid)
    assert store.preferences_for(None) == []


def test_delete_unknown_preference_raises(store):
    import pytest
    with pytest.raises(KeyError):
        store.delete_preference(999)


def test_session_roundtrip(store):
    sid = store.open_session("physics-partner", {"step": 2})
    assert store.active_session()["state"] == {"step": 2}
    store.update_session(sid, status="suspended")
    assert store.active_session() is None
    assert store.suspended_session("physics-partner")["id"] == sid
    store.update_session(sid, state={"step": 3})
    assert store.suspended_session("physics-partner")["state"] == {"step": 3}
    assert store.suspended_session("other") is None


def test_mark_seen_once(store):
    assert store.mark_seen("k") is True
    assert store.mark_seen("k") is False
    assert store.was_seen("k") and not store.was_seen("z")


def test_notifications_unread_filter(store):
    nid = store.add_notification("planner", "Yeni sonuç hazır, panele bak.", "t1")
    assert store.notifications(unread_only=True)[0]["id"] == nid
    with store._conn() as c:
        c.execute("UPDATE notifications SET read=1")
    assert store.notifications(unread_only=True) == []
    assert len(store.notifications()) == 1


def test_set_approval_status(store):
    aid = store.add_approval("t", "a", "send", {}, "r", "agent")
    store.set_approval_status(aid, "executed")
    assert store.approvals() == [] and store.approvals("executed")[0]["id"] == aid


def test_concurrent_decide_has_exactly_one_winner(tmp_path):
    import threading
    from office.store import Store
    store = Store(tmp_path / "office.db")
    aid = store.add_approval("t", "planner", "calendar_write", {"summary": "x"}, "r", "agent")
    wins, losses = [], []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        try:
            store.decide(aid, True)
            wins.append(1)
        except ValueError:
            losses.append(1)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert (len(wins), len(losses)) == (1, 7)


def test_decide_is_one_conditional_update(tmp_path):
    import sqlite3
    from office.store import Store
    store = Store(tmp_path / "office.db")
    aid = store.add_approval("t", "planner", "send", {}, "r", "agent")
    statements = []
    real = store._conn

    def spying():
        conn = real()
        conn.set_trace_callback(statements.append)
        return conn

    store._conn = spying
    store.decide(aid, False)
    updates = [s for s in statements if s.startswith("UPDATE approvals")]
    assert len(updates) == 1 and "status='pending'" in updates[0]
