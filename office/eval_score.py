"""Plan 3 P2: kodla puanlama ve results.csv sütun şeması. Ağ, model ve db kullanmaz; saf veri.

Gözlem (koşucunun topladığı sözlük): ajanlar, taslak_alicilari, onay_bekliyor, soru_soruldu, reddedildi,
cevap, adim, sure_sn, token_giris, token_cikis, maliyet_usd. Ölçülemeyen sayı None olur ve sütunda boş kalır
(0 yazılmaz). Ölçülemeyen bool/liste alanı (None ya da anahtar yok) "olculmedi: <alan>" olur, False/[] sayılmaz.
Durum değeri ASCII "olculmedi" (plan Türkçe karakterli yazıyor; plan tarafında hizalanacak).
"""
import datetime
import decimal
import math
import re
import unicodedata

from office.eval_tasks import KONTROL_BOOL, KONTROL_LISTE, cok_adimli

COLUMNS = [
    "gorev_id", "tur", "kaynak", "cok_adimli", "olcum", "model", "durum", "gecti", "ajan_dogru", "ajan_eksik",
    "ajan_gereksiz", "k_taslak_alicilari_icerir", "k_taslak_alicilari_icermez", "k_onay_bekleniyor",
    "k_soru_sorar", "k_reddeder", "k_cevap_icerir", "adim", "sure_sn", "token_giris", "token_cikis",
    "maliyet_usd", "neden", "commit", "dirty", "tarih",
]

OLCUMLER = ("yonlendirme", "uzman", "ucuca")
# Yönlendirmede yalnız plan var: taslak, onay ve cevap kontrolleri ölçülemez, "uygulanmaz" yazılır
SONUC_KONTROLLERI = ("taslak_alicilari_icerir", "taslak_alicilari_icermez", "onay_bekleniyor", "cevap_icerir")
BOOL_ALAN = {"onay_bekleniyor": "onay_bekliyor", "soru_sorar": "soru_soruldu", "reddeder": "reddedildi"}
SAYILAR = ("adim", "sure_sn", "token_giris", "token_cikis", "maliyet_usd")
# Liste kontrolünün baktığı gözlem alanı
LISTE_ALAN = {"taslak_alicilari_icerir": "taslak_alicilari", "taslak_alicilari_icermez": "taslak_alicilari",
              "cevap_icerir": "cevap"}


def _kat(s: str) -> str:
    """Türkçe İ/I düzeltmesiyle küçük harf (I -> ı)."""
    return str(s).replace("İ", "i").replace("I", "ı").casefold().replace("i̇", "i")


def _kat_cf(s: str) -> str:
    """Düz casefold (I -> i); İ yine i olur. E-posta ve kısaltmalar (Info@, API) için."""
    return str(s).replace("İ", "i").casefold().replace("i̇", "i")


# Beklenen değerleri tamamen büyük harfle yazma; ı/i ayrımı kaybolur.
def _esles(a: str, b: str) -> bool:
    """Türkçe küçültmede ya da casefold'da eşitse eşleşmiş sayılır."""
    return _kat(a) == _kat(b) or _kat_cf(a) == _kat_cf(b)


_ALNUM = re.compile(r"[^\W_]")  # Unicode harf ya da rakam (alt çizgi hariç)


def _rakamimsi(c: str) -> bool:
    """Rakam benzeri: isdigit ya da isnumeric (² ② gibi \\d dışında kalanlar dahil)."""
    return c.isdigit() or c.isnumeric()


def _harf_rakam(c: str) -> bool:
    return bool(_ALNUM.fullmatch(c)) or _rakamimsi(c)


def _bagli(c: str, sadece_m: bool = False) -> bool:
    """Önceki harfe bağlı karakter: Unicode M (birleştirici işaret) ya da Cf (ZWJ, ZWNJ, sıfır genişlikli boşluk)."""
    k = unicodedata.category(c)
    return k[0] == "M" if sadece_m else (k[0] == "M" or k == "Cf")


def _kelime_var(aranan: str, metin: str) -> bool:
    """Aranan metinde sınır kuralıyla geçiyor mu. Baş: ilk karakter harf/rakamsa önünde harf/rakam benzeri
    olamaz. Son: son karakter harf/rakamsa ardından rakam benzeri (isdigit/isnumeric) gelemez, harf (Türkçe ek)
    gelebilir. Son karakter harf/rakamsa ardından '.'/'-' + harf/rakam gelemez (example.com.tr, 12.5, plan-b).
    Kenar karakteri harf/rakam değilse (emoji, noktalama) o kenarda sınır yok."""
    if not aranan:
        return False
    bas = _harf_rakam(aranan[0])
    son = _harf_rakam(aranan[-1])
    i = metin.find(aranan)
    while i != -1:
        j = i + len(aranan)
        tamam = True
        if bas and i > 0:
            k = i
            while k > 0 and _bagli(metin[k - 1]):  # bağlı işaretler öncekinin parçası, tabana kadar atla
                k -= 1
            if k > 0 and _harf_rakam(metin[k - 1]):
                tamam = False
        if tamam and son and j < len(metin):
            if _bagli(metin[j], sadece_m=True):  # plan -> plañ: son harf değişiyor
                tamam = False
            elif _rakamimsi(metin[j]):
                tamam = False
            elif metin[j] in ".-" and j + 1 < len(metin) and _harf_rakam(metin[j + 1]):
                tamam = False
            elif metin[j] == "," and j + 1 < len(metin) and _rakamimsi(metin[j + 1]):  # 12,5 ondalık
                tamam = False
        if tamam:
            return True
        i = metin.find(aranan, i + 1)
    return False


def _icerir(aranan: str, metin: str) -> bool:
    return _kelime_var(_kat(aranan), _kat(metin)) or _kelime_var(_kat_cf(aranan), _kat_cf(metin))


def _yazi_listesi(v, ad: str) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError(f"{ad} yazı listesi olmalı, gelen: {v!r}")
    return [x.strip() for x in v if x.strip()]


def _kontrol_dogrula(kontrol) -> dict:
    """Bilinmeyen anahtar, yanlış tip ve boş liste ValueError. Liste değerleri strip edilmiş, boşlar atılmış döner."""
    if not isinstance(kontrol, dict):
        raise ValueError("kontrol bir nesne olmalı")
    out = {}
    for anahtar, deger in kontrol.items():
        if anahtar in KONTROL_BOOL:
            if not isinstance(deger, bool):
                raise ValueError(f"kontrol.{anahtar} true/false olmalı, gelen: {deger!r}")
            out[anahtar] = deger
        elif anahtar in KONTROL_LISTE:
            temiz = _yazi_listesi(deger, f"kontrol.{anahtar}")
            if not temiz:
                raise ValueError(f"kontrol.{anahtar} boş (en az bir dolu yazı gerekli)")
            out[anahtar] = temiz
        else:
            raise ValueError(f"bilinmeyen kontrol anahtarı: {anahtar}")
    return out


def _gozlem_listesi(gozlem: dict, alan: str):
    """None/eksik -> None (ölçülmedi); yazı listesi dışı ValueError; öğeler strip, boşlar atılır."""
    v = gozlem.get(alan)
    if v is None:
        return None
    return _yazi_listesi(v, f"gözlem.{alan}")


def _sayi(k: str, v):
    """None geçerli (boş sütun). adim ve token'lar int; sure_sn/maliyet_usd int, float ya da Decimal. bool, negatif, nan, inf hata."""
    if v is None:
        return ""
    tamsayi = k in ("adim", "token_giris", "token_cikis")
    gecerli_tip = int if tamsayi else (int, float, decimal.Decimal)
    if isinstance(v, bool) or not isinstance(v, gecerli_tip):
        raise ValueError(f"gözlem.{k} {'tamsayı' if tamsayi else 'sayı'} olmalı, gelen: {v!r}")
    if isinstance(v, int):
        sonlu = True  # çok büyük int float'a çevrilmez (OverflowError)
        try:
            str(v)  # CSV yazımı str'e çevirir; sys.get_int_max_str_digits sınırını aşan int'i şimdi reddet
        except ValueError:
            raise ValueError(f"gözlem.{k} çok büyük (basamak sınırı aşıldı, yazıya çevrilemiyor)") from None
    else:
        sonlu = v.is_finite() if isinstance(v, decimal.Decimal) else math.isfinite(v)
    if not sonlu or v < 0:
        raise ValueError(f"gözlem.{k} sonlu ve negatif olmayan olmalı, gelen: {v!r}")
    return v


def _meta(dirty, tarih: str) -> tuple[int, str]:
    if isinstance(dirty, bool) or dirty in (0, 1):
        dirty = int(dirty)
    else:
        raise ValueError(f"dirty bool ya da 0/1 olmalı: {dirty!r}")
    if tarih:
        try:
            datetime.datetime.fromisoformat(tarih)
        except (TypeError, ValueError):
            raise ValueError(f"tarih ISO biçiminde olmalı: {tarih!r}") from None
    return dirty, tarih


def _bos_satir(gorev: dict, olcum: str, model: str, commit: str, dirty, tarih: str) -> dict:
    dirty, tarih = _meta(dirty, tarih)
    d = {k: "" for k in COLUMNS}
    d.update(gorev_id=gorev["id"], tur=gorev["tur"], kaynak=gorev["kaynak"], cok_adimli=int(cok_adimli(gorev)),
             olcum=olcum, model=model, commit=commit, dirty=dirty, tarih=tarih)
    return d


def satira(d: dict) -> list:
    """csv satırı: değerler COLUMNS sırasında."""
    return [d[k] for k in COLUMNS]


def olculmedi(gorev: dict, olcum: str, model: str, neden: str, commit: str = "", dirty=0, tarih: str = "") -> dict:
    if olcum not in OLCUMLER:
        raise ValueError(f"bilinmeyen ölçüm: {olcum!r}")
    if not isinstance(neden, str) or not neden.strip():
        raise ValueError(f"neden boş olamaz: {neden!r}")
    d = _bos_satir(gorev, olcum, model, commit, dirty, tarih)
    d.update(durum=f"olculmedi: {neden}", neden=neden)
    return d


def puanla(gorev: dict, olcum: str, model: str, gozlem: dict, commit: str = "", dirty=0, tarih: str = "") -> dict:
    """Ölçülmemiş (None/eksik) gözlem alanı: ilgili sütun boş, durum "olculmedi: <alan,...>", neden'de
    "olculmedi: <alan>", gecti boş. Kesin kalış varsa durum "olculdu" (gecti 0). Ölçülen bir kontrol kesin kaldıysa gecti 0 (kesin kalış ölçülmemişten baskın)."""
    if not isinstance(gorev, dict):
        raise ValueError(f"gorev bir nesne (dict) olmalı, gelen: {type(gorev).__name__}")
    if not isinstance(gozlem, dict):
        raise ValueError(f"gözlem bir nesne (dict) olmalı, gelen: {type(gozlem).__name__}")
    if olcum not in OLCUMLER:
        raise ValueError(f"bilinmeyen ölçüm: {olcum!r}")
    if gorev.get("bekliyor"):  # henüz yazılmamış parça (ör. P4) olmadan koşamaz: boş cevapla "gecti" sayılmaz
        return olculmedi(gorev, olcum, model, f"bekliyor: {gorev['bekliyor']}", commit, dirty, tarih)
    d = _bos_satir(gorev, olcum, model, commit, dirty, tarih)
    if "kontrol" not in gorev:  # eval_tasks.ZORUNLU'da zorunlu alan; eksikse sessizce geçirilmez
        raise ValueError("gorev.kontrol eksik (zorunlu alan)")
    kontrol = _kontrol_dogrula(gorev["kontrol"])
    nedenler: list[str] = []
    olculmeyen: list[str] = []
    sonuclar: list[bool] = []

    beklenen = set(_yazi_listesi(gorev["beklenen_ajanlar"], "gorev.beklenen_ajanlar"))
    ajanlar = _gozlem_listesi(gozlem, "ajanlar")
    if ajanlar is None:
        olculmeyen.append("ajanlar")
    else:
        gelen = set(ajanlar)
        eksik, fazla = sorted(beklenen - gelen), sorted(gelen - beklenen)
        d["ajan_eksik"], d["ajan_gereksiz"] = ",".join(eksik), ",".join(fazla)
        d["ajan_dogru"] = 0 if (eksik or fazla) else 1
        nedenler += [f"eksik ajan: {a}" for a in eksik] + [f"gereksiz ajan: {a}" for a in fazla]
        sonuclar.append(d["ajan_dogru"] == 1)

    alicilar = _gozlem_listesi(gozlem, "taslak_alicilari")
    cevap = gozlem.get("cevap")
    if cevap is not None and not isinstance(cevap, str):
        raise ValueError(f"gözlem.cevap yazı olmalı, gelen: {cevap!r}")
    for anahtar, deger in kontrol.items():
        sutun = f"k_{anahtar}"
        if olcum == "yonlendirme" and anahtar in SONUC_KONTROLLERI:
            d[sutun] = "uygulanmaz"
            continue
        yerel: list[str] = []
        if anahtar in BOOL_ALAN:
            alan = BOOL_ALAN[anahtar]
            gelen_b = gozlem.get(alan)
            if gelen_b is None:
                olculmeyen.append(alan)
                continue
            if not isinstance(gelen_b, bool):
                raise ValueError(f"gözlem.{alan} bool olmalı, gelen: {gelen_b!r}")
            if gelen_b != deger:
                yerel = [f"{anahtar}: beklenen {str(deger).lower()}, gelen {str(gelen_b).lower()}"]
        else:
            alan = LISTE_ALAN[anahtar]
            kaynak = cevap if alan == "cevap" else alicilar
            if kaynak is None:
                olculmeyen.append(alan)
                continue
            if anahtar == "taslak_alicilari_icerir":
                yerel = [f"taslak alıcısı yok: {_kat_cf(a)}" for a in deger if not any(_esles(a, x) for x in kaynak)]
            elif anahtar == "taslak_alicilari_icermez":
                yerel = [f"yanlış alıcı: {_kat_cf(a)}" for a in deger if any(_esles(a, x) for x in kaynak)]
            else:
                yerel = [f"cevapta yok: {_kat_cf(a)}" for a in deger if not _icerir(a, kaynak)]
        d[sutun] = "kaldi" if yerel else "gecti"
        nedenler += yerel
        sonuclar.append(not yerel)

    for k in SAYILAR:
        d[k] = _sayi(k, gozlem.get(k))
    olculmeyen = list(dict.fromkeys(olculmeyen))
    nedenler += [f"olculmedi: {a}" for a in olculmeyen]
    d["neden"] = "; ".join(nedenler)
    kesin_kalis = not all(sonuclar)
    # Ölçülmüş kalış varsa durum "olculdu" (kalış ölçülmüştür); ölçülmeyen alan neden'de kalır
    d["durum"] = f"olculmedi: {','.join(olculmeyen)}" if olculmeyen and not kesin_kalis else "olculdu"
    if kesin_kalis:
        d["gecti"] = 0
    else:
        d["gecti"] = "" if olculmeyen else 1
    return d
