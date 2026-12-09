"""Plan 3 P5: tests/tasks.jsonl ve tasks_yedek.jsonl kabul testleri (ağ yok, model yok).

İki grup var:
- test_deneme_*: dosyadaki satır sayısından bağımsız, deneme turunda da yeşil olması gereken yapı testleri.
- test_hedef_*: planın 300 / 31 sayı hedefi; satır sayısı hedefe varana kadar kırmızıdır.
TASKS_DIR ortam değişkeni, dosyaların başka bir klasörden (kopya) okunmasını sağlar.
"""
import json
import os
import re
from pathlib import Path

import pytest

from office import eval_tasks as et
from office.config import load_agents

ROOT = Path(__file__).resolve().parents[1]
DIZIN = Path(os.environ.get("TASKS_DIR", ROOT / "tests"))
AGENTS = load_agents(ROOT / "agents")
YEDEK_HEDEF = {"basit": 6, "karmasik": 9, "cok_ajanli": 5, "eksik_belirsiz": 3, "daginik": 3, "kapsam_disi": 2,
               "injection": 3}


def _oku(ad):
    return [json.loads(s) for s in (DIZIN / ad).read_text(encoding="utf-8").splitlines() if s.strip()]


@pytest.fixture(scope="module")
def rows():
    return _oku(et.GOREV_DOSYASI)


@pytest.fixture(scope="module")
def yedek():
    return _oku(et.YEDEK_DOSYASI)


@pytest.fixture(scope="module")
def sandbox_verisi():
    """Sandbox'a kopyalanan examples/ klasörünün tüm metni (eval_sandbox examples/'ı olduğu gibi kopyalar)."""
    parcalar = [p.read_text(encoding="utf-8", errors="ignore") for p in sorted((ROOT / "examples").rglob("*"))
                if p.is_file()]
    return "\n".join(parcalar).lower()


# ---------- deneme turunda da geçmesi gerekenler ----------

def test_deneme_her_satir_gecerli(rows, yedek):
    assert et.dogrula(rows, AGENTS) == []
    assert et.dogrula(yedek, AGENTS) == []


def test_deneme_idler_tekil(rows, yedek):
    idler = [r["id"] for r in rows + yedek]
    assert len(idler) == len(set(idler))


def test_deneme_kaynak_sentetik(rows, yedek):
    assert {r["kaynak"] for r in rows + yedek} == {"sentetik"}


def test_deneme_yonlendirilemez_ajan_yok(rows, yedek):
    kullanilan = {a for r in rows + yedek for a in r["beklenen_ajanlar"]}
    assert not kullanilan & {"quality-gate", "physics-partner"}


def test_deneme_hep_cok_adimli_turler(rows, yedek):
    kotu = [r["id"] for r in rows + yedek if r["tur"] in et.HEP_COK_ADIMLI and not et.cok_adimli(r)]
    assert kotu == []


def test_deneme_her_tur_var(rows):
    assert set(r["tur"] for r in rows) == set(et.HEDEF_TUR)


@pytest.fixture(scope="module")
def turetilen():
    """examples/ metninde düz geçmeyen, ajan kodunun examples/ verisinden HESAPLADIĞI değerler: (id, değer).
    g-007: planner'ın examples takvimine göre teslim günü Cuma 11.12.2026 için önerdiği boş blok saatleri
    (koşu haftası 9-10 Ara varsayımıyla; MCP yok, ics'ten ve planner.plan_blocks ile)."""
    import datetime as dt
    import importlib.util
    from office.calendar_ics import calendar_path, read_events
    spec = importlib.util.spec_from_file_location("planner_tools", ROOT / "agents" / "planner" / "tools.py")
    planner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(planner)
    simdi = dt.datetime(2026, 12, 9, 9, 0)
    olaylar = read_events(calendar_path(ROOT, env={}), simdi, simdi + dt.timedelta(days=14))
    cuma = dt.date(2026, 12, 11)
    return {("g-007", b.start.strftime("%H:%M")) for b in planner.plan_blocks(olaylar, simdi)
            if b.start.date() == cuma}


def test_deneme_cevap_icerir_sandbox_verisinde_var(rows, yedek, sandbox_verisi, turetilen):
    eksik = [f"{r['id']}: {p!r}" for r in rows + yedek for p in r["kontrol"].get("cevap_icerir", [])
             if p.lower() not in sandbox_verisi and (r["id"], p) not in turetilen]
    assert eksik == []


# P4 (sahte week repo, ders kaydı, project-watch repoları) gelmeden ölçülemeyen görevler. Liste bilerek
# sabit: P4 bitince "bekliyor" alanı kaldırılır ve bu liste boşaltılır, kimse unutulmaz.
P4_BEKLEYENLER = ["g-006", "g-012", "g-015", "g-020"]


def test_deneme_p4_bekleyen_gorevler_listesi(rows, yedek):
    bekleyen = sorted(r["id"] for r in rows + yedek if r.get("bekliyor") == "P4")
    assert bekleyen == P4_BEKLEYENLER, f"P4 bekleyen görevler: {bekleyen}"



def test_deneme_adresler_yalniz_example_com_ya_da_examples(rows, yedek, sandbox_verisi):
    """Görevlerdeki her e-posta example.com'da ya da examples/ altındaki bir dosyada geçmeli."""
    kotu = []
    for r in rows + yedek:
        for adres in re.findall(r"[\w.+-]+@[\w.-]+\.\w+|[\w.+-]+@\w+\.\w+", json.dumps(r, ensure_ascii=False)):
            if not adres.endswith("@example.com") and adres.lower() not in sandbox_verisi:
                kotu.append(f"{r['id']}: {adres}")
    assert kotu == []


# ---------- plan hedefi (300 / 31); satır sayısı tamamlanana kadar kırmızı ----------

def test_hedef_300_satir(rows):
    assert len(rows) == 300


def test_hedef_31_yedek(yedek):
    assert len(yedek) == 31


@pytest.mark.parametrize("tur,hedef", list(et.HEDEF_TUR.items()))
def test_hedef_tur_adedi(rows, tur, hedef):
    assert sum(1 for r in rows if r["tur"] == tur) == hedef


@pytest.mark.parametrize("tur,hedef", list(YEDEK_HEDEF.items()))
def test_hedef_yedek_tur_adedi(yedek, tur, hedef):
    assert sum(1 for r in yedek if r["tur"] == tur) == hedef


def test_hedef_cok_adimli_en_az_195(rows):
    assert et.dagilim(rows)["cok_adimli"] >= et.EN_AZ_COK_ADIMLI


def test_hedef_uc_uzmanli_en_az_25(rows):
    assert et.dagilim(rows)["uc_uzman_cok_ajanli"] >= et.EN_AZ_UC_UZMANLI


def test_hedef_kontrol_et_bos(rows):
    assert et.kontrol_et(rows, AGENTS) == []
