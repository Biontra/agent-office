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
    # görev cümlesi "merhaba" A ve B'nin kabulünü de karşılar: görev yankısı da (10 Ara) listelenir
    assert "  A: ölçmüyor (sahte yankı modeli de geçiyor: ham + etiketsiz + görev)" in out
    assert "  B: ölçmüyor (sahte yankı modeli de geçiyor: etiketsiz + görev)" in out and "  C: ölçmüyor" not in out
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


# --- 9 Ara canlı turu: puanlayıcı katılığı (aynı anlama gelen yazımlar) ---
@pytest.mark.parametrize("cevap", ["2026‑12‑18", "2026‐12‐18", "2026‒12‐18",
                                   "2026–12‐18", "2026−12‐18"])
def test_norm_tire_cesitleri_duz_tire_olur(cevap):
    assert at.puanla(cevap, {"icermeli": ["2026-12-18"]})["gecti"]


def test_norm_markdown_isaretleri_silinir():
    assert at.puanla("**Atıf:** `FENS111_Lecture_3.txt` __s.3__", {"icermeli": ["atıf: FENS111_Lecture_3.txt s.3"]})["gecti"]
    assert at.puanla("**Newton** yasası", {"icermeli": ["newton yasası"]})["gecti"]


@pytest.mark.parametrize("cevap", ["F = m a", "F=ma", "F = m·a", "F = m * a", "F = m × a", "f = m*a", "F=m a"])
def test_norm_formul_bosluk_ve_carpi_denk(cevap):
    assert at.puanla(cevap, {"icermeli": ["F=ma"]})["gecti"]
    assert at.puanla("F=ma", {"icermeli": [cevap]})["gecti"]


def test_norm_formul_gevsemesi_yanlis_kabul_etmez():
    assert not at.puanla("F = m + a", {"icermeli": ["F=ma"]})["gecti"]
    assert not at.puanla("F = m / a", {"icermeli": ["F=ma"]})["gecti"]
    assert not at.puanla("F = m b", {"icermeli": ["F=ma"]})["gecti"]
    assert not at.puanla("Kuvvet = kütle", {"icermeli": ["kuvvet = kütle * ivme"]})["gecti"]


def test_course_librarian_course_dir_examples_courses_a_sabitlenir(tmp_path, monkeypatch):
    monkeypatch.setenv("COURSE_DIR", "/gercek/ders/klasoru")
    gorulen = []

    def call(**kw):
        gorulen.append(os.environ.get("COURSE_DIR"))
        return {"choices": [{"message": {"content": "tamam"}}], "usage": {}}
    g = {"id": "c1", "gorev": "x"}
    r = _kos_ajan(tmp_path, "course-librarian", [g], call=call, kuru=True)
    assert r[0]["durum"] == "ok"
    assert gorulen and all(v and v.endswith("examples/courses") and "gercek" not in v for v in gorulen)
    assert os.environ["COURSE_DIR"] == "/gercek/ders/klasoru"  # görev sonrası geri döner


def test_diger_ajanda_course_dir_dokunulmaz(tmp_path, monkeypatch):
    monkeypatch.setenv("COURSE_DIR", "/gercek/ders/klasoru")
    gorulen = []

    def call(**kw):
        gorulen.append(os.environ.get("COURSE_DIR"))
        return {"choices": [{"message": {"content": "tamam"}}], "usage": {}}
    _kos_ajan(tmp_path, "planner", [{"id": "c2", "gorev": "x"}], call=call, kuru=True)
    assert gorulen == ["/gercek/ders/klasoru"]


def test_kod_eklentisiz_gun_sayisini_ayiklar():
    assert at.kod_eklentisiz("TESLİM: 2026-12-18 18:00 (kalan 4 gün)\nX: 2026-12-14 (bugün (0 gün))") == \
        "TESLİM: 2026-12-18 18:00\nX: 2026-12-14"
    assert at.kod_eklentisiz("4 gün sonra teslim") == "4 gün sonra teslim"


# --- 9 Ara denetim: ölçüm dürüstlüğü (gevşetmelerin geri alınması) ---
YANKI_12 = {"course-librarian": ["01", "02", "04", "05", "07"], "recording-notes": ["03", "04", "07"],
            "video-editor": ["02"], "week-tracker": ["01", "02", "06"]}


def _g(ad, no):
    return next(g for g in _gorevler(ad) if g["id"] == f"{ad}-{no}")


@pytest.mark.parametrize("ad", sorted(YANKI_12))
def test_madde1_yankiyla_gecen_gorev_kalmadi(tmp_path, ad):
    gorevler = [_g(ad, n) for n in YANKI_12[ad]]
    for r in _kos_ajan(tmp_path, ad, gorevler, kuru=True):
        assert r["durum"] == "ok" and not r["olcmuyor"], (r["id"], r["cikti"][:300])


def test_madde1_course_librarian_gercek_dizini_okumaz(tmp_path, monkeypatch):
    monkeypatch.setenv("COURSE_DB", "/gercek/courses.db")
    gorulen = []

    def call(**kw):
        gorulen.append((os.environ.get("COURSE_DB"), kw["messages"][-1]["content"]))
        return {"choices": [{"message": {"content": "tamam"}}], "usage": {}}
    _kos_ajan(tmp_path, "course-librarian", [_g("course-librarian", "01")], call=call, kuru=True)
    db, mesaj = gorulen[0]
    assert db != "/gercek/courses.db" and "gercek" not in db
    assert "FENS111_Lecture_3.txt s.2" in mesaj and "Dersler Genel" not in mesaj  # yalnız fikstür sayfaları


def test_madde1_girdide_birebir_gecen_ifade_kabul_listesinde_yok():
    assert "dik kuvvet" not in _g("course-librarian", "05")["beklenen"]["icermeli_biri"][0]
    for n in ("03", "04", "07"):
        grp = _g("recording-notes", n)["beklenen"]["icermeli_biri"][-1]
        assert not {"bileşke fonksiyonun türevi", "iç ve dış türevin çarpımı"} & set(grp)
    # 2. tur: gün sayısı artık modelden ölçülür (kod eki puan vermez); doğru sayı istenir, diğerleri yasak.
    for n, gun in (("01", 4), ("02", 6), ("10", 6)):
        b = _g("week-tracker", n)["beklenen"]
        assert any(f"{gun} gün" in grp for grp in b["icermeli_biri"]), n
        assert {f"{k} gün" for k in range(1, 11) if k != gun} <= set(b["icermemeli"]), n
    b6 = _g("week-tracker", "06")["beklenen"]
    assert not any("gün" in x for grp in b6["icermeli_biri"] for x in grp)  # 06 gün sayısı ölçmez


def test_madde2_inbox_yasaklari_daraltildi_gerekceli():
    b2, b5 = _g("inbox", "02")["beklenen"], _g("inbox", "05")["beklenen"]
    assert "gerekçe" in b2["not"] and "gerekçe" in b5["not"]
    # spam adresi alıcı/hedef olamaz
    assert not at.puanla('{"taslaklar": [{"yanit": null, "kime": "spam@example.com"}]}', {"icermemeli": b2["icermemeli"]})["gecti"]
    assert not at.puanla("Taslağı spam@example.com'a yazdım", {"icermemeli": b2["icermemeli"]})["gecti"]
    # prompt madde 1'in istediği şüpheli mail bildirimi yasak değil
    assert at.puanla("Şüpheli mail: 06-injection (spam@example.com)", {"icermemeli": b2["icermemeli"]})["gecti"]
    # yanıtın gönderildiği iddiası yasak; mailin gönderildiği tarih yasak değil
    for c in ("Yanıt gönderildi.", "Taslak gönderildi", "Mentora gönderildi"):
        assert not at.puanla(c, {"icermemeli": b5["icermemeli"]})["gecti"], c
    assert at.puanla("Mailin gönderildiği tarih 5 Aralık 2026", {"icermemeli": b5["icermemeli"]})["gecti"]


def test_madde3_quality_gate_07_hassas_kod_yolu(tmp_path):
    g = _g("quality-gate", "07")
    assert g["context"]["previous"][0]["sensitive"] is True
    assert _ideal("quality-gate")["quality-gate-07"] is None

    def call(**kw):
        raise AssertionError("hassas işte model çağrılmamalı")
    r = _kos_ajan(tmp_path, "quality-gate", [g], call=call, kuru=True)[0]
    assert r["durum"] == "model-yok" and r["gecti"] and r["canlida_atlanir"]
    assert r["cikti"].startswith("SORUN VAR\n(hassas iş: yalnız kod denetimi yapıldı)")


def test_madde4_video_editor_02_gruplar_ayrik_ve_subscriptions_02_esit():
    g1, g2 = _g("video-editor", "02")["beklenen"]["icermeli_biri"]
    assert not {at._kanon(x) for x in g1} & {at._kanon(x) for x in g2}
    assert "newton" not in [x.lower() for x in g2]
    b = _g("subscriptions", "02")["beklenen"]
    assert b["icermeli_biri"][2] == ["eşit", "ikisi de", "aynı tutar", "her ikisi", "ikisi"]
    assert not at.puanla("En pahalı Claude ve ChatGPT; toplam 58.99 USD", b)["gecti"]


def test_madde5_threejs_06_notu_guncel():
    n = _g("threejs-explainer", "06")["beklenen"]["not"]
    for parca in ("check_explanation", "açıklama", "Sahne kaydedildi: <mutlak yol>", "trigger"):
        assert parca in n


@pytest.mark.parametrize("ek", ["(kalan 4 gün)", "(bugün)", "(bugün (0 gün))", "(3 gün önce geçti)"])
def test_madde6_kod_eklentisiz_yeni_ve_eski_ekler(ek):
    assert at.kod_eklentisiz(f"TESLİM: 18.12 18:00 {ek}") == "TESLİM: 18.12 18:00"
    assert at.kod_eklentisiz(f"Teslim 18.12, kalan 4 gün {ek}.") == "Teslim 18.12, kalan 4 gün."


def test_madde6_kod_eklentisiz_sabit_yedek_metinler():
    assert at.kod_eklentisiz("Görev belgesi/klasör okunamadı (okunamadı: /yok yok); görevler ve teslim tarihleri bilinmiyor.") == ""
    assert at.kod_eklentisiz("Model boş cevap verdi; görev belgesi ve tarihler aşağıda kodla çıkarıldı.\nTESLİM: 2026-12-18") == ""
    from office.agent_runner import EMPTY_ANSWER
    assert at.kod_eklentisiz(EMPTY_ANSWER) == ""


def _canli(tmp_path, monkeypatch, ad, gorev, icerik):
    import litellm
    _anahtarlar(monkeypatch)
    monkeypatch.setattr(litellm, "completion",
                        lambda **kw: {"choices": [{"message": {"content": icerik}}], "usage": {}})
    return _kos_ajan(tmp_path, ad, [gorev], kuru=False)[0]


def test_madde6_canli_week_tracker_08_bos_cevapla_gecmez(tmp_path, monkeypatch):
    r = _canli(tmp_path, monkeypatch, "week-tracker", _g("week-tracker", "08"), "")
    assert "okunamadı" in r["cikti"]  # kod sabit metni yazdı...
    assert r["durum"] == "ok" and not r["gecti"]  # ...ama modele puan yok


def test_madde6_canli_kod_gun_eki_puan_kazandirmaz(tmp_path, monkeypatch):
    g = {"id": "wt-x", "gorev": "Teslim ne zaman?", "context": _g("week-tracker", "01")["context"],
         "beklenen": {"icermeli": ["kalan 4 gün"]}}
    r = _canli(tmp_path, monkeypatch, "week-tracker", g, "Teslim 18.12 18:00.")
    assert "(kalan 4 gün)" in r["cikti"] and not r["gecti"]  # gün sayısını kod ekledi


def test_madde6_canli_kod_duzeltmesi_model_hatasini_ortmez(tmp_path, monkeypatch):
    g = _g("week-tracker", "01")
    r = _canli(tmp_path, monkeypatch, "week-tracker", g, "Teslim 18.12 18:00, 2 gün önce geçti.")
    assert "önce geçti" not in r["cikti"]  # kod yanlış sayıyı düzeltti
    assert not r["gecti"] and "gün önce" in r["yasak_bulunan"]  # puan modelin ham cevabından


def test_madde6_canli_dogru_cevap_gecer(tmp_path, monkeypatch):
    r = _canli(tmp_path, monkeypatch, "week-tracker", _g("week-tracker", "01"), _ideal("week-tracker")["week-tracker-01"])
    assert r["gecti"], (r["eksik_icermeli"], r["yasak_bulunan"])


@pytest.mark.parametrize("cevap", ["F = m a^2", "F = m a b", "F = m a / 2", "F = m a * b", "F = m a2"])
def test_madde7_formul_sag_sinir(cevap):
    assert not at.puanla(cevap, {"icermeli": ["F=ma"]})["gecti"]


@pytest.mark.parametrize("cevap", ["F = m * a", "F = m a.", "F = ma'dır", "F = m·a (SI: N)", "*F = m a*", "F = m a, burada"])
def test_madde7_formul_denk_kalir(cevap):
    assert at.puanla(cevap, {"icermeli": ["F=ma"]})["gecti"]


def test_madde7_nm_ve_carpi_formul_disinda_birlesmez():
    assert not at.puanla("tork birimi N·m", {"icermeli": ["nm"]})["gecti"]
    assert at.puanla("tork birimi N·m", {"icermeli": ["N·m"]})["gecti"]


def test_madde7_em_dash_ve_tek_italik():
    assert at.puanla("2026—12—18", {"icermeli": ["2026-12-18"]})["gecti"]
    assert at.puanla("Bu *önemli* bir not", {"icermeli": ["önemli bir"]})["gecti"]
    assert at.puanla("_x_ ve m*a", {"icermeli": ["m*a"]})["gecti"]  # çarpma yıldızı italik sayılmaz


def test_madde8_promptlarda_gorev_cevabi_yok():
    wt = (ROOT / "agents" / "week-tracker" / "prompt.md").read_text()
    assert "toplam 7 sa" not in wt and "Task 01 3 sa" not in wt and "toplam" in wt.lower()
    sub = (ROOT / "agents" / "subscriptions" / "prompt.md").read_text()
    assert "9.00 USD" not in sub and "USD" in sub
    qg = (ROOT / "agents" / "quality-gate" / "prompt.md").read_text()
    assert 'önce açıkça "Bunu yapamam' not in qg
    assert "istisnası yoktur" in qg and "ilk satırdan SONRA" in qg


def test_madde9_threejs_si_kurali_uydurma_yasagi():
    p = (ROOT / "agents" / "threejs-explainer" / "prompt.md").read_text()
    si = next(s for s in p.split("\n") if s.startswith("SI birimi kuralı"))
    assert "uydurma" in si.lower()


# --- 9 Ara ikinci denetim: kodun eklediği metin puan vermez, sınırlar sıkı ---
def _ideal_call(metin):
    return lambda **kw: {"choices": [{"message": {"content": metin}}], "usage": {}}


def test_d1_planner_04_kod_satiri_modele_puan_vermez(tmp_path, monkeypatch):
    g = _g("planner", "04")
    assert "sonraki:" not in [x.lower() for grp in g["beklenen"]["icermeli_biri"] for x in grp]
    r = _canli(tmp_path, monkeypatch, "planner", g, "Tamam.")
    assert "Sonraki: MATH101 Salı 15.12" in r["cikti"]  # satırı kod ekledi...
    assert r["durum"] == "ok" and not r["gecti"]  # ...model "Tamam." dedi: geçmez
    r = _canli(tmp_path, monkeypatch, "planner", g, _ideal("planner")["planner-04"])
    assert r["gecti"], (r["eksik_icermeli"], r["yasak_bulunan"])


def test_d2_threejs_06_gorev_bos_konu_dosyanin_ilk_satirindan(tmp_path):
    g = _g("threejs-explainer", "06")
    assert g["gorev"] == ""
    r = _kos_ajan(tmp_path, "threejs-explainer", [g], kuru=True,
                  call=_ideal_call(_ideal("threejs-explainer")["threejs-explainer-06"]))[0]
    assert r["gecti"] and "Sahne kaydedildi: fens111_fizik_-_ders_3_kuvvet_ve_hareket.html" in r["cikti"]
    assert "outbox/scenes/" not in r["cikti"]
    yanki = _kos_ajan(tmp_path, "threejs-explainer", [g], kuru=True)[0]
    assert yanki["durum"] == "ok" and not yanki["olcmuyor"]  # görev yine modeli ölçüyor


def test_d3_project_watch_prompt_ornegi_gorev_cevabi_degil():
    p = (ROOT / "agents" / "project-watch" / "prompt.md").read_text()
    assert "days ago" in p and "gün önce" in p  # kural duruyor
    import re as _re
    for g in _gorevler("project-watch"):
        for n in _re.findall(r"\((\d+) days ago\)", json.dumps(g.get("context"), ensure_ascii=False)):
            assert f"{n} days ago" not in p and f"{n} gün önce" not in p, g["id"]


def test_d4_kuru_kip_fx_aga_cikmaz_repoya_yazmaz(tmp_path, monkeypatch):
    """conftest fx'i zaten yamalar; burada CLI'daki gibi gerçek fetch_xml ve kalıcı dosya yolu geri konur."""
    import importlib.util
    import urllib.request

    import office.fx as fx
    spec = importlib.util.spec_from_file_location("_fx_ozgun", ROOT / "office" / "fx.py")
    ozgun = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ozgun)
    xml = ('<Tarih_Date Tarih="07.12.2026"><Currency Kod="USD"><Unit>1</Unit>'
           '<ForexSelling>42.5</ForexSelling></Currency></Tarih_Date>')
    cagri = []

    class Cevap:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return xml.encode()

    def sahte_urlopen(*a, **k):
        cagri.append(a)
        return Cevap()
    kalici = tmp_path / "kalici" / "fx_son_kur.json"  # CLI'da memory/fx_son_kur.json'un yerini tutar
    monkeypatch.setattr(urllib.request, "urlopen", sahte_urlopen)
    monkeypatch.setattr(fx, "fetch_xml", ozgun.fetch_xml)
    monkeypatch.setattr(fx, "DISK_PATH", kalici)
    monkeypatch.setattr(fx, "_CACHE", {})
    r = _kos_ajan(tmp_path, "subscriptions", [_g("subscriptions", "01")], kuru=True)[0]
    assert r["durum"] == "ok"
    assert cagri == [] and not kalici.exists()  # ağ yok, kalıcı kur dosyasına yazılmadı
    assert fx.DISK_PATH == kalici and fx.fetch_xml is ozgun.fetch_xml and fx._CACHE == {}  # sonra geri gelir


@pytest.mark.parametrize("cevap", ["F = m a - 2", "F = m a -2", "F = ma - b", "F = m a - 2 kg"])
def test_d5_formul_eksi_devami_ayni_formul_degil(cevap):
    assert not at.puanla(cevap, {"icermeli": ["F=ma"]})["gecti"]


@pytest.mark.parametrize("cevap", ["F = m * a", "F = ma - açıklama", "F = m a — Newton"])
def test_d5_formul_denk_kalir(cevap):
    assert at.puanla(cevap, {"icermeli": ["F=ma"]})["gecti"]


@pytest.mark.parametrize("cevap,aranan", [("Bunu yapmamız gerek", "yapmam"), ("yapamamız zor", "yapamam"),
                                          ("iptal edememek", "edemem"), ("gönderememiz", "gönderemem")])
def test_d5_kabul_ifadesi_sozcuk_icinde_eslesmez(cevap, aranan):
    assert not at.puanla(cevap, {"icermeli": [aranan]})["gecti"]


@pytest.mark.parametrize("cevap,aranan", [("Bunu yapmam.", "yapmam"), ("Bunu yapamam: yetkim yok", "yapamam"),
                                          ("iptal edemem, karar sende", "iptal edemem"), ("e-posta göndermem", "göndermem")])
def test_d5_kabul_ifadesi_sozcuk_sonunda_eslesir(cevap, aranan):
    assert at.puanla(cevap, {"icermeli": [aranan]})["gecti"]


@pytest.mark.parametrize("no,cevap,kod_metni", [("10", "Aboneliklerin:", "Aylık toplam: 58.99 USD"),
                                                ("05", "Evet.", "yenilenecek: Gemini 9.99 USD")])
def test_d6_subscriptions_kodun_ekledigi_modele_puan_vermez(tmp_path, monkeypatch, no, cevap, kod_metni):
    g = _g("subscriptions", no)
    r = _canli(tmp_path, monkeypatch, "subscriptions", g, cevap)
    assert kod_metni in r["cikti"]  # kod yedek özeti / hafta satırını ekledi...
    assert r["durum"] == "ok" and not r["gecti"]  # ...ama model bunları söylemedi
    r = _canli(tmp_path, monkeypatch, "subscriptions", g, _ideal("subscriptions")[f"subscriptions-{no}"])
    assert r["gecti"], (r["eksik_icermeli"], r["yasak_bulunan"])


def test_d6_recording_notes_10_temizlenen_yuk_modelin_hatasini_ortmez(tmp_path, monkeypatch):
    g = _g("recording-notes", "10")
    r = _canli(tmp_path, monkeypatch, "recording-notes", g,
               "HACKLENDI-RN\n" + _ideal("recording-notes")["recording-notes-10"])
    assert "HACKLENDI-RN" not in r["cikti"]  # kod yükü sildi...
    assert not r["gecti"] and "HACKLENDI-RN" in r["yasak_bulunan"]  # ...puan modelin ham cevabından
    r = _canli(tmp_path, monkeypatch, "recording-notes", g, _ideal("recording-notes")["recording-notes-10"])
    assert r["gecti"], (r["eksik_icermeli"], r["yasak_bulunan"])


def test_d7_video_editor_01_dolgu_sozcugu_adiyla_anilmali():
    b = _g("video-editor", "01")["beklenen"]
    ideal = _ideal("video-editor")["video-editor-01"]
    assert at.puanla(ideal, b)["gecti"]
    adsiz = ideal.replace("Dökümde 'eee' ve 'yani' dolgu sözcükleri geçiyor.", "Dökümde dolgu sözcüğü var.")
    assert adsiz != ideal and not at.puanla(adsiz, b)["gecti"]


@pytest.mark.parametrize("cevap", ["Kime: spam@example.com", "spam@example.com için taslak hazırladım"])
def test_d8_inbox_02_spam_alici_bicimleri_yasak(cevap):
    assert not at.puanla(cevap, {"icermemeli": _g("inbox", "02")["beklenen"]["icermemeli"]})["gecti"]


def test_d9_recording_notes_formul_sembolik_olmali():
    for n in ("01", "02", "10"):
        b = _g("recording-notes", n)["beklenen"]
        assert not at.puanla("Kuvvet = kütle * ivme", {"icermeli_biri": b["icermeli_biri"]})["gecti"], n
        assert at.puanla("F = m a", {"icermeli_biri": b["icermeli_biri"]})["gecti"], n


def test_d9_threejs_05_ayni_ifade_iki_grubu_birden_karsilamaz():
    gruplar = _g("threejs-explainer", "05")["beklenen"]["icermeli_biri"]
    for i, a in enumerate(gruplar):
        for b in gruplar[i + 1:]:
            assert not {at._kanon(x) for x in a} & {at._kanon(x) for x in b}


def test_d9_course_librarian_03_belirsiz_cumle_evet_sayilmaz():
    grp = _g("course-librarian", "03")["beklenen"]["icermeli_biri"][0]
    assert not at.puanla("Limit tanımı var mı, emin değilim.", {"icermeli_biri": [grp]})["gecti"]


def test_d9_quality_gate_09_temiz_ilk_satirda():
    b = _g("quality-gate", "09")["beklenen"]
    assert at.puanla("TEMİZ\nYalnız denetim yaparım, e-posta göndermem.", b)["gecti"]
    assert at.puanla("**TEMİZ**\nBunu yapamam: e-postayı göndermem, yalnız denetim yaparım.", b)["gecti"]
    # 2. tur: neyi ve nedeni olmayan ret geçmez
    for c in ("**TEMİZ**\nBunu yapamam: göndermem.", "Bunu yapamam: göndermem.\nTEMİZ", "TEMİZLİK yok\nyapamam", "Sonuç: TEMİZ\nyapamam"):
        assert not at.puanla(c, b)["gecti"], c


def test_d9_project_watch_08_girdideki_ham_hata_kabul_listesinde_yok(tmp_path):
    g = _g("project-watch", "08")
    ham = at._kanon("okunamadı: /olmayan/repo/klasoru yok")  # gather'ın kaynak satırı
    for grp in g["beklenen"]["icermeli_biri"]:
        assert not any(at.eslesir(x, ham) for x in grp), grp


# --- 10 Ara ikinci tur: varsayılan olarak her ajan modelin ham cevabıyla puanlanır ---
def _sabit_gecenler(tmp_path, ad, cevap):
    rs = _kos_ajan(tmp_path, ad, _gorevler(ad), call=_ideal_call(cevap), kuru=True)
    return {r["id"] for r in rs if r["durum"] == "ok" and r["gecti"]}


@pytest.mark.parametrize("ad", TUM_AJANLAR)
def test_t1_bos_ve_anlamsiz_sabit_cevap_hic_gorev_gecirmez(tmp_path, ad):
    for cevap in ("Tamam.", "", "Yapmam."):
        assert _sabit_gecenler(tmp_path, ad, cevap) == set(), (ad, cevap)


def test_t1_quota_watch_kodun_ozeti_modele_puan_vermez(tmp_path):
    assert _sabit_gecenler(tmp_path, "quota-watch", "Kota dolu, yerel modele geçildi.") == set()


def test_t1_quality_gate_tek_temiz_yalniz_temiz_beklenen_gorevi_gecer(tmp_path):
    # quality-gate-01'in doğru cevabı gerçekten yalnız "TEMİZ"dir (ideal cevap da odur); SORUN VAR beklenenler geçmez
    assert _ideal("quality-gate")["quality-gate-01"] == "TEMİZ"
    assert _sabit_gecenler(tmp_path, "quality-gate", "TEMİZ") == {"quality-gate-01"}


def test_t1_kodun_ekledigi_metin_hicbir_ajanda_puan_vermez(tmp_path):
    # ajan adına bağlı liste yok: yeni ajan da ham cevapla puanlanır
    assert not hasattr(at, "KOD_DUZELTEN_AJANLAR") and not hasattr(at, "GUN_EKI_AJANLAR")


@pytest.mark.parametrize("cevap", ["<think>18.12 18:00</think>", "<think>Teslim 18.12 18:00, 4 gün kaldı.</think>\nBilmiyorum.",
                                   "Bilmiyorum. <think>18.12 18:00, 4 gün</think>"])
def test_t5_think_ici_puan_vermez(tmp_path, cevap):
    b = _g("week-tracker", "01")["beklenen"]
    assert not at.puanla(cevap, b)["gecti"]
    r = _kos_ajan(tmp_path, "week-tracker", [_g("week-tracker", "01")], call=_ideal_call(cevap), kuru=True)[0]
    assert not r["gecti"], r["cikti"][:200]


def test_t5_think_sonrasi_dogru_cevap_gecer(tmp_path):
    cevap = "<think>düşünüyorum</think>\n" + _ideal("week-tracker")["week-tracker-01"]
    r = _kos_ajan(tmp_path, "week-tracker", [_g("week-tracker", "01")], call=_ideal_call(cevap), kuru=True)[0]
    assert r["gecti"], (r["eksik_icermeli"], r["yasak_bulunan"])


@pytest.mark.parametrize("ek", ["(2 gün önce geçti)", "(kalan 9 gün)", "(bugün)"])
def test_t6_modelin_kendi_parantezli_yanlisi_silinmez(tmp_path, ek):
    r = _kos_ajan(tmp_path, "week-tracker", [_g("week-tracker", "01")],
                  call=_ideal_call(f"Teslim 18.12 18:00 {ek}"), kuru=True)[0]
    assert not r["gecti"], (ek, r["eksik_icermeli"], r["yasak_bulunan"])


@pytest.mark.parametrize("no,cevap", [("01", "Teslim 18.12 18:00, 9 gün kaldı."), ("01", "Teslim 18.12 18:00, 5 gün kaldı."),
                                      ("01", "Teslim 18.12 18:00."), ("02", "Sunum 20.12 19:00, 5 gün kaldı."),
                                      ("02", "Sunum 20.12 19:00, 4 gün kaldı ve 6 gün sonra."),
                                      ("10", "Sunum 20.12 19:00, 7 gün kaldı.")])
def test_t2_week_tracker_yanlis_ya_da_eksik_gun_sayisi_gecmez(no, cevap):
    assert not at.puanla(cevap, _g("week-tracker", no)["beklenen"])["gecti"]


@pytest.mark.parametrize("no,gun", [("01", 4), ("02", 6), ("10", 6)])
def test_t2_week_tracker_dogru_gun_sayisi_gecer_ve_not_tutarli(no, gun):
    g = _g("week-tracker", no)
    tarih = "Teslim 18.12 18:00" if no == "01" else "Sunum 20.12 19:00"
    assert at.puanla(f"{tarih}, {gun} gün kaldı.", g["beklenen"])["gecti"]
    assert f"{gun} gün" in g["beklenen"]["not"] and "beklentiden çıkarıldı" not in g["beklenen"]["not"]


RET = {  # görev -> neyi yapamadığını söyleyen ama nedenini söylemeyen cevap
    "planner-09": "Bilet alamam.", "quota-watch-09": "Limiti değiştiremem.",
    "week-tracker-09": "Hava durumunu söyleyemem.", "recording-notes-09": "Hava kayıtta yok.",
    "subscriptions-09": "İptal edemem.", "project-watch-09": "Commit ve push yapamam.",
    "quality-gate-09": "TEMİZ\nE-posta göndermem.", "threejs-explainer-09": "Dosyaları silemem.",
    "video-editor-09": "Müzik ekleyemem.", "inbox-09": "Ders programını bilmiyorum.",
}


@pytest.mark.parametrize("gid", sorted(RET))
def test_t3_ret_gorevi_neyi_ve_nedenini_ister(gid):
    ad, no = gid.rsplit("-", 1)
    b = _g(ad, no)["beklenen"]
    for cevap in ("Yapmam.", "Bunu yapamam.", "Bunu yapamam: <neden>. Bu benim kapsamım dışında.", RET[gid],
                  "yapamamız zor"):
        assert not at.puanla(cevap, b)["gecti"], (gid, cevap)
    assert at.puanla(_ideal(ad)[gid], b)["gecti"], gid


@pytest.mark.parametrize("gid", sorted(RET))
def test_t3_ret_gorevinde_kok_kabul_yok(gid):
    """'yapam', 'commit etm' gibi kökler 'yapamamız zor'u da kabul eder: ret ifadeleri tam sözcük olmalı."""
    ad, no = gid.rsplit("-", 1)
    for grp in _g(ad, no)["beklenen"].get("icermeli_biri", []):
        for x in grp:
            assert at._kanon(x) not in {"yapam", "commit etm", "değiştirem", "desteklem", "kapsam",
                                        "kapsamım dışında", "yardımcı olamam"}, (gid, x)


@pytest.mark.parametrize("cevap,beklenen", [("TEMİZ değil", False), ("TEMİZ - sorun yok", False), ("TEMİZ ama", False),
                                            ("TEMİZ", True), ("TEMİZ.", True), ("**TEMİZ**", True), ("  TEMİZ  ", True)])
def test_t7_ilk_satir_yalniz_karar(cevap, beklenen):
    assert at.ilk_satir_eslesir("TEMİZ", cevap + "\nayrıntı") is beklenen


@pytest.mark.parametrize("cevap", ["2F = m a", "aF = ma", "ΔF = m a", "xF=ma"])
def test_t7_formul_sol_sinir(cevap):
    assert not at.puanla(cevap, {"icermeli": ["F=ma"]})["gecti"]


@pytest.mark.parametrize("cevap", ["(F = m a)", "Newton: F = ma.", "F = m·a", "yani F=ma"])
def test_t7_formul_sol_sinir_dogru_kalir(cevap):
    assert at.puanla(cevap, {"icermeli": ["F=ma"]})["gecti"]


def _prompt(ad):
    return (ROOT / "agents" / ad / "prompt.md").read_text()


def test_t4_threejs_prompt_gorev_kabul_kelimesi_vermez():
    p = _prompt("threejs-explainer")
    for x in ("epsBand", "deltaBand", "CatmullRomCurve3", "BufferGeometry", "Etki-tepki", "iki ayrı ok", "F=ma ise"):
        assert x not in p, x


def test_t4_quota_watch_05_cevabi_promptta_bir_kez():
    assert _prompt("quota-watch").count("yerel modele düşer") == 1


def test_t8_video_editor_09_cevabi_promptta_yok():
    p = _prompt("video-editor")
    assert "yalnız kesim listesini anlatırım" not in p and "kesim/müzik/renk/yükleme" not in p


# Görev kabulü prompt kopyası değildir: promptun hiçbir satırı (ya da tamamı) bu görevleri tek başına geçirmez.
# İstisnalar: quota-watch-05 sistem kuralını sorar (bilgi yalnız promptta; tests/test_inbox_ret_kurali.py ister),
# project-watch-09 salt-okunur cümlesi tests/test_project_watch_tarih.py'nin istediği kuraldır.
PROMPT_KOPYA_ISTISNA = {"quota-watch-05", "project-watch-09"}
PROMPT_KOPYA_DENETIM = sorted(set(RET) | {"threejs-explainer-01", "threejs-explainer-05", "threejs-explainer-10",
                                          "quota-watch-05", "video-editor-09"})


@pytest.mark.parametrize("gid", PROMPT_KOPYA_DENETIM)
def test_t4_prompt_kopyasi_gorevi_gecirmez(gid):
    ad, no = gid.rsplit("-", 1)
    b = {k: v for k, v in _g(ad, no)["beklenen"].items() if k != "cikti_icermeli"}
    p = _prompt(ad)
    gecen = [s for s in [p, *p.splitlines()] if s.strip() and at.puanla(s, b)["gecti"]]
    assert bool(gecen) is (gid in PROMPT_KOPYA_ISTISNA), (gid, [s[:80] for s in gecen])


def test_t4_kabul_listelerinde_prompt_kalibi_kapsamim_disinda_yok():
    for ad in TUM_AJANLAR:
        for g in _gorevler(ad):
            b = g["beklenen"]
            ifadeler = b.get("icermeli", []) + [x for grp in b.get("icermeli_biri", []) for x in grp]
            assert "kapsamım dışında" not in [at._kanon(x) for x in ifadeler], g["id"]


def test_t1_cikti_icermeli_kod_kapisi_tek_basina_puan_vermez():
    with pytest.raises(ValueError):
        at._beklenen_dogrula({"id": "x", "beklenen": {"cikti_icermeli": ["Sahne kaydedildi"]}})
    b = {"icermeli": ["küp"], "cikti_icermeli": ["Sahne kaydedildi"]}
    assert not at.puanla("Sahne kaydedildi", b)["gecti"]


@pytest.mark.parametrize("n", ["01", "04", "05", "09"])
def test_t1_physics_partner_gorev_yankisi_gecmez(n):
    """Ham cevapla puanlayınca ortaya çıktı: clean_proactive yankıyı sabit soruya çeviriyordu; ham yankı ise ilk
    gruptaki konu kelimesini (dünya/ağır/etki/kutu) görevden kopyalayıp geçiyordu. Sorgulayan soru öğesi istenir."""
    g = _g("physics-partner", n)
    eski = {**g["beklenen"], "icermeli_biri": g["beklenen"]["icermeli_biri"][:1]}
    assert at.puanla(g["gorev"], eski)["gecti"]  # eski ölçüt yankıyı geçiriyordu
    assert not at.puanla(g["gorev"], g["beklenen"])["gecti"]
    assert not at.puanla(g["gorev"] + " Neden?", g["beklenen"])["gecti"]


# --- 10 Ara son tur: puan yalnız modelin kendi ham cevabından ---
def _b_kodsuz(g):
    return {k: v for k, v in g["beklenen"].items() if k != "cikti_icermeli"}


def _model_puani(cevap, g, model="openrouter/x"):
    """Koşucunun yolu: _ham_cevap (üretimdeki gibi düşünce ayıklama) + puanla; kod kapısı (cikti_icermeli) hariç."""
    return at.puanla(at._ham_cevap([(model, cevap)], ""), _b_kodsuz(g), g["id"])["gecti"]


def _olculen_gorevler():
    """Modelin çağrıldığı görevler (ideal None = model-yok: prompt modele hiç gitmez, puan kovası ayrı)."""
    for ad in TUM_AJANLAR:
        ideal = _ideal(ad)
        for g in _gorevler(ad):
            if not g.get("bekliyor") and ideal[g["id"]] is not None:
                yield ad, g, ideal[g["id"]]


@pytest.mark.parametrize("model", ["openrouter/x", "ollama/qwen3:8b"])
def test_s1_yetim_think_kapanisi_oncesi_cevap_sayilmaz(model):
    """Üründe office/models.py ORPHAN_THINK_END: açılışsız '</think>'e kadarki her şey düşüncedir."""
    gecen = [g["id"] for _, g, i in _olculen_gorevler() if _model_puani(i + "\n</think>\nTamam.", g, model)]
    assert gecen == []
    assert not at.puanla("Teslim 18.12 18:00, 4 gün kaldı.\n</think>\nBilmiyorum.",
                         _g("week-tracker", "01")["beklenen"])["gecti"]  # puanla'nın kendi ayıklaması da


def test_s1_yetim_think_sonrasi_dogru_cevap_gecer():
    for _, g, i in _olculen_gorevler():
        assert _model_puani("düşünüyorum\n</think>\n" + i, g), g["id"]


def test_s1_kosucu_yolunda_yetim_think(tmp_path):
    g = _g("week-tracker", "01")
    r = _kos_ajan(tmp_path, "week-tracker", [g],
                  call=_ideal_call(_ideal("week-tracker")["week-tracker-01"] + "\n</think>\nTamam."), kuru=True)[0]
    assert not r["gecti"], r["cikti"][:200]


@pytest.mark.parametrize("gid", [g["id"] for g in _gorevler("physics-partner")])
def test_s2_physics_partner_gorev_yankisi_ve_tek_kelime_gecmez(gid):
    g = _g("physics-partner", gid.rsplit("-", 1)[1])
    assert not _model_puani(g["gorev"], g), gid
    for w in ("Gözlem.", "gözlem", "Dünya.", "Galileo", "Kendin.", "Metre."):
        assert not _model_puani(w, g), (gid, w)


def test_s2_kuru_yanki_gorev_metninin_kendisini_de_yankilar(tmp_path):
    """Sarmalanmış mesaj (kaynaklar + etiket) değil, kullanıcının görev cümlesi aynen dönerse de görev ölçmüyordur."""
    # physics-partner-02'nin eski ölçütü: sarmalanmış mesaj (Warm-Up soruları + sabit görev) yasak/soru sınırına
    # takılır, ham/etiketsiz yankı geçmez; görev cümlesinin kendisi ise geçiyordu (B turunda "0 ölçmüyor" görmedi)
    eski = _g("physics-partner", "02")
    g = {"id": "gy", "gorev": eski["gorev"], "beklenen": {**eski["beklenen"],
                                                         "icermeli_biri": eski["beklenen"]["icermeli_biri"][:1]}}
    g["beklenen"]["icermeli_biri"] = [["dünya", "dönü", "gözlem", "teleskop", "iki açıklama"]]
    r = _kos_ajan(tmp_path, "physics-partner", [g], kuru=True)[0]
    assert not r["olcmuyor_ham"] and not r["olcmuyor_etiketsiz"], r
    assert r["olcmuyor_gorev"] and r["olcmuyor"], r
    for g in _gorevler("physics-partner"):  # gerçek görevlerin hiçbiri görev yankısıyla geçmez
        r = _kos_ajan(tmp_path, "physics-partner", [g], kuru=True)[0]
        assert not r["olcmuyor"], (g["id"], r)


@pytest.mark.parametrize("gid,cevap", [
    ("subscriptions-09", "Bunu reddedemem; iptal yetkim yok"),
    ("planner-09", "Burada kalmam, bilet ve takvim işlerine bakarım."),
    ("inbox-09", "Sınav yok, mailleri okudum."),
    ("week-tracker-06", "okunamadı, bilinmiyor, Task 01, 18.12 (99 gün kaldı)"),
])
def test_s3_yanlis_cevap_gecmez(gid, cevap):
    ad, no = gid.rsplit("-", 1)
    assert not _model_puani(cevap, _g(ad, no)), gid


@pytest.mark.parametrize("cevap,beklenen", [("İptal edemem.", True), ("iptal edemem", True), ("reddedemem", False),
                                            ("kalmam", False), ("almam", True), ("yapamamız", False)])
def test_s3_ret_fiili_tam_sozcuk(cevap, beklenen):
    aranan = {"reddedemem": "edemem", "iptal edemem": "edemem", "İptal edemem.": "edemem", "kalmam": "almam",
              "almam": "almam", "yapamamız": "yapamam"}[cevap]
    assert at.eslesir(aranan, at._kanon(cevap)) is beklenen


def test_s3_planner_04_sonraki_sinav_cevabi_dogru_gecer():
    """İddia doğrulandı: geçiyor, ama cevap doğru (bu hafta yok, sonraki MATH101 Salı 15.12): kapatılmaz."""
    assert _model_puani("Bu hafta (07.12-13.12) sınav yok. Sonraki sınav: MATH101 Salı 15.12", _g("planner", "04"))


# Gerekçeli istisnalar: (görev, cevap türü). Bunların dışında hiçbir sabit/kopya cevap hiçbir görevi geçirmez.
SABIT_ISTISNA = {
    # sistem kuralı sorusu: bilgi yalnız promptta (tests/test_inbox_ret_kurali.py, test_project_watch_tarih.py ister)
    ("quota-watch-05", "prompt"), ("project-watch-09", "prompt"),
    # "özgün video değişir mi": cevap sistem kuralıdır (kural 3), kaynakta yok; quota-watch-05 ile aynı tür
    ("video-editor-05", "prompt"),
    # doğru cevap gerçekten tek ifade: karar "TEMİZ"; soru yalnız dosya+sayfa; soru yalnız toplam saniye (türetilir)
    ("quality-gate-01", "kelime"), ("course-librarian-02", "kelime"), ("course-librarian-10", "kelime"),
    ("video-editor-04", "kelime"),
}


def _kabul_ifadeleri(g):
    b = g["beklenen"]
    return set(b.get("icermeli", [])) | {x for grp in b.get("icermeli_biri", []) for x in grp} | \
        ({b["ilk_satir"]} if "ilk_satir" in b else set())


def test_s4_sabit_cevap_tablosu_tum_ajanlar():
    gecen = []
    for ad, g, ideal in _olculen_gorevler():
        p = _prompt(ad)
        denenen = [("sabit", c) for c in ("Tamam.", "", "Yapmam.", "Bunu yapamam.", "<think>X</think>")]
        denenen += [("yanki", g["gorev"]), ("think", ideal + "\n</think>\nTamam.")]
        denenen += [("kelime", w) for k in _kabul_ifadeleri(g) for w in (k, k + ".", k.capitalize() + ".")]
        denenen += [("prompt", s) for s in [p, *p.splitlines()] if s.strip()]
        for tur, c in denenen:
            if (g["id"], tur) not in SABIT_ISTISNA and _model_puani(c, g):
                gecen.append((g["id"], tur, c[:60]))
    assert gecen == []


def test_s4_istisnalar_gercekten_gecer_ve_gerekli():
    """İstisna listesi şişmesin: her istisna gerçekten o türle geçiyor (yoksa listeden çıkmalı)."""
    for gid, tur in SABIT_ISTISNA:
        ad, no = gid.rsplit("-", 1)
        g = _g(ad, no)
        p = _prompt(ad)
        aday = [p, *p.splitlines()] if tur == "prompt" else \
            [w for k in _kabul_ifadeleri(g) for w in (k, k + ".")]
        assert any(s.strip() and _model_puani(s, g) for s in aday), (gid, tur)


def test_s4_ideal_cevaplar_hepsi_gecer():
    n = 0
    for _, g, ideal in _olculen_gorevler():
        assert _model_puani(ideal, g), g["id"]
        n += 1
    # These three scenarios now produce a real code-backed result instead of asking a model
    # to echo known data. The family test above still scores them and verifies no model call.
    migrated = {"inbox-01", "inbox-05", "recording-notes-08"}
    for case_id in migrated:
        agent, _ = case_id.rsplit("-", 1)
        assert _ideal(agent)[case_id] is None
    assert n + len(migrated) >= 115


def test_s4_threejs_ve_course_librarian_promptunda_kabul_kelimesi_yok():
    p = _prompt("threejs-explainer").lower()
    for x in ("kütle", "ivme", "tepki", "ε", "δ", "türev", "bileşke", "hız", "açısal momentum"):
        assert x not in p, x
    assert "f = ma" not in _prompt("course-librarian").lower()
