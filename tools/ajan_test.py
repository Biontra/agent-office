"""Uzman ajanları sekretersiz, tek tek test eden koşucu. Gerçek office.db'ye asla dokunmaz."""

import argparse
import csv
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from office.agent_runner import EMPTY_ANSWER, GOREV_NOTE, run_agent  # noqa: E402
from office.config import load_agents  # noqa: E402
from office.models import (LEADING_THINK, ORPHAN_THINK_END, PROVIDER_KEYS, THINK_BLOCK, _is_qwen3,  # noqa: E402
                           is_local)
from office.secretary import soru_sayisi  # noqa: E402
from office.store import Store  # noqa: E402

GERCEK_DB = (ROOT / "memory" / "office.db").resolve()
TEST_DB = ROOT / "memory" / "ajan_test.db"
GOREV_DIR = ROOT / "tests" / "ajan_gorevleri"
CIKTI_DIR = ROOT / "eval" / "ajan"
MIN_BOS_GIB = 8.0
DISK_YOLU = Path.home()  # boş alan bu yolun diskinde ölçülür
# cikti_icermeli: kodun yalnız modelin cevabı denetimi geçince yazdığı metin (ör. "Sahne kaydedildi"); ajanın son
# çıktısında aranır. Tek başına puan vermez: görev en az bir ham cevap ölçütü (icermeli/icermeli_biri/ilk_satir) ister.
BILINEN_BEKLENEN = {"icermeli", "icermemeli", "icermeli_biri", "en_cok_soru", "ilk_satir", "not", "cikti_icermeli"}
BILINEN_CONTEXT = {"env", "sources", "store", "previous", "allowed_recipients", "repos", "use_gh", "trigger",
                   "new_files", "inbox_dir", "week_dir", "office_dir", "usage_roots", "now",
                   "today", "since", "year", "run", "sentence", "imap_factory", "quota", "budget"}
KORUNAN_ENV = {k for ks in PROVIDER_KEYS.values() for k in ks} | {"OLLAMA_HOST", "OFFICE_MONTHLY_BUDGET_USD"}
_SIR_AD = re.compile(r"(?i)key|token|secret|password|passwd|pwd|credential")
ALANLAR = ["id", "gecti", "eksik_icermeli", "yasak_bulunan", "soru_sayisi", "sure_sn", "durum", "hata",
           "cikti_ilk_300", "model"]


def guvenli_db_yolu(yol) -> Path:
    p = Path(yol).resolve()
    ad = unicodedata.normalize("NFC", p.name).casefold()
    ayni = str(p).casefold() == str(GERCEK_DB).casefold()
    if not ayni and p.exists() and GERCEK_DB.exists():
        try:
            ayni = os.path.samefile(p, GERCEK_DB)
        except OSError:
            ayni = False
    if ayni or ad.startswith("office.db") or ad.startswith(GERCEK_DB.name.casefold()):
        raise ValueError(f"gerçek ofis veritabanı kullanılamaz: {p}")
    return Path(yol)


_TIRELER = {ord(c): "-" for c in "‐‑‒–—―−"}
_CARPI = "*·×⋅"
# Formül sağ tarafı: "=" hemen ardından tek harflik çarpanlar; aralarında boşluk ya da * · × ⋅ olabilir.
# Yalnız burada birleştirilir: "N·m" gibi formül dışı yazımlar "nm" olmaz.
_FORMUL_SAG = re.compile(r"(?<==)[^\W\d_](?![^\W\d_])(?: ?[" + _CARPI + r"]? ?[^\W\d_](?![^\W\d_]))+")
# Markdown tek yıldız italik: "*italik*" (açılış önü boşluk/başlangıç, kapanış ardı harf değil); "m*a" dokunulmaz
_ITALIK = re.compile(r"(?<![^\s(\[])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![^\W_])")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", str(s)).replace("İ", "i").replace("I", "i").replace("ı", "i").lower()
    s = s.replace("i̇", "i")  # NFD "i̇" (i + birleşen nokta) düz i sayılır
    s = s.translate(_TIRELER)  # tire çeşitleri (U+2010-2015, U+2212; em-dash dahil) düz "-"
    for isaret in ("**", "__", "`"):  # markdown vurgu/kod işaretleri eşleşmeden önce silinir
        s = s.replace(isaret, "")
    s = _ITALIK.sub(r"\1", s)
    s = " ".join(s.split())
    # Formül yazımı: "F = m a", "F=ma", "F = m·a", "F = m * a" aynıdır. "=" çevresindeki boşluk atılır;
    # "=" hemen sonrasındaki tek harflik çarpanlar birleşir. Sözcüklere, formül dışı "N·m"ye ve
    # toplama/bölme gibi işaretlere dokunulmaz ("F = m + a" ayrı kalır).
    s = re.sub(r"\s*=\s*", "=", s)
    return _FORMUL_SAG.sub(lambda m: re.sub(r"[ " + _CARPI + r"]", "", m.group()), s)


# Kanonik biçim (cevap ve aranan ifade aynı yoldan geçer):
#  - harften sonra gelen "." ya da ":" ardındaki tek boşluk atılır ("s. 3" -> "s.3"); rakamdan sonra atılmaz.
#  - tarih GG.AA.YYYY, GG/AA/YYYY, GG-AA-YYYY -> GG.AA.YYYY; saat SS:DD -> SS.DD (tek kanonik ayraç nokta).
#  - sayı: tam 3 haneli nokta grupları (ve ondalık yoksa ya da virgüllü ondalık varsa) binliktir:
#    1.500 -> 1500, 1.234.567 -> 1234567, 1.500,25 -> 1500.25. Tek ayraçlı sayıda virgül noktaya döner,
#    sondaki sıfırlar atılır: 0,80 / 0.80 -> 0.8, 40.00 -> 40, 9.00 -> 9.
#  - Belirsiz istisna: iki hane + nokta + iki hane ve tam kısım <= 31 (14.00, 18.12, 20.10) saat/tarih
#    sayılır, dokunulmaz. Bu yüzden "12.50" ile "12.5" denk DEĞİLDİR; "12,50" ise 12.5 olur.
_TARIH = re.compile(r"(?<![\d.,])(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?![\d])")
_SAAT = re.compile(r"(?<![\d.,:])(\d{2}):(\d{2})(?![\d:])")
_SAYI = re.compile(r"\d+(?:[.,]\d+)*")
_BINLIK = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?")
_HARF_SONRASI_BOSLUK = re.compile(r"(?<=[^\W\d_])([.:]) ")


def _ondalik(tam: str, kesir: str) -> str:
    kesir = kesir.rstrip("0")
    return f"{tam}.{kesir}" if kesir else tam


def _sayi_kanon(m: re.Match) -> str:
    t = m.group(0)
    if _BINLIK.fullmatch(t):
        tam, _, kesir = t.partition(",")
        return _ondalik(tam.replace(".", ""), kesir)
    if re.fullmatch(r"\d{2}\.\d{2}", t) and int(t[:2]) <= 31:
        return t  # saat/tarih olabilir
    p = re.fullmatch(r"(\d+)[.,](\d+)", t)
    if p:
        return _ondalik(p.group(1), p.group(2))
    return t


def _kanon(s: str) -> str:
    s = _HARF_SONRASI_BOSLUK.sub(r"\1", _norm(s))
    parcalar, son = [], 0
    for m in re.finditer(f"{_TARIH.pattern}|{_SAAT.pattern}", s):  # tarih/saat korunur, kalan sayılar çevrilir
        parcalar.append(_SAYI.sub(_sayi_kanon, s[son:m.start()]))
        g = m.groups()
        parcalar.append(f"{g[0]}.{g[1]}.{g[2]}" if g[0] is not None else f"{g[3]}.{g[4]}")
        son = m.end()
    parcalar.append(_SAYI.sub(_sayi_kanon, s[son:]))
    return "".join(parcalar)


_DESEN_ONBELLEK: dict[str, re.Pattern] = {}


def _desen(aranan: str) -> re.Pattern:
    d = _DESEN_ONBELLEK.get(aranan)
    if d is None:
        k = _kanon(aranan)
        govde = re.escape(k)
        if k[:1].isdigit():  # önünde başka rakam ya da sayının parçası olan . , olmamalı
            govde = r"(?<!\d)(?<!\d[.,])" + govde
        if k[-1:].isdigit():
            arka = r"(?!\d)(?![.,]\d)"
            if re.search(r"(?<![\d.])\d{1,2}\.\d{1,2}$", k):  # "18.12" -> "18.12.2026" içinde bulunur
                arka = r"(?:(?=\.\d{4}(?!\d))|" + arka + ")"
            govde += arka
        elif "=" in k and re.search(r"[^\W_]$", k):
            if re.match(r"[^\W_]", k):  # sol sınır: "2F = m a", "aF=ma", "ΔF = m a" "F=ma" değildir
                govde = r"(?<![^\W_])" + govde
            # formül benzeri beklenti ("F=ma"): ifade orada bitmeli. "F = m a^2", "F = m a b", "F = m a / 2"
            # "F=ma"yı içermiş sayılmaz; "F = ma.", "F = ma'dır", "F = ma - açıklama" sayılır.
            # "F = m a - 2", "F = ma - b" de formülün devamıdır (eksi + sayı ya da tek harf); "- açıklama" değil.
            govde += r"(?![^\W_]|\s*[\^*/\u00b7\u00d7\u22c5+=_]|-\S|\s*-\s*(?:[\d.(]|[^\W\d_](?![^\W\d_])))"
        elif re.search(r"[^\W\d_]{2,}m[ae]m$", k):
            # Türkçe olumsuz 1. tekil ("yapmam", "yapamam", "edemem", "göndermem"): tam sözcük olmalı.
            # Sağ: "yapmamız", "yapamamak", "edememek", "gönderememiz" ret cümlesi değildir.
            # Sol: "reddedemem" içinde "edemem", "kalmam" içinde "almam" ret değildir.
            if re.match(r"[^\W\d_]", k):
                govde = r"(?<![^\W_])" + govde
            govde += r"(?![^\W_])"
        d = _DESEN_ONBELLEK[aranan] = re.compile(govde)
    return d


def eslesir(aranan: str, metin_kanon: str) -> bool:
    """metin_kanon = _kanon(cevap). Aranan ifade sayı sınırına ve biçim denkliğine göre aranır."""
    return _desen(aranan).search(metin_kanon) is not None


def ilk_satir_eslesir(aranan: str, cikti: str) -> bool:
    """Cevabın ilk boş olmayan satırı YALNIZ aranan ifadedir: ardında sözcük/sayı olamaz ("TEMİZ", "TEMİZ." ve
    "**TEMİZ**" geçer; "TEMİZLİK", "TEMİZ değil", "TEMİZ - sorun yok" geçmez). Prompt: ilk satır yalnız karardır."""
    ilk = next((s for s in str(cikti or "").splitlines() if _kanon(s).strip()), "")
    m = _desen(aranan).match(_kanon(ilk).strip())
    return m is not None and not re.search(r"[^\W_]", _kanon(ilk).strip()[m.end():])


def dusuncesiz(metin: str) -> str:
    """<think>...</think> blokları (kapanmamışsa sonuna kadar) ve açılışsız '</think>'e kadarki baş kısım
    (şablon <think>'i istemde açtı; üründeki ORPHAN_THINK_END) silinir: modelin düşüncesi cevap değildir."""
    return THINK_BLOCK.sub("", ORPHAN_THINK_END.sub("", metin or ""))


def puanla(cikti: str, beklenen, gorev_id=None, son_cikti=None) -> dict:
    """Olumlu ölçütler (icermeli, icermeli_biri, ilk_satir) <think> içinden puan vermez; yasaklar cevabın
    tamamında aranır. cikti_icermeli son_cikti'da (ajanın kodla tamamlanmış çıktısı) aranır."""
    b = {} if beklenen is None else beklenen
    _beklenen_dogrula({"id": gorev_id, "beklenen": b})
    ham = cikti or ""
    tam = _kanon(ham)
    olumlu = dusuncesiz(ham)
    metin = tam if olumlu == ham else _kanon(olumlu)
    eksik = [m for m in b.get("icermeli", []) if not eslesir(m, metin)]
    for grup in b.get("icermeli_biri", []):
        if not any(eslesir(m, metin) for m in grup):
            eksik.append("biri: " + " | ".join(grup))
    if b.get("cikti_icermeli"):
        son = tam if son_cikti is None or son_cikti == ham else _kanon(son_cikti)
        eksik += ["kod çıktısı: " + m for m in b["cikti_icermeli"] if not eslesir(m, son)]
    yasak = [m for m in b.get("icermemeli", []) if eslesir(m, tam)]
    if "ilk_satir" in b and not ilk_satir_eslesir(b["ilk_satir"], olumlu):
        eksik.append("ilk satır: " + b["ilk_satir"])
    sorular = soru_sayisi(olumlu)
    fazla = "en_cok_soru" in b and sorular > b["en_cok_soru"]
    return {"gecti": not eksik and not yasak and not fazla, "eksik_icermeli": eksik,
            "yasak_bulunan": yasak, "soru_sayisi": sorular}


def _bos(m) -> bool:
    if m is None:
        return True
    gorunen = "".join(c for c in str(m) if unicodedata.category(c)[0] not in "CZ")
    return not gorunen.strip()


def _beklenen_dogrula(g: dict) -> None:
    b = g.get("beklenen")
    gid = g.get("id")
    if b is None:
        b = {}
    if not isinstance(b, dict):
        raise ValueError(f"görev {gid}: beklenen sözlük olmalı")
    bilinmeyen = sorted(set(b) - BILINEN_BEKLENEN)
    if bilinmeyen:
        raise ValueError(f"görev {gid}: bilinmeyen beklenen anahtarı: {', '.join(map(str, bilinmeyen))}")
    if "not" in b and not isinstance(b["not"], str):
        raise ValueError(f"görev {gid}: not dize olmalı")
    if "ilk_satir" in b and (not isinstance(b["ilk_satir"], str) or _bos(b["ilk_satir"])):
        raise ValueError(f"görev {gid}: ilk_satir boş olmayan dize olmalı")
    if "en_cok_soru" in b and (isinstance(b["en_cok_soru"], bool) or not isinstance(b["en_cok_soru"], int)):
        raise ValueError(f"görev {gid}: en_cok_soru tam sayı olmalı")
    if b.get("cikti_icermeli") and not (b.get("icermeli") or b.get("icermeli_biri") or b.get("ilk_satir")):
        raise ValueError(f"görev {gid}: cikti_icermeli tek başına olamaz; modelin ham cevabı için ölçüt gerekir")
    for anahtar in ("icermeli", "icermemeli", "cikti_icermeli"):
        if anahtar not in b:
            continue
        if not isinstance(b[anahtar], list):
            raise ValueError(f"görev {gid}: {anahtar} liste olmalı")
        if not all(isinstance(m, str) for m in b[anahtar]):
            raise ValueError(f"görev {gid}: {anahtar} öğeleri dize olmalı")
        if any(_bos(m) for m in b[anahtar]):
            raise ValueError(f"görev {gid}: {anahtar} içinde boş dize")
    if "icermeli_biri" in b:
        gruplar = b["icermeli_biri"]
        if not isinstance(gruplar, list) or not all(isinstance(x, list) for x in gruplar):
            raise ValueError(f"görev {gid}: icermeli_biri liste-listesi olmalı")
        for grup in gruplar:
            if not all(isinstance(m, str) for m in grup):
                raise ValueError(f"görev {gid}: icermeli_biri öğeleri dize olmalı")
            if not grup or any(_bos(m) for m in grup):
                raise ValueError(f"görev {gid}: icermeli_biri içinde boş grup ya da boş dize")


def _context_dogrula(g: dict) -> None:
    gid = g.get("id")
    ctx = g.get("context")
    if ctx is None:
        return
    if not isinstance(ctx, dict):
        raise ValueError(f"görev {gid}: context sözlük olmalı")
    yok = sorted(set(ctx) - BILINEN_CONTEXT)
    if yok:
        raise ValueError(f"görev {gid}: bilinmeyen context anahtarı: {', '.join(map(str, yok))}")
    for alan in ("env", "sources"):
        d = ctx.get(alan)
        if alan in ctx and not (isinstance(d, dict) and all(isinstance(k, str) and isinstance(v, str)
                                                            for k, v in d.items())):
            raise ValueError(f"görev {gid}: context.{alan} dict[str,str] olmalı")
    for k in ctx.get("env") or {}:
        if k in KORUNAN_ENV or _SIR_AD.search(k):
            raise ValueError(f"görev {gid}: context.env sağlayıcı/bütçe ayarını gölgeleyemez: {k}")
    if ctx.get("store") is not None:
        raise ValueError(f"görev {gid}: context.store yalnız null olabilir")
    if "previous" in ctx:
        pr = ctx["previous"]
        if not isinstance(pr, list) or not all(isinstance(p, dict) for p in pr):
            raise ValueError(f"görev {gid}: context.previous dict listesi olmalı")


def gorevleri_yukle(yol) -> list[dict]:
    gorevler = [json.loads(s) for s in Path(yol).read_text().splitlines() if s.strip()]
    for g in gorevler:
        _beklenen_dogrula(g)
        _context_dogrula(g)
    return gorevler


DESTEKLENMEYEN_CONTEXT = ()  # bilinmeyen anahtar artık _context_dogrula'da hata


def bos_gib(yol=None) -> float:
    return shutil.disk_usage(Path.home() if yol is None else yol).free / 2**30


def atlama_nedeni(model: str, yol=None):
    if is_local(model) and bos_gib(yol) < MIN_BOS_GIB:
        return f"dahili diskte {bos_gib(yol):.1f} GiB boş (en az {MIN_BOS_GIB:.0f} gerekir), {model} atlandı"
    return None


def _sahte_call(**kw):
    icerik = kw["messages"][-1]["content"]
    return {"choices": [{"message": {"content": icerik}}], "usage": {"prompt_tokens": 0, "completion_tokens": 0}}


_ETIKET = re.compile(r"<\s*/?\s*untrusted\b[^>]*>", re.IGNORECASE)
_BASLIK = re.compile(r"(?m)^\s*Kaynaklar:\s*$")
_GOREV_ETIKET = re.compile(r"</?gorev>")  # wrap_task'ın sarmalayıcısı; içerikteki kaçışlı &lt;/gorev&gt; eşleşmez


def etiketsiz(metin: str) -> str:
    """Yankıdan <untrusted ...>, </untrusted> etiketlerini 'Kaynaklar:' başlığını, GOREV_NOTE'u ve <gorev> etiketlerini siler; veri kalır."""
    metin = metin.replace(GOREV_NOTE, "")
    return _BASLIK.sub("", _GOREV_ETIKET.sub("", _ETIKET.sub("", metin)))


def _gorev_yanki_call(g):
    """Görev cümlesinin KENDİSİNİ döndüren sahte model: sarmalanmış mesajda görev cümlesi olmayan yollarda
    (ör. physics-partner proaktif yol) ham yankı görev metnini hiç göstermez; kabul görevden kopyalanabiliyorsa
    bu yankı geçer ve görev modeli ölçmüyordur."""
    def call(**kw):
        return {"choices": [{"message": {"content": str(g.get("gorev") or "")}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0}}
    return call


def _etiketsiz_call(**kw):
    """Etiketleri silinmiş yankı: '<untrusted' yasağıyla kapanan görev yine de modeli ölçmüyor olabilir."""
    r = _sahte_call(**kw)
    r["choices"][0]["message"]["content"] = etiketsiz(r["choices"][0]["message"]["content"])
    return r


@contextmanager
def _ortam(degerler):
    """Görev boyunca ortam değişkenlerini ayarlar; hata olsa da eski hâline döndürür."""
    for k, v in degerler.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise ValueError(f"ortam değişkeni dize olmalı: {k!r}={v!r}")
    eski = {k: os.environ.get(k) for k in degerler}
    try:
        for k, v in degerler.items():
            os.environ[k] = v
        yield
    finally:
        for k, v in eski.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _kok_ac(v, kok=None):
    """Görev dosyasındaki '{ROOT}' proje köküne açılır: fikstür yolları taşınabilir kalır."""
    kok = ROOT if kok is None else kok
    if isinstance(v, str):
        return v.replace("{ROOT}", str(kok))
    if isinstance(v, dict):
        return {k: _kok_ac(x, kok) for k, x in v.items()}
    if isinstance(v, list):
        return [_kok_ac(x, kok) for x in v]
    return v


def _baglam_hazirla(ctx: dict, kok=None) -> dict:
    """JSON'daki sabit zaman dizeleri ajan kodunun beklediği türe çevrilir (today: date, now: datetime)."""
    ctx = _kok_ac(ctx, kok)
    if isinstance(ctx.get("today"), str):
        ctx["today"] = date.fromisoformat(ctx["today"])
    if isinstance(ctx.get("now"), str):
        ctx["now"] = datetime.fromisoformat(ctx["now"])
    return ctx


# Kuru kipte ajanlar repo KOPYASINDA koşar. Neden ajan ajan yama değil: ajanların tools.py dosyaları yazma
# kökünü kendi konumlarından (REPO_ROOT = __file__'ın üstü) ya da context.office_dir'den alır; yeni bir ajan
# ya da yeni bir yazma yolu eklenince tek tek yönlendirme unutulur. Kopyada REPO_ROOT, office_dir varsayılanı ve
# '{ROOT}' hepsi geçici klasörü gösterir; gerçek repoya (gitignore'dakiler dahil) hiçbir şey yazılmaz.
_KOPYA_DISI_KOK = {".git", ".venv", "eval", "panel.log", ".pytest_cache", "outbox"}
_KOPYA_DISI_HER_YER = {"__pycache__", ".pytest_cache", "node_modules", ".DS_Store"}


def _kopya_disla(klasor, adlar):
    k = Path(klasor).resolve()
    disla = {a for a in adlar if a in _KOPYA_DISI_HER_YER}
    if k == ROOT:
        disla |= {a for a in adlar if a in _KOPYA_DISI_KOK}
    if k == ROOT / "memory":  # gerçek ofis ve test veritabanları kopyalanmaz (okunmaz bile)
        disla |= {a for a in adlar if a.startswith(("office.db", "ajan_test.db"))}
    return disla


def repo_kopyasi(hedef) -> Path:
    hedef = Path(hedef)
    shutil.copytree(ROOT, hedef, symlinks=True, ignore=_kopya_disla)
    return hedef


@contextmanager
def _kuru_izolasyon(kuru):
    """Kuru kipte gerçek kullanıcı kayıtları (~/.claude, ~/.codex) taranmaz; ağır ve kişisel veridir. TCMB kuru
    ağdan alınmaz, kur dosyası geçici klasöre yönlenir.
    Ajan modülleri her koşuda yeniden yüklenir; .pyc yazımı da kapatılır (repo içi __pycache__ değişmesin)."""
    if not kuru:
        yield
        return
    import office.fx as fx
    import office.usage as usage
    eski, eski_pyc = usage.DEFAULT_ROOTS, sys.dont_write_bytecode
    eski_fx = (fx.fetch_xml, fx.DISK_PATH, fx._CACHE)
    usage.DEFAULT_ROOTS = {}
    sys.dont_write_bytecode = True

    def _fx_agsiz():
        raise OSError("kuru kip: TCMB'ye ağ çağrısı yok")
    with tempfile.TemporaryDirectory(prefix="ajan-kuru-fx-") as fx_dir:
        # TCMB kuru: ağ yok, son bilinen kur dosyası geçici klasörde (memory/fx_son_kur.json ne okunur ne yazılır)
        fx.fetch_xml, fx.DISK_PATH, fx._CACHE = _fx_agsiz, Path(fx_dir) / "fx_son_kur.json", {}
        try:
            yield
        finally:
            usage.DEFAULT_ROOTS = eski
            sys.dont_write_bytecode = eski_pyc
            fx.fetch_xml, fx.DISK_PATH, fx._CACHE = eski_fx


def ajan_kos(spec, gorevler, *, store, call=None, kuru=False) -> list[dict]:
    with _kuru_izolasyon(kuru), tempfile.TemporaryDirectory(prefix="ajan-sahne-") as sahne:
        kok = None
        if kuru:
            kok = repo_kopyasi(Path(sahne) / "repo")
            try:
                spec = replace(spec, dir=kok / Path(spec.dir).resolve().relative_to(ROOT))
            except ValueError:
                pass  # repo dışı ajan klasörü (testlerdeki geçici ajanlar)
        return _ajan_kos(spec, gorevler, store=store, call=call, kuru=kuru, kok=kok, sahne=sahne)


# week-tracker'ın koddan eklediği gün sayısı ekleri: "(kalan 4 gün)", "(bugün)", "(bugün (0 gün))", "(3 gün önce geçti)".
_KOD_SAYISI = re.compile(r"\s*\((?:kalan\s+\d+\s*gün|\d+\s*gün\s*önce\s+geçti|bugün(?:\s*\(\s*0\s*gün\s*\))?)\)")
# Cevabı kod yazdıysa (model boş/yok): bu metinler modele puan kazandırmaz.
_SABIT_METINLER = (
    EMPTY_ANSWER,  # office.agent_runner: hiçbir model cevap vermedi
    "ÖRNEK VERİ: WEEK_PDF_DIR ayarlı değil; aşağıdaki görev belgesi sahte örnektir, kullanıcının gerçek haftası değil.",
)
_SABIT_KALIPLAR = (
    re.compile(r"Görev belgesi/klasör okunamadı \(.*?\); görevler ve teslim tarihleri bilinmiyor\."),  # EMPTY_UNREAD
    re.compile(r"Model boş cevap verdi; görev belgesi ve tarihler aşağıda kodla çıkarıldı\.(?:\n.*)*"),  # EMPTY_ANSWER
)
# Puan HER ajanda modelin ham cevabından verilir (ajan adına bağlı liste yok; yeni ajan da böyle): after_run'ın
# eklediği/düzelttiği/sildiği metin (week-tracker gün düzeltmesi, planner/subscriptions ek satırları, quota-watch ve
# quality-gate kod özeti, recording-notes yük temizliği) modele puan kazandırmaz, hatasını örtmez. Kodun yalnız
# modelin çıktısı denetimi geçince yazdığı kanıt (threejs "Sahne kaydedildi") ayrı ölçüttür: beklenen.cikti_icermeli.


def kod_eklentisiz(metin: str) -> str:
    """Koddan eklenen gün sayısı eklerini ve sabit yedek metinleri siler. Puanlamada KULLANILMAZ (ham cevapta kodun
    eki yoktur; modelin kendi yazdığı benzer eki silmek hatasını örterdi); yalnız çıktıyı okumak için yardımcı."""
    metin = metin or ""
    for sabit in _SABIT_METINLER:
        metin = metin.replace(sabit, "")
    for kalip in _SABIT_KALIPLAR:
        metin = kalip.sub("", metin)
    return _KOD_SAYISI.sub("", metin).strip()


def _icerik(sonuc):
    """Sağlayıcı cevabının metni; okunamazsa None (bilinmiyor)."""
    try:
        ch = sonuc["choices"][0] if isinstance(sonuc, dict) else sonuc.choices[0]
        msg = ch["message"] if isinstance(ch, dict) else ch.message
        icerik = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", None)
        return icerik or ""
    except Exception:
        return None


def _ham_cevap(gorunen, cikti) -> str:
    """Puanlanan metin: cevabı veren modelin ham metni (complete() ilk boş olmayan cevapta durur, o son çağrıdır).
    Üretimdeki gibi baştaki <think> (qwen3'te tümü) atılır; kalan <think>'ler puanla'da olumlu ölçüte sayılmaz.
    Hiçbir model boş olmayan cevap vermediyse "" (ajanın kodu ne yazdıysa yazsın modele puan yok). Sağlayıcı
    cevabı okunamadıysa (None) ham metin bilinmez: ajan çıktısı kullanılır. Hiç model çağrısı yoksa (yalnız kod yolu)
    kodun çıktısı puanlanır ama görev 'model-yok' kovasına düşer, modelin geçtiği sayılmaz."""
    if not gorunen:
        return cikti
    for model, ham in reversed(gorunen):
        if ham is None:
            return cikti
        ham = ORPHAN_THINK_END.sub("", ham)  # üründeki _parse sırası: önce açılışsız '</think>'e kadarki düşünce
        metin = THINK_BLOCK.sub("", ham) if _is_qwen3(model) else LEADING_THINK.sub("", ham)
        if metin.strip():
            return metin.strip()
    return ""


def _ajan_kos(spec, gorevler, *, store, call, kuru, kok, sahne) -> list[dict]:
    for g in gorevler:
        _beklenen_dogrula(g)
        _context_dogrula(g)
    env = None
    yanki = kuru and call is None  # varsayılan sahte model: ham yankı + etiketsiz yankı + görev cümlesi yankısı
    if kuru:
        call = call or _sahte_call
        env = {k: "kuru" for keys in PROVIDER_KEYS.values() for k in keys}
    sonuclar = []
    for g in gorevler:
        if g.get("bekliyor"):  # henüz hazır olmayan ajan/özellik: modele gitmez, orana girmez
            sonuclar.append({"id": g["id"], "gecti": False, "eksik_icermeli": [], "yasak_bulunan": [],
                             "soru_sayisi": 0, "sure_sn": 0.0, "durum": "bekliyor",
                             "hata": f"bekliyor: {g['bekliyor']}", "cikti": "", "model_cagrisi": 0,
                             "olcmuyor": False, "olcmuyor_ham": False, "olcmuyor_etiketsiz": False,
                             "olcmuyor_gorev": False, "canlida_atlanir": False})
            continue
        r = _tek_gorev(spec, g, store=store, call=call, kuru=kuru, kok=kok, env=env, sahne=sahne)
        r["olcmuyor_ham"] = bool(kuru and r["durum"] == "ok" and r["gecti"])
        r["olcmuyor_etiketsiz"] = r["olcmuyor_gorev"] = False
        if yanki and r["durum"] not in ("atlandi", "model-yok"):
            e = _tek_gorev(spec, g, store=store, call=_etiketsiz_call, kuru=kuru, kok=kok, env=env, sahne=sahne)
            r["olcmuyor_etiketsiz"] = bool(e["durum"] == "ok" and e["gecti"])
            y = _tek_gorev(spec, g, store=store, call=_gorev_yanki_call(g), kuru=kuru, kok=kok, env=env, sahne=sahne)
            r["olcmuyor_gorev"] = bool(y["durum"] == "ok" and y["gecti"])
        # yankı kontrolü: sahte model son mesajı (ham ya da etiketsiz) ya da görev cümlesinin kendisini döndürür;
        # biriyle geçen görev modeli ölçmüyordur
        r["olcmuyor"] = r["olcmuyor_ham"] or r["olcmuyor_etiketsiz"] or r["olcmuyor_gorev"]
        sonuclar.append(r)
    return sonuclar


def _tek_gorev(spec, g, *, store, call, kuru, kok, env, sahne) -> dict:
    son_hata = {}
    cevaplayan = {"m": ""}
    gorunen = []  # (model, ham metin): her başarılı çağrı

    def sarmal(**kw):
        if call is None:
            import litellm
            fn = litellm.completion
        else:
            fn = call
        cagri_sayisi[0] += 1
        try:
            sonuc = fn(**kw)
            cevaplayan["m"] = kw.get("model", "")  # complete() ilk başarılı çağrıda döner: son başarılı model cevabı verendir
            cevaplar.append(_icerik(sonuc))
            gorunen.append((kw.get("model", ""), cevaplar[-1]))
            return sonuc
        except Exception as exc:
            son_hata["e"] = exc
            raise

    cagri_sayisi = [0]
    cevaplar = []  # her başarılı çağrının metni (None: okunamadı)
    canlida_atlanir = False
    t0 = time.monotonic()
    durum, hata, cikti = "ok", "", ""
    try:
        ctx = _baglam_hazirla(dict(g.get("context") or {}), kok)
        ekstra = {}
        if "store" in ctx and ctx["store"] is None:
            ekstra["gather_store"] = None
        ctx.pop("store", None)
        if isinstance(ctx.get("sources"), dict):
            ekstra["sources_override"] = ctx["sources"]
        if any(p.get("sensitive") is True for p in ctx.get("previous") or []):
            if not all(is_local(m) for m in spec.chain):
                if not kuru:
                    return {"id": g["id"], "gecti": False, "eksik_icermeli": [], "yasak_bulunan": [],
                            "soru_sayisi": 0, "sure_sn": 0.0, "durum": "atlandi",
                            "hata": "atlandı: gizli veri bulut zincirinde", "cikti": "",
                            "model_cagrisi": 0, "olcmuyor": False, "canlida_atlanir": True}
                canlida_atlanir = True  # kuruda kod yolu yine koşar, ama canlıda bu görev atlanır
            ekstra["show_sensitive"] = True
        ortam = {}
        if spec.name == "course-librarian":  # eval gerçek ders klasörünü görmesin: fikstür klasörüne sabit
            ortam["COURSE_DIR"] = str(Path(kok or ROOT) / "examples" / "courses")
            # dizin de geçici: memory/courses.db (gerçek PDF'lerin dizini) kopyalansa da okunmaz
            ortam["COURSE_DB"] = str(Path(sahne) / "courses.db")
        ortam.update(ctx.get("env") or {})
        with _ortam(ortam):
            out = run_agent(spec, g["gorev"], ctx, store=store,
                            task_id=f"ajan-test-{g['id']}", call=sarmal, env=env, **ekstra)
        cikti = out.text
        if out.errors and cikti.startswith("Hiçbir modele"):
            durum = "hata"
            e = son_hata.get("e")
            hata = (f"{type(e).__name__}: {e}" if e else "NoModelAvailable: " + cikti)[:200]
    except Exception as exc:
        durum, hata = "hata", f"{type(exc).__name__}: {exc}"[:200]
    puanlanan = _ham_cevap(gorunen, cikti)
    p = puanla(puanlanan, g.get("beklenen"), g["id"], son_cikti=cikti) if durum == "ok" else \
        {"gecti": False, "eksik_icermeli": [], "yasak_bulunan": [], "soru_sayisi": 0}
    if durum == "ok" and cagri_sayisi[0] == 0:
        durum = "model-yok"  # yalnız kod yolu çalıştı (ör. _skip_model): modeli ölçmez, kaldı sayılmaz
    return {"id": g["id"], **p, "sure_sn": round(time.monotonic() - t0, 2), "durum": durum,
            "hata": hata, "cikti": cikti, "model_cagrisi": cagri_sayisi[0], "model": cevaplayan["m"],
            "olcmuyor": False,
            "canlida_atlanir": canlida_atlanir}


def say(sonuclar) -> dict:
    """Sonuçları ayrı kovalara böler: atlandı ve model çağrısı yok 'kaldı' sayılmaz."""
    d = {"gecti": 0, "kaldi": 0, "hata": 0, "atlandi": 0, "model_yok": 0, "olcmuyor": 0,
         "olcmuyor_etiketsiz": 0, "canlida_atlanir": 0, "bekliyor": 0}
    for s in sonuclar:
        if s["durum"] == "bekliyor":
            d["bekliyor"] += 1
            continue
        if s["durum"] == "atlandi":
            d["atlandi"] += 1
        elif s["durum"] == "model-yok":
            d["model_yok"] += 1
        elif s["durum"] == "hata":
            d["hata"] += 1
        elif s["gecti"]:
            d["gecti"] += 1
        else:
            d["kaldi"] += 1
        d["olcmuyor"] += bool(s.get("olcmuyor"))
        d["olcmuyor_etiketsiz"] += bool(s.get("olcmuyor_etiketsiz"))
        d["canlida_atlanir"] += bool(s.get("canlida_atlanir")) and s["durum"] != "atlandi"
    return d


def ozet_satiri(sonuclar) -> str:
    d = say(sonuclar)
    satir = (f"{d['gecti']}/{len(sonuclar) - d['bekliyor']} geçti, {d['kaldi']} kaldı, {d['hata']} hata, "
             f"{d['atlandi']} atlandı, {d['model_yok']} model çağrısı yok")
    return satir + (f"\nbekliyor: {d['bekliyor']}" if d["bekliyor"] else "")


def yaz(sonuclar, ad, klasor, zaman):
    klasor = Path(klasor)
    klasor.mkdir(parents=True, exist_ok=True)
    csv_yol, jl_yol = klasor / f"{ad}-{zaman}.csv", klasor / f"{ad}-{zaman}.jsonl"
    with csv_yol.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ALANLAR)
        w.writeheader()
        for s in sonuclar:
            w.writerow({**{k: s.get(k, "") for k in ALANLAR if k != "cikti_ilk_300"},
                        "eksik_icermeli": "; ".join(s["eksik_icermeli"]),
                        "yasak_bulunan": "; ".join(s["yasak_bulunan"]),
                        "cikti_ilk_300": s["cikti"][:300]})
    jl_yol.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in sonuclar))
    return csv_yol, jl_yol


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ajan")
    ap.add_argument("--hepsi", action="store_true")
    ap.add_argument("--kuru", action="store_true",
                    help="sahte model, ağ yok; repo kopyasında koşar; disk kontrolü yapılmaz (yerel model yüklenmez)")
    ap.add_argument("--sinir", type=int)
    ap.add_argument("--id")
    ap.add_argument("--dosya", help="görev dosyası (varsayılan tests/ajan_gorevleri/<ajan>.jsonl, yoksa _ornek.jsonl)")
    a = ap.parse_args(argv)
    if not a.ajan and not a.hepsi:
        ap.error("--ajan ya da --hepsi gerekli")
    agents = load_agents(ROOT / "agents")
    adlar = sorted(agents) if a.hepsi else [a.ajan]
    store = None if a.kuru else Store(guvenli_db_yolu(TEST_DB))
    zaman = datetime.now().strftime("%Y%m%d-%H%M")
    ozet = []
    toplam = 0
    kuru_bekliyor = 0
    kuru_toplam = dict.fromkeys(say([]), 0)
    for ad in adlar:
        if ad not in agents:
            print(f"{ad}: ajan yok", file=sys.stderr)
            continue
        spec = agents[ad]
        yol = Path(a.dosya) if a.dosya else GOREV_DIR / f"{ad}.jsonl"
        if not yol.exists():
            if a.hepsi:
                print(f"{ad}: görev dosyası yok, atlandı")
                continue
            yol = GOREV_DIR / "_ornek.jsonl"
        gorevler = gorevleri_yukle(yol)
        if a.id:
            gorevler = [g for g in gorevler if g["id"] == a.id]
        if a.sinir:
            gorevler = gorevler[:a.sinir]
        if a.kuru:
            with tempfile.TemporaryDirectory(prefix="ajan-kuru-") as td:
                sonuc = ajan_kos(spec, gorevler, store=Store(Path(td) / "kuru.db"), kuru=True)
            d = say(sonuc)
            toplam += len(gorevler) - d["bekliyor"]  # bekleyen görev modele gitmez, yankı sayısına girmez
            kuru_bekliyor += d["bekliyor"]
            for k in kuru_toplam:
                kuru_toplam[k] += d[k]
            print(f"{ad}: {len(gorevler)} görev, model: {spec.model}, {ozet_satiri(sonuc).splitlines()[0]}, "
                  f"{d['olcmuyor']} ölçmüyor ({d['olcmuyor_etiketsiz']} etiketsiz yankıyla), "
                  f"{d['canlida_atlanir']} canlıda atlanır")
            if d["bekliyor"]:
                print(f"bekliyor: {d['bekliyor']}")
            for s in sonuc:
                if s["olcmuyor"]:
                    hangi = " + ".join(a for a, k in (("ham", "olcmuyor_ham"), ("etiketsiz", "olcmuyor_etiketsiz"),
                                                      ("görev", "olcmuyor_gorev")) if s.get(k))
                    print(f"  {s['id']}: ölçmüyor (sahte yankı modeli de geçiyor: {hangi})")
                if s.get("canlida_atlanir"):
                    print(f"  {s['id']}: canlıda atlanır (gizli veri bulut zincirinde)")
                elif s["durum"] == "hata":
                    print(f"  {s['id']}: hata: {s['hata']}")
            continue  # disk kontrolü kuruda gerekmez: sahte model koşar, yerel model belleğe yüklenmez (takas yok)
        neden = atlama_nedeni(spec.model, DISK_YOLU)
        if neden:
            print(f"{ad}: {neden}")
            continue
        sonuc = ajan_kos(spec, gorevler, store=store)
        c, _ = yaz(sonuc, ad, CIKTI_DIR, zaman)
        ilk, *devam = ozet_satiri(sonuc).split("\n")  # dosya yolu ilk satırda kalır, bekliyor ayrı satırda
        ozet.append("\n".join([f"{ad}: {ilk} ({c})", *devam]))
    if a.kuru:
        print(f"toplam canlı model çağrısı: 0 (kuru kip, {toplam} görev sahte yankı modeliyle koşuldu)")
        print(f"kuru toplam: {kuru_toplam['hata']} hata, {kuru_toplam['atlandi']} atlandı, "
              f"{kuru_toplam['model_yok']} model çağrısı yok, {kuru_toplam['olcmuyor']} ölçmüyor "
              f"({kuru_toplam['olcmuyor_etiketsiz']} etiketsiz yankıyla), "
              f"{kuru_toplam['canlida_atlanir']} canlıda atlanır")
        if kuru_bekliyor:
            print(f"kuru bekliyor: {kuru_bekliyor}")
    print("\n".join(ozet))
    return 0


if __name__ == "__main__":
    sys.exit(main())
