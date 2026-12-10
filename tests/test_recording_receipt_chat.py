import functools
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import office.secretary as secretary
from office.agent_runner import run_agent
from tests.test_secretary import ENV, FakeModels, make_office, route
from ui.app import create_app


@pytest.mark.parametrize("write_fails", [False, True])
def test_recording_chat_reports_writer_not_merge(tmp_path, monkeypatch, write_fails):
    root = make_office(tmp_path)
    source = Path(__file__).resolve().parents[1] / "agents" / "recording-notes"
    shutil.copytree(source, root / "agents" / source.name)
    shutil.copytree(source.parent / "quality-gate", root / "agents" / "quality-gate")
    (root / "agents" / "quality-gate" / "agent.yaml").write_text("role: Denetçi\nmodel: groq/gate\nsensitive: false\n")
    cfg = root / "agents" / source.name / "agent.yaml"
    cfg.write_text("role: Ders kaydını not eder\nmodel: groq/fixture\nsensitive: false\n")
    if write_fails:
        (root / "memory" / "notes").mkdir(parents=True)
        (root / "memory" / "notes" / "FENS111").write_text("Bu bir dizin değil.")
    body = "Ders: FENS111\nAna konular:\nKuvvet kütle ile ivmenin çarpımıdır: F = m × a."

    def run(spec, task, context, **kw):
        if spec.name != "recording-notes":
            return run_agent(spec, task, context, **kw)
        return run_agent(spec, task, context, sources_override={
            "kayit": "ornek.wav", "ders": "FENS111", "metin": body,
        }, **kw)

    # Use the real route, agent and file writer; the default merge invents an unrelated answer.
    monkeypatch.setattr(secretary, "run_agent", run)
    fake = FakeModels(route(("recording-notes", "Kaydı özetle")), agent_text=body)
    from tests.conftest import fake_response

    def provider(model, messages, **kw):
        if model == "groq/gate":
            return fake_response("SORUN VAR: Denetçinin serbest metni.")
        return fake(model, messages, **kw)

    handler = functools.partial(secretary.handle, call=provider, env=ENV)
    client = TestClient(create_app(root, handler=handler, load_env=False), base_url="http://localhost:8765")
    reply = client.post("/task", json={"sentence": "Örnek ders kaydını özetle."}).json()["text"]
    note = root / "memory" / "notes" / "FENS111" / "ornek.md"
    assert "Birleşik cevap." not in reply and "Denetçinin serbest metni" not in reply
    if write_fails:
        assert "Ders notu kaydedilemedi." in reply and not note.is_file()
    else:
        assert "Ders notu kaydedildi: ornek.md" in reply
        assert "F = m × a" in note.read_text() and "F = m × a" in reply
