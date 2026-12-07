import logging

import pytest

from office.models import complete
from tests.conftest import fake_response


def run_fallback(store, error, caplog):
    calls = []

    def call(model, **kwargs):
        calls.append(model)
        if model == "ollama/first":
            raise error
        return fake_response("fallback answer")

    caplog.set_level(logging.WARNING, logger="office.models")
    result = complete(
        ["ollama/first", "ollama/second"], [], store=store,
        task_id="error-trace", agent="test", call=call, env={},
    )
    assert calls == ["ollama/first", "ollama/second"]
    assert result.model == "ollama/second"
    assert result.text == "fallback answer"
    rows = store.traces("error-trace")
    assert len(rows) == 2 and rows[1]["status"] == "ok"
    assert rows[0]["status"] == "error"  # status column stays plain; detail goes to the log
    return caplog.text


def test_timeout_trace_and_fallback(store, caplog):
    status = run_fallback(store, TimeoutError("slow"), caplog)
    assert "ollama/first -> TimeoutError: slow" in status


def test_error_trace_masks_credentials(store, caplog):
    secrets = ["sk-test-secret", "gsk_test_secret", "AIzaTestSecret", "opaque-token"]
    message = "keys: " + " ".join(secrets[:3]) + "; Authorization: Bearer " + secrets[3]
    status = run_fallback(store, RuntimeError(message), caplog)
    assert "RuntimeError: keys: " in status
    assert "***" in status
    assert all(secret not in status for secret in secrets)


@pytest.mark.parametrize("message, expected", [
    # whole detail (type name included) is capped at 200: 14 + 186
    ("x" * 201, "x" * 186),
    ("x" * 181 + "sk-secret-at-boundary", "x" * 181 + "***"),
    ('headers={"Authorization": "Basic opaque-secret"}', 'headers={"Authorization": "***"}'),
    ("authorization: custom-secret\nslow", "authorization: ***\nslow"),
    ("bearer opaque-secret slow", "bearer *** slow"),
])
def test_error_trace_redacts_before_truncation(store, message, expected, caplog):
    status = run_fallback(store, RuntimeError(message), caplog)
    assert "RuntimeError: " + expected in status
    assert "RuntimeError: " + expected + "x" not in status


@pytest.mark.parametrize("message, expected", [
    ("GET https://x.test/?key=opaque-secret failed", "GET https://x.test/?key=*** failed"),
    ("GET https://x.test/?a=1&api_key=opaque-secret&b=2", "GET https://x.test/?a=1&api_key=***&b=2"),
    ('body={"api_key": "opaque-secret"}', 'body={"api_key": "***"}'),
    ('body={"token": "opaque-secret", "n": 1}', 'body={"token": "***", "n": 1}'),
])
def test_error_trace_redacts_unprefixed_keys(store, message, expected, caplog):
    status = run_fallback(store, RuntimeError(message), caplog)
    assert "opaque-secret" not in status
    assert "RuntimeError: " + expected in status


class UnprintableError(Exception):
    def __str__(self):
        raise ValueError("cannot stringify")


def test_unprintable_exception_still_falls_back(store, caplog):
    status = run_fallback(store, UnprintableError(), caplog)
    assert "ollama/first -> UnprintableError: <mesaj okunamadı>" in status


def test_truncation_boundary_exact_detail(store, caplog):
    run_fallback(store, RuntimeError("x" * 185 + "sk-secret"), caplog)
    record = next(r for r in caplog.records if r.name == "office.models")
    detail = record.getMessage().split(" -> ", 1)[1]
    assert detail == "RuntimeError: " + "x" * 185 + "*"  # redacted to *** then whole detail cut at 200
    assert len(detail) <= 200
    assert "secret" not in detail


def detail_of(store, message, caplog):
    run_fallback(store, RuntimeError(message), caplog)
    record = next(r for r in caplog.records if r.name == "office.models")
    return record.getMessage().split(" -> ", 1)[1]


@pytest.mark.parametrize("message, expected", [
    # 1) compound names and password
    ("password=opaque-secret slow", "password=*** slow"),
    ("client_secret=opaque-secret slow", "client_secret=*** slow"),
    ("refresh_token=opaque-secret slow", "refresh_token=*** slow"),
    ("X-Auth-Header: opaque-secret slow", "X-Auth-Header: *** slow"),
    ("db_passwd=opaque-secret&pwd=opaque-secret", "db_passwd=***&pwd=***"),
    ("aws_credential=opaque-secret sig_signature=opaque-secret", "aws_credential=*** sig_signature=***"),
    # 2) JSON with \u escapes in the name
    ('body={"api\\u005fkey": "opaque-secret"}', 'body={"api_key": "***"}'),
    ('body={"pass\\u0077ord": "opaque secret with spaces"}', 'body={"password": "***"}'),
    # 3) percent-encoded name
    ("GET https://x.test/?api%5Fkey=opaque-secret failed", "GET https://x.test/?api_key=*** failed"),
    # 4) comma does not end the value
    ("GET https://x.test/?api_key=alpha,beta&b=2", "GET https://x.test/?api_key=***&b=2"),
])
def test_error_trace_redacts_named_fields(store, message, expected, caplog):
    detail = detail_of(store, message, caplog)
    assert "opaque" not in detail and "secret with" not in detail
    assert "beta" not in detail
    assert detail == "RuntimeError: " + expected


@pytest.mark.parametrize("length", [199, 200, 201, 300, 1000])
def test_error_trace_total_detail_at_most_200(store, length, caplog):
    detail = detail_of(store, "y" * length, caplog)
    assert len(detail) <= 200
    assert detail.startswith("RuntimeError: y")


@pytest.mark.parametrize("message", [
    "model 'nonexist' not found",
    "keyboard error",
    "monkey business, tokenizer failed at offset 3",
])
def test_error_trace_plain_text_untouched(store, message, caplog):
    assert detail_of(store, message, caplog) == "RuntimeError: " + message


def test_error_trace_not_found_readable(store, caplog):
    class NotFoundError(Exception):
        pass
    status = run_fallback(store, NotFoundError("model 'nonexist' not found"), caplog)
    assert "NotFoundError: model 'nonexist' not found" in status


def test_error_trace_decode_failure_uses_raw(store, caplog):
    # broken escape must not crash; plain text still logged
    detail = detail_of(store, "bad \\uZZZZ and %ZZ token=opaque-secret", caplog)
    assert "opaque" not in detail
    assert detail.startswith("RuntimeError: bad ")


def test_error_trace_long_input_stays_fast(store, caplog):
    import time
    started = time.monotonic()
    detail = detail_of(store, "key" * 100000 + " token=opaque-secret", caplog)
    assert time.monotonic() - started < 2
    assert len(detail) <= 200
