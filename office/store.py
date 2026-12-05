"""SQLite store: per-call trace, approval queue, monthly cost."""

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
"""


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

    @staticmethod
    def _approval(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["payload"] = json.loads(d["payload"] or "{}")
        return d

    def approvals(self, status: str = "pending") -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM approvals WHERE status=? ORDER BY id", (status,)).fetchall()
        return [self._approval(r) for r in rows]

    def decide(self, approval_id: int, approved: bool) -> dict:
        with self._conn() as c:
            row = c.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if row is None:
                raise KeyError(approval_id)
            if row["status"] != "pending":
                raise ValueError(f"{approval_id}: zaten {row['status']}")
            c.execute("UPDATE approvals SET status=? WHERE id=?",
                      ("approved" if approved else "rejected", approval_id))
            row = c.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
        return self._approval(row)

    def month_cost(self) -> float:
        month = datetime.now().strftime("%Y-%m")
        with self._conn() as c:
            (total,) = c.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM traces WHERE ts LIKE ?",
                                 (month + "%",)).fetchone()
        return float(total)
