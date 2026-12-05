"""Local full-text page index (SQLite FTS5). No embeddings, no downloads, data stays on this machine."""

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from office.heavy import HEAVY_LOCK


@dataclass
class Hit:
    file: str
    page: int
    snippet: str


def _pages(path: Path) -> list[str]:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return [(p.extract_text() or "") for p in PdfReader(str(path)).pages]
    return path.read_text(errors="replace").split("\f")


def _default_list(folder: Path) -> list[Path]:
    return sorted(p for p in Path(folder).iterdir() if p.is_file())


class PdfIndex:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.errors: list[str] = []
        with self._conn() as db:
            db.execute("CREATE TABLE IF NOT EXISTS files (name TEXT PRIMARY KEY, mtime REAL)")
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5("
                       "file UNINDEXED, page UNINDEXED, content, tokenize=\"unicode61 remove_diacritics 2\")")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def index_folder(self, folder: Path, list_files=None) -> int:
        self.errors = []
        folder = Path(folder)
        files = (list_files or _default_list)(folder)
        todo: list[tuple[Path, float]] = []
        with self._conn() as db:  # cheap look first: the heavy lock is only for real indexing work
            for path in files:
                path = Path(path)
                if not path.is_absolute():
                    path = folder / path.name
                if path.suffix.lower() not in (".pdf", ".txt"):
                    continue
                try:
                    mtime = path.stat().st_mtime
                    row = db.execute("SELECT mtime FROM files WHERE name=?", (path.name,)).fetchone()
                except Exception as exc:
                    self.errors.append(f"okunamadı: {path.name}: {exc}")
                    continue
                if not (row and row[0] == mtime):
                    todo.append((path, mtime))
        if not todo:
            return 0
        added = 0
        with HEAVY_LOCK, self._conn() as db:
            for path, mtime in todo:
                try:
                    pages = _pages(path)
                except Exception as exc:
                    self.errors.append(f"okunamadı: {path.name}: {exc}")
                    continue
                db.execute("DELETE FROM pages WHERE file=?", (path.name,))
                for n, text in enumerate(pages, start=1):
                    if text.strip():
                        db.execute("INSERT INTO pages(file, page, content) VALUES (?,?,?)", (path.name, n, text))
                        added += 1
                db.execute("INSERT OR REPLACE INTO files(name, mtime) VALUES (?,?)", (path.name, mtime))
        return added

    def search(self, query: str, k: int = 5) -> list[Hit]:
        words = [w for w in re.findall(r"\w+", query) if len(w) >= 2]
        if not words:
            return []
        match = " OR ".join(f'"{w}"*' for w in words)
        with self._conn() as db:
            rows = db.execute(
                "SELECT file, page, snippet(pages, 2, '', '', '…', 24) FROM pages "
                "WHERE pages MATCH ? ORDER BY bm25(pages) LIMIT ?", (match, k)).fetchall()
        return [Hit(f, int(p), s) for f, p, s in rows]


CITATION = re.compile(r"(?:([\w.\-]+?\.(?:pdf|txt))\s+)?(?<!\w)s\.(\d+)", re.IGNORECASE)


def check_citations(answer: str, hits: list[Hit]) -> list[str]:
    """Every 's.<n>' (optionally prefixed by a file name) must match a retrieved page."""
    problems: list[str] = []
    for m in CITATION.finditer(answer):
        name, page = m.group(1), int(m.group(2))
        if name:
            ok = any(h.file == name and h.page == page for h in hits)
        else:
            ok = any(h.page == page for h in hits)
        msg = f"kaynakta yok: s.{page}"
        if not ok and msg not in problems:
            problems.append(msg)
    return problems
