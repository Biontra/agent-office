from uuid import uuid4

from fastapi.testclient import TestClient
from office.agent_runner import AgentOutput
from office.secretary import OfficeReply, _failed_steps, _verified_media
from ui.app import create_app


def test_recording_note_has_an_opaque_openable_link(tmp_path):
    (tmp_path / "office.yaml").write_text("{}\n")
    folder = tmp_path / "memory" / "notes" / "fizik"
    folder.mkdir(parents=True)
    note = folder / "hafta-4.md"
    note.write_text("Örnek ders notu: net kuvvet sıfırsa ivme sıfırdır.")
    unrelated = tmp_path / "other.md"
    unrelated.write_text("Buna bağlantı verilmemeli.")
    (folder / "alias.md").symlink_to(unrelated)

    def handle(sentence, **kwargs):
        target = "memory/notes/fizik/hafta-4.md" if sentence == "dersi özetle" else "memory/notes/fizik/alias.md"
        return OfficeReply("note-test", "Örnek sonuç", [AgentOutput("recording-notes", "Özet", saved_note=target)], [], "answer")

    with TestClient(create_app(tmp_path, handler=handle, load_env=False), base_url="http://localhost") as c:
        payload = {"chat_id": str(uuid4()), "sentence": "dersi özetle"}
        response = c.post("/task", json=payload).json()
        link = response["artifacts"][0]
        assert link["label"] == "Ders notunu aç"
        assert "memory" not in link["url"] and "hafta" not in link["url"]
        assert c.get(link["url"]).text == note.read_text()
        assert c.get(link["url"]).headers["Content-Type"].startswith("text/plain")
        assert not c.post("/task", json={**payload, "sentence": "başka bir not"}).json().get("artifacts")
        assert c.get("/chat/output/notes/" + uuid4().hex).status_code == 404
        note.unlink()
        note.symlink_to(unrelated)
        assert c.get(link["url"]).status_code == 404


def test_recording_error_keeps_only_the_safe_reason():
    blocked = AgentOutput("recording-notes", "raw", sources={
        "_skip_model": "1", "_metin": "İstediğin kaydı bulamadım. Dosyayı yükler misin?",
        "metin": "okunamadı: /gecici/gizli/traceback",
    })
    text, is_error = _verified_media(blocked)
    assert is_error and "Dosyayı yükler misin?" in text and "traceback" not in text
    warning = _failed_steps([blocked])
    assert "traceback" not in warning and "/gecici" not in warning
