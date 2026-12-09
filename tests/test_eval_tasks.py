"""P1: görev şeması, yükleyici, dağılım ve yedekten doldurma (ağ yok, model yok, gerçek db yok)."""
import itertools
import json
from pathlib import Path

import pytest

from office import eval_tasks as et
from office.config import load_agents

ROOT = Path(__file__).resolve().parents[1]
AGENTS = load_agents(ROOT / "agents")
ROUTABLE = sorted(n for n in AGENTS if n not in ("quality-gate", "physics-partner"))


def tools_of(names):
    out = []
    for n in names:
        out += [t for t in (AGENTS[n].tools if n in AGENTS else []) if t not in out]
    return out


def row(i, tur="basit", ajanlar=("inbox",), **extra):
    r = {"id": f"g-{i:03d}", "metin": f"örnek cümle {i}", "tur": tur, "beklenen_ajanlar": list(ajanlar),
         "beklenen_araclar": tools_of(ajanlar), "kontrol": {}, "kaynak": "sentetik", "kontrol_etiketi": "-"}
    r.update(extra)
    return r


def problems(r, **kw):
    return et.dogrula([r], AGENTS, **kw)


def full_set():
    """300 geçerli sentetik görev: tablodaki tür adetleri, 195 çok adımlı, 25 üç uzmanlı, çeşitlilik tutar."""
    pairs = list(itertools.combinations(ROUTABLE, 2))
    triples = list(itertools.combinations(ROUTABLE, 3))
    rows, n, k = [], 0, 0

    def add(tur, ajanlar):
        nonlocal n
        n += 1
        rows.append(row(n, tur, ajanlar))

    for tur, adet, grup in (("basit", 60, 1), ("karmasik", 90, 2), ("cok_ajanli", 45, 3),
                            ("eksik_belirsiz", 30, 0), ("daginik", 30, 2), ("kapsam_disi", 15, 0),
                            ("injection", 30, 2)):
        for j in range(adet):
            if grup == 0:
                add(tur, ())
            elif grup == 1:
                add(tur, (ROUTABLE[j % 10],))
            elif grup == 2:
                add(tur, pairs[k % len(pairs)]); k += 1
            else:
                add(tur, triples[(j * 5) % len(triples)] if j < 25 else pairs[k % len(pairs)]); k += 1
    return rows


def write(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


# ---------- doğrulama: her reddetme ayrı mesajla ----------

def test_gecerli_satir_temiz():
    assert problems(row(1)) == []


def test_eksik_alan_reddedilir():
    r = row(1)
    del r["metin"]
    out = problems(r)
    assert len(out) == 1 and "eksik alan" in out[0] and "metin" in out[0] and "g-001" in out[0]


def test_bilinmeyen_ajan_reddedilir():
    out = problems(row(1, ajanlar=("hayalet",)))
    assert len(out) == 1 and "bilinmeyen ajan" in out[0] and "hayalet" in out[0]


def test_ajanin_sahip_olmadigi_arac_reddedilir():
    r = row(1, ajanlar=("inbox",))
    r["beklenen_araclar"] = ["git.status"]  # project-watch'un aracı
    out = problems(r)
    assert len(out) == 1 and "sahip olmadığı araç" in out[0] and "git.status" in out[0]


def test_baska_ajanin_araci_beklenen_ajanda_varsa_gecer():
    assert problems(row(1, ajanlar=("inbox", "project-watch"))) == []


def test_tekrar_eden_id_reddedilir():
    out = et.dogrula([row(1), row(1)], AGENTS)
    assert len(out) == 1 and "tekrar eden id" in out[0] and "g-001" in out[0]


def test_gecersiz_etiket_reddedilir():
    out = problems(row(1, kontrol_etiketi="belki"))
    assert len(out) == 1 and "geçersiz kontrol_etiketi" in out[0]


@pytest.mark.parametrize("etiket", ["-", "ok", "duzeltildi", "sil"])
def test_gecerli_etiketler(etiket):
    assert problems(row(1, kontrol_etiketi=etiket)) == []


def test_kapali_listede_olmayan_cok_adim_kurali_reddedilir():
    out = problems(row(1, cok_adim_kurali="hayali_kural"))
    assert len(out) == 1 and "cok_adim_kurali" in out[0] and "kapalı listede değil" in out[0]
    assert problems(row(1, cok_adim_kurali="onay_zinciri")) == []


def test_yonlendirilemeyen_quality_gate_ayri_mesajla():
    out = problems(row(1, ajanlar=("quality-gate",)))
    assert len(out) == 1 and "yönlendirilemez" in out[0] and "quality-gate" in out[0]
    assert "bilinmeyen" not in out[0]


def test_yonlendirilemeyen_physics_partner_ayri_mesajla():
    out = problems(row(1, ajanlar=("physics-partner",)))
    assert len(out) == 1 and "yönlendirilemez" in out[0] and "physics-partner" in out[0]
    assert "bilinmeyen" not in out[0]


def test_yonlendirilebilirlik_secretary_routable_ile_denetlenir(monkeypatch):
    from office import secretary
    monkeypatch.setattr(secretary, "_routable", lambda name, agents: name != "planner")
    out = problems(row(1, ajanlar=("planner",)))
    assert len(out) == 1 and "yönlendirilemez" in out[0]


def test_bilinmeyen_alan_ve_bilinmeyen_kontrol_anahtari_reddedilir():
    assert "bilinmeyen alan" in problems(row(1, bilesen="x"))[0]
    r = row(1)
    r["kontrol"] = {"uydurma": True}
    assert "bilinmeyen kontrol anahtarı" in problems(r)[0]


def test_gecersiz_tur_ve_kaynak_reddedilir():
    assert "geçersiz tur" in problems(row(1, tur="yok"))[0]
    assert "geçersiz kaynak" in problems(row(1, kaynak="robot"))[0]


# ---------- çok adımlı sayımı ----------

def test_ayni_ajan_iki_kez_cok_adimli_sayilmaz():
    assert not et.cok_adimli(row(1, ajanlar=("inbox", "inbox")))


def test_tek_ajanin_iki_araci_cok_adimli_sayilmaz():
    r = row(1, ajanlar=("project-watch",))
    assert len(r["beklenen_araclar"]) == 2
    assert not et.cok_adimli(r)


def test_iki_farkli_ajan_ve_kural_cok_adimli_sayilir():
    assert et.cok_adimli(row(1, ajanlar=("inbox", "planner")))
    assert et.cok_adimli(row(1, ajanlar=("inbox",), cok_adim_kurali="onay_zinciri"))


# ---------- yükleme ----------

def test_tasks_jsonl_yoksa_hata_insan_yoksa_bos(tmp_path):
    with pytest.raises(FileNotFoundError, match="tasks.jsonl"):
        et.yukle(tmp_path, AGENTS)
    write(tmp_path / "tasks.jsonl", [row(1)])
    assert [r["id"] for r in et.yukle(tmp_path, AGENTS)] == ["g-001"]


def test_insan_dosyasi_eklenir_ve_kaynak_kurali(tmp_path):
    write(tmp_path / "tasks.jsonl", [row(1)])
    write(tmp_path / "tasks_insan.jsonl", [row(2, kaynak="insan")])
    assert [r["kaynak"] for r in et.yukle(tmp_path, AGENTS)] == ["sentetik", "insan"]
    write(tmp_path / "tasks_insan.jsonl", [row(2)])  # insan dosyasında sentetik
    with pytest.raises(et.GorevHatasi, match="kaynak"):
        et.yukle(tmp_path, AGENTS)


def test_yukle_hatada_satir_numarasiyla_hepsini_bildirir(tmp_path):
    (tmp_path / "tasks.jsonl").write_text(json.dumps(row(1)) + "\n{bozuk\n" + json.dumps(row(1, kontrol_etiketi="x")) + "\n")
    with pytest.raises(et.GorevHatasi) as exc:
        et.yukle(tmp_path, AGENTS)
    metin = "\n".join(exc.value.sorunlar)
    assert "tasks.jsonl:2" in metin and "JSON" in metin and "tasks.jsonl:3" in metin


# ---------- dağılım ve kontrol_et ----------

def test_dagilim_sil_sayilmaz_ve_adetleri_verir():
    rows = [row(1, "basit"), row(2, "karmasik", ("inbox", "planner")), row(3, "karmasik", ("inbox", "planner"),
            kontrol_etiketi="sil"), row(4, "cok_ajanli", ("inbox", "planner", "week-tracker"))]
    d = et.dagilim(rows)
    assert d["toplam"] == 3 and d["tur"] == {"basit": 1, "karmasik": 1, "cok_ajanli": 1}
    assert d["cok_adimli"] == 2 and d["uc_uzman_cok_ajanli"] == 1


def test_tam_300_lik_set_kontrol_et_bos():
    rows = full_set()
    assert len(rows) == 300
    assert et.dagilim(rows)["cok_adimli"] >= 195
    assert et.kontrol_et(rows, AGENTS) == []


def test_kontrol_et_hangi_satirin_tutmadigini_soyler():
    rows = full_set()
    hedef = next(r for r in rows if r["tur"] == "karmasik")
    hedef["beklenen_ajanlar"] = ["inbox"]
    hedef["beklenen_araclar"] = tools_of(["inbox"])
    out = et.kontrol_et(rows, AGENTS)
    assert any(hedef["id"] in m and "çok adımlı değil" in m for m in out)
    assert any("çok adımlı toplam" in m for m in out)


def test_kontrol_et_tur_adedi_ve_sil_etkisi():
    rows = full_set()
    rows[0]["kontrol_etiketi"] = "sil"  # basit 59 kaldı
    out = et.kontrol_et(rows, AGENTS)
    assert any("tür adedi" in m and "basit" in m and "59" in m for m in out)


def test_kontrol_et_ajan_cesitliligi_ve_arac_esigi():
    rows = [r for r in full_set() if "video-editor" not in r["beklenen_ajanlar"]]
    out = et.kontrol_et(rows, AGENTS)
    assert any("video-editor" in m and "en az 8" in m for m in out)


def test_kontrol_et_uc_uzman_esigi():
    rows = full_set()
    for r in rows:
        if r["tur"] == "cok_ajanli" and len(r["beklenen_ajanlar"]) == 3:
            r["beklenen_ajanlar"] = r["beklenen_ajanlar"][:2]
            r["beklenen_araclar"] = tools_of(r["beklenen_ajanlar"])
    assert any("3+ uzman" in m for m in et.kontrol_et(rows, AGENTS))


def test_kontrol_et_kural_tavani_en_cok_20():
    rows = full_set()
    sayac = 0
    for r in rows:
        if r["tur"] == "karmasik" and sayac < 21:
            r["beklenen_ajanlar"] = ["inbox"]
            r["beklenen_araclar"] = tools_of(["inbox"])
            r["cok_adim_kurali"] = "onay_zinciri"
            sayac += 1
    assert any("cok_adim_kurali" in m and "en çok 20" in m for m in et.kontrol_et(rows, AGENTS))


# ---------- yedekten doldurma ----------

def yedek_rows():
    return [row(900 + i, tur, ("inbox", "planner") if tur in
             ("karmasik", "cok_ajanli", "daginik", "injection") else (("inbox",) if tur == "basit" else ()),
             kontrol_etiketi="-") for i, tur in enumerate(["basit", "karmasik", "karmasik"])]


def test_yedekten_doldur_ayni_turden_ekler_toplam_300_kalir(tmp_path, capsys):
    rows = full_set()
    silinen = next(r for r in rows if r["tur"] == "karmasik")
    silinen["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_yedek.jsonl", yedek_rows())
    assert et.main(["--yedekten-doldur", "--dizin", str(tmp_path)]) == 0
    yeni = [json.loads(s) for s in (tmp_path / "tasks.jsonl").read_text().splitlines()]
    assert len(yeni) == 301  # sil satırı silinmez
    assert sum(1 for r in yeni if r["kontrol_etiketi"] != "sil") == 300
    eklenen = yeni[-1]
    assert eklenen["tur"] == "karmasik" and eklenen["id"] not in {r["id"] for r in rows}
    assert eklenen["kontrol_etiketi"] == "-" and silinen["id"] in eklenen["not"]
    kalan = [json.loads(s) for s in (tmp_path / "tasks_yedek.jsonl").read_text().splitlines()]
    assert len(kalan) == 2 and [r["id"] for r in kalan] == ["g-900", "g-902"]  # ilk karmasik yedek (g-901) düştü
    assert et.kontrol_et(et.yukle(tmp_path, AGENTS), AGENTS) == []


def test_yedek_bitince_1_koduyla_cikar(tmp_path, capsys):
    rows = full_set()
    next(r for r in rows if r["tur"] == "kapsam_disi")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_yedek.jsonl", yedek_rows())  # kapsam_disi yedeği yok
    before = (tmp_path / "tasks.jsonl").read_text()
    assert et.main(["--yedekten-doldur", "--dizin", str(tmp_path)]) == 1
    assert "kapsam_disi" in capsys.readouterr().err
    assert (tmp_path / "tasks.jsonl").read_text() == before


def test_ikinci_calistirma_ayni_silinen_icin_tekrar_eklemez(tmp_path):
    rows = full_set()
    next(r for r in rows if r["tur"] == "basit")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_yedek.jsonl", yedek_rows())
    assert et.main(["--yedekten-doldur", "--dizin", str(tmp_path)]) == 0
    assert et.main(["--yedekten-doldur", "--dizin", str(tmp_path)]) == 0
    assert len((tmp_path / "tasks.jsonl").read_text().splitlines()) == 301


# ---------- kontrol sonrası düzeltmeler (bağımsız kontrol KALDI) ----------

def oku(path):
    return [json.loads(s) for s in path.read_text().splitlines() if s.strip()]


def baytlar(dizin):
    return {p.name: p.read_bytes() for p in sorted(Path(dizin).glob("*.jsonl"))}


def doldur(dizin):
    return et.main(["--yedekten-doldur", "--dizin", str(dizin)])


def yedek_y():
    """g- dışı id'li yedekler: yeni id'nin yalnız g-sayılarından türediğini ayırt eder."""
    out = []
    for i, r in enumerate(yedek_rows()):
        r["id"] = f"y-{i + 1:03d}"
        out.append(r)
    return out


def test_yeni_id_insan_dosyasindaki_idden_buyuk(tmp_path):
    rows = full_set()
    next(r for r in rows if r["tur"] == "karmasik")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_insan.jsonl", [row(301, kaynak="insan")])
    write(tmp_path / "tasks_yedek.jsonl", yedek_y())
    assert doldur(tmp_path) == 0
    eklenen = oku(tmp_path / "tasks.jsonl")[-1]
    assert eklenen["id"] == "g-302"
    et.yukle(tmp_path, AGENTS)  # tekrar eden id yok


def test_yeni_id_yedek_dosyasindaki_g_sayisindan_da_buyuk(tmp_path):
    rows = full_set()
    next(r for r in rows if r["tur"] == "basit")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    yed = yedek_y()
    yed[2]["id"] = "g-950"
    write(tmp_path / "tasks_yedek.jsonl", yed)
    assert doldur(tmp_path) == 0
    assert oku(tmp_path / "tasks.jsonl")[-1]["id"] == "g-951"


def test_insan_dosyasi_bozuksa_hic_yazmaz(tmp_path, capsys):
    rows = full_set()
    next(r for r in rows if r["tur"] == "karmasik")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_insan.jsonl", [row(400, kaynak="insan", kontrol_etiketi="belki")])
    write(tmp_path / "tasks_yedek.jsonl", yedek_y())
    once = baytlar(tmp_path)
    assert doldur(tmp_path) == 1
    assert baytlar(tmp_path) == once
    assert "kontrol_etiketi" in capsys.readouterr().err


def test_insan_dosyasinda_sentetik_kaynak_varsa_hic_yazmaz(tmp_path):
    rows = full_set()
    next(r for r in rows if r["tur"] == "karmasik")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_insan.jsonl", [row(400)])  # kaynak sentetik
    write(tmp_path / "tasks_yedek.jsonl", yedek_y())
    once = baytlar(tmp_path)
    assert doldur(tmp_path) == 1
    assert baytlar(tmp_path) == once


def test_yedekte_insan_kaynakli_satir_varsa_hic_yazmaz(tmp_path, capsys):
    rows = full_set()
    next(r for r in rows if r["tur"] == "karmasik")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    yed = yedek_y()
    yed[1]["kaynak"] = "insan"
    write(tmp_path / "tasks_yedek.jsonl", yed)
    once = baytlar(tmp_path)
    assert doldur(tmp_path) == 1
    assert baytlar(tmp_path) == once
    assert "kaynak" in capsys.readouterr().err


def test_sonuc_id_cakismasi_varsa_hic_yazmaz(tmp_path, monkeypatch):
    rows = full_set()
    next(r for r in rows if r["tur"] == "karmasik")["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_yedek.jsonl", yedek_y())
    monkeypatch.setattr(et, "_yeni_id", lambda *a, **k: "g-005")  # son kapı: sonuç doğrulaması
    once = baytlar(tmp_path)
    assert doldur(tmp_path) == 1
    assert baytlar(tmp_path) == once


def test_doldurmadan_sonra_kontrol_et_sorunu_varsa_1(tmp_path):
    rows = full_set()
    next(r for r in rows if r["tur"] == "karmasik")["kontrol_etiketi"] = "sil"
    bozuk = next(r for r in rows if r["tur"] == "daginik")
    bozuk["beklenen_ajanlar"], bozuk["beklenen_araclar"] = ["inbox"], tools_of(["inbox"])
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_yedek.jsonl", yedek_y())
    assert doldur(tmp_path) == 1
    assert len(oku(tmp_path / "tasks.jsonl")) == 301  # doğrulanmış ekleme yazıldı, kontrol_et ayrıca kırmızı


def test_yalniz_sil_satiri_icin_yedek_eklenir(tmp_path, capsys):
    rows = full_set()
    rows.remove(next(r for r in rows if r["tur"] == "basit"))  # basit 59, ama sil değil
    silinen = next(r for r in rows if r["tur"] == "karmasik")
    silinen["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_yedek.jsonl", yedek_y())
    assert doldur(tmp_path) == 1  # basit 59 kontrol_et hatası olarak kalır
    yeni = oku(tmp_path / "tasks.jsonl")
    eklenen = yeni[len(rows):]
    assert [e["tur"] for e in eklenen] == ["karmasik"]
    assert eklenen[0]["not"] == f"yerine: {silinen['id']} (yedek y-002)"
    assert [r["id"] for r in oku(tmp_path / "tasks_yedek.jsonl")] == ["y-001", "y-003"]
    assert "basit 59" in capsys.readouterr().err


def test_yerine_denetimi_tam_eslesme_g1_g10(tmp_path):
    rows = full_set()
    basitler = [r for r in rows if r["tur"] == "basit"]
    basitler[0]["id"], basitler[0]["kontrol_etiketi"] = "g-1", "sil"
    basitler[1]["id"], basitler[1]["kontrol_etiketi"] = "g-10", "sil"
    yerine10 = row(500, "basit", ("inbox",), **{"not": "yerine: g-10 (yedek y-099)"})
    write(tmp_path / "tasks.jsonl", rows + [yerine10])
    yed = yedek_y()
    yed.append(dict(yed[0], id="y-004"))
    write(tmp_path / "tasks_yedek.jsonl", yed)
    assert doldur(tmp_path) == 0
    eklenen = oku(tmp_path / "tasks.jsonl")[len(rows) + 1:]
    assert [e["not"] for e in eklenen] == ["yerine: g-1 (yedek y-001)"]


def test_eksik_ve_kapsam_disi_cok_adimli_toplamina_sayilmaz():
    rows = [row(1, "eksik_belirsiz", ("inbox", "planner")), row(2, "kapsam_disi", ("inbox", "planner")),
            row(3, "karmasik", ("inbox", "planner"))]
    d = et.dagilim(rows)
    assert d["cok_adimli"] == 1 and d["cift"] == {"inbox+planner": 1}


def test_kontrol_et_eksik_turdeki_cok_adimli_195e_katilmaz():
    rows = full_set()
    k = next(r for r in rows if r["tur"] == "karmasik")
    k["beklenen_ajanlar"], k["beklenen_araclar"] = ["inbox"], tools_of(["inbox"])
    e = next(r for r in rows if r["tur"] == "eksik_belirsiz")
    e["beklenen_ajanlar"], e["beklenen_araclar"] = ["inbox", "planner"], tools_of(["inbox", "planner"])
    assert any("çok adımlı toplam 194" in m for m in et.kontrol_et(rows, AGENTS))


def test_bos_ajanli_kural_cok_adimli_sayilmaz_ve_reddedilir():
    r = row(1, "eksik_belirsiz", (), cok_adim_kurali="onay_zinciri")
    assert not et.cok_adimli(r)
    out = problems(r)
    assert len(out) == 1 and "kural var ama uzman yok" in out[0]


def _ajan_degistir(rows, ad, hedef):
    """ad'ın geçtiği satır sayısını hedefe indirir: fazlalıkta ad yerine satırda olmayan başka bir uzman yazılır."""
    fazla = sum(1 for r in rows if ad in r["beklenen_ajanlar"]) - hedef
    for r in rows:
        if fazla <= 0:
            break
        if ad in r["beklenen_ajanlar"]:
            yedek = next(x for x in ROUTABLE if x != ad and x not in r["beklenen_ajanlar"])
            r["beklenen_ajanlar"] = [yedek if x == ad else x for x in r["beklenen_ajanlar"]]
            r["beklenen_araclar"] = tools_of(r["beklenen_ajanlar"])
            fazla -= 1
    assert sum(1 for r in rows if ad in r["beklenen_ajanlar"]) == hedef
    return rows


def test_aracli_ajan_esigi_20():
    out19 = et.kontrol_et(_ajan_degistir(full_set(), "planner", 19), AGENTS)
    assert any("ajan planner: 19 görevde, en az 20" in m for m in out19)
    out20 = et.kontrol_et(_ajan_degistir(full_set(), "planner", 20), AGENTS)
    assert not any("ajan planner" in m for m in out20)


def _arac_dusur(rows, arac, hedef):
    fazla = sum(1 for r in rows if arac in r["beklenen_araclar"]) - hedef
    for r in rows:
        if fazla > 0 and arac in r["beklenen_araclar"]:
            r["beklenen_araclar"].remove(arac)
            fazla -= 1
    return rows


def test_arac_esigi_15():
    out14 = et.kontrol_et(_arac_dusur(full_set(), "gh.prs", 14), AGENTS)
    assert any("araç gh.prs: 14 görevde, en az 15" in m for m in out14)
    out15 = et.kontrol_et(_arac_dusur(full_set(), "gh.prs", 15), AGENTS)
    assert out15 == []


def _cift_ayarla(rows, hedef):
    cift = ["course-librarian", "inbox"]
    n = sum(1 for r in rows if r["tur"] in et.HEP_COK_ADIMLI and set(cift) <= set(r["beklenen_ajanlar"]))
    for r in rows:
        if n >= hedef:
            break
        if r["tur"] == "karmasik" and not set(cift) <= set(r["beklenen_ajanlar"]):
            r["beklenen_ajanlar"], r["beklenen_araclar"] = list(cift), tools_of(cift)
            n += 1
    return rows


def test_cift_tavani_yuzde_25():
    # 195 çok adımlı: tavan 48,75 -> 48 geçer, 49 kalır
    out49 = et.kontrol_et(_cift_ayarla(full_set(), 49), AGENTS)
    assert any("ajan çifti course-librarian+inbox: 49" in m for m in out49)
    out48 = et.kontrol_et(_cift_ayarla(full_set(), 48), AGENTS)
    assert not any("ajan çifti" in m for m in out48)


def test_main_normal_kipte_gecerli_0_bozuk_1(tmp_path, capsys):
    rows = full_set()
    write(tmp_path / "tasks.jsonl", rows)
    assert et.main(["--dizin", str(tmp_path)]) == 0
    rows[0]["kontrol_etiketi"] = "sil"  # şema geçerli, kontrol_et kırmızı (basit 59)
    write(tmp_path / "tasks.jsonl", rows)
    assert et.main(["--dizin", str(tmp_path)]) == 1
    write(tmp_path / "tasks.jsonl", [row(1, kontrol_etiketi="belki")])  # şema hatası
    assert et.main(["--dizin", str(tmp_path)]) == 1


def test_kontrol_nesne_degil_reddedilir():
    out = problems(row(1, kontrol=["soru_sorar"]))
    assert len(out) == 1 and "kontrol bir nesne değil" in out[0]


def test_kontrol_yanlis_tipli_deger_reddedilir():
    out = problems(row(1, kontrol={"soru_sorar": "evet"}))
    assert len(out) == 1 and "kontrol.soru_sorar true/false" in out[0]
    out = problems(row(1, kontrol={"cevap_icerir": "metin"}))
    assert len(out) == 1 and "kontrol.cevap_icerir yazı listesi" in out[0]


@pytest.mark.parametrize("alan", ["id", "metin"])
def test_bos_id_ya_da_metin_reddedilir(alan):
    out = problems(row(1, **{alan: "  "}))
    assert any(f"{alan} boş ya da yazı değil" in m for m in out)


def test_beklenen_ajanlar_yazi_listesi_degil_reddedilir():
    r = row(1)
    r["beklenen_ajanlar"], r["beklenen_araclar"] = "inbox", []
    out = problems(r)
    assert len(out) == 1 and "beklenen_ajanlar yazı listesi değil" in out[0]


def test_not_yazi_degil_reddedilir():
    out = problems(row(1, **{"not": 5}))
    assert len(out) == 1 and "not yazı değil" in out[0]


def test_tasks_jsonl_icinde_insan_kaynak_reddedilir(tmp_path):
    write(tmp_path / "tasks.jsonl", [row(1, kaynak="insan")])
    with pytest.raises(et.GorevHatasi, match="'sentetik' olmalı"):
        et.yukle(tmp_path, AGENTS)


def test_yarim_kalan_tur_tekrar_calisinca_ayni_yedek_iki_kez_kullanilmaz(tmp_path, monkeypatch):
    rows = full_set()
    sil = [r for r in rows if r["tur"] == "karmasik"][:2]
    for r in sil:
        r["kontrol_etiketi"] = "sil"
    write(tmp_path / "tasks.jsonl", rows)
    write(tmp_path / "tasks_yedek.jsonl", yedek_rows())
    gercek = et._yaz

    def yarim(path, rws):
        if path.name == "tasks_yedek.jsonl":
            raise OSError("disk hatası")
        gercek(path, rws)

    monkeypatch.setattr(et, "_yaz", yarim)
    with pytest.raises(OSError):
        et.yedekten_doldur(tmp_path, AGENTS)
    monkeypatch.setattr(et, "_yaz", gercek)
    assert doldur(tmp_path) == 0
    notlar = [r["not"] for r in oku(tmp_path / "tasks.jsonl") if isinstance(r.get("not"), str) and "(yedek " in r["not"]]
    yedek_idleri = [n.split("(yedek ")[1].rstrip(")") for n in notlar]
    assert len(yedek_idleri) == len(set(yedek_idleri)) == 2  # ikisi de ayrı yedekle dolduruldu
    kalan = {r["id"] for r in oku(tmp_path / "tasks_yedek.jsonl")}
    assert not kalan & set(yedek_idleri)
    assert et.kontrol_et(et.yukle(tmp_path, AGENTS), AGENTS) == []


def test_bekliyor_p4_kabul_edilir():
    assert problems(row(1, bekliyor="P4")) == []


@pytest.mark.parametrize("deger", ["P9", "", 4, None])
def test_bekliyor_kapali_liste_disi_reddedilir(deger):
    sorun = problems(row(1, bekliyor=deger))
    assert any("bekliyor kapalı listede değil" in s for s in sorun), sorun
