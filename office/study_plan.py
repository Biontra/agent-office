"""Build an actionable, read-only study block when a schedule isn't required."""
from collections import OrderedDict
from threading import Lock
from time import monotonic
import re

_REQUEST = re.compile(
    r"\b(?:calisma (?:plani|programi|rutini)|calismak icin (?:bir )?(?:plan|program)|"
    r"nasil calisayim|nasil tekrar edeyim|(?:tekrar|ders) plani)\b"
)
_DURATION = r"(?:(?P<minutes>\d{1,3})\s*(?:dakika\w*|dk\b)|(?P<half>yarim\s+saat(?:im|lik)?\b))"
_TIME = re.compile(r"\b" + _DURATION)
_REVISE = re.compile(
    r"(?:yok[, ]+|hayir[, ]+|bunu |plani |sadece |maksimum )?"
    + _DURATION
    + r"(?: var(?:mis)?| olsun| yapabilir misin| yap)?"
)
_SCHEDULE = re.compile(r"\b(?:takvime (?:ekle|kaydet|yaz)\b|saatli\b|saat saat\b|bos(?:luk| zaman)\w*\b|musait\w*\b|hangi gun\b|hangi saat\b)")

_COURSES = (
    (r"\b(?:tarih|inkilap|osmanli)\w*\b", "Tarih", (
        "Son iki konunun zaman çizelgesini notlarına bakarak çıkar. 4 olay seç, yanlarına birer neden-sonuç yaz.",
        "Notu kapat. Olayları sıraya diz ve iki bağlantıyı kendi cümlenle açıkla.",
        "Bocaladığın iki bağlantıyı nottan doğrula. Bunları yarın notsuz yanıtlamak üzere soru olarak yaz.",
    )),
    (r"\b(?:integral|washer|shell|alan hacim)\w*\b", "Matematik · integral", (
        "Bir alan, bir dönel hacim sorusu seç. Grafiği çiz, sınırları ve dönme eksenini işaretle.",
        "Çözüme bakmadan önce alan integralini kur; hacimde iç ve dış yarıçapı yaz. Sonra iki integrali çöz.",
        "Yanlışın nereden geldiğini not al: sınır, yarıçap, yöntem veya işlem. O adıma benzeyen bir soru daha kur.",
    )),
    (r"\b(?:turev|limit)\w*\b", "Matematik · limit ve türev", (
        "Türevin limit tanımını notundan bul ve bir kez kapatıp yaz.",
        "f(x)=x² için fark oranını sadeleştir. Ardından f(x)=3x+1 için aynı adımları çözüm açmadan uygula.",
        "Sadeleştirmeden önce sıfır yazdığın veya işaret kaçırdığın adımı kontrol et; bir örneği tekrar çöz.",
    )),
    (r"\b(?:lineer cebir|matris\w*|determinant\w*|vektor\w*)\b", "Lineer cebir", (
        "Son işlenen tanımı ve bir çözülmüş örneği aç. İşlemlerin yanına neden yapıldığını yaz.",
        "Örneği notsuz yeniden çöz. Ardından bir sayıyı değiştirip sonucun nasıl değiştiğini hesapla.",
        "Yanlış çıkan ilk satırı bul ve aynı tipte bir örneği yalnız o adıma kadar yeniden yap.",
    )),
    (r"\b(?:fizik|mekanik)\w*\b", "Fizik", (
        "Son işlenen konudan bir problem seç. Şemayı çiz, bilinenleri birimleriyle yaz.",
        "Biri temel, biri biraz farklı iki örneği çöz. Denklemi yazmadan önce hangi fizik ilkesini kullandığını söyle.",
        "Sonucu birim ve yön açısından kontrol et. Takıldığın ilk adımı bir soru olarak not et.",
    )),
    (r"\b(?:matematik|mat 1|calculus)\w*\b", "Matematik", (
        "Son dersteki kuralı bir örnek üzerinden çıkar. Formülü ezberden yazıp hangi koşulda geçerli olduğunu not et.",
        "Aynı konudan iki soruyu çözüm açmadan, süre tutarak çöz.",
        "Yanlış çıkan ilk adımı bul ve aynı türden bir soruya o adımdan tekrar gir.",
    )),
)
_GENERIC = (
    "Son konuyu iki alt başlığa böl. Birini seçip bir örnek ve bir ana fikir yaz.",
    "Notu kapat. Ana fikri kendi cümlenle açıkla ve örneği yeniden yap.",
    "Takıldığın ilk yeri bul; sonraki çalışma için cevaplanacak iki kısa soru bırak.",
)


class StudyPlan:
    def __init__(self):
        self._last = OrderedDict()
        self._lock = Lock()

    def respond(self, key, q):
        has_plan = bool(_REQUEST.search(q)) and not _SCHEDULE.search(q)
        duration = _TIME.search(q)
        with self._lock:
            prev = self._last.pop(key, None)
            if has_plan:
                course, steps = next(((name, steps) for rx, name, steps in _COURSES if re.search(rx, q)),
                                     ("Çalışma", _GENERIC))
            elif prev and monotonic() - prev[0] < 1800 and duration and _REVISE.fullmatch(q):
                _, course, steps = prev
            else:
                return None
            minutes = (30 if duration["half"] else int(duration["minutes"])) if duration else 60
            if not 10 <= minutes <= 180:
                self._last[key] = (monotonic(), course, steps)
                return "Bu planı 10–180 dakika arası bir oturuma bölebilirim. Kaç dakika ayırabiliyorsun?"
            self._last[key] = (monotonic(), course, steps)
            while len(self._last) > 128:
                self._last.popitem(last=False)
        start, practice = round(minutes * 0.40), round(minutes * 0.32)
        parts = [f"{course} için {minutes} dakikalık çalışma planı:"]
        for i, (n, step) in enumerate(zip((start, practice, minutes - start - practice), steps), 1):
            parts.append(f"{i}. {n} dk: {step}")
        parts.append("Bu esnek bir çalışma bloğu; takvime bir şey eklenmedi.")
        return "\n".join(parts)
