"""Tarayıcı kabul testi kırıkları: örnek takvim isteği, Türkçe ekleme fiil çekimleri, konu sızıntısı. Ağ yok."""
from datetime import date, time

import pytest

from office import calendar_chat
from office.calendar_chat import CalendarChat
from office.secretary import _topic_cut
from office.store import Store

LEAK = ("denetim", "Kim ne yaptı", "quality-gate", "MCP", "14:30", "yetkim yok", "kod bulgu")


@pytest.fixture
def cal(tmp_path, monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))  # Perşembe
    monkeypatch.setattr(calendar_chat, "_now_time", lambda: time(9, 0), raising=False)
    c = CalendarChat(Store(tmp_path / "office.db"))
    return c


def _clean(reply):
    assert reply is not None
    for bad in LEAK:
        assert bad not in reply.text, reply.text
    assert reply.pending_approvals == []


# 1) örnek program isteği: gerçek takvim okunmaz, onay açılmaz, örnek program sohbet cevabıdır
@pytest.mark.parametrize("sentence", [
    "örnek bi takvim versene", "örnek bir haftalık program yapar mısın", "bana örnek bir günlük program ver",
    "örnek ders çalışma takvimi göster", "örnek bir takvim oluştur",
])
def test_ornek_takvim_sohbet_cevabi(cal, sentence):
    reply = cal.respond("k", sentence)
    _clean(reply)
    assert reply.kind == "answer"
    assert "örnek" in reply.text.lower() and "08:00" in reply.text and "takvimine yazmadım" in reply.text.lower()


# 2) ekleme fiilinin çekimleri yerel takvime gider; saat yoksa sorulur, uydurulmaz
@pytest.mark.parametrize("sentence, day", [
    ("iki gün sonraya mat quizimi yazsana", "12.12.2026"),
    ("yarın fizik sınavımı koysana", "11.12.2026"),
    ("cuma kimya quizini not et", "11.12.2026"),
    ("pazartesi toplantıyı yazıver", "14.12.2026"),
    ("yarın doktor randevusunu eklesene", "11.12.2026"),
    ("3 gün sonra vizemi yazar mısın", "13.12.2026"),
    ("quiz'i yarına al", "11.12.2026"),
])
def test_ekleme_cekimleri_saat_sorar(cal, sentence, day):
    reply = cal.respond("k", sentence)
    _clean(reply)
    assert reply.kind == "ask" and day in reply.text and "saat kaçta" in reply.text, reply.text


@pytest.mark.parametrize("sentence", ["takvime ekle", "akşam 8'e yaz", "yarın 10'a hatırlatma"])
def test_basliksiz_ekleme_yerel_yolda_sorar(cal, sentence):
    reply = cal.respond("k", sentence)
    _clean(reply)
    assert reply.kind == "ask" and "ne" in reply.text.lower(), reply.text


@pytest.mark.parametrize("sentence", ["yarın rapor yazsana", "bloga yazı yaz", "yarın süt al",
                                      "listeye süt ekle", "doktor randevusunu takvime ekledin mi"])
def test_takvim_disi_yaz_koy_al_yakalanmaz(cal, sentence):
    assert cal.respond("k", sentence) is None


# 3) konu sızıntısı: önceki integral cevabındaki genel sözcük ("alanı", "hesaplar") konuyu taşımaz
INTEGRAL = (("integral nedir", "İntegral, eğrinin altında kalan alanı hesaplar. İstersen bir integral örneği çözelim."),)


@pytest.mark.parametrize("sentence", ["elektrik alanı anlat", "elektrik alan nasıl hesaplanır",
                                      "elektrik alan nedir", "elektrik alanını açıkla", "manyetik alan nasıl bulunur"])
def test_yeni_konu_eski_konuyu_tasimaz(sentence):
    assert _topic_cut(sentence, INTEGRAL)


def test_ayni_konu_suruyor():
    assert not _topic_cut("integrali daha basit anlat", INTEGRAL)


# ---- Gemini bulguları (çalıştırılarak doğrulandı) ----
def _pending_payloads(cal, reply):
    return [a["payload"] for a in cal.store.approvals() if reply and a["id"] in reply.pending_approvals]


# G1) al/koy/yaz yalnız nesnenin kendisi etkinlikse takvim işidir
@pytest.mark.parametrize("sentence", ["yarın 14:00'te kitabı masaya koy", "yarın 19:00'da maçtan önce süt al",
                                      "yarın 15:00'te sunum metni yazsana"])
def test_g1_etkinlik_olmayan_nesne_onay_acmaz(cal, sentence):
    assert cal.respond("k", sentence) is None


# G2) sayı saat değilse (kat 2'de, 12.50 tutar) saat uydurulmaz, sorulur
@pytest.mark.parametrize("sentence", ["yarın kat 2'de toplantı ekle", "yarın 12.50 su faturası ödemesi ekle"])
def test_g2_saat_uydurulmaz(cal, sentence):
    reply = cal.respond("k", sentence)
    assert reply.kind == "ask" and "saat kaçta" in reply.text and "11.12.2026" in reply.text, reply.text
    assert reply.pending_approvals == []


# G3) örnek eşleşmesi yalnız takvim/program içindir; iki sıra da tanınır
def test_g3_ornek_python_programi_takvim_degil(cal):
    assert cal.respond("k", "örnek bir python programı yaz") is None


@pytest.mark.parametrize("sentence", ["haftalık takvim örneği ver", "çalışma programı örneği göster"])
def test_g3_ornek_ters_sira(cal, sentence):
    reply = cal.respond("k", sentence)
    _clean(reply)
    assert "takvimine yazmadım" in reply.text.lower()


# G4) erteleme/taşıma hedef (son) tarihi kullanır
@pytest.mark.parametrize("sentence, day, title", [
    ("bugünkü toplantıyı yarın 15:00'e ertele", "2026-12-11T15:00", "toplantı"),
    ("cuma günkü dersi pazartesiye 10:00'a taşı", "2026-12-14T10:00", "ders"),
])
def test_g4_tasima_hedef_tarih(cal, sentence, day, title):
    reply = cal.respond("k", sentence)
    p = _pending_payloads(cal, reply)
    assert len(p) == 1 and p[0]["start"].startswith(day) and p[0]["summary"].lower().startswith(title), (reply.text, p)


# G5) bugün geçmiş saate taslak açılmaz, sorulur; "on iki gün sonra" = +12
def test_g5_bugun_gecmis_saat_sorulur(cal):
    assert cal.respond("z", "bugün toplantı ekle").kind == "ask"
    reply = cal.respond("z", "08:00")
    assert reply.kind == "ask" and "geçti" in reply.text and reply.pending_approvals == [], reply.text
    assert cal.respond("y", "bugün 08:00'de toplantı ekle").pending_approvals == []
    later = cal.respond("z", "18:00")
    assert len(_pending_payloads(cal, later)) == 1, later.text


def test_g5_on_iki_gun_sonra(cal):
    reply = cal.respond("k", "on iki gün sonra sınav ekle")
    assert "22.12.2026" in reply.text and "“sınav”" in reply.text, reply.text


# G6) eksik çekimler
@pytest.mark.parametrize("sentence, day", [
    ("yarın sınavı not eder misin", "11.12.2026"), ("yarın quizi alabilir misin", "11.12.2026"),
    ("quizi yarına taşıyabilir misin", "11.12.2026"), ("toplantıyı yarına erteleyebilir misin", "11.12.2026"),
])
def test_g6_eksik_cekimler(cal, sentence, day):
    reply = cal.respond("k", sentence)
    assert reply is not None and reply.kind == "ask" and day in reply.text, sentence


# G7) konu kesme: dolgu sözcükleri ortak kök sayılmaz; "daha basit anlat", "bu konuyu" geriye gönderir
def test_g7_dolgu_sozcuk_konu_tasimaz():
    assert _topic_cut("bana olasılık nedir anlat", [("bana son mailleri özetle", "3 mail var")])
    assert _topic_cut("lütfen olasılık nedir anlat", [("lütfen son mailleri özetle", "3 mail var")])


@pytest.mark.parametrize("sentence", ["daha basit anlat", "bu konuyu açıkla", "biraz daha detaylı anlat"])
def test_g7_geri_gonderme_konuyu_surdurur(sentence):
    assert not _topic_cut(sentence, [("türev nedir", "Türev ...")])
