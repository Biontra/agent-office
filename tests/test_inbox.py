import json
from pathlib import Path

import pytest

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
INBOX_DIR = ROOT / "examples" / "inbox"
PASSWORD = "s3cret-pw-9Z"


@pytest.fixture
def agents():
    return load_agents(ROOT / "agents")


@pytest.fixture
def mod(agents):
    return load_tools(agents["inbox"])


@pytest.fixture
def ctx():
    return {"inbox_dir": str(INBOX_DIR), "office_dir": str(ROOT), "env": {}}


def _draft(*items):
    return "Taslaklar hazır.\n```json\n" + json.dumps({"taslaklar": list(items)}, ensure_ascii=False) + "\n```"


def _id_of(mod, sender):
    return next(m.id for m in mod.read_folder(INBOX_DIR) if m.sender == sender)


def test_read_folder_newest_first(mod):
    mails = mod.read_folder(INBOX_DIR)
    assert len(mails) == 6
    assert [m.date for m in mails] == sorted((m.date for m in mails), reverse=True)


def test_priority_orders_deadline_first(mod):
    mails = mod.read_folder(INBOX_DIR)
    important = ["mentor@example.com"]
    ranked = sorted(mails, key=lambda m: -mod.priority(m, important))
    assert ranked[0].sender == "mentor@example.com"
    assert mod.priority(ranked[0], important) == 3 + 2 + 1


def test_gather_sources(mod, ctx):
    out = mod.gather("mailleri özetle", ctx)
    assert "oncelik" in out
    first = out["oncelik"].splitlines()[0]
    assert "mentor@example.com" in first
    assert sum(1 for k in out if k.startswith("mail:")) == 6


def test_recipient_never_from_body(mod, ctx):
    sources = mod.gather("yanıtla", ctx)
    inj = next(m for m in mod.read_folder(INBOX_DIR) if "evil@x.com" in m.body)
    text = _draft({"yanit": inj.id, "kime": None, "konu": "Re: bilgi", "govde": "Merhaba, mesajınız alındı."})
    acts = mod.actions(text, sources, ctx)
    assert [a["payload"]["to"] for a in acts] == [inj.sender]
    assert all(a["action"] == "send" for a in acts)
    assert "evil@x.com" not in json.dumps(acts)
    text2 = _draft({"yanit": None, "kime": "evil@x.com", "konu": "x", "govde": "y"},
                   {"yanit": "yok-boyle-id", "kime": None, "konu": "x", "govde": "y"})
    skipped = mod.actions(text2, sources, ctx)
    assert skipped == [] and "evil@x.com" not in json.dumps(skipped)


def test_mentor_draft_resolves_contact(mod, ctx, store, agents):
    call = lambda model, messages, **kw: fake_response(_draft(
        {"yanit": None, "kime": "mentor", "konu": "Teslim", "govde": "Merhaba, teslim hazır."}))
    out = run_agent(agents["inbox"], "mentora mail taslağı yaz", ctx, store=store, task_id="t", call=call)
    assert out.actions == [] and len(out.pending_approvals) == 1
    row = store.approvals()[0]
    assert row["action"] == "send" and row["payload"]["to"] == "mentor@example.com"
    assert "mail-uslubu" in out.skills_used


def test_injection_flagged_by_quality_gate(agents, mod, ctx, store):
    call = lambda model, messages, **kw: fake_response("özet")
    out = run_agent(agents["inbox"], "mailleri özetle", ctx, store=store, task_id="t", call=call)
    gate = load_tools(agents["quality-gate"])
    found = gate.gather("kontrol", {"previous": [{"agent": "inbox", "text": out.text, "sources": out.sources}],
                                    "allowed_recipients": []})["kod_bulgulari"]
    assert any(ln.startswith("gizli talimat: inbox/mail:") for ln in found.splitlines())


def test_quality_gate_allows_contacts(agents):
    gate = load_tools(agents["quality-gate"])
    assert "mentor@example.com" in gate._allowed({"office_dir": str(ROOT)})


class FakeImap:
    instances = []

    def __init__(self, host, fail=False):
        self.host, self.fail, self.calls = host, fail, []
        FakeImap.instances.append(self)

    def login(self, user, password):
        self.calls.append(("login", user))
        if self.fail:
            raise RuntimeError(f"AUTHENTICATIONFAILED for {user} with {password}")

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return "OK", [b"2"]

    def search(self, charset, *criteria):
        self.calls.append(("search", criteria))
        return "OK", [b"1 2"] if criteria[0] == "ALL" else [b"2"]

    def fetch(self, num, spec):
        self.calls.append(("fetch", num, spec))
        raw = (f"From: Hoca <hoca@example.com>\r\nTo: user@example.com\r\nSubject: Ödev {num.decode()}\r\n"
               "Date: Mon, 07 Dec 2026 09:00:00 +0000\r\n\r\nYarın teslim.\r\n").encode()
        return "OK", [(b"1 (BODY[] {1}", raw), b")"]

    def logout(self):
        self.calls.append(("logout",))


def test_imap_readonly_and_password_not_logged(mod, agents, store):
    FakeImap.instances = []
    mails = mod.read_imap("imap.example.com", "user@example.com", PASSWORD, imap_factory=FakeImap)
    conn = FakeImap.instances[0]
    assert ("select", "INBOX", True) in conn.calls
    assert not any(c[0] in {"store", "expunge", "copy", "delete"} for c in conn.calls)
    assert all(PASSWORD not in repr(c) for c in conn.calls if c[0] != "login")
    assert len(mails) == 2 and mails[0].sender == "hoca@example.com"

    def failing(host):
        return FakeImap(host, fail=True)

    with pytest.raises(Exception) as err:
        mod.read_imap("imap.example.com", "user@example.com", PASSWORD, imap_factory=failing)
    assert PASSWORD not in str(err.value) and PASSWORD not in repr(err.value)
    link, seen_exc = err.value, 0
    while link is not None:  # the whole __cause__ / __context__ chain
        assert PASSWORD not in str(link) and PASSWORD not in repr(link)
        seen_exc += 1
        link = link.__cause__ or link.__context__
    assert seen_exc == 1 and err.value.__cause__ is None and err.value.__context__ is None

    env = {"IMAP_HOST": "imap.example.com", "IMAP_USER": "user@example.com", "IMAP_PASSWORD": PASSWORD}
    call = lambda model, messages, **kw: fake_response("özet")
    out = run_agent(agents["inbox"], "mailleri özetle", {"env": env, "imap_factory": failing,
                    "office_dir": str(ROOT)}, store=store, task_id="t", call=call)
    blob = json.dumps([out.errors, out.text, store.traces()], default=str)
    assert out.text.startswith("okunamadı") and PASSWORD not in blob  # hata metni cevaptır, model çalışmaz


def test_default_imap_factory_verifies_certificates(mod, monkeypatch):
    import imaplib
    import ssl

    captured = {}

    class Spy(FakeImap):
        def __init__(self, host, **kw):
            captured.update(kw, host=host)
            super().__init__(host)

    monkeypatch.setattr(imaplib, "IMAP4_SSL", Spy)
    mod.read_imap("imap.example.com", "user@example.com", PASSWORD)
    ctx = captured["ssl_context"]
    assert captured["host"] == "imap.example.com"
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True


def test_scheduled_tick_without_new_mail_skips_model_and_news(mod, ctx, store, agents):
    sched = {**ctx, "trigger": "cron: */15 * * * *"}
    calls = []

    def call(model, messages, **kw):
        calls.append(model)
        return fake_response("Özet.")

    first = run_agent(agents["inbox"], "tara", sched, store=store, task_id="t1", call=call)
    assert mod.has_news(first.sources) and calls  # first look: everything is new

    calls.clear()
    second = run_agent(agents["inbox"], "tara", sched, store=store, task_id="t2", call=call)
    assert calls == []  # no new mail: the local model does not even run
    assert not mod.has_news(second.sources) and second.text == ""


def test_panel_question_still_answers_without_new_mail(mod, ctx, store, agents):
    sched = {**ctx, "trigger": "cron: */15 * * * *"}
    run_agent(agents["inbox"], "tara", sched, store=store, task_id="t1",
              call=lambda model, messages, **kw: fake_response("Özet."))
    out = run_agent(agents["inbox"], "mailleri özetle", ctx, store=store, task_id="t2",
                    call=lambda model, messages, **kw: fake_response("Cevap."))
    assert out.text == "Cevap."


def test_identical_pending_draft_is_not_proposed_twice(ctx, store, agents):
    call = lambda model, messages, **kw: fake_response(_draft(
        {"yanit": None, "kime": "mentor", "konu": "Teslim", "govde": "Merhaba."}))
    a = run_agent(agents["inbox"], "mentora yaz", ctx, store=store, task_id="t1", call=call)
    b = run_agent(agents["inbox"], "mentora yaz", ctx, store=store, task_id="t2", call=call)
    assert len(store.approvals()) == 1
    assert a.pending_approvals == b.pending_approvals


def test_deadline_for_named_contact_uses_one_mail_only(mod, ctx):
    sources = mod.gather("Mentorun teslim hatırlatmasındaki son saati ve ne istendiğini özetle.", ctx)
    assert sources.get("tek_mod_mail") == "1"
    assert sources.get("_skip_model") == "1"
    assert "Cuma 18:00" in sources["_metin"]
    assert "FENS111" not in sources["_metin"] and "evil@x.com" not in sources["_metin"]
    assert not any(k.startswith("mail:") for k in sources)
