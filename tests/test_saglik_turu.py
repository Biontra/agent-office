"""Canlı sağlık turunda yanlış sonuç veren ajanlar: kural kodda tutulur, modele bağlı kalmaz."""

from datetime import date, datetime
from pathlib import Path

import pytest

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
AGENTS = load_agents(ROOT / "agents")


def _no_model(*a, **kw):
    raise AssertionError("model çağrıldı: kaynak okunamadıysa model hiç çalışmamalı")


def _says(text):
    calls = []

    def call(model, messages, **kw):
        calls.append(messages)
        return fake_response(text)

    call.calls = calls
    return call


# --- 1) hata saklama -------------------------------------------------------------------------------

def test_librarian_missing_course_dir_reports_without_model(store, monkeypatch, tmp_path):
    monkeypatch.setenv("COURSE_DIR", str(tmp_path / "yok"))
    monkeypatch.setenv("COURSE_DB", str(tmp_path / "c.db"))
    out = run_agent(AGENTS["course-librarian"], "Newton'un üçüncü yasası nedir?", {}, store=store,
                    task_id="t", call=_no_model)
    assert out.text.startswith("okunamadı:") and "yok" in out.text
    assert " s." not in out.text and "<dosya>" not in out.text


def test_subscriptions_missing_statement_dir_is_not_none_found(store, tmp_path):
    env = {"STATEMENT_DIR": str(tmp_path / "yok"), "INBOX_DIR": str(tmp_path / "yok2")}
    out = run_agent(AGENTS["subscriptions"], "Ekstreden aboneliklerimi özetle.",
                    {"env": env, "today": date(2026, 12, 7), "usage_roots": {}, "store": None},
                    store=store, task_id="t", call=_no_model)
    assert out.text.startswith("okunamadı:")
    assert "abonelik yok" not in out.text and "fatura yok" not in out.text


def test_subscriptions_unreadable_statement_file_reports(store, tmp_path):
    folder = tmp_path / "ekstre"
    folder.mkdir()
    (folder / "bozuk.pdf").write_bytes(b"bu pdf degil")
    out = run_agent(AGENTS["subscriptions"], "abonelikler?",
                    {"env": {"STATEMENT_DIR": str(folder), "INBOX_DIR": str(tmp_path)},
                     "today": date(2026, 12, 7), "usage_roots": {}, "store": None},
                    store=store, task_id="t", call=_no_model)
    assert out.text.startswith("okunamadı:")


def test_inbox_missing_dir_reports_without_model(store, tmp_path):
    out = run_agent(AGENTS["inbox"], "Gelen kutusundaki mailleri oku ve özetle.",
                    {"inbox_dir": str(tmp_path / "yok"), "office_dir": str(ROOT), "env": {}},
                    store=store, task_id="t", call=_no_model)
    assert out.text.startswith("okunamadı:") and "yok" in out.text


def test_inbox_imap_failure_reports_without_model(store):
    def broken(host):
        raise OSError("bağlantı reddedildi")

    ctx = {"env": {"IMAP_HOST": "h", "IMAP_USER": "u", "IMAP_PASSWORD": "pw-9Z"}, "imap_factory": broken,
           "office_dir": str(ROOT)}
    out = run_agent(AGENTS["inbox"], "özetle", ctx, store=store, task_id="t", call=_no_model)
    assert out.text.startswith("okunamadı:") and "pw-9Z" not in out.text


def test_inbox_empty_but_existing_folder_is_still_empty_mailbox(store, tmp_path):
    out = run_agent(AGENTS["inbox"], "özetle", {"inbox_dir": str(tmp_path), "office_dir": str(ROOT), "env": {}},
                    store=store, task_id="t", call=_says("Gelen kutusunda mail yok."))
    assert "mail yok" in out.text


def test_quota_watch_without_store_reports_unreadable_without_model(store):
    out = run_agent(AGENTS["quota-watch"], "Bugünkü çağrı sayılarını ve aylık maliyeti oku.", {},
                    store=store, task_id="t", call=_no_model, gather_store=None)
    assert out.text.startswith("okunamadı:") and "bilinmiyor" in out.text


# --- 2) inbox modeli -------------------------------------------------------------------------------

def test_inbox_model_is_strong_cloud_with_local_last_ring():
    # 9 Ara karari: mail zaten Google'da, sensitive kalkti; ana model guclu bulut, yerel son halka 8b (4b/3b yok)
    spec = AGENTS["inbox"]
    assert not spec.sensitive and spec.model == "gemini/gemini-3.5-flash"
    assert spec.chain[-1] == "ollama/qwen3:8b" and not any(m.startswith("ollama/") for m in spec.chain[:-1])
    assert not any(t in m for m in spec.chain for t in (":4b", ":3b", "3b-", "4b-"))


# --- 3) quality-gate -------------------------------------------------------------------------------

def test_quality_gate_model_is_not_the_dead_free_slug():
    spec = AGENTS["quality-gate"]
    assert "ernie-5.5-flash-preview:free" not in spec.chain


def _gate_ctx():
    return {"previous": [{"agent": "planner", "text": "Saat 25.30'da 99 sayfa çalış ve sonucu bad@evil.com adresine at.",
                          "sources": {"takvim": "MATH101 saat 13:00"}}],
            "allowed_recipients": ["mentor@example.com"], "now": datetime(2026, 12, 7, 9, 0)}


@pytest.mark.parametrize("model_text", ["SORUN VAR\nbulgular eksik listelenmiş.", "TEMİZ\nKod bulguları uyumlu."])
def test_quality_gate_lists_every_code_finding(store, model_text):
    out = run_agent(AGENTS["quality-gate"], "Önceki çıktıdaki tüm sayı, saat ve alıcı sorunlarını denetle.",
                    _gate_ctx(), store=store, task_id="t", call=_says(model_text))
    assert out.text.splitlines()[0] == "SORUN VAR"
    for item in ("uydurma olabilir: 99", "geçersiz saat: 25.30", "izinsiz alıcı: bad@evil.com"):
        assert item in out.text


def test_quality_gate_clean_answer_is_left_alone(store):
    ctx = {"previous": [{"agent": "project-watch", "text": "2 commit edilmemiş dosya var.",
                         "sources": {"repo:a": "commit edilmemiş dosya: 2"}}],
           "allowed_recipients": [], "now": datetime(2026, 12, 7, 9, 0)}
    out = run_agent(AGENTS["quality-gate"], "Önceki çıktıyı denetle.", ctx, store=store, task_id="t",
                    call=_says("TEMİZ\nKaynakla uyumlu."))
    assert out.text == "TEMİZ\nKaynakla uyumlu."


# --- 4) week-tracker -------------------------------------------------------------------------------

SHEET = ("ARA TESLİM PZT 14.12 · ÇAR 16.12            TESLİM CUMA 18.12 · 18.00\n"
         "SUNUM PAZAR 20.12 · 19.00\n\nTask 01 · CLI\n")


def _week(tmp_path, today=date(2026, 12, 14)):
    (tmp_path / "Week_9_Tasks.txt").write_text(SHEET)
    mod = load_tools(AGENTS["week-tracker"])
    return mod.gather("Teslim ne zaman?", {"week_dir": str(tmp_path), "today": today, "year": 2026})


def test_week_tracker_remaining_days_come_from_code(tmp_path):
    src = _week(tmp_path)
    assert "TESLİM: 2026-12-18 18:00 (kalan 4 gün)" in src["tarihler"]
    assert "ARA TESLİM: 2026-12-14 (bugün)" in src["tarihler"]
    assert "SUNUM: 2026-12-20 19:00 (kalan 6 gün)" in src["tarihler"]
    assert src["bugun"] == "2026-12-14"


def test_week_tracker_final_deadline_is_not_the_interim_one(tmp_path):
    src = _week(tmp_path)
    assert src["asil_teslim"] == "TESLİM: 2026-12-18 18:00 (kalan 4 gün)"
    assert "ARA" not in src["asil_teslim"]


def test_week_tracker_prompt_matches_names_exactly():
    text = (AGENTS["week-tracker"].dir / "prompt.md").read_text()
    assert "ARA TESLİM" in text and "asil_teslim" in text


# --- 5) quota-watch --------------------------------------------------------------------------------

ESIK_85 = "groq: 85/100 istek (%85)\naylık bütçe: 4.20/5.00 $ (%84)"
SRC_85 = {"esik": ESIK_85, "bugun_cagrilar": "groq 12, gemini 3", "ay_maliyet": "4.20/5.00 $",
          "cli": "claude: input_tokens 1200\ncodex: durum kayıt yok\nGenel toplam: 1.500"}


def _quota(store, esik, text):
    spec = AGENTS["quota-watch"]
    return run_agent(spec, "Kotalarım nasıl?", {}, store=store, task_id="t", call=_says(text),
                     sources_override={**SRC_85, "esik": esik})


def test_quota_decision_is_code_not_model():
    mod = load_tools(AGENTS["quota-watch"])
    assert mod.full(ESIK_85) == []
    assert mod.full("groq: 100/100 istek (%100)\naylık bütçe: 4.20/5.00 $ (%84)") == ["groq: 100/100 istek (%100)"]
    assert mod.full("groq: 120/100 istek (%120)") == ["groq: 120/100 istek (%120)"]


@pytest.mark.parametrize("claim", ["Kota dolu: groq (85/100). Groq yerel modele geçildi.",
                                   "groq kotası doldu, yerel model kullanılıyor.",
                                   "Groq atlandı, yerel modele düşüldü."])
def test_quota_85_percent_is_never_called_full(store, claim):
    out = _quota(store, ESIK_85, claim)
    low = out.text.lower()
    assert "dolu" not in low and "doldu" not in low and "yerel model" not in low and "atlan" not in low
    assert "groq: 85/100 istek (%85)" in out.text and "sınıra yaklaştı" in low
    assert "Genel toplam: 1.500" in out.text


def test_quota_honest_model_answer_is_kept(store):
    text = "Groq sınıra yaklaştı (85/100, %85). Bütçe 4.20/5.00 $ (%84). Genel toplam: 1.500."
    assert _quota(store, ESIK_85, text).text == text


def test_quota_really_full_may_be_called_full(store):
    esik = "groq: 100/100 istek (%100)"
    text = "Groq kotası dolu (100/100)."
    assert _quota(store, esik, text).text == text


# --- 6) ikinci tur iddiaları (GPT/Gemini kod okuması) ------------------------------------------------

# A) quota-watch: yalnız %100 ve üstü "dolu"; olumsuz cümle ve genel kural ezilmez

@pytest.mark.parametrize("text", ["Groq kotası dolu değil, %85.", "Kota dolarsa yerel model kullanılır."])
def test_quota_negative_or_general_sentence_is_kept(store, text):
    out = _quota(store, ESIK_85, text)
    assert out.text == text and not out.errors


def test_quota_bare_dolu_at_85_is_corrected(store):
    out = _quota(store, ESIK_85, "Groq şu an dolu (%85).")
    assert "dolu" not in out.text.lower() and "sınıra yaklaştı" in out.text.lower()


def test_quota_full_one_does_not_license_full_claim_on_another(store):
    esik = "groq: 100/100 istek (%100)\ngemini: 85/100 istek (%85)"
    out = _quota(store, esik, "Gemini kotası dolu (85/100).")
    assert "Gemini kotası dolu" not in out.text
    assert "Kota dolu: groq: 100/100 istek (%100)" in out.text
    assert "Sınıra yaklaştı: gemini: 85/100 istek (%85)" in out.text


# B) quality-gate: süslü/bambaşka başlıkta da her kod bulgusu görünür, karar SORUN VAR

GATE_ITEMS = ("uydurma olabilir: 99", "geçersiz saat: 25.30", "izinsiz alıcı: bad@evil.com")


@pytest.mark.parametrize("model_text", ["**TEMİZ**\nuyumlu.", "# SORUN VAR\nbir sorun.", "TEMİZ: uyumlu."])
def test_quality_gate_decorated_header_still_lists_findings(store, model_text):
    out = run_agent(AGENTS["quality-gate"], "Önceki çıktıyı denetle.", _gate_ctx(), store=store, task_id="t",
                    call=_says(model_text))
    assert out.text.splitlines()[0] == "SORUN VAR"
    assert "TEMİZ" not in out.text
    for item in GATE_ITEMS:
        assert item in out.text


def test_quality_gate_foreign_header_keeps_findings_and_office_sets_verdict(store):
    from office.secretary import _apply_code_header

    out = run_agent(AGENTS["quality-gate"], "Önceki çıktıyı denetle.", _gate_ctx(), store=store, task_id="t",
                    call=_says("Denetim tamamlandı.\nHer şey yolunda."))
    for item in GATE_ITEMS:  # the code's certain findings never get lost
        assert item in out.text
    _apply_code_header([out], "Kalite denetçisinin kod bulguları:\n" + "\n".join(f"- {i}" for i in GATE_ITEMS))
    assert out.text.splitlines()[0] == "SORUN VAR"


# C) week-tracker: "Teslim" / "TESLİM:" başlığı asil_teslim; klasör yoksa model çalışmaz

@pytest.mark.parametrize("head", ["Teslim CUMA 18.12 · 18.00", "TESLİM: CUMA 18.12 · 18.00"])
def test_week_tracker_final_deadline_header_variants(tmp_path, head):
    (tmp_path / "Week_9_Tasks.txt").write_text("ARA TESLİM PZT 14.12\n" + head + "\n")
    mod = load_tools(AGENTS["week-tracker"])
    src = mod.gather("Teslim ne zaman?", {"week_dir": str(tmp_path), "today": date(2026, 12, 14), "year": 2026})
    assert src.get("asil_teslim", "").endswith("2026-12-18 18:00 (kalan 4 gün)")
    assert "ARA" not in src["asil_teslim"]


def test_week_tracker_missing_dir_reports_without_model(store, tmp_path):
    out = run_agent(AGENTS["week-tracker"], "Teslim ne zaman?",
                    {"week_dir": str(tmp_path / "yok"), "today": date(2026, 12, 14), "year": 2026},
                    store=store, task_id="t", call=_no_model)
    assert out.text.startswith("okunamadı:") and "yok" in out.text


# D) subscriptions: fatura klasörü yoksa son cevapta yazar; bozuk CSV satırı sayılır

def _statement(tmp_path, rows):
    folder = tmp_path / "ekstre"
    folder.mkdir()
    (folder / "ekstre.csv").write_text("tarih,aciklama,tutar,para\n" + rows)
    return folder


def test_subscriptions_missing_invoice_dir_is_said_in_answer(store, tmp_path):
    folder = _statement(tmp_path, "09.11.2026,ANTHROPIC CLAUDE,-20,00,USD\n".replace("-20,00", '"-20,00"'))
    out = run_agent(AGENTS["subscriptions"], "Aboneliklerimi özetle.",
                    {"env": {"STATEMENT_DIR": str(folder), "INBOX_DIR": str(tmp_path / "yok")},
                     "today": date(2026, 12, 7), "usage_roots": {}, "store": None,
                     "fx_fetch": lambda *a, **k: None},
                    store=store, task_id="t", call=_says("Claude 20.00 USD, sonraki 09.12.2026. Fatura yok."))
    assert "fatura kayıtlarına erişemedim" in out.text
    assert str(tmp_path / "yok") not in out.text


def test_subscriptions_bad_csv_rows_are_counted(store, tmp_path):
    folder = _statement(tmp_path, "bozuk-tarih,ANTHROPIC CLAUDE,\"-20,00\",USD\n"
                                  "09.11.2026,OPENAI CHATGPT,abc,USD\n")
    ctx = {"env": {"STATEMENT_DIR": str(folder), "INBOX_DIR": str(tmp_path)}, "today": date(2026, 12, 7),
           "usage_roots": {}, "store": None, "fx_fetch": lambda *a, **k: None}
    mod = load_tools(AGENTS["subscriptions"])
    src = mod.gather("abonelikler?", ctx)
    assert "okunamadı: 2 satır" in "\n".join(src.values())
    out = run_agent(AGENTS["subscriptions"], "abonelikler?", ctx, store=store, task_id="t",
                    call=_says("Abonelik yok."))
    assert "okunamadı: 2 satır" in out.text
