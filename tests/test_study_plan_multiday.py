from fastapi.testclient import TestClient
import pytest
from uuid import uuid4

from ui.app import create_app


def never_model(*args, **kwargs):
    raise AssertionError("This explicit study plan doesn't need a model")


@pytest.fixture
def talk(tmp_path):
    (tmp_path / "office.yaml").write_text("{}\n")
    with TestClient(create_app(tmp_path, handler=never_model, load_env=False)) as client:
        sid = str(uuid4())
        def send(message):
            r = client.post("/task", json={"sentence": message, "chat_id": sid})
            assert r.status_code == 200
            return r.json()
        yield send


def test_three_day_math_midterm_plan_finishes_in_the_chat(talk):
    reply = talk("3 günde matematik vizeme hazırlanmam için günlük plan çıkar")
    assert "Matematik için 3 günlük" in reply["text"]
    assert all(f"{n}. gün" in reply["text"] for n in range(1, 4))
    assert "süre tut" in reply["text"] and "yanlış" in reply["text"].lower()
    assert "takvime" in reply["text"] and not reply["pending_approvals"]


def test_worded_two_days_and_daily_duration(talk):
    reply = talk("iki günlük fizik çalışma planı yap, günde 40 dk ayırabilirim")
    assert "Fizik için 2 günlük" in reply["text"]
    assert "40 dk" in reply["text"]
    assert "2. gün" in reply["text"] and "3. gün" not in reply["text"]
    assert not reply["pending_approvals"]


def test_informal_exam_plan_and_filler_duration_correction(talk):
    a = talk("tarih finaline 45 dk çalışcam, plan yap")
    assert "Tarih için 45 dakikalık" in a["text"]
    b = talk("yok ya yarım saatim var")
    assert "Tarih için 30 dakikalık" in b["text"]
    assert not b["pending_approvals"]
