import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from ui.app import create_app


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg unavailable")
@pytest.mark.parametrize("request_text", [
    "Bunun başından ilk 1 saniyeyi kesiver", "ilk bir saniyeyi çıkarır mısın?",
    "İlk bir saniyeyi at, gerisi kalsın. Orijinale dokunma.",
])
def test_upload_approval_and_download_genuine_video(tmp_path, monkeypatch, request_text):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}\n")
    src = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=s=96x96:r=20:d=3",
                    "-c:v","libx264",str(src)], check=True)
    original = src.read_bytes()
    def no_model(*a, **k):
        raise AssertionError("A direct clip edit doesn't require a model")
    with TestClient(create_app(tmp_path,handler=no_model,load_env=False),base_url="http://localhost") as c:
        assert 'type="file"' in c.get("/sohbet").text
        thread = str(uuid4())
        args = {"chat_id":thread,"name":"source.mp4"}
        h = {"Content-Type":"application/octet-stream","Origin":"http://localhost"}
        assert c.post("/chat/upload", params=args, content=b"not a clip", headers=h).status_code == 422
        assert c.post("/chat/upload", params=args, content=src.read_bytes(), headers={**h,"Origin":"http://other.example"}).status_code==403
        upload=c.post("/chat/upload", params=args, content=src.read_bytes(), headers=h)
        assert upload.status_code==200, upload.text
        ticket=upload.json()["id"]
        q={"sentence":request_text,"attachment":ticket,"chat_id":str(uuid4())}
        assert c.post("/task",json=q).status_code==404
        neg=c.post("/task",json={**q,"sentence":"İlk 1 saniyeyi kesme","chat_id":thread})
        assert neg.json()["pending_approvals"] == []
        r=c.post("/task",json={**q,"chat_id":thread})
        assert r.status_code==200, r.text
        assert not list(tmp_path.glob("outbox/video/*.mp4"))
        ids=r.json()["pending_approvals"]
        assert len(ids)==1
        done=c.post(f"/approvals/{ids[0]}",json={"approved":True}).json()
        media=c.get(done["artifact"]["url"])
        assert media.status_code==200 and media.headers["content-type"]=="video/mp4"
        dest=tmp_path/"render.mp4"; dest.write_bytes(media.content)
        seconds=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(dest)]))
        assert 1.9 <= seconds <= 2.1
        assert src.read_bytes() == original and original != dest.read_bytes()


def test_scene_opens_in_sandbox_and_symlink_does_not_serve(tmp_path, monkeypatch):
    (tmp_path / "office.yaml").write_text("{}\n")
    d=tmp_path/"outbox"/"scenes"; d.mkdir(parents=True)
    (d/"test.html").write_text("<p>Scene example</p>")
    (d/"private.html").symlink_to(tmp_path/"office.yaml")
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    with TestClient(create_app(tmp_path,load_env=False),base_url="http://localhost") as c:
        r=c.get("/chat/output/scenes/test.html")
        assert r.status_code==200 and "Scene example" in r.text
        assert "sandbox allow-scripts;" in r.headers["content-security-policy"]
        assert "allow-same-origin" not in r.headers["content-security-policy"]
        assert c.get("/chat/output/scenes/private.html").status_code==404



def test_no_attachment_requests_a_real_file_instead_of_claiming_an_edit(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")

    def no_model(*args, **kwargs):
        raise AssertionError("there is no file for this action")

    with TestClient(create_app(tmp_path, handler=no_model, load_env=False), base_url="http://localhost") as c:
        for text in ("bu videonun başından 2 saniyeyi at ama video yüklemedim", "klibin sonundan 4 saniye kes"):
            r = c.post("/task", json={"sentence": text}).json()
            assert "Video ekle" in r["text"] and not r["pending_approvals"] and not r["artifacts"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg unavailable")
def test_interior_cut_and_keep_range_generate_different_mp4s(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")
    src = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x96:r=20:d=6",
                    "-c:v", "libx264", str(src)], check=True)
    original = src.read_bytes()
    def no_model(*args, **kwargs):
        raise AssertionError("range edit must use real source, not the model")
    with TestClient(create_app(tmp_path, handler=no_model, load_env=False), base_url="http://localhost") as c:
        key = str(uuid4())
        ticket = c.post("/chat/upload", params={"chat_id": key, "name": src.name}, content=original,
                        headers={"Origin": "http://localhost", "Content-Type": "application/octet-stream"}).json()["id"]
        def ask(q):
            return c.post("/task", json={"sentence": q, "attachment": ticket, "chat_id": key}).json()
        for q in ("2 ile 4 saniye arasını kesme", "8 ile 10 saniye arasını kes",
                  "2 ile 4 saniye arası kalsın ama orayı kes"):
            assert not ask(q)["pending_approvals"], q
        for q, expected, span in (
            ("ortadaki 2 saniyeyi cikar 2 ile 4 arasi yanlari birlestir orijinal kalsin", 4, "2.00–4.00"),
            ("bu 6 snlik klibin 2 ile 5 sn arasi kalsin geri kalanini cikar orjinale dokunma", 3, "5.00–6.00"),
        ):
            plan = ask(q)
            assert len(plan["pending_approvals"]) == 1 and span in plan["text"]
            aid = plan["pending_approvals"][0]
            done = c.post(f"/approvals/{aid}", json={"approved": True}).json()
            result = c.get(done["artifact"]["url"])
            assert result.status_code == 200
            target = tmp_path / f"{expected}.mp4"
            target.write_bytes(result.content)
            seconds = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                                     "format=duration", "-of", "csv=p=0", str(target)]))
            assert abs(seconds - expected) < .1
            assert src.read_bytes() == original


def test_audio_question_explains_actual_input_instead_of_claiming_upload(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.delenv("RECORDINGS_DIR", raising=False)
    (tmp_path / "office.yaml").write_text("{}")
    def no_model(*args, **kwargs):
        raise AssertionError("UI capability must not depend on the model")
    with TestClient(create_app(tmp_path, handler=no_model, load_env=False), base_url="http://localhost") as c:
        r = c.post("/task", json={"sentence": "ders kaydi nereye yukleniyo burda ozetlemek icin"}).json()
        assert "ses dosyası yükleme alanı yok" in r["text"] and "metin" in r["text"]
