import json
from datetime import date

from office.usage import cli_usage, provider_calls_today


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def test_cli_usage_reads_numbers_only(tmp_path):
    claude, codex = tmp_path / "claude", tmp_path / "codex"
    _write(claude / "p" / "a.jsonl", [
        {"message": {"role": "user", "content": "GIZLI METIN", "usage": {"input_tokens": 10, "output_tokens": 5}}},
        {"message": {"content": "baska GIZLI", "usage": {"input_tokens": 1, "output_tokens": 2}}},
        {"type": "summary", "text": "GIZLI"},
    ])
    _write(codex / "s.jsonl", [
        {"payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 3, "output_tokens": 1}}}},
        {"payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 7, "output_tokens": 4}}}},
        {"payload": {"type": "message", "text": "GIZLI"}},
    ])
    out = cli_usage(date(2020, 1, 1), {"claude": claude, "codex": codex})
    assert out["claude"] == {"input_tokens": 11, "output_tokens": 7, "dosya": 1}
    assert out["codex"] == {"input_tokens": 7, "output_tokens": 4, "dosya": 1}
    assert "GIZLI" not in json.dumps(out)


def test_cli_usage_skips_old_files(tmp_path):
    _write(tmp_path / "a.jsonl", [{"message": {"usage": {"input_tokens": 9, "output_tokens": 9}}}])
    out = cli_usage(date(2999, 1, 1), {"claude": tmp_path})
    assert out["claude"]["input_tokens"] == 0 and out["claude"]["dosya"] == 0


def test_cli_usage_missing_root(tmp_path):
    out = cli_usage(date(2020, 1, 1), {"claude": tmp_path / "yok"})
    assert out["claude"] == {"durum": "kayıt yok"}
    assert out["codex"] == {"durum": "kayıt yok"}


def test_provider_calls_today(store):
    store.log_trace("t1", "a", "groq/openai/gpt-oss-120b", 1, 1, 0.1, 0.0, "ok")
    store.log_trace("t2", "a", "groq/llama", 1, 1, 0.1, 0.0, "ok")
    store.log_trace("t3", "a", "ollama/qwen3:4b-instruct", 1, 1, 0.1, 0.0, "ok")
    assert provider_calls_today(store) == {"groq": 2, "ollama": 1}
    assert provider_calls_today(store, date(2001, 1, 1)) == {}


def test_token_value_parsing():
    from office.usage import token_value
    assert token_value(12) == 12
    assert token_value("1.234.567") == 1234567
    assert token_value("1234567") == 1234567
    assert token_value("1.23.4") is None and token_value("abc") is None
    assert token_value(None) is None and token_value(True) is None and token_value(1.5) is None
    assert token_value("1,234") is None and token_value("-5") is None


# --- sağlık turu: "Genel toplam" ilgisiz sayıları topluyordu ---
from office.usage import grand_total_line  # noqa: E402


def test_claude_message_repeated_per_block_counted_once(tmp_path):
    # Claude Code aynı mesajı her içerik bloğu için ayrı satıra yazar, usage her satırda aynıdır
    u = {"input_tokens": 2, "output_tokens": 100}
    _write(tmp_path / "c" / "p" / "a.jsonl", [
        {"message": {"id": "m1", "usage": u}}, {"message": {"id": "m1", "usage": u}},
        {"message": {"id": "m1", "usage": u}}, {"message": {"id": "m2", "usage": {"input_tokens": 1, "output_tokens": 5}}},
    ])
    out = cli_usage(date(2020, 1, 1), {"claude": tmp_path / "c"})
    assert (out["claude"]["input_tokens"], out["claude"]["output_tokens"]) == (3, 105)


def test_codex_input_excludes_cached_like_claude(tmp_path):
    # Claude'un input_tokens'ı önbelleği saymaz, Codex'inki sayar: ikisi aynı türe getirilmeden toplanmaz
    _write(tmp_path / "x" / "s.jsonl", [{"payload": {"type": "token_count", "info": {"total_token_usage": {
        "input_tokens": 1000, "cached_input_tokens": 900, "output_tokens": 4}}}}])
    _write(tmp_path / "c" / "p" / "a.jsonl", [{"message": {"id": "m", "usage": {"input_tokens": 10, "output_tokens": 5}}}])
    out = cli_usage(date(2020, 1, 1), {"claude": tmp_path / "c", "codex": tmp_path / "x"})
    assert out["codex"]["input_tokens"] == 100
    assert grand_total_line(out) == "Genel toplam: 119"


def test_codex_unreadable_cached_marks_total_missing(tmp_path):
    _write(tmp_path / "x" / "s.jsonl", [{"payload": {"type": "token_count", "info": {"total_token_usage": {
        "input_tokens": 1000, "cached_input_tokens": "abc", "output_tokens": 4}}}}])
    out = cli_usage(date(2020, 1, 1), {"codex": tmp_path / "x"})
    assert "eksik" in grand_total_line(out)


def test_old_line_in_fresh_file_is_not_counted(tmp_path):
    rows = [{"timestamp": "2026-11-29T10:00:00Z", "message": {"usage": {"input_tokens": 1000, "output_tokens": 1}}},
            {"timestamp": "2026-12-08T10:00:00Z", "message": {"usage": {"input_tokens": 5, "output_tokens": 2}}}]
    _write(tmp_path / "c" / "a.jsonl", rows)  # file mtime is now
    out = cli_usage(date(2026, 12, 2), {"claude": tmp_path / "c"})
    assert out["claude"]["input_tokens"] == 5 and out["claude"]["output_tokens"] == 2


def test_codex_session_counts_only_window_growth(tmp_path):
    def ev(ts, i, o):
        return {"timestamp": ts, "payload": {"type": "token_count",
                "info": {"total_token_usage": {"input_tokens": i, "output_tokens": o}}}}

    _write(tmp_path / "x" / "s.jsonl", [ev("2026-11-29T10:00:00Z", 1000, 100), ev("2026-12-08T10:00:00Z", 1030, 107)])
    out = cli_usage(date(2026, 12, 2), {"codex": tmp_path / "x"})
    assert out["codex"]["input_tokens"] == 30 and out["codex"]["output_tokens"] == 7


# --- dış denetim: kullanım toplamı şişiyordu; kesin değilse "eksik" ---
import os  # noqa: E402
import time  # noqa: E402

import pytest  # noqa: E402


def _ev(ts, i, o):
    row = {"payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": i, "output_tokens": o}}}}
    if ts is not None:
        row["timestamp"] = ts
    return row


def test_codex_gpt_example_window_growth_not_raw_total(tmp_path):
    # GPT örneği: pencere öncesi 1000/100, pencere içi 1030/50 -> input 30; output geriye gitti, kesin değil
    _write(tmp_path / "x" / "s.jsonl", [_ev("2026-11-29T10:00:00Z", 1000, 100), _ev("2026-12-08T10:00:00Z", 1030, 50)])
    out = cli_usage(date(2026, 12, 2), {"codex": tmp_path / "x"})
    assert out["codex"]["input_tokens"] == 30
    assert out["codex"]["output_tokens"] == "eksik"
    assert "eksik" in grand_total_line(out)


def test_codex_unreadable_base_is_missing_not_full_total(tmp_path):
    # pencere öncesi toplam hiç okunamıyor (BROKEN): pencere içi ham toplam dönmez
    old = {"timestamp": "2026-11-29T10:00:00Z", "payload": {"type": "token_count",
           "info": {"total_token_usage": "abc"}}}
    _write(tmp_path / "x" / "s.jsonl", [old, _ev("2026-12-08T10:00:00Z", 1030, 107)])
    out = cli_usage(date(2026, 12, 2), {"codex": tmp_path / "x"})
    assert out["codex"]["input_tokens"] == "eksik" and out["codex"]["output_tokens"] == "eksik"
    # tek alanı okunamıyorsa yalnız o alan eksik, diğeri kesin fark
    old = {"timestamp": "2026-11-29T10:00:00Z", "payload": {"type": "token_count",
           "info": {"total_token_usage": {"input_tokens": "abc", "output_tokens": 100}}}}
    _write(tmp_path / "x" / "s.jsonl", [old, _ev("2026-12-08T10:00:00Z", 1030, 107)])
    out = cli_usage(date(2026, 12, 2), {"codex": tmp_path / "x"})
    assert out["codex"]["input_tokens"] == "eksik" and out["codex"]["output_tokens"] == 7


def test_codex_broken_line_before_window_is_not_overwritten(tmp_path):
    path = tmp_path / "x" / "s.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(_ev("2026-11-29T10:00:00Z", 1000, 100)) + "\n{bozuk satır\n"
                    + json.dumps(_ev("2026-12-08T10:00:00Z", 1030, 107)) + "\n")
    out = cli_usage(date(2026, 12, 2), {"codex": tmp_path / "x"})
    assert out["codex"]["input_tokens"] == "eksik" and out["codex"]["output_tokens"] == "eksik"


@pytest.fixture
def istanbul_tz():
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Istanbul"  # UTC+3, yaz saati yok
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def test_cutoff_is_local_midnight_against_utc_records(tmp_path, istanbul_tz):
    # since=2 Ara yerel gece yarısı = 1 Ara 21:00Z; 22:30Z içeride, 20:30Z dışarıda
    _write(tmp_path / "c" / "a.jsonl", [
        {"timestamp": "2026-12-01T20:30:00Z", "message": {"usage": {"input_tokens": 1000, "output_tokens": 0}}},
        {"timestamp": "2026-12-01T22:30:00Z", "message": {"usage": {"input_tokens": 5, "output_tokens": 0}}},
        {"timestamp": "2026-12-01T22:30:00", "message": {"usage": {"input_tokens": 7, "output_tokens": 0}}},
    ])
    out = cli_usage(date(2026, 12, 2), {"claude": tmp_path / "c"})
    # saat dilimsiz kayıt UTC sayılır (Claude/Codex günlükleri UTC yazar)
    assert out["claude"]["input_tokens"] == 12


def test_untimed_line_counts_only_when_file_born_inside_window(tmp_path, monkeypatch):
    from office import usage
    _write(tmp_path / "c" / "a.jsonl", [{"message": {"usage": {"input_tokens": 9, "output_tokens": 1}}}])
    out = cli_usage(date(2020, 1, 1), {"claude": tmp_path / "c"})
    assert (out["claude"]["input_tokens"], out["claude"]["output_tokens"]) == (9, 1)  # dosya pencere içinde doğdu
    monkeypatch.setattr(usage, "_born", lambda path: 0.0)  # dosya pencereden önce açılmış: satırın yaşı bilinmez
    out = cli_usage(date(2020, 1, 1), {"claude": tmp_path / "c"})
    assert out["claude"]["input_tokens"] == "eksik" and out["claude"]["output_tokens"] == "eksik"
