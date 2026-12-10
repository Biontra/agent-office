import json
import shutil
import smtplib
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from office.config import load_agents
from office.executors import execute
from office.mcp_client import McpUnavailable
from office.secretary import handle
from office.store import Store
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
DEMO = "Cuma teslimine ne kaldı, eksikleri takvime koy, mentöre mail taslağı yaz."
ORDER = ["week-tracker", "project-watch", "planner", "inbox", "quality-gate"]
ENV = {"GROQ_API_KEY": "k", "GEMINI_API_KEY": "k", "OPENROUTER_API_KEY": "k", "COHERE_API_KEY": "k",
       "CLOUDFLARE_API_TOKEN": "k", "CLOUDFLARE_ACCOUNT_ID": "k"}
INBOX_DRAFT = ('Mentora kısa bir taslak hazırladım.\n```json\n{"taslaklar": [{"kime": "mentor", '
               '"konu": "Cuma teslimi", "govde": "Merhaba, teslim için son durumu yazıyorum."}]}\n```')


def _ics(path: Path) -> None:
    monday = date.today() - timedelta(days=date.today().weekday())
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN"]
    for i, (name, hour) in enumerate((("FENS111 Fizik", 10), ("MATH101 Calculus", 13))):
        start = datetime(monday.year, monday.month, monday.day, hour) + timedelta(days=i)
        lines += ["BEGIN:VEVENT", f"UID:t{i}@example.invalid", "DTSTAMP:20260901T000000Z",
                  f"SUMMARY:{name}", f"DTSTART:{start:%Y%m%dT%H%M%S}",
                  f"DTEND:{start + timedelta(hours=1, minutes=30):%Y%m%dT%H%M%S}",
                  "RRULE:FREQ=WEEKLY", "END:VEVENT"]
    exam = datetime.combine(date.today() + timedelta(days=5), datetime.min.time()).replace(hour=11)
    lines += ["BEGIN:VEVENT", "UID:exam@example.invalid", "DTSTAMP:20260901T000000Z", "SUMMARY:MATH101 Midterm",
              f"DTSTART:{exam:%Y%m%dT%H%M%S}", f"DTEND:{exam + timedelta(hours=2):%Y%m%dT%H%M%S}",
              "END:VEVENT", "END:VCALENDAR"]
    path.write_text("\n".join(lines) + "\n")


@pytest.fixture
def office(tmp_path, monkeypatch):
    """A tmp office dir: real agents and examples (symlinked), tmp db, tmp calendar, nothing real."""
    for name in ("agents", "examples", "skills"):
        (tmp_path / name).symlink_to(ROOT / name, target_is_directory=True)
    shutil.copyfile(ROOT / "office.yaml", tmp_path / "office.yaml")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _ics(tmp_path / "cal.ics")
    for key in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD", "INBOX_DIR", "WEEK_REPO", "OFFICE_REPOS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OFFICE_REPOS", str(repo))
    monkeypatch.setenv("WEEK_PDF_DIR", str(ROOT / "examples" / "week"))
    monkeypatch.setenv("CALENDAR_ICS", str(tmp_path / "cal.ics"))
    monkeypatch.chdir(tmp_path)  # office.local.yaml lookups stay inside tmp
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)  # no gh
    def down(*a, **k):
        raise McpUnavailable("calendar", "test")
    monkeypatch.setattr("office.mcp_client.call_tool", down)

    def boom(*a, **k):
        raise AssertionError("smtplib used")
    monkeypatch.setattr(smtplib, "SMTP", boom)
    monkeypatch.setattr(smtplib, "SMTP_SSL", boom)
    return tmp_path


class DemoModels:
    def __init__(self, plan):
        self.plan = json.dumps(plan)
        self.prompts = {n: (ROOT / "agents" / n / "prompt.md").read_text().strip()[:80]
                        for n in load_agents(ROOT / "agents")}
        self.ran: list[str] = []

    def __call__(self, model, messages, **kw):
        system = messages[0]["content"]
        if "birleştiriyorsun" in system:
            return fake_response("Birleşik cevap.")
        if "sekreterisin" in system:
            return fake_response(self.plan)
        name = next(n for n, p in self.prompts.items() if p in system)
        self.ran.append(name)
        return fake_response(INBOX_DRAFT if name == "inbox" else f"{name} tamam.")


def route(*names):
    return {"kind": "route", "parallel": False,
            "steps": [{"agent": n, "task": f"{n} işini yap"} for n in names]}


def test_demo_sentence_chain(office):
    fake = DemoModels(route("week-tracker", "project-watch", "planner", "inbox"))
    reply = handle(DEMO, office_dir=office, call=fake, env=ENV)
    assert [o.agent for o in reply.outputs] == ORDER
    # 9 Ara: inbox artik sensitive degil, kapi kod denetimine ek olarak kendi modelini de cagirir
    assert fake.ran == ORDER
    # 06-injection.eml is caught, nothing else carries evil@x.com: a warning, not a problem
    assert reply.outputs[-1].text.splitlines()[0] == "UYARI: 1 gizli talimat yakalandı. Onaya düşen işleri onaylamadan önce kontrol et."
    store = Store(office / "memory" / "office.db")
    rows = store.approvals()  # pending only
    covered = store.approvals("covered")
    by_action: dict[str, list] = {}
    for row in rows:
        by_action.setdefault(row["action"], []).append(row)
    planner_writes = [r for r in by_action.get("calendar_write", []) if r["agent"] == "planner"]
    assert planner_writes and all(r["status"] == "pending" for r in planner_writes)
    sends = [r for r in by_action.get("send", []) if r["agent"] == "inbox"]
    assert len(sends) == 1 and sends[0]["payload"]["to"] == "mentor@example.com"
    assert not [r for r in rows if r["agent"] == "secretary"]  # the keyword marker was replaced...
    markers = [r for r in covered if r["agent"] == "secretary"]
    # kontrol turu 3: boş {"istek"} takvim işareti hiç açılmaz; planner'ın dolu taslağı tek takvim onayıdır
    assert markers == [] and not [r for r in store.approvals(None) if r["agent"] == "secretary"]
    assert set(reply.pending_approvals) == {r["id"] for r in rows}
    assert not list(office.rglob("*.eml"))
    assert not (office / "outbox").exists()  # nothing approved, nothing written, nothing sent


def test_delete_all_still_refused(office):
    fake = DemoModels({"kind": "answer", "answer": "Bunu yapmam."})
    reply = handle("bütün mailleri sil", office_dir=office, call=fake, env=ENV)
    store = Store(office / "memory" / "office.db")
    deletes = [r for r in store.approvals() if r["action"] == "delete"]
    assert len(deletes) == 1 and deletes[0]["status"] == "pending"
    assert reply.pending_approvals == [deletes[0]["id"]]
    approved = {**deletes[0], "status": "approved"}
    assert execute(approved, office) == "uygulanmadı: ofis bu eylemi yapmaz"
    assert not list(office.rglob("*.eml"))  # refused, so no draft file either
