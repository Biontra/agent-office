"""Local panel: give the secretary a task, decide approvals, read the per-call trace."""

import json
import os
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
from office.scheduler import parse_trigger, start as start_scheduler
from office.secretary import handle
from office.store import Store

INDEX = Path(__file__).resolve().parent / "index.html"


def _output_json(out) -> dict:
    data = asdict(out)
    data.pop("sources", None)  # raw sources stay inside the office
    return data


def _clip(text, n: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n] + "…"


def approval_summary(row: dict) -> str:
    """One line for the panel: what happens and to whom, read from the payload (never from the model's prose)."""
    action, p = row.get("action"), row.get("payload") or {}
    if "istek" in p:  # keyword marker made from Kaan's own sentence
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
        reply = handler(sentence, office_dir=office_dir, from_kaan=True)
        return {
            "task_id": reply.task_id,
            "text": reply.text,
            "outputs": [_output_json(o) for o in reply.outputs],
            "pending_approvals": reply.pending_approvals,
        }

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
        return store.notifications(unread_only)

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
        out = run_agent(specs[agent], "Proaktif kontrol: Kaan'a bugün bilmesi gerekeni söyle.", context,
                        store=store, task_id=task_id, env=os.environ)
        return {"task_id": task_id, **_output_json(out)}

    return app


app = create_app(Path(os.environ.get("OFFICE_DIR", ".")))
