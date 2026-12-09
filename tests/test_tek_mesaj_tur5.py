"""Tek mesaj 5. düzeltme turu: ters soru işareti açılıştır, tek sayım işlevi, birleşme noktasında fazla boş
satır yok, physics-partner "SORU:" etiketini kullanıcıya göndermez. Beklentiler düz literal."""

import functools
import importlib.util
import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

import office.secretary as secretary_mod
import office.sorular as S
from office.agent_runner import run_agent
from office.secretary import _join, handle, soru_sayisi
from office.store import Store
from tests.conftest import fake_response
from tests.test_scheduler import Notifier, make, run_tick
from tests.test_secretary import ENV, FakeModels, make_office, route

ROOT = Path(__file__).resolve().parents[1]


def _pp_tools():
    spec = importlib.util.spec_from_file_location("pp_tools5", ROOT / "agents" / "physics-partner" / "tools.py")
    tools = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools)
    return tools


def _turn(mesaj):
    return json.dumps({"hamle": "soru", "mesaj": mesaj, "iddia_mi": False,
                       "degerlendirme": {"durum": "henüz sınanmadı", "gerekce": ""}, "basamak": 1,
                       "acik_itiraz": "", "tarih_notlari": []}, ensure_ascii=False)


# --- 1: ters soru işareti açılıştır ----------------------------------------------------------------------
@pytest.mark.parametrize("metin, n", [
    ("Sence ¿neden böyle oluyor?", 1),
    ("Bak: ¿neden?", 1),
    ("¿Neden? ¿Nasıl?", 2),
    ("¿Neden böyle", 1),
    ("Neden¿ Nasıl¿", 2),  # kelimeye yapışık "¿" kapanış gibi (eski doğrulamalar)
    # mevcut doğrulamalar
    ("¿Neden böyle?", 1),
    ("Gerçekten mi??", 1),
    ("Neden? Nasıl?", 2),
    ("Neden？ Ne?", 2),
    ("Bak https://example.com/?id=1&x=2 şuna.", 0),
    ("https://example.com?id=1 bunu nasıl açıklarsın?", 1),
    # ⸮ (U+2E2E REVERSED QUESTION MARK) ironi/kapanış işaretidir: "?" gibi cümle sonunda kapanır
    ("Harika bir fikir⸮", 1),
    ("Harika⸮ Gerçekten⸮", 2),
])
def test_1_ters_soru_isareti(metin, n):
    assert soru_sayisi(metin) == n


def test_1_partner_tek_soru_ters_isaretle():
    tools = _pp_tools()
    t = json.loads(_turn("Sence ¿neden böyle oluyor?"))
    assert tools.check_turn(t, {}) == []
    assert tools.clean_proactive("Sence ¿neden böyle oluyor?") == "Sence ¿neden böyle oluyor?"


# --- 2: tek sayım işlevi ---------------------------------------------------------------------------------
def test_2_duz_soru_uyar_link_yanlis_uyari_yok(caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    n = S.duz_soru_uyar("planner", "Kaynak: https://a.com/?q=1&r=2?")
    assert n == soru_sayisi("Kaynak: https://a.com/?q=1&r=2?") and n < 2
    assert "2 soru işareti" not in caplog.text


@pytest.mark.parametrize("metin", ["Gerçekten mi??", "¿Neden böyle?", "Sence ¿neden böyle oluyor?",
                                   "Bak https://example.com/?id=1 şuna.", "Neden? Nasıl?"])
def test_2_duz_soru_uyar_soru_sayisi_ile_ayni(metin):
    assert S.duz_soru_uyar("a", metin) == soru_sayisi(metin)


def test_2_soru_sayisi_tek_kaynak():
    assert S.soru_sayisi is secretary_mod.soru_sayisi


# --- 3: birleşme noktasında tam bir boş satır ------------------------------------------------------------
def test_3_son_kapi_bos_satir_fazla_degil():
    t = S.son_kapi("Not:\n\nSORU: x", [], 3, metin_kaynagi="a")
    assert t.metin == "Not:\n\nSorular:\n- x (a)"
    assert "\n\n\n" not in t.metin


@pytest.mark.parametrize("metin", ["\nSORU: x", "  \nSORU: x", "\n\n\nSORU: x"])
def test_3_son_kapi_bos_serbest_metin(metin):
    t = S.son_kapi(metin, [], 3, metin_kaynagi="a")
    assert t.metin == "Sorular:\n- x (a)"


def test_3_son_kapi_serbest_metnin_ici_korunur():
    serbest = "  Başlık\n\n\n\nkod:   \n    girinti"
    t = S.son_kapi(serbest + "\n\n\nSORU: x", [], 3, metin_kaynagi="a")
    assert t.metin == serbest + "\n\nSorular:\n- x (a)"


def test_3_join_fazla_bos_satir_yok():
    assert _join("Baş.\n", "Gövde.\n\n", "\nSon.") == "Baş.\n\nGövde.\n\nSon."
    assert _join("a", "", "b") == "a\n\nb"
    assert "\n\n\n" not in _join("a\n\n\n", "\n\nb")


class _Route(FakeModels):
    def __init__(self, merged, agent_text):
        super().__init__(route(("a", "yap")), agent_text)
        self.merged = merged

    def __call__(self, model, messages, **kw):
        if "birleştiriyorsun" in messages[0]["content"]:
            return fake_response(self.merged)
        return super().__call__(model, messages, **kw)


@pytest.mark.parametrize("merged", ["Birleşik cevap.\n\n", "Birleşik cevap.\n\nSORU: y"])
def test_3_route_yolu_birlesik_mesajda_fazla_bos_satir_yok(tmp_path, merged):
    office = make_office(tmp_path)
    fake = _Route(merged, "Bitti.\nSORU: Hangi gün?")
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert "Sorular:\n- Hangi gün? (a)" in reply.text
    assert "\n\n\n" not in reply.text


# --- 4: physics-partner SORU: etiketini göndermez --------------------------------------------------------
def test_4_clean_proactive_etiketsiz():
    tools = _pp_tools()
    assert tools.clean_proactive("SORU: Hangi kanun?") == "Hangi kanun?"
    assert tools.clean_proactive(_turn("SORU: Hangi kanun?")) == "Hangi kanun?"
    # satır ortasındaki SORU: kelimesine dokunulmaz
    assert tools.clean_proactive("Bu SORU: kısmı neyi soruyor?") == "Bu SORU: kısmı neyi soruyor?"


def test_4_take_turn_etiketsiz(tmp_path):
    tools = _pp_tools()
    store = Store(tmp_path / "office.db")
    call = lambda model, messages, **kw: fake_response(_turn("Bir adım geri.\nSORU: Neden?"))  # noqa: E731
    msg, _, hamle = tools.take_turn("x", tools.new_state("x"), store=store, task_id="t", call=call,
                                    env={"GROQ_API_KEY": "k", "PHYSICS_DIR": str(tmp_path)},
                                    chain=["groq/x"])
    assert msg == "Bir adım geri.\nNeden?" and hamle == "soru"
    call2 = lambda model, messages, **kw: fake_response(_turn("Bu SORU: kısmı ne?"))  # noqa: E731
    msg2, _, _ = tools.take_turn("x", tools.new_state("x"), store=store, task_id="t", call=call2,
                                 env={"GROQ_API_KEY": "k", "PHYSICS_DIR": str(tmp_path)}, chain=["groq/x"])
    assert msg2 == "Bu SORU: kısmı ne?"


def test_4_zamanlayici_etiketsiz(tmp_path):
    (tmp_path / "cal.ics").write_text(
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//t//t//EN\nBEGIN:VEVENT\nUID:f1\nSUMMARY:FENS111 Fizik\n"
        "DTSTART:20261207T094500\nDTEND:20261207T105500\nEND:VEVENT\nEND:VCALENDAR\n")
    office = make(tmp_path, {})
    shutil.copytree(ROOT / "agents" / "physics-partner", office / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (office / "physics").mkdir(exist_ok=True)
    env = {"GEMINI_API_KEY": "k", "PHYSICS_DIR": str(office / "physics"), "CALENDAR_ICS": str(tmp_path / "cal.ics")}
    sahte = lambda model, messages, **kw: fake_response("SORU: Hangi kanun?")  # noqa: E731
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 0), functools.partial(run_agent, call=sahte), note, env=env)
    assert note.sent == [("physics-partner", "Hangi kanun?")]


def test_4_devir_etiketsiz_tek_soru_take_turn_ile_ayni(tmp_path):
    office = make_office(tmp_path, agents=("a",))
    shutil.copytree(ROOT / "agents" / "physics-partner", office / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (office / "physics").mkdir()
    call = lambda model, messages, **kw: fake_response(_turn("Bir adım geri.\nSORU: Neden?"))  # noqa: E731
    env = {**ENV, "PHYSICS_DIR": str(office / "physics")}
    reply = handle("Fizik partneri: selam", office_dir=office, call=call, env=env)
    tools = _pp_tools()
    msg, _, _ = tools.take_turn("selam", tools.new_state("selam"), store=Store(tmp_path / "x.db"), task_id="t",
                                call=call, env=env, chain=["groq/x"])
    assert reply.text == "Bir adım geri.\nNeden?" == msg
    assert "SORU:" not in reply.text and soru_sayisi(reply.text) == 1
    assert reply.questions == [] and reply.dropped_questions == []
