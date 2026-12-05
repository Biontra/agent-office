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
