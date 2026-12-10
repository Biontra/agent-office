"""A plain calendar lookup must survive an overzealous language-model merge."""
from office.agent_runner import AgentOutput
from office.secretary import _verified_lookup

ASK = "Takvimi okuyup sıradaki MATH101 sınavının tarihini ve saatini bul. Yalnızca bilgi ver."


def test_next_course_exam_uses_first_matching_calendar_row():
    out = AgentOutput("planner", "Cevap metni!", sources={"sinavlar":
        "Pazartesi 14.12 10:00-11:00 CMPE113 Quiz\nSalı 15.12 11:00-13:00 MATH101 Midterm"
        "\nCuma 18.12 12:00-13:00 MATH101 Quiz"})
    assert _verified_lookup(out, ASK) == "MATH101 sınavı: Salı 15.12, 11:00–13:00."


def test_exam_lookup_does_not_guess_or_replace_broader_requests():
    out = AgentOutput("planner", "", sources={"sinavlar": "Salı 15.12 11:00-13:00 MATH101 Midterm"})
    assert _verified_lookup(out, ASK + " Bir de takvimime çalışma ekle.") is None
    assert _verified_lookup(out, ASK.replace("MATH101", "MATH10")) == "Takvimde sıradaki MATH10 sınavını bulamadım."
    assert _verified_lookup(AgentOutput("planner", "", sources={"takvim":"okunamadı"}), ASK) is None
