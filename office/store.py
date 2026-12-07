"""SQLite store: per-call trace, approval queue, monthly cost, preferences, sessions, notifications."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, task_id TEXT, agent TEXT, model TEXT,
    tokens_in INTEGER, tokens_out INTEGER, seconds REAL, cost_usd REAL, status TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, task_id TEXT, agent TEXT, action TEXT,
    payload TEXT, reason TEXT, source TEXT, status TEXT NOT NULL DEFAULT 'pending'
);
CREATE TABLE IF NOT EXISTS preferences (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, agent TEXT, text TEXT NOT NULL, source TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, agent TEXT, status TEXT NOT NULL DEFAULT 'active', state TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, agent TEXT, text TEXT, task_id TEXT,
    read INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, ts TEXT NOT NULL);
"""

def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def log_trace(self, task_id: str, agent: str, model: str, tokens_in: int, tokens_out: int,
                  seconds: float, cost_usd: float, status: str) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO traces (ts, task_id, agent, model, tokens_in, tokens_out, seconds, cost_usd, status)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), task_id, agent, model,
                 tokens_in, tokens_out, seconds, cost_usd, status),
            )

    def traces(self, task_id: str | None = None) -> list[dict]:
        with self._conn() as c:
            if task_id is None:
                rows = c.execute("SELECT * FROM traces ORDER BY id").fetchall()
            else:
                rows = c.execute("SELECT * FROM traces WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
        return [dict(r) for r in rows]

    def add_approval(self, task_id: str, agent: str, action: str, payload: dict, reason: str,
                     source: str) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO approvals (ts, task_id, agent, action, payload, reason, source)"
                " VALUES (?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), task_id, agent, action,
                 json.dumps(payload, ensure_ascii=False), reason, source),
            )
            return cur.lastrowid

    def pending_duplicate(self, agent: str, action: str, payload: dict) -> int | None:
        """Id of an identical approval that is still pending, if any."""
        body = json.dumps(payload, ensure_ascii=False)
        with self._conn() as c:
            row = c.execute("SELECT id FROM approvals WHERE status='pending' AND agent=? AND action=? AND payload=?"
                            " ORDER BY id LIMIT 1", (agent, action, body)).fetchone()
        return row["id"] if row else None

    @staticmethod
    def _approval(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["payload"] = json.loads(d["payload"] or "{}")
        return d

    def approvals(self, status: str | None = "pending") -> list[dict]:
        """Approvals in one status; status=None is every approval, whatever its status."""
        with self._conn() as c:
            if status is None:
                rows = c.execute("SELECT * FROM approvals ORDER BY id").fetchall()
            else:
                rows = c.execute("SELECT * FROM approvals WHERE status=? ORDER BY id", (status,)).fetchall()
        return [self._approval(r) for r in rows]

    def decide(self, approval_id: int, approved: bool) -> dict:
        with self._conn() as c:
            # one conditional UPDATE: of two concurrent approves exactly one wins
            cur = c.execute("UPDATE approvals SET status=? WHERE id=? AND status='pending'",
                            ("approved" if approved else "rejected", approval_id))
            row = c.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if row is None:
                raise KeyError(approval_id)
            if cur.rowcount != 1:
                raise ValueError(f"{approval_id}: zaten {row['status']}")
        return self._approval(row)

    def month_cost(self) -> float:
        month = datetime.now().strftime("%Y-%m")
        with self._conn() as c:
            (total,) = c.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM traces WHERE ts LIKE ?",
                                 (month + "%",)).fetchone()
        return float(total)

    def set_approval_status(self, approval_id: int, status: str) -> None:
        with self._conn() as c:
            cur = c.execute("UPDATE approvals SET status=? WHERE id=?", (status, approval_id))
            if cur.rowcount == 0:
                raise KeyError(approval_id)

    # --- persistent preferences ---
    def add_preference(self, text: str, agent: str | None = None, source: str = "kaan") -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO preferences (ts, agent, text, source) VALUES (?,?,?,?)",
                            (_now(), agent, text, source))
            return cur.lastrowid

    def preferences_for(self, agent: str | None) -> list[dict]:
        with self._conn() as c:
            if agent is None:
                rows = c.execute("SELECT * FROM preferences WHERE agent IS NULL ORDER BY id").fetchall()
            else:
                rows = c.execute("SELECT * FROM preferences WHERE agent IS NULL OR agent=? ORDER BY id",
                                 (agent,)).fetchall()
        return [dict(r) for r in rows]

    def all_preferences(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM preferences ORDER BY id").fetchall()]

    def delete_preference(self, pref_id: int) -> None:
        with self._conn() as c:
            if c.execute("DELETE FROM preferences WHERE id=?", (pref_id,)).rowcount == 0:
                raise KeyError(pref_id)

    # --- sessions ---
    @staticmethod
    def _session(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        d["state"] = json.loads(d["state"] or "{}")
        return d

    def open_session(self, agent: str, state: dict) -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO sessions (ts, agent, status, state) VALUES (?,?,?,?)",
                            (_now(), agent, "active", json.dumps(state, ensure_ascii=False)))
            return cur.lastrowid

    def active_session(self) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM sessions WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
        return self._session(row)

    def suspended_session(self, agent: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM sessions WHERE status='suspended' AND agent=? ORDER BY id DESC LIMIT 1",
                            (agent,)).fetchone()
        return self._session(row)

    def update_session(self, session_id: int, *, status: str | None = None, state: dict | None = None) -> None:
        with self._conn() as c:
            if status is not None:
                c.execute("UPDATE sessions SET status=? WHERE id=?", (status, session_id))
            if state is not None:
                c.execute("UPDATE sessions SET state=? WHERE id=?",
                          (json.dumps(state, ensure_ascii=False), session_id))

    # --- notifications ---
    def add_notification(self, agent: str, text: str, task_id: str) -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO notifications (ts, agent, text, task_id, read) VALUES (?,?,?,?,0)",
                            (_now(), agent, text, task_id))
            return cur.lastrowid

    def notifications(self, unread_only: bool = False) -> list[dict]:
        with self._conn() as c:
            q = "SELECT * FROM notifications" + (" WHERE read=0" if unread_only else "") + " ORDER BY id"
            rows = c.execute(q).fetchall()
        return [dict(r) for r in rows]

    # --- seen keys ---
    def mark_seen(self, key: str) -> bool:
        with self._conn() as c:
            cur = c.execute("INSERT OR IGNORE INTO seen (key, ts) VALUES (?,?)", (key, _now()))
            return cur.rowcount == 1

    def was_seen(self, key: str) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM seen WHERE key=?", (key,)).fetchone() is not None

    def touch_seen(self, key: str, ts: str | None = None) -> None:
        """Insert or overwrite a seen key (used for last-run times)."""
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO seen (key, ts) VALUES (?,?)", (key, ts or _now()))

    def seen_at(self, key: str) -> datetime | None:
        with self._conn() as c:
            row = c.execute("SELECT ts FROM seen WHERE key=?", (key,)).fetchone()
        return datetime.fromisoformat(row["ts"]) if row else None
