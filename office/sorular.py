"""Soru toplama, modelsiz, TEK son kapı. Kullanıcıya giden soru YALNIZ uzmanların ayrı satıra yazdığı `SORU: ...`
satırlarından gelir. Serbest metne dokunulmaz (kod, alıntı, link, düz metindeki soru cümlesi bayt bayt
kalır); yalnız `SORU:` satırları metinden çıkar. Sorular sırayla tekleşir, ilk `azami` tanesi mesajın sonuna
"Sorular:" bölümü olarak eklenir. Kullanıcıya gitmeyen her soru nedeniyle (tavan, tekrar, kaynak dışı) ve kaynağıyla
`atilanlar` listesine yazılır; "office.sorular" logunda çağrı başına tek WARNING özeti (ilk 10 soru, kalanı +N). Her adım
doğrusal zamanlı."""

import logging
import re
import unicodedata
from typing import NamedTuple

from office.guard import _lower_tr

log = logging.getLogger(__name__)

ETIKET = "SORU:"
VARSAYILAN = 3
ADAY_DISI = frozenset({"quality-gate", "secretary"})
ISARETLER = "?？﹖؟⁇⁈⁉⸮¿"  # TEK soru işareti kümesi: düz metin uyarısı, soru_sayisi, physics-partner check_turn
# "¿" (U+00BF) AÇILIŞ işaretidir: kendi başına soru sayılmaz. "⸮" (U+2E2E REVERSED QUESTION MARK) ironi/ret
# işaretidir ve "?" gibi cümle SONUNA konur: kapanış işareti olarak sayılır.
ACILIS = "¿"
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")  # CommonMark: en çok 3 boşluk girinti; 4+ boşluk/sekme çit değil
LOG_SORU, LOG_KARAKTER = 10, 200  # atılan soru özetinde en çok 10 soru, her biri en çok 200 karakter


class Toplam(NamedTuple):
    metin: str
    sorular: list   # [{"soru", "kaynak"}]
    atilanlar: list  # [{"soru", "kaynak", "neden"}]


def _cit(line: str):
    """(karakter, uzunluk, kapatabilir_mi) ya da None. CommonMark gibi: en az 3 ` ya da ~; backtick çitinin
    bilgi dizgisinde ` olamaz (```x``` tek satırda: çit değil). Kapatabilir = çitten sonra yalnız boşluk."""
    m = _FENCE.match(line)
    if not m:
        return None
    run, rest = m.group(1), line[m.end():]
    if run[0] == "`" and "`" in rest:
        return None
    return run[0], len(run), not rest.strip()


def _kod_satirlari(lines: list) -> list:
    """Her satır için kod çitinin (açan, içi, kapatan) parçası mı. Açan çit yalnız AYNI karakterden ve EN AZ
    o uzunlukta, bilgi dizgisiz bir çitle kapanır. Kapanmayan açıcı çit sayılmaz (sonraki SORU satırlarını
    koda gömüp gizleyemez); ondan sonraki satırlar yeniden taranır. Doğrusal: her karakter için kapatan
    çitlerin listesi ve "sonraki daha uzun kapatan" atlama zinciri (atlamalar uzunluğu hep artırır)."""
    citler = [_cit(ln) for ln in lines]
    kapatan: dict = {"`": [], "~": []}  # karakter -> [(satır, uzunluk)]
    for i, c in enumerate(citler):
        if c and c[2]:
            kapatan[c[0]].append((i, c[1]))
    atla = {}
    for ch, liste in kapatan.items():  # atla[ch][k]: k'den sonra uzunluğu daha büyük ilk kapatanın sırası
        nxt, yigin = [len(liste)] * len(liste), []
        for k in range(len(liste) - 1, -1, -1):
            while yigin and liste[yigin[-1]][1] <= liste[k][1]:
                yigin.pop()
            nxt[k] = yigin[-1] if yigin else len(liste)
            yigin.append(k)
        atla[ch] = nxt
    isaretci = {"`": 0, "~": 0}
    kod, i = [False] * len(lines), 0
    while i < len(lines):
        c = citler[i]
        if c is None:
            i += 1
            continue
        ch, uzun, _ = c
        liste, nxt = kapatan[ch], atla[ch]
        k = isaretci[ch]
        while k < len(liste) and liste[k][0] <= i:
            k += 1
        isaretci[ch] = k
        while k < len(liste) and liste[k][1] < uzun:
            k = nxt[k]
        if k >= len(liste):  # kapanmıyor: çit değil
            i += 1
            continue
        j = liste[k][0]
        for t in range(i, j + 1):
            kod[t] = True
        i = j + 1
    return kod


def soru_satirlari(text: str) -> tuple[str, list[str]]:
    """(SORU satırları çıkmış metin, sorular). Yalnız satır başındaki etiket; kod çiti içi sayılmaz.
    Kapanmayan son açıcı çit çit sayılmaz (sonraki SORU satırlarını koda gömüp gizleyemez)."""
    if not isinstance(text, str) or ETIKET not in text:
        return text, []
    lines = text.split("\n")
    kod = _kod_satirlari(lines)
    kalan, sorular, son_soru, atlandi = [], [], False, False
    for i, line in enumerate(lines):
        if not kod[i] and line.lstrip().startswith(ETIKET):
            soru = line.lstrip()[len(ETIKET):].strip()
            if soru:
                sorular.append(soru)
            son_soru = i == len(lines) - 1
            atlandi = True
            continue
        # birleşme noktası: çıkan SORU satırlarının iki yanı da boş satırsa yalnız biri kalır (iç boşluk aynen)
        if atlandi and line == "" and kalan and not kalan[-1].strip() and i < len(lines) - 1:
            atlandi = False
            continue
        atlandi = False
        kalan.append(line + ("\n" if i < len(lines) - 1 else ""))  # serbest satır kendi satır sonuyla kalır
    if len(kalan) == len(lines):  # SORU satırı yok: metin bayt bayt aynı
        return text, sorular
    metin = "".join(kalan)
    # metin SORU satırıyla bittiyse ondan önceki "\n" yalnız ayraçtır: dolu satırın sonundaysa düşer;
    # boş satırın satır sonu serbest metnin parçasıdır, kalır ("Not:\n\nSORU: x" -> "Not:\n\n")
    if son_soru and len(kalan) and kalan[-1].strip():
        metin = metin[:-1]
    return metin, sorular


URL_TAIL = "*)].,;:!?>\"'"
_URL_CH = r"[^\s" + ISARETLER.replace("?", "") + "]"  # ASCII "?" linkin sorgusudur; tam genişlikli/Arapça işaret linke dahil değil
_URL_ANY = re.compile(rf"(?:https?://|www\.|file:){_URL_CH}+|(?<![\w@./-])[\w-]+(?:\.[\w-]+)*\.[a-z]{{2,}}/{_URL_CH}+",
                      re.IGNORECASE)
_LIST_ITEM = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_ASKING_INTRO = ("soru", "sorac", "sorma")  # "Birkaç sorum var:", "Şunları soracağım:", "sormam lazım:"


def _fold_tr(text: str) -> str:
    # comparison only: NFC, Turkish lowercase, drop combining dot, dotless i -> i
    folded = _lower_tr(unicodedata.normalize("NFC", text)).replace("\u0307", "")
    return folded.replace("\u0131", "i")


def _url_free(text: str) -> str:
    """Link içindeki "?" soru değildir: linkler boşlukla değiştirilir (sondaki noktalama linke dahil değil)."""
    def blank(m: re.Match) -> str:
        url = m.group(0)
        tail = len(url) - len(url.rstrip(URL_TAIL))
        return " " * (len(url) - tail) + url[len(url) - tail:]
    return _URL_ANY.sub(blank, text)


def soru_sayisi(text) -> int:
    """TEK soru sayımı (konuşma kaydı, düz-soru uyarısı, physics-partner). Muafiyet YOK: kod bloğu, UYARI paragrafı
    dahil her yer sayılır; yalnız sayar, metne dokunmaz (fazla saymak güvenli: hiçbir şey kesilmez). Soru = önceki
    sorudan bu yana harf içeren parçayı bitiren ?/？/؟/⁇/⁈/⸮... işareti (art arda işaretler bir soru); link içindeki
    "?" ve "1) ?", "3?" soru değildir. "¿" açılıştır: ardında (sonraki kapanışa dek) harf varsa soruyu açar, önceki
    metin soru sayılmaz; kapanmazsa metin sonunda bir soru olur. Kelimeye yapışıksa ya da ardında harf yoksa
    ("Ne¿", "Neden¿ Nasıl¿") kapanış gibi sayılır.
    Soru işaretsiz soru listesi ("Birkaç sorum var:\n- Hangi ders") maddeleri de sayılır."""
    if not isinstance(text, str) or not text:
        return 0
    bare = _url_free(text)
    kapanis = ISARETLER.replace(ACILIS, "")
    # harf_var[i]: i'den sonraki ilk kapanış işaretine (ya da sona) dek harf var mı; sondan başa tek geçiş
    harf_var, onceki = [False] * (len(bare) + 1), False
    for k in range(len(bare) - 1, -1, -1):
        onceki = False if bare[k] in kapanis else (bare[k].isalpha() or onceki)
        harf_var[k] = onceki

    def acilis(k: int) -> bool:  # kelimeye yapışık olmayan ve ardında harf olan "¿" soruyu açar
        return bare[k] == ACILIS and harf_var[k + 1] and (k == 0 or not bare[k - 1].isalnum())
    count, seg, i, acik = 0, 0, 0, False
    while i < len(bare):
        ch = bare[i]
        if ch not in ISARETLER:
            i += 1
            continue
        if acilis(i):  # açılış: soru buradan başlar
            acik, seg = True, i + 1
            i += 1
            continue
        if any(c.isalpha() for c in bare[seg:i]):
            count += 1
        acik = False
        while i < len(bare) and (bare[i] in kapanis or bare[i] == "!" or (bare[i] == ACILIS and not acilis(i))):
            i += 1
        seg = i
    if acik and any(c.isalpha() for c in bare[seg:]):  # kapanışsız açılış: "¿Neden böyle"
        count += 1
    lines = bare.split("\n")
    # sondan başa tek geçiş: run[k] = k. satırdan başlayan ardışık liste maddelerindeki işaretsiz soru sayısı;
    # her giriş satırı kendinden sonraki run'ı sayar (dilim kopyası yok: doğrusal)
    run = 0
    for k in range(len(lines) - 1, -1, -1):
        line = lines[k]
        intro = line.strip()
        if intro.endswith(":") and any(w in _fold_tr(intro) for w in _ASKING_INTRO):
            count += run
        if _LIST_ITEM.match(line):
            run += not any(ch in ISARETLER for ch in line) and any(ch.isalpha() for ch in line)
        else:
            run = 0
    return count


def duz_soru_uyar(ajan: str, metin) -> int:
    """Uzman SORU: kullanmadan düz metne soru yazdıysa uyarı kaydı. Metin değişmez; sayım soru_sayisi ile aynı."""
    n = soru_sayisi(metin)
    if n:
        log.warning("düz metinde soru: %s (%d soru işareti; SORU: satırı kullanılmadı)", ajan, n)
    return n


def azami_dogrula(azami) -> int:
    """Kapının tavanı: 1 veya daha büyük tam sayı; değilse açık hata (bool ve "2" de hata)."""
    if isinstance(azami, bool) or not isinstance(azami, int) or azami < 1:
        raise ValueError(f"questions.max 1 veya daha büyük bir tam sayı olmalı, gelen: {azami!r}")
    return azami


def azami_of(office: dict) -> int:
    """office.yaml `questions.max`; yoksa 3. Bozuksa uyarı loglanır ve varsayılan 3 kullanılır."""
    ayar = (office or {}).get("questions")
    if not isinstance(ayar, dict) or "max" not in ayar:
        if ayar is not None:
            log.warning("questions bölümü bozuk (%r); varsayılan %d kullanılıyor", ayar, VARSAYILAN)
        return VARSAYILAN
    try:
        return azami_dogrula(ayar["max"])
    except ValueError as exc:
        log.warning("%s; varsayılan %d kullanılıyor", exc, VARSAYILAN)
        return VARSAYILAN


def _anahtar(soru: str) -> str:
    """Tekleştirme anahtarı: boşluk sadeleşir, Türkçe küçük harf (İ->i, I->ı). ı ile i ayrı kalır."""
    s = unicodedata.normalize("NFC", " ".join(soru.split()))
    return s.replace("İ", "i").replace("I", "ı").lower()


def blok(sorular: list) -> str:
    """Mesajın sonundaki "Sorular:" bölümü; soru yoksa boş."""
    if not sorular:
        return ""
    return "Sorular:\n" + "\n".join(f"- {s['soru']} ({s['kaynak']})" for s in sorular)


def son_kapi(metin: str, uzmanlar=(), azami: int = VARSAYILAN, *, metin_kaynagi: str = "secretary",
             sekreter_izinli: bool = False, metin_aday: bool = True) -> Toplam:
    """Kullanıcıya giden tek mesaj. uzmanlar: sırayla (ajan adı, SORU satırları).
    metin_kaynagi: metni yazan (birleştirme modeli/sekreter ise "secretary"; panel, zamanlayıcı ve devirde
    uzmanın kendisi). Metindeki SORU satırları onun adayıdır; serbest metin olduğu gibi kalır.
    sekreter_izinli: uzman hiç çalışmadı ve yol ask/hata: sekreterin SORU satırları da gidebilir.
    metin_aday=False: metin kodun yazdığı metindir (ör. model hatası): soru kaynağı değil, bayt bayt kalır.
    quality-gate hiçbir zaman, sekreter izin yoksa "kaynak dışı" atılır."""
    azami = azami_dogrula(azami)
    metin, kendi = soru_satirlari(metin or "") if metin_aday else (metin or "", [])
    adaylar = [*(uzmanlar or []), (metin_kaynagi, kendi)]
    sorular, atilanlar, gorulen = [], [], set()
    for ad, liste in adaylar:
        for soru in liste or []:
            if not isinstance(soru, str) or not soru.strip():
                continue
            kayit = {"soru": " ".join(soru.split()), "kaynak": ad}
            anahtar = _anahtar(soru)
            if ad == "quality-gate" or (ad in ADAY_DISI and not sekreter_izinli):
                neden = "kaynak dışı"
            elif anahtar in gorulen:
                neden = "tekrar"
            elif len(sorular) >= azami:
                gorulen.add(anahtar)
                neden = "tavan"
            else:
                gorulen.add(anahtar)
                sorular.append(kayit)
                continue
            atilanlar.append({**kayit, "neden": neden})
    if atilanlar:  # tek WARNING özet kaydı (panel uvicorn ile WARNING düzeyinde çalışır): ilk LOG_SORU soru
        # nedeni ve kaynağıyla, kalanı "+N" sayısıyla; tam liste Toplam.atilanlar'da. Log boyu sınırlı.
        ozet = " | ".join(f"({a['neden']}) {a['kaynak'][:LOG_KARAKTER]}: {a['soru'][:LOG_KARAKTER]}"
                          for a in atilanlar[:LOG_SORU])
        kalan = len(atilanlar) - LOG_SORU
        log.warning("%d soru kullanıcıya gitmedi: %s%s", len(atilanlar), ozet, f" | +{kalan}" if kalan > 0 else "")
    if not sorular:
        return Toplam(metin, sorular, atilanlar)
    # birleşme noktası: serbest metnin sonundaki satır sonları atılır, araya tam bir boş satır girer (iç aynen)
    if not metin.strip():
        return Toplam(blok(sorular), sorular, atilanlar)
    return Toplam(metin.rstrip("\n") + "\n\n" + blok(sorular), sorular, atilanlar)
