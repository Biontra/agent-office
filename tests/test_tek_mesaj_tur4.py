"""Tek mesaj 4. düzeltme turu. physics-partner (handoff_only) zamanlayıcıdan ve panel tetiğinden çalışınca da
kapı dışıdır: SORU satırları ayrılmaz, son kapı ve düz-soru uyarısı uygulanmaz. Beklentiler düz literal."""

import functools
import importlib.util
import shutil
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

import office.sorular as S
import ui.app as ui_app
from office.agent_runner import _system_prompt, run_agent
from office.config import AgentSpec
from office.models import NoModelAvailable
from office.secretary import handle
from office.store import Store
from tests.conftest import fake_response
from tests.test_scheduler import Notifier, make, run_tick
from tests.test_secretary import make_office

ROOT = Path(__file__).resolve().parents[1]
CEVAP = "Bir adım geri.\nSORU: Neden?"
SABIT = "Bu fikrini neye dayanarak söylüyorsun?"
NOT = "ayrı satırda `SORU: ...` biçiminde yaz"


def _pp_tools():
    spec = importlib.util.spec_from_file_location("pp_tools4", ROOT / "agents" / "physics-partner" / "tools.py")
    tools = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools)
    return tools


def _partner_kopyala(office: Path) -> dict:
    shutil.copytree(ROOT / "agents" / "physics-partner", office / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (office / "physics").mkdir(exist_ok=True)
    return {"GEMINI_API_KEY": "k", "PHYSICS_DIR": str(office / "physics")}


def _sahte(model, messages, **kw):
    return fake_response(CEVAP)


# --- 1 / K1: zamanlayıcı yolu ---------------------------------------------------------------------------
def test_k1_tick_partner_tek_soru_sorular_yok_uyari_yok(tmp_path, caplog):
    caplog.set_level("WARNING")
    (tmp_path / "cal.ics").write_text(
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//t//t//EN\nBEGIN:VEVENT\nUID:f1\nSUMMARY:FENS111 Fizik\n"
        "DTSTART:20261207T094500\nDTEND:20261207T105500\nEND:VEVENT\nEND:VCALENDAR\n")
    office = make(tmp_path, {})
    env = {**_partner_kopyala(office), "CALENDAR_ICS": str(tmp_path / "cal.ics")}
    note = Notifier()
    runs = run_tick(office, datetime(2026, 12, 7, 9, 0), functools.partial(run_agent, call=_sahte), note, env=env)
    assert [r.agent for r in runs if r.notified] == ["physics-partner"]
    assert note.sent == [("physics-partner", "Bu fikrini neye dayanarak söylüyorsun?")]
    assert "Sorular:" not in note.sent[0][1]
    assert "düz metinde soru" not in caplog.text and "Kullanıcıya gitmedi" not in caplog.text


def test_k1_run_agent_handoff_only_soru_satirini_ayirmaz(tmp_path, store):
    spec = AgentSpec("p", "partner", "groq/x", handoff_only=True, dir=tmp_path)
    out = run_agent(spec, "g", {"previous": []}, store=store, task_id="t", call=_sahte, env={"GROQ_API_KEY": "k"})
    assert out.text == "Bir adım geri.\nSORU: Neden?" and out.sorular == []
    normal = AgentSpec("n", "normal", "groq/x", dir=tmp_path)
    out = run_agent(normal, "g", {"previous": []}, store=store, task_id="t", call=_sahte, env={"GROQ_API_KEY": "k"})
    assert out.text == "Bir adım geri." and out.sorular == ["Neden?"]


# --- 1 / K1: panel tetik yolu ---------------------------------------------------------------------------
def test_k1_panel_tetigi_partner_tek_soru(tmp_path, monkeypatch, caplog):
    caplog.set_level("WARNING")
    office = make_office(tmp_path, agents=("a",))
    env = _partner_kopyala(office)
    monkeypatch.setattr(ui_app, "run_agent", functools.partial(run_agent, call=_sahte, env=env))
    client = TestClient(ui_app.create_app(office_dir=office, handler=lambda s, **k: None, load_env=False),
                        base_url="http://127.0.0.1:8765")
    r = client.post("/triggers/physics-partner/run")
    assert r.status_code == 200
    assert r.json()["text"] == "Bu fikrini neye dayanarak söylüyorsun?"
    assert r.json()["sorular"] == []
    assert "Sorular:" not in r.json()["text"]
    assert "düz metinde soru" not in caplog.text and "Kullanıcıya gitmedi" not in caplog.text


# --- 2 / K2: clean_proactive ortak kümeyle --------------------------------------------------------------
def test_k2_clean_proactive_tam_genislik():
    tools = _pp_tools()
    assert tools.clean_proactive("Bu fikri nereden biliyoruz？") == "Bu fikri nereden biliyoruz？"
    assert tools.clean_proactive("Neden？ Ne?") == SABIT


# --- 3 / K3: check_turn ve clean_proactive aynı sayım ---------------------------------------------------
def _turn(mesaj):
    return {"hamle": "soru", "mesaj": mesaj, "iddia_mi": False,
            "degerlendirme": {"durum": "henüz sınanmadı", "gerekce": ""}, "basamak": 1,
            "acik_itiraz": "", "tarih_notlari": []}


def test_k3_check_turn_tek_soru_ornekleri():
    tools = _pp_tools()
    for mesaj in ("¿Neden böyle?", "Gerçekten mi??", "https://example.com?id=1 bunu nasıl açıklarsın?"):
        assert tools.check_turn(_turn(mesaj), {}) == [], mesaj
        assert tools.clean_proactive(mesaj) == mesaj, mesaj
    assert "mesajda birden çok soru var" in tools.check_turn(_turn("Neden? Nasıl?"), {})
    assert tools.clean_proactive("Neden? Nasıl?") == SABIT


# --- 4 / K4: boş SORU satırı serbest metni bozmaz -------------------------------------------------------
def test_k4_bos_soru_satiri_serbest_metni_korur():
    assert S.soru_satirlari("Not:\n\nSORU:   ") == ("Not:\n\n", [])
    assert S.soru_satirlari("Not:\n\n") == ("Not:\n\n", [])


# --- 5 / K5: quality-gate'e SORU notu yok ---------------------------------------------------------------
def test_k5_quality_gate_sistem_metninde_soru_notu_yok(tmp_path):
    qg = AgentSpec("quality-gate", "denetçi", "groq/x", dir=tmp_path)
    assert NOT not in _system_prompt(qg)
    for ad in ("planner", "inbox", "a"):
        assert NOT in _system_prompt(AgentSpec(ad, "uzman", "groq/x", dir=tmp_path))


# --- 6 / K6: devirde model yoksa da kapı dışı -----------------------------------------------------------
def test_k6_devir_nomodel_yolu_kapi_disi(tmp_path):
    office = make_office(tmp_path, agents=("a",))
    env = {k: v for k, v in _partner_kopyala(office).items() if k != "GEMINI_API_KEY"}

    def yok(model, messages, **kw):
        raise NoModelAvailable([model])
    reply = handle("Fizik partneri: selam", office_dir=office, call=yok, env=env)
    assert reply.kind == "error"
    assert reply.kapi_disi is True
