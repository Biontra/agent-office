"""Sohbette fizik partneri yalnız "/fizik" komutuyla açılır; düz cümleler normal sekreter yoluna gider."""
import pytest

from office.handoff import wants_handoff
from tests.test_physics_partner import Models, office, run, sessions, turn  # noqa: F401  (office = fixture)


@pytest.mark.parametrize("s", ["/fizik", "/fizik selam", "  /fizik selam", "/FİZİK selam", "/Fizik\nselam"])
def test_komut_devri_acar(s):
    assert wants_handoff(s)


@pytest.mark.parametrize("s", ["fizik", "fizikçi", "fizik ödevim ne zaman?", "Fizik çalışalım", "bu /fizik değil",
                               "/fizikçi", "/fiziks x", "FENS111 warm-up", "Fizik partneri: selam", ""])
def test_duz_cumle_devri_acmaz(s):
    assert not wants_handoff(s)


def test_fizik_odevim_ne_zaman_devri_acmaz(office):
    models = Models([], plan=None)
    reply = run(office, "fizik ödevim ne zaman?", models)
    assert "physics" not in models.kinds() and models.kinds()[0] == "plan"
    assert sessions(office).active_session() is None
    assert [o.agent for o in reply.outputs][0] == "project-watch"


def test_komut_oneki_atilir_kalan_konu_olur(office):
    models = Models([turn("Bunu nasıl biliyoruz?")])
    reply = run(office, "  /Fizik Dünya dönüyor çünkü gün doğuyor", models)
    kind, user = models.calls[0]
    assert kind == "physics" and "Dünya dönüyor çünkü gün doğuyor" in user and "/fizik" not in user.lower()
    assert models.kinds() == ["physics"] and reply.text == "Bunu nasıl biliyoruz?"
    active = sessions(office).active_session()
    assert active["state"]["konu"] == "Dünya dönüyor çünkü gün doğuyor"


def test_yalniz_komut_hazir_soru_doner_model_yok(office):
    models = Models([])
    reply = run(office, "/fizik", models)
    assert reply.text == "Bu fikrini neye dayanarak söylüyorsun?" and models.calls == []
    assert sessions(office).active_session()["agent"] == "physics-partner"


def test_acik_oturumda_sonraki_mesaj_komutsuz_surer(office):
    run(office, "/fizik Dünya dönüyor", Models([turn("Neye dayanıyorsun?")]))
    models = Models([turn("Peki nasıl ayırırdın?")])
    reply = run(office, "Gece gündüz bundan olur", models)
    assert models.kinds() == ["physics"] and reply.text == "Peki nasıl ayırırdın?"


# --- madde 7: önek her durumda soyulur; "/fizik bitir" oturum açmaz; ":" ve "," sonrası kabul ---------
@pytest.mark.parametrize("s", ["/fizik: Dünya dönüyor", "/fizik, Dünya dönüyor", "/fizik:Dünya dönüyor",
                               "/FİZİK , Dünya dönüyor"])
def test_iki_nokta_ve_virgul_sonrasi_acar(s):
    from office.handoff import command_rest
    assert wants_handoff(s) and command_rest(s) == "Dünya dönüyor"


def test_iki_nokta_ile_acilan_oturum_konusu_temiz(office):
    models = Models([turn("Neye dayanıyorsun?")])
    run(office, "/fizik: Dünya dönüyor", models)
    assert sessions(office).active_session()["state"]["konu"] == "Dünya dönüyor"
    assert "/fizik" not in models.calls[0][1].lower()


def test_acik_oturumda_fizik_bitir_kapatir(office):
    run(office, "/fizik Dünya dönüyor", Models([turn("Neye dayanıyorsun?")]))
    models = Models([])
    reply = run(office, "/fizik bitir", models)
    assert models.calls == [] and "Kendi cümlenle iddian" in reply.text
    assert sessions(office).active_session() is None


def test_acik_oturumda_komutlu_cumlenin_oneki_soyulur(office):
    run(office, "/fizik Dünya dönüyor", Models([turn("Neye dayanıyorsun?")]))
    models = Models([turn("Peki nasıl ayırırdın?")])
    run(office, "/fizik Gece gündüz bundan olur", models)
    kind, user = models.calls[0]
    assert kind == "physics" and "Gece gündüz bundan olur" in user and "/fizik" not in user.lower()


def test_acik_oturumda_ciplak_komut_modele_gitmez(office):
    run(office, "/fizik Dünya dönüyor", Models([turn("Neye dayanıyorsun?")]))
    models = Models([])
    reply = run(office, "/fizik", models)
    assert models.calls == [] and reply.text == "Bu fikrini neye dayanarak söylüyorsun?"
    assert sessions(office).active_session()["agent"] == "physics-partner"


def test_oturum_yokken_fizik_bitir_oturum_acmaz(office):
    models = Models([])
    reply = run(office, "/fizik bitir", models)
    assert models.calls == [] and "oturum" in reply.text.lower()
    db = sessions(office)
    assert db.active_session() is None and db.suspended_session("physics-partner") is None
    import sqlite3
    with sqlite3.connect(office / "memory/office.db") as c:
        assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0


def test_fizikci_yine_acmaz(office):
    models = Models([], plan=None)
    run(office, "/fizikçi: selam", models)
    assert "physics" not in models.kinds() and sessions(office).active_session() is None
