"""Canlı sağlık turunda (faz2/faz3) çıkan sekreter hataları: her biri önce kırmızı görüldü."""
import json

from office.config import load_agents
from office.secretary import handle, parse_plan, render_prompt
from tests.test_secretary import ENV, FakeModels, make_office, route

PARTNER_ROLE = "Fikri hocan gibi sorgular; yalnız devir oturumuyla çalışır."


def _with_partner(tmp_path):
    office = make_office(tmp_path, agents=("a", "b"))
    d = office / "agents" / "p"
    d.mkdir()
    (d / "agent.yaml").write_text(f"role: {PARTNER_ROLE}\nmodel: groq/p\nhandoff_only: true\n")
    (d / "prompt.md").write_text("AJAN p")
    return office


# 1) planda kind=ask adımı ajan sanılmaz: kullanıcıya soru olarak döner
def test_ask_step_in_route_is_a_question_not_unknown_agent(tmp_path):
    office = make_office(tmp_path)
    plan = {"kind": "route", "parallel": False, "steps": [
        {"agent": "a", "task": "bul"}, {"agent": "ask", "task": "Hangi gün olsun?"}]}
    fake = FakeModels(plan)
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert "bilinmeyen ajan" not in reply.text
    assert "Hangi gün olsun?" in reply.text
    assert fake.agents_run() == ["a"]


def test_only_ask_steps_become_an_ask_plan(tmp_path):
    agents = load_agents(make_office(tmp_path) / "agents")
    plan = parse_plan(json.dumps({"kind": "route", "steps": [
        {"kind": "ask", "question": "Hangi ders?"}]}), agents)
    assert plan.kind == "ask" and plan.text == "Hangi ders?" and not plan.dropped


# 2) devir ajanı plan isteminde hiç görünmüyordu: model "hangi uzman?" diye uyduruyordu
def test_plan_prompt_tells_session_only_work_without_its_name(tmp_path):
    agents = load_agents(_with_partner(tmp_path) / "agents")
    prompt = render_prompt(agents, "{agents}")
    assert PARTNER_ROLE in prompt
    assert "- p:" not in prompt


def test_partner_request_in_chain_is_told_when_no_session(tmp_path):
    office = _with_partner(tmp_path)
    fake = FakeModels(route(("a", "ders notunu bul")))
    reply = handle("önce notu bul, sonra o fikri fizik partnerine sorgulat", office_dir=office,
                   call=fake, env=ENV, handoff=False)
    assert "devir oturumu" in reply.text
    assert fake.agents_run() == ["a"]


# 3) son "özetle" adımı aynı ajana ikinci kez gitmez: özet sekreterin birleştirmesidir
def test_summary_step_does_not_rerun_agent(tmp_path):
    office = make_office(tmp_path)
    fake = FakeModels(route(("a", "teslim gününü bul"), ("b", "boş saati söyle"),
                            ("b", "en sonda ikisini tek cümlede özetle")))
    handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    assert fake.agents_run() == ["a", "b"]


# 4) kaynak okunamadıysa son cevap bunu açıkça söyler
def test_unreadable_source_is_told_in_reply(tmp_path):
    office = make_office(tmp_path)
    (office / "agents" / "b" / "tools.py").write_text(
        "def gather(task, context):\n    return {'kayit': 'okunamadı: RECORDINGS_DIR tanımlı değil'}\n")
    fake = FakeModels(route(("a", "bul"), ("b", "kaydı özetle")))
    reply = handle("x", office_dir=office, call=fake, env=ENV, handoff=False)
    lines = reply.text.splitlines()
    i = lines.index("Yapılamayan ya da okunamayan adımlar:")
    assert "b" in lines[i + 1] and "okunamadı: RECORDINGS_DIR tanımlı değil" in lines[i + 1]


def test_failed_gather_is_told_in_reply(tmp_path):
    office = make_office(tmp_path)
    (office / "agents" / "b" / "tools.py").write_text(
        "def gather(task, context):\n    raise RuntimeError('klasör yok')\n")
    reply = handle("x", office_dir=office, call=FakeModels(route(("b", "bak"))), env=ENV, handoff=False)
    lines = reply.text.splitlines()
    i = lines.index("Yapılamayan ya da okunamayan adımlar:")
    assert "klasör yok" in lines[i + 1]


def test_no_failure_block_when_all_read(tmp_path):
    reply = handle("x", office_dir=make_office(tmp_path), call=FakeModels(route(("a", "bul"))), env=ENV,
                   handoff=False)
    assert "Yapılamayan ya da okunamayan adımlar:" not in reply.text


# İddia A) "özet" geçen gerçek iş (son adım değil ya da kendi konusu var) atılmaz
def test_real_job_with_summary_word_is_kept(tmp_path):
    agents = load_agents(make_office(tmp_path) / "agents")
    plan = parse_plan(json.dumps({"kind": "route", "steps": [
        {"agent": "a", "task": "Newton yasalarını bul"}, {"agent": "a", "task": "Termodinamik notlarını özetle"}]}),
        agents)
    assert ("a", "Termodinamik notlarını özetle") in plan.steps


def test_summary_word_in_middle_step_is_kept(tmp_path):
    agents = load_agents(make_office(tmp_path) / "agents")
    plan = parse_plan(json.dumps({"kind": "route", "steps": [
        {"agent": "b", "task": "bul"}, {"agent": "b", "task": "özet hataları tespit et"},
        {"agent": "a", "task": "bak"}]}), agents)
    assert ("b", "özet hataları tespit et") in plan.steps


# İddia B) reddedilen ajan adı ask sorusunu yutmaz
def test_ask_question_survives_rejected_agent(tmp_path):
    agents = load_agents(make_office(tmp_path) / "agents")
    plan = parse_plan(json.dumps({"kind": "route", "steps": [
        {"agent": "Bad Name", "task": "x"}, {"agent": "ask", "task": "Hangi ders?"}]}), agents)
    assert "Hangi ders?" in plan.text or "Hangi ders?" in plan.questions


# İddia C) hata sözcüğü ortada geçse de okunamayan adım söylenir
def test_unread_in_middle_of_source_is_failed():
    from office.agent_runner import AgentOutput
    from office.secretary import _failed_steps
    text = _failed_steps([AgentOutput(agent="b", text="", sources={"hatalar": "a.pdf: okunamadı"})])
    assert "Yapılamayan ya da okunamayan" in text and "a.pdf: okunamadı" in text
