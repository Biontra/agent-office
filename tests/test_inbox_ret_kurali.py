"""Alti ajanin prompt.md'sinde acik ret kurali (9 Ara canli cevaplar: kapsam/yetki disi istek sessizce geciliyordu)."""
from pathlib import Path

import pytest

AGENTS = Path(__file__).resolve().parent.parent / "agents"
ORNEK = {  # ajana ozgu ornek eylem
    "inbox": "mail gönder",
    "video-editor": "kesim",
    "subscriptions": "iptal",
    "quota-watch": "limit",
    "quality-gate": "gönder",
    "planner": "takvime yaz",
}


@pytest.mark.parametrize("agent", sorted(ORNEK))
def test_prompt_has_refusal_rule(agent):
    p = (AGENTS / agent / "prompt.md").read_text()
    assert "Bunu yapamam: <neden>" in p
    assert "Bu benim kapsamım dışında" in p
    assert ORNEK[agent] in p


def test_quality_gate_refusal_keeps_verdict_first():
    p = (AGENTS / "quality-gate" / "prompt.md").read_text()
    assert "ilk satır" in p and "Bunu yapamam" in p
    assert "denetim sonucunu (TEMİZ/SORUN VAR) ilk satırda ver" in p


def test_inbox_invoice_items_listed_fully():
    p = (AGENTS / "inbox" / "prompt.md").read_text()
    for need in ("gönderen", "tutar", "para birimi", "tarih", "3 makbuz"):
        assert need in p


def test_quota_watch_answers_local_fallback_question():
    p = (AGENTS / "quota-watch" / "prompt.md").read_text()
    assert "yerel modele düşer" in p and "atlanır" in p
    assert "bu soruyu atlama" in p
