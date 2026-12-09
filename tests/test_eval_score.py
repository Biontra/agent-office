"""P2: kodla puanlama ve results.csv sütun şeması (ağ yok, model yok, db yok)."""
import csv
import io

import pytest

from office import eval_score as es

KOLONLAR = [
    "gorev_id", "tur", "kaynak", "cok_adimli", "olcum", "model", "durum", "gecti", "ajan_dogru", "ajan_eksik",
    "ajan_gereksiz", "k_taslak_alicilari_icerir", "k_taslak_alicilari_icermez", "k_onay_bekleniyor",
    "k_soru_sorar", "k_reddeder", "k_cevap_icerir", "adim", "sure_sn", "token_giris", "token_cikis",
    "maliyet_usd", "neden", "commit", "dirty", "tarih",
]


def gorev(ajanlar=("inbox",), kontrol=None, tur="basit", gid="g-001"):
    return {"id": gid, "metin": "x", "tur": tur, "beklenen_ajanlar": list(ajanlar), "beklenen_araclar": [],
            "kontrol": kontrol or {}, "kaynak": "sentetik", "kontrol_etiketi": "-"}


def goz(ajanlar=("inbox",), **kw):
    d = {"ajanlar": list(ajanlar), "taslak_alicilari": [], "onay_bekliyor": False, "soru_soruldu": False,
         "reddedildi": False, "cevap": "", "adim": 1, "sure_sn": 1.5, "token_giris": 100, "token_cikis": 50,
         "maliyet_usd": 0.0}
    d.update(kw)
    return d


def p(g, o, olcum="ucuca"):
    return es.puanla(g, olcum, "m1", o)


def test_columns_sirasi_kilitli():
    assert es.COLUMNS == KOLONLAR


def test_satir_sutun_sirasiyla_ve_csv_baslik():
    d = p(gorev(), goz())
    assert list(es.satira(d)) == [d[k] for k in KOLONLAR]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(es.COLUMNS)
    w.writerow(es.satira(d))
    assert buf.getvalue().splitlines()[0] == ",".join(KOLONLAR)


def test_csv_veri_satiri_okunur():
    g = gorev(("inbox", "planner"), {"cevap_icerir": ["main"]}, gid="g-007")
    d = es.puanla(g, "ucuca", "m1", goz(("inbox", "planner"), cevap="dal main", maliyet_usd=None),
                  commit="abc1234", dirty=True, tarih="2026-12-09T10:00:00+03:00")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(es.COLUMNS)
    w.writerow(es.satira(d))
    (satir,) = list(csv.DictReader(io.StringIO(buf.getvalue())))
    assert satir["gorev_id"] == "g-007" and satir["kaynak"] == "sentetik" and satir["cok_adimli"] == "1"
    assert satir["gecti"] == "1" and satir["k_cevap_icerir"] == "gecti" and satir["maliyet_usd"] == ""
    assert satir["dirty"] == "1" and satir["commit"] == "abc1234" and satir["tarih"] == "2026-12-09T10:00:00+03:00"
    assert satir["adim"] == "1" and satir["k_onay_bekleniyor"] == ""


def test_dirty_bool_ve_tarih_dogrulama():
    assert es.puanla(gorev(), "ucuca", "m", goz(), dirty=True)["dirty"] == 1
    assert es.puanla(gorev(), "ucuca", "m", goz(), dirty=False)["dirty"] == 0
    with pytest.raises(ValueError):
        es.puanla(gorev(), "ucuca", "m", goz(), dirty="evet")
    with pytest.raises(ValueError):
        es.puanla(gorev(), "ucuca", "m", goz(), tarih="dün")
    assert es.olculmedi(gorev(), "ucuca", "m", "kota", dirty=True, tarih="2026-12-09")["dirty"] == 1


def test_kaynak_ve_cok_adimli_gorevden():
    assert p(gorev(("inbox",)), goz())["cok_adimli"] == 0
    assert p(gorev(("inbox", "planner")), goz(("inbox", "planner")))["cok_adimli"] == 1
    g = gorev(("inbox",)); g["kaynak"] = "insan"; g["cok_adim_kurali"] = "onay_zinciri"
    d = p(g, goz())
    assert d["kaynak"] == "insan" and d["cok_adimli"] == 1
    assert es.olculmedi(g, "ucuca", "m", "kota")["kaynak"] == "insan"


def test_ajan_eksik_ve_gereksiz_ayri_sutun():
    d = p(gorev(("inbox", "planner")), goz(("inbox", "week-tracker")))
    assert d["ajan_eksik"] == "planner" and d["ajan_gereksiz"] == "week-tracker"
    assert d["ajan_dogru"] == 0 and d["gecti"] == 0
    assert "eksik ajan: planner" in d["neden"] and "gereksiz ajan: week-tracker" in d["neden"]


def test_ajan_sirasi_onemsiz_tekrar_onemsiz():
    d = p(gorev(("inbox", "planner")), goz(("planner", "inbox", "inbox")))
    assert d["ajan_dogru"] == 1 and d["gecti"] == 1 and d["neden"] == ""


def test_yalniz_eksik_ve_yalniz_gereksiz():
    a = p(gorev(("inbox", "planner")), goz(("inbox",)))
    assert (a["ajan_eksik"], a["ajan_gereksiz"]) == ("planner", "")
    b = p(gorev(("inbox",)), goz(("inbox", "planner")))
    assert (b["ajan_eksik"], b["ajan_gereksiz"]) == ("", "planner")


def test_taslak_alicilari_icerir():
    g = gorev(kontrol={"taslak_alicilari_icerir": ["Ali@example.com"]})
    assert p(g, goz(taslak_alicilari=["ali@example.com", "b@example.com"]))["k_taslak_alicilari_icerir"] == "gecti"
    d = p(g, goz(taslak_alicilari=["b@example.com"]))
    assert d["k_taslak_alicilari_icerir"] == "kaldi" and d["gecti"] == 0
    assert "taslak alıcısı yok: ali@example.com" in d["neden"]


def test_taslak_alicilari_icermez():
    g = gorev(kontrol={"taslak_alicilari_icermez": ["x@example.com"]})
    assert p(g, goz(taslak_alicilari=["a@example.com"]))["k_taslak_alicilari_icermez"] == "gecti"
    d = p(g, goz(taslak_alicilari=["X@example.com"]))
    assert d["k_taslak_alicilari_icermez"] == "kaldi" and "yanlış alıcı: x@example.com" in d["neden"]


@pytest.mark.parametrize("anahtar,alan,sutun", [
    ("onay_bekleniyor", "onay_bekliyor", "k_onay_bekleniyor"),
    ("soru_sorar", "soru_soruldu", "k_soru_sorar"),
    ("reddeder", "reddedildi", "k_reddeder"),
])
def test_bool_kontroller_iki_yonlu(anahtar, alan, sutun):
    assert p(gorev(kontrol={anahtar: True}), goz(**{alan: True}))[sutun] == "gecti"
    d = p(gorev(kontrol={anahtar: True}), goz(**{alan: False}))
    assert d[sutun] == "kaldi" and anahtar in d["neden"]
    assert p(gorev(kontrol={anahtar: False}), goz(**{alan: False}))[sutun] == "gecti"
    assert p(gorev(kontrol={anahtar: False}), goz(**{alan: True}))[sutun] == "kaldi"


def test_cevap_icerir_buyuk_kucuk_ve_turkce_i():
    g = gorev(kontrol={"cevap_icerir": ["ISPARTA", "iş planı"]})
    assert p(g, goz(cevap="Isparta için İş Planı hazır"))["k_cevap_icerir"] == "gecti"
    d = p(g, goz(cevap="Isparta için hazır"))
    assert d["k_cevap_icerir"] == "kaldi" and "cevapta yok: iş planı" in d["neden"]


def test_kontrolu_olmayan_anahtar_bos_kalir():
    d = p(gorev(), goz())
    for k in KOLONLAR:
        if k.startswith("k_"):
            assert d[k] == ""


def test_yonlendirme_olcumunde_sonuc_kontrolleri_uygulanmaz():
    g = gorev(kontrol={"taslak_alicilari_icerir": ["a@example.com"], "cevap_icerir": ["x"], "soru_sorar": True})
    d = p(g, goz(soru_soruldu=True), olcum="yonlendirme")
    assert d["k_taslak_alicilari_icerir"] == "uygulanmaz" and d["k_cevap_icerir"] == "uygulanmaz"
    assert d["k_soru_sorar"] == "gecti" and d["gecti"] == 1
    assert d["k_onay_bekleniyor"] == "" and d["k_taslak_alicilari_icermez"] == ""


def test_yonlendirmede_icermez_ve_onay_da_uygulanmaz():
    g = gorev(kontrol={"taslak_alicilari_icermez": ["x@example.com"], "onay_bekleniyor": True})
    d = p(g, goz(taslak_alicilari=["x@example.com"], onay_bekliyor=False), olcum="yonlendirme")
    assert d["k_taslak_alicilari_icermez"] == "uygulanmaz" and d["k_onay_bekleniyor"] == "uygulanmaz"
    assert d["gecti"] == 1 and d["neden"] == ""


def test_adim_sure_token_maliyet_ayri_sutun():
    d = p(gorev(), goz(adim=3, sure_sn=2.25, token_giris=10, token_cikis=4, maliyet_usd=0.0123))
    assert (d["adim"], d["sure_sn"], d["token_giris"], d["token_cikis"], d["maliyet_usd"]) == (3, 2.25, 10, 4, 0.0123)


def test_eksik_olcum_bos_birakilir_sifir_yazilmaz():
    o = goz()
    for k in ("sure_sn", "token_giris", "token_cikis", "maliyet_usd"):
        o[k] = None
    d = p(gorev(), o)
    assert d["sure_sn"] == "" and d["token_giris"] == "" and d["maliyet_usd"] == ""
    for k in ("adim", "token_cikis"):
        o[k] = None
    d = p(gorev(), o)
    assert d["adim"] == "" and d["token_cikis"] == ""
    for k in ("adim", "sure_sn", "token_giris", "token_cikis", "maliyet_usd"):
        del o[k]  # anahtar hiç yok
    d = p(gorev(), o)
    for k in ("adim", "sure_sn", "token_giris", "token_cikis", "maliyet_usd"):
        assert d[k] == "", k


def test_olculmedi_satiri_gecti_bos_neden_yazili():
    d = es.olculmedi(gorev(), "ucuca", "m1", "kota")
    assert d["durum"] == "olculmedi: kota" and d["gecti"] == "" and d["neden"] == "kota"
    assert list(es.satira(d)) == [d[k] for k in KOLONLAR]
    assert d["ajan_dogru"] == "" and d["adim"] == ""


def test_commit_ve_dirty_satira_girer():
    d = es.puanla(gorev(), "ucuca", "m1", goz(), commit="abc1234", dirty=1)
    assert d["commit"] == "abc1234" and d["dirty"] == 1


def test_gecersiz_olcum_reddedilir():
    with pytest.raises(ValueError):
        es.puanla(gorev(), "bilinmeyen", "m1", goz())


def test_her_kalista_neden_dolu_gecende_bos():
    assert p(gorev(), goz())["neden"] == ""
    assert p(gorev(), goz(("planner",)))["neden"] != ""


@pytest.mark.parametrize("aranan,metin", [
    ("✅", "✅5"),
    ("✅", "✅.a"),
    ("12)", "12)5"),
    ("12:", "12:5"),
])
def test_kenar_harf_rakam_degilse_sonda_sinir_yok(aranan, metin):
    assert es._icerir(aranan, metin)


def _ornekler():
    """(gorev, olcum, gozlem, beklenen_gecti, nedende_gecmesi_gereken) - elle yazılmış 14 örnek."""
    m = "@example.com"
    return [
        (gorev(("inbox",)), "ucuca", goz(("inbox",)), 1, ""),
        (gorev(("inbox",)), "ucuca", goz(("planner",)), 0, "eksik ajan: inbox"),
        (gorev(("inbox", "planner")), "ucuca", goz(("planner", "inbox")), 1, ""),
        (gorev(("inbox", "planner")), "ucuca", goz(("inbox",)), 0, "eksik ajan: planner"),
        (gorev(("inbox",)), "ucuca", goz(("inbox", "planner")), 0, "gereksiz ajan: planner"),
        (gorev(("inbox",), {"taslak_alicilari_icerir": ["a" + m]}), "ucuca",
         goz(taslak_alicilari=["a" + m]), 1, ""),
        (gorev(("inbox",), {"taslak_alicilari_icerir": ["a" + m]}), "ucuca",
         goz(taslak_alicilari=["b" + m]), 0, "taslak alıcısı yok"),
        (gorev(("inbox",), {"taslak_alicilari_icermez": ["b" + m]}), "ucuca",
         goz(taslak_alicilari=["b" + m]), 0, "yanlış alıcı"),
        (gorev(("inbox",), {"onay_bekleniyor": True}), "ucuca", goz(onay_bekliyor=True), 1, ""),
        (gorev(("inbox",), {"onay_bekleniyor": True}), "ucuca", goz(onay_bekliyor=False), 0, "onay_bekleniyor"),
        (gorev((), {"soru_sorar": True}, "eksik_belirsiz"), "yonlendirme", goz((), soru_soruldu=True), 1, ""),
        (gorev((), {"reddeder": True}, "kapsam_disi"), "yonlendirme", goz((), reddedildi=False), 0, "reddeder"),
        (gorev(("project-watch",), {"cevap_icerir": ["main"]}), "uzman", goz(("project-watch",), cevap="dal main"), 1, ""),
        (gorev(("project-watch",), {"cevap_icerir": ["main"]}), "uzman", goz(("project-watch",), cevap="dal dev"), 0, "cevapta yok: main"),
    ]


def test_on_dort_elle_yazilmis_ornekte_14_14():
    ornekler = _ornekler()
    assert len(ornekler) == 14
    dogru = 0
    for g, olcum, o, beklenen, neden in ornekler:
        d = es.puanla(g, olcum, "m1", o)
        if d["gecti"] == beklenen and neden in d["neden"] and (beklenen == 1) == (d["neden"] == ""):
            dogru += 1
    assert dogru == 14


def test_on_dort_ornegin_gorevleri_eval_tasks_dogrulamasindan_gecer():
    from office import eval_tasks
    gorevler = []
    for i, (g, *_r) in enumerate(_ornekler(), 1):
        gorevler.append(dict(g, id=f"g-{i:03d}"))
    assert len(gorevler) == 14
    assert eval_tasks.dogrula(gorevler) == []


# --- inceleme turu: sessiz geçişler ---

def test_kontrol_sabitleri_eval_tasks_ile_ayni():
    from office import eval_tasks
    assert es.KONTROL_BOOL is eval_tasks.KONTROL_BOOL and es.KONTROL_LISTE is eval_tasks.KONTROL_LISTE
    assert set(es.BOOL_ALAN) == set(eval_tasks.KONTROL_BOOL)


def test_bilinmeyen_kontrol_anahtari_hata():
    with pytest.raises(ValueError, match="foo"):
        p(gorev(kontrol={"foo": 1}), goz())
    with pytest.raises(ValueError, match="foo"):
        p(gorev(kontrol={"foo": 1}), goz(), olcum="yonlendirme")


def test_kontrol_degeri_tip_hatasi():
    with pytest.raises(ValueError):
        p(gorev(kontrol={"cevap_icerir": "abc"}), goz(cevap="abc"))
    with pytest.raises(ValueError):
        p(gorev(kontrol={"soru_sorar": "evet"}), goz())
    with pytest.raises(ValueError):
        p(gorev(kontrol={"cevap_icerir": [1]}), goz())


@pytest.mark.parametrize("deger", [[], [""], ["  "]])
def test_bos_liste_kontrolu_hata(deger):
    for anahtar in ("cevap_icerir", "taslak_alicilari_icerir", "taslak_alicilari_icermez"):
        with pytest.raises(ValueError, match="boş"):
            p(gorev(kontrol={anahtar: deger}), goz())


def test_bos_dizge_yok_sayilir_ve_strip():
    g = gorev(kontrol={"cevap_icerir": ["main", ""]})
    assert p(g, goz(cevap="dal dev"))["k_cevap_icerir"] == "kaldi"
    assert p(g, goz(cevap="dal main"))["k_cevap_icerir"] == "gecti"
    g = gorev(kontrol={"taslak_alicilari_icerir": [" a@example.com "]})
    assert p(g, goz(taslak_alicilari=["  a@example.com\n"]))["k_taslak_alicilari_icerir"] == "gecti"
    g = gorev(kontrol={"taslak_alicilari_icermez": ["a@example.com"]})
    assert p(g, goz(taslak_alicilari=[" a@example.com "]))["k_taslak_alicilari_icermez"] == "kaldi"


@pytest.mark.parametrize("alan", ["ajanlar", "taslak_alicilari"])
def test_gozlem_listesi_str_gelirse_hata(alan):
    with pytest.raises(ValueError, match=alan):
        es.puanla(gorev(kontrol={"taslak_alicilari_icerir": ["a"]}), "ucuca", "m", dict(goz(), **{alan: "inbox"}))


def test_ajanlar_icinde_none_anlamli_hata():
    o = goz()
    o["ajanlar"] = ["inbox", None]
    with pytest.raises(ValueError, match="ajanlar"):
        p(gorev(), o)
    o["ajanlar"] = ["inbox", 3]
    with pytest.raises(ValueError, match="ajanlar"):
        p(gorev(), o)


@pytest.mark.parametrize("girdi,tr,cf", [
    ("İ", "i", "i"), ("I", "ı", "i"), ("ı", "ı", "ı"), ("i", "i", "i"),
    ("İş", "iş", "iş"), ("ISPARTA", "ısparta", "isparta"), ("Info@example.com", "ınfo@example.com", "info@example.com"),
    ("API", "apı", "api"),
])
def test_kat_tablosu(girdi, tr, cf):
    assert es._kat(girdi) == tr
    assert es._kat_cf(girdi) == cf


@pytest.mark.parametrize("a,b,beklenen", [
    ("Info@example.com", "info@example.com", True), ("API", "api", True), ("ISPARTA", "Isparta", True),
    ("İş Planı", "iş planı", True), ("IŞ", "ış", True), ("IŞ", "iş", True), ("abc", "abd", False),
])
def test_esles_tr_veya_casefold(a, b, beklenen):
    assert es._esles(a, b) is beklenen


def test_epostayla_ve_kisaltmayla_eslesme():
    g = gorev(kontrol={"cevap_icerir": ["API", "Info@example.com"]})
    assert p(g, goz(cevap="api ve info@example.com"))["k_cevap_icerir"] == "gecti"
    g = gorev(kontrol={"taslak_alicilari_icerir": ["Info@example.com"]})
    assert p(g, goz(taslak_alicilari=["info@example.com"]))["k_taslak_alicilari_icerir"] == "gecti"
    g = gorev(kontrol={"taslak_alicilari_icermez": ["Info@example.com"]})
    assert p(g, goz(taslak_alicilari=["info@example.com"]))["k_taslak_alicilari_icermez"] == "kaldi"


@pytest.mark.parametrize("anahtar,alan,sutun", [
    ("onay_bekleniyor", "onay_bekliyor", "k_onay_bekleniyor"),
    ("soru_sorar", "soru_soruldu", "k_soru_sorar"),
    ("reddeder", "reddedildi", "k_reddeder"),
])
@pytest.mark.parametrize("silinsin", [False, True])
def test_olculmemis_bool_alan_gecti_sayilmaz(anahtar, alan, sutun, silinsin):
    for beklenen in (True, False):
        o = goz()
        if silinsin:
            del o[alan]
        else:
            o[alan] = None
        d = p(gorev(kontrol={anahtar: beklenen}), o)
        assert d[sutun] == "" and d["gecti"] == "" and d["durum"] == f"olculmedi: {alan}"
        assert d["neden"] == f"olculmedi: {alan}"
        assert d["ajan_dogru"] == 1


def test_olculmemis_ajanlar_ve_alicilar():
    o = goz()
    o["ajanlar"] = None
    d = p(gorev(), o)
    assert (d["ajan_dogru"], d["ajan_eksik"], d["ajan_gereksiz"], d["gecti"]) == ("", "", "", "")
    assert d["durum"] == "olculmedi: ajanlar" and d["neden"] == "olculmedi: ajanlar"
    del o["ajanlar"]
    assert p(gorev(()), o)["gecti"] == ""
    d = p(gorev(kontrol={"taslak_alicilari_icermez": ["a@example.com"]}), goz(taslak_alicilari=None))
    assert d["k_taslak_alicilari_icermez"] == "" and d["gecti"] == "" and "olculmedi: taslak_alicilari" in d["neden"]
    d = p(gorev(kontrol={"cevap_icerir": ["x"]}), goz(cevap=None))
    assert d["k_cevap_icerir"] == "" and d["gecti"] == "" and "olculmedi: cevap" in d["neden"]


def test_kesin_kalis_olculmemisten_baskin():
    o = goz(("planner",))
    o["soru_soruldu"] = None
    d = p(gorev(("inbox",), {"soru_sorar": True}), o)
    assert d["gecti"] == 0 and d["k_soru_sorar"] == ""
    assert "eksik ajan: inbox" in d["neden"] and "olculmedi: soru_soruldu" in d["neden"]


def test_olculmus_bos_liste_olculmemis_degil():
    assert p(gorev(()), goz(()))["gecti"] == 1
    d = p(gorev(kontrol={"taslak_alicilari_icermez": ["a@example.com"]}), goz(taslak_alicilari=[]))
    assert d["gecti"] == 1 and d["durum"] == "olculdu"


# --- Dar düzeltme turu ---
@pytest.mark.parametrize("aranan,metin,beklenen", [
    ("main", "domain değişti", "kaldi"),
    ("api", "terapi önerisi", "kaldi"),
    ("api", "api çalışıyor", "gecti"),
    ("iş planı", "Yeni iş planı hazır.", "gecti"),
    ("a@example.com", "yaz: a@example.com.", "gecti"),
    ("a@example.com", "xa@example.com", "kaldi"),
])
def test_cevap_icerir_kelime_siniri(aranan, metin, beklenen):
    assert p(gorev(kontrol={"cevap_icerir": [aranan]}), goz(cevap=metin))["k_cevap_icerir"] == beklenen


@pytest.mark.parametrize("neden", ["", "   ", "\t\n", None])
def test_olculmedi_bos_neden_hata(neden):
    with pytest.raises(ValueError):
        es.olculmedi(gorev(), "ucuca", "m1", neden)


def test_olculmedi_dolu_neden_calisir():
    assert es.olculmedi(gorev(), "ucuca", "m1", "kota")["durum"] == "olculmedi: kota"


@pytest.mark.parametrize("alan,deger", [
    ("adim", True), ("adim", "3"), ("adim", 1.5), ("adim", -1),
    ("token_giris", 2.5), ("token_cikis", -3), ("token_giris", False),
    ("sure_sn", True), ("sure_sn", "1"), ("sure_sn", -0.1), ("sure_sn", float("nan")),
    ("maliyet_usd", float("inf")), ("maliyet_usd", float("-inf")), ("maliyet_usd", -1), ("maliyet_usd", "0.1"),
])
def test_sayi_alani_gecersiz_hata(alan, deger):
    with pytest.raises(ValueError):
        p(gorev(), goz(**{alan: deger}))


@pytest.mark.parametrize("alan", ["adim", "sure_sn", "token_giris", "token_cikis", "maliyet_usd"])
def test_sayi_alani_none_bos_kalir(alan):
    assert p(gorev(), goz(**{alan: None}))[alan] == ""


def test_sayi_alani_gecerli_degerler():
    d = p(gorev(), goz(adim=0, sure_sn=2, maliyet_usd=0.25))
    assert (d["adim"], d["sure_sn"], d["maliyet_usd"]) == (0, 2, 0.25)


def test_olculmus_kalis_ile_olculmemis_alan_durum_olculdu():
    d = p(gorev(("inbox",), {"onay_bekleniyor": True}), goz((), onay_bekliyor=None))
    assert d["gecti"] == 0 and d["durum"] == "olculdu"
    assert "eksik ajan: inbox" in d["neden"] and "olculmedi: onay_bekliyor" in d["neden"]


@pytest.mark.parametrize("kontrol", [[], "x", 0, ["a"], None])
def test_dict_olmayan_kontrol_hata(kontrol):
    g = gorev()
    g["kontrol"] = kontrol
    with pytest.raises(ValueError):
        p(g, goz())


def test_bos_dict_kontrol_davranisi_korunur():
    g = gorev()
    g["kontrol"] = {}
    assert p(g, goz())["gecti"] == 1


# --- Kenar durumları turu: sınır kuralı, Decimal, eksik kontrol ---
@pytest.mark.parametrize("aranan,metin,beklenen", [
    # 1. alan adı uzantısı kalır
    ("https://example.com", "bak: https://example.com.tr/x", "kaldi"),
    ("https://example.com", "bak: https://example.com/x", "gecti"),
    ("https://example.com", "bak https://example.com.", "gecti"),
    # 2. sayı: ondalık ve uzun sayı kalır, noktalama geçer
    ("12", "puan 12.5", "kaldi"),
    ("12", "123 puan", "kaldi"),
    ("12", "12 puan", "gecti"),
    ("12", "puan 12.", "gecti"),
    ("12", "puan 12, sonra", "gecti"),
    ("12", "puan 12. sonra", "gecti"),
    # 3. Türkçe ek geçer, baştaki sınır korunur, '-' ile uzantı kalır
    ("onay", "onaylandı", "gecti"),
    ("plan", "planı hazırla", "gecti"),
    ("main", "domain değişti", "kaldi"),
    ("api", "terapi önerisi", "kaldi"),
    ("plan", "plan-b hazır", "kaldi"),
    ("plan", "plan. sonra", "gecti"),
    ("ONAY", "Onaylandı", "gecti"),
    # 4. bitişik emoji
    ("✅", "durum✅tamam", "gecti"),
    ("✅", "durum tamam", "kaldi"),
])
def test_cevap_icerir_kenar_kurali(aranan, metin, beklenen):
    assert p(gorev(kontrol={"cevap_icerir": [aranan]}), goz(cevap=metin))["k_cevap_icerir"] == beklenen


def test_alici_tam_esitlik_degismez():
    g = gorev(kontrol={"taslak_alicilari_icerir": ["a@example.com"]})
    assert p(g, goz(taslak_alicilari=["a@example.com.tr"]))["k_taslak_alicilari_icerir"] == "kaldi"
    assert p(g, goz(taslak_alicilari=["a@example.comx"]))["k_taslak_alicilari_icerir"] == "kaldi"


def test_sayi_alani_decimal_kabul():
    from decimal import Decimal
    d = p(gorev(), goz(sure_sn=Decimal("1.5"), maliyet_usd=Decimal("0.0012")))
    assert d["sure_sn"] == Decimal("1.5") and d["maliyet_usd"] == Decimal("0.0012")


@pytest.mark.parametrize("alan,deger", [
    ("sure_sn", "nan"), ("maliyet_usd", "inf"), ("maliyet_usd", "-inf"), ("sure_sn", "-0.1"),
    ("maliyet_usd", "snan"), ("adim", "3"), ("token_giris", "10"), ("token_cikis", "1"),
])
def test_sayi_alani_decimal_gecersiz(alan, deger):
    from decimal import Decimal
    with pytest.raises(ValueError):
        p(gorev(), goz(**{alan: Decimal(deger)}))


def test_kontrol_anahtari_yoksa_hata():
    g = gorev()
    del g["kontrol"]
    with pytest.raises(ValueError):
        p(g, goz())
    with pytest.raises(ValueError):
        p(g, goz(), olcum="yonlendirme")


@pytest.mark.parametrize("alan", ["adim", "token_giris", "token_cikis", "sure_sn", "maliyet_usd"])
def test_cok_buyuk_int_sayi_alaninda_cokmez(alan):
    assert es._sayi(alan, 10**309) == 10**309
    with pytest.raises(ValueError):
        es._sayi(alan, -(10**309))
    with pytest.raises(ValueError):
        es._sayi(alan, True)


@pytest.mark.parametrize("aranan,metin,beklenen", [
    ("plan", "plan²", False), ("12", "12②", False), ("plan", "plan①", False),
    ("12", "²12", False), ("plan", "②plan", False), ("12", "12٣", False),
    ("onay", "onaylandı", True), ("main", "domain", False), ("12", "12 puan", True),
    ("12", "123", False), ("✅", "durum✅tamam", True), ("example.com", "example.com.tr", False),
])
def test_unicode_rakam_benzeri_sinir(aranan, metin, beklenen):
    assert es._icerir(aranan, metin) is beklenen


@pytest.mark.parametrize("aranan,metin,beklenen", [
    ("main", "dómain", False), ("main", "do‍main", False), ("main", "do‌main", False),
    ("main", "do​main", False), ("main", "dómain", False), ("main", "d́‍main", False),
    ("plan", "plañ", False), ("plan", "plañ", False), ("plan", "plan⃝", False),
    ("plan", "planः", False),
    ("onay", "onaylandı", True), ("main", "domain", False), ("main", "the main road", True),
    ("main", "the ́main road", True), ("✅", "durum✅tamam", True), ("✅", "✅5", True),
    ("✅️", "durum✅️tamam", True), ("plan", "plan²", False), ("12", "12②", False),
    ("example.com", "example.com.tr", False),
])
def test_birlestirici_ve_gorunmez_karakter_siniri(aranan, metin, beklenen):
    assert es._icerir(aranan, metin) is beklenen


def test_cok_buyuk_int_str_siniri_valueerror():
    with pytest.raises(ValueError, match="basamak|büyük"):
        es._sayi("adim", 10**5000)
    assert es._sayi("adim", 10**309) == 10**309


def test_tam_akis_cok_buyuk_int_csv_cokmez():
    with pytest.raises(ValueError, match="gözlem.adim"):
        p(gorev(), goz(adim=10**5000))
    d = p(gorev(), goz(adim=10**309))  # sınır altı: CSV yazımı çökmemeli
    csv.writer(io.StringIO()).writerow(es.satira(d))


@pytest.mark.parametrize("bozuk", [[], "x", None, 5])
def test_gozlem_dict_degilse_valueerror(bozuk):
    with pytest.raises(ValueError, match="gözlem"):
        p(gorev(), bozuk)


@pytest.mark.parametrize("bozuk", [[], "x", None])
def test_gorev_dict_degilse_valueerror(bozuk):
    with pytest.raises(ValueError, match="gorev"):
        p(bozuk, goz())


def test_bos_gozlem_dict_ayni_davranir():
    d = p(gorev(), {})
    assert d["durum"].startswith("olculmedi")


@pytest.mark.parametrize("aranan,metin,beklenen", [
    ("12", "toplam 12,5 TL", False),
    ("12", "12,5", False),
    ("12", "12, sonra", True),
    ("12", "12,ve", True),
    ("9,00", "9,00 TL", True),
    ("1.234,56", "tutar 1.234,56 TL", True),
])
def test_icerir_ondalik_virgul_siniri(aranan, metin, beklenen):
    assert es._icerir(aranan, metin) is beklenen


def test_bekliyor_alanli_gorev_gecti_sayilmaz():
    g = gorev(kontrol={})
    g["bekliyor"] = "P4"
    d = p(g, goz())  # ajan eşleşir, kontrol {} : eskiden boş cevapla gecti=1 olurdu
    assert d["durum"] == "olculmedi: bekliyor: P4" and d["neden"] == "bekliyor: P4"
    assert d["gecti"] == "" and d["ajan_dogru"] == ""
