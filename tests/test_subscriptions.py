from datetime import date
from pathlib import Path

import pytest

from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent
STATEMENT = ROOT / "examples" / "statement" / "ekstre.csv"


@pytest.fixture(scope="module")
def mod():
    return load_tools(load_agents(ROOT / "agents")["subscriptions"])


def test_card_is_sensitive_local_only():
    spec = load_agents(ROOT / "agents")["subscriptions"]
    assert spec.sensitive and spec.model == "ollama/tutar-qwen-q4km"
    assert spec.fallback == ["ollama/qwen3:4b"] and spec.triggers == ["cron: 0 9 * * *"]
    assert not hasattr(load_tools(spec), "actions")


def test_parse_csv_turkish_decimal(mod, tmp_path):
    f = tmp_path / "e.csv"
    f.write_text('tarih,aciklama,tutar,para\n05.12.2026,TEST,"-1.234,56",TRY\n')
    (txn,) = mod.parse_statement(f)
    assert txn.amount == -1234.56 and txn.date == date(2026, 12, 5) and txn.currency == "TRY"


def test_parse_pdf_style_lines(mod):
    txns = mod.parse_lines("başlık\n05.12.2026 ANTHROPIC CLAUDE PRO -1.234,56\nilgisiz satır\n")
    assert [(t.desc, t.amount) for t in txns] == [("ANTHROPIC CLAUDE PRO", -1234.56)]


def test_find_known_and_recurring(mod):
    subs = mod.find_subscriptions(mod.parse_statement(STATEMENT))
    assert {s.vendor for s in subs} == {"Claude", "ChatGPT", "Gemini", "Higgsfield"}


def test_recurring_unknown_vendor_found(mod):
    T = mod.Txn
    txns = [T(date(2026, 10, 3), "ACME CLOUD 123", -50.0, "TRY"), T(date(2026, 11, 3), "ACME CLOUD 456", -52.0, "TRY"),
            T(date(2026, 11, 9), "SHOP", -10.0, "TRY"), T(date(2026, 12, 9), "SHOP", -90.0, "TRY")]
    assert [s.vendor for s in mod.find_subscriptions(txns)] == ["ACME CLOUD"]


def test_next_renewal_clamps_month_end(mod):
    T = mod.Txn
    one = lambda d: mod.find_subscriptions([T(d, "CLAUDE", -20.0, "USD")])[0].next_renewal
    assert one(date(2027, 1, 31)) == date(2027, 2, 28)
    assert one(date(2028, 1, 31)) == date(2028, 2, 29)
    assert one(date(2026, 12, 5)) == date(2027, 1, 5)


def test_due_soon_three_days(mod):
    S = mod.Sub
    subs = [S("A", 1, "USD", date(2026, 11, 5), date(2026, 12, 5)), S("B", 1, "USD", date(2026, 11, 9), date(2026, 12, 9))]
    assert [s.vendor for s in mod.due_soon(subs, date(2026, 12, 3))] == ["A"]
    assert [s.vendor for s in mod.due_soon(subs, date(2026, 12, 3), days=6)] == ["A", "B"]


def test_has_news_false_when_nothing_due(mod):
    assert mod.has_news({"yaklasan": ""}) is False
    assert mod.has_news({"abonelikler": "x"}) is False
    assert mod.has_news({"yaklasan": "Claude - 05.12.2026"}) is True


def test_invoice_lines(mod, tmp_path):
    (tmp_path / "a.eml").write_text("From: Higgsfield <b@example.com>\nSubject: Higgsfield receipt\n"
                                    "Date: Wed, 02 Dec 2026 12:00:00 +0300\n\nAmount: 9.00 USD\n")
    (tmp_path / "b.eml").write_text("From: x@example.com\nSubject: Merhaba\n\nAmount: 1 USD\n")
    assert mod.invoice_lines(tmp_path) == ["Higgsfield · 9.00 USD · 2026-12-02"]
    assert mod.invoice_lines(ROOT / "examples" / "inbox") == ["Higgsfield · 9.00 USD · 2026-12-02"]


def test_gather_sources(mod, tmp_path):
    ctx = {"env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement"), "INBOX_DIR": str(ROOT / "examples" / "inbox")},
           "today": date(2027, 1, 3), "usage_roots": {"claude": tmp_path / "yok", "codex": tmp_path / "yok"}}
    out = mod.gather("abonelikler", ctx)
    assert set(out) == {"abonelikler", "yaklasan", "kullanim", "faturalar"}
    assert "Claude" in out["abonelikler"] and "MIGROS" not in out["abonelikler"].upper()
    assert "Claude" in out["yaklasan"] and "Higgsfield" not in out["yaklasan"]
    assert "kayıt yok" in out["kullanim"] and "Higgsfield" in out["faturalar"]
