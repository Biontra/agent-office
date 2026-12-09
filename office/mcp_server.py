"""The office itself as an MCP server (stdio): give the secretary a task, list pending approvals.

There is deliberately no approve tool: approvals are only given by the user in the panel.
"""

import asyncio
import os
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from office.config import load_agents, load_office
from office.secretary import handle
from office.store import Store

REPO_DIR = Path(__file__).resolve().parent.parent
SENSITIVE_REPLY = "Sonuç hassas, görmek için 'göster' de."
HELD_TTL_S = 15 * 60  # bundan eski hassas kayıt "göster"de kullanılmaz, görev yeniden çalışır
_now = time.monotonic  # testler saati buradan değiştirir


def _has_sensitive(reply, office_dir: Path) -> bool:
    """True when a sensitive agent (mail, statements) contributed: its text must not reach a cloud client."""
    outputs = getattr(reply, "outputs", None) or []
    if not outputs:
        return False
    try:
        office = load_office(office_dir / "office.yaml")
        skipped: list[str] = []  # a bad folder is left out and logged, it does not hide every answer
        agents = load_agents(office_dir / office.get("agents_dir", "agents"), skipped=skipped)
    except Exception:
        return True  # cannot tell: keep the text in the panel
    # fail closed: an agent that is unknown now (its folder was skipped or removed after it ran) counts
    # as sensitive, its text stays in the panel
    return any(o.agent not in agents or agents[o.agent].sensitive is not False for o in outputs)


def build_server(office_dir: Path, handler=handle) -> FastMCP:
    office_dir = Path(office_dir)
    server = FastMCP("agent-office")
    # son hassas sonuçlar (yalnız bellekte, süreçle ölür): "göster" aynı cümle için görevi yeniden çalıştırmaz
    held: dict[str, tuple[float, str]] = {}  # cümle -> (kayıt anı, metin)

    @server.tool()
    async def sekretere_gorev_ver(cumle: str, show_sensitive: bool = False) -> str:
        """Ofisin sekreterine Türkçe bir görev cümlesi ver; sekreterin cevabını döndürür.

        Sonuç hassas ise (mail, abonelik) varsayılan cevap "Sonuç hassas, görmek için 'göster' de." olur ve
        metin gizlenir. Kullanıcı "göster" derse AYNI cümleyle bu aracı show_sensitive=true ile tekrar çağır;
        sonuç tam gelir. show_sensitive'i kullanıcı istemeden true yapma."""
        if not cumle or not cumle.strip():
            return "Boş görev verilemez."
        key = cumle.strip()
        if show_sensitive and key in held:
            saved_at, text = held.pop(key)
            if _now() - saved_at <= HELD_TTL_S:
                return text
            # süresi geçmiş: kullanılmaz, görev yeniden çalışır
        try:
            reply = await asyncio.to_thread(handler, cumle, office_dir=office_dir, handoff=False, from_user=False)
        except Exception:
            return "Sekreter şu an cevap veremedi."
        sensitive = _has_sensitive(reply, office_dir)
        if not sensitive:
            held.pop(key, None)  # yeni sonuç hassas değil: bu cümlenin eski hassas kaydı bayat, silinir
        if not show_sensitive and sensitive:
            held.pop(key, None)
            held[key] = (_now(), reply.text)
            while len(held) > 8:  # en eski düşer
                held.pop(next(iter(held)))
            return SENSITIVE_REPLY
        return reply.text

    @server.tool()
    def bekleyen_onaylar() -> list[dict]:
        """Panelde kullanıcının onayını bekleyen eylemler (içerik/payload gösterilmez)."""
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
