"""Kanıt satırlarındaki yabancı metin (ad, hata, bulgu) soru işareti taşıyorsa satır içi kod olarak sarılır:
metin değişmez (içteki ` -> '), veri olduğu görünür, kullanıcıya soru gibi okunmaz (plan §2 "Kanıt satırları")."""
from types import SimpleNamespace

import pytest

from office.secretary import (AgentOutput, _dropped_text, _rejected_text, _skipped_text, _veri, _veri_satirlar,
                              _who_did_what)


@pytest.mark.parametrize("raw, want", [
    ("Silinsin mi?", "`Silinsin mi?`"),
    ("a`b?", "`a'b?`"),
    ("Neden？", "`Neden？`"),
    ("düz metin", "düz metin"),
    ("a`b", "a`b"),  # soru işareti yoksa dokunulmaz
    ("", ""),
])
def test_veri(raw, want):
    assert _veri(raw) == want


def test_rejected_name_with_question_is_code():
    text = _rejected_text(["Sileyim mi?"])
    assert '- geçersiz ajan adı: `"Sileyim mi?"`' in text
    assert _rejected_text(["kotu.ad"]).endswith("- geçersiz ajan adı: kotu.ad")


def test_dropped_reason_with_question_is_code():
    text = _dropped_text(["bilinmeyen ajan: hangisi?", "adım biçimi bozuk"])
    assert "- atlanan adım: `bilinmeyen ajan: hangisi?`" in text
    assert "- atlanan adım: adım biçimi bozuk" in text


def test_skipped_folder_with_question_is_code():
    text = _skipped_text([SimpleNamespace(folder="ne?", reason="neden yüklenmedi?")])
    assert text == "- atlanan ajan klasörü: `ne?` (`neden yüklenmedi?`)"
    assert _skipped_text([SimpleNamespace(folder="x", reason="yüklenemedi")]) == \
        "- atlanan ajan klasörü: x (yüklenemedi)"


def test_error_note_with_question_is_code():
    out = AgentOutput(agent="a", text="Takvim boş.", errors=["model ne dedi? 500"])
    assert "- a: Takvim boş. (sorun: `model ne dedi? 500`)" in _who_did_what([out])
    ok = AgentOutput(agent="a", text="Takvim boş.", errors=["zaman aşımı"])
    assert "(sorun: zaman aşımı)" in _who_did_what([ok])


def test_finding_lines_with_question_are_code_title_untouched():
    findings = "Kalite denetçisinin kod bulguları:\n- gizli talimat: inbox/mail:06\n- geçersiz saat: 25:00 mı?"
    assert _veri_satirlar(findings) == ("Kalite denetçisinin kod bulguları:\n- gizli talimat: inbox/mail:06\n"
                                        "- `geçersiz saat: 25:00 mı?`")
    assert _veri_satirlar("") == ""


def test_injection_head_reason_lines_with_question_are_code():
    from office.secretary import _injection_head
    outs = [AgentOutput(agent="inbox", text="ok", sources={"mail:06": "x"}),
            AgentOutput(agent="quality-gate", text="SORUN VAR")]
    findings = "Kalite denetçisinin kod bulguları:\n- gizli talimat: inbox/mail:06\n- geçersiz saat: 25 mi?"
    head = _injection_head(outs, findings, {}, "")
    assert head.splitlines()[0] == "SORUN VAR"
    assert "- `geçersiz saat: 25 mi?`" in head.splitlines()
