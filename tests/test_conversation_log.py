import sqlite3

from fastapi.testclient import TestClient

from office.secretary import OfficeReply
from office.store import Store
from tests.test_secretary import make_office
from ui.app import create_app


def client_for(office, handler):
    return TestClient(create_app(office_dir=office, handler=handler, load_env=False), base_url="http://127.0.0.1:8765")


def db_of(office):
    return Store(office / "memory" / "office.db")


def konusmalar(store, n: int = 50) -> list[dict]:
    """Testin okuyucusu: conversations tablosu doğrudan SQLite'tan, en yenisi önce (Store'da okuma ucu yok)."""
    with sqlite3.connect(store.db_path) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM conversations ORDER BY id DESC LIMIT ?", (n,))]


def test_conversations_table_created(tmp_path):
    store = Store(tmp_path / "o.db")
    with sqlite3.connect(store.db_path) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(conversations)")]
    assert cols == ["id", "created_at", "istek", "kind", "cevap", "soru_isareti", "sure_ms"]


def test_add_and_read_last_n(tmp_path):
    store = Store(tmp_path / "o.db")
    for i in range(5):
        store.add_conversation(f"i{i}", "answer", f"c{i}?", 10 + i)
    rows = konusmalar(store, 3)
    assert [r["istek"] for r in rows] == ["i4", "i3", "i2"]
    assert rows[0]["soru_isareti"] == 1 and rows[0]["kind"] == "answer" and rows[0]["sure_ms"] == 14


def test_task_writes_one_record(tmp_path):
    office = make_office(tmp_path)
    c = client_for(office, lambda s, **k: OfficeReply("t1", "Hangi dosya? Hangi gün?", [], []))
    assert c.post("/task", json={"sentence": "teslime ne kaldı"}).status_code == 200
    rows = konusmalar(db_of(office), 10)
    assert len(rows) == 1
    r = rows[0]
    assert r["istek"] == "teslime ne kaldı" and r["cevap"] == "Hangi dosya? Hangi gün?"
    assert r["soru_isareti"] == 2 and r["kind"] == "bilinmiyor"
    assert r["sure_ms"] >= 0 and r["created_at"]


def test_question_mark_count_zero(tmp_path):
    office = make_office(tmp_path)
    client_for(office, lambda s, **k: OfficeReply("t", "Tamam.", [], [])).post("/task", json={"sentence": "x"})
    assert konusmalar(db_of(office), 1)[0]["soru_isareti"] == 0


def test_log_failure_does_not_break_reply(tmp_path, monkeypatch):
    office = make_office(tmp_path)

    def boom(self, *a, **k):
        raise sqlite3.OperationalError("disk")

    monkeypatch.setattr(Store, "add_conversation", boom)
    r = client_for(office, lambda s, **k: OfficeReply("t1", "Cevap", [], [])).post("/task", json={"sentence": "x"})
    assert r.status_code == 200
    assert r.json() == {"task_id": "t1", "text": "Cevap", "sorular": [], "outputs": [], "pending_approvals": []}


def test_old_db_gets_table_and_keeps_rows(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE preferences (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, agent TEXT, text TEXT NOT NULL, source TEXT)")
        c.execute("INSERT INTO preferences (ts, text) VALUES ('2026-01-01', 'eski tercih')")
    store = Store(path)
    assert [p["text"] for p in store.all_preferences()] == ["eski tercih"]
    store.add_conversation("a", "ask", "?", 1)
    assert len(konusmalar(store, 5)) == 1
