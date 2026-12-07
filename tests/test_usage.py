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
    store.log_trace("t3", "a", "ollama/qwen3:4b", 1, 1, 0.1, 0.0, "ok")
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
