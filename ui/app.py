"""Local panel: give the secretary a task, decide approvals, read the per-call trace."""

import json
import os
import uuid
from dataclasses import asdict
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from office.agent_runner import run_agent
from office.config import load_agents, load_office
from office.secretary import handle
from office.store import Store

INDEX = Path(__file__).resolve().parent / "index.html"


def _output_json(out) -> dict:
    data = asdict(out)
    data.pop("sources", None)  # raw sources stay inside the office
    return data


def create_app(office_dir: Path = Path("."), handler=handle, load_env: bool = True) -> FastAPI:
    office_dir = Path(office_dir)
    if load_env:
        load_dotenv(office_dir / ".env")
    office = load_office(office_dir / "office.yaml")
    store = Store(office_dir / office.get("db_path", "memory/office.db"))
    agents_dir = office_dir / office.get("agents_dir", "agents")
    app = FastAPI(title="agent-office")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return INDEX.read_text()

    @app.post("/task")
    def task(body: dict = Body(...)):
        sentence = str(body.get("sentence") or "").strip()
        if not sentence:
            raise HTTPException(400, "Boş görev")
        reply = handler(sentence, office_dir=office_dir)
        return {
            "task_id": reply.task_id,
            "text": reply.text,
            "outputs": [_output_json(o) for o in reply.outputs],
            "pending_approvals": reply.pending_approvals,
        }

    @app.get("/approvals")
    def approvals(status: str = "pending"):
        return store.approvals(status)

    @app.post("/approvals/{approval_id}")
    def decide(approval_id: int, body: dict = Body(...)):
        try:
            row = store.decide(approval_id, bool(body.get("approved")))
        except KeyError:
            raise HTTPException(404, "Böyle bir onay yok")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        if row["status"] == "approved":
            # Demo mode: approved actions are written to outbox/, never executed against the network.
            outbox = office_dir / "outbox"
            outbox.mkdir(exist_ok=True)
            (outbox / f"{approval_id}.json").write_text(json.dumps(row, ensure_ascii=False, indent=2))
        return row

    @app.get("/trace")
    def trace(task_id: str | None = None):
        return store.traces(task_id)

    @app.get("/agents")
    def agents():
        return [{"name": s.name, "role": s.role, "model": s.model, "triggers": s.triggers}
                for s in load_agents(agents_dir).values()]

    @app.post("/triggers/{agent}/run")
    def run_trigger(agent: str):
        specs = load_agents(agents_dir)
        if agent not in specs:
            raise HTTPException(404, "Böyle bir ajan yok")
        task_id = uuid.uuid4().hex[:12]
        context = {"previous": [], "year": date.today().year, "trigger": True}
        out = run_agent(specs[agent], "Proaktif kontrol: Kaan'a bugün bilmesi gerekeni söyle.", context,
                        store=store, task_id=task_id, env=os.environ)
        return {"task_id": task_id, **_output_json(out)}

    return app


app = create_app(Path(os.environ.get("OFFICE_DIR", ".")))
