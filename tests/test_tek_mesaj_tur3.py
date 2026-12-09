"""Tek mesaj 3. düzeltme turu. physics-partner bir devir ajanıdır: kullanıcıyla doğrudan, tek tek soru sorarak
çalışır; tek-mesaj soru kapısının parçası değildir. Beklentiler düz literal; kapının sabitleri kullanılmaz."""

import json
import shutil
import sqlite3
import time
import importlib.util
from datetime import datetime
from pathlib import Path

import pytest

import office.sorular as S
import ui.app as ui_app
from office.agent_runner import AgentOutput, _system_prompt
from office.config import AgentSpec
from office.secretary import handle, soru_sayisi
from tests.conftest import fake_response
from tests.test_scheduler import Notifier, make, run_tick
from tests.test_secretary import ENV, make_office

ROOT = Path(__file__).resolve().parents[1]
NOT = "ayrı satırda `SORU: ...` biçiminde yaz"  # ortak soru kuralının düz metni


def konusmalar(db) -> list[dict]:
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM conversations ORDER BY id")]


def _turn(mesaj):
    return json.dumps({"hamle": "soru", "mesaj": mesaj, "iddia_mi": False,
                       "degerlendirme": {"durum": "henüz sınanmadı", "gerekce": ""}, "basamak": 1,
                       "acik_itiraz": "", "tarih_notlari": []}, ensure_ascii=False)


def _partner(tmp_path, mesaj):
    office = make_office(tmp_path, agents=("a",))
    shutil.copytree(ROOT / "agents" / "physics-partner", office / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (office / "physics").mkdir()
    sistemler = []

    def call(model, messages, **kw):
        sistemler.append(messages[0]["content"])
        return fake_response(_turn(mesaj))
    env = {**ENV, "PHYSICS_DIR": str(office / "physics")}
    return handle("Fizik partneri: selam", office_dir=office, call=call, env=env), sistemler


def _pp_tools():
    spec = importlib.util.spec_from_file_location("pp_tools3", ROOT / "agents" / "physics-partner" / "tools.py")
    tools = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools)
    return tools


# --- 1. physics-partner kapının dışında --------------------------------------------------------------
def test_k1_partner_dogal_sorusu_bayt_bayt_gider(tmp_path, caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    reply, sistemler = _partner(tmp_path, "Sence ivme neden sıfır?")
    assert len(sistemler) == 1  # reddedilmedi, yeniden istenmedi
    assert reply.text == "Sence ivme neden sıfır?"
    assert reply.questions == [] and reply.dropped_questions == []
    assert caplog.records == []


def test_k1_partner_soru_satiri_da_oldugu_gibi_kalir(tmp_path):
    # partner satır başı "SORU:" etiketini kendi temizliğinde atar: metin take_turn çıktısıyla bayt bayt aynı
    mesaj = "Bir adım geri gidelim.\nSORU: Kütle neden önemli?"
    reply, _ = _partner(tmp_path, mesaj)
    tools = _pp_tools()
    from office.store import Store
    tur, _, _ = tools.take_turn("selam", tools.new_state("selam"), store=Store(tmp_path / "tt.db"), task_id="t",
                                call=lambda *a, **kw: fake_response(_turn(mesaj)),
                                env={"GROQ_API_KEY": "k", "PHYSICS_DIR": str(tmp_path)}, chain=["groq/x"])
    assert reply.text == tur == "Bir adım geri gidelim.\nKütle neden önemli?" and reply.questions == []
    assert soru_sayisi(reply.text) == 1 and "SORU:" not in reply.text


def test_partner_sistem_metninde_soru_notu_yok(tmp_path):
    _, sistemler = _partner(tmp_path, "Sence ivme neden sıfır?")
    assert sistemler and all(NOT not in s for s in sistemler)


@pytest.mark.parametrize("isaret", ["?", "？", "﹖", "⁇", "⁈", "⁉", "¿", "؟", "⸮"])
def test_check_turn_tum_isaretler(isaret):
    tools = _pp_tools()
    assert tools.check_turn(json.loads(_turn(f"Sence ivme neden sıfır{isaret}")), {}) == []
    assert "mesajda birden çok soru var" in tools.check_turn(
        json.loads(_turn(f"Neden{isaret} Nasıl{isaret}")), {})


# --- K2: agent_runner sistem metni ---------------------------------------------------------------------
def test_k2_handoff_only_ajanda_soru_notu_yok_normalde_var(tmp_path):
    devir = AgentSpec("p", "partner", "groq/x", handoff_only=True, dir=tmp_path)
    normal = AgentSpec("a", "uzman", "groq/x", dir=tmp_path)
    assert NOT not in _system_prompt(devir)
    assert NOT in _system_prompt(normal)


def test_k2_zamanlayici_yolunda_handoff_only_notsuz(tmp_path):
    from office.agent_runner import run_agent
    from office.store import Store
    sistemler = []

    def call(model, messages, **kw):
        sistemler.append(messages[0]["content"])
        return fake_response("Tamam.")
    for spec in (AgentSpec("p", "partner", "groq/x", handoff_only=True, dir=tmp_path),
                 AgentSpec("a", "uzman", "groq/x", dir=tmp_path)):
        run_agent(spec, "Proaktif kontrol", {"previous": []}, store=Store(tmp_path / "o.db"), task_id="t",
                  call=call, env=ENV)
    assert len(sistemler) == 2 and NOT not in sistemler[0] and NOT in sistemler[1]


# --- 2 / K3: tek soru işareti kümesi -------------------------------------------------------------------
def test_k3_dort_duz_soru_uyari(caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    assert S.duz_soru_uyar("a", "Bir⁇ İki﹖ Üç⁉ Dört⁈") == 4
    assert "düz metinde soru: a (4 soru işareti" in caplog.text


def test_k3_zamanlayicida_uzman_uyarisi(tmp_path, caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"]}})
    runner = lambda spec, task, context, **kw: AgentOutput(spec.name, "Bir⁇ İki﹖ Üç⁉ Dört⁈")
    run_tick(office, datetime(2026, 12, 7, 9, 0), runner, notifier=Notifier())
    assert "düz metinde soru: a (4 soru işareti" in caplog.text


def test_soru_sayisi_ters_soru_isaretini_sayar():
    assert soru_sayisi("Ne¿") == 1


# --- 3 / K4: panel ucu yok, bildirim panel demez ---------------------------------------------------------
def test_k4_conversations_ucu_yok(tmp_path):
    app = ui_app.create_app(office_dir=make_office(tmp_path), load_env=False)
    assert "/conversations" not in [getattr(r, "path", "") for r in app.routes]
    from office.store import Store
    assert not hasattr(Store, "conversations")


def test_k4_hassas_bildirim_panel_demez_kayit_kalir(tmp_path):
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"], "sensitive": True}})
    runner = lambda spec, task, context, **kw: AgentOutput(spec.name, "Banka: 4000 TL.",
                                                           sorular=["Gizli soru?", "İkinci gizli?"])
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 0), runner, notifier=note)
    assert note.sent == [("a", "Yeni sonuç hazır, 2 soru var.")]
    assert [k["cevap"] for k in konusmalar(office / "memory" / "office.db")] == [
        "Banka: 4000 TL.\n\nSorular:\n- Gizli soru? (a)\n- İkinci gizli? (a)"]


def test_k4_hassas_bildirim_sorusuz_panel_demez(tmp_path):
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"], "sensitive": True}})
    runner = lambda spec, task, context, **kw: AgentOutput(spec.name, "Banka: 4000 TL.")
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 0), runner, notifier=note)
    assert len(note.sent) == 1 and "panel" not in note.sent[0][1].lower()


# --- 4 / K5: 4 boşluk girintili çit çit değildir -------------------------------------------------------
def test_k5_dort_bosluk_girintili_cit_sayilmaz():
    metin = "Not:\n    ```\nSORU: x?\n    ```"
    assert S.soru_satirlari(metin) == ("Not:\n    ```\n    ```", ["x?"])


def test_uc_bosluk_girintili_cit_sayilir():
    metin = "   ```\nSORU: x?\n   ```"
    assert S.soru_satirlari(metin) == (metin, [])


# --- 5 / K6: log sınırı ve hız ------------------------------------------------------------------------
def test_k6_atilan_log_sinirli(caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    sorular = [f"Soru {i} " + "u" * 300 + "?" for i in range(10_003)]
    toplam = S.son_kapi("Tamam.", [("a", sorular)], 3)
    assert len(toplam.atilanlar) == 10_000
    kayit = [r.getMessage() for r in caplog.records]
    assert len(kayit) == 1
    print(f"\nlog uzunlugu: {len(kayit[0].encode())} bayt")
    assert len(kayit[0].encode()) < 5000
    assert kayit[0].startswith("10000 soru kullanıcıya gitmedi")
    assert "+9990" in kayit[0]
    assert "u" * 201 not in kayit[0]


def test_k6_soru_sayisi_hizli():
    t = time.perf_counter()
    soru_sayisi("Sorular:\n" * 50000)
    sure = time.perf_counter() - t
    print(f"\nsoru_sayisi suresi: {sure:.4f} sn")
    assert sure < 0.2
