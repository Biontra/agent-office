"""week-tracker: kalan gün koddan, boş model cevabı, prompt kuralları."""
from datetime import date
from pathlib import Path

import pytest

from office.agent_runner import AgentOutput, load_tools, run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
SPEC = load_agents(ROOT / "agents")["week-tracker"]
T = load_tools(SPEC)
TARIHLER = "ARA TESLİM: 2026-12-14\nARA TESLİM: 2026-12-16\nTESLİM: 2026-12-18 18:00\nSUNUM: 2026-12-20 19:00"


def test_bugun_dogal_yazilir():
    assert T.remaining("2026-12-14", date(2026, 12, 14)) == "bugün"


def test_parantezsiz_tarihlere_kalan_gun_eklenir():
    lines = T.with_remaining(TARIHLER, date(2026, 12, 14)).splitlines()
    assert lines[0] == "ARA TESLİM: 2026-12-14 (bugün)"
    assert lines[2] == "TESLİM: 2026-12-18 18:00 (kalan 4 gün)"
    # parantezli satır ikinci kez işlenmez
    assert T.with_remaining("\n".join(lines), date(2026, 12, 14)).splitlines() == lines


def test_after_run_modelin_gun_sayisini_kodla_duzeltir_ve_kaynaga_yazar():
    src = {"bugun": "2026-12-14", "tarihler": TARIHLER}
    out = AgentOutput(agent="week-tracker", text="- ARA TESLİM: 2026‑12‑14 (2 gün kaldı)\n"
                                                    "- TESLİM: 18.12 18:00 (7 gün kaldı)\n- Task 01 (3 sa)",
                      sources=dict(src))
    T.after_run(out, src, {})
    assert "2 gün kaldı" not in out.text and "7 gün kaldı" not in out.text
    assert "(bugün)" in out.text and "kalan 4 gün" in out.text
    assert "(0 gün)" not in out.text
    assert out.text.splitlines()[2] == "- Task 01 (3 sa)"
    assert "(kalan 4 gün)" in out.sources["tarihler"]


def test_after_run_gun_sayisi_yoksa_tarihe_ekler():
    src = {"bugun": "2026-12-14", "tarihler": TARIHLER}
    out = AgentOutput(agent="week-tracker", text="Teslim: 2026-12-18 18:00")
    T.after_run(out, src, {})
    assert out.text == "Teslim: 2026-12-18 18:00 (kalan 4 gün)"


def test_bos_model_cevabinda_sabit_okunamadi_cevabi():
    # models.complete artık boş cevabı yedeğe devrediyor; bu, after_run'a yine boş metin gelirse son kapı
    src = {"bugun": "2026-12-14", "gorev": "okunamadı: /yok/boyle/klasor yok"}
    out = AgentOutput(agent="week-tracker", text="")
    T.after_run(out, src, {"task": "En yakın teslim ne?"})
    assert "okunamadı" in out.text and ("belge" in out.text or "klasör" in out.text)
    assert "14.12" not in out.text and "Task 01" not in out.text
    assert any("boş" in e for e in out.errors)


def test_tum_modeller_bos_donerse_bos_cevap_yerine_hata(store):
    src = {"bugun": "2026-12-14", "gorev": "okunamadı: /yok/boyle/klasor yok"}
    out = run_agent(SPEC, "En yakın teslim ne?", {}, store=store, task_id="t1",
                    call=lambda **k: fake_response(""), sources_override=src)
    assert "okunamadı" in out.text and out.errors  # after_run son kapısı


def test_bos_cevap_kaynak_okunduysa_da_bos_kalmaz():
    out = AgentOutput(agent="week-tracker", text="  \n")
    T.after_run(out, {"bugun": "2026-12-14", "tarihler": TARIHLER}, {})
    assert out.text.strip() and "boş" in out.text


def test_prompt_toplam_ve_kapsam_disi():
    p = (ROOT / "agents" / "week-tracker" / "prompt.md").read_text()
    assert "toplam 2.5 sa" in p and "kapsamım dışında" in p


def _fix(text):
    return T.fix_day_counts(text, {"bugun": "2026-12-14", "tarihler": TARIHLER})


def test_bugun_kelimesi_cumleden_silinmez():
    assert _fix("Bugün 18.12 teslimine hazırlan") == "Bugün 18.12 teslimine hazırlan (kalan 4 gün)"


def test_dogru_sayi_ve_cumle_aynen_kalir():
    assert _fix("Teslim 18.12 (bugün değil, 4 gün kaldı)") == "Teslim 18.12 (bugün değil, 4 gün kaldı)"


def test_yanlis_sayi_yerinde_duzeltilir_cumle_korunur():
    assert _fix("Teslim 18.12 (bugün değil, 2 gün kaldı)") == "Teslim 18.12 (bugün değil, kalan 4 gün)"


# tur 6: iki tarihli satır ve "sonra" artık hiç düzeltilmez (lider kuralı: birden çok tarih / sonra-önce -> dokunma)
def test_iki_tarihli_satira_dokunulmaz():
    text = "Teslim 18.12 (4 gün kaldı), sunum 20.12 (2 gün sonra)"
    assert _fix(text) == text


def test_iki_tarihli_satira_sayi_eklenmez():
    text = "Teslim 18.12 18:00, sunum 20.12 19:00 hazırla"
    assert _fix(text) == text


def test_gecmis_yil_bugun_sayilmaz():
    assert _fix("Geçen yıl 14.12.2025 teslim etmiştim") == "Geçen yıl 14.12.2025 teslim etmiştim"
    assert _fix("Ara teslim 14.12.2026") == "Ara teslim 14.12.2026 (bugün)"


def test_yanlis_bugun_isareti_duzeltilir():
    assert _fix("- TESLİM: 18.12 (bugün)") == "- TESLİM: 18.12 (kalan 4 gün)"
    assert _fix("- TESLİM: 18.12 (bugün (0 gün))") == "- TESLİM: 18.12 (kalan 4 gün)"


def test_duzeltme_iki_kez_uygulaninca_degismez():
    once = _fix("- ARA TESLİM: 14.12 (3 gün kaldı)\n- TESLİM: 18.12 18:00\nTeslim 18.12, sunum 20.12")
    assert _fix(once) == once


# --- madde 4: "N gün var" ve yazıyla sayı da sayıdır; yanlışsa yerinde düzelir, çelişki eklenmez --------
def test_n_gun_var_yanlis_sayi_yerinde_duzeltilir():
    got = _fix("Teslim 18.12'de; 3 gün var.")
    assert got == "Teslim 18.12'de; 4 gün var."
    assert "3 gün" not in got and got.count("4 gün") == 1


def test_yaziyla_sayi_yerinde_duzeltilir():
    got = _fix("Teslim 18.12, üç gün kaldı.")
    assert got == "Teslim 18.12, 4 gün kaldı."
    assert "üç" not in got


def test_yaziyla_dogru_sayi_aynen_kalir():
    assert _fix("Teslim 18.12, dört gün kaldı.") == "Teslim 18.12, dört gün kaldı."
    assert _fix("Sunum 20.12, altı gün var.") == "Sunum 20.12, altı gün var."


def test_n_gun_var_dogru_sayi_aynen_kalir():
    assert _fix("Teslim 18.12'de; 4 gün var.") == "Teslim 18.12'de; 4 gün var."


# --- madde 6: ilişki ifadesi sayı değildir; yüklem korunur; tek haneli gün tanınır ------------------
def test_iliski_ifadesi_kalan_gune_cevrilmez():
    text = "18.12 tesliminden 2 gün sonra sunum var."
    assert _fix(text) == text  # tur 6: "sonra" olan satıra not da eklenmez


def test_iki_tarihli_iliski_ifadesi_bozulmaz():
    text = "14.12 ara tesliminden 4 gün sonra 18.12 teslimi var."
    assert _fix(text) == text


def test_yuklem_korunur():
    assert _fix("18.12 teslimine 3 gün kaldı.") == "18.12 teslimine 4 gün kaldı."
    assert _fix("Teslime 3 gün kaldı: 18.12") == "Teslime 4 gün kaldı: 18.12"


def test_tek_haneli_gun_taninir():
    tarihler = TARIHLER + "\nQUIZ: 2026-12-05"
    got = T.fix_day_counts("Quiz 5.12 idi.", {"bugun": "2026-12-14", "tarihler": tarihler})
    assert got == "Quiz 5.12 idi. (9 gün önce geçti)"
    got = T.fix_day_counts("Quiz 5.12 (2 gün önce geçti)", {"bugun": "2026-12-14", "tarihler": tarihler})
    assert got == "Quiz 5.12 (9 gün önce geçti)"


def test_buyuk_harfli_yaziyla_sayi_cokmez():
    assert _fix("Teslim 18.12, İki gün kaldı.") == "Teslim 18.12, 4 gün kaldı."
    assert _fix("Sunum 20.12, ON İKİ gün var.") == "Sunum 20.12, 6 gün var."
    assert _fix("Teslim 18.12, DÖRT gün kaldı.") == "Teslim 18.12, DÖRT gün kaldı."


# --- tur 6 (2026-12-09 kontrolü): düzeltici DAR ve TUTUCU; belirsiz metne dokunulmaz --------------------
# bugün 2026-12-14; bilinen tarihler 14.12, 16.12, 18.12, 20.12. Bozmak, düzeltmemekten kötü.
@pytest.mark.parametrize("text", [
    "2 gün sonra ara teslim (16.12), 4 gün sonra teslim (18.12).",  # iki tarih + sonra
    "Teslim 18.12, bir gün sonra da tören var.",                     # sonra: ilişki, bugünden sayı değil
    "Teslim 18.12 ve bu işe 3 gün önce başladım.",                    # önce: geçmiş olay
    "Teslim 18.12, sunum 20.12; ikisine de 4 gün var.",               # iki tarih, tek sayı
    "18.12'ye 3 gün, sunuma da bir hafta.",                           # çıplak "3 gün": belirsiz
    "Teslim 18.12, son gün kaldı.",                                   # "son" sayı değil ("on" değil)
    "Teslim 18.12 saat 11.10'da, 3 gün kaldı.",                       # saat tarih gibi görünüyor
    "Quiz 10.12 (2 gün kaldı), teslim 18.12.",                        # kaynakta olmayan tarih
    "Quiz 10.12, 2 gün kaldı.",                                       # yalnız bilinmeyen tarih
    "Teslim 18.12. Tatile 3 gün kaldı.",                              # sayı başka cümlede
])
def test_belirsiz_metne_dokunulmaz(text):
    assert _fix(text) == text


def test_ay_adiyla_tarih_taninir_ve_duzeltilir():
    assert _fix("Teslim 18 Aralık, 3 gün kaldı.") == "Teslim 18 Aralık, 4 gün kaldı."
    assert _fix("Teslim 18 ARALIK'ta, 4 gün var.") == "Teslim 18 ARALIK'ta, 4 gün var."


def test_parantezli_n_gun_duzeltilir():
    assert _fix("Teslim 18.12 (3 gün)") == "Teslim 18.12 (kalan 4 gün)"
    assert _fix("Teslim 18.12 (4 gün)") == "Teslim 18.12 (4 gün)"


def test_tek_tarih_yaninda_yanlis_sayi_yine_duzeltilir():
    assert _fix("Teslim 18.12 (2 gün kaldı)") == "Teslim 18.12 (kalan 4 gün)"
    assert _fix("Teslim 18.12, 3 gün var.") == "Teslim 18.12, 4 gün var."


def test_atlanan_model_bos_cevapta_metinde_de_gorunur(store):
    """Gemini iddiası (tur 6): after_run yedek metni doldurunca anahtar sorunu metinden kayboluyordu."""
    src = {"bugun": "2026-12-14", "tarihler": "TESLİM: 2026-12-18 18:00"}
    out = run_agent(SPEC, "Teslim ne zaman?", {}, store=store, task_id="t", env={},
                    call=lambda **k: fake_response(""), sources_override=src)
    assert any("anahtar yok" in e for e in out.errors)
    assert "anahtar yok" in out.text and "2026-12-18" in out.text


# --- tur 7 (son tur): sayı başka bir olaya yönelebiliyorsa satıra dokunulmaz ---------------------------
@pytest.mark.parametrize("text", [
    "Sunum 20.12, teslime 4 gün kaldı.",            # doğrulanmış: yönelme eki başka olaya (teslim 18.12)
    "Teslim 18.12'de, sunuma 6 gün var.",           # doğrulanmış: sunuma -> 20.12
    "18.12 tesliminden sonra 2 gün kaldı",          # "sonra": ilişki
    "Teslim 18.12, projeye 3 gün kaldı.",           # bilinmeyen şeye yönelme
    "Sunum 20.12, teslimle arasında 2 gün var.",    # "arasında": aralık
    "Teslim 18.12, ara teslime 3 gün kaldı.",       # başka bilinen olay (ARA TESLİM)
    "18.12 teslimi; sunum için 6 gün var.",          # başka bilinen olay adı geçiyor
    "Teslim 18.12, finale 10 gün var.",             # bilinmeyen şeye yönelme
    "Teslim 18.12'den önce 3 gün kaldı.",           # "önce": ilişki
    "Sunum 20.12, ondan önce 4 gün kaldı.",         # "ondan önce"
    "Teslim 18.12, tatile 3 gün var.",              # bilinmeyen şeye yönelme
    "Teslim 18.12 ile sunum arasında 2 gün var.",   # aralık + başka olay
])
def test_baska_olaya_yonelen_sayiya_dokunulmaz(text):
    assert _fix(text) == text


def test_ayni_olaya_yonelen_sayi_hala_duzeltilir():
    assert _fix("18.12 teslimine 3 gün kaldı.") == "18.12 teslimine 4 gün kaldı."
    assert _fix("Teslim 18.12'ye 3 gün var.") == "Teslim 18.12'ye 4 gün var."
    assert _fix("Ara teslim 16.12, 3 gün kaldı.") == "Ara teslim 16.12, 2 gün kaldı."


def test_bugun_yazan_satira_bugun_notu_eklenmez():
    assert _fix("Bugün 2026-12-14.") == "Bugün 2026-12-14."
    assert _fix("Ara teslim 14.12.2026") == "Ara teslim 14.12.2026 (bugün)"


def test_buyuk_harf_ay_adi_iki_tarih_sayilir():
    text = "14 ARALIK ile 18.12 arası 2 gün kaldı"
    assert _fix(text) == text
