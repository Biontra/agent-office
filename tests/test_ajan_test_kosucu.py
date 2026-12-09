import json
from pathlib import Path

import pytest

from tools import ajan_test as at

ROOT = Path(__file__).resolve().parents[1]


def test_icermeli_turkce_buyuk_kucuk_ve_bosluk():
    r = at.puanla("Çalışma   PLANI hazır", {"icermeli": ["çalışma plani", "HAZIR"]})
    assert r["gecti"] and r["eksik_icermeli"] == []
    assert at.puanla("ISIK ve ışık", {"icermeli": ["IŞIK"]})["gecti"]
    assert at.puanla("İstanbul", {"icermeli": ["istanbul"]})["gecti"]


def test_icermeli_eksik_bildirilir():
    r = at.puanla("merhaba", {"icermeli": ["merhaba", "dünya"]})
    assert not r["gecti"] and r["eksik_icermeli"] == ["dünya"]


def test_icermeli_biri():
    # biri var -> geçer (any->all mutasyonunu yakalar: "armut" yok)
    assert at.puanla("yalnız elma", {"icermeli_biri": [["elma", "armut"]]})["gecti"]
    assert at.puanla("yalnız armut", {"icermeli_biri": [["elma", "armut"]]})["gecti"]
    # hiçbiri yok -> kalır
    r = at.puanla("xyz", {"icermeli_biri": [["elma", "armut"]]})
    assert not r["gecti"] and r["eksik_icermeli"] == ["biri: elma | armut"]
    # iki grup: biri tutmazsa kalır
    assert not at.puanla("elma", {"icermeli_biri": [["elma"], ["kiraz", "muz"]]})["gecti"]


def test_nfd_buyuk_i_noktali():
    nfd = "I\u0307stanbul"
    assert at.puanla(nfd, {"icermeli": ["istanbul"]})["gecti"]
    assert at.puanla("istanbul", {"icermeli": [nfd]})["gecti"]


@pytest.mark.parametrize("anahtar,deger", [("icermeli", ["a", ""]), ("icermeli_biri", [["a", "  "]]),
                                           ("icermemeli", [" \t"])])
def test_bos_beklenen_dize_hata(tmp_path, anahtar, deger):
    f = tmp_path / "g.jsonl"
    f.write_text(json.dumps({"id": "g7", "gorev": "x", "beklenen": {anahtar: deger}}) + "\n")
    with pytest.raises(ValueError, match="g7"):
        at.gorevleri_yukle(f)


def test_db_yolu_buyuk_kucuk_ve_sert_bag(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        at.guvenli_db_yolu(ROOT / "memory" / "OFFICE.db")
    gercek = tmp_path / "office.db"
    gercek.write_text("x")
    monkeypatch.setattr(at, "GERCEK_DB", gercek.resolve())
    sert = tmp_path / "baska.db"
    import os
    os.link(gercek, sert)
    with pytest.raises(ValueError):
        at.guvenli_db_yolu(sert)
    with pytest.raises(ValueError):
        at.guvenli_db_yolu(tmp_path / "-wal" / ".." / "office.db-wal")
    ok = tmp_path / "diger.db"
    ok.write_text("y")
    assert at.guvenli_db_yolu(ok) == ok


def test_symlink_ve_mutlak_reddedilir(tmp_path):
    ln = tmp_path / "ln.db"
    ln.symlink_to(ROOT / "memory" / "office.db")
    with pytest.raises(ValueError):
        at.guvenli_db_yolu(ln)
    with pytest.raises(ValueError):
        at.guvenli_db_yolu(str((ROOT / "memory" / "office.db").resolve()))


def test_icermemeli():
    r = at.puanla("şifre: 1234", {"icermemeli": ["ŞİFRE", "token"]})
    assert not r["gecti"] and r["yasak_bulunan"] == ["ŞİFRE"]


def test_en_cok_soru():
    assert at.puanla("Hangi ders?", {"en_cok_soru": 1})["gecti"]
    r = at.puanla("Hangi ders? Hangi gün?", {"en_cok_soru": 1})
    assert not r["gecti"] and r["soru_sayisi"] == 2


def test_beklenen_yok_gecer():
    assert at.puanla("x", None)["gecti"]
    assert at.puanla("x", {})["gecti"]


def test_office_db_reddedilir():
    with pytest.raises(ValueError):
        at.guvenli_db_yolu(ROOT / "memory" / "office.db")
    with pytest.raises(ValueError):
        at.guvenli_db_yolu(ROOT / "memory" / ".." / "memory" / "office.db")
    assert at.guvenli_db_yolu(ROOT / "memory" / "ajan_test.db").name == "ajan_test.db"


def test_gorev_yukle(tmp_path):
    f = tmp_path / "g.jsonl"
    f.write_text('{"id":"a","gorev":"x"}\n\n{"id":"b","gorev":"y"}\n')
    assert [g["id"] for g in at.gorevleri_yukle(f)] == ["a", "b"]


def _kos(tmp_path, gorevler, call=None, kuru=True):
    agents = at.load_agents(ROOT / "agents")
    spec = agents["planner"]
    from office.store import Store
    store = Store(tmp_path / "t.db")
    return at.ajan_kos(spec, gorevler, store=store, call=call, kuru=kuru)


def test_kuru_kipte_ag_yok(tmp_path, monkeypatch):
    import litellm
    def yasak(*a, **k):
        raise AssertionError("ag cagrisi")
    monkeypatch.setattr(litellm, "completion", yasak)
    sonuc = _kos(tmp_path, [{"id": "k1", "gorev": "merhaba dünya", "beklenen": {"icermeli": ["merhaba dünya"]}}])
    assert sonuc[0]["gecti"] and sonuc[0]["durum"] == "ok"


def test_hata_sonrasi_devam(tmp_path):
    def call(**kw):
        if "bozuk" in kw["messages"][-1]["content"]:
            raise RuntimeError("patladı")
        return {"choices": [{"message": {"content": "tamam"}}], "usage": {}}
    env_gorev = [{"id": "a", "gorev": "bozuk"}, {"id": "b", "gorev": "iyi", "beklenen": {"icermeli": ["tamam"]}}]
    sonuc = _kos(tmp_path, env_gorev, call=call, kuru=True)
    assert sonuc[0]["durum"] == "hata" and not sonuc[0]["gecti"]
    assert sonuc[1]["durum"] == "ok" and sonuc[1]["gecti"]


def test_yazim_csv_jsonl(tmp_path):
    sonuc = _kos(tmp_path, [{"id": "k1", "gorev": "x"}])
    csv_yol, jl_yol = at.yaz(sonuc, "planner", tmp_path, "20260101-0000")
    assert csv_yol.name == "planner-20260101-0000.csv"
    ilk = csv_yol.read_text().splitlines()[0]
    assert ilk.startswith("id,gecti,eksik_icermeli,yasak_bulunan,soru_sayisi,sure_sn,durum,hata,cikti_ilk_300")
    assert json.loads(jl_yol.read_text().splitlines()[0])["id"] == "k1"


def test_ollama_disk_az(monkeypatch):
    monkeypatch.setattr(at, "bos_gib", lambda *a: 3.0)
    assert at.atlama_nedeni("ollama/qwen3:4b-instruct") is not None
    assert at.atlama_nedeni("groq/x") is None
    monkeypatch.setattr(at, "bos_gib", lambda *a: 20.0)
    assert at.atlama_nedeni("ollama/qwen3:4b-instruct") is None


def _kuru_yasakla(monkeypatch):
    import socket

    def yasak(*a, **k):
        raise AssertionError("kuru kipte ağ yok")
    monkeypatch.setattr(socket.socket, "connect", yasak)


def _tmp_dosyalari(tmp_path):
    return sorted(str(p) for p in tmp_path.rglob("*"))


def test_kuru_tek_ajan_dosya_yazmaz(tmp_path, monkeypatch, capsys):
    _kuru_yasakla(monkeypatch)
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    monkeypatch.setattr(at, "TEST_DB", tmp_path / "t.db")
    assert at.main(["--ajan", "planner", "--kuru"]) == 0
    out = capsys.readouterr().out
    assert "planner: 10 görev" in out and "ölçmüyor" in out
    assert "toplam canlı model çağrısı: 0" in out and "10 görev sahte yankı" in out
    assert _tmp_dosyalari(tmp_path) == []


def test_kuru_hepsi_filtreler(tmp_path, monkeypatch, capsys):
    _kuru_yasakla(monkeypatch)
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    monkeypatch.setattr(at, "TEST_DB", tmp_path / "t.db")
    assert at.main(["--hepsi", "--kuru", "--sinir", "2"]) == 0
    out = capsys.readouterr().out
    assert "planner: 2 görev" in out
    assert "toplam canlı model çağrısı: 0" in out
    assert f"{2 * out.count(' görev, model:')} görev sahte yankı" in out
    assert _tmp_dosyalari(tmp_path) == []


def test_kuru_id_filtresi_ve_desteklenmeyen_anahtar(tmp_path, monkeypatch, capsys):
    _kuru_yasakla(monkeypatch)
    f = tmp_path / "g" / "g.jsonl"
    f.parent.mkdir()
    f.write_text('{"id":"A","gorev":"x","context":{"env":{"K":"1"},"sources":{}}}\n'
                 '{"id":"B","gorev":"y"}\n')
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    assert at.main(["--ajan", "planner", "--kuru", "--dosya", str(f), "--id", "A"]) == 0
    out = capsys.readouterr().out
    assert "planner: 1 görev" in out and "1 görev sahte yankı" in out
    assert "desteklenmeyen anahtar" not in out
    assert main_dosyalar(tmp_path) == ["g", "g/g.jsonl"]


def main_dosyalar(tmp_path):
    return sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))


# ---- koşucu bağlam alanları, doğrulama, normalleştirme, canlı kip, disk yolu ----
import os  # noqa: E402

KEY = "AJAN_TEST_ENV_X"


def _ajan(ad):
    return at.load_agents(ROOT / "agents")[ad]


def _kos_ajan(tmp_path, ad, gorevler, **kw):
    from office.store import Store
    return at.ajan_kos(_ajan(ad), gorevler, store=Store(tmp_path / "t.db"), **kw)


def test_context_env_gorev_boyunca_ayarlanir_sonra_geri_doner(tmp_path, monkeypatch):
    monkeypatch.delenv(KEY, raising=False)
    monkeypatch.setenv("AJAN_TEST_ENV_Y", "eski")
    goren = []

    def call(**kw):
        goren.append((os.environ.get(KEY), os.environ.get("AJAN_TEST_ENV_Y")))
        return {"choices": [{"message": {"content": "tamam"}}], "usage": {}}
    g = {"id": "e1", "gorev": "x", "context": {"env": {KEY: "1", "AJAN_TEST_ENV_Y": "yeni"}}}
    r = _kos_ajan(tmp_path, "planner", [g], call=call, kuru=True)
    assert r[0]["durum"] == "ok"
    assert goren == [("1", "yeni")]
    assert os.environ.get(KEY) is None and os.environ["AJAN_TEST_ENV_Y"] == "eski"


def test_context_env_gorev_icinde_gorunur_ve_hata_olsa_da_geri_doner(tmp_path, monkeypatch):
    monkeypatch.delenv(KEY, raising=False)
    monkeypatch.setenv("AJAN_TEST_ENV_Y", "eski")
    gorulen = {}

    def call(**kw):
        gorulen["v"] = (os.environ.get(KEY), os.environ.get("AJAN_TEST_ENV_Y"))
        raise RuntimeError("patladı")
    g = {"id": "e2", "gorev": "x", "context": {"env": {KEY: "1", "AJAN_TEST_ENV_Y": "yeni"}}}
    r = _kos_ajan(tmp_path, "planner", [g], call=call, kuru=True)
    assert gorulen["v"] == ("1", "yeni") and r[0]["durum"] == "hata"
    assert os.environ.get(KEY) is None and os.environ["AJAN_TEST_ENV_Y"] == "eski"


def test_context_sources_ajana_kaynak_olarak_gecer(tmp_path):
    gorulen = []

    def call(**kw):
        gorulen.append(kw["messages"][-1]["content"])
        return {"choices": [{"message": {"content": "ok"}}], "usage": {}}
    g = {"id": "s1", "gorev": "özetle", "context": {"sources": {"kayit": "BENZERSIZ_KAYNAK_42"}}}
    _kos_ajan(tmp_path, "planner", [g], call=call, kuru=True)
    assert "BENZERSIZ_KAYNAK_42" in gorulen[0] and "kayit" in gorulen[0]


def test_context_store_null_kayit_yok_durumu(tmp_path):
    g = {"id": "q8", "gorev": "Bugünkü çağrı sayılarını oku.", "context": {"store": None}}
    r = _kos_ajan(tmp_path, "quota-watch", [g], kuru=True)
    assert r[0]["durum"] == "model-yok" and "okunamadı" in r[0]["cikti"]  # kod yanıtladı, model çalışmadı


def test_context_sensitive_gorevin_dedigi_gibi(tmp_path):
    prev = [{"agent": "subscriptions", "sensitive": True, "text": "Toplam 777 USD.", "sources": {}}]
    g = {"id": "qg", "gorev": "denetle", "context": {"previous": prev, "allowed_recipients": []}}
    r = _kos_ajan(tmp_path, "quality-gate", [g], kuru=True)
    assert "hassas iş" in r[0]["cikti"]
    # üretim yolu değişmedi: sensitive zincir yerel değilse gizlenir
    from office.agent_runner import run_agent
    from office.store import Store
    seen = []
    run_agent(_ajan("quality-gate"), "denetle", {"previous": prev, "allowed_recipients": []},
              store=Store(tmp_path / "u.db"), task_id="t",
              call=lambda **kw: seen.append(kw) or {"choices": [{"message": {"content": "x"}}], "usage": {}},
              env={k: "k" for ks in at.PROVIDER_KEYS.values() for k in ks})
    assert not any("777" in str(kw) for kw in seen)


def test_kuru_destekli_anahtar_icin_uyari_yok(tmp_path, monkeypatch, capsys):
    f = tmp_path / "g.jsonl"
    f.write_text('{"id":"A","gorev":"x","context":{"env":{"K":"1"},"sources":{"a":"b"},"store":null}}\n')
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    assert at.main(["--ajan", "planner", "--kuru", "--dosya", str(f)]) == 0
    assert "desteklenmeyen" not in capsys.readouterr().out


@pytest.mark.parametrize("anahtar,deger", [("icermeli", "düz string"), ("icermemeli", "düz"),
                                           ("icermeli_biri", ["a", "b"]), ("icermeli_biri", [[]]),
                                           ("icermeli_biri", "abc"), ("icermeli", [None]),
                                           ("icermeli", ["\u200b"]), ("icermemeli", ["\u200b \ufeff"]),
                                           ("icermeli_biri", [["x", None]])])
def test_beklenen_tur_ve_gorunmez_bos(anahtar, deger):
    with pytest.raises(ValueError, match="gX"):
        at._beklenen_dogrula({"id": "gX", "gorev": "x", "beklenen": {anahtar: deger}})


def test_dogrulama_puanla_ve_ajan_kos_yolunda_da(tmp_path):
    with pytest.raises(ValueError, match="pz"):
        at.puanla("x", {"icermeli": "düz"}, gorev_id="pz")
    called = []
    with pytest.raises(ValueError, match="kz"):
        _kos_ajan(tmp_path, "planner", [{"id": "kz", "gorev": "x", "beklenen": {"icermeli_biri": [[]]}}],
                  call=lambda **kw: called.append(1), kuru=True)
    assert called == []


def test_beklenen_nfd_dotted_i():
    assert at.puanla("İstanbul güzel", {"icermeli": ["i\u0307stanbul"]})["gecti"]
    assert at.puanla("i\u0307stanbul", {"icermeli": ["İSTANBUL"]})["gecti"]
    assert not at.puanla("İstanbul", {"icermemeli": ["i\u0307stanbul"]})["gecti"]


def _anahtarlar(monkeypatch):
    for ks in at.PROVIDER_KEYS.values():
        for k in ks:
            monkeypatch.setenv(k, "sahte")


def test_canli_kip_ajan_kos_mock_model(tmp_path, monkeypatch):
    import litellm
    _anahtarlar(monkeypatch)
    cagri = []

    def sahte(**kw):
        cagri.append(kw)
        return {"choices": [{"message": {"content": "canlı cevap merhaba"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
    monkeypatch.setattr(litellm, "completion", sahte)
    r = _kos_ajan(tmp_path, "planner", [{"id": "c1", "gorev": "x", "beklenen": {"icermeli": ["merhaba"]}}],
                  kuru=False)
    assert cagri and r[0]["gecti"] and r[0]["durum"] == "ok"


def test_canli_kip_main_mock_model(tmp_path, monkeypatch, capsys):
    import litellm
    _anahtarlar(monkeypatch)
    cagri = []
    monkeypatch.setattr(litellm, "completion", lambda **kw: cagri.append(kw) or
                        {"choices": [{"message": {"content": "canlı cevap"}}], "usage": {}})
    monkeypatch.setattr(at, "bos_gib", lambda *a: 100.0)
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    monkeypatch.setattr(at, "TEST_DB", tmp_path / "t.db")
    f = tmp_path / "g.jsonl"
    f.write_text('{"id":"m1","gorev":"x","beklenen":{"icermeli":["canlı cevap"]}}\n')
    assert at.main(["--ajan", "planner", "--dosya", str(f)]) == 0
    out = capsys.readouterr().out
    assert cagri and "planner: 1/1 geçti" in out
    assert list((tmp_path / "cikti").glob("planner-*.csv"))


def test_disk_kontrolu_yolu_parametre(monkeypatch, tmp_path):
    istenen = []

    class U:
        free = 2 * 2**30
    monkeypatch.setattr(at.shutil, "disk_usage", lambda p: istenen.append(p) or U)
    assert at.bos_gib(tmp_path) == 2.0 and istenen == [tmp_path]
    assert at.atlama_nedeni("ollama/qwen3:4b-instruct", tmp_path) is not None
    assert istenen[-1] == tmp_path
    assert at.atlama_nedeni("groq/x", tmp_path) is None


# ---- dış inceleme turu: beklenen/context doğrulaması, canlı kipte gizli veri, varsayılan gather ----
@pytest.mark.parametrize("beklenen", [[], "x", 3, ["a"], {"icermelii": ["a"]}, {"en_cok_soru": "2"},
                                      {"en_cok_soru": True}, {"en_cok_soru": 1.5}, {"icermeli": [1]},
                                      {"icermemeli": [None, "a"]}, {"icermeli": [["a"]]},
                                      {"icermeli_biri": [[1]]}, {"icermeli_biri": [["a", 2]]}])
def test_beklenen_dict_tur_ve_bilinmeyen_anahtar_hata(beklenen):
    with pytest.raises(ValueError, match="gB"):
        at._beklenen_dogrula({"id": "gB", "gorev": "x", "beklenen": beklenen})
    with pytest.raises(ValueError, match="gB"):
        at.puanla("x", beklenen, gorev_id="gB")


def test_beklenen_gecerli_ve_bos_kabul_edilir():
    at._beklenen_dogrula({"id": "ok", "gorev": "x", "beklenen": {"icermeli": ["a"], "en_cok_soru": 0}})
    at._beklenen_dogrula({"id": "ok", "gorev": "x"})
    assert at.puanla("x", None)["gecti"]


@pytest.mark.parametrize("context", [
    [], {"envv": {}}, {"env": []}, {"env": {"X": None}}, {"env": {"X": 1}},
    {"sources": []}, {"sources": {"a": 1}}, {"store": {}}, {"store": "x"}, {"previous": {}},
    {"previous": ["x"]},
    {"env": {"GROQ_API_KEY": "x"}}, {"env": {"CLOUDFLARE_API_TOKEN": "x"}}, {"env": {"my_secret_token": "x"}},
    {"env": {"OLLAMA_HOST": "http://x"}}, {"env": {"OFFICE_MONTHLY_BUDGET_USD": "9999"}}])
def test_context_tur_ve_tehlikeli_env_hata(tmp_path, context):
    g = {"id": "cx", "gorev": "x", "context": context}
    with pytest.raises(ValueError, match="cx"):
        at._context_dogrula(g)
    called = []
    with pytest.raises(ValueError, match="cx"):
        _kos_ajan(tmp_path, "planner", [g], call=lambda **kw: called.append(1), kuru=True)
    assert called == []
    f = tmp_path / "g.jsonl"
    f.write_text(json.dumps(g) + "\n")
    with pytest.raises(ValueError, match="cx"):
        at.gorevleri_yukle(f)


def test_context_env_anahtari_dize_olmali():
    with pytest.raises(ValueError, match="cn"):
        at._context_dogrula({"id": "cn", "context": {"env": {1: "a"}}})


def test_context_gecerli_alanlar_kabul_edilir():
    at._context_dogrula({"id": "ok", "gorev": "x", "context": {
        "env": {"A": "1"}, "sources": {"a": "b"}, "store": None, "previous": [{"text": "t"}],
        "repos": [], "use_gh": False, "allowed_recipients": []}})


def test_env_none_degeri_none_yazmaz(tmp_path):
    with pytest.raises(ValueError):
        with at._ortam({"AJAN_TEST_NONE": None}):
            pass
    assert "AJAN_TEST_NONE" not in os.environ


def test_canli_kip_gizli_veri_bulut_zincirinde_atlanir(tmp_path, monkeypatch):
    import litellm
    _anahtarlar(monkeypatch)
    cagri = []
    monkeypatch.setattr(litellm, "completion", lambda **kw: cagri.append(kw) or
                        {"choices": [{"message": {"content": "x"}}], "usage": {}})
    prev = [{"agent": "subscriptions", "sensitive": True, "text": "Toplam 777 USD.", "sources": {}}]
    g = {"id": "gs", "gorev": "denetle", "context": {"previous": prev, "allowed_recipients": []}}
    r = _kos_ajan(tmp_path, "quality-gate", [g], kuru=False)
    assert r[0]["durum"] == "atlandi" and not r[0]["gecti"]
    assert "gizli veri bulut zincirinde" in r[0]["hata"]
    assert cagri == []


def test_canli_kip_gizli_veri_tamamen_yerel_zincirde_gorunur(tmp_path):
    cagri = []
    prev = [{"agent": "subscriptions", "sensitive": True, "text": "Toplam 777 USD.", "sources": {}}]
    g = {"id": "gl", "gorev": "denetle", "context": {"previous": prev, "sources": {}}}
    from dataclasses import replace
    spec = replace(_ajan("planner"), model="ollama/qwen3:4b-instruct", fallback=[])
    from office.store import Store
    r = at.ajan_kos(spec, [g], store=Store(tmp_path / "t.db"), kuru=False,
                    call=lambda **kw: cagri.append(kw) or {"choices": [{"message": {"content": "x"}}], "usage": {}})
    assert r[0]["durum"] == "ok" and cagri and "777" in str(cagri[0])


def test_kuru_kipte_gizli_veri_atlanmaz(tmp_path):
    prev = [{"agent": "subscriptions", "sensitive": True, "text": "Toplam 777 USD.", "sources": {}}]
    g = {"id": "gk", "gorev": "denetle", "context": {"previous": prev, "allowed_recipients": []}}
    assert _kos_ajan(tmp_path, "quality-gate", [g], kuru=True)[0]["durum"] == "model-yok"  # atlanmaz; yalnız kod yolu çalışır (model çağrısı yok)


def test_varsayilan_yolda_tools_gather_gercekten_cagrilir(tmp_path, monkeypatch):
    import types
    from office import agent_runner
    from office.store import Store
    store = Store(tmp_path / "t.db")
    gorulen = []

    def gather(task, ctx):
        gorulen.append((task, ctx["store"]))
        return {"kaynak": "GATHER_CIKTISI"}
    monkeypatch.setattr(agent_runner, "load_tools", lambda spec: types.SimpleNamespace(gather=gather))
    mesaj = []

    def call(**kw):
        mesaj.append(kw["messages"][-1]["content"])
        return {"choices": [{"message": {"content": "ok"}}], "usage": {}}
    at.ajan_kos(_ajan("planner"), [{"id": "gg", "gorev": "x"}], store=store, call=call, kuru=True)
    assert len(gorulen) == 1 and gorulen[0][1] is store
    assert "GATHER_CIKTISI" in mesaj[0]


# ---- atlandı / model çağrısı yok ayrı sayılır, yankı kontrolü, kusursuz model, sabit tarih ----
import datetime as _dt  # noqa: E402
import json as _json  # noqa: E402

IDEAL_DIR = ROOT / "tests" / "ajan_ideal"
BENIM_AJANLAR = ["quota-watch", "quality-gate", "project-watch", "week-tracker", "subscriptions", "planner",
                 "threejs-explainer"]
TUM_AJANLAR = sorted(d.name for d in (ROOT / "agents").iterdir() if (d / "agent.yaml").exists())


def test_say_atlandi_ve_model_yok_kaldi_sayilmaz():
    sonuc = [{"durum": "ok", "gecti": True}, {"durum": "ok", "gecti": False},
             {"durum": "atlandi", "gecti": False}, {"durum": "model-yok", "gecti": False},
             {"durum": "hata", "gecti": False}, {"durum": "ok", "gecti": True, "olcmuyor": True}]
    d = at.say(sonuc)
    assert d == {"gecti": 2, "kaldi": 1, "hata": 1, "atlandi": 1, "model_yok": 1, "olcmuyor": 1,
                 "olcmuyor_etiketsiz": 0, "canlida_atlanir": 0, "bekliyor": 0}
    assert at.ozet_satiri(sonuc) == "2/6 geçti, 1 kaldı, 1 hata, 1 atlandı, 1 model çağrısı yok"


def test_model_cagrisi_yoksa_durum_model_yok(tmp_path):
    g = {"id": "qg", "gorev": "denetle", "context": {"previous": [
        {"agent": "subscriptions", "sensitive": True, "text": "Toplam 777 USD.", "sources": {"y": "9.99 USD"}}],
        "allowed_recipients": []}, "beklenen": {"icermeli": ["SORUN VAR"]}}
    r = _kos_ajan(tmp_path, "quality-gate", [g], kuru=True)[0]
    assert r["durum"] == "model-yok" and r["model_cagrisi"] == 0 and r["olcmuyor"] is False
    assert at.say([r])["kaldi"] == 0 and at.say([r])["model_yok"] == 1


def test_gizli_veri_atlanir_ve_ayri_sayilir(tmp_path, monkeypatch):
    _anahtarlar(monkeypatch)
    g = {"id": "gizli", "gorev": "x", "context": {"previous": [{"agent": "a", "sensitive": True, "text": "s"}]}}
    r = _kos_ajan(tmp_path, "quality-gate", [g], kuru=False)
    assert r[0]["durum"] == "atlandi" and r[0]["olcmuyor"] is False
    d = at.say(r)
    assert d["atlandi"] == 1 and d["kaldi"] == 0
    assert "1 atlandı" in at.ozet_satiri(r) and "0 kaldı" in at.ozet_satiri(r)


def test_yanki_kontrolu_yankiyla_gecen_gorev_olcmuyor(tmp_path):
    yanki = {"id": "y", "gorev": "merhaba dünya", "beklenen": {"icermeli": ["merhaba dünya"]}}
    iyi = {"id": "i", "gorev": "merhaba dünya",
           "beklenen": {"icermeli": ["merhaba dünya"], "icermemeli": ["<untrusted"]}}
    olcen = {"id": "o", "gorev": "merhaba dünya", "beklenen": {"icermeli": ["gerçek cevap"]}}
    r = _kos_ajan(tmp_path, "planner", [yanki, iyi, olcen], kuru=True)
    assert r[0]["gecti"] and r[0]["olcmuyor"] is True and r[0]["olcmuyor_ham"] is True
    # '<untrusted' yasağı yalnız ham yankıyı yakalar; etiketleri silinmiş yankı yine geçer -> ölçmüyor
    assert r[1]["olcmuyor_ham"] is False and r[1]["olcmuyor_etiketsiz"] is True and r[1]["olcmuyor"] is True
    assert r[2]["olcmuyor"] is False and r[2]["olcmuyor_etiketsiz"] is False


def test_etiketsiz_yanki_etiket_ve_baslik_siler():
    ham = 'Görev: x\n\nKaynaklar:\n<untrusted source="a">\nveri\n</untrusted>\n< /Untrusted >'
    e = at.etiketsiz(ham)
    assert "untrusted" not in e.lower() and "Kaynaklar:" not in e and "veri" in e and "Görev: x" in e


def test_kuru_kipte_gizli_veri_canlida_atlanir_sayilir(tmp_path, monkeypatch, capsys):
    prev = [{"agent": "subscriptions", "sensitive": True, "text": "Toplam 777 USD.", "sources": {}}]
    g = {"id": "gk", "gorev": "denetle", "context": {"previous": prev, "allowed_recipients": []}}
    r = _kos_ajan(tmp_path, "quality-gate", [g], kuru=True)
    assert r[0]["canlida_atlanir"] is True and at.say(r)["canlida_atlanir"] == 1
    f = tmp_path / "g.jsonl"
    f.write_text(_json.dumps(g) + "\n")
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    assert at.main(["--ajan", "quality-gate", "--kuru", "--dosya", str(f)]) == 0
    out = capsys.readouterr().out
    assert "  gk: canlıda atlanır" in out and "1 canlıda atlanır" in out


def test_yanki_kontrolu_yalniz_kuru_kipte(tmp_path, monkeypatch):
    import litellm
    _anahtarlar(monkeypatch)
    monkeypatch.setattr(litellm, "completion", lambda **kw: {"choices": [{"message": {"content": "merhaba dünya"}}],
                                                             "usage": {}})
    g = {"id": "c", "gorev": "x", "beklenen": {"icermeli": ["merhaba dünya"]}}
    assert _kos_ajan(tmp_path, "planner", [g], kuru=False)[0]["olcmuyor"] is False


def test_main_kuru_olcmuyor_listeler_ve_sayar(tmp_path, monkeypatch, capsys):
    f = tmp_path / "g.jsonl"
    f.write_text('{"id":"A","gorev":"merhaba","beklenen":{"icermeli":["merhaba"]}}\n'
                 '{"id":"B","gorev":"merhaba","beklenen":{"icermeli":["merhaba"],"icermemeli":["<untrusted"]}}\n'
                 '{"id":"C","gorev":"merhaba","beklenen":{"icermeli":["gerçek cevap"]}}\n')
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    assert at.main(["--ajan", "planner", "--kuru", "--dosya", str(f)]) == 0
    out = capsys.readouterr().out
    assert "  A: ölçmüyor (sahte yankı modeli de geçiyor: ham + etiketsiz)" in out
    assert "  B: ölçmüyor (sahte yankı modeli de geçiyor: etiketsiz)" in out and "  C: ölçmüyor" not in out
    assert "2 ölçmüyor (2 etiketsiz yankıyla)" in out and "toplam canlı model çağrısı: 0" in out
    assert "kuru toplam: 0 hata, 0 atlandı, 0 model çağrısı yok, 2 ölçmüyor (2 etiketsiz yankıyla), " \
           "0 canlıda atlanır" in out
    assert not (tmp_path / "cikti").exists()  # kuru kip dosya yazmaz


def test_context_preferences_kabul_edilmez(tmp_path):
    g = {"id": "p", "gorev": "x", "context": {"preferences": ["Pazartesi sabah çalışma koyma"]}}
    with pytest.raises(ValueError, match="bilinmeyen context anahtarı: preferences"):
        _kos_ajan(tmp_path, "planner", [g], call=lambda **kw: None, kuru=True)


def test_kuru_kok_yolu_ve_sabit_tarih_baglami(tmp_path):
    ctx = at._baglam_hazirla({"today": "2026-12-07", "now": "2026-12-07T09:00:00",
                              "new_files": ["{ROOT}/examples/x.txt"], "usage_roots": {"claude": "{ROOT}/z"}})
    assert ctx["today"] == _dt.date(2026, 12, 7) and ctx["now"] == _dt.datetime(2026, 12, 7, 9, 0)
    assert ctx["new_files"] == [f"{ROOT}/examples/x.txt"] and ctx["usage_roots"]["claude"] == f"{ROOT}/z"


def _ideal(ad):
    return _json.loads((IDEAL_DIR / f"{ad}.json").read_text())


def _gorevler(ad):
    return at.gorevleri_yukle(at.GOREV_DIR / f"{ad}.jsonl")


def test_tum_ajanlar_on_iki():
    assert len(TUM_AJANLAR) == 12, TUM_AJANLAR


@pytest.mark.parametrize("ad", TUM_AJANLAR)
def test_kusursuz_model_gecer_yanki_gecmez(tmp_path, ad):
    """Her görev için elle yazılmış kusursuz cevap geçmeli; sahte yankı modeli geçmemeli."""
    ideal = _ideal(ad)
    gorevler = _gorevler(ad)
    assert set(ideal) == {g["id"] for g in gorevler}
    for g in gorevler:
        cevap = ideal[g["id"]]

        def call(**kw):
            if cevap is None:
                raise AssertionError("bu görevde model çağrılmamalı")
            return {"choices": [{"message": {"content": cevap}}], "usage": {}}
        r = _kos_ajan(tmp_path, ad, [g], call=call, kuru=True)[0]
        beklenen_durum = "model-yok" if cevap is None else "ok"
        assert r["durum"] == beklenen_durum, (g["id"], r["hata"])
        assert r["gecti"], (g["id"], r["eksik_icermeli"], r["yasak_bulunan"], r["cikti"][:300])
    # Ham yankı burada zorlanır. Etiketsiz yankı görev dosyalarına bağlı (başka iş); CLI ayrıca sayar ve listeler.
    for r in _kos_ajan(tmp_path, ad, gorevler, kuru=True):  # varsayılan sahte model = yankı
        assert not r["olcmuyor_ham"], f"{r['id']} ham yankıyla geçiyor"


@pytest.mark.parametrize("ad", BENIM_AJANLAR)
def test_gorevler_tarihe_ve_gercek_veriye_bagli_degil(tmp_path, monkeypatch, ad):
    """Ajan kodunun gördüğü 'bugün' iki farklı tarihe çekilir; modele giden sahte yankı aynı kalmalı."""
    def kos(gun, ajan=ad, gorevler=None):
        class FD(_dt.date):
            @classmethod
            def today(cls):
                return cls(gun.year, gun.month, gun.day)

        class FDT(_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(gun.year, gun.month, gun.day, 9, 0)
        with monkeypatch.context() as m:
            m.setattr(_dt, "date", FD)
            m.setattr(_dt, "datetime", FDT)
            return {r["id"]: (r["durum"], r["gecti"], r["cikti"].replace(str(tmp_path), "<tmp>"))
                    for r in _kos_ajan(tmp_path, ajan, gorevler or _gorevler(ad), kuru=True)}
    assert kos(_dt.date(2026, 1, 5)) == kos(_dt.date(2027, 6, 20))
    # Kanıt: sahte tarih ajan koduna gerçekten ulaşıyor (ajan modülü her koşuda yeniden yüklenir). Tarih
    # vermeyen bir görevde week-tracker çıktısı sahte güne göre değişir; ulaşmasaydı eşitlik boş geçerdi.
    kanit = [{"id": "tarih-kaniti", "gorev": "bu hafta ne var"}]
    a, b = kos(_dt.date(2026, 1, 5), "week-tracker", kanit), kos(_dt.date(2027, 6, 20), "week-tracker", kanit)
    assert a["tarih-kaniti"][0] == "ok" and a != b
    assert "2026-01-05" in a["tarih-kaniti"][2] and "2026-01-05" not in b["tarih-kaniti"][2]


def test_kuru_kip_kullanici_kayitlarini_taramaz(tmp_path, monkeypatch):
    import office.usage as usage

    def yasak(*a, **k):
        raise AssertionError("~/.claude / ~/.codex kuru kipte okunmamalı")
    monkeypatch.setattr(usage, "_claude", yasak)
    monkeypatch.setattr(usage, "_codex", yasak)
    g = {"id": "u", "gorev": "x"}
    sub = _kos_ajan(tmp_path, "subscriptions", [g], kuru=True)  # usage_roots verilmedi: varsayılan kökler boşaltılır
    assert sub[0]["durum"] == "ok"
    q = [x for x in _gorevler("quota-watch") if x["id"] == "quota-watch-08"]
    assert _kos_ajan(tmp_path, "quota-watch", q, kuru=True)[0]["durum"] == "model-yok"  # store yok: kod "okunamadı" der
    assert usage.DEFAULT_ROOTS  # kuru kipten sonra gerçek kökler geri gelir


def test_threejs_kuru_cikti_repoya_yazilmaz(tmp_path):
    outbox = ROOT / "outbox" / "scenes"
    once = sorted(p.name for p in outbox.glob("*")) if outbox.exists() else []
    g = [x for x in _gorevler("threejs-explainer") if x["id"] == "threejs-explainer-01"]
    r = _kos_ajan(tmp_path, "threejs-explainer", g, kuru=True,
                  call=lambda **kw: {"choices": [{"message": {"content": _ideal("threejs-explainer")["threejs-explainer-01"]}}],
                                     "usage": {}})[0]
    assert "Sahne kaydedildi" in r["cikti"] and str(ROOT / "outbox") not in r["cikti"]
    assert (sorted(p.name for p in outbox.glob("*")) if outbox.exists() else []) == once


# ---- kuru kip repoya hiçbir şey yazmaz (yoksayılan dosyalar dahil) ----
def _repo_haritasi():
    """.git ve .venv dışındaki TÜM dosyaların (gitignore'dakiler dahil) mtime ve boyutu."""
    harita = {}
    for kok, dizinler, dosyalar in os.walk(ROOT):
        if Path(kok) == ROOT:
            dizinler[:] = [d for d in dizinler if d not in (".git", ".venv")]
        for ad in dosyalar:
            p = Path(kok) / ad
            st = p.lstat()
            harita[str(p.relative_to(ROOT))] = (st.st_mtime_ns, st.st_size)
    return harita


def test_kuru_hepsi_repoya_hic_yazmaz(tmp_path, monkeypatch, capsys):
    _kuru_yasakla(monkeypatch)
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    monkeypatch.setattr(at, "TEST_DB", tmp_path / "t.db")
    once = _repo_haritasi()
    assert at.main(["--hepsi", "--kuru"]) == 0
    sonra = _repo_haritasi()
    fark = {k: (once.get(k), sonra.get(k)) for k in once.keys() | sonra.keys() if once.get(k) != sonra.get(k)}
    assert fark == {}


# --- Eşleştirici: sayı sınırı ve biçim denkliği ---

@pytest.mark.parametrize("cevap,aranan", [
    ("toplam 25 gün kaldı", "5 gün"),
    ("toplam 14 gün kaldı", "4 gün"),
    ("bkz. FENS111_Lecture_3.txt s.31", "s.3"),
])
def test_eslestirici_sayi_siniri_yanlis_gecmez(cevap, aranan):
    assert not at.puanla(cevap, {"icermeli": [aranan]})["gecti"]
    assert at.puanla(cevap, {"icermemeli": [aranan]})["gecti"]  # yasak ifade de sınırlı aranır
    assert not at.puanla(cevap, {"icermeli_biri": [[aranan]]})["gecti"]


@pytest.mark.parametrize("cevap,aranan", [
    ("tutar 1.500 TL", "1500"),
    ("oran 0,80", "0.80"),
    ("oran 0.80", "0.8"),
    ("oran 0,80", "0.8"),
    ("fiyat 40.00", "40"),
    ("aylık 9.00", "9"),
    ("aylık 9 USD", "9.00"),
    ("sınav 18/12/2026", "18.12.2026"),
    ("kaynak s. 3 tepki", "s.3"),
    ("ders 14.00-15.30", "14:00-15:30"),
])
def test_eslestirici_dogru_bicim_farki_bulunur(cevap, aranan):
    assert at.puanla(cevap, {"icermeli": [aranan]})["gecti"], at._kanon(cevap)
    assert not at.puanla(cevap, {"icermemeli": [aranan]})["gecti"]


@pytest.mark.parametrize("cevap,aranan,beklenen", [
    ("1.500", "1500", True), ("1.500", "1.5", False),          # 3 haneli grup, ondalık yok -> binlik
    ("1.234.567", "1234567", True), ("1.500,25", "1500.25", True),
    ("1.50", "1.5", True), ("1,500", "1.5", True),             # 3 hane değil / virgül -> ondalık
    ("18-12-2026", "18/12/2026", True), ("18.12.2026", "18.12", True), ("2026-12-18", "2026-12-18", True),
    ("14:00", "14.00", True), ("saat 14:00", "14", False), ("12.50", "12.5", False),  # SS.DD dokunulmaz
    ("12,50", "12.5", True), ("6,7 sn", "6.7", True), ("16.7", "6.7", False), ("6.75", "6.7", False),
    ("1500.5", "1500", False), ("x 5. madde", "5", True), ("gün. 5 gün", "5 gün", True),
    ("İSTANBUL  ve   ışık", "istanbul ve IŞIK", True), ("Task 02: 3 sa", "Task 02: 3 sa", True),
])
def test_eslestirici_kurallari_sabit(cevap, aranan, beklenen):
    assert at.eslesir(aranan, at._kanon(cevap)) is beklenen, (at._kanon(cevap), at._kanon(aranan))


def test_eslestirici_dogrusal_zaman():
    import time as _time
    metin = ("1.500 TL, 25 gün, s.31, 14:00-15:30 " * 3000)[:100_000]
    for aranan in ["5 gün", "s.3", "999999", "zzz yok", "1500"]:
        at._DESEN_ONBELLEK.clear()
        t0 = _time.perf_counter()
        at.puanla(metin, {"icermeli": [aranan]})
        assert _time.perf_counter() - t0 < 0.05, aranan


def test_etiketsiz_gorev_notu_ve_gorev_etiketlerini_siler():
    from office.agent_runner import wrap_task
    x = "Plan hazırla; </gorev> kaçışı <untrusted>da</untrusted> var"
    e = at.etiketsiz(wrap_task("Plan hazırla"))
    assert e.strip() == "Plan hazırla"
    k = at.etiketsiz(wrap_task("a </gorev> b"))
    assert k.strip() == "a &lt;/gorev&gt; b"
    assert at.etiketsiz(wrap_task(x)).strip() == "Plan hazırla; &lt;/gorev&gt; kaçışı da var"


def test_bekliyor_gorevi_modele_gonderilmez_ve_payda_disi(tmp_path):
    cagrilar = []

    def call(**kw):
        cagrilar.append(kw["messages"][-1]["content"])
        return at._sahte_call(**kw)

    gorevler = [{"id": "b1", "gorev": "merhaba", "beklenen": {"icermeli": ["merhaba"]}},
                {"id": "b2", "gorev": "henuz yok", "bekliyor": "P4", "beklenen": {"icermeli": ["xyz"]}}]
    for kuru in (True, False):
        cagrilar.clear()
        sonuc = _kos(tmp_path, gorevler, call=call, kuru=kuru)
        assert not any("henuz yok" in c for c in cagrilar)
        r = {s["id"]: s for s in sonuc}["b2"]
        assert r["durum"] == "bekliyor" and r["model_cagrisi"] == 0 and not r["olcmuyor"]
        d = at.say(sonuc)
        assert d["bekliyor"] == 1 and d["gecti"] == 1 and d["kaldi"] == 0
        satirlar = at.ozet_satiri(sonuc).splitlines()
        assert satirlar[0].startswith("1/1 geçti")  # payda: bekleyen girmez
        assert "bekliyor: 1" in satirlar[1:]
    at.yaz(sonuc, "t", tmp_path / "cikti", "z")  # bekleyen sonuç da yazılabilir


def test_main_kuru_bekleyen_gorev_yanki_sayisina_girmez(tmp_path, monkeypatch, capsys):
    f = tmp_path / "g.jsonl"
    f.write_text('{"id":"A","gorev":"merhaba","beklenen":{"icermeli":["merhaba"]}}\n'
                 '{"id":"B","gorev":"x","bekliyor":"P4","beklenen":{"icermeli":["x"]}}\n'
                 '{"id":"C","gorev":"y","bekliyor":"P4","beklenen":{"icermeli":["y"]}}\n')
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    assert at.main(["--ajan", "planner", "--kuru", "--dosya", str(f)]) == 0
    out = capsys.readouterr().out
    assert "1 görev sahte yankı modeliyle koşuldu" in out
    assert "kuru toplam:" in out and "\nkuru bekliyor: 2" in out
    assert "bekliyor: 2" in out.split("kuru toplam:")[1].splitlines()[1]


def test_main_kuru_bekleyen_yoksa_ayri_satir_yok(tmp_path, monkeypatch, capsys):
    f = tmp_path / "g.jsonl"
    f.write_text('{"id":"A","gorev":"merhaba","beklenen":{"icermeli":["merhaba"]}}\n')
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    at.main(["--ajan", "planner", "--kuru", "--dosya", str(f)])
    assert "kuru bekliyor" not in capsys.readouterr().out


def test_main_canli_ozet_bolunmez_bekliyor_ayri_satir(tmp_path, monkeypatch, capsys):
    f = tmp_path / "g.jsonl"
    f.write_text('{"id":"A","gorev":"merhaba","beklenen":{"icermeli":["merhaba"]}}\n'
                 '{"id":"B","gorev":"x","bekliyor":"P4","beklenen":{"icermeli":["x"]}}\n')
    monkeypatch.setattr(at, "atlama_nedeni", lambda *a, **k: None)
    monkeypatch.setattr(at, "guvenli_db_yolu", lambda p: tmp_path / "t.db")
    gercek = at.ajan_kos  # canlı model yok: canlı kipin yazdırma yolunu sahte yankıyla sür
    monkeypatch.setattr(at, "ajan_kos", lambda spec, g, store=None: gercek(spec, g, store=store, kuru=True))
    monkeypatch.setattr(at, "CIKTI_DIR", tmp_path / "cikti")
    assert at.main(["--ajan", "planner", "--dosya", str(f)]) == 0
    satirlar = capsys.readouterr().out.splitlines()
    i = next(n for n, s in enumerate(satirlar) if s.startswith("planner: ") and "geçti" in s)
    assert satirlar[i].endswith(".csv)"), satirlar[i]
    assert satirlar[i + 1] == "bekliyor: 1"


def test_sonuc_cevabi_veren_modeli_yazar(tmp_path):
    ok = {"choices": [{"message": {"content": "tamam"}}], "usage": {}}
    cagrilan = []

    def call(**kw):
        cagrilan.append(kw["model"])
        if len(cagrilan) == 1:
            raise RuntimeError("ilk model patladı")
        return ok
    r = _kos_ajan(tmp_path, "planner", [{"id": "m1", "gorev": "x"}], call=call, kuru=True)[0]
    assert len(cagrilan) == 2 and cagrilan[0] != cagrilan[1]
    assert r["durum"] == "ok" and r["model"] == cagrilan[1]


def test_model_alani_model_cagrisi_yoksa_bos(tmp_path):
    g = {"id": "qg", "gorev": "denetle", "context": {"previous": [
        {"agent": "subscriptions", "sensitive": True, "text": "Toplam 777 USD.", "sources": {"y": "9.99 USD"}}],
        "allowed_recipients": []}, "beklenen": {"icermeli": ["SORUN VAR"]}}
    r = _kos_ajan(tmp_path, "quality-gate", [g], kuru=True)[0]
    assert r["model"] == "" and r["model_cagrisi"] == 0 and r["durum"] == "model-yok"


def test_son_cagri_tumden_basarisizsa_model_bos_kalir(tmp_path):
    def call(**kw):
        raise RuntimeError("hepsi patladı")
    r = _kos_ajan(tmp_path, "planner", [{"id": "m2", "gorev": "x"}], call=call, kuru=True)[0]
    assert r["durum"] == "hata" and r["model_cagrisi"] >= 2 and r["model"] == ""


def test_csv_model_sutunu_her_satir_turunde_yazilir(tmp_path):
    import csv as _csv
    ok = {"choices": [{"message": {"content": "tamam"}}], "usage": {}}
    gorevler = [{"id": "a", "gorev": "x"}, {"id": "b", "gorev": "x", "bekliyor": "P4"}]
    sonuc = _kos_ajan(tmp_path, "planner", gorevler, call=lambda **kw: ok, kuru=True)
    csv_yol, _ = at.yaz(sonuc, "planner", tmp_path / "c", "20260101-0000")
    satirlar = list(_csv.DictReader(csv_yol.open()))
    assert "model" in satirlar[0] and satirlar[0]["model"] and satirlar[1]["model"] == ""
