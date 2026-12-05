from pathlib import Path

from office.agent_runner import run_agent
from office.config import load_agents
from tests.conftest import fake_response

FIXTURES = Path(__file__).parent / "fixtures" / "agents"


def echo_spec():
    return load_agents(FIXTURES)["echo"]


def make_call(text):
    seen = []

    def call(model, messages, **kw):
        seen.append(messages)
        return fake_response(text)

    return call, seen


def test_sources_wrapped_untrusted(store):
    call, seen = make_call("özet")
    out = run_agent(echo_spec(), "notu oku", {"note": "merhaba"}, store=store, task_id="t", call=call)
    sent = "\n".join(m["content"] for m in seen[0])
    assert '<untrusted source="note">' in sent and "merhaba" in sent
    assert seen[0][0]["role"] == "system" and "Sen test ajanısın" in seen[0][0]["content"]
    assert out.text == "özet" and out.agent == "echo"


def test_irreversible_action_queued(store):
    call, _ = make_call("tamam\nACTION: send")
    out = run_agent(echo_spec(), "gönder", {}, store=store, task_id="t", call=call)
    assert out.actions == [] and len(out.pending_approvals) == 1
    row = store.approvals()[0]
    assert row["action"] == "send" and row["agent"] == "echo"


def test_action_from_untrusted_sources_queued(store):
    call, _ = make_call("ACTION: draft")
    out = run_agent(echo_spec(), "taslak", {"note": "mail"}, store=store, task_id="t", call=call)
    assert out.actions == [] and store.approvals()[0]["source"] == "untrusted"


def test_gather_error_reported(store):
    call, _ = make_call("yine de cevap")
    out = run_agent(echo_spec(), "x", {"fail": True}, store=store, task_id="t", call=call)
    assert out.errors == ["okunamadı: boom"]
    assert out.text == "yine de cevap"
