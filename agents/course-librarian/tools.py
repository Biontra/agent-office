"""course-librarian: local FTS5 page index over course files; answers must cite file + page."""

import json
import os
from dataclasses import asdict
from pathlib import Path

from office.mcp_client import McpUnavailable, call_tool
from office.pdf_index import Hit, PdfIndex, check_citations

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def course_dir() -> Path:
    path = Path(os.environ.get("COURSE_DIR") or "examples/courses")
    return path if path.is_absolute() else REPO_ROOT / path


def db_path() -> Path:
    return Path(os.environ.get("COURSE_DB") or REPO_ROOT / "memory" / "courses.db")


def _parse_listing(text: str, folder: Path) -> list[Path]:
    files = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[FILE]"):
            files.append(folder / line[len("[FILE]"):].strip())
    return files


def gather(task: str, context: dict) -> dict[str, str]:
    folder = course_dir()
    status: dict[str, str] = {}  # only a closed MCP is reported; "mcp: filesystem" alone confused the model

    def list_files(f: Path) -> list[Path]:
        try:
            return _parse_listing(call_tool("filesystem", "list_directory", {"path": str(f)}), f)
        except McpUnavailable:
            status["mcp"] = "MCP kapalı: filesystem"
            return sorted(p for p in f.iterdir() if p.is_file())

    index = PdfIndex(db_path())
    added = index.index_folder(folder, list_files)
    out: dict[str, str] = dict(status)
    if index.errors:
        out["hatalar"] = "\n".join(index.errors)
    if context.get("trigger"):  # new file: only re-index, no model call
        out["dizin"] = f"{added} yeni sayfa"
        out["_skip_model"] = "1"
        return out
    hits = index.search(task)
    out["gorev"] = task
    out["sayfalar"] = "\n".join(f"{h.file} s.{h.page}: {h.snippet}" for h in hits) or "eşleşen sayfa yok"
    # one line per file: the model listed "X s.1" and "X s.3" as two separate files
    by_file: dict[str, list[int]] = {}
    for h in hits:
        by_file.setdefault(h.file, []).append(h.page)
    out["dosyalar"] = "\n".join(
        f"{f}: " + ", ".join(f"s.{p}" for p in sorted(set(pages))) for f, pages in by_file.items()
    ) or "eşleşen dosya yok"
    out["hits_json"] = json.dumps([asdict(h) for h in hits], ensure_ascii=False)
    return out


def postcheck(text: str, sources: dict) -> list[str]:
    try:
        hits = [Hit(**h) for h in json.loads(sources.get("hits_json") or "[]")]
    except (json.JSONDecodeError, TypeError):
        hits = []
    return check_citations(text, hits)
