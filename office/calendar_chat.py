"""Turn explicit calendar commands into a dated draft, never a direct write."""
from collections import OrderedDict
from datetime import datetime, timedelta, time
import re
from threading import Lock
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

from . import daily_chat
from .secretary import OfficeReply

TTL = 1800  # saat sorusunun cevabı bu kadar saniye beklenir
_W = "a-zçğıöşüâîû"  # Türkçe küçük harfler (metin önce lower_tr ile küçültülür)
_MONTHS = ("ocak|ocağ", "şubat", "mart", "nisan", "mayıs", "haziran",
           "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık|aralığ")
_WORDS = dict(zip(("bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"), range(1, 10)))
_TENS = {"on": 10, "yirmi": 20, "otuz": 30}
_NUMWORD = rf"(?:(?:{'|'.join(_TENS)})(?:\s+(?:{'|'.join(_WORDS)}))?|{'|'.join(_WORDS)})"


def _word_num(text):
    return sum(_TENS.get(w, _WORDS.get(w, 0)) for w in text.split())
_WEEKDAYS = ("pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar")
_END = rf"(?![{_W}0-9])"
_DATE = re.compile(
    rf"(?<![{_W}0-9])(?:"
    rf"(?P<relative>yarın|bugün)(?:[ae]|ki|kü)?|"
    rf"ayın\s+(?P<mday>[0-9]{{1,2}})(?:['’][{_W}]+|\.)?|"
    rf"(?P<offset>[0-9]{{1,2}}|{_NUMWORD})\s+gün\s+sonra(?:ya|ki)?|"
    rf"(?P<nd>[0-9]{{1,2}})[./](?P<nm>[0-9]{{1,2}})[./](?P<ny>[0-9]{{4}})(?:['’][{_W}]+)?|"
    rf"(?P<day>[0-9]{{1,2}})\s+(?P<month>{'|'.join(_MONTHS)})[{_W}]*(?:['’][{_W}]+)?(?:\s+(?P<year>[0-9]{{4}})(?:['’]?[{_W}]+)?)?|"
    rf"(?P<next>haftaya|(?:gelecek|önümüzdeki)\s+hafta(?:ya)?|"
    rf"(?:gelecek|önümüzdeki)(?=\s+(?:cumartesi|pazartesi|{'|'.join(_WEEKDAYS)})))"
    rf"(?:\s+(?P<nweekday>cumartesi|pazartesi|{'|'.join(_WEEKDAYS)})(?:\s+gün(?:ü|kü))?(?:['’][{_W}]+|y?[ae]|n[ae]|ki|[dt][ae])?)?|"
    rf"(?:bu\s+)?(?P<weekday>cumartesi|pazartesi|{'|'.join(_WEEKDAYS)})(?:\s+gün(?:ü|kü))?(?:['’][{_W}]+|y?[ae]|n[ae]|ki|[dt][ae])?"
    rf"){_END}")
# Birim yalnız tam biçimiyle ve Türkçe ekiyle eşleşir; harfle sürerse başka kelimedir ("gramer", "kilolu", "grup").
# Kısaltmalar (km, m, gr ...) yalnız nokta ya da kesmeli ek alır; tam adlar -lık ve hal/çoğul eklerini de alır.
_UNIT_ABBR = r"(?:km|kg|gr|tl|dk|cm|lt|m)(?:\.|['’][{w}]+)?"
_UNIT_WORD = (r"(?:kilometre|kilogram|kilo|gram|metre|lira|dakika|litre)"
              r"(?:['’][{w}]+|l[ıiuü](?:k|ğ[ıiuü])|l[ıiuü]k(?:l[ae]r)?(?:[ıiuü]|[dt][ae]|[dt][ae]n|y?[ae])?|"
              r"l[ae]r(?:[ıiuü]|[dt][ae]|[dt][ae]n|y?[ae]|[ıiuü]n)?|y?[ıiuü]|y?[ae]|n[ae]|[dt][ae]|[dt][ae]n|n[ıiuü]n|s[ıiuü])?")
_UNITS = rf"(?!\s*(?:(?:{_UNIT_ABBR}|{_UNIT_WORD})(?![{_W}])|₺|%|\$|€))".replace("{w}", _W)
_SHORT_DATE = re.compile(rf"(?<![{_W}0-9.:/])(?<!saat\s)(?P<sd>0?[1-9]|[12][0-9]|3[01])[./](?P<sm>0?[1-9]|1[0-2])"
                         rf"(?!['’]?[dt][ae](?![{_W}]))"
                         rf"(?:['’][{_W}]+)?(?![{_W}0-9.:/]){_UNITS}")
_SUFFIX = r"(?:['’](?:y?[ae]|[dt][ae])|(?<=[0-9])(?:[dt][ae]|y?[ae]))"
_PART = r"(?P<part>sabaha\s+karşı|sabah|öğleden\s+sonra|öğlen|öğle|akşam|gece)"
_CLOCK = re.compile(
    rf"(?<![{_W}0-9.:])(?:{_PART}\s+)?(?P<saat>saat\s+)?"
    rf"(?P<h>[01]?[0-9]|2[0-3])(?:[:.](?P<m>[0-5][0-9])|(?P<buc>\s+buçu[kğ][{_W}]*))?"
    rf"(?:(?:\s*[-–]\s*|\s+ile\s+|['’]?[dt][ae]n\s+)(?P<eh>[01]?[0-9]|2[0-3])(?:[:.](?P<em>[0-5][0-9]))?)?"
    rf"(?P<suf>(?P<loc>['’][dt][ae])|{_SUFFIX})?(?:(?<=[0-9])(?P<ara>\s+aras[ıi](?:nda)?))?"
    # Sayı kesmeyle bulunma eki aldıysa ('te/'da) saattir; ardından gelen kelime birim sayılmaz ("5'te metrelik").
    rf"(?![{_W}0-9.:])(?(loc)|{_UNITS})")
# numaralı yer adı: ardından gelen sayı saat değildir ("kat 2'de", "oda 3'te", "peron 5'te")
_NUMBERED = re.compile(rf"(?<![{_W}])(?:kat|oda|salon|sınıf|daire|blok|kapı|no|numara|peron|masa|derslik|amfi|"
                       rf"bina|ofis|şube|grup|koridor|bölüm)\s*$")
_PART_ONLY = re.compile(rf"(?<![{_W}]){_PART}(?![{_W}])(?!\s+yemeğ)")
# Ekleme fiilleri ve Türkçe çekimleri (emir, -sana/-sene, -ıver, -ar mısın, -abilir misin): sınıf düzeyinde.
_ASK_SUFFIX = r"(?:\s+m[ıiuü]s[ıiuü]n(?:[ıiuü]z)?)"
_VERB = re.compile(
    r"\s+(?:lütfen\s+)?(?P<verb>"
    rf"ekle(?:r{_ASK_SUFFIX}|yebilir{_ASK_SUFFIX}|yin|sene|yiver(?:sene)?)?|"
    rf"koy(?:sana|ar{_ASK_SUFFIX}|abilir{_ASK_SUFFIX}|uver(?:sene)?|un)?|"
    rf"ayarla(?:sana|r{_ASK_SUFFIX}|yabilir{_ASK_SUFFIX}|yıver)?|oluştur(?:sana|ur{_ASK_SUFFIX})?|"
    rf"hatırlat(?:ır{_ASK_SUFFIX}|abilir{_ASK_SUFFIX}|sana|ıver(?:sene)?|ma)?|"
    rf"not\s+(?:et|al)(?:sene|sana|er{_ASK_SUFFIX}|ır{_ASK_SUFFIX}|ebilir{_ASK_SUFFIX}|abilir{_ASK_SUFFIX}|iver)?|"
    rf"not\s+ed(?:er|ebilir|iver)(?:{_ASK_SUFFIX})?|"
    rf"kaydet(?:sene)?|kaydeder{_ASK_SUFFIX}|kaydedebilir{_ASK_SUFFIX}|"
    rf"yaz(?:sana|ar{_ASK_SUFFIX}|abilir{_ASK_SUFFIX}|ıver(?:sene)?|ın)?|"
    rf"al(?:sana|ır{_ASK_SUFFIX}|abilir{_ASK_SUFFIX}|ıver)?|taşı(?:sana|r{_ASK_SUFFIX}|yabilir{_ASK_SUFFIX}|yıver)?|"
    rf"kaydır(?:sana|ır{_ASK_SUFFIX}|abilir{_ASK_SUFFIX}|ıver)?|ertele(?:sene|r{_ASK_SUFFIX}|yebilir{_ASK_SUFFIX}|yiver)?|"
    rf"planla(?:r{_ASK_SUFFIX}|yabilir{_ASK_SUFFIX})?)(?:\s+lütfen)?\s*[.!?]*$")
# Zayıf fiiller (yaz, not et, al/taşı): başka işlerde de geçer; takvim sözü yoksa etkinlik sinyali gerekir.
_WEAK = ("yaz", "not", "al", "taşı", "kaydır", "ertele")
_MOVE = ("al", "taşı", "kaydır", "ertele")
# Örnek/şablon program isteği: gerçek takvim okunmaz, yazılmaz; sohbet cevabı olarak örnek program verilir.
_EXAMPLE = re.compile(rf"(?<![{_W}])(?:(?:örnek|misal|şablon)[{_W}]*\s+(?:[{_W}]+\s+){{0,3}}"
                      rf"(?:takvim|program|plan|çizelge)|(?:takvim|program|plan|çizelge)[{_W}]*\s+(?:örne[kğ]|misal|şablon))")
# yazılım programı/kodu örneği takvim örneği değildir ("örnek bir python programı yaz")
_CODE = re.compile(rf"(?<![{_W}])(?:python|java|kod|yazılım|script|betik|algoritma|uygulama|html|css|sql|c\+\+)")


def _is_example(low):
    return bool(_EXAMPLE.search(low)) and not _CODE.search(low)
EXAMPLE_TEXT = (
    "Örnek bir haftalık program (takvimine yazmadım, yalnız fikir vermesi için):\n"
    "Pazartesi - Cuma\n"
    "- 08:00 Kahvaltı ve günün kısa planı\n"
    "- 09:00 - 12:00 Dersler\n"
    "- 12:00 Öğle arası\n"
    "- 13:30 - 15:30 Ders tekrarı (her gün bir ders)\n"
    "- 16:00 Spor ya da yürüyüş\n"
    "- 19:00 - 20:30 Ödev ve soru çözümü\n"
    "- 21:00 Serbest zaman\n"
    "Cumartesi: 10:00 - 12:00 haftalık tekrar, öğleden sonra serbest\n"
    "Pazar: dinlenme; akşam 20:00'de gelecek haftanın planı\n"
    "Kendi derslerine göre uyarlamamı istersen ders adlarını ve saatlerini yaz. "
    "Takvimine bir şey eklemeden önce yine onayını alırım.")
_TAKVIM = re.compile(rf"(?<![{_W}])(?:takvim(?:im)?[ei]?|ajanda(?:m)?y?[ae]|takvim(?:im)?de)(?![{_W}])")
# Etkinlik sinyali (kök): bunlardan biri varsa takvim sayılır.
_EVENT = re.compile(rf"(?<![{_W}])(?:sınav|vize|final|quiz|ders|antrenman|etkinli[kğ]|toplantı|randevu|"
                    rf"hatırlat|koşu|maç|sunum|teslim|ödeme|prova|kontrol|konser|seminer|mülakat|görüşme|buluşma|doğum\s+gün|tören|kurs|etü[td])")
# Takvim dışı nesne (kök): "takvime" yoksa, hedef ya da öbek başıysa etkinlik sinyalinden önce gelir.
_OBJECT = re.compile(rf"(?<![{_W}])(?:dosya|slayt|not(?!er)(?:[{_W}]{{0,6}})(?![{_W}])|kod|test|liste|sepet|mail|"
                     rf"e-?posta|sunum|rapor|taslağ|taslak|ürün|belge|klasör|"
                     rf"mesaj|emoji|foto|filtre|defter|satır|fatura|harcama|bütçe|tablo|sipariş)")
_OBJECT_ROOTS = ("dosya", "slayt", "not", "kod", "test", "liste", "sepet", "mail", "eposta", "e-posta", "sunum",
                 "rapor", "taslağ", "taslak", "ürün", "belge", "klasör", "mesaj", "emoji", "fotoğraf", "foto",
                 "filtre", "defter", "satır", "fatura", "harcama", "bütçe", "tablo", "sipariş")
# Kökten sonra gelen ek, kelimeyi hedef yapıyor mu: (çoğul)(iyelik) + yönelme/bulunma/belirtme.
_TARGET_TAIL = re.compile(r"(?:l[ae]r)?(?:[ıiuü]?m|[ıiuü]?n|s?[ıiuü]|[ıiuü]?m[ıiuü]z|[ıiuü]?n[ıiuü]z|l[ae]r[ıi])?"
                          r"(?:y?[ae]|n[ae]|[dt][ae]|nd[ae]|y[ıiuü]|n[ıiuü])")


def _object_root(word):
    return next((r for r in _OBJECT_ROOTS if word.startswith(r)), None)


def _is_target(word):
    """Nesne kelimesi ekle hedef bildiriyor mu (dosyaya, notlarını, faturayı); çıplak/iyelikli ad hedef değil."""
    return any(word.startswith(r) and _TARGET_TAIL.fullmatch(word[len(r):]) for r in _OBJECT_ROOTS)


_VOWELS = "aeıioöuü"
# Yönelme ekli gibi görünen ama çıplak ad ya da sözcük olanlar (bütçe toplantısı, kimya dersi, ...).
_BARE_AE = {"bütçe", "proje", "kahve", "sahne", "aile", "oda", "hafta", "yoga", "pizza", "masa", "gece", "kimya",
            "dünya", "medya", "pasta", "sonra", "daha", "yine", "bale", "salsa", "tenis", "makine", "makina", "kafe"}
# Gidilen yer: "doktora", "dişçiye", "spora" gibi yönelme etkinliğin kendisidir.
_PLACES = ("doktor", "dişçi", "diş", "spor", "okul", "ders", "hastane", "kuaför", "berber", "sinema", "tiyatro",
           "havaalan", "havalimanı", "ofis", "iş", "kurs", "salon", "jim", "gym", "yüzme", "konser", "maç", "kütüphane",
           "kafe", "eczane", "veteriner", "terzi", "banka", "noter", "antrenman", "toplantı", "etkinli")


def _dative(w):
    """Kelime yönelme eki almış görünüyor mu (bloga, arabaya, listesine, Ali'ye)."""
    if re.search(r"['’](?:y?[ae]|n[ae])$", w):
        return True
    if w in _BARE_AE or len(w) < 3 or "'" in w or "’" in w:
        return False
    if re.search(rf"[{_VOWELS}]y[ae]$", w) or re.search(r"[ıiuü]n[ae]$", w):
        return True
    if re.search(r"(?:y?l[ae]|[cç][ae])$", w):  # -la/-le (ile), -ce/-ca (zarf)
        return False
    return w[-1] in "ae" and w[-2] not in _VOWELS + "y"


def _compound_head(w):
    """Tamlama başı gibi (molası, yemeği, toplantısı): önceki kelime yönelme değil, tamlayandır."""
    return bool(re.search(r"[sğ][ıiuü]$", w) or _EVENT.match(w))


def _strip_accusative(title):
    """Son kelimedeki belirtme ekini at: ödemesini -> ödemesi, toplantıyı -> toplantı, sunumunu -> sunumu."""
    return re.sub(rf"(?:(?<=[ıiuüIİUÜ])n[ıiuü]|(?<=[{_VOWELS}])y[ıiuü]|['’]y?[ıiuü])$", "", title, flags=re.I)


_STOP = re.compile(rf"(?<![{_W}])(?:ekleme|yazma|kaydetme|gönder|yolla|iptal|sil|veya)(?![{_W}])")
_ANSWER_TAIL = re.compile(r"(?:\s+(?:olsun|olur|yap|yapalım|yapın|koy|başlayalım|başlasın|gibi|lütfen))*\s*[.!?]*$")
_ANSWER_HEAD = re.compile(r"^(?:(?:tamam|olur|peki|evet)[,.!]?\s+)+")
# Saat cevabında rakam dışında bulunabilecek sözcükler; başka sözcük varsa cümle başka bir iştir.
_TIME_WORDS = {"saat", "sabah", "öğle", "öğlen", "öğleden", "sonra", "akşam", "gece", "gibi", "civarı",
               "civarında", "sularında", "buçuk", "de", "da", "te", "ta"}
_CANCEL = re.compile(r"^(?:vazgeç|vazgeçtim|iptal|boşver|gerek yok)[.!]*$")


def lower_tr(text):
    return text.replace("İ", "i").replace("I", "ı").lower()


# Türkçe harfsiz yazım ("yarin aksam 8e", "14 ocaga", "hatirlat"): tarih/saat/fiil/etkinlik kökleri harf harf
# Türkçeye çevrilir. Uzunluk değişmez (her harf tek harfe), başlık kullanıcının kendi yazımıyla kalır.
_ASCII_STEMS = {
    "yarin": "yarın", "bugun": "bugün", "aksam": "akşam", "ogleden": "öğleden", "oglen": "öğlen", "ogle": "öğle",
    "karsi": "karşı", "ocag": "ocağ", "subat": "şubat", "mayis": "mayıs", "agustos": "ağustos", "eylul": "eylül",
    "kasim": "kasım", "aralik": "aralık", "aralig": "aralığ", "carsamba": "çarşamba", "persembe": "perşembe",
    "onumuzdeki": "önümüzdeki", "gun": "gün", "bucuk": "buçuk", "hatirlat": "hatırlat", "olustur": "oluştur",
    "kaydir": "kaydır", "sinav": "sınav", "toplanti": "toplantı", "odev": "ödev", "gorusme": "görüşme",
    "bulusma": "buluşma", "mulakat": "mülakat", "odeme": "ödeme", "calisma": "çalışma", "ayin": "ayın",
}
_ASCII_RE = re.compile(rf"(?<![{_W}])(?:sali(?![{_W}])|tasi|{'|'.join(sorted(_ASCII_STEMS, key=len, reverse=True))})")


def deascii(low):
    """Harfsiz yazılmış takvim sözcüklerini Türkçe harfle yaz (uzunluk korunur)."""
    return _ASCII_RE.sub(lambda m: {"sali": "salı", "tasi": "taşı"}.get(m[0]) or _ASCII_STEMS[m[0]], low)


# Yalnız geri gönderme/dolgu sözcüklerinden oluşan başlık başlık değildir ("bunu da hatırlatma olarak"):
# ayrıştırıcı cümleyi bırakır, sekreter önceki takvim isteğinden başlığı bulur ya da tek soru sorar.
_BACKREF_WORDS = {"bunu", "şunu", "onu", "bunları", "onları", "bunlari", "onlari", "sunu", "da", "de", "ya", "bi",
                  "bir", "hatırlatma", "hatırlatıcı", "olarak", "şeklinde", "diye", "için", "icin", "lütfen"}


# başlığın başında/sonunda kalan dolgu: "o maildeki quiz tarihini" -> "quiz"
_EDGE_FILLERS = {"o", "bu", "şu", "maildeki", "mesajdaki", "postadaki", "bunu", "şunu", "da", "de", "ya",
                 "tarihini", "tarihi", "gününü", "günü", "takvime", "takvimime", "lütfen", "olarak"}


def strip_fillers(title):
    words = title.split()
    key = lambda w: deascii(lower_tr(w)).strip(".,!?")
    while len(words) > 1 and key(words[0]) in _EDGE_FILLERS:
        words.pop(0)
    while len(words) > 1 and key(words[-1]) in _EDGE_FILLERS:
        words.pop()
    return " ".join(words)


def backref_only(title):
    words = re.findall(rf"[{_W}]+", deascii(lower_tr(title)))
    return bool(words) and all(w in _BACKREF_WORDS for w in words) and any(
        w in ("bunu", "şunu", "onu", "bunları", "onları", "bunlari", "onlari", "sunu") for w in words)


def _now_time():
    return datetime.now(ZoneInfo("Europe/Istanbul")).time()


def _hour(m, hint=None):
    g = m if isinstance(m, dict) else m.groupdict()
    h = int(g["h"])
    part = re.sub(r"\s+", " ", g.get("part") or hint or "")
    if part in ("akşam", "öğleden sonra") and 1 <= h < 12:
        h += 12
    elif part in ("öğle", "öğlen") and 1 <= h < 7:
        h += 12
    elif part == "gece" and (6 <= h < 12 or h == 12):
        h = (h + 12) % 24
    elif not part and not g.get("m") and 1 <= h <= 7 and not g["h"].startswith("0"):
        h += 12  # dakikasız ve gün dilimi sözü yoksa 1-7 öğleden sonradır; "7:00" gibi 24 saat yazımı kalır
    return time(h, 30 if g.get("buc") else int(g.get("m") or 0))


def _end_time(m, start, hint=None):
    """Aralığın bitişi; başlangıç +12 aldıysa ve bitiş önce kalıyorsa bitiş de öğleden sonradır (6'dan 8'e)."""
    if not m["eh"]:
        return None
    end = _hour({"h": m["eh"], "m": m["em"], "part": m["part"]}, hint)
    if end <= start and end.hour < 12 and end.replace(hour=end.hour + 12) > start:
        end = end.replace(hour=end.hour + 12)
    return end


def _day(match, today):
    m = match.groupdict()
    if m.get("sd"):
        day = today.replace(month=int(m["sm"]), day=int(m["sd"]))
        return day.replace(year=today.year + 1) if day < today else day
    if m.get("mday"):  # "ayın 15'i": bu ayın 15'i, geçtiyse gelecek ayın 15'i (yoksa ValueError: tarih sorulur)
        day = int(m["mday"])
        if day >= today.day:
            return today.replace(day=day)
        return (today.replace(day=1) + timedelta(days=32)).replace(day=day)
    if offset := m["offset"]:
        return today + timedelta(days=int(offset) if offset.isdigit() else _word_num(offset))
    if m["relative"]:
        return today + timedelta(days=m["relative"] == "yarın")
    if m["ny"]:
        return today.replace(year=int(m["ny"]), month=int(m["nm"]), day=int(m["nd"]))
    if m["next"]:  # gelecek takvim haftası (pazartesi başlar); gün adı yoksa bugün +7
        if not m["nweekday"]:
            return today + timedelta(days=7)
        if "hafta" not in m["next"]:  # "gelecek/önümüzdeki cuma": en yakın cuma, bugün değil
            return today + timedelta(days=(_WEEKDAYS.index(m["nweekday"]) - today.weekday()) % 7 or 7)
        return today + timedelta(days=7 - today.weekday() + _WEEKDAYS.index(m["nweekday"]))
    if m["weekday"]:
        return today + timedelta(days=(_WEEKDAYS.index(m["weekday"]) - today.weekday()) % 7)
    month = next(i for i, names in enumerate(_MONTHS, 1) if m["month"].startswith(tuple(names.split("|"))))
    year = int(m["year"]) if m["year"] else today.year
    day = today.replace(year=year, month=month, day=int(m["day"]))
    return day.replace(year=year + 1) if not m["year"] and day < today else day


def _ask(text):
    return OfficeReply(uuid4().hex[:12], text, kind="ask")


class CalendarChat:
    def __init__(self, store):
        self.store = store
        self.waiting = OrderedDict()
        self.lock = Lock()

    def _parse(self, sentence):
        """Takvim komutu değilse None; değilse (blanked, tarih eşleşmesi, saat eşleşmesi, gün dilimi, açık mı)."""
        low = deascii(lower_tr(sentence.strip()))
        verb = _VERB.search(" " + low)
        if not verb or _is_example(low):
            return None
        explicit = bool(_TAKVIM.search(low))
        remind = verb["verb"].startswith("hatırlat")
        noun_remind = verb["verb"] == "hatırlatma"  # "yarın 10'a hatırlatma": ad olarak hatırlatma isteği
        weak = verb["verb"].startswith(_WEAK) and not verb["verb"].startswith("ayarla")
        move = verb["verb"].split()[0].startswith(_MOVE) and not verb["verb"].startswith(("ayarla", "not"))
        plan = verb["verb"].startswith(("planla", "ayarla", "ekle", "oluştur", "koy", "not", "yaz")) or move
        chars = list(low)

        def blank(start, end):
            chars[start:end] = "\0" * (end - start)

        blank(max(verb.start() - 1, 0), len(low))
        found = list(_DATE.finditer("".join(chars))) or list(_SHORT_DATE.finditer("".join(chars)))
        # erteleme/taşımada son tarih hedeftir ("bugünkü toplantıyı yarına ertele"); diğerlerinde ilk tarih
        date = (found[-1] if move else found[0]) if found else None
        for d in (found if move else found[:1]):
            blank(*d.span())
        for t in _TAKVIM.finditer("".join(chars)):
            blank(*t.span())
        text = "".join(chars)
        clock = next((c for c in _CLOCK.finditer(text)
                      if ((c["m"] and (text[c.start("m") - 1] == ":" or c["saat"] or c["part"] or c["suf"] or c["eh"]))
                          or c["saat"] or c["part"] or c["suf"] or c["buc"] or c["ara"])
                      and not _NUMBERED.search(text[:c.start()])), None)
        hint = None
        if clock:
            blank(*clock.span())
        if not (clock and clock["part"]) and (part := _PART_ONLY.search("".join(chars))):
            hint = part["part"]  # gün dilimi saatten ayrı yazılmış olabilir: "yarın sabah toplantıyı 7'de"
            blank(*part.span())
        rest = "".join(chars)
        tokens = [w for w in re.findall(rf"[{_W}0-9'’-]+", rest) if not re.search(r"[0-9]", w)]
        if noun_remind and tokens:
            return None  # "bunu bana hatırlatma": olumsuz emir, istek değil
        # nesne cümlenin fiilden önceki son sözcüğüdür: etkinlik sözcüğü başka yerde geçmesi yetmez
        # ("maçtan önce süt al", "sunum metni yazsana", "kitabı masaya koy")
        head = next((w for w in reversed(tokens) if w not in ("için", "bir", "diye", "lütfen")), "")
        if move and not (date and _EVENT.match(head)):
            return None  # "yarın süt al": taşıma yalnız tarihli bir etkinlik için
        if (weak or verb["verb"].startswith("koy")) and not explicit and tokens and not _EVENT.match(head):
            return None  # "yarın rapor yazsana", "bloga yazı yaz": takvim işi değil
        if not date and not (clock and (remind or _EVENT.search(rest) or not tokens)) and not (explicit and not tokens):
            return None  # tarihsiz yalnız saatli etkinlik ("Saat 14.10'da randevu ekle") ya da saatli "hatırlat" bugüne gider
        if not explicit and not remind:
            words = re.findall(rf"[{_W}-]+", rest)
            for i, w in enumerate(words):
                if _is_target(w) and not (plan and _EVENT.match(w) and re.search(r"[ıiuü]$", w)):
                    return None  # nesne bir hedef: "sunumuna slayt", "faturayı kaydet"
                if (w == words[0] and _object_root(w) and re.fullmatch(r"[ıiuü]", w[len(_object_root(w)):] or "-")
                        and len(words) > 1):
                    return None  # ünsüzle biten nesnenin belirtme hali: "raporu toplantı için kaydet"
            for i, w in enumerate(tokens[:-1]):
                if (_dative(w) and not w.startswith(_PLACES) and not _EVENT.match(w)
                        and not _compound_head(tokens[i + 1])):
                    return None  # yönelme ekli hedef: "bloga yazı", "arabaya benzin"
            if words and _object_root(words[-1]) and not _EVENT.match(words[-1]):
                return None  # ad öbeğinin başı nesne: "ders tablosu", "toplantı bütçesi"
            if verb["verb"].startswith(("kaydet", "kayded")) and (
                    not _EVENT.search(rest) or re.search(rf"(?<![{_W}])olarak(?![{_W}])", rest)
                    or (tokens and _dative(tokens[-1]) and not tokens[-1].startswith(_PLACES)
                        and not _EVENT.match(tokens[-1]))):
                return None  # dosya kaydetme: etkinlik yok, "pdf olarak", hedef yer ("galeriye", "word'e")
            if not _EVENT.search(rest) and (_OBJECT.search(rest) or not clock):
                return None
        source = sentence.strip() if len(sentence.strip()) == len(low) else low
        title = "".join(s for s, c in zip(source, chars) if c != "\0")
        title = " ".join(title.replace(",", " ").split()).strip(" .:;-")
        title = re.sub(r"^(?:(?:lütfen|bir|için|saat)\s+)+|(?:\s+(?:için|saat))+$", "", title, flags=re.I)
        last = lower_tr(title.split()[-1]) if title else ""
        if remind or (plan and _EVENT.match(last)):
            title = _strip_accusative(title)
        if backref_only(title):
            return None  # "bunu da yarın 10'a hatırlatma olarak ekle": neyin ekleneceği önceki konuşmada
        title = strip_fillers(title)
        return title, date, clock, hint

    def _draft(self, day, clock_time, title, end_time=None, *, replaces=None):
        start = datetime.combine(day, clock_time)
        end = datetime.combine(day, end_time) if end_time and end_time > clock_time else start + timedelta(hours=1)
        task = uuid4().hex[:12]
        payload = {"summary": title, "start": start.isoformat(), "end": end.isoformat()}
        reason = "Takvim kaydı için kullanıcı onayı gerekir."
        changed = ""
        if replaces is not None:
            try:
                approval = self.store.replace_calendar_approval(replaces, task, payload, reason)
            except ValueError:
                return _ask("Önceki taslak artık onay beklemiyor. Yeni bir takvim kaydı oluşturmamı ister misin?")
            if approval != replaces:
                changed = "Önceki onay kartı artık geçerli değil. "
        else:
            approval = self.store.pending_duplicate("secretary", "calendar_write", payload)
            if approval is not None:
                return OfficeReply(task, f"“{title}” ({start:%d.%m.%Y %H:%M}) zaten onay bekliyor; aynı kartı yeniden "
                                         "gösteriyorum, ikinci kayıt açmadım.", pending_approvals=[approval], kind="answer")
            approval = self.store.add_approval(task, "secretary", "calendar_write", payload, reason, "user")
        minutes = int((end - start).total_seconds() // 60)
        length = f"{minutes // 60} saatlik" if minutes % 60 == 0 else f"{minutes} dakikalık"
        return OfficeReply(task, changed + f"“{title}” için {start:%d.%m.%Y %H:%M} başlangıç ve {length} süreyle taslak hazırladım. "
                                 "Henüz takvime eklemedim; onaylarsan yerel takvime eklerim.",
                           pending_approvals=[approval], kind="answer")

    def _move_pending(self, sentence, title, day, today):
        """Taşıma fiili ve bekleyen taslağın adı varsa o taslak yeni güne kurulur; değilse None."""
        verb = _VERB.search(lower_tr(sentence.strip()))
        if self.store is None or not verb or not verb["verb"].startswith(_MOVE):
            return None
        from .secretary import _pending_calendar
        row = _pending_calendar(self.store, title)
        if row is None:
            return None
        payload = row["payload"]
        start, end = datetime.fromisoformat(payload["start"]), datetime.fromisoformat(payload["end"])
        if day == today and start.time() < _now_time():
            return None
        new_end = datetime.combine(day, start.time()) + (end - start)
        return self._draft(day, start.time(), payload["summary"], new_end.time() if new_end.date() == day else None,
                           replaces=row["id"])

    def _past(self, key, day, title, hint, start):
        """Bugün geçmiş saat: geçmişe kayıt açılmaz, başka saat sorulur (anahtar varsa cevap bağlanır)."""
        if key:
            self.waiting[key] = (monotonic(), day, title, hint)
        return _ask(f"Bugün saat {start:%H:%M} geçti. “{title}” için {day:%d.%m.%Y} günü başka bir saat yazar mısın?")

    def _answer(self, key, sentence):
        """Bekleyen taslağa saat cevabı. None: cevap değil (taslak bırakılır)."""
        stamp, day, title, hint = self.waiting[key]
        low = _ANSWER_HEAD.sub("", _ANSWER_TAIL.sub("", lower_tr(sentence.strip())))
        if _CANCEL.match(low):
            self.waiting.pop(key)
            return OfficeReply(uuid4().hex[:12], "Tamam, takvime eklemedim.", kind="answer")
        low = deascii(low)
        m = _CLOCK.fullmatch(low)
        found = _DATE.match(low)
        if not m and found:  # "cuma 15:00", "yarın sabah 10a": saat cevabıyla birlikte yeni gün
            rest = low[found.end():].strip()
            m = _CLOCK.fullmatch(rest) if rest else None
            if m:
                try:
                    day = _day(found, daily_chat.istanbul_today())
                except ValueError:
                    m = None
        if m:
            self.waiting.pop(key)
            start = _hour(m, hint)
            if day == daily_chat.istanbul_today() and start < _now_time():
                return self._past(key, day, title, hint, start)
            return self._draft(day, start, title, _end_time(m, start, hint))
        words = re.findall(rf"[{_W}]+", re.sub(rf"[0-9]+(?:['’][{_W}]+|[dt][ae])?", " ", low))
        if (len(low.split()) <= 4 and re.search(r"[0-9]|saat|sabah|akşam|öğle|gece", low)
                and all(w in _TIME_WORDS for w in words)):
            self.waiting.move_to_end(key)
            return _ask(f"Saati anlayamadım. “{title}” için saati 15:00 gibi yazar mısın?")
        self.waiting.pop(key)  # konu değişti: taslak bırakılır, cümle normal akışa döner
        return None

    def respond(self, key, sentence):
        # chat_id yoksa da tanınır; yalnız "saat kaçta?" sorusunun cevabını bağlamak için anahtar gerekir.
        with self.lock:
            if key in self.waiting and monotonic() - self.waiting[key][0] >= TTL:
                self.waiting.pop(key)
            if _is_example(lower_tr(sentence)):
                self.waiting.pop(key, None)
                return OfficeReply(uuid4().hex[:12], EXAMPLE_TEXT, kind="answer")
            parsed = self._parse(sentence)
            if parsed is None:
                return self._answer(key, sentence) if key in self.waiting else None
            self.waiting.pop(key, None)
            title, date, clock, hint = parsed
            if _STOP.search(lower_tr(title)):
                return OfficeReply(uuid4().hex[:12], "Takvime bir şey eklemedim.", kind="answer")
            today = daily_chat.istanbul_today()
            try:
                day = _day(date, today) if date else today
            except ValueError:
                return _ask("Bu tarih geçerli değil. Tarihi tekrar yazar mısın?")
            if not title:
                when = " ".join(x for x in (f"{day:%d.%m.%Y}" if date else "",
                                            f"{_hour(clock, hint):%H:%M}" if clock else "") if x)
                what = "neyi hatırlatayım" if "hatırlat" in lower_tr(sentence) else "takvime ne ekleyeyim"
                return _ask(f"{when} için {what}? Etkinliğin adını yazar mısın?" if when
                            else f"{what[0].upper()}{what[1:]}? Etkinliği, günü ve saatiyle yazar mısın?")
            if not clock and (moved := self._move_pending(sentence, title, day, today)) is not None:
                return moved  # "mat quizini yarına al": bekleyen aynı taslak yeni güne, saati korunarak
            if not clock:
                if key:
                    self.waiting[key] = (monotonic(), day, title, hint)
                    while len(self.waiting) > 128:
                        self.waiting.popitem(last=False)
                    return _ask(f"{day:%d.%m.%Y} için “{title}” saat kaçta?")
                return _ask(f"{day:%d.%m.%Y} için “{title}” saat kaçta? Saatiyle birlikte yazar mısın (ör. 15:00'e)?")
            clock_time = _hour(clock, hint)
            if date and date.groupdict().get("weekday") and day == today and clock_time < _now_time():
                day += timedelta(days=7)  # bugünün adı verildi ama saat geçti: gelecek hafta
            if not date and clock_time < _now_time():
                day += timedelta(days=1)  # tarih yok ve saat geçti: yarın
            if day == today and clock_time < _now_time():
                return self._past(key, day, title, hint, clock_time)
            return self._draft(day, clock_time, title, _end_time(clock, clock_time, hint))
