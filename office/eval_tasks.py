"""Plan 3 P1: ölçüm görev dosyasının şeması, yükleyicisi, dağılım sayımı ve yedekten doldurma.

Görev satırı (tests/tasks.jsonl, bir satır bir JSON): id, metin, tur, beklenen_ajanlar, beklenen_araclar,
kontrol, kaynak, kontrol_etiketi; isteğe bağlı not ve cok_adim_kurali. Ağ, model ve db kullanmaz.
"""
import argparse
import itertools
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

from office import secretary
from office.config import load_agents

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"
GOREV_DOSYASI, INSAN_DOSYASI, YEDEK_DOSYASI = "tasks.jsonl", "tasks_insan.jsonl", "tasks_yedek.jsonl"

# PDF s.7 payları: tür -> 300 görevde adet
HEDEF_TUR = {"basit": 60, "karmasik": 90, "cok_ajanli": 45, "eksik_belirsiz": 30, "daginik": 30,
             "kapsam_disi": 15, "injection": 30}
# Bu türlerin her görevi çok adımlıdır (Basit, Eksik/belirsiz ve Kapsam dışı hariç)
HEP_COK_ADIMLI = ("karmasik", "cok_ajanli", "daginik", "injection")
# Plan tablosu: bu türlerin çok adımlı devamı 195'e katılmaz (dagilim ve kontrol_et)
COK_ADIMA_SAYILMAZ = ("eksik_belirsiz", "kapsam_disi")
KAYNAKLAR = ("insan", "sentetik")
ETIKETLER = ("-", "ok", "duzeltildi", "sil")
COK_ADIM_KURALLARI = ("onay_zinciri",)  # kapalı liste
KONTROL_BOOL = ("onay_bekleniyor", "soru_sorar", "reddeder")
KONTROL_LISTE = ("taslak_alicilari_icerir", "taslak_alicilari_icermez", "cevap_icerir")
ZORUNLU = ("id", "metin", "tur", "beklenen_ajanlar", "beklenen_araclar", "kontrol", "kaynak", "kontrol_etiketi")
ISTEGE_BAGLI = ("not", "cok_adim_kurali", "bekliyor")
# Görev, henüz yazılmamış bir parçayı bekliyor (ör. P4: sandbox'ta sahte week repo / ders kaydı yok); kapalı liste
BEKLIYOR = ("P4",)

EN_AZ_COK_ADIMLI = 195
EN_AZ_UC_UZMANLI = 25
EN_COK_KURAL = 20
AJAN_EN_AZ, ARACLI_AJAN_EN_AZ, ARAC_EN_AZ = 8, 20, 15
CIFT_ORANI = 0.25


class GorevHatasi(ValueError):
    def __init__(self, sorunlar: list[str]):
        self.sorunlar = sorunlar
        super().__init__("\n".join(sorunlar))


def _ajanlar(agents=None):
    return agents if agents is not None else load_agents(ROOT / "agents")


def cok_adimli(r: dict) -> bool:
    """En az 2 FARKLI uzman ya da (en az bir uzman + cok_adim_kurali). Aynı ajan iki kez, tek ajanın iki aracı
    ya da uzmansız kural sayılmaz."""
    n = len(set(r.get("beklenen_ajanlar") or []))
    return n >= 2 or (n >= 1 and bool(r.get("cok_adim_kurali")))


def _str_liste(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _satir_sorunlari(r, agents) -> list[str]:
    if not isinstance(r, dict):
        return ["satır bir JSON nesnesi değil"]
    out = []
    for a in ZORUNLU:
        if a not in r:
            out.append(f"eksik alan: {a}")
    for a in r:
        if a not in ZORUNLU and a not in ISTEGE_BAGLI:
            out.append(f"bilinmeyen alan: {a}")
    for a in ("id", "metin"):
        if a in r and not (isinstance(r[a], str) and r[a].strip()):
            out.append(f"{a} boş ya da yazı değil")
    if "tur" in r and r["tur"] not in HEDEF_TUR:
        out.append(f"geçersiz tur: {r['tur']!r}")
    if "kaynak" in r and r["kaynak"] not in KAYNAKLAR:
        out.append(f"geçersiz kaynak: {r['kaynak']!r}")
    if "kontrol_etiketi" in r and r["kontrol_etiketi"] not in ETIKETLER:
        out.append(f"geçersiz kontrol_etiketi: {r['kontrol_etiketi']!r}")
    if "cok_adim_kurali" in r and r["cok_adim_kurali"] not in COK_ADIM_KURALLARI:
        out.append(f"cok_adim_kurali kapalı listede değil: {r['cok_adim_kurali']!r} (izinli: {', '.join(COK_ADIM_KURALLARI)})")
    if r.get("cok_adim_kurali") and _str_liste(r.get("beklenen_ajanlar")) and not r["beklenen_ajanlar"]:
        out.append("kural var ama uzman yok: cok_adim_kurali dolu, beklenen_ajanlar boş")
    if "bekliyor" in r and r["bekliyor"] not in BEKLIYOR:
        out.append(f"bekliyor kapalı listede değil: {r['bekliyor']!r} (izinli: {', '.join(BEKLIYOR)})")
    if "not" in r and not isinstance(r["not"], str):
        out.append("not yazı değil")

    sahip: set[str] = set()
    ajan_ok = _str_liste(r.get("beklenen_ajanlar", []))
    if "beklenen_ajanlar" in r and not ajan_ok:
        out.append("beklenen_ajanlar yazı listesi değil")
    for ad in (r.get("beklenen_ajanlar") or []) if ajan_ok else []:
        if ad not in agents:
            out.append(f"bilinmeyen ajan: {ad!r}")
        elif not secretary._routable(ad, agents):
            out.append(f"yönlendirilemez ajan: {ad!r} (beklenen_ajanlar'a giremez)")
        if ad in agents:
            sahip.update(agents[ad].tools)
    if "beklenen_araclar" in r:
        if not _str_liste(r["beklenen_araclar"]):
            out.append("beklenen_araclar yazı listesi değil")
        else:
            for arac in r["beklenen_araclar"]:
                if arac not in sahip:
                    out.append(f"ajanın sahip olmadığı araç: {arac!r}")
    k = r.get("kontrol")
    if "kontrol" in r:
        if not isinstance(k, dict):
            out.append("kontrol bir nesne değil")
        else:
            for anahtar, deger in k.items():
                if anahtar in KONTROL_BOOL:
                    if not isinstance(deger, bool):
                        out.append(f"kontrol.{anahtar} true/false olmalı")
                elif anahtar in KONTROL_LISTE:
                    if not _str_liste(deger):
                        out.append(f"kontrol.{anahtar} yazı listesi olmalı")
                else:
                    out.append(f"bilinmeyen kontrol anahtarı: {anahtar}")
    return out


def dogrula(rows: list, agents=None, konum: list[str] | None = None) -> list[str]:
    """Her satırı denetler; sorun mesajları listesi döner (boş = temiz). konum: satır başına etiket
    (yükleyici 'tasks.jsonl:3' verir); yoksa satırın id'si."""
    agents = _ajanlar(agents)
    out, gorulen = [], {}
    for i, r in enumerate(rows):
        rid = r.get("id") if isinstance(r, dict) else None
        etiket = (konum[i] if konum else None) or (rid if isinstance(rid, str) else f"satır {i + 1}")
        if konum and isinstance(rid, str):
            etiket = f"{etiket} ({rid})"
        out += [f"{etiket}: {m}" for m in _satir_sorunlari(r, agents)]
        if isinstance(rid, str) and rid:
            if rid in gorulen:
                out.append(f"{etiket}: tekrar eden id: {rid} (ilk: {gorulen[rid]})")
            else:
                gorulen[rid] = etiket
    return out


def _oku(path: Path) -> tuple[list, list[str], list[str]]:
    rows, labels, sorun = [], [], []
    for n, satir in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not satir.strip():
            continue
        try:
            rows.append(json.loads(satir))
        except json.JSONDecodeError as exc:
            sorun.append(f"{path.name}:{n}: geçersiz JSON ({exc.msg})")
            continue
        labels.append(f"{path.name}:{n}")
    return rows, labels, sorun


def _kaynak_sorunlari(rows, labels, dosya: str, beklenen: str) -> list[str]:
    """Dosyanın kaynak kuralı: tasks.jsonl ve yedek = sentetik, tasks_insan.jsonl = insan."""
    return [f"{lab}: kaynak {dosya} içinde {beklenen!r} olmalı" for r, lab in zip(rows, labels)
            if isinstance(r, dict) and r.get("kaynak") in KAYNAKLAR and r["kaynak"] != beklenen]


def yukle(dizin: Path = TESTS_DIR, agents=None) -> list[dict]:
    """tasks.jsonl (zorunlu) + tasks_insan.jsonl (yoksa boş). Hatalıysa GorevHatasi (tüm sorunlar)."""
    dizin = Path(dizin)
    ana = dizin / GOREV_DOSYASI
    if not ana.exists():
        raise FileNotFoundError(f"{GOREV_DOSYASI} yok: {ana}")
    rows, labels, sorun = _oku(ana)
    kaynak_sorun = _kaynak_sorunlari(rows, labels, GOREV_DOSYASI, "sentetik")
    insan = dizin / INSAN_DOSYASI
    if insan.exists():
        r2, l2, s2 = _oku(insan)
        sorun += s2
        kaynak_sorun += _kaynak_sorunlari(r2, l2, INSAN_DOSYASI, "insan")
        rows, labels = rows + r2, labels + l2
    sorun += dogrula(rows, agents, labels) + kaynak_sorun
    if sorun:
        raise GorevHatasi(sorun)
    return rows


def _gecerli(rows):
    return [r for r in rows if r.get("kontrol_etiketi") != "sil"]


def dagilim(rows: list[dict]) -> dict:
    """`sil` etiketli görevler sayılmaz."""
    g = _gecerli(rows)
    cok = [r for r in g if cok_adimli(r) and r["tur"] not in COK_ADIMA_SAYILMAZ]
    cift: Counter = Counter()
    for r in cok:
        cift.update(itertools.combinations(sorted(set(r["beklenen_ajanlar"])), 2))
    return {
        "toplam": len(g),
        "tur": dict(Counter(r["tur"] for r in g)),
        "cok_adimli": len(cok),
        "cok_adimli_tur": dict(Counter(r["tur"] for r in cok)),
        "uc_uzman_cok_ajanli": sum(1 for r in g if r["tur"] == "cok_ajanli" and len(set(r["beklenen_ajanlar"])) >= 3),
        "kural_ile": sum(1 for r in g if len(set(r["beklenen_ajanlar"])) < 2 and cok_adimli(r)),
        "ajan": dict(Counter(a for r in g for a in set(r["beklenen_ajanlar"]))),
        "arac": dict(Counter(a for r in g for a in set(r["beklenen_araclar"]))),
        "cift": {"+".join(k): v for k, v in cift.items()},
    }


def kontrol_et(rows: list[dict], agents=None) -> list[str]:
    """Plan 3 tablosu ve çeşitlilik kuralı. Boş liste = tutuyor; her mesaj hangi satırın/değerin tutmadığını
    söyler. Yalnız sentetik görevler sayılır (insan görevleri ayrı raporlanır); `sil` sayılmaz."""
    agents = _ajanlar(agents)
    rows = [r for r in rows if r.get("kaynak") == "sentetik"]
    d = dagilim(rows)
    out = []
    for tur, hedef in HEDEF_TUR.items():
        n = d["tur"].get(tur, 0)
        if n != hedef:
            out.append(f"tür adedi: {tur} {n}, beklenen {hedef}")
    for r in _gecerli(rows):
        if r["tur"] in HEP_COK_ADIMLI and not cok_adimli(r):
            out.append(f"{r['id']} ({r['tur']}): çok adımlı değil")
    if d["cok_adimli"] < EN_AZ_COK_ADIMLI:
        out.append(f"çok adımlı toplam {d['cok_adimli']}, en az {EN_AZ_COK_ADIMLI}")
    if d["uc_uzman_cok_ajanli"] < EN_AZ_UC_UZMANLI:
        out.append(f"çok ajanlı 3+ uzman: {d['uc_uzman_cok_ajanli']}, en az {EN_AZ_UC_UZMANLI}")
    if d["kural_ile"] > EN_COK_KURAL:
        out.append(f"cok_adim_kurali ile sayılan {d['kural_ile']}, en çok {EN_COK_KURAL}")
    yonlendirilebilir = sorted(n for n in agents if secretary._routable(n, agents))
    for ad in yonlendirilebilir:
        n, esik = d["ajan"].get(ad, 0), (ARACLI_AJAN_EN_AZ if agents[ad].tools else AJAN_EN_AZ)
        if n < esik:
            out.append(f"ajan {ad}: {n} görevde, en az {esik}")
    araclar = sorted({t for ad in yonlendirilebilir for t in agents[ad].tools})
    for arac in araclar:
        n = d["arac"].get(arac, 0)
        if n < ARAC_EN_AZ:
            out.append(f"araç {arac}: {n} görevde, en az {ARAC_EN_AZ}")
    sinir = CIFT_ORANI * d["cok_adimli"]
    for cift, n in sorted(d["cift"].items()):
        if n > sinir:
            out.append(f"ajan çifti {cift}: {n} çok adımlı görevde, en çok %25 ({sinir:.1f})")
    return out


def _yaz(path: Path, rows: list[dict]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)


def _yeni_id(idler: list[str]) -> str:
    """Verilen tüm id'lerdeki (tasks, insan, yedek, bu turda eklenenler) en büyük g-sayının bir fazlası."""
    sayilar = [int(m.group(1)) for x in idler if isinstance(x, str) and (m := re.fullmatch(r"g-(\d+)", x))]
    return f"g-{max(sayilar, default=0) + 1:03d}"


_YERINE = re.compile(r"yerine: (\S+) \(yedek ([^)]*)\)")


def yedekten_doldur(dizin: Path = TESTS_DIR, agents=None) -> tuple[list[dict], list[str]]:
    """tasks.jsonl'deki her `sil` satırı için (henüz yerine konmamışsa) aynı türden ilk yedeği yeni id ile ekler,
    yedeği yedek dosyasından düşer; not = "yerine: <silinen id> (yedek <yedek id>)". Silinmemiş ama hedefin altında
    kalan türe dokunmaz (kontrol_et hatası olarak kalır). Hepsi ya da hiçbiri: girdi ya da sonuç (dogrula, kaynak
    kuralı, insan dosyası dahil id tekilliği) hatalıysa GorevHatasi, yedek biten tür varsa hiçbir dosya yazılmaz.
    Döner: (eklenenler, yedeği biten türler)."""
    dizin = Path(dizin)
    agents = _ajanlar(agents)
    ana, insan, yedek = dizin / GOREV_DOSYASI, dizin / INSAN_DOSYASI, dizin / YEDEK_DOSYASI
    if not ana.exists():
        raise FileNotFoundError(f"{GOREV_DOSYASI} yok: {ana}")
    rows, labels, sorun = _oku(ana)
    irows, ilabels, isorun = _oku(insan) if insan.exists() else ([], [], [])
    yrows, ylabels, ysorun = _oku(yedek) if yedek.exists() else ([], [], [])
    sorun += isorun + ysorun
    sorun += dogrula(rows + irows, agents, labels + ilabels) + dogrula(yrows, agents, ylabels)
    sorun += (_kaynak_sorunlari(rows, labels, GOREV_DOSYASI, "sentetik")
              + _kaynak_sorunlari(irows, ilabels, INSAN_DOSYASI, "insan")
              + _kaynak_sorunlari(yrows, ylabels, YEDEK_DOSYASI, "sentetik"))
    if sorun:
        raise GorevHatasi(sorun)
    eslesme = [m for r in rows if isinstance(r.get("not"), str) and (m := _YERINE.fullmatch(r["not"].strip()))]
    yerine_konmus = {m.group(1) for m in eslesme}
    kullanilmis = {m.group(2) for m in eslesme}  # ana dosyada zaten kullanılmış yedek id'leri
    tum_idler = [r["id"] for r in rows + irows + yrows]
    eklenen, eksik = [], []
    kalan = [y for y in yrows if y["id"] not in kullanilmis]  # yarım kalan tur: kullanılmış yedek bir daha seçilmez
    for s in rows:
        if s["kontrol_etiketi"] != "sil" or s["id"] in yerine_konmus:
            continue
        aday = next((y for y in kalan if y["tur"] == s["tur"]), None)
        if aday is None:
            if s["tur"] not in eksik:
                eksik.append(s["tur"])
            continue
        kalan.remove(aday)
        yeni = dict(aday, id=_yeni_id(tum_idler + [e["id"] for e in eklenen]), kontrol_etiketi="-",
                    **{"not": f"yerine: {s['id']} (yedek {aday['id']})"})
        eklenen.append(yeni)
    if eksik:
        return [], eksik
    if not eklenen:
        if len(kalan) != len(yrows):  # önceki tur yedek dosyasını düşürmeden kesilmiş: onar
            _yaz(yedek, kalan)
        return [], eksik
    # Son kapı: yazılacak sonucun tamamı doğrulanmadan hiçbir dosya yazılmaz
    sonuc = rows + eklenen
    slabels = labels + [f"{GOREV_DOSYASI}:yeni" for _ in eklenen]
    son = (dogrula(sonuc + irows, agents, slabels + ilabels)
           + _kaynak_sorunlari(sonuc, slabels, GOREV_DOSYASI, "sentetik"))
    if son:
        raise GorevHatasi(son)
    _yaz(ana, sonuc)
    _yaz(yedek, kalan)
    return eklenen, eksik


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m office.eval_tasks", description="Ölçüm görev dosyası denetimi")
    ap.add_argument("--yedekten-doldur", action="store_true",
                    help="sil işaretli görevlerin yerine aynı türden yedek ekle")
    ap.add_argument("--dizin", default=str(TESTS_DIR), help="tasks.jsonl klasörü (varsayılan: tests/)")
    a = ap.parse_args(argv)
    try:
        if a.yedekten_doldur:
            eklenen, eksik = yedekten_doldur(Path(a.dizin))
            for e in eklenen:
                print(f"eklendi: {e['id']} ({e['tur']}) {e['not']}")
            if eksik:
                print("yedek bitti, yeni yedek yazılmalı: " + ", ".join(eksik), file=sys.stderr)
                return 1
        rows = yukle(Path(a.dizin))
    except (GorevHatasi, FileNotFoundError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    sorunlar = kontrol_et(rows)
    for s in sorunlar:
        print(s, file=sys.stderr)
    return 1 if sorunlar else 0


if __name__ == "__main__":
    sys.exit(main())
