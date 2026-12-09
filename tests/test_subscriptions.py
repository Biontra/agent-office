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


def test_card_is_strong_cloud_with_local_last_ring():
    # 9 Ara karari: ekstre/mail zaten Google'da; ana model guclu bulut, yerel yalniz son halka, kucuk model yok
    spec = load_agents(ROOT / "agents")["subscriptions"]
    assert not spec.sensitive and spec.model == "gemini/gemini-3.5-flash"
    assert spec.fallback == ["gemini/gemini-3.6-flash", "ollama/qwen3:8b"] and spec.triggers == ["cron: 0 9 * * *"]
    assert not any(t in m for m in spec.chain for t in (":4b", ":3b", "tutar-"))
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
    assert set(out) == {"abonelikler", "yaklasan", "bu_hafta", "aylik_toplam", "kullanim", "faturalar", "kur"}
    assert "Claude" in out["abonelikler"] and "MIGROS" not in out["abonelikler"].upper()
    assert "Claude" in out["yaklasan"] and "Higgsfield" not in out["yaklasan"]
    assert "kayıt yok" in out["kullanim"] and "Higgsfield" in out["faturalar"]


def test_future_dated_rows_are_not_past_charges(mod, tmp_path):
    ctx = {"env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement"), "INBOX_DIR": str(tmp_path)},
           "today": date(2026, 12, 7), "usage_roots": {"claude": tmp_path / "yok", "codex": tmp_path / "yok"}}
    out = mod.gather("abonelikler", ctx)
    assert "Gemini | 9.99 USD | son 09.11.2026 | sonraki 09.12.2026" in out["abonelikler"]
    assert "Higgsfield | 9.00 USD | son 15.11.2026 | sonraki 15.12.2026" in out["abonelikler"]
    assert "Gemini" in out["yaklasan"] and "Higgsfield" not in out["yaklasan"]


def test_monthly_total_is_computed_per_currency(mod, tmp_path):
    ctx = {"env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement"), "INBOX_DIR": str(tmp_path)},
           "today": date(2026, 12, 7), "usage_roots": {"claude": tmp_path / "yok", "codex": tmp_path / "yok"}}
    assert mod.gather("abonelikler", ctx)["aylik_toplam"] == "58.99 USD"


def _dec7(tmp_path):
    return {"env": {"STATEMENT_DIR": str(ROOT / "examples" / "statement"), "INBOX_DIR": str(tmp_path)},
            "today": date(2026, 12, 7), "usage_roots": {"claude": tmp_path / "yok", "codex": tmp_path / "yok"}}


def test_this_week_is_computed_by_code(mod, tmp_path):
    # the model said "bu hafta yenilenen abonelik yok" while Gemini renews on 09.12 (Monday 07.12)
    week = mod.gather("bu hafta", _dec7(tmp_path))["bu_hafta"]
    assert week.startswith("Bu hafta (07.12-13.12) yenilenecek: Gemini 9.99 USD 09.12.2026")
    assert "Higgsfield" not in week


def test_this_week_says_none_when_empty(mod, tmp_path):
    ctx = {**_dec7(tmp_path), "today": date(2026, 12, 21)}
    assert mod.gather("bu hafta", ctx)["bu_hafta"] == "Bu hafta (21.12-27.12) yenileme yok."


def test_postcheck_flags_none_when_week_has_renewals(mod):
    src = {"bu_hafta": "Bu hafta (07.12-13.12) yenilenecek: Gemini 9.99 USD 09.12.2026"}
    assert mod.postcheck("Bu hafta yenilenen abonelikler yok.", src) == [
        "bu hafta yenileme var ama cevap yok diyor: Gemini 9.99 USD 09.12.2026"]
    assert mod.postcheck("Bu hafta Gemini 09.12.2026 yenileniyor.", src) == []


def test_after_run_puts_the_week_line_on_top_when_model_skipped_it(mod):
    from office.agent_runner import AgentOutput
    week = "Bu hafta (07.12-13.12) yenilenecek: Gemini 9.99 USD 09.12.2026"
    out = AgentOutput(agent="subscriptions", text="Yenilemeler: Gemini ...",
                      errors=["bu hafta yenileme var ama cevap yok diyor: Gemini 9.99 USD 09.12.2026"])
    mod.after_run(out, {"bu_hafta": week}, {})
    assert out.text.startswith(week + "\n\n") and out.errors == []
    mod.after_run(out, {"bu_hafta": week}, {})
    assert out.text.count(week) == 1
