"""SQLite bağlantısı: busy_timeout ayarlı ve iş bitince kapanır (yalnız commit değil)."""

import sqlite3

import pytest


def test_connection_has_busy_timeout(store):
    from office.store import BUSY_TIMEOUT_MS
    assert BUSY_TIMEOUT_MS >= 10000  # panel + zamanlayıcı aynı anda yazınca "database is locked" yerine bekler
    with store._conn() as c:
        assert c.execute("PRAGMA busy_timeout").fetchone()[0] == BUSY_TIMEOUT_MS


def test_connection_closed_after_with(store):
    with store._conn() as c:
        c.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):
        c.execute("SELECT 1")


def test_connection_closed_and_rolled_back_on_error(store):
    with pytest.raises(ValueError):
        with store._conn() as c:
            c.execute("INSERT INTO seen (key, ts) VALUES ('k', 't')")
            raise ValueError("boom")
    with pytest.raises(sqlite3.ProgrammingError):
        c.execute("SELECT 1")
    assert not store.was_seen("k")


def test_store_methods_leave_no_open_connection(store, monkeypatch):
    opened = []
    real = store._conn

    def spying():
        conn = real()
        opened.append(conn)
        return conn

    monkeypatch.setattr(store, "_conn", spying)
    store.add_approval("t", "a", "send", {}, "r", "agent")
    store.approvals()
    store.add_conversation("x", "ask", "Ne?", 1)
    assert opened
    for conn in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")


def test_connection_closed_when_setup_fails(store, monkeypatch):  # G4: kurulum hatasında bağlantı sızmaz
    import office.store as st
    made = []

    class Failing(st._ClosingConnection):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self)

        def execute(self, *a, **k):
            raise sqlite3.OperationalError("kurulum bozuk")

    monkeypatch.setattr(st, "_ClosingConnection", Failing)
    try:
        conn = store._conn()
    except sqlite3.OperationalError:
        conn = None
    assert made
    for c in made:
        if c is not conn:  # döndürülmeyen (kurulumda düşen) bağlantı açık kalmaz
            with pytest.raises(sqlite3.ProgrammingError):
                sqlite3.Connection.execute(c, "SELECT 1")
    if conn is not None:
        conn.close()
