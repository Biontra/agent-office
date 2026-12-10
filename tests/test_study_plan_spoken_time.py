from office.study_plan import StudyPlan


def test_spoken_duration_revision_keeps_subject_and_shortens_plan():
    plan = StudyPlan()
    assert '45 dakikalık' in plan.respond('session', 'tarihe nasil calisayim 45 dk var')
    reply = plan.respond('session', 'yok yarim saatim varmis')
    assert reply and 'Tarih için 30 dakikalık' in reply


def test_spoken_duration_is_not_a_calendar_request():
    plan = StudyPlan()
    plan.respond('session', 'tarihe nasil calisayim 45 dk var')
    assert plan.respond('session', 'yarim saate fizik quizini ekle') is None
