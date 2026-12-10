"""Yapıldı iddiası denetimi, ekleme güvencesi, 'tamam' turunda onay satırı, gönderme cümlelerinde bağlam,
konu değişiminden sonraki geçmiş ve sade 'model yok' metni. Sahte model, ağ yok."""
import json
from pathlib import Path
import re

import pytest

from office import models
from office.secretary import handle
from office.store import Store
from tests.conftest import fake_response
from tests.test_secretary import ENV, FakeModels, make_office, route

QUIZ = (("matematik quizim ne zaman", "Matematik quizin 12 Aralık Cuma 10:00'da."),)
TUREV = (("matematikten türev konusunu anlat",
          "Türev: limit ile tanımlanan anlık değişim oranı; f'(x)=lim (f(x+h)-f(x))/h."),)
CLAIM = re.compile(r"eklendi|ekledim|kaydettim|kaydedildi|gönderdim|gönderildi|hatırlattım")
PLANNER = "Takvime eklenecek.\nACTION: calendar_write"


def _say(root, sentence, call, context=()):
    return handle(sentence, office_dir=root, call=call, env=ENV, handoff=False, from_user=True,
                  chat_context=context)


def _pending(root):
    return [r for r in Store(root / "memory/office.db").approvals(None) if r["status"] == "pending"]


def answer(text):
    return {"kind": "answer", "answer": text}


# --- 1. yalan engeli ---

def test_eylemsiz_turda_kaydettim_iddiasi_cikarilir_durust_not_yazilir(tmp_path):
    # bekçi yalnız bu turdaki ekleme/kaydetme isteğinde çalışır (kontrol turu 2)
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "quiz notunu kaydet", FakeModels(answer("Quizin cuma. Notlarına kaydettim.")))
    assert not CLAIM.search(reply.text), reply.text
    assert "Quizin cuma." in reply.text and "Notlarına" in reply.text
    assert "henüz" in reply.text.lower() and "'kaydet'" in reply.text, reply.text
    assert reply.pending_approvals == [] and _pending(root) == []


def test_gonderdim_iddiasi_de_cikarilir(tmp_path):
    root = make_office(tmp_path, agents=("inbox",))
    reply = _say(root, "bu maili hocama gönder", FakeModels(answer("Maili hocana gönderdim.")))
    assert not CLAIM.search(reply.text), reply.text
    assert "göndermedim" in reply.text, reply.text


def test_birlestirme_iddiasi_bekleyen_onay_varken_onay_bekliyora_cevrilir(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    fake = FakeModels(route(("planner", "fizik quizi için takvim")), agent_text=PLANNER)
    inner = fake.__call__

    def call(model, messages, **kw):
        if "birleştiriyorsun" in messages[0]["content"]:
            return fake_response("Yarın fizik quizi takvime eklendi.")
        return inner(model, messages, **kw)

    reply = _say(root, "yarına fizik quizi ekle", call)
    assert reply.pending_approvals
    assert not CLAIM.search(reply.text), reply.text
    assert "onayını bekliyor" in reply.text and "Onayını bekliyor (panelde" in reply.text, reply.text


def test_gercek_cevapta_iddia_yoksa_metne_dokunulmaz(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "quizim ne zaman", FakeModels(answer("Quizin cuma 10:00'da.\n- Salon: B201")))
    assert reply.text == "Quizin cuma 10:00'da.\n- Salon: B201"


# --- 2. ekleme güvencesi ---

def test_plan_answer_donse_de_tarihli_ekleme_onaya_duser(tmp_path):
    # kontrol turu 2: onay yalnız dolu taslakla açılır, bu yüzden cümlede saat de var (saatsiz hal ayrı testte)
    root = make_office(tmp_path, agents=("planner",))
    fake = FakeModels(answer("Tamam, yarına fizik quizini takvime ekledim."))
    reply = _say(root, "yarın 10'da fizik quizi ekle", fake)
    rows = _pending(root)
    assert [r["action"] for r in rows] == ["calendar_write"], rows
    assert reply.pending_approvals == [rows[0]["id"]]
    assert not CLAIM.search(reply.text), reply.text
    assert "Onayını bekliyor (panelde" in reply.text
    assert all(r["status"] != "approved" for r in Store(root / "memory/office.db").approvals(None))


# --- 3. "tamam" turu ---

def test_tamam_turunda_bekleyen_onay_satiri_gosterilir_ama_onaylanmaz(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    first = FakeModels(route(("planner", "fizik quizi için takvim")), agent_text=PLANNER)
    r1 = _say(root, "yarına fizik quizi ekle", first)
    assert r1.pending_approvals
    before = {r["id"]: r["status"] for r in Store(root / "memory/office.db").approvals(None)}
    r2 = _say(root, "tamam", FakeModels(answer("Tamam, takvime eklendi.")),
              context=(("yarına fizik quizi ekle", r1.text),))
    assert not CLAIM.search(r2.text), r2.text
    assert "Onayını bekliyor (panelde" in r2.text and f"#{r1.pending_approvals[0]}" in r2.text, r2.text
    after = {r["id"]: r["status"] for r in Store(root / "memory/office.db").approvals(None)}
    assert after == before


def test_tamam_disindaki_turda_eski_onay_satiri_eklenmez(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    _say(root, "yarına fizik quizi ekle", FakeModels(route(("planner", "takvim")), agent_text=PLANNER))
    r2 = _say(root, "quizim ne zaman", FakeModels(answer("Cuma.")))
    assert "Onayını bekliyor" not in r2.text


# --- 4. önceki tura gönderme ---

@pytest.mark.parametrize("sentence,ctx", [
    ("bunu yarına ekle", QUIZ), ("bunu cumaya hatırlat", QUIZ),
    ("türevi daha basit açıkla", TUREV), ("bu türev sorusunu adım adım çöz", TUREV),
])
def test_gonderme_cumlesinde_onceki_tur_plana_gider(tmp_path, sentence, ctx):
    root = make_office(tmp_path, agents=("planner", "course-librarian"))
    fake = FakeModels(route(("planner", "takvim kaydı")), agent_text=PLANNER)
    _say(root, sentence, fake, ctx)
    plans = [u for k, _, u in fake.log if k == "plan"]
    assert any(ctx[0][1][:15] in u for u in plans), plans


@pytest.mark.parametrize("sentence", ["29 aralığa final kaydet", "ödevimi göster"])
def test_gondermesiz_cumlede_kesme_korunur(tmp_path, sentence):
    root = make_office(tmp_path, agents=("planner", "course-librarian"))
    fake = FakeModels(route(("planner", "takvim kaydı")), agent_text=PLANNER)
    _say(root, sentence, fake, QUIZ)
    plans = [u for k, _, u in fake.log if k == "plan"]
    assert not any(QUIZ[0][1][:15] in u for u in plans), plans


def test_maile_gonderme_yapan_akademik_istek_yine_kesilir(tmp_path):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    mail = (("en son gelen maillerimi özetle", "Son 3 mail: fatura (Turkcell), staj, kulüp."),)
    fake = FakeModels(route(("course-librarian", "türev")))
    _say(root, "şu türev sorusunu çöz", fake, mail)
    assert not any("Turkcell" in u for k, _, u in fake.log if k == "plan")


# --- 5. konu değişiminden sonra eski konu geri gelmez ---

def test_konu_degisiminden_sonraki_devamda_eski_konu_yok(tmp_path):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    history = (("en son gelen maillerimi özetle", "Son 3 mail: fatura (Turkcell), staj, kulüp."),
               ("türev çöz x^2", "x^2 nin türevi 2x dir."))
    fake = FakeModels(answer("- 2x\n- kuvvet kuralı"))
    _say(root, "bunu üç maddeye indir", fake, history)
    plans = [u for k, _, u in fake.log if k == "plan"]
    assert plans and all("Turkcell" not in u and "maillerimi" not in u for u in plans), plans
    assert any("2x" in u for u in plans), plans


# --- 6. sade "model yok" metni ---

def test_model_yok_metni_sade_turkce_teknik_ayrinti_yok(tmp_path):
    root = make_office(tmp_path)

    def dead(model, messages, **kw):
        raise ConnectionError("kapalı")

    reply = handle("teslime ne kaldı", office_dir=root, call=dead, env={})
    NO_MODEL_USER_TEXT = getattr(models, "NO_MODEL_USER_TEXT", None)
    assert NO_MODEL_USER_TEXT == ("Şu an hiçbir yapay zekâ modeline ulaşamadım. İnternet bağlantısını ya da "
                                  "model ayarlarını kontrol edip tekrar dene.")
    assert reply.text.startswith(NO_MODEL_USER_TEXT), reply.text
    assert "anahtar yok" not in reply.text and "groq/" not in reply.text and "Hiçbir modele" not in reply.text


# ============ kontrol turu 2 ============
from datetime import date  # noqa: E402

from office.executors import execute  # noqa: E402


@pytest.fixture
def bugun(monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))


def _rows(root):
    return Store(root / "memory/office.db").approvals(None)


# --- K1. sekreterin açtığı onay dolu taslaktır; takvim cümlesi değilse onay yok ---

def test_answer_donen_saatli_ekleme_dolu_taslakla_onaya_duser_ve_onayda_yazilir(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "cuma 15:00 doktor randevusu ekle",
                 FakeModels(answer("Doktor randevusu cuma 15:00 için takvime eklendi.")))
    rows = _pending(root)
    assert len(rows) == 1 and rows[0]["action"] == "calendar_write", rows
    p = rows[0]["payload"]
    assert p["start"] == "2026-12-11T15:00:00" and "doktor randevusu" in p["summary"].lower(), p
    assert reply.pending_approvals == [rows[0]["id"]]
    ics = tmp_path / "kopya.ics"
    ics.write_text((Path(__file__).resolve().parents[1] / "examples/calendar/ornek.ics").read_text())
    sonuc = execute({**rows[0], "status": "approved"}, root, env={"CALENDAR_ICS": str(ics)})
    assert sonuc.startswith("takvime eklendi"), sonuc
    assert "doktor randevusu" in ics.read_text().lower()


def test_saatsiz_ekleme_bos_onay_acmaz_saati_sorar(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "yarına fizik quizi ekle", FakeModels(answer("Tamam, yarına fizik quizini takvime ekledim.")))
    assert _rows(root) == [] and reply.pending_approvals == []
    assert not CLAIM.search(reply.text), reply.text
    assert "fizik quizi" in reply.text.lower() and "saat kaçta" in reply.text, reply.text


@pytest.mark.parametrize("sentence,txt", [
    ("cuma günkü listeye süt ekle", "Listeye süt eklenecek."),
    ("yarın sunuma bir slayt daha ekle", "Hangi slaytı ekleyeyim?"),
])
def test_takvim_disi_ekleme_onay_acmaz(tmp_path, bugun, sentence, txt):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, sentence, FakeModels(answer(txt)))
    assert _rows(root) == [] and reply.pending_approvals == [] and txt in reply.text, reply.text


# --- K2. bekçi yalnız bu turdaki ekleme isteğinde; doğru bilgi silinmez, içerik korunur ---

@pytest.mark.parametrize("sentence,txt", [
    ("quiz takvimde var mı", "Evet, fizik quizi 11 Aralık'ta takvime eklendi."),
    ("takvimimde bu hafta ne var", "Cuma: Doktor randevusu (takvime eklenmiş). Salı: Fizik quizi."),
    ("maillerimi özetle", "Hastane: randevunuz oluşturuldu, 12 Aralık 10:00. Takvim daveti gönderildi."),
])
def test_soru_ve_ozet_metni_silinmez(tmp_path, sentence, txt):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, sentence, FakeModels(answer(txt)))
    assert reply.text == txt


def test_bekci_yalniz_iddiayi_degistirir_icerigi_korur(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "cuma 15:00 doktor randevusu ekle",
                 FakeModels(answer("Doktor randevusu cuma 15:00 için takvime eklendi. Yanına kimliğini al.")))
    assert not CLAIM.search(reply.text), reply.text
    assert "Doktor randevusu cuma 15:00" in reply.text and "Yanına kimliğini al." in reply.text, reply.text
    assert "onayını bekliyor" in reply.text


# --- K3. çift onay yok (sekreter + planner ortak kural, "tamam" dahil) ---

def test_ayni_istek_ikinci_kez_onay_acmaz(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    fake = FakeModels(answer("Tamam."))
    r1 = _say(root, "cuma 15:00 doktor randevusu ekle", fake)
    r2 = _say(root, "cuma 15:00 doktor randevusu ekle", fake)
    assert len(_rows(root)) == 1 and r1.pending_approvals == r2.pending_approvals, _rows(root)


def test_planner_ile_sekreter_ayni_taslagi_iki_kez_acmaz(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    _say(root, "cuma 15:00 doktor randevusu ekle", FakeModels(answer("Tamam.")))
    p = _pending(root)[0]["payload"]
    tools = root / "agents" / "planner" / "tools.py"
    tools.write_text(tools.read_text() + f"\n\ndef actions(model_text, sources, context):\n"
                     f"    return [{{'action': 'calendar_write', 'payload': {p!r}}}]\n")
    r2 = _say(root, "tamam", FakeModels(route(("planner", "Önceki takvim kaydını takvime ekle."))),
              context=(("cuma 15:00 doktor randevusu ekle", "taslak"),))
    assert len(_pending(root)) == 1, _rows(root)
    assert r2.pending_approvals == [_pending(root)[0]["id"]]


# --- K4. "türev nedir" maillerden sonra konu değişimidir ---

@pytest.mark.parametrize("sentence", ["türev nedir", "integral ne demek", "türev nasıl alınır"])
def test_soru_bicimli_akademik_istek_mail_izini_tasimaz(tmp_path, sentence):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    mail = (("en son gelen maillerimi özetle", "Son 3 mail: fatura (Turkcell), staj, kulüp."),)
    fake = FakeModels(answer("Türev anlık değişim oranıdır."))
    _say(root, sentence, fake, mail)
    assert not any("Turkcell" in u for k, _, u in fake.log if k == "plan")


def test_bunu_ile_baslayan_akademik_cumle_onceki_turu_gorur(tmp_path):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    mail = (("en son gelen maillerimi özetle", "Son 3 mail: fatura (Turkcell), staj, kulüp."),)
    fake = FakeModels(answer("Tamam."))
    _say(root, "bunu türev konusu gibi açıkla", fake, mail)
    assert any("Turkcell" in u for k, _, u in fake.log if k == "plan")


# --- K5. model yokken "tamam" da bekleyen onayı gösterir ---

def test_model_yokken_tamam_bekleyen_onayi_gosterir(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    r1 = _say(root, "cuma 15:00 doktor randevusu ekle", FakeModels(answer("Tamam.")))
    assert r1.pending_approvals

    def dead(model, messages, **kw):
        raise ConnectionError("kapalı")

    r2 = handle("tamam", office_dir=root, call=dead, env={}, handoff=False, from_user=True,
                chat_context=(("cuma 15:00 doktor randevusu ekle", r1.text),))
    assert "Onayını bekliyor (panelde" in r2.text and f"#{r1.pending_approvals[0]}" in r2.text, r2.text
    assert all(r["status"] == "pending" for r in _rows(root))


# ============ kontrol turu 2, Gemini bulguları A-D ============

@pytest.mark.parametrize("sentence,txt", [
    ("Hocaya ödevi bitirdiğimi ve dosyayı ekte gönderdiğimi yazan kısa bir mail taslağı hazırla, gönderme.",
     "Sayın Hocam, ödevimi tamamladım ve ekte gönderdim. Saygılarımla."),
    ("bu hafta için çalışma planı hazırla", "Pazartesiye matematik koydum, salıya fizik."),
    ("bana bir çalışma önerisi yap ve kaydet", "Önerim: her gün 1 saat türev. Bunu notlarına kaydettim gibi düşün."),
])
def test_A_taslak_plan_oneri_metnine_bekci_dokunmaz(tmp_path, sentence, txt):
    root = make_office(tmp_path, agents=("planner", "inbox"))
    reply = _say(root, sentence, FakeModels(answer(txt)))
    assert reply.text == txt


def test_B_takvim_okuma_cevabi_silinmez(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    txt = "Yarınki dişçi randevusu takvime 3 Aralık'ta eklendi."
    reply = _say(root, "yarınki dişçi randevusu takvime ne zaman eklendi?", FakeModels(answer(txt)))
    assert reply.text == txt and _rows(root) == []


SUNUM = (("yarınki sunum metnini yaz", "Sunum metni: Giriş, yöntem, bulgular (SUNUMIZI)."),)


def test_C_takvim_disi_ekle_onay_acmaz_baglami_kesmez(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    fake = FakeModels(answer("Sonuç paragrafı: Bulgular yöntemi destekliyor."))
    reply = _say(root, "Yarınki sunum metnine kısa bir sonuç paragrafı ekle", fake, SUNUM)
    assert _rows(root) == [] and reply.pending_approvals == []
    assert any("SUNUMIZI" in u for k, _, u in fake.log if k == "plan")


def test_C_hatirlat_saatsiz_bos_onay_acmaz(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "Bana yarınki sınav konularını hatırlat", FakeModels(answer("Konular: türev, limit.")))
    assert _rows(root) == [] and reply.pending_approvals == [] and "Konular: türev, limit." in reply.text


def test_D_ekler_misin_dolu_taslakla_onaya_duser(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "Yarın saat 15'e dişçi randevusu ekler misin?",
                 FakeModels(answer("Dişçi randevusu yarın 15:00 için takvime eklendi.")))
    rows = _pending(root)
    assert len(rows) == 1 and rows[0]["payload"]["start"] == "2026-12-11T15:00:00", rows
    assert reply.pending_approvals == [rows[0]["id"]] and not CLAIM.search(reply.text), reply.text


def test_takvim_ayristiricisi_bozuksa_sohbet_cokmez_bos_onay_acmaz(tmp_path, monkeypatch):
    # tam takımdaki sıra bağımlı kırığın kaynağı: calendar_chat başka işte değişirken her kullanıcı turu çöküyordu
    from office import calendar_chat

    def bozuk(self, sentence):
        raise ValueError("yarım dosya")

    monkeypatch.setattr(calendar_chat.CalendarChat, "_parse", bozuk)
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "cuma 15:00 doktor randevusu ekle", FakeModels(answer("Tamam.")))
    assert reply.text.startswith("Tamam.") and _rows(root) == []


def test_takvime_koy_saatsizse_bos_isaret_onayi_acik_kalmaz(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "12 aralıkta fizik quizi var takvime koy", FakeModels(answer("Takvime koydum.")))
    assert _pending(root) == [] and reply.pending_approvals == [], _rows(root)
    assert "saat kaçta" in reply.text and not re.search(r"koydum|onayını bekliyor", reply.text), reply.text


# ============ kontrol turu 3 ============

@pytest.mark.parametrize("sentence", ["doktor randevusunu takvime ekledin mi", "sınav takvime eklendi mi",
                                      "Takvime eklemeden önce yarınki programıma bak."])
def test_T3_takvim_sorusu_bos_onay_acmaz(tmp_path, bugun, sentence):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, sentence, FakeModels(answer("Takvimine baktım.")))
    assert reply.pending_approvals == [] and not [r for r in _rows(root) if r["action"] == "calendar_write"
                                                    and r["status"] == "pending"], _rows(root)


@pytest.mark.xfail(strict=True, reason="bilinen eksik: ajan yolunda kural 10 testi kırıyor (echo fikstürü eksik "
                   "takvim taslağı üretiyor); fikstüre dokunma izni yok")
def test_T3_ajandan_gelen_eksik_takvim_onayi_da_acik_kalmaz(tmp_path, bugun):
    root = make_office(tmp_path, agents=("planner",))
    tools = root / "agents" / "planner" / "tools.py"
    tools.write_text(tools.read_text() + "\n\ndef actions(model_text, sources, context):\n"
                     "    return [{'action': 'calendar_write', 'payload': {'istek': 'x'}}]\n")
    reply = _say(root, "programımı düzenle", FakeModels(route(("planner", "programı düzenle"))))
    assert reply.pending_approvals == [] and _pending(root) == [], _rows(root)


@pytest.mark.parametrize("sentence", ["olasılık nedir", "limit ne demek ya", "fotosentez nasıl oluyor",
                                      "determinant nasıl hesaplanır", "rönesans neden önemli anlatır mısın"])
def test_T3_soru_bicimi_geri_gondermesizse_mail_izini_kesir(tmp_path, sentence):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    mail = (("en son gelen maillerimi özetle", "Son 3 mail: fatura (Turkcell), staj, kulüp."),)
    fake = FakeModels(answer("Cevap."))
    _say(root, sentence, fake, mail)
    assert not any("Turkcell" in u for k, _, u in fake.log if k == "plan")


@pytest.mark.parametrize("sentence", ["bunu açıkla", "bunu daha kısa anlat", "yukarıdaki maili nasıl cevaplarım",
                                      "az önceki staj nedir", "o mail ne demek"])
def test_T3_geri_gonderen_soru_baglami_tasir(tmp_path, sentence):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    mail = (("en son gelen maillerimi özetle", "Son 3 mail: fatura (Turkcell), staj, kulüp."),)
    fake = FakeModels(answer("Cevap."))
    _say(root, sentence, fake, mail)
    assert any("Turkcell" in u for k, _, u in fake.log if k == "plan")


def test_T3_ayni_gonderme_istegi_ikinci_onay_acmaz(tmp_path):
    root = make_office(tmp_path, agents=("inbox",))
    r1 = _say(root, "Hocaya mazeret maili gönder.", FakeModels(answer("Taslak hazır.")))
    r2 = _say(root, "Hocaya mazeret maili gönder.", FakeModels(answer("Taslak hazır.")))
    send = [r for r in _rows(root) if r["action"] == "send" and r["status"] == "pending"]
    assert len(send) == 1 and r1.pending_approvals == r2.pending_approvals, _rows(root)


@pytest.mark.parametrize("sentence", ["olur, ekle", "evet onaylıyorum", "tamam teşekkürler"])
def test_T3_onay_sozu_bicimleri_bekleyeni_gosterir_onaylamaz(tmp_path, bugun, sentence):
    root = make_office(tmp_path, agents=("planner",))
    r1 = _say(root, "cuma 15:00 doktor randevusu ekle", FakeModels(answer("Tamam.")))
    r2 = _say(root, sentence, FakeModels(answer("Tamam.")), context=(("cuma 15:00 doktor randevusu ekle", r1.text),))
    assert f"#{r1.pending_approvals[0]}" in r2.text, r2.text
    assert all(r["status"] == "pending" for r in _rows(root))
