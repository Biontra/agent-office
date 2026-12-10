"""Fizik niceliği geçen cevaplarda SI birimi kuralı: prompt metni kontrolü."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def prompt(ad):
    return (ROOT / "agents" / ad / "prompt.md").read_text(encoding="utf-8")


def test_threejs_aciklamada_si_birimleri():
    p = prompt("threejs-explainer")
    for birim in ("N = kg·m/s²", "m/s²", "kg", "m/s", "kg·m²/s"):
        assert birim in p, birim
    assert "SI" in p


def test_threejs_kod_yorumlarinda_birim():
    p = prompt("threejs-explainer")
    assert "etiket yorumlarında" in p


def test_librarian_notta_yoksa_si_ekler_sayi_uydurmaz():
    p = prompt("course-librarian")
    assert "(SI)" in p
    assert "notta yoksa" in p
    assert "sayıyı değiştirme" in p
    assert "sayı uydurma" in p


def test_physics_partner_birimi_sorar_vermez():
    p = prompt("physics-partner")
    assert "birimi ne olur?" in p
    assert "birimi hazır verme" in p
    assert "değerlendirirken" in p
    # mevcut Sokratik kural korunur
    assert "cevabı, formülü ya da konu anlatımını vermezsin" in p
