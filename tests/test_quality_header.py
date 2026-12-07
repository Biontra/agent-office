from office.secretary import AgentOutput, _who_did_what, _apply_code_header


def _gate(text, code):
    return AgentOutput(agent="quality-gate", text=text, sources={"kod_bulgulari": code})


def test_header_becomes_sorun_var_when_code_found_issue():
    outs = [_gate("TEMİZ\n\nkod_bulgulari:\n- uydurma olabilir", "uydurma olabilir: x")]
    _apply_code_header(outs, "Kalite denetçisinin kod bulguları:\n- uydurma olabilir")
    assert outs[0].text.splitlines()[0] == "SORUN VAR"
    assert "- quality-gate: SORUN VAR" in _who_did_what(outs)
    assert "TEMİZ" not in _who_did_what(outs)


def test_header_stays_temiz_without_findings():
    outs = [_gate("TEMİZ\n\nhepsi iyi", "kod bir sorun bulmadı")]
    _apply_code_header(outs, "")
    assert outs[0].text.startswith("TEMİZ")
    assert "- quality-gate: TEMİZ" in _who_did_what(outs)


def test_header_sorun_var_degil_is_replaced():
    for head in ("SORUN VAR DEĞİL, her şey yerinde", "Sorun var değil"):
        outs = [_gate(head + "\n\nayrıntı", "uydurma olabilir: x")]
        _apply_code_header(outs, "Kalite denetçisinin kod bulguları:\n- uydurma olabilir: x")
        assert outs[0].text.splitlines()[0] == "SORUN VAR"
        assert head not in outs[0].text.splitlines()[0]


FINDING = "Kalite denetçisinin kod bulguları:\n- uydurma olabilir: x"
HEADS = ["SORUN VAR", "SORUN VAR: iki bulgu", "**SORUN VAR**", "TEMİZ", "**TEMİZ**", "# TEMİZ",
         "Temiz.", "SORUN YOK", "## Sorun yok", "TEMİZ - her şey yolunda"]


import pytest  # noqa: E402


@pytest.mark.parametrize("head", HEADS)
@pytest.mark.parametrize("blank", ["", "\n", "\n  \n"])
def test_header_variant_replaced_exactly(head, blank):
    outs = [_gate(blank + head + "\nayrıntı satırı", "uydurma olabilir: x")]
    _apply_code_header(outs, FINDING)
    assert outs[0].text.splitlines() == ["SORUN VAR", "ayrıntı satırı"]


@pytest.mark.parametrize("first", ["Temel bulgular:", "Temizlik planı hazır", "Sorunsuz geçti mi bilmiyorum"])
def test_normal_first_line_kept_under_header(first):
    outs = [_gate("\n" + first + "\nayrıntı", "uydurma olabilir: x")]
    _apply_code_header(outs, FINDING)
    assert outs[0].text.splitlines() == ["SORUN VAR", first, "ayrıntı"]


def test_empty_gate_text_becomes_header():
    outs = [_gate("\n \n", "uydurma olabilir: x")]
    _apply_code_header(outs, FINDING)
    assert outs[0].text == "SORUN VAR"


@pytest.mark.parametrize("text", ["\nTEMİZ\nayrıntı", "**TEMİZ**", "Temel bulgular:\nx"])
def test_no_findings_text_untouched(text):
    outs = [_gate(text, "kod bir sorun bulmadı")]
    _apply_code_header(outs, "")
    assert outs[0].text == text
