"""Tarayıcı kabulü 20:00 kırıkları: harfsiz/fiilsiz takvim cümleleri, 'onu yarına al', iç talimat sızıntısı,
iç rol adları. Sahte model, ağ yok."""
from datetime import date, time

import pytest

from office import calendar_chat
from office.calendar_chat import CalendarChat
from office.secretary import handle
from office.store import Store
from tests.conftest import fake_response
from tests.test_secretary import ENV, FakeModels, make_office, route

LEAK = ("yetkim yok", "Kısa ve tamamlanmış", "kısa ve tamamlanmış", "Kalite denetçisi", "quality-gate")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))  # Perşembe
    monkeypatch.setattr(calendar_chat, "_now_time", lambda: time(9, 0), raising=False)


def _say(root, sentence, call, context=()):
    return handle(sentence, office_dir=root, call=call, env=ENV, handoff=False, from_user=True,
                  chat_context=context)


def _visible(text):
    return text.split("\n\nİç notlar:")[0].split("\n\nKim ne yaptı:")[0]


def _card_or_one_question(reply):
    assert reply is not None
    for bad in LEAK:
        assert bad not in reply.text, reply.text
    if reply.pending_approvals:
        return "card"
    assert reply.kind == "ask" and reply.text.count("?") == 1, reply.text
    return "ask"


def _answer(text):
    return {"kind": "answer", "answer": text}


NO_PERMISSION = FakeModels(_answer("Bunu yapamam: Takvime yazma yetkim yok."))


# --- 1) takvim kartı yalnız "mat quizimi" kalıbında açılıyordu ---

def test_harfsiz_ay_adi_yerel_takvimde(tmp_path):
    cal = CalendarChat(Store(tmp_path / "o.db"))
    reply = cal.respond("k", "o maildeki quiz tarihini 14 ocaga ekle")
    assert _card_or_one_question(reply) == "ask"
    assert "14.01.2027" in reply.text and "quiz" in reply.text and "maildeki" not in reply.text, reply.text


@pytest.mark.parametrize("answer, when", [("cuma 15:00", "11.12.2026 15:00"),
                                          ("yarın sabah 10a", "11.12.2026 10:00"),
                                          ("bugün akşam 8e", "10.12.2026 20:00")])
def test_saat_sorusuna_tarihli_cevap_kart_acar(tmp_path, answer, when):
    cal = CalendarChat(Store(tmp_path / "o.db"))
    assert cal.respond("k", "pazartesi mat quizimi ekle").kind == "ask"
    reply = cal.respond("k", answer)
    assert _card_or_one_question(reply) == "card" and when in reply.text, reply.text


@pytest.mark.parametrize("sentence, context, when", [
    ("bugun aksam 8e odev teslimi yaz tarih icin", (), "10.12.2026 20:00"),
    ("bunu da cuma 15:00 calisma planina koy unutmim", (("yarın fizik quizimi ekle", "saat kaçta?"),),
     "11.12.2026 15:00"),
    ("bunu da yarin sabah 10a hatirlatma olarak ekle", (("cuma kimya sınavımı ekle", "saat kaçta?"),),
     "11.12.2026 10:00"),
    ("cuma 15:00", (("yarın mat quizimi ekle", "“mat quizi” için 11.12.2026 saat kaçta?"),), "11.12.2026 15:00"),
    ("yarın sabah 10a", (("cuma kimya sınavımı ekle", "saat kaçta?"),), "11.12.2026 10:00"),
])
def test_sekreter_yerel_takvim_yolu_kart_acar(tmp_path, sentence, context, when):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, sentence, NO_PERMISSION, context)
    assert _card_or_one_question(reply) == "card", reply.text
    assert when in reply.text, reply.text
    assert not [k for k, *_ in NO_PERMISSION.log if k == "planner"]


def test_sekreter_basliksiz_geri_gonderme_tek_soru(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "bunu da yarin sabah 10a hatirlatma olarak ekle", NO_PERMISSION)
    assert _card_or_one_question(reply) == "ask"


def test_takvim_disi_cumle_yerel_yola_girmez(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    fake = FakeModels(_answer("Tamam, işte şiir."))
    reply = _say(root, "yarın için bir şiir yaz", fake)
    assert reply.pending_approvals == [] and "şiir" in reply.text


# --- 2) "onu yarına al": önceki taslak yarına taşınır ya da hangi kayıt sorulur ---

def test_onu_yarina_al_onceki_taslagi_tasir(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    cal = CalendarChat(Store(root / "memory/office.db"))
    first = cal.respond("k", "14 ocakta 10:00'da mat quizimi ekle")
    assert first.pending_approvals
    reply = _say(root, "ya onu yarına al yanlis okumusum", FakeModels(_answer("Quiz tarihi 14 Ocak değil, 14 Aralık'ta.")),
                 (("14 ocakta 10:00'da mat quizimi ekle", first.text),))
    assert _card_or_one_question(reply) == "card", reply.text
    assert "11.12.2026 10:00" in reply.text and "mat quizi" in reply.text, reply.text


def test_onu_yarina_al_taslak_yoksa_sorar(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "ya onu yarına al yanlis okumusum", FakeModels(_answer("Quiz tarihi 14 Ocak değil.")))
    assert reply.kind == "ask" and reply.text == "Hangi kaydı yarına alayım?", reply.text


# --- 3) iç talimat metni ("kısa ve tamamlanmış cevap") kullanıcıya gitmez ---

@pytest.mark.parametrize("context", [(), (("merhaba", "Merhaba, nasıl yardımcı olayım?"),)])
@pytest.mark.parametrize("leak", ["Kısa ve tamamlanmış cevap", "kısa ve tamamlanmış cevap.", "tek zorunlu soru"])
def test_yer_tutucu_cevap_sizmaz(tmp_path, context, leak):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "khas kütüphane saat kacta kapaniyo bugun", FakeModels(_answer(leak)), context)
    assert "tamamlanmış cevap" not in reply.text.lower() and "zorunlu soru" not in reply.text.lower(), reply.text
    assert "bilmiyorum" in reply.text.lower() and reply.pending_approvals == [], reply.text


def test_yer_tutucu_istemde_kopyalanacak_metin_yok():
    import inspect
    from office import secretary
    assert "kısa ve tamamlanmış cevap" not in inspect.getsource(secretary)


# --- 4) iç rol adları görünen metinde yok ---

def test_birlestirme_rol_adi_ayrintiya_gider(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    fake = FakeModels(route(("planner", "quiz tarihini bul")), agent_text="Quiz cuma.")
    inner = fake.__call__

    def call(model, messages, **kw):
        if "birleştiriyorsun" in messages[0]["content"]:
            return fake_response("Quizin cuma günü. Kalite denetçisi bir sorun bulmadı. planner takvimi okudu.")
        return inner(model, messages, **kw)

    reply = _say(root, "quizim ne zaman", call)
    seen = _visible(reply.text)
    assert "Quizin cuma günü." in seen, reply.text
    for bad in ("Kalite denetçisi", "planner", "video_cut", "quality-gate"):
        assert bad not in seen, reply.text


def test_birlestirme_isteminde_kalite_denetcisi_yok():
    from office.secretary import MERGE_PROMPT
    assert "Kalite denetçisi" not in MERGE_PROMPT


def test_kartli_tur_gizli_cevapta_baslik_kullanici_cumlesinden(tmp_path):
    # kart açılan turun cevabı bağlama "[Hassas yanıt…]" diye girer (chat_continuity hidden)
    root = make_office(tmp_path, agents=("planner",))
    ctx = (("bugun aksam 8e odev teslimi yaz tarih icin", "[Hassas yanıt; sohbet bağlamına alınmadı.]"),)
    reply = _say(root, "bunu da yarin sabah 10a hatirlatma olarak ekle", NO_PERMISSION, ctx)
    assert _card_or_one_question(reply) == "card" and "odev teslimi" in reply.text and "11.12.2026 10:00" in reply.text


# ===================== Gemini incelemesi (2. tur) bulguları =====================
CTX_QUIZ = "14 ocakta 10:00'da mat quizimi ekle"


def _ui(root, sentence, call, context=()):
    """Arayüz sırası (ui/app.py): önce CalendarChat.respond, tanımazsa sekreter."""
    reply = CalendarChat(Store(root / "memory/office.db")).respond("k", sentence)
    return reply if reply is not None else _say(root, sentence, call, context)


def _with_pending(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    store = Store(root / "memory/office.db")
    first = CalendarChat(store).respond("k", CTX_QUIZ)
    assert first.pending_approvals
    return root, store, ((CTX_QUIZ, first.text),)


# --- G1) _LOCAL_DROP ön ek eşleşmesi başlık kelimelerini siliyordu ---

@pytest.mark.parametrize("sentence, title, when", [
    ("bugun aksam 8e algoritma dersi yaz", "algoritma dersi", "10.12.2026 20:00"),
    ("bugun aksam 8e algoritma dersi yaz tarih icin", "algoritma dersi", "10.12.2026 20:00"),
    ("bugun aksam 8e tarih dersi yaz unutmim", "tarih dersi", "10.12.2026 20:00"),
    ("bugun aksam 8e yazilim dersi yaz unutmim", "yazilim dersi", "10.12.2026 20:00"),
    ("cuma 15:00 bilgisayar lab koy unutmim", "bilgisayar lab", "11.12.2026 15:00"),
    ("yarin 10a danisman gorusmesi ekle lutfen unutmim", "danisman gorusmesi", "11.12.2026 10:00"),
])
def test_baslik_kelimeleri_silinmez(tmp_path, sentence, title, when):
    root = make_office(tmp_path, agents=("planner",))
    reply = _ui(root, sentence, NO_PERMISSION)
    assert _card_or_one_question(reply) == "card", reply.text
    assert f"“{title}”" in reply.text and when in reply.text, reply.text


# --- G2) kibar istek ("yazar mısın", "ekler misin?") ve ayarla/planla fiilleri ---

@pytest.mark.parametrize("sentence, context, title, when", [
    ("bugun aksam 8e odev teslimi yazar misin unutmim", (), "odev teslimi", "10.12.2026 20:00"),
    ("bugun aksam 8e odev teslimi yazar misin?", (), "odev teslimi", "10.12.2026 20:00"),
    ("cuma 15:00 grup calismasi ayarla unutmim", (), "grup calismasi", "11.12.2026 15:00"),
    ("cuma 15:00 proje toplantisi planla lutfen unutmim", (), "proje toplantisi", "11.12.2026 15:00"),
    ("cuma 15:00 kacis oyunu ekle unutmim", (), "kacis oyunu", "11.12.2026 15:00"),
    ("bunu yarin sabah 10a ekler misin?", (("cuma kimya sınavımı ekle", "saat kaçta?"),), "kimya sınavı",
     "11.12.2026 10:00"),
])
def test_kibar_istek_ve_ayarla_kart_acar(tmp_path, sentence, context, title, when):
    root = make_office(tmp_path, agents=("planner",))
    reply = _ui(root, sentence, NO_PERMISSION, context)
    assert _card_or_one_question(reply) == "card", reply.text
    assert title in reply.text and when in reply.text, reply.text


# --- G3) takvim dışı saatli cümleler kart açmaz ---

@pytest.mark.parametrize("sentence", [
    "saat 15:00'e kadar sunuma slayt ekle",
    "bugün akşam 8'e toplantı ekleme",
    "bugun aksam 8e toplanti ekleme lutfen",
    "saat 15:00'te yazar söyleşisi var",
])
def test_takvim_disi_saatli_cumle_kart_acmaz(tmp_path, sentence):
    root = make_office(tmp_path, agents=("planner",))
    reply = _ui(root, sentence, FakeModels(_answer("Peki.")))
    assert reply.pending_approvals == [], reply.text
    assert Store(root / "memory/office.db").approvals() == []


# --- G4) "yarın marketten bunu al" taşıma yoluna girmez, bekleyen kartı bozmaz ---

@pytest.mark.parametrize("sentence", ["yarın marketten bunu al", "cuma aynı kitabı al"])
def test_siradan_al_cumlesi_tasima_degil(tmp_path, sentence):
    root, store, ctx = _with_pending(tmp_path)
    before = [(r["id"], r["payload"]) for r in store.approvals()]
    reply = _ui(root, sentence, FakeModels(_answer("Tamam, listeye bak.")), ctx)
    assert reply.pending_approvals == [] or set(reply.pending_approvals) <= {i for i, _ in before}, reply.text
    assert [(r["id"], r["payload"]) for r in store.approvals()] == before
    assert "alayım" not in reply.text, reply.text


def test_siradan_al_cumlesi_bekleyen_yokken_sormaz(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    reply = _ui(root, "yarın marketten bunu al", FakeModels(_answer("Tamam.")))
    assert "Hangi kaydı" not in reply.text and reply.pending_approvals == [], reply.text


# --- G5) rol adı süzgeci sıradan cevabı Ayrıntılar'a gizlemez ---

def _merge_call(merged_text):
    fake = FakeModels(route(("planner", "konuyu bul")), agent_text="Bilgi.")
    inner = fake.__call__

    def call(model, messages, **kw):
        if "birleştiriyorsun" in messages[0]["content"]:
            return fake_response(merged_text)
        return inner(model, messages, **kw)
    return call


@pytest.mark.parametrize("sentence, merged, must", [
    ("üretimde kalite kontrol neden önemli", "Kalite kontrol hataları azaltır. Süreç iki adımdır.",
     "Kalite kontrol hataları azaltır."),
    ("planner ve inbox klasörü nasıl düzenlenir", "Planner klasörünü tarihe göre ayır. Inbox klasörünü haftalık boşalt.",
     "Planner klasörünü tarihe göre ayır. Inbox klasörünü haftalık boşalt."),
])
def test_rol_adi_suzgeci_siradan_cevabi_gizlemez(tmp_path, sentence, merged, must):
    root = make_office(tmp_path, agents=("planner", "inbox"))
    reply = _say(root, sentence, _merge_call(merged))
    assert must in _visible(reply.text), reply.text


def test_rol_adi_suzgeci_kullanici_cumlesindeki_adi_gizlemez():
    from office.secretary import _role_names_out
    agents = {"planner": {}, "inbox": {}}
    text = "Planner klasörünü tarihe göre ayır. Inbox klasörünü haftalık boşalt."
    assert _role_names_out(text, agents, "planner ve inbox klasörü nasıl düzenlenir") == (text, "")
    shown, notes = _role_names_out("Quiz cuma. planner takvimi okudu.", agents, "quizim ne zaman")
    assert shown == "Quiz cuma." and "planner" in notes


# --- G6) "alt görev" cevabı silinmez; tırnak içindeki alıntı ters çevrilmez ---

def test_alt_gorev_cevabi_silinmez(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "alt görev nasıl tanımlanır", FakeModels(_answer("Her iş bir alt görev olur.")))
    assert "Her iş bir alt görev olur." in reply.text, reply.text


def test_yalniz_alt_gorev_yer_tutucusu_hala_yakalanir(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    reply = _say(root, "khas kütüphane saat kacta kapaniyo bugun", FakeModels(_answer("alt görev")))
    assert "bilmiyorum" in reply.text.lower(), reply.text


@pytest.mark.parametrize("quoted", ["Hoca 'Notlar eklendi' yazmış.", "Hoca “Notlar eklendi” yazmış."])
def test_tirnak_ici_alinti_ters_cevrilmez(quoted):
    from office.secretary import _no_false_claim
    out = _no_false_claim(quoted, waiting=False)
    assert out.startswith(quoted), out
    assert "henüz eklenmedi" in _no_false_claim("Notlar eklendi.", waiting=False)


# --- G7) taşımada saat ipucu ve geçmiş saat ---

def test_tasima_aksam_ipucu_korunur(tmp_path):
    root, store, ctx = _with_pending(tmp_path)
    reply = _ui(root, "onu yarına akşam 8'e al", NO_PERMISSION, ctx)
    assert _card_or_one_question(reply) == "card" and "11.12.2026 20:00" in reply.text, reply.text


def test_tasima_bugun_gecmis_saate_kart_acmaz(tmp_path):
    root, store, ctx = _with_pending(tmp_path)
    reply = _ui(root, "onu bugün 08:00'e al", NO_PERMISSION, ctx)
    assert reply.pending_approvals == [] and reply.kind == "ask", reply.text
    assert len(store.approvals()) == 1


# --- G8) yalnız saat taşıma ve isimli taşıma ---

@pytest.mark.parametrize("sentence, when", [("onu saat 16:00'ya al", "14.01.2027 16:00"),
                                            ("mat quizini yarına al", "11.12.2026 10:00")])
def test_isimli_ve_saatli_tasima(tmp_path, sentence, when):
    root, store, ctx = _with_pending(tmp_path)
    reply = _ui(root, sentence, NO_PERMISSION, ctx)
    assert _card_or_one_question(reply) == "card" and when in reply.text and "mat quiz" in reply.text, reply.text


def test_ornek_takvim_hala_ornek_verir(tmp_path):
    reply = CalendarChat(Store(tmp_path / "o.db")).respond("k", "örnek bi takvim versene")
    assert reply is not None and reply.text == calendar_chat.EXAMPLE_TEXT and not reply.pending_approvals


@pytest.mark.parametrize("sentence, context, must", [
    ("o maildeki quiz tarihini 14 ocaga ekle", (), "14.01.2027"),
    ("cuma 15:00", (("yarın mat quizimi ekle", "“mat quizi” için 11.12.2026 saat kaçta?"),), "11.12.2026 15:00"),
    ("bugun aksam 8e odev teslimi yaz tarih icin", (), "10.12.2026 20:00"),
    ("bunu da yarin sabah 10a hatirlatma olarak ekle", (("cuma kimya sınavımı ekle", "saat kaçta?"),), "11.12.2026 10:00"),
    ("iki gün sonraya mat quizimi yazsana", (), "12.12.2026"),
])
def test_dogru_cumleler_bozulmadi(tmp_path, sentence, context, must):
    root = make_office(tmp_path, agents=("planner",))
    reply = _ui(root, sentence, NO_PERMISSION, context)
    assert _card_or_one_question(reply) in ("card", "ask") and must in reply.text, reply.text
