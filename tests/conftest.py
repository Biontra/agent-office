import pytest

from office.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "office.db")


def fake_response(text, tokens_in=10, tokens_out=5):
    return {
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out},
    }


@pytest.fixture(autouse=True)
def no_scheduler_thread(monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.setenv("OFFICE_ALLOWED_HOSTS", "testserver")
