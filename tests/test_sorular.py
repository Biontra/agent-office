"""Soru toplama: TEK son kapı (office.sorular.son_kapi). Kullanıcıya giden soru YALNIZ uzmanların `SORU:` satırlarından
gelir; serbest metne dokunulmaz. Sorular tekleşir, ilk questions.max tanesi mesajın sonundaki "Sorular:" bölümüne
girer; gitmeyen her soru nedeniyle ve kaynağıyla loga yazılır. Beklenen sayılar testte elle/bağımsız hesaplanır."""

import logging
import re
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import office.scheduler as sch
import office.sorular as S
import ui.app as ui_app
from office.agent_runner import AgentOutput, run_agent
from office.config import load_agents
from office.secretary import handle
from office.store import Store
from tests.conftest import fake_response
from tests.test_conversation_log import konusmalar
from tests.test_secretary import ENV, FakeModels, make_office, route
from tests.test_scheduler import Notifier, make, run_tick


_MADDE = re.compile(r"- \S.* \([^()\s]+\)")


def bolum(text: str) -> list[str]:
    """Testin BAĞIMSIZ okuyucusu: mesajın sonundaki "Sorular:" bölümünün maddeleri (kapının kodunu kullanmaz).
    Bölümdeki HER satır "- soru (kaynak)" olmalı: başka bir satır (boş satır, sızan metin) testi düşürür."""
    bas = "Sorular:\n"
    i = text.rfind(bas)
    if i < 0 or (i > 0 and text[i - 2:i] != "\n\n"):
        return []
    satirlar = text[i + len(bas):].split("\n")
    sizan = [ln for ln in satirlar if not _MADDE.fullmatch(ln)]
    assert not sizan, f"Sorular: bölümüne madde olmayan satır sızdı: {sizan!r}"
    return [ln[2:] for ln in satirlar]


def tavan_yaz(office, n):
    yol = office / "office.yaml"
    yol.write_text(yol.read_text() + f"questions:\n  max: {n}\n")


# --- 1. SORU: satırları ------------------------------------------------------------------------------
def test_soru_satirlari_kesilir_metin_kalir():
    metin, sorular = S.soru_satirlari("Dersler hazır.\nSORU: Hangi gün?\nSORU: Kaç saat?")
    assert metin == "Dersler hazır." and sorular == ["Hangi gün?", "Kaç saat?"]


def test_yalniz_satir_basindaki_etiket_sayilir():
    metin, sorular = S.soru_satirlari("Not: SORU: bu soru değil\n  SORU: Bu soru mu?")
    assert sorular == ["Bu soru mu?"] and metin == "Not: SORU: bu soru değil"


def test_kod_citi_icindeki_soru_satiri_sayilmaz():
    girdi = "Komut:\n```\nSORU: kod içi\n```\n~~~\nSORU: tilde içi\n~~~\nSORU: Çalıştırayım mı?"
    metin, sorular = S.soru_satirlari(girdi)
    assert sorular == ["Çalıştırayım mı?"]
    assert "SORU: kod içi" in metin and "SORU: tilde içi" in metin


def test_tek_satirlik_cit_ve_kapanmayan_cit():
    metin, sorular = S.soru_satirlari("```SORU: örnek```\nSORU: Gerçek mi?\nSORU: Bu da mı?")
    assert sorular == ["Gerçek mi?", "Bu da mı?"] and metin == "```SORU: örnek```"
    metin, sorular = S.soru_satirlari("```\nSORU: Gizlenemez mi?")  # kapanmayan çit gizlemez
    assert sorular == ["Gizlenemez mi?"] and metin == "```"


def test_bos_soru_satiri_atilir_ve_sorusuz_metin_ayni():
    assert S.soru_satirlari("SORU:   \nTamam.") == ("Tamam.", [])
    for girdi in ("Tamam? Evet.", "Kod:\n```\nSORU: x\n```\n", "a  \n"):
        assert S.soru_satirlari(girdi)[0] == girdi


def test_run_agent_soru_satirlarini_ayri_alana_koyar(tmp_path, store):
    agents = load_agents(make_office(tmp_path) / "agents")
    call = lambda model, messages, **kw: fake_response("Bulgu var.\nSORU: Hangi dosya?")
    out = run_agent(agents["a"], "yap", {"previous": []}, store=store, task_id="t", call=call, env=ENV)
    assert out.text == "Bulgu var." and out.sorular == ["Hangi dosya?"]


def test_ajan_istemi_soru_kuralini_tek_sefer_soyler(tmp_path, store):
    agents = load_agents(make_office(tmp_path) / "agents")
    seen = []

    def call(model, messages, **kw):
        seen.append(messages[0]["content"])
        return fake_response("x")
    run_agent(agents["a"], "yap", {"previous": []}, store=store, task_id="t", call=call, env=ENV)
    assert seen[0].count("SORU: ...") == 1 and "düz metinde soru sorma" in seen[0]


# --- 2. kapı: tavan, tekleştirme, kaynak ---------------------------------------------------------------
def test_bes_uzman_iki_soru_azami_uc():
    uzmanlar = [(f"u{i}", [f"u{i} soru 1?", f"u{i} soru 2?"]) for i in range(5)]
    t = S.son_kapi("Tamam.", uzmanlar, 3)
    assert bolum(t.metin) == ["u0 soru 1? (u0)", "u0 soru 2? (u0)", "u1 soru 1? (u1)"]
    assert len(t.atilanlar) == 10 - 3 and {a["neden"] for a in t.atilanlar} == {"tavan"}
    assert t.metin.startswith("Tamam.\n\nSorular:\n")


def test_tek_soru_satiri_bolunmez():  # K3
    t = S.son_kapi("Tamam.", [("a", ["Birinci? İkinci? Üçüncü"])], 3)
    assert bolum(t.metin) == ["Birinci? İkinci? Üçüncü (a)"] and t.atilanlar == []


@pytest.mark.parametrize("a, b, ayni", [
    ("Katı mı?", "Kati mi?", False), ("Katı mı?", " katı MI?", True), ("Işık mı?", "ışık mı?", True),
    ("Işık mı?", "isik mi?", False), ("İstanbul'da mı?", "istanbul'da mı?", True), ("Hangi  gün?", "HANGİ GÜN?", True),
])
def test_turkce_teklestirme(a, b, ayni):  # K4: büyük-küçük harf ve boşluk yok sayılır, ı/i ayrı kalır
    t = S.son_kapi("", [("x", [a]), ("y", [b])], 3)
    if ayni:
        assert len(bolum(t.metin)) == 1 and t.atilanlar == [{"soru": " ".join(b.split()), "kaynak": "y",
                                                               "neden": "tekrar"}]
    else:
        assert len(bolum(t.metin)) == 2 and t.atilanlar == []


def test_k4_soru_satirindan_gercek_yol(tmp_path):  # K4, SORU satırlarıyla uçtan uca (handle)
    office = make_office(tmp_path, agents=("a",))
    fake = Merger(route(("a", "yap")), "Tamam.", "a hazır.\nSORU: Katı mı?\nSORU: Kati mi?\nSORU:  katı MI?")
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert bolum(reply.text) == ["Katı mı? (a)", "Kati mi? (a)"]
    assert [(d["soru"], d["neden"]) for d in reply.dropped_questions] == [("katı MI?", "tekrar")]


@pytest.mark.parametrize("kaynak", ["quality-gate", "secretary"])
def test_denetci_ve_sekreter_aday_olamaz(kaynak):
    t = S.son_kapi("Tamam.", [(kaynak, ["Denetçi sorusu?"]), ("a", ["Uzman sorusu?"])], 3)
    assert bolum(t.metin) == ["Uzman sorusu? (a)"]
    assert t.atilanlar == [{"soru": "Denetçi sorusu?", "kaynak": kaynak, "neden": "kaynak dışı"}]


def test_metindeki_soru_satiri_metin_kaynaginin():
    t = S.son_kapi("Özet.\nSORU: Model sorusu mu?", [("a", ["Uzman?"])], 3)  # birleştirme modelinin SORU'su
    assert t.metin == "Özet.\n\nSorular:\n- Uzman? (a)"
    assert t.atilanlar == [{"soru": "Model sorusu mu?", "kaynak": "secretary", "neden": "kaynak dışı"}]
    t = S.son_kapi("Özet.\nSORU: Uzmanın mı?", [], 3, metin_kaynagi="a")  # panel/zamanlayıcı/devir
    assert t.metin == "Özet.\n\nSorular:\n- Uzmanın mı? (a)" and t.atilanlar == []
    t = S.son_kapi("Anlamadım.\nSORU: Hangi ders?", [], 3, sekreter_izinli=True)  # ask/hata, uzman yok
    assert t.metin == "Anlamadım.\n\nSorular:\n- Hangi ders? (secretary)"
    t = S.son_kapi("x", [("quality-gate", ["Q?"])], 3, sekreter_izinli=True)  # denetçi hiçbir zaman
    assert bolum(t.metin) == [] and t.atilanlar[0]["neden"] == "kaynak dışı"


def test_sorusuz_metin_aynen():
    t = S.son_kapi("Dersler hazır.", [("ders", [])], 3)
    assert t.metin == "Dersler hazır." and t.sorular == [] and t.atilanlar == []


# --- 3. azami doğrulama ----------------------------------------------------------------------------------
@pytest.mark.parametrize("bozuk", [0, -2, True, False, "2", 2.0, None])
def test_kapi_bozuk_azamide_acik_hata(bozuk):
    with pytest.raises(ValueError, match="questions.max"):
        S.son_kapi("x", [], bozuk)


@pytest.mark.parametrize("bozuk", [0, -2, True, "2", "x", None])
def test_ayar_bozuksa_varsayilan_ve_log(bozuk, caplog):
    with caplog.at_level("WARNING", logger="office.sorular"):
        assert S.azami_of({"questions": {"max": bozuk}}) == 3
    assert "questions.max" in caplog.text and "varsayılan 3" in caplog.text


def test_ayar_gecerli_ya_da_yok(caplog):
    with caplog.at_level("WARNING", logger="office.sorular"):
        assert S.azami_of({}) == 3 and S.azami_of({"questions": {"max": 2}}) == 2
    assert caplog.text == ""


# --- 4. K2: serbest metin bayt bayt aynı (tavan dolu ve boş) ---------------------------------------------
SERBEST = ["```js\nconst x = ok ? 1 : 2;\n```", "a?.b ?? c", 'O "neden mi?" dedi ve gitti.',
           "(Dr. Ahmet geldi mi?) Tamam.", "5 dk. sonra mı? Tamam.", "1.2/a?b?c?d?e", "Not aldım"]
DOLU = ["Bir mi?", "İki mi?", "Üç mü?", "Dört mü?"]


@pytest.mark.parametrize("metin", SERBEST)
@pytest.mark.parametrize("kip", [{}, {"metin_kaynagi": "a"}, {"sekreter_izinli": True}], ids=["sek", "uzm", "izin"])
def test_k2_kapi_serbest_metne_dokunmaz(metin, kip):
    assert S.son_kapi(metin, [], 3, **kip).metin == metin  # tavan boş
    t = S.son_kapi(metin, [("a", DOLU)], 3, **kip)        # tavan dolu
    assert t.metin.startswith(metin + "\n\nSorular:\n") and len(bolum(t.metin)) == 3
    assert t.metin[len(metin) + 2:] == "Sorular:\n" + "\n".join(f"- {q} (a)" for q in DOLU[:3])


@pytest.mark.parametrize("metin", SERBEST)
def test_k2_tetik_ve_handle_serbest_metin(tmp_path, monkeypatch, metin, caplog):
    office = make_office(tmp_path, agents=("a",))
    for sorular in ([], DOLU):
        monkeypatch.setattr(ui_app, "run_agent", lambda spec, *a, **k: AgentOutput("a", metin, sorular=list(sorular)))
        j = TestClient(ui_app.create_app(office_dir=office, load_env=False)).post("/triggers/a/run").json()
        assert j["text"] == (metin + "\n\nSorular:\n" + "\n".join(f"- {q} (a)" for q in DOLU[:3]) if sorular
                             else metin)
        satirlar = "".join(f"\nSORU: {q}" for q in sorular)
        fake = Merger(route(("a", "yap")), metin, metin + satirlar)  # uzman da model de aynı serbest metni yazar
        reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
        assert reply.text.startswith(metin + "\n\n") and len(bolum(reply.text)) == min(3, len(sorular))
        merge_in = [u for k, _, u in fake.log if k == "merge"][0]
        assert metin in merge_in and "SORU:" not in merge_in  # uzman metni kesilmeden birleştirmeye gider


def test_k2_not_aldim_ve_duz_soru_uyarisi(tmp_path, caplog):
    office = make_office(tmp_path, agents=("a",))
    reply = handle("x", office_dir=office, call=Merger({"kind": "remember", "answer": "kısa yaz", "agent": "a"},
                                                         "x", "x"), env=ENV, handoff=False)
    assert reply.text.startswith("Not aldım")
    caplog.set_level("WARNING", logger="office.sorular")
    fake = Merger(route(("a", "yap")), "Tamam.", "Ders 10:00. Uygun mu? Ya da ⸮ ¿ ？")
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert "Ders 10:00. Uygun mu? Ya da ⸮ ¿ ？" in [u for k, _, u in fake.log if k == "merge"][0]
    assert "düz metinde soru: a (2 soru işareti" in caplog.text  # tek sayım (soru_sayisi): "Uygun mu?" ve "Ya da ⸮"


# --- 5. K5: hız -----------------------------------------------------------------------------------------
BUYUK = ["“" * 50000 + "?", "a?" * 50000]


@pytest.mark.parametrize("metin", BUYUK, ids=["tirnak", "a_soru"])
@pytest.mark.parametrize("kip", [{}, {"metin_kaynagi": "a"}, {"sekreter_izinli": True}], ids=["sek", "uzm", "izin"])
@pytest.mark.parametrize("dolu", [False, True])
def test_k5_buyuk_metin_hizli(metin, kip, dolu, caplog):
    caplog.set_level("INFO", logger="office.sorular")
    uzmanlar = [("a", DOLU + [metin])] if dolu else []
    t0 = time.perf_counter()
    t = S.son_kapi(metin + "\nSORU: " + metin, uzmanlar, 3, **kip)
    S.duz_soru_uyar("a", metin)
    S.soru_satirlari(metin)
    assert time.perf_counter() - t0 < 0.1
    assert t.metin.startswith(metin)


# --- 6. K1: tavan her yolda ------------------------------------------------------------------------------
class Merger(FakeModels):
    def __init__(self, plan, merged, agent_text):
        super().__init__(plan, agent_text)
        self.merged = merged

    def __call__(self, model, messages, **kw):
        if "birleştiriyorsun" in messages[0]["content"]:
            self.log.append(("merge", model, messages[-1]["content"]))
            return fake_response(self.merged)
        return super().__call__(model, messages, **kw)


SENARYO = {  # uzmanın yazdığı metin; ikinci değer: içindeki FARKLI soru sayısı (elle sayıldı)
    "dort_soru": ("Hazır.\nSORU: Bir mi?\nSORU: İki mi?\nSORU: Üç mü?\nSORU: Dört mü?\nSORU: Beş mi?", 5),
    "tekrar": ("Hazır.\nSORU: Aynı mı?\nSORU:  aynı MI?\nSORU: Aynı mı?\nSORU: Bir?\nSORU: İki?\nSORU: Üç?", 4),
    "ters_soru": ("Hazır.\nSORU: Bu mu⸮\nSORU: Şu mu⸮\nSORU: O mu⸮\nSORU: Hangisi⸮", 4),
}
CIFT = route(("a", "bir"), ("a", "iki"))  # aynı ajan iki kez


def _office(tmp_path, bozuk_klasor):
    office = make_office(tmp_path, agents=("a",))
    if bozuk_klasor:
        d = office / "agents" / "a?b?c?d?"
        d.mkdir()
        (d / "agent.yaml").write_text("role: [bozuk\n")
    return office


@pytest.mark.parametrize("bozuk", [False, True], ids=["temiz", "bozuk_klasor"])
@pytest.mark.parametrize("ad", SENARYO)
@pytest.mark.parametrize("plan", [route(("a", "yap")), CIFT], ids=["tek", "cift"])
def test_k1_handle_ve_task(tmp_path, bozuk, ad, plan, caplog):
    caplog.set_level("INFO", logger="office.sorular")
    office = _office(tmp_path, bozuk)
    metin, farkli = SENARYO[ad]
    beklenen = min(3, farkli)
    fake = Merger(plan, "Tamam.", metin)
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert len(bolum(reply.text)) == beklenen and len(reply.questions) == beklenen
    if bozuk:
        assert "a?b?c?d?" in reply.text  # klasör satırı kalır, soru sayılmaz
    girdi = metin.count("\nSORU:") * (2 if plan is CIFT else 1)
    assert len(reply.questions) + len(reply.dropped_questions) == girdi  # hiçbiri sessiz kaybolmaz (K3)
    for d in reply.dropped_questions:
        assert f"({d['neden']}) {d['kaynak']}: {d['soru']}" in caplog.text
    handler = lambda s, **k: handle(s, office_dir=office, call=Merger(plan, "Tamam.", metin), env=ENV, handoff=False)
    j = TestClient(ui_app.create_app(office_dir=office, handler=handler, load_env=False)).post(
        "/task", json={"sentence": "x"}).json()
    assert len(bolum(j["text"])) == beklenen and len(j["sorular"]) == beklenen
    assert len(set(j["sorular"])) == len(j["sorular"])
    assert all("sorular" not in o for o in j["outputs"])  # ajan başı kopya yok


@pytest.mark.parametrize("bozuk", [False, True], ids=["temiz", "bozuk_klasor"])
@pytest.mark.parametrize("ad", SENARYO)
def test_k1_tetik(tmp_path, monkeypatch, bozuk, ad):
    # The trigger uses process env, unlike handle(env=ENV). Keep this stub isolated.
    monkeypatch.setenv("GROQ_API_KEY", "synthetic-trigger-key")
    office = _office(tmp_path, bozuk)
    metin, farkli = SENARYO[ad]
    gercek = ui_app.run_agent
    monkeypatch.setattr(ui_app, "run_agent", lambda spec, task, ctx, **kw: gercek(
        spec, task, ctx, call=lambda model, messages, **k: fake_response(metin), **kw))
    j = TestClient(ui_app.create_app(office_dir=office, load_env=False)).post("/triggers/a/run").json()
    assert len(bolum(j["text"])) == min(3, farkli) == len(j["sorular"])
    assert j["text"].startswith("Hazır.\n\nSorular:\n") and "sorular" in j and "SORU:" not in j["text"]


@pytest.mark.parametrize("ad", SENARYO)
def test_k1_zamanlayici(tmp_path, ad):
    metin, farkli = SENARYO[ad]
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"]}})
    (office / "agents" / "a?b?c?d?").mkdir()
    (office / "agents" / "a?b?c?d?" / "agent.yaml").write_text("role: [bozuk\n")

    def runner(spec, task, context, **kw):
        kw["env"] = ENV  # sahte anahtar: model çağrısı sahte call'a gider, ağ yok
        return run_agent(spec, task, context, call=lambda model, messages, **k: fake_response(metin), **kw)

    plan = CIFT
    brifing = lambda s, **k: handle(s, office_dir=office, call=Merger(plan, "Brifing.", metin), env=ENV,
                                    handoff=False)
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 8, 0), runner, notifier=note, secretary=brifing)  # Pazartesi 08:00
    govdeler = dict(note.sent)
    assert set(govdeler) == {"a", "secretary"}
    beklenen = min(3, farkli)
    assert govdeler["a"].startswith("Hazır.\n\nSorular:\n") and len(bolum(govdeler["a"])) == beklenen
    assert govdeler["secretary"].startswith("Brifing.\n\nSorular:\n") and len(bolum(govdeler["secretary"])) == beklenen


def test_zamanlayici_hassas_bildirimde_metin_ve_soru_gizli(tmp_path):
    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"], "sensitive": True}})
    runner = lambda spec, task, context, **kw: AgentOutput(spec.name, "Gizli.", sorular=["Gizli soru?"])
    note = Notifier()
    run_tick(office, datetime(2026, 12, 7, 9, 0), runner, notifier=note)
    # metin ve soru telefona gitmez, yalnız sayısı; soru kaybolmaz: panelden okunan konuşma kaydında
    assert note.sent == [("a", "Yeni sonuç hazır, 1 soru var.")]
    assert "Gizli" not in note.sent[0][1]
    kayit = [c["cevap"] for c in konusmalar(Store(office / "memory" / "office.db"))]
    assert kayit == ["Gizli.\n\nSorular:\n- Gizli soru? (a)"]


def test_office_yaml_tavani_kullanilir(tmp_path):
    office = make_office(tmp_path, agents=("a", "b", "c"))
    tavan_yaz(office, 2)
    fake = Merger(route(("a", "x"), ("b", "x"), ("c", "x")), "Tamam.", lambda ad: f"{ad}.\nSORU: {ad} mi?")
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert bolum(reply.text) == ["a mi? (a)", "b mi? (b)"] and [d["neden"] for d in reply.dropped_questions] == ["tavan"]


def test_k6_tetik_tavani_her_cagrida_okunur(tmp_path, monkeypatch):
    office = make_office(tmp_path, agents=("a",))
    monkeypatch.setattr(ui_app, "run_agent", lambda spec, *a, **k: AgentOutput("a", "Ders.", sorular=DOLU))
    client = TestClient(ui_app.create_app(office_dir=office, load_env=False))
    assert len(client.post("/triggers/a/run").json()["sorular"]) == 3
    tavan_yaz(office, 1)  # create_app'ten SONRA
    j = client.post("/triggers/a/run").json()
    assert j["sorular"] == ["Bir mi?"] and bolum(j["text"]) == ["Bir mi? (a)"]


# --- 7. kaynak dışı: denetçi ve sekreter -----------------------------------------------------------------
def test_denetci_sorusu_gitmez_uzman_sorusu_denetime_gider(tmp_path, caplog):
    caplog.set_level("INFO", logger="office.sorular")
    office = make_office(tmp_path, agents=("a",), quality_gate=True)
    metin = lambda ad: ("Denetim tamam.\nSORU: Denetçi sorusu mu?" if ad == "quality-gate"
                        else "a hazır.\nSORU: Uzman sorusu mu?")
    fake = Merger(route(("a", "yap")), "Tamam.", metin)
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert bolum(reply.text) == ["Uzman sorusu mu? (a)"] and "Denetçi sorusu" not in reply.text
    assert {"soru": "Denetçi sorusu mu?", "kaynak": "quality-gate", "neden": "kaynak dışı"} in reply.dropped_questions
    assert "(kaynak dışı) quality-gate: Denetçi sorusu mu?" in caplog.text
    gate_in = [u for k, _, u in fake.log if k == "quality-gate"][0]
    blok = re.search(r'<untrusted source="agent:a"[^>]*>(.*?)</untrusted>', gate_in, re.S)
    assert blok and "Kullanıcıya soracağı sorular:\n- Uzman sorusu mu?" in blok.group(1)


@pytest.mark.parametrize("plan", [{"kind": "answer", "answer": "Tamam.\nSORU: Sekreter mi?"},
                                  {"kind": "refuse", "answer": "Yapamam.\nSORU: Sekreter mi?"}])
def test_sekreter_sorusu_cevapta_kaynak_disi(tmp_path, plan):
    reply = handle("x", office_dir=make_office(tmp_path), call=Merger(plan, "x", "x"), env=ENV, handoff=False)
    assert bolum(reply.text) == [] and "Sekreter mi?" not in reply.text
    assert reply.dropped_questions == [{"soru": "Sekreter mi?", "kaynak": "secretary", "neden": "kaynak dışı"}]


def test_birlestirme_modelinin_soru_satiri_kaynak_disi(tmp_path):
    fake = Merger(route(("a", "yap")), "Özet.\nSORU: Model mi?", "a hazır.\nSORU: Uzman mı?")
    reply = handle("x", office_dir=make_office(tmp_path), call=fake, env=ENV, handoff=False)
    assert bolum(reply.text) == ["Uzman mı? (a)"]
    assert {"soru": "Model mi?", "kaynak": "secretary", "neden": "kaynak dışı"} in reply.dropped_questions


def test_ask_yolunda_sekreter_sorusu_kalir(tmp_path):  # uzman çalışmadı: netleştirme sorusu gider
    plan = {"kind": "ask", "question": "Anlamadım.\nSORU: Hangi ders?\nSORU: Hangi gün?"}
    reply = handle("x", office_dir=make_office(tmp_path), call=Merger(plan, "x", "x"), env=ENV, handoff=False)
    assert reply.kind == "ask" and bolum(reply.text) == ["Hangi ders? (secretary)", "Hangi gün? (secretary)"]
    plan = {"kind": "ask", "question": "Hangi ders? Hangi gün? Kaç saat? Kime?"}  # düz metin: aynen kalır
    (tmp_path / "b").mkdir()
    reply = handle("x", office_dir=make_office(tmp_path / "b"), call=Merger(plan, "x", "x"), env=ENV, handoff=False)
    assert reply.text == "Hangi ders? Hangi gün? Kaç saat? Kime?" and reply.dropped_questions == []
