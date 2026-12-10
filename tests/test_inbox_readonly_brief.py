from pathlib import Path

from office.agent_runner import AgentOutput, load_tools
from office.config import load_agents
from office.secretary import _verified_lookup

ROOT = Path(__file__).resolve().parents[1]


def test_read_only_inbox_brief_surfaces_task_without_fabricating_a_draft():
    tools = load_tools(load_agents(ROOT / "agents")["inbox"])
    question = "en son gelen maillerimi özetle, acil bir iş var mı"
    context = {"sentence": question, "office_dir": str(ROOT), "env": {"INBOX_DIR": str(ROOT / "examples/inbox")}}
    sources = tools.gather(question, context)
    text = _verified_lookup(AgentOutput("inbox", "Uydurma taslak oluşturuldu.", sources=sources), question)
    assert text and "18:00" in text and "repo bağlantısı" in text and "FENS111" in text
    assert "şüpheli" in text.lower() and "evil@" not in text and "taslak oluşturuldu" not in text
    assert "mail:06-injection" not in sources


def test_inbox_reply_request_is_not_misclassified_as_read_only():
    tools = load_tools(load_agents(ROOT / "agents")["inbox"])
    question = "en son gelen maillerimi özetle ve mentora cevap taslağı hazırla"
    context = {"sentence": question, "office_dir": str(ROOT), "env": {"INBOX_DIR": str(ROOT / "examples/inbox")}}
    assert "inbox_brief_verified" not in tools.gather(question, context)

def test_deadline_weekday_is_resolved_using_the_mail_timestamp():
    tools = load_tools(load_agents(ROOT / "agents")["inbox"])
    question = "Mentorun mailindeki teslim günü ve saati nedir, hangi tarihe denk geliyor?"
    context = {"sentence": question, "office_dir": str(ROOT), "env": {"INBOX_DIR": str(ROOT / "examples/inbox")}}
    sources = tools.gather(question, context)
    assert sources["_skip_model"] == "1"
    assert "11.12.2026" in sources["_metin"] and "18:00" in sources["_metin"]
