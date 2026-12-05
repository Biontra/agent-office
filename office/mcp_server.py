"""The office itself as an MCP server (stdio): give the secretary a task, list pending approvals.

There is deliberately no approve tool: approvals are only given by Kaan in the panel.
"""

import asyncio
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from office.config import load_office
from office.secretary import handle
from office.store import Store

REPO_DIR = Path(__file__).resolve().parent.parent


def build_server(office_dir: Path, handler=handle) -> FastMCP:
    office_dir = Path(office_dir)
    server = FastMCP("agent-office")

    @server.tool()
    async def sekretere_gorev_ver(cumle: str) -> str:
        """Ofisin sekreterine Türkçe bir görev cümlesi ver; sekreterin cevabını döndürür."""
        if not cumle or not cumle.strip():
            return "Boş görev verilemez."
        try:
            reply = await asyncio.to_thread(handler, cumle, office_dir=office_dir)
        except Exception:
            return "Sekreter şu an cevap veremedi."
        return reply.text

    @server.tool()
    def bekleyen_onaylar() -> list[dict]:
        """Panelde Kaan'ın onayını bekleyen eylemler (içerik/payload gösterilmez)."""
        office = load_office(office_dir / "office.yaml")
        store = Store(office_dir / office.get("db_path", "memory/office.db"))
        return [
            {"id": a["id"], "action": a["action"], "agent": a["agent"], "reason": a["reason"]}
            for a in store.approvals()
        ]

    return server


mcp = build_server(Path(os.environ.get("OFFICE_DIR", REPO_DIR)))

if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(Path(os.environ.get("OFFICE_DIR", REPO_DIR)) / ".env")
    mcp.run()
