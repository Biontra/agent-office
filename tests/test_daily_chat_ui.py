"""Daily wording through the same endpoint the chat uses, with only local fixtures."""
from datetime import date
from pathlib import Path
import uuid
from fastapi.testclient import TestClient
from office.agent_runner import AgentOutput
from office.secretary import OfficeReply
from ui.app import create_app

ROOT = Path(__file__).resolve().parents[1]
FIRST, SECOND = str(uuid.uuid4()), str(uuid.uuid4())

def panel(tmp_path, monkeypatch):
    import shutil
    (tmp_path / 'office.yaml').write_text('{}\n')
    for name in ("planner", "week-tracker", "subscriptions"):
        target = tmp_path / "agents" / name
        shutil.copytree(ROOT / "agents" / name, target)
    from office import daily_chat
    monkeypatch.setattr(daily_chat, "istanbul_today", lambda: date(2026, 12, 10))
    cal = tmp_path / "test.ics"
    cal.write_text("BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:1\nDTSTART:20261210T130000\nDTEND:20261210T134000\nSUMMARY:Fizik\nEND:VEVENT\nBEGIN:VEVENT\nUID:2\nDTSTART:20261211T130000\nDTEND:20261211T134000\nSUMMARY:Yarınki etkinlik\nEND:VEVENT\nEND:VCALENDAR\n")
    monkeypatch.setenv("CALENDAR_ICS", str(cal))
    monkeypatch.setenv("WEEK_PDF_DIR", str(ROOT / "examples/week"))
    monkeypatch.setenv("STATEMENT_DIR", str(ROOT / "examples/statement"))
    from office.mcp_client import McpUnavailable
    def offline(*args, **kwargs):
        raise McpUnavailable("calendar", "test")
    monkeypatch.setattr("office.mcp_client.call_tool", offline)

    def handler(sentence, **kwargs):
        assert sentence == "NEXA sunumu ne zaman?"
        return OfficeReply("fake", "Sunum 20 Aralık.", [AgentOutput("week-tracker", "", sources={
            "tarihler": "SUNUM: 2026-12-20 19:00 (kalan 10 gün)"})], [], "answer")

    return TestClient(create_app(tmp_path, handler=handler, load_env=False), base_url="http://localhost")


def ask(client, text, thread=FIRST):
    response = client.post("/task", json={"sentence": text, "chat_id": thread})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pending_approvals"] == []
    return body["text"]


def test_today_is_short_and_only_today(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    assert "13:00–13:40 Fizik" in ask(c, "Bugün ne var?")
    assert "Yarınki etkinlik" not in ask(c, "Bugün ne var?")
    assert "10 gün" in ask(c, "Peki sunuma kaç gün var?")


def test_short_subscription_reads_statement(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    assert ask(c, "Claude kaç para?") == "Kayıtlı Claude aboneliği aylık 20,00 USD."
    monkeypatch.setenv("STATEMENT_DIR", str(tmp_path / "missing"))
    assert "20" not in ask(c, "Claude kaç para?")


def test_followup_uses_only_this_tab_verified_dates(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    assert "20 Aralık" in ask(c, "NEXA sunumu ne zaman?")
    assert ask(c, "Peki kaç gün kaldı?") == "NEXA sunumuna 10 gün kaldı."
    assert "10 gün" not in ask(c, "Peki kaç gün kaldı?", thread=SECOND)


def test_asking_for_lira_does_not_present_dollars_as_lira(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    text = ask(c, "Claude kaç TL?")
    assert "20,00 USD" in text and "TRY karşılığını doğrulamadım" in text


def test_today_uses_istanbul_time_for_calendar_service_events(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    monkeypatch.setattr("office.mcp_client.call_tool", lambda *a, **kw: (
        '[{"summary":"Deney","start":"2026-12-10T10:00:00+00:00","end":"2026-12-10T10:40:00+00:00"}]'))
    assert "13:00–13:40 Deney" in ask(c, "Bugün ne var?")


def test_quick_change_of_topic_does_not_reuse_previous_project_date(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    assert "10 gün" in ask(c, "Sunuma kaç gün var?")
    assert "20,00 USD" in ask(c, "Claude kaç para?")
    assert ask(c, "Peki kaç gün kaldı?") == "Sunuma mı, teslime mi?"


def test_weekly_agenda_recognizes_natural_wording_without_model(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    for phrasing in ("Bu hafta ne işim var?", "Haftalık programım ne?", "Bu hafta takvimde ne var?"):
        reply = ask(c, phrasing)
        assert "Takvimde" in reply
        assert "Fizik" in reply and "Yarınki etkinlik" in reply
        assert "07.12–13.12" in reply


def test_study_plan_is_actionable_without_exam_or_model(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    answer = ask(c, "tarih için çalışma planı öner o zaman")
    assert "zaman çizelgesi" in answer and "neden-sonuç" in answer
    assert "takvime" in answer.lower()
    short = ask(c, "yok 25 dakikam var")
    assert "25 dakikalık" in short and "Tarih" in short
    assert all(part in short for part in ("10 dk", "8 dk", "7 dk"))


def test_different_course_and_topic_get_different_study_work(tmp_path, monkeypatch):
    c = panel(tmp_path, monkeypatch)
    answer = ask(c, "Matematikte integral alan hacim için 40 dakikalık çalışma planı yap")
    assert "yarıçap" in answer and "integral" in answer.casefold()
    assert "40 dakikalık" in answer
    assert "zaman çizelgesi" not in answer
