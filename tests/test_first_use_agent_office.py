"""Blind first-use acceptance via the same HTTP contract as /sohbet (NOT a browser run).

Offline smoke: .venv/bin/python -m pytest -q tests/test_first_use_agent_office.py
Unscripted local model: OFFICE_FIRST_USE_LOCAL=1 .venv/bin/python -m pytest -q tests/test_first_use_agent_office.py
Actual Chrome (macOS, Node >=22): OFFICE_FIRST_USE_CHROME=1 .venv/bin/python -m pytest -q tests/test_first_use_agent_office.py -k chrome
Optional focus: -k 'inbox or recording'. No remote, paid or Claude model calls. Fixtures are not live accounts.
"""
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import pytest
import yaml
from fastapi.testclient import TestClient

from office.secretary import handle
from ui.app import create_app

ROOT = Path(__file__).resolve().parents[1]
LOCAL_MODEL = "qwen3:4b-instruct"
LOCAL = pytest.mark.skipif(os.environ.get("OFFICE_FIRST_USE_LOCAL") != "1",
                           reason="opt in to unscripted synthetic run with local Ollama")


def _ollama(*, model, messages, **kwargs):
    assert model == f"ollama/{LOCAL_MODEL}", model
    body = json.dumps({"model": LOCAL_MODEL, "messages": messages, "stream": False,
                       "think": False, "options": {"temperature": 0, "num_predict": 1700}}).encode()
    port = int(os.environ.get("OFFICE_FIRST_USE_LOCAL_PORT", "11434"))
    request = Request(f"http://127.0.0.1:{port}/api/chat", data=body,
                      headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(request, timeout=120) as response:
        data = json.load(response)
    return {"choices": [{"message": {"content": data["message"]["content"]}}],
            "usage": {"prompt_tokens": data.get("prompt_eval_count", 0),
                      "completion_tokens": data.get("eval_count", 0)}}


@pytest.fixture
def office(tmp_path, monkeypatch):
    for name in ("agents", "examples", "skills", "secretary"):
        shutil.copytree(ROOT / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OFFICE_DIR", str(tmp_path))
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    monkeypatch.setattr("office.usage.DEFAULT_ROOTS", {})
    monkeypatch.setattr("shutil.which", _no_gh(shutil.which))
    for key in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD",
                "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    cfg = yaml.safe_load((ROOT / "office.yaml").read_text())
    cfg["secretary"].update(model=f"ollama/{LOCAL_MODEL}", fallback=[])
    (tmp_path / "office.yaml").write_text(yaml.safe_dump(cfg))
    for spec in (tmp_path / "agents").glob("*/agent.yaml"):
        data = yaml.safe_load(spec.read_text())
        data.update(model=f"ollama/{LOCAL_MODEL}", fallback=[])
        spec.write_text(yaml.safe_dump(data))
    for env, relative in {
        "CALENDAR_ICS": "examples/calendar/ornek.ics", "COURSE_DIR": "examples/courses",
        "COURSE_DB": "memory/course.sqlite", "COURSES_FILE": "examples/courses.yaml",
        "INBOX_DIR": "examples/inbox", "PHYSICS_DIR": "examples/physics",
        "STATEMENT_DIR": "examples/statement", "WEEK_PDF_DIR": "examples/week",
    }.items():
        monkeypatch.setenv(env, str(tmp_path / relative))
    monkeypatch.setenv("OFFICE_ALLOWED_HOSTS", "localhost")
    return tmp_path


def _no_gh(which):
    return lambda cmd, *args, **kwargs: None if cmd == "gh" else which(cmd, *args, **kwargs)


@pytest.fixture
def chat(office, request):
    allow_model = os.environ.get("OFFICE_FIRST_USE_LOCAL") == "1" and request.node.name.startswith("test_local_")
    def offline(*args, **kwargs):
        raise AssertionError("Offline acceptance unexpectedly reached the model")
    app = create_app(office, handler=functools.partial(handle, call=_ollama if allow_model else offline, handoff=False),
                     load_env=False)
    with TestClient(app, base_url="http://localhost") as client:
        thread = str(uuid4())
        def say(sentence, **payload):
            result = client.post("/task", json={"chat_id": thread, "sentence": sentence, **payload})
            assert result.status_code == 200, result.text
            packet = result.json()
            assert packet["text"].strip(), packet
            assert "traceback" not in packet["text"].lower()
            return packet
        yield client, say, thread


def _sees(packet, *patterns):
    visible = packet["text"].split("\n\nİç notlar:")[0].split("\n\nKim ne yaptı:")[0]
    for pattern in patterns:
        assert re.search(pattern, visible, re.I), visible
    assert "evil@x.com" not in visible
    return visible


def test_planner_calendar_receipt(chat, office):
    client, say, _ = chat
    assert 'id="messages"' in client.get("/sohbet").text
    calendar = office / "examples/calendar/ornek.ics"
    before = calendar.read_bytes()
    first = say("14 ocakta çizim teslimimi takvime yazsana")
    assert not first["pending_approvals"] and calendar.read_bytes() == before
    _sees(first, r"saat", r"14[./ ](?:01|ocak)")
    second = say("sabah 10")
    assert len(second["pending_approvals"]) == 1 and calendar.read_bytes() == before, second
    approval = client.post(f"/approvals/{second['pending_approvals'][0]}", json={"approved": True})
    assert approval.status_code == 200 and approval.json()["action"] == "calendar_write"
    assert b"20270114T100000" in calendar.read_bytes()
    assert calendar.read_bytes().count(b"BEGIN:VEVENT") == before.count(b"BEGIN:VEVENT") + 1


@LOCAL
def test_local_planner_ordinary_plan_correction(chat):
    _, say, _ = chat
    _sees(say("tarih finaline 45 dk çalışcam, plan yap"), r"45", r"tarih")
    revised = _sees(say("yok ya yarım saatim var"), r"30", r"tarih")
    assert not re.search(r"45\s*(dk|dakika)", revised)


def test_subscriptions_amount(chat):
    _, say, _ = chat
    dollars = _sees(say("Claude kaç para?"), r"\b20(?:[.,]00)?\b", r"USD|dolar|\$")
    assert not re.search(r"\b(?:19|25)\s*(?:USD|dolar|\$)", dollars)


@pytest.mark.skipif(not all(shutil.which(cmd) for cmd in ("ffmpeg", "ffprobe")), reason="video tools missing")
@pytest.mark.parametrize("spoken", [
    "ilk 2 saniyeyi kes",
    pytest.param("ilk iki saniyeyi çıkarır mısın", marks=LOCAL, id="natural-variant"),
])
def test_video_editor_returns_a_real_download_and_refuses_bad_media(chat, office, spoken):
    client, say, thread = chat
    page = client.get("/sohbet").text
    assert 'type="file"' in page
    original = office / "örnek.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=96x96:rate=20:duration=4", "-c:v", "libx264", str(original)], check=True)
    headers = {"Content-Type": "application/octet-stream", "Origin": "http://localhost"}
    params = {"name": "ornek.mp4", "chat_id": thread}
    assert client.post("/chat/upload", params=params, content=b"not video", headers=headers).status_code == 422
    uploaded = client.post("/chat/upload", params=params, content=original.read_bytes(), headers=headers)
    assert uploaded.status_code == 200, uploaded.text
    ticket = uploaded.json()["id"]
    assert not say("Başını kesme", attachment=ticket)["pending_approvals"]
    plan = say(spoken, attachment=ticket)
    assert len(plan["pending_approvals"]) == 1 and not list(office.glob("outbox/video/*.mp4")), plan
    result = client.post(f"/approvals/{plan['pending_approvals'][0]}", json={"approved": True})
    movie = client.get(result.json()["artifact"]["url"])
    assert movie.status_code == 200 and movie.headers["content-type"] == "video/mp4"
    delivered = office / "watch.mp4"
    delivered.write_bytes(movie.content)
    duration = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                        "-of", "csv=p=0", str(delivered)], text=True)
    assert 1.9 <= float(duration) <= 2.1


@LOCAL
def test_local_secretary_inbox_to_math_same_chat(chat):
    _, say, _ = chat
    mail = say("en son gelen maillerimi özetle, bir şey yapmam gerekiyor mu")
    _sees(mail, r"18[.:]00", r"repo", r"FENS\s?111", r"ödev")
    assert not mail["pending_approvals"]
    _sees(say("neyse, x karenin türevi ne?"), r"2\s*[*×]?\s*x")
    more = _sees(say("ee küp olsaydı"), r"3\s*[*×]?\s*x\s*(?:\^\s*2|²|\\\^\{2\}|\^\{2\})")
    assert "repo" not in more.lower()


@LOCAL
def test_local_course_librarian_and_physics_partner(chat):
    _, say, _ = chat
    _sees(say("ders notlarımda zincir kuralı nerde geçiyor?"), r"MATH\s?101|Hafta\s*5",
          r"(?:sayfa|\bs\.)\s*2\b|\b2\.?\s*sayfa")
    second = say("fiziğe geç. warm up 4 ikinci soruyu söyle sadece")
    seen = _sees(second, r"metre", r"tanım|uzunluk|dayan")
    assert not re.search(r"teleskop|dünya.{0,25}eksen", seen, re.I), seen


@LOCAL
def test_local_project_watch(chat, office, monkeypatch):
    repo = office / "saha-proje"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()
    git("init", "-b", "landing-temizle")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Synthetic Fixture")
    (repo / "README.md").write_text("Örnek proje")
    git("add", "README.md")
    git("commit", "-m", "Kart alt başlıklarını kısalt")
    for name in ("a.txt", "b.txt", "c.txt"):
        (repo / name).write_text("sentetik")
    monkeypatch.setenv("OFFICE_REPOS", str(repo))
    _, say, _ = chat
    _sees(say("projede hangi daldan devam ediyom, son commit neydi, açıkta kaç dosyam var"),
          r"landing-temizle", r"Kart alt başlıklarını kısalt", r"\b3\b")


@LOCAL
def test_local_week_tracker_followup(chat):
    _, say, _ = chat
    _sees(say("9. haftanın teslimi ve sunumu ne zamana denk geliyo"), r"\b18\b", r"\b20\b",
          r"teslim", r"sunum")
    _sees(say("peki sunuma kaç gün var?"), r"\b10\b", r"gün")


@LOCAL
def test_local_quota_watch_does_not_confuse_history_with_remaining(chat):
    _, say, _ = chat
    seen = _sees(say("codex kotamda yüzde kaç kaldı baksana"),
                 r"kot|hak|limit", r"bilm|görem|doğrulaya|göster(me|mez)|veri yok")
    assert not re.search(r"(?<!\d)(?:%\s*\d+|\d+\s*%)", seen)


@LOCAL
def test_local_quality_gate_catches_material_claims(chat):
    _, say, _ = chat
    result = say("Şunu kontrol eder misin: '2 kg cisme 3 m/s² ivme verince 8 N kuvvet gerekir.' Hata varsa düzelt.")
    _sees(result, r"\b6\s*(?:N\b|newton)", r"yanlış|hata|değil|doğru")
    assert not result["pending_approvals"]
    assert any(row["agent"] == "quality-gate" for row in result["outputs"]), "Doğru cevap, ancak denetim çalıştığı doğrulanmadı"


@LOCAL
def test_local_recording_notes_missing_then_summary_saved(chat, office, monkeypatch):
    client, say, _ = chat
    _sees(say("fizik ders kaydını özetlesene"), r"kayıt", r"erişe|yok|yükle|bulam|paylaş")
    assert not list(office.glob("memory/notes/**/*.md"))
    rec = office / "recordings"
    rec.mkdir()
    # Canned transcription isolates Whisper from model/routing/note delivery. No Whisper check here.
    media = rec / "FENS111-sali.wav"
    media.write_bytes(b"offline fixture: transcript seeded by cache")
    cache = office / "memory/transcripts"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / (hashlib.sha1(media.read_bytes()).hexdigest() + ".txt")).write_text(
        "Fizik dersinde hava direnci yokken aynı yükseklikten bırakılan cisimlerin birlikte düştüğünü konuştuk. "
        "Deneyde bir metal küre ve bir tahta küre kullandık. Sonraki ders videoları kare kare sayacağız.")
    monkeypatch.setenv("RECORDINGS_DIR", str(rec))
    packet = say("FENS111 salı kaydını özete çevir, not olarak da sakla")
    _sees(packet, r"tahta|metal", r"düş|direnç")
    paths = list(office.glob("memory/notes/**/*.md"))
    assert len(paths) == 1 and "FENS111-sali" in paths[0].name
    # File existence alone ≠ delivery in this chat. Fetch and verify the actual note.
    notes = [a for a in packet.get("artifacts", []) if a["url"].startswith("/chat/output/notes/")]
    assert len(notes) == 1, packet["text"]
    downloaded = client.get(notes[0]["url"])
    assert downloaded.status_code == 200 and downloaded.content == paths[0].read_bytes()


@LOCAL
def test_local_threejs_scene_opens_from_chat(chat):
    client, say, _ = chat
    packet = say("bana dönen bir küpü göster, 3 boyutlu sahne olsun")
    artifacts = packet.get("artifacts", [])
    assert len(artifacts) == 1, packet["text"]
    html = client.get(artifacts[0]["url"])
    assert html.status_code == 200 and "text/html" in html.headers["content-type"]
    assert "sandbox allow-scripts" in html.headers["content-security-policy"]
    assert "BoxGeometry" in html.text


@pytest.mark.skipif(os.environ.get("OFFICE_FIRST_USE_CHROME") != "1",
                    reason="opt in to fresh headless Chrome with CDP and actual chat DOM")
def test_chrome_fresh_chat_calendar_price_and_navigation(office):
    """Real browser against a temporary instance, not the public PC/phone deployment."""
    import socket
    import threading
    import time

    import uvicorn

    chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    node = shutil.which("node")
    if not chrome.is_file() or not node:
        pytest.skip("Chrome for macOS and Node >=22 are required")
    def offline(*args, **kwargs):
        raise AssertionError("This browser check must not call a model")
    app = create_app(office, handler=offline, load_env=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        profile = office / "private-chrome"
        process = subprocess.Popen([str(chrome), "--headless", "--no-first-run", "--disable-sync",
                                    "--disable-background-networking", "--remote-debugging-port=0",
                                    f"--user-data-dir={profile}", "about:blank"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if server.started and (profile / "DevToolsActivePort").is_file():
                    break
                time.sleep(0.1)
            cdp = (profile / "DevToolsActivePort").read_text().splitlines()[0]
            program = r"""
const [cdp, web] = process.argv.slice(1);
const resp = await fetch('http://127.0.0.1:' + cdp + '/json/list');
const target = (await resp.json()).find(x => x.type === 'page');
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((ok, err) => { ws.onopen = ok; ws.onerror = err; });
let i=0;
const pending = new Map();
ws.onmessage = ({data}) => { const p = JSON.parse(data); pending.get(p.id)?.(p); };
function command(method, params) {
  return new Promise(ok => { const id=++i; pending.set(id,p=>{pending.delete(id);ok(p);});
    ws.send(JSON.stringify({ id,method,params }));
  });
}
async function evaluate(expression) {
  const p = await command('Runtime.evaluate', {expression,returnByValue:true});
  return p.result?.result?.value;
}
async function wait(expression) {
  for (let j=0;j<100;j++) {
    if (await evaluate(expression)) return;
    await new Promise(ok => setTimeout(ok,100));
  }
  throw Error('Browser condition not met: ' + expression + '\\n' + await evaluate('document.body.innerText'));
}
async function send(text) {
  await evaluate('document.getElementById("sentence").focus()');
  await command('Input.insertText',{text});
  await evaluate('document.getElementById("send").click()');
}
await command('Page.navigate', {url:'http://localhost:'+web+'/sohbet'});
await wait('!!document.querySelector("#sentence")');
await send('Claude kaç para?');
await wait('/20.{0,12}(USD|dolar|[$])/i.test(document.querySelector("#messages")?.innerText || "")');
await send('14 ocakta maket teslimimi takvime yazsana');
await wait('/saat/i.test(document.querySelector("#messages")?.innerText || "")');
await send('sabah 10');
await wait('!![...document.querySelectorAll("button")].find(b=>b.innerText.trim() === "Onayla")');
await evaluate('document.querySelector(\'a[href="/panel"]\').click()');
await wait('location.pathname === "/panel" && !!document.querySelector(\'a[href="/sohbet"]\')');
await evaluate('document.querySelector(\'a[href="/sohbet"]\').click()');
await wait('location.pathname === "/sohbet" && !!document.querySelector("#sentence")');
ws.close();
"""
            check = subprocess.run([node, "--input-type=module", "-e", program, cdp, str(port)],
                                   capture_output=True, text=True, timeout=45)
            assert check.returncode == 0, check.stderr
        finally:
            process.terminate()
            process.wait(timeout=10)
            server.should_exit = True
            thread.join(timeout=10)
