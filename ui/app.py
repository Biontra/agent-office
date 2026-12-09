"""Local panel: give the secretary a task, decide approvals, read the per-call trace."""

import json
import os
import logging
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from urllib.parse import urlsplit

from office.agent_runner import run_agent
from office.config import load_agents, load_office
from office.executors import execute
from office.scheduler import is_system_notice, parse_trigger, start as start_scheduler
from office.secretary import handle
from office.sorular import azami_of, duz_soru_uyar, son_kapi
from office.store import Store

INDEX = Path(__file__).resolve().parent / "index.html"


def _output_json(out) -> dict:
    """Ajan başına çıktı; sorular burada yer almaz (tek liste yanıtın üst düzeyindeki "sorular")."""
    data = asdict(out)
    data.pop("sources", None)  # raw sources stay inside the office
    data.pop("sorular", None)  # ham SORU satırları: kullanıcıya yalnız son kapıdan geçenler gider
    return data


def _has_sensitive(reply, office_dir: Path) -> bool:
    from office.mcp_server import _has_sensitive as check  # tek kaynak: MCP ile aynı (belirsizse hassas sayılır)
    return check(reply, office_dir)


def _spec_sensitive(spec) -> bool:
    """Tek kural (onay ve tetikleyici yolları): ajan bilinmiyorsa ya da sensitive açıkça false değilse hassas."""
    return spec is None or spec.sensitive is not False


def _clip(text, n: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n] + "…"


def approval_summary(row: dict) -> str:
    """One line for the panel: what happens and to whom, read from the payload (never from the model's prose)."""
    action, p = row.get("action"), row.get("payload") or {}
    if "istek" in p:  # keyword marker made from the user's own sentence
        return _clip(p["istek"])
    if action == "send":
        return f"Kime: {_clip(p.get('to'), 80)} | Konu: {_clip(p.get('subject'), 80)} | {_clip(p.get('body'))}"
    if action == "calendar_write":
        return f"{_clip(p.get('summary'), 80)} | {p.get('start', '?')} - {p.get('end', '?')}"
    if action == "video_cut":
        cuts = p.get("cuts")
        return f"{_clip(p.get('input'), 100)} | {len(cuts) if isinstance(cuts, list) else '?'} kesim"
    return _clip(json.dumps(p, ensure_ascii=False))


LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _host_name(hostport: str) -> str:
    """Host başlığından adı çıkarır; biçim bozuksa "" döner (hiçbir listede yok)."""
    hostport = hostport.strip().lower()
    if hostport.startswith("["):
        name, sep, rest = hostport.partition("]")
        if not sep:
            return ""
        name, port = name + "]", rest
        if port and not (port.startswith(":") and port[1:].isdigit() and port[1:].isascii()):
            return ""
        return name
    name, sep, port = hostport.partition(":")
    if sep and not (port.isdigit() and port.isascii()):
        return ""
    return name


def allowed_hosts_from_env(env=os.environ) -> frozenset:
    extra = {h.strip().lower() for h in env.get("OFFICE_ALLOWED_HOSTS", "").split(",") if h.strip()}
    return LOCAL_HOSTS | extra


def origin_problem(method: str, headers, allowed: frozenset) -> str | None:
    """Değiştiren istek başka kökenden geliyorsa nedenini döner; temizse None."""
    host = headers.get("host", "")
    if _host_name(host) not in allowed:  # her istekte: DNS rebinding ile okumayı da kapatır
        return "Host"
    if method.upper() not in MUTATING:
        return None
    if headers.get("sec-fetch-site", "").lower() == "cross-site":
        return "Sec-Fetch-Site"
    source = headers.get("origin")
    label = "Origin"
    if source is None and headers.get("referer"):
        source, label = headers["referer"], "Referer"
    if source is not None:
        parts = urlsplit(source.strip())
        # köken, panelin kendi adresiyle (şema + host + port) birebir aynı olmalı
        if parts.scheme != "http" or parts.netloc.lower() != host.strip().lower():
            return label
    length = (headers.get("content-length") or "0").strip()
    if not (length.isascii() and length.isdigit()):
        return "Content-Length"  # sayı değil: 500 yerine 403, handler çalışmaz
    has_body = int(length) > 0 or "transfer-encoding" in headers
    ctype = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if has_body and ctype != "application/json":
        return "Content-Type"
    return None


def create_app(office_dir: Path = Path("."), handler=handle, load_env: bool = True,
               allowed_hosts=None) -> FastAPI:
    office_dir = Path(office_dir)
    if load_env:
        load_dotenv(office_dir / ".env")
    office = load_office(office_dir / "office.yaml")
    store = Store(office_dir / office.get("db_path", "memory/office.db"))
    agents_dir = office_dir / office.get("agents_dir", "agents")

    @asynccontextmanager
    async def lifespan(_app):
        thread = None
        if os.environ.get("OFFICE_SCHEDULER") != "0":
            thread = start_scheduler(office_dir)
        yield
        if hasattr(thread, "stop"):
            thread.stop()

    app = FastAPI(title="agent-office", lifespan=lifespan)
    allowed = (frozenset(h.lower() for h in allowed_hosts) if allowed_hosts is not None
               else allowed_hosts_from_env())

    @app.middleware("http")
    async def origin_guard(request, call_next):
        problem = origin_problem(request.method, request.headers, allowed)
        if problem:
            return JSONResponse({"detail": f"İzin yok: istek panelin kendi adresinden gelmiyor ({problem})."},
                                status_code=403)
        return await call_next(request)

    @app.get("/", response_class=HTMLResponse)
    def index():
        return INDEX.read_text()

    @app.post("/task")
    def task(body: dict = Body(...)):
        sentence = str(body.get("sentence") or "").strip()
        if not sentence:
            raise HTTPException(400, "Boş görev")
        started = time.monotonic()
        reply = handler(sentence, office_dir=office_dir, from_user=True)
        try:  # kayıt hatası kullanıcı cevabını asla bozmaz
            store.add_conversation(sentence, getattr(reply, "kind", None), reply.text,
                                   round((time.monotonic() - started) * 1000))
        except Exception:
            logging.getLogger(__name__).exception("konuşma kaydı yazılamadı")
        result = {
            "task_id": reply.task_id,
            "text": reply.text,
            "sorular": [q["soru"] for q in getattr(reply, "questions", None) or []],
            "outputs": [_output_json(o) for o in reply.outputs],
            "pending_approvals": reply.pending_approvals,
        }
        if _has_sensitive(reply, office_dir):  # yalnız hassassa eklenir: panel sonucu örter, kullanıcı basınca açar
            result["sensitive"] = True
        return result

    @app.get("/approvals")
    def approvals(status: str = "pending"):
        return [{**a, "summary": approval_summary(a)} for a in store.approvals(status)]

    @app.post("/approvals/{approval_id}")
    def decide(approval_id: int, body: dict = Body(...)):
        try:
            row = store.decide(approval_id, bool(body.get("approved")))
        except KeyError:
            raise HTTPException(404, "Böyle bir onay yok")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        if row["status"] == "approved":
            row["result"] = execute(row, office_dir)
            try:
                spec = load_agents(agents_dir).get(row.get("agent"))
            except Exception:
                spec = None
            if _spec_sensitive(spec):  # bilinmeyen ajan / okunamayan liste hassas sayılır (MCP ile aynı)
                row["sensitive"] = True
        return row

    @app.get("/trace")
    def trace(task_id: str | None = None):
        return store.traces(task_id)

    @app.get("/preferences")
    def preferences():
        return store.all_preferences()

    @app.delete("/preferences/{pref_id}")
    def delete_preference(pref_id: int):
        try:
            store.delete_preference(pref_id)
        except KeyError:
            raise HTTPException(404, "Böyle bir tercih yok")
        return {"deleted": pref_id}

    @app.get("/notifications")
    def notifications(unread_only: bool = False):
        rows = store.notifications(unread_only)
        try:
            specs = load_agents(agents_dir)
        except Exception:
            logging.getLogger(__name__).exception("ajan listesi okunamadı; bildirimler hassas sayılıyor")
            specs = None
        for row in rows:
            detail = row.pop("detail", None)
            # fail-closed: ajan listesi yüklenemediyse, ajan bilinmiyorsa ya da sonuç metni saklandıysa hassas.
            # Tek istisna: detail'siz, aynı adda gerçek ajan olmayan, kalıba uyan zamanlayıcı uyarısı açık kalır.
            system = (detail is None and specs is not None and row.get("agent") not in specs
                      and is_system_notice(row.get("agent"), row.get("text")))
            if not system and (detail is not None or specs is None or _spec_sensitive(specs.get(row.get("agent")))):
                row["sensitive"] = True
                if detail is not None:
                    row["text"] = detail
        return rows

    @app.get("/agents")
    def agents():
        def trig(raw):
            t = parse_trigger(raw, os.environ)
            return {"raw": raw, "enabled": t.enabled, "reason": t.reason}

        skipped: list[str] = []  # a broken folder is listed apart, it does not take the whole list down
        specs = load_agents(agents_dir, skipped=skipped)
        return {"agents": [{"name": s.name, "role": s.role, "model": s.model,
                            "triggers": [trig(r) for r in s.triggers]} for s in specs.values()],
                "skipped": [{"folder": getattr(k, "folder", str(k)), "reason": getattr(k, "reason", "yüklenemedi")}
                            for k in skipped]}

    def _azami() -> int:
        """questions.max her çağrıda o anki office.yaml'dan; dosya okunamıyorsa açılıştaki ayar (loglanır)."""
        try:
            return azami_of(load_office(office_dir / "office.yaml"))
        except Exception:
            logging.getLogger(__name__).exception("office.yaml okunamadı; açılıştaki questions.max kullanılıyor")
            return azami_of(office)

    @app.post("/triggers/{agent}/run")
    def run_trigger(agent: str):
        skipped: list[str] = []
        specs = load_agents(agents_dir, skipped=skipped)
        if agent not in specs:
            left = next((k for k in skipped if getattr(k, "folder", None) == agent), None)
            if left is not None:
                raise HTTPException(409, f"Bu ajan klasörü atlandı: {getattr(left, 'reason', 'yüklenemedi')}")
            raise HTTPException(404, "Böyle bir ajan yok")
        task_id = uuid.uuid4().hex[:12]
        context = {"previous": [], "year": date.today().year, "trigger": True,
                   "quota": office.get("quota") or {}, "budget": office.get("budget_usd_month")}
        spec = specs[agent]
        out = run_agent(spec, "Proaktif kontrol: kullanıcıya bugün bilmesi gerekeni söyle.", context,
                        store=store, task_id=task_id, env=os.environ)
        # son kapı: metin uzmanın kendisi, yalnız SORU satırları "Sorular:" bölümüne girer; tavan o anki
        # office.yaml'dan okunur (panel açıkken değişebilir), model çağrılmaz
        if spec.handoff_only:  # devir ajanı (physics-partner) kapı dışı: tek sorusu olduğu gibi gider
            res = {"task_id": task_id, **_output_json(out), "sorular": []}
            if _spec_sensitive(spec):
                res["sensitive"] = True
            return res
        duz_soru_uyar(spec.name, out.text)
        toplam = son_kapi(out.text, [(spec.name, out.sorular)], _azami(),
                          metin_kaynagi=spec.name)
        out.text = toplam.metin
        result = {"task_id": task_id, **_output_json(out), "sorular": [q["soru"] for q in toplam.sorular]}
        if _spec_sensitive(spec):
            result["sensitive"] = True
        return result

    return app


def __getattr__(name: str):
    """`uvicorn ui.app:app` için tembel uygulama: import anında DB açılmaz (testler gerçek DB'ye dokunmaz)."""
    if name == "app":
        global _app
        if "_app" not in globals():
            _app = create_app(Path(os.environ.get("OFFICE_DIR", ".")))
        return _app
    raise AttributeError(name)
