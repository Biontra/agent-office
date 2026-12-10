from pathlib import Path

import pytest

from office import fx
from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent
XML = """<?xml version="1.0" encoding="UTF-8"?>
<Tarih_Date Tarih="09.12.2026" Date="12/09/2026" Bulten_No="2026/230">
<Currency CrossOrder="0" Kod="USD" CurrencyCode="USD"><Isim>ABD DOLARI</Isim>
<Unit>1</Unit><ForexBuying>42.1000</ForexBuying><ForexSelling>42.2500</ForexSelling></Currency>
<Currency Kod="EUR" CurrencyCode="EUR"><Unit>1</Unit><ForexSelling>49.0000</ForexSelling></Currency>
</Tarih_Date>"""


@pytest.fixture(autouse=True)
def temiz():
    fx._CACHE.clear()


def test_parse_xml():
    assert fx.parse_usd(XML) == (42.25, "09.12.2026")


@pytest.mark.parametrize("bad", ["", "<not xml", "<Tarih_Date Tarih='09.12.2026'></Tarih_Date>",
                                 XML.replace("42.2500", "abc"), XML.replace("09.12.2026", "x", 1)])
def test_parse_bozuk(bad):
    assert fx.parse_usd(bad) is None


def test_cevirme_9_usd():
    r = fx.usd_try(fetch=lambda: XML)
    assert r["ok"] and r["rate"] == 42.25 and r["date"] == "09.12.2026"
    assert fx.to_try(9.00, r) == "9.00 USD ≈ 380.25 TL, TCMB 09.12.2026 satış kuru 42.2500"


def test_ag_hatasi_cokmez():
    def boom():
        raise OSError("ağ yok")
    r = fx.usd_try(fetch=boom)
    assert r == {"ok": False, "text": "kur alınamadı"}
    assert fx.to_try(9.0, r) is None


def test_bozuk_xml_cokmez():
    assert fx.usd_try(fetch=lambda: "<x")["ok"] is False


def test_ayni_gun_onbellek():
    n = []
    def f():
        n.append(1)
        return XML
    fx.usd_try(fetch=f, today="2026-12-09")
    fx.usd_try(fetch=f, today="2026-12-09")
    assert len(n) == 1
    fx.usd_try(fetch=f, today="2026-12-10")
    assert len(n) == 2


def test_hata_onbelleklenmez():
    fx.usd_try(fetch=lambda: "<x", today="2026-12-09")
    assert fx.usd_try(fetch=lambda: XML, today="2026-12-09")["ok"]


def test_ajan_araci_ve_kaynak():
    spec = load_agents(ROOT / "agents")["subscriptions"]
    assert "fx.usd_try" in spec.tools
    prompt = (spec.dir / "prompt.md").read_text()
    assert "12.50 USD" in prompt and "TCMB" in prompt
    mod = load_tools(spec)
    fx._CACHE.clear()
    src = mod.gather("abonelikler", {"fx_fetch": lambda: XML, "today": __import__("datetime").date(2026, 12, 9),
                                     "env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement")}})
    assert "TCMB 09.12.2026 satış kuru" in src["kur"]
    assert "USD ≈" in src["kur"]


def test_ajan_kur_yoksa_uydurmaz():
    mod = load_tools(load_agents(ROOT / "agents")["subscriptions"])
    def boom():
        raise OSError
    src = mod.gather("x", {"fx_fetch": boom, "today": __import__("datetime").date(2026, 12, 9),
                           "env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement")}})
    assert src["kur"] == "kur alınamadı"


def test_basarili_cekis_diske_yazar():
    import json
    fx.usd_try(fetch=lambda: XML)
    assert json.loads(fx.DISK_PATH.read_text()) == {"rate": 42.25, "date": "09.12.2026"}
    assert not list(fx.DISK_PATH.parent.glob("*.tmp"))


def _boom():
    raise OSError("ağ yok")


def test_ag_yok_disk_kaydi_eski_kur():
    fx.usd_try(fetch=lambda: XML)
    fx._CACHE.clear()
    r = fx.usd_try(fetch=_boom)
    assert r["ok"] and r["eski"] is True and r["rate"] == 42.25
    assert fx.to_try(9.0, r) == "9.00 USD ≈ 380.25 TL (internet yok; TCMB 09.12.2026 son bilinen satış kuru 42.2500)"


def test_ag_yok_kayit_yok():
    r = fx.usd_try(fetch=_boom)
    assert r == {"ok": False, "text": "kur alınamadı"}


@pytest.mark.parametrize("icerik", ["", "{bozuk", "[]", '{"rate": "x", "date": "09.12.2026"}',
                                    '{"rate": -1, "date": "09.12.2026"}', '{"rate": 40, "date": "yanlis"}'])
def test_bozuk_onbellek_cokmez(icerik):
    fx.DISK_PATH.write_text(icerik)
    assert fx.usd_try(fetch=_boom) == {"ok": False, "text": "kur alınamadı"}


def test_bozuk_xml_de_eski_kura_duser():
    fx.usd_try(fetch=lambda: XML)
    fx._CACHE.clear()
    assert fx.usd_try(fetch=lambda: "<x")["eski"] is True


def _xml(sell, unit=None):
    u = f"<Unit>{unit}</Unit>" if unit is not None else ""
    return (f'<Tarih_Date Tarih="09.12.2026"><Currency Kod="USD" CurrencyCode="USD">{u}'
            f"<ForexSelling>{sell}</ForexSelling></Currency></Tarih_Date>")


def test_unit_100_bolunur():
    assert fx.parse_usd(_xml("4225.00", 100)) == (42.25, "09.12.2026")
    assert fx.parse_usd(_xml("42.25", 1)) == (42.25, "09.12.2026")


@pytest.mark.parametrize("unit", ["0", "-1", "abc", "", "inf", "nan"])
def test_unit_gecersiz_none(unit):
    assert fx.parse_usd(_xml("42.25", unit)) is None


@pytest.mark.parametrize("sell", ["inf", "-inf", "nan", "Infinity"])
def test_sonsuz_nan_gecersiz(sell):
    assert fx.parse_usd(_xml(sell, 1)) is None


@pytest.mark.parametrize("icerik", ['{"rate": Infinity, "date": "09.12.2026"}',
                                    '{"rate": -Infinity, "date": "09.12.2026"}',
                                    '{"rate": NaN, "date": "09.12.2026"}'])
def test_diskte_sonsuz_nan_kayit_yok_sayilir(icerik):
    fx.DISK_PATH.write_text(icerik)
    assert fx._load() is None
    assert fx.usd_try(fetch=_boom) == {"ok": False, "text": "kur alınamadı"}


def test_kaydet_klasor_yoksa_olusturur(tmp_path, monkeypatch):
    import json
    hedef = tmp_path / "yok" / "alt" / "fx_son_kur.json"
    monkeypatch.setattr(fx, "DISK_PATH", hedef)
    fx.usd_try(fetch=lambda: XML)
    assert json.loads(hedef.read_text()) == {"rate": 42.25, "date": "09.12.2026"}


def test_ajan_kaynagi_kur_degeri_ve_tarih_icerir():
    import datetime
    mod = load_tools(load_agents(ROOT / "agents")["subscriptions"])
    ctx = {"fx_fetch": lambda: XML, "today": datetime.date(2026, 12, 9), "env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement")}}
    kur = mod.gather("x", ctx)["kur"]
    assert "42.2500" in kur and "09.12.2026" in kur


def test_ajan_kaynagi_eski_kurda_isaretli():
    import datetime
    mod = load_tools(load_agents(ROOT / "agents")["subscriptions"])
    ctx = {"today": datetime.date(2026, 12, 9), "env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement")}}
    ctx["fx_fetch"] = lambda: XML
    mod.gather("x", ctx)
    fx._CACHE.clear()
    ctx["fx_fetch"] = _boom
    kur = mod.gather("x", ctx)["kur"]
    assert "internet yok" in kur and "son bilinen" in kur and "42.2500" in kur and "09.12.2026" in kur
