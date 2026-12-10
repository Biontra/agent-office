"""Tek mesaj yapısında bağımsız kontrolün bulduğu altı hatanın kırmızı testleri. Kural: kullanıcı tek birleşik mesaj
alır; sorular yalnız uzmanların ayrı satırdaki `SORU:` satırlarından gelir, en çok questions.max tane; serbest
metin bayt bayt kalır; gitmeyen her soru görünür bir kayda nedeniyle ve kaynağıyla düşer."""

import json
import logging
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

import office.scheduler as sch
import office.secretary as secretary_mod
import office.sorular as S
from office.agent_runner import AgentOutput
from office.secretary import handle
from office.store import Store
from tests.conftest import fake_response
from tests.test_scheduler import Notifier, make, run_tick
from tests.test_secretary import ENV, FakeModels, make_office
from tests.test_conversation_log import konusmalar
from tests.test_sorular import bolum

ROOT = Path(__file__).resolve().parents[1]


# --- 1. atılan sorular WARNING düzeyinde tek özet satırı: uvicorn ayarında görünür -----------------------
def test_atilan_soru_uvicorn_log_ayarinda_gorunur():
    kod = (
        "import logging.config, uvicorn.config\n"
        "logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)\n"
        "import office.sorular as S\n"
        "S.son_kapi('Tamam.', [('a', ['Bir?', 'İki?', 'Üç?', 'Dört?'])], 3)\n"
    )
    r = subprocess.run([sys.executable, "-c", kod], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "(tavan) a: Dört?" in r.stderr


def test_atilan_sorular_tek_warning_kaydi(caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    sorular = [f"soru {i}?" for i in range(50000)]
    t0 = time.perf_counter()
    t = S.son_kapi("x", [("a", sorular), ("quality-gate", ["Denetçi?"])], 3)
    assert time.perf_counter() - t0 < 0.1
    kayitlar = [r for r in caplog.records if r.name == "office.sorular"]
    assert len(kayitlar) == 1 and kayitlar[0].levelno == logging.WARNING
    assert len(t.atilanlar) == 50000 - 3 + 1
    metin = kayitlar[0].getMessage()
    # özet sınırlı: ilk 10 atılan soru nedeni ve kaynağıyla, kalanı +N; tam liste t.atilanlar'da
    assert "(tavan) a: soru 3?" in metin and "(tavan) a: soru 12?" in metin and "soru 13?" not in metin
    assert metin.startswith("49998 soru") and metin.endswith(" | +49988")
    assert t.atilanlar[-1] == {"soru": "Denetçi?", "kaynak": "quality-gate", "neden": "kaynak dışı"}


def test_atilan_soru_yoksa_log_yok(caplog):
    caplog.set_level("INFO", logger="office.sorular")
    S.son_kapi("x", [("a", ["Bir?"])], 3)
    assert caplog.records == []


# --- 2. hassas ajan: telefona soru metni gitmez, sayısı gider; sorular ve sonuç konuşma kaydında ----------
def test_hassas_bildirim_soru_sayisi_ve_konusma_kaydi(tmp_path):
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"], "sensitive": True}})
    runner = lambda spec, task, context, **kw: AgentOutput(spec.name, "Banka: 4000 TL.",
                                                           sorular=["Gizli soru?", "İkinci gizli?"])
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 0), runner, notifier=note)
    assert len(note.sent) == 1
    ajan, govde = note.sent[0]
    assert ajan == "a" and govde == "Yeni sonuç hazır, 2 soru var."
    assert "Gizli" not in govde and "4000" not in govde and "İkinci" not in govde
    store = Store(office / "memory" / "office.db")
    assert [n["text"] for n in store.notifications()] == [govde]
    kayit = [c["cevap"] for c in konusmalar(store)]
    assert kayit == ["Banka: 4000 TL.\n\nSorular:\n- Gizli soru? (a)\n- İkinci gizli? (a)"]


def test_hassas_bildirim_sorusuz_eski_govde_ve_sonuc_kayitta(tmp_path):
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"], "sensitive": True}})
    runner = lambda spec, task, context, **kw: AgentOutput(spec.name, "Banka: 4000 TL.")
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 0), runner, notifier=note)
    assert note.sent == [("a", "Yeni sonuç hazır.")]
    assert [c["cevap"] for c in konusmalar(Store(office / "memory" / "office.db"))] == ["Banka: 4000 TL."]


def test_hassas_olmayan_bildirim_degismez(tmp_path):
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"]}})
    runner = lambda spec, task, context, **kw: AgentOutput(spec.name, "Hazır.", sorular=["Bir?"])
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 0), runner, notifier=note)
    assert note.sent == [("a", "Hazır.\n\nSorular:\n- Bir? (a)")]


# --- 3. gerçek physics-partner devri ---------------------------------------------------------------------
DUZ4 = "Hangi ders？ Hangi gün？ Kaç saat？ Kime？"
SORU1 = "Bir şey soracağım.\nSORU: Hangi ders?"  # partner tek soru sorar (check_turn kuralı)


def _turn(mesaj):
    return json.dumps({"hamle": "soru", "mesaj": mesaj, "iddia_mi": False,
                       "degerlendirme": {"durum": "henüz sınanmadı", "gerekce": ""}, "basamak": 1,
                       "acik_itiraz": "", "tarih_notlari": []}, ensure_ascii=False)


def _gercek_partner(tmp_path, mesaj, tavan=None):
    office = make_office(tmp_path, agents=("a",))
    shutil.copytree(ROOT / "agents" / "physics-partner", office / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (office / "physics").mkdir()
    if tavan is not None:
        yol = office / "office.yaml"
        yol.write_text(yol.read_text() + f"questions:\n  max: {tavan}\n")
    sistemler = []

    def call(model, messages, **kw):
        sistemler.append(messages[0]["content"])
        return fake_response(_turn(mesaj))
    env = {**ENV, "PHYSICS_DIR": str(office / "physics")}
    reply = handle("/fizik selam", office_dir=office, call=call, env=env)
    return reply, sistemler


@pytest.mark.parametrize("tavan", [None, 2])
def test_gercek_devir_kapi_disi_metin_aynen(tmp_path, tavan, caplog):
    # devir ajanı tek-mesaj soru kapısının parçası değil: SORU notu yok; partner kendi temizliğinde satır başı
    # "SORU:" etiketini atar, metin take_turn çıktısıyla bayt bayt aynen gider (tek soru, etiketsiz)
    caplog.set_level("WARNING", logger="office.sorular")
    reply, sistemler = _gercek_partner(tmp_path, SORU1, tavan)
    assert sistemler and all("SORU: ..." not in s for s in sistemler)
    import importlib.util
    spec = importlib.util.spec_from_file_location("pp_tools_h", ROOT / "agents" / "physics-partner" / "tools.py")
    tools = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools)
    tur, _, _ = tools.take_turn("selam", tools.new_state("selam"), store=Store(tmp_path / "tt.db"), task_id="t",
                                call=lambda *a, **kw: fake_response(_turn(SORU1)),
                                env={"GROQ_API_KEY": "k", "PHYSICS_DIR": str(tmp_path)}, chain=["groq/x"])
    assert reply.text == tur == "Bir şey soracağım.\nHangi ders?"
    assert secretary_mod.soru_sayisi(reply.text) == 1 and "SORU:" not in reply.text
    assert reply.questions == [] and reply.dropped_questions == []
    assert caplog.records == []


def test_gercek_devir_duz_metin_dort_soru_check_turn_reddeder(tmp_path, caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    reply, sistemler = _gercek_partner(tmp_path, DUZ4)
    assert len(sistemler) == 2  # düz metindeki 4 soru (？) check_turn'de reddedildi, bir kez yeniden istendi
    assert DUZ4 not in reply.text and "Hangi gün" not in reply.text
    assert reply.questions == []
    assert "düz metinde soru" not in caplog.text


@pytest.mark.parametrize("isaret", ["?", "？", "⸮", "¿", "؟"])
def test_check_turn_her_soru_isaretini_sayar(isaret):
    import importlib.util
    spec = importlib.util.spec_from_file_location("pp_tools", ROOT / "agents" / "physics-partner" / "tools.py")
    tools = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools)
    turn = json.loads(_turn(f"Hangi ders{isaret} Hangi gün{isaret}"))
    assert "mesajda birden çok soru var" in tools.check_turn(turn, {})
    turn = json.loads(_turn(f"Hangi ders{isaret}"))
    assert tools.check_turn(turn, {}) == []


# --- 4. karışık kod çitleri: açan çitin karakteri ve uzunluğu --------------------------------------------
@pytest.mark.parametrize("kod", [
    "```\n~~~\nSORU: kod1?\n~~~\n```",
    "````\n```\nSORU: kod2?\n```\n````",
    "~~~~\n~~~\nSORU: kod3?\n~~~\n~~~~",
    "```\n~~~~\nSORU: kod4?\n````",          # kapatan: aynı karakter, en az açan kadar uzun
])
def test_karisik_cit_kodu_korur(kod):
    metin, sorular = S.soru_satirlari(f"Kod:\n{kod}\nSORU: Gerçek mi?")
    assert metin == f"Kod:\n{kod}" and sorular == ["Gerçek mi?"]
    t = S.son_kapi(f"Kod:\n{kod}\nSORU: Gerçek mi?", [], 3, metin_kaynagi="a")
    assert t.metin == f"Kod:\n{kod}\n\nSorular:\n- Gerçek mi? (a)"


def test_kisa_cit_uzun_citi_kapatmaz():
    girdi = "````\nSORU: içeride?\n```\nSORU: hâlâ içeride?\n````\nSORU: Dışarıda mı?"
    metin, sorular = S.soru_satirlari(girdi)
    assert sorular == ["Dışarıda mı?"] and metin == girdi[:girdi.rindex("\nSORU:")]


def test_bilgi_dizgili_cit_kapatmaz():
    girdi = "```\nSORU: içeride?\n```python\nSORU: hâlâ içeride?\n```\nSORU: Dışarıda mı?"
    metin, sorular = S.soru_satirlari(girdi)
    assert sorular == ["Dışarıda mı?"]


def test_kapanmayan_karisik_cit_gizlemez():
    metin, sorular = S.soru_satirlari("````\nSORU: Gizlenemez mi?\n```")  # kısa çit uzunu kapatmaz
    assert sorular == ["Gizlenemez mi?"] and metin == "````\n```"


@pytest.mark.parametrize("satir", ["```a", "````", "~~~ x"])
def test_cok_kapanmayan_cit_dogrusal(satir):
    girdi = (satir + "\n") * 50000 + "SORU: Son mu?"
    t0 = time.perf_counter()
    metin, sorular = S.soru_satirlari(girdi)
    assert time.perf_counter() - t0 < 0.1
    assert sorular == ["Son mu?"]


# --- 5. hata metni soru kaynağı değildir ----------------------------------------------------------------
NO_MODEL_USER_TEXT = secretary_mod.NO_MODEL_USER_TEXT
HATA = secretary_mod.NoModelAvailable(["m"], errors=["hata\nSORU: Bu sızdı mı?"])


def test_plan_hatasi_metni_bayt_bayt(tmp_path, monkeypatch):
    def down(*a, **k):
        raise HATA
    monkeypatch.setattr(secretary_mod, "make_plan", down)
    reply = handle("x", office_dir=make_office(tmp_path), call=FakeModels({"kind": "answer", "answer": "x"}),
                   env=ENV, handoff=False)
    # kullanıcı sade metni bayt bayt görür; teknik ayrıntı (ve içindeki SORU satırı) ona gitmez
    assert reply.kind == "error" and reply.text == NO_MODEL_USER_TEXT
    assert "Sorular:" not in reply.text and reply.questions == []


def test_birlestirme_hatasi_metni_bayt_bayt(tmp_path, monkeypatch):
    office = make_office(tmp_path)

    def complete(chain, messages, **kw):
        raise HATA
    monkeypatch.setattr(secretary_mod, "complete", complete)
    monkeypatch.setattr(secretary_mod, "make_plan", lambda *a, **k: secretary_mod.Plan(
        kind="route", steps=[("a", "yap")]))
    monkeypatch.setattr(secretary_mod, "run_agent", lambda spec, task, ctx, **kw: AgentOutput(
        spec.name, str(HATA), errors=[str(HATA)]))
    reply = handle("x", office_dir=office, call=None, env=ENV, handoff=False)
    assert reply.kind == "error" and reply.text.startswith(NO_MODEL_USER_TEXT)
    assert "Hiçbir modele ulaşamadım" not in reply.text
    assert "Sorular:" not in reply.text and reply.questions == []


def test_devir_hatasi_metni_bayt_bayt(tmp_path, monkeypatch):
    from types import SimpleNamespace
    office = make_office(tmp_path, agents=("a",))
    shutil.copytree(ROOT / "agents" / "physics-partner", office / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))

    def take_turn(*a, **k):
        raise HATA
    fake = SimpleNamespace(new_state=lambda s: {}, take_turn=take_turn, closing_card=lambda st: "")
    monkeypatch.setattr(secretary_mod, "load_tools", lambda spec: fake)
    reply = handle("/fizik selam", office_dir=office, call=None, env=ENV)
    assert reply.kind == "error" and reply.text == NO_MODEL_USER_TEXT and reply.questions == []


# --- bilgi: yanlış biçimler yakalanmaz, yalnız uyarı düşer ----------------------------------------------
@pytest.mark.parametrize("satir", ["soru: Hangi gün?", "**SORU:** Hangi gün?", "- SORU: Hangi gün?"])
def test_yanlis_bicim_yakalanmaz_uyari_duser(satir, caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    metin = f"Hazır.\n{satir}"
    assert S.soru_satirlari(metin) == (metin, [])
    assert S.duz_soru_uyar("a", metin) == 1
    assert "düz metinde soru: a (1 soru işareti" in caplog.text
