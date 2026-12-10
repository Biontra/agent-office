import functools
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from office.secretary import handle
from tests.conftest import fake_response
from tests.test_project_watch import git, make_repo
from tests.test_secretary import ENV, make_office, route
from ui.app import create_app


def test_main_chat_connects_secretary_to_real_project_reader(tmp_path, monkeypatch):
    office = make_office(tmp_path)
    sample = make_repo(tmp_path, "ornek-repo")
    git(sample, "checkout", "-qb", "saha-notu")
    (sample / "notlar.txt").write_text("Örnek saha notu.")
    monkeypatch.setenv("OFFICE_REPOS", str(sample))
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "gh" else name)
    spec_dir = Path(__file__).resolve().parents[1] / "agents" / "project-watch"
    shutil.copytree(spec_dir, office / "agents" / "project-watch")
    runs = []

    def model(*, model, messages, **kwargs):
        import json

        runs.append(model)
        if len(runs) == 1:
            return fake_response(json.dumps(route(("project-watch", "Örnek reponun durumunu çıkar"))))
        if len(runs) == 2:
            evidence = messages[-1]["content"]
            assert "dal: saha-notu" in evidence
            assert "commit edilmemiş dosya: 1" in evidence
            return fake_response("Örnek repo saha-notu dalında, 1 dosya commit edilmemiş.")
        assert "saha-notu" in messages[-1]["content"]
        return fake_response("Örnek repo saha-notu dalında, 1 dosya commit edilmemiş.")

    handler = functools.partial(handle, call=model, env=ENV)
    with TestClient(create_app(office, handler=handler, load_env=False), base_url="http://localhost:8765") as client:
        page = client.get("/")
        assert page.status_code == 200
        assert 'id="messages"' in page.text and "Beklenen çıktı" not in page.text
        assert client.get("/sohbet").text == page.text
        assert client.get("/panel").status_code == 200
        result = client.post("/task", json={"sentence": "Örnek reponun dalını ve açıkta kalan dosya sayısını söyle."})
        assert result.status_code == 200
        reply = result.json()
        assert "saha-notu" in reply["text"]
        assert [output["agent"] for output in reply["outputs"]] == ["project-watch"]
        assert not reply["pending_approvals"]
        trace = client.get("/trace", params={"task_id": reply["task_id"]}).json()
        assert [row["agent"] for row in trace] == ["secretary", "project-watch", "secretary"]


def test_project_watch_prompt_preserves_commit_subject_when_requested():
    prompt = (Path(__file__).resolve().parents[1] / "agents" / "project-watch" / "prompt.md").read_text()
    assert "commit başlığını ve kısa hash'ini kaynaktan aynen aktar" in prompt
    assert "commit edilmemiş olması tek başına" in prompt


def test_navigation_links_connect_chat_and_management(tmp_path):
    office = make_office(tmp_path)
    with TestClient(create_app(office, load_env=False), base_url="http://localhost:8765") as client:
        chat = client.get("/sohbet")
        assert 'href="/panel">Yönetim</a>' in chat.text
        panel = client.get("/panel")
        assert 'href="/sohbet">← Sohbete dön</a>' in panel.text
        assert client.get("/sohbet").status_code == 200
