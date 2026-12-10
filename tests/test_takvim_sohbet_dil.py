"""Takvim sohbetinin dil tanıması: yanlış pozitif yok, doğal biçimler tanınır, saat cevabı bağlanır."""
from datetime import date, datetime, time, timedelta

import pytest

from office import calendar_chat
from office.calendar_chat import CalendarChat
from office.store import Store


@pytest.fixture
def cal(tmp_path, monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))  # Perşembe
    monkeypatch.setattr(calendar_chat, "_now_time", lambda: time(9, 0), raising=False)
    store = Store(tmp_path / "office.db")
    c = CalendarChat(store)
    c.store_ = store
    return c


def _payload(cal, reply):
    assert reply is not None and reply.pending_approvals, getattr(reply, "text", reply)
    aid = reply.pending_approvals[0]
    return next(a for a in cal.store_.approvals() if a["id"] == aid)["payload"]


# 1) yanlış pozitif
@pytest.mark.parametrize("sentence", [
    "bugün bu dosyayı kaydet", "yarın sunuma iki slayt ekle", "yarın notlara bunu kaydet",
    "bugün koda bir test ekle", "bugün sepete iki ürün ekle", "yarın markete gidince listeye süt ekle",
    "yarın 10:00'da maile imza ekle", "rapor taslağını bugün kaydet", "yarın alışveriş listesine süt ekle",
])
@pytest.mark.parametrize("key", ["k", None])
def test_takvim_disi_cumle_yakalanmaz(cal, sentence, key):
    assert cal.respond(key, sentence) is None


# Gerçek takvim cümleleri bozulmaz
@pytest.mark.parametrize("sentence, start, summary", [
    ("12 ocak 14:00'te matematik vizesi ekle", "2027-01-12T14:00:00", "matematik vizesi"),
    ("takvime 3 gün sonra 18:30'da basketbol antrenmanı ekle", "2026-12-13T18:30:00", "basketbol antrenmanı"),
    ("yarın 16:45 kimya tekrarı ekle", "2026-12-11T16:45:00", "kimya tekrarı"),
    # 2) doğal biçimler
    ("perşembe 10:30'a dişçi randevusu ekle", "2026-12-10T10:30:00", "dişçi randevusu"),
    ("15.12.2026 15:00'e toplantı ekle", "2026-12-15T15:00:00", "toplantı"),
    ("yarın saat 9'da toplantı ekle", "2026-12-11T09:00:00", "toplantı"),
    ("yarın saat 15'te fizik quizi ekle", "2026-12-11T15:00:00", "fizik quizi"),
    ("yarın 15:00'e fizik quizi ekleyebilir misin", "2026-12-11T15:00:00", "fizik quizi"),
    ("yarın 15:00'e fizik quizi ekle lütfen", "2026-12-11T15:00:00", "fizik quizi"),
    ("yarın 15:00'te fizik dersi planla", "2026-12-11T15:00:00", "fizik dersi"),
    ("YARIN 15:00'E FİZİK QUİZİ EKLE", "2026-12-11T15:00:00", "FİZİK QUİZİ"),
    ("Yarın 15:00'e Işık dersi ekle", "2026-12-11T15:00:00", "Işık dersi"),
    # 3) gün dilimi, birim, aralık
    ("yarın akşam 8:00'de yemek ekle", "2026-12-11T20:00:00", "yemek"),
    ("yarın öğleden sonra 3:00'te toplantı ekle", "2026-12-11T15:00:00", "toplantı"),
    ("yarın sabah 9'da toplantı ekle", "2026-12-11T09:00:00", "toplantı"),
    ("yarın gece 11'de film etkinliği ekle", "2026-12-11T23:00:00", "film etkinliği"),
    ("yarın 15:00-17:00 kimya dersi ekle", "2026-12-11T15:00:00", "kimya dersi"),
    ("yarın 18:00'de 2.50 km koşu ekle", "2026-12-11T18:00:00", "2.50 km koşu"),
])
def test_takvim_cumlesi_onaya_gider(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)
    # Saat aralığı verilmişse bitiş aralığın sonu, verilmemişse 1 saat sonrası.
    default_end = (datetime.fromisoformat(start) + timedelta(hours=1)).isoformat()
    assert p["end"] == _ENDS.get(sentence, default_end)


_ENDS = {"yarın 15:00-17:00 kimya dersi ekle": "2026-12-11T17:00:00"}


def test_persembe_saat_gecmisse_gelecek_hafta(cal, monkeypatch):
    monkeypatch.setattr(calendar_chat, "_now_time", lambda: time(12, 0), raising=False)
    p = _payload(cal, cal.respond("k", "perşembe 10:30'a dişçi randevusu ekle"))
    assert p["start"] == "2026-12-17T10:30:00"


@pytest.mark.parametrize("sentence, tarih, baslik", [
    ("yarın sabah koşu ekle", "11.12.2026", "koşu"),
    ("yarına fizik quizi ekle", "11.12.2026", "fizik quizi"),
    ("29 aralığa tarih finali kaydet", "29.12.2026", "tarih finali"),
    ("29 aralığındaki finali takvime kaydet", "29.12.2026", "finali"),
    ("cuma günü kimya sınavı ekle", "11.12.2026", "kimya sınavı"),
    ("yarın 10.50 tl kahve etkinliği ekle", "11.12.2026", "10.50 tl kahve etkinliği"),
])
def test_saatsiz_takvim_cumlesi_saat_sorar(cal, sentence, tarih, baslik):
    r = cal.respond("k", sentence)
    assert r is not None and r.kind == "ask" and not r.pending_approvals, r
    assert tarih in r.text and f"“{baslik}”" in r.text


# 4) saat sorusunun cevabı
@pytest.mark.parametrize("answer, start", [
    ("15:00'e", "2026-12-11T15:00:00"), ("15'te", "2026-12-11T15:00:00"),
    ("akşam 7", "2026-12-11T19:00:00"), ("19.30", "2026-12-11T19:30:00"),
    ("saat 9'da", "2026-12-11T09:00:00"),
])
def test_saat_cevabi_taslagi_tamamlar(cal, answer, start):
    assert cal.respond("k", "yarına fizik quizi ekle").kind == "ask"
    p = _payload(cal, cal.respond("k", answer))
    assert (p["summary"], p["start"]) == ("fizik quizi", start)


def test_gecersiz_cevap_taslagi_silmez(cal):
    cal.respond("k", "yarına fizik quizi ekle")
    r = cal.respond("k", "25:00")
    assert r is not None and r.kind == "ask" and "saat" in r.text.lower() and not r.pending_approvals
    p = _payload(cal, cal.respond("k", "15:00"))
    assert p["start"] == "2026-12-11T15:00:00"


def test_ilgisiz_cumle_taslak_tarafindan_yutulmaz(cal):
    cal.respond("k", "yarına fizik quizi ekle")
    assert cal.respond("k", "bugün hava nasıl olacak") is None
    assert cal.respond("k", "15:00") is None  # taslak bırakıldı


def test_akşam_ipucu_cevaba_uygulanir(cal):
    cal.respond("k", "yarın akşam koşu ekle")
    p = _payload(cal, cal.respond("k", "7"))
    assert (p["summary"], p["start"]) == ("koşu", "2026-12-11T19:00:00")


# 6) aynı etkinlik ikinci kez
def test_ayni_etkinlik_ikinci_onay_acmaz(cal):
    first = cal.respond("k", "yarın 15:00'e fizik quizi ekle")
    second = cal.respond("k", "yarın 15:00'e fizik quizi ekle")
    assert len(cal.store_.approvals()) == 1
    assert second.pending_approvals == first.pending_approvals
    assert "zaten onay bekliyor" in second.text


# 7) "haftaya <gün>" = gelecek takvim haftası (hafta pazartesi başlar)
@pytest.mark.parametrize("bugun, sentence, start, summary", [
    (date(2026, 12, 10), "haftaya cuma 14:00'te mülakat ekle", "2026-12-18T14:00:00", "mülakat"),
    (date(2026, 12, 10), "haftaya salı 10:00 toplantı ekle", "2026-12-15T10:00:00", "toplantı"),
    (date(2026, 12, 13), "haftaya cuma 9:00 sınav ekle", "2026-12-18T09:00:00", "sınav"),
    (date(2026, 12, 13), "haftaya pazartesi 9:00 sınav ekle", "2026-12-14T09:00:00", "sınav"),
    (date(2026, 12, 10), "haftaya 15:00'te toplantı ekle", "2026-12-17T15:00:00", "toplantı"),
    (date(2026, 12, 10), "gelecek hafta cuma 14:00'te mülakat ekle", "2026-12-18T14:00:00", "mülakat"),
    (date(2026, 12, 10), "önümüzdeki hafta salı 10:00 toplantı ekle", "2026-12-15T10:00:00", "toplantı"),
    (date(2026, 12, 10), "haftaya cumartesi 11:00 maç ekle", "2026-12-19T11:00:00", "maç"),
])
def test_haftaya_gun_gelecek_takvim_haftasi(cal, monkeypatch, bugun, sentence, start, summary):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: bugun)
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


def test_haftaya_saatsiz_saat_sorar_basliksiz_haftaya(cal):
    r = cal.respond("k", "haftaya cuma mülakat ekle")
    assert r.kind == "ask" and "18.12.2026" in r.text and "“mülakat”" in r.text


def test_cumle_basi_lutfen_basliga_girmez(cal):
    p = _payload(cal, cal.respond("k", "lütfen yarın 12:30'da öğle yemeği buluşması ekle"))
    assert (p["start"], p["summary"]) == ("2026-12-11T12:30:00", "öğle yemeği buluşması")


@pytest.mark.parametrize("sentence", ["annemi 3'te ara", "ahmete 5'te yaz", "dosyayı 4'te gönder"])
def test_rakamli_ilgisiz_cumle_saat_cevabi_sayilmaz(cal, sentence):
    assert cal.respond("k", "yarına fizik quizi ekle").kind == "ask"
    assert cal.respond("k", sentence) is None
    assert cal.respond("k", "15:00") is None  # taslak bırakıldı


@pytest.mark.parametrize("answer, start", [
    ("15:00", "2026-12-11T15:00:00"), ("15'te", "2026-12-11T15:00:00"), ("akşam 7", "2026-12-11T19:00:00"),
    ("19.30", "2026-12-11T19:30:00"), ("saat 3", "2026-12-11T15:00:00"),
])
def test_saat_cevaplari_hala_baglanir(cal, answer, start):
    cal.respond("k", "yarına fizik quizi ekle")
    assert _payload(cal, cal.respond("k", answer))["start"] == start


@pytest.mark.parametrize("sentence", [
    "yarın 10:00'da mesaja emoji ekle", "yarın 10:00'da fotoğrafa filtre ekle",
    "yarın 10:00'da deftere satır ekle", "yarın 10:00'da fotoya filtre ekle",
])
def test_sohbet_nesneleri_takvim_sayilmaz(cal, sentence):
    assert cal.respond("k", sentence) is None


# 5) saat aralığı
@pytest.mark.parametrize("sentence", ["yarın 15:00-17:00 kimya dersi ekle", "yarın 15:00'ten 17:00'ye kimya dersi ekle",
                                      "yarın 15:00’ten 17:00’ye kimya dersi ekle"])
def test_saat_araligi_bitisi_yazar(cal, sentence):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["end"], p["summary"]) == ("2026-12-11T15:00:00", "2026-12-11T17:00:00", "kimya dersi")


# 6) kesme işaretli tarih, 7) buçuk, 8) yılsız sayısal tarih, 9) fiiller, 11) önce gelen sayı
@pytest.mark.parametrize("sentence, start, summary", [
    ("15 Aralık'ta 14:00'te toplantı ekle", "2026-12-15T14:00:00", "toplantı"),
    ("15 Aralık’ta 14:00’te toplantı ekle", "2026-12-15T14:00:00", "toplantı"),
    ("Cuma'ya 15:00'te dişçi randevusu ekle", "2026-12-11T15:00:00", "dişçi randevusu"),
    ("Cuma’ya 15:00’te dişçi randevusu ekle", "2026-12-11T15:00:00", "dişçi randevusu"),
    ("yarın saat 9 buçukta toplantı ekle", "2026-12-11T09:30:00", "toplantı"),
    ("yarın saat 3 buçuk toplantı ekle", "2026-12-11T15:30:00", "toplantı"),
    ("15.12 15:00'te toplantı ekle", "2026-12-15T15:00:00", "toplantı"),
    ("15/12 15:00'te toplantı ekle", "2026-12-15T15:00:00", "toplantı"),
    ("05.12 15:00'te toplantı ekle", "2027-12-05T15:00:00", "toplantı"),
    ("yarın 14:00 toplantı koy", "2026-12-11T14:00:00", "toplantı"),
    ("yarın 14:00 toplantı ayarla", "2026-12-11T14:00:00", "toplantı"),
    ("yarın 14:00 toplantı oluştur", "2026-12-11T14:00:00", "toplantı"),
    ("yarın 14:00 ilaç hatırlat", "2026-12-11T14:00:00", "ilaç"),
    ("yarın 14:00 toplantı ekler misin", "2026-12-11T14:00:00", "toplantı"),
    ("yarın 14:00 toplantı ekler misiniz", "2026-12-11T14:00:00", "toplantı"),
    ("yarın 14:00 toplantı eklesene", "2026-12-11T14:00:00", "toplantı"),
    ("yarın 3 kişiyle 14:00'te toplantı ekle", "2026-12-11T14:00:00", "3 kişiyle toplantı"),
    ("yarın 14:00 toplantı ekle", "2026-12-11T14:00:00", "toplantı"),
])
def test_ek_dogal_bicimler(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


def test_saat_3_bucuk_cevabi(cal):
    cal.respond("k", "yarına fizik quizi ekle")
    assert _payload(cal, cal.respond("k", "saat 3 buçuk"))["start"] == "2026-12-11T15:30:00"


def test_fizik_dersi_saatsiz_takvime_gider(cal):
    r = cal.respond("k", "yarın fizik dersi ekle")
    assert r.kind == "ask" and "“fizik dersi”" in r.text


# 10) nesne önceliği: "takvime" yoksa nesne, etkinlik kelimesinden önce gelir
@pytest.mark.parametrize("sentence", [
    "yarın toplantı sunumuna iki slayt ekle", "bugün ders notlarını dosyaya kaydet",
    "yarın 10:00'da toplantı faturasını ekle", "yarın 10:00'da ders harcaması ekle",
    "yarın 10:00'da toplantı bütçesi ekle", "yarın 10:00'da ders tablosu ekle",
    "yarın 10:00'da sınav siparişi ekle",
])
def test_nesne_etkinlikten_once_gelir(cal, sentence):
    assert cal.respond("k", sentence) is None


# A) nesne yalnız hedefse (yönelme/bulunma/belirtme eki) öncelik alır; etkinliğin adıysa takvime gider
@pytest.mark.parametrize("sentence, start, summary", [
    ("yarın 14:00 proje sunumu ekle", "2026-12-11T14:00:00", "proje sunumu"),
    ("yarın 10:00 bütçe toplantısı ekle", "2026-12-11T10:00:00", "bütçe toplantısı"),
])
def test_nesne_etkinlik_adiysa_takvime_gider(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


def test_sunum_provasi_saat_sorar(cal):
    r = cal.respond("k", "cuma sunum provası ekle")
    assert r is not None and r.kind == "ask" and "“sunum provası”" in r.text and "11.12.2026" in r.text


@pytest.mark.parametrize("sentence", [
    "yarın toplantı sunumuna iki slayt ekle", "bugün ders notlarını dosyaya kaydet",
    "bugün 14:30'da ödenen faturayı kaydet", "yarın 15:00'te mesaja emoji ekle",
])
@pytest.mark.parametrize("key", ["k", None])
def test_hedef_nesne_takvime_gitmez(cal, sentence, key):
    assert cal.respond(key, sentence) is None


# B) 1-7 arası saat, gün dilimi sözü yoksa öğleden sonradır; 0 ile başlayan iki hane olduğu gibi kalır
@pytest.mark.parametrize("sentence, start", [
    ("yarın saat 3'te toplantı ekle", "2026-12-11T15:00:00"),
    ("yarın 4'te toplantı ekle", "2026-12-11T16:00:00"),
    ("yarın saat 3 buçukta toplantı ekle", "2026-12-11T15:30:00"),
    ("yarın sabah 7'de koşu ekle", "2026-12-11T07:00:00"),
    ("yarın 07:00 koşu ekle", "2026-12-11T07:00:00"),
    ("yarın gece 3'te koşu ekle", "2026-12-11T03:00:00"),
    ("yarın sabaha karşı 5'te koşu ekle", "2026-12-11T05:00:00"),
    ("yarın 8'de koşu ekle", "2026-12-11T08:00:00"),
    ("yarın saat 9'da koşu ekle", "2026-12-11T09:00:00"),
])
def test_kucuk_saat_ogleden_sonra(cal, sentence, start):
    assert _payload(cal, cal.respond("k", sentence))["start"] == start


@pytest.mark.parametrize("answer, start", [("saat 3", "2026-12-11T15:00:00"), ("3'te", "2026-12-11T15:00:00"),
                                           ("sabah 7", "2026-12-11T07:00:00"), ("8'de", "2026-12-11T08:00:00")])
def test_kucuk_saat_cevabi_ogleden_sonra(cal, answer, start):
    cal.respond("k", "yarına fizik quizi ekle")
    assert _payload(cal, cal.respond("k", answer))["start"] == start


# Dakikası yazılmış saat 24 saat düzenidir: +12 uygulanmaz
@pytest.mark.parametrize("sentence, start", [
    ("yarın 7:00 koşu ekle", "2026-12-11T07:00:00"), ("yarın 3:30'da toplantı ekle", "2026-12-11T03:30:00"),
    ("yarın 7.15'te koşu ekle", "2026-12-11T07:15:00"), ("yarın saat 3'te toplantı ekle", "2026-12-11T15:00:00"),
])
def test_dakikali_saat_oldugu_gibi(cal, sentence, start):
    assert _payload(cal, cal.respond("k", sentence))["start"] == start


@pytest.mark.parametrize("answer, start", [("3:30", "2026-12-11T03:30:00"), ("4'te", "2026-12-11T16:00:00")])
def test_dakikali_saat_cevabi_oldugu_gibi(cal, answer, start):
    cal.respond("k", "yarına fizik quizi ekle")
    assert _payload(cal, cal.respond("k", answer))["start"] == start


# K1) "hatırlat" her zaman takvim isteğidir: nesne önceliği uygulanmaz
@pytest.mark.parametrize("sentence, start, summary", [
    ("yarın 10:00 fatura ödemesini hatırlat", "2026-12-11T10:00:00", "fatura ödemesi"),
    ("yarın 10:00 fatura ödemesini hatırlatır mısın", "2026-12-11T10:00:00", "fatura ödemesi"),
    ("yarın 10:00 fatura ödemesini hatırlatsana", "2026-12-11T10:00:00", "fatura ödemesi"),
    ("yarın 15:00 dişçiye gitmeyi hatırlat", "2026-12-11T15:00:00", None),
])
def test_hatirlat_her_zaman_takvim(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert p["start"] == start and (summary is None or p["summary"] == summary)


def test_hatirlat_mail_atmayi_taslak(cal):
    assert _payload(cal, cal.respond("k", "yarın 14:00 mail atmayı hatırlat"))["start"] == "2026-12-11T14:00:00"


def test_kira_odemesini_hatirlat_eskisi_gibi(cal):
    assert cal.respond("k", "kira ödemesini hatırlat") is None  # tarih yok: eskiden de None


# K2) nesne + tamlama başı = etkinlik
@pytest.mark.parametrize("sentence, summary", [
    ("yarın 15:00 rapor teslimi ekle", "rapor teslimi"), ("yarın 10:00 sipariş teslimatı ekle", "sipariş teslimatı"),
    ("yarın 10:00 fatura ödemesi ekle", "fatura ödemesi"), ("yarın 10:00 rapor kontrolü ekle", "rapor kontrolü"),
    ("yarın 10:00 sunum provası ekle", "sunum provası"), ("yarın 10:00 rapor görüşmesi ekle", "rapor görüşmesi"),
])
def test_nesne_tamlama_basi_etkinliktir(cal, sentence, summary):
    assert _payload(cal, cal.respond("k", sentence))["summary"] == summary


# K3) yönelme ekli hedef = takvim dışı; tarih, saat ve gidilen yer hedef değil
@pytest.mark.parametrize("sentence", [
    "bugün 18:00'de bloga yazı ekle", "yarın 10:00'da arabaya benzin koy",
    "bugün 14:00'te makaleye kaynak ekle", "yarın 12:00'de forma cevap ekle",
])
@pytest.mark.parametrize("key", ["k", None])
def test_yonelme_hedefi_takvim_disi(cal, sentence, key):
    assert cal.respond(key, sentence) is None


@pytest.mark.parametrize("sentence, start", [
    ("Cuma'ya 15:00'te dişçi randevusu ekle", "2026-12-11T15:00:00"),
    ("15 Aralık'a 15:00 toplantı ekle", "2026-12-15T15:00:00"),
    ("yarın 15:00'ten 17:00'ye toplantı ekle", "2026-12-11T15:00:00"),
    ("yarın 15:00 doktora gitme ekle", "2026-12-11T15:00:00"),
    ("yarın 18:00 spora gitme ekle", "2026-12-11T18:00:00"),
    ("yarın 9:00 okula gidiş ekle", "2026-12-11T09:00:00"),
])
def test_yonelme_istisnalari_takvime_gider(cal, sentence, start):
    assert _payload(cal, cal.respond("k", sentence))["start"] == start


# K4) aralık sözcükleri ve dolgu
@pytest.mark.parametrize("sentence", ["yarın 15:00 ile 17:00 arası ders ekle", "yarın 15-17 arası ders ekle"])
def test_arasi_araligi(cal, sentence):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["end"], p["summary"]) == ("2026-12-11T15:00:00", "2026-12-11T17:00:00", "ders")


@pytest.mark.parametrize("answer", ["tamam 3 olsun", "3 olsun", "3 olur", "tamam 3'e koy", "3'e yap"])
def test_dolgulu_saat_cevabi(cal, answer):
    cal.respond("k", "yarına fizik quizi ekle")
    assert _payload(cal, cal.respond("k", answer))["start"] == "2026-12-11T15:00:00"


# K5) noktalı saat tarih sanılmaz
@pytest.mark.parametrize("sentence, start", [
    ("Saat 14.10'da randevu ekle", "2026-12-10T14:10:00"),
    ("Saat 14.10'da 15.12'ye toplantı ekle", "2026-12-15T14:10:00"),
    ("15.12 15:00'te toplantı ekle", "2026-12-15T15:00:00"),
])
def test_noktali_saat_tarih_sanilmaz(cal, sentence, start):
    assert _payload(cal, cal.respond("k", sentence))["start"] == start


# K6) ayrı yazılan gün dilimi, K7) saatsiz buçuk
@pytest.mark.parametrize("sentence, start, summary", [
    ("Yarın sabah toplantıyı 7'de ekle", "2026-12-11T07:00:00", "toplantı"),
    ("yarın akşam kimya dersi 8'de ekle", "2026-12-11T20:00:00", "kimya dersi"),
    ("Yarın 3 buçukta toplantı ekle", "2026-12-11T15:30:00", "toplantı"),
])
def test_ayri_gun_dilimi_ve_bucuk(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


# K8) aralık bitişi, süre metni, iki adımlı aralık
def test_aralik_bitis_ogleden_sonra(cal):
    r = cal.respond("k", "Yarın 6'dan 8'e ders ekle")
    p = _payload(cal, r)
    assert (p["start"], p["end"]) == ("2026-12-11T18:00:00", "2026-12-11T20:00:00")
    assert "2 saatlik" in r.text and "1 saatlik" not in r.text


def test_tek_saat_metni_1_saatlik(cal):
    assert "1 saatlik" in cal.respond("k", "yarın 15:00 toplantı ekle").text


def test_iki_adimli_aralik_cevabi(cal):
    cal.respond("k", "yarına fizik quizi ekle")
    p = _payload(cal, cal.respond("k", "15:00-17:00"))
    assert (p["start"], p["end"]) == ("2026-12-11T15:00:00", "2026-12-11T17:00:00")


# K9) etkinlik kelimesi belirtme ekiyle + planla/ayarla/ekle -> takvim
@pytest.mark.parametrize("sentence, summary", [
    ("Cuma 14:00'te proje sunumunu planla", "proje sunumu"),
    ("yarın 14:00'te toplantıyı ayarla", "toplantı"),
])
def test_etkinlik_belirtme_ekiyle_takvime(cal, sentence, summary):
    assert _payload(cal, cal.respond("k", sentence))["summary"] == summary


# K10) ünsüzle biten nesnenin belirtme hali hedeftir
@pytest.mark.parametrize("sentence", [
    "Yarın 15:00'te raporu toplantı için kaydet", "yarın 15:00'te slaytı ders için kaydet",
    "yarın 15:00'te kodu ekle", "yarın 15:00'te maili toplantı için kaydet",
])
def test_unsuzlu_nesne_belirtme_hedef(cal, sentence):
    assert cal.respond("k", sentence) is None


# Gemini 7) fiilli/dolgulu saat cevabı, 8) "gelecek <gün>"
@pytest.mark.parametrize("answer", ["15:00'te yapalım", "Saat 15:00'te olsun lütfen", "15:00 gibi", "3'te başlayalım"])
def test_fiilli_saat_cevabi(cal, answer):
    cal.respond("k", "Yarın toplantı ekle")
    assert _payload(cal, cal.respond("k", answer))["start"] == "2026-12-11T15:00:00"


# Karar: "gelecek/önümüzdeki <gün>" en yakın o gündür (bugün değil); "haftaya/gelecek hafta <gün>" sonraki takvim haftası
@pytest.mark.parametrize("sentence, start", [
    ("Gelecek cuma 15:00'te toplantı ekle", "2026-12-11T15:00:00"),
    ("Önümüzdeki cuma 15:00'te toplantı ekle", "2026-12-11T15:00:00"),
    ("Önümüzdeki perşembe 16:00'da toplantı ekle", "2026-12-17T16:00:00"),
    ("gelecek hafta cuma 15:00'te toplantı ekle", "2026-12-18T15:00:00"),
    ("önümüzdeki hafta cuma 15:00'te toplantı ekle", "2026-12-18T15:00:00"),
])
def test_gelecek_gun_adi_en_yakin_gun_karar_geregi_11_12(cal, sentence, start):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, "toplantı")


def test_gelecek_cuma_bugun_cumaysa_sonraki_hafta(cal, monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 11))  # Cuma
    assert _payload(cal, cal.respond("k", "gelecek cuma 15:00'te toplantı ekle"))["start"] == "2026-12-18T15:00:00"


# K5-1) saatten sonra "gr" ile başlayan kelime birim ("gr") sanılmaz
def test_saatten_sonra_grup_kelimesi_saati_silmez(cal):
    p = _payload(cal, cal.respond("k", "cumartesi 4'te grup çalışması toplantısı ekle"))
    assert (p["start"], p["summary"]) == ("2026-12-12T16:00:00", "grup çalışması toplantısı")


def test_aralik_arasi_grup_calismasi(cal):
    p = _payload(cal, cal.respond("k", "Yarın 9-11 arası grup çalışması ekle"))
    assert (p["start"], p["end"]) == ("2026-12-11T09:00:00", "2026-12-11T11:00:00")
    assert p["summary"] == "grup çalışması"


@pytest.mark.parametrize("sentence", ["yarın 2.50 gr ilaç hatırlat", "yarın 2.50 gr. ilaç hatırlat",
                                      "yarın 2.50 kg un hatırlat", "yarın 2.50 kilogram un hatırlat"])
def test_birim_saat_sanilmaz(cal, sentence):
    r = cal.respond("k", sentence)
    assert r is not None and r.kind == "ask" and not r.pending_approvals, r and r.text


# K5-2) tarihsiz, saatli "hatırlat" etkinlik kelimesi olmasa da takvime gider
@pytest.mark.parametrize("now, sentence, start, summary", [
    (time(9, 0), "saat 5'te ilaç içmeyi hatırlat", "2026-12-10T17:00:00", "ilaç içme"),
    (time(18, 0), "saat 5'te ilaç içmeyi hatırlat", "2026-12-11T17:00:00", "ilaç içme"),
    (time(9, 0), "saat 3 buçukta ilaç almayı hatırlat", "2026-12-10T15:30:00", "ilaç alma"),
])
def test_tarihsiz_saatli_hatirlat(cal, monkeypatch, now, sentence, start, summary):
    monkeypatch.setattr(calendar_chat, "_now_time", lambda: now, raising=False)
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


# K5-3) "word'e kaydet" dosya kaydetme isteğidir, takvim değil
@pytest.mark.parametrize("key", ["k", None])
def test_worde_kaydet_takvim_degil(cal, key):
    assert cal.respond(key, "yarın 5'te bitecek ödevimi word'e kaydet") is None


# K6-1) birim yalnız tam biçimi ve Türkçe ekiyle eşleşir; "gramer", "kilolu" birim değildir
@pytest.mark.parametrize("sentence, start, summary", [
    ("pazartesi 3'te gramer dersi ekle", "2026-12-14T15:00:00", "gramer dersi"),
    ("gelecek perşembe 10'da gramer kursu ekle", "2026-12-17T10:00:00", "gramer kursu"),
    # 8 dakikasız öğleden sonra sayılmaz (eski kural: "yarın 8'de koşu" 08:00); 09:00'da geçmiş: yarın
    ("saat 8 buçukta gramer çalışmayı hatırlat", "2026-12-11T08:30:00", "gramer çalışma"),
    ("cumartesi 10 buçukta gramer etüdü ekle", "2026-12-12T10:30:00", "gramer etüdü"),
    ("yarın 4'te kilolu arkadaşla yürüyüş etkinliği ekle", "2026-12-11T16:00:00", "kilolu arkadaşla yürüyüş etkinliği"),
    ("yarın 4'te metrolu gezi etkinliği ekle", "2026-12-11T16:00:00", "metrolu gezi etkinliği"),
    ("yarın 4'te liseli arkadaşlarla buluşma ekle", "2026-12-11T16:00:00", "liseli arkadaşlarla buluşma"),
    ("yarın 4'te 10 km koşu ekle", "2026-12-11T16:00:00", "10 km koşu"),
])
def test_birim_oneki_saati_silmez(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


@pytest.mark.parametrize("sentence", [
    "yarın 2.50 gram ilaç hatırlat", "yarın 2.50 gramlık ilaç hatırlat", "yarın 2.50 kilo un hatırlat",
    "yarın 2.50 kilogram un hatırlat", "yarın 2.50 kilometre koşu ekle", "yarın 2.50 kilometrelik koşu ekle",
    "yarın 2.50 metre yüzmeyi hatırlat", "yarın 2.50 metrelik yüzmeyi hatırlat", "yarın 2.50 m yüzmeyi hatırlat",
    "yarın 2.50 lira ödeme hatırlat", "yarın 2.50 liralık ödeme hatırlat", "yarın 2.50 tl ödeme hatırlat",
    "yarın 2.50 dakika meditasyonu hatırlat", "yarın 2.50 dakikalık meditasyonu hatırlat",
    "yarın 2.50 dk meditasyonu hatırlat", "yarın 2.50 kg'lık un hatırlat",
])
def test_tam_birim_saat_sanilmaz(cal, sentence):
    r = cal.respond("k", sentence)
    assert r is not None and r.kind == "ask" and not r.pending_approvals, r and r.text


# K6-2) "kaydet": takvim sözü ya da etkinlik yoksa, "X olarak" ya da yönelme hedefi varsa takvim değildir
@pytest.mark.parametrize("sentence", [
    "yarın 10'da çektiğim videoyu galeriye kaydet", "pazartesi 9'da yazdığım makaleyi pdf olarak kaydet",
    "yarın 3'te teslim edeceğim ödevi pdf olarak kaydet", "saat 5'te bitecek dosyayı masaüstüne kaydet",
    "cuma 3'te biten toplantı notunu drive'a kaydet", "yarın 4'te sınav sonuçlarını excel'e kaydet",
    "yarın 10'da çektiğim videoyu kaydet", "gramer notlarımı deftere kaydet",
])
@pytest.mark.parametrize("key", ["k", None])
def test_kaydet_dosya_isi_takvim_degil(cal, sentence, key):
    assert cal.respond(key, sentence) is None


# K7) sayının kendisi kesmeyle bulunma eki alıyorsa ('te/'da) saattir; ardından gelen birim kelimesi saati silmez
@pytest.mark.parametrize("sentence, start, summary", [
    ("pazartesi 5'te metrelik kumaş almayı hatırlat", "2026-12-14T17:00:00", "metrelik kumaş alma"),
    ("saat 5'te metrelik kumaş almayı hatırlat", "2026-12-10T17:00:00", "metrelik kumaş alma"),
    ("yarın 6'da dakikalık meditasyon yapmayı hatırlat", "2026-12-11T18:00:00", "dakikalık meditasyon yapma"),
    ("yarın 11'de litrelik su içmeyi hatırlat", "2026-12-11T11:00:00", "litrelik su içme"),
    ("yarın 4'te kiloluk karpuz almayı hatırlat", "2026-12-11T16:00:00", "kiloluk karpuz alma"),
    ("yarın 4'te gramlık kahve almayı hatırlat", "2026-12-11T16:00:00", "gramlık kahve alma"),
    ("yarın 4'te 10 km koşu ekle", "2026-12-11T16:00:00", "10 km koşu"),
])
def test_bulunma_ekli_sayi_saattir(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


# K8) "ayın N'i/N'inde": bu ayın N'i, geçtiyse gelecek ayın; tarihsiz (bugün/yarın) varsayımı kullanılmaz
@pytest.mark.parametrize("sentence, start, summary", [
    ("Ayın 15'inde saat 14:00'te kira ödemesini hatırlat", "2026-12-15T14:00:00", "kira ödemesi"),
    ("ayın 5'i saat 14:00'te kira ödemesini hatırlat", "2027-01-05T14:00:00", "kira ödemesi"),
    ("ayın 10'unda 18:00'de fatura ödemesini hatırlat", "2026-12-10T18:00:00", "fatura ödemesi"),
    ("ayın 20'sinde 15:00'te dişçi randevusu ekle", "2026-12-20T15:00:00", "dişçi randevusu"),
])
def test_ayin_gunu_tarihtir(cal, sentence, start, summary):
    p = _payload(cal, cal.respond("k", sentence))
    assert (p["start"], p["summary"]) == (start, summary)


def test_ayin_gunu_saatsiz_saat_sorar(cal):
    r = cal.respond("k", "ayın 15'inde kira ödemesini hatırlat")
    assert r.kind == "ask" and "15.12.2026" in r.text and "kira ödemesi" in r.text


def test_ayin_gecersiz_gunu_tarihi_sorar(cal, monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2027, 2, 10))
    r = cal.respond("k", "ayın 31'inde 14:00'te kira ödemesini hatırlat")
    assert r.kind == "ask" and not r.pending_approvals and "tarih" in r.text.lower()
