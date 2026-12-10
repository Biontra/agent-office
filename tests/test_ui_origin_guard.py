"""Panel köken koruması: başka siteden (CSRF) ya da DNS rebinding ile gelen
değiştiren istekler 403 alır, handler/onay/ajan hiç çalışmaz."""
import pytest
from fastapi.testclient import TestClient

from office.agent_runner import AgentOutput
from office.secretary import OfficeReply
from office.store import Store
from tests.test_secretary import make_office
import ui.app as ui_app
from ui.app import create_app

LOCAL = "http://127.0.0.1:8765"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    office = make_office(tmp_path, agents=("inbox", "b"))
    store = Store(office / "memory" / "office.db")
    aid = store.add_approval("t", "inbox", "send", {"to": "test@example.test", "subject": "Test", "body": "Örnek"}, "r", "user")
    calls = {"task": [], "agent": []}

    def handler(sentence, **k):
        calls["task"].append(sentence)
        return OfficeReply("abc", "Cevap", [], [])

    def fake_run_agent(spec, *a, **k):
        calls["agent"].append(spec.name)
        return AgentOutput(spec.name, "ok")

    monkeypatch.setattr(ui_app, "run_agent", fake_run_agent)
    monkeypatch.delenv("OFFICE_ALLOWED_HOSTS", raising=False)
    # Üretim varsayılanı: izinli host listesi verilmez, istemci gerçek panel adresine gider.
    client = TestClient(create_app(office_dir=office, handler=handler, load_env=False), base_url=LOCAL)
    return client, store, aid, calls, office


def _requests(aid):
    return [
        ("/task", {"json": {"sentence": "selam"}}),
        (f"/approvals/{aid}", {"json": {"approved": True}}),
        ("/triggers/b/run", {}),
    ]


def _assert_nothing_happened(store, aid, calls, office):
    assert calls == {"task": [], "agent": []}
    assert [a["id"] for a in store.approvals("pending")] == [aid]
    assert not (office / "outbox").exists()


BAD_HEADERS = {
    "kötü Origin": {"origin": "http://evil.example"},
    "kötü Origin aynı port": {"origin": "http://evil.example:8765"},
    "null Origin": {"origin": "null"},
    "DNS rebinding Host": {"host": "evil.example:8765"},
    "rebinding Host + Origin": {"host": "evil.example:8765", "origin": "http://evil.example:8765"},
    "cross-site": {"sec-fetch-site": "cross-site"},
    "kötü Referer": {"referer": "http://evil.example/sayfa"},
    "yerel Origin başka port": {"origin": "http://127.0.0.1:9999"},
}


@pytest.mark.parametrize("name", list(BAD_HEADERS))
@pytest.mark.parametrize("idx", [0, 1, 2])
def test_bad_origin_rejected_and_nothing_runs(setup, name, idx):
    client, store, aid, calls, office = setup
    path, kw = _requests(aid)[idx]
    r = client.post(path, headers=BAD_HEADERS[name], **kw)
    assert r.status_code == 403, (name, path, r.status_code, r.text)
    _assert_nothing_happened(store, aid, calls, office)


def test_delete_preference_with_bad_origin_rejected(setup):
    client, store, *_ = setup
    pid = store.add_preference("kısa yaz")
    r = client.delete(f"/preferences/{pid}", headers={"origin": "http://evil.example"})
    assert r.status_code == 403
    assert [p["id"] for p in store.all_preferences()] == [pid]


@pytest.mark.parametrize("idx", [0, 1])
def test_text_plain_body_rejected(setup, idx):
    client, store, aid, calls, office = setup
    path, kw = _requests(aid)[idx]
    import json
    r = client.post(path, content=json.dumps(kw["json"]),
                    headers={"content-type": "text/plain", "origin": LOCAL})
    assert r.status_code == 403
    _assert_nothing_happened(store, aid, calls, office)


def test_text_plain_without_origin_rejected(setup):
    client, store, aid, calls, office = setup
    r = client.post("/task", content='{"sentence": "selam"}', headers={"content-type": "text/plain"})
    assert r.status_code == 403
    _assert_nothing_happened(store, aid, calls, office)


def test_reject_message_is_turkish(setup):
    client, *_ = setup
    r = client.post("/task", json={"sentence": "x"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403 and "İzin yok" in r.json()["detail"]


@pytest.mark.parametrize("origin", [LOCAL, "http://localhost:8765"])
def test_allowed_origin_works(setup, origin):
    client, store, aid, calls, office = setup
    host = origin.split("//")[1]
    h = {"origin": origin, "host": host, "sec-fetch-site": "same-origin"}
    r = client.post("/task", json={"sentence": "selam"}, headers=h)
    assert r.status_code == 200 and r.json()["text"] == "Cevap"
    r = client.post(f"/approvals/{aid}", json={"approved": False}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    r = client.post("/triggers/b/run", headers=h)
    assert r.status_code == 200
    assert calls == {"task": ["selam"], "agent": ["b"]}


def test_same_origin_referer_without_origin_works(setup):
    client, store, aid, calls, office = setup
    r = client.post("/task", json={"sentence": "selam"}, headers={"referer": LOCAL + "/"})
    assert r.status_code == 200


def test_ipv6_host_works(setup):
    client, *_ = setup
    r = client.post("/task", json={"sentence": "selam"},
                    headers={"host": "[::1]:8765", "origin": "http://[::1]:8765"})
    assert r.status_code == 200


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "127.0.0.1:8765"])
def test_no_origin_local_request_works(setup, host):
    """curl benzeri: Origin/Referer/Sec-Fetch yok, yerel Host."""
    client, store, aid, calls, office = setup
    r = client.post("/task", json={"sentence": "selam"}, headers={"host": host})
    assert r.status_code == 200
    r = client.post("/triggers/b/run", headers={"host": host})
    assert r.status_code == 200


GET_PATHS = ["/", "/approvals", "/trace", "/preferences", "/notifications", "/agents"]


@pytest.mark.parametrize("path", GET_PATHS)
@pytest.mark.parametrize("host", ["evil.example", "evil.example:8765"])
def test_get_with_bad_host_rejected(setup, path, host):
    """DNS rebinding ile okuma: kötü Host'la GET de 403, veri dönmez."""
    client, store, aid, *_ = setup
    r = client.get(path, headers={"host": host})
    assert r.status_code == 403, (path, r.status_code)
    assert "İzin yok" in r.json()["detail"]


@pytest.mark.parametrize("path", GET_PATHS)
def test_get_with_local_host_works(setup, path):
    client, store, aid, *_ = setup
    r = client.get(path)
    assert r.status_code == 200
    if path == "/approvals":
        assert [a["id"] for a in r.json()] == [aid]


def test_get_origin_rules_not_applied(setup):
    """GET'te yalnız Host bakılır; Origin/Sec-Fetch kuralları değiştiren uçlarda kalır."""
    client, *_ = setup
    assert client.get("/", headers={"origin": "http://evil.example"}).status_code == 200
    assert client.get("/approvals", headers={"sec-fetch-site": "cross-site"}).status_code == 200


def test_default_host_list_excludes_testserver(tmp_path, monkeypatch):
    monkeypatch.delenv("OFFICE_ALLOWED_HOSTS", raising=False)
    office = make_office(tmp_path)
    c = TestClient(create_app(office_dir=office, handler=lambda s, **k: None, load_env=False))
    assert c.post("/task", json={"sentence": "x"}).status_code == 403


def test_extra_hosts_via_param_and_env(tmp_path, monkeypatch):
    office = make_office(tmp_path)
    h = lambda s, **k: OfficeReply("a", "ok", [], [])
    c = TestClient(create_app(office_dir=office, handler=h, load_env=False,
                              allowed_hosts={"127.0.0.1", "localhost", "[::1]", "testserver"}))
    assert c.post("/task", json={"sentence": "x"}).status_code == 200
    monkeypatch.setenv("OFFICE_ALLOWED_HOSTS", "testserver")
    c = TestClient(create_app(office_dir=office, handler=h, load_env=False))
    assert c.post("/task", json={"sentence": "x"}).status_code == 200


def test_index_js_sends_json_content_type():
    html = (ui_app.INDEX).read_text()
    assert '"Content-Type": "application/json"' in html


@pytest.mark.parametrize("host", ["[::1]evil.example", "127.0.0.1:evil.example",
                                  "localhost:80x", "[::1]:", "[::1]:87a5"])
def test_malformed_host_rejected(setup, host):
    """']' sonrası yalnız boş ya da ':rakam'; IPv4/ad için port yalnız rakam."""
    client, *_ = setup
    r = client.get("/approvals", headers={"host": host})
    assert r.status_code == 403, (host, r.status_code)


@pytest.mark.parametrize("host", ["[::1]:8765", "[::1]", "localhost:8765", "LOCALHOST", "127.0.0.1"])
def test_wellformed_local_host_still_works(setup, host):
    client, *_ = setup
    assert client.get("/approvals", headers={"host": host}).status_code == 200


def test_non_numeric_content_length_rejected_without_500(setup):
    client, store, aid, calls, office = setup
    raw = TestClient(client.app, base_url=LOCAL, raise_server_exceptions=False)
    r = raw.post("/task", headers={"host": "127.0.0.1:8765", "content-length": "abc"})
    assert r.status_code in (400, 403), (r.status_code, r.text)
    _assert_nothing_happened(store, aid, calls, office)


def test_trigger_run_text_plain_body_rejected(setup):
    client, store, aid, calls, office = setup
    r = client.post("/triggers/b/run", content="calistir",
                    headers={"content-type": "text/plain", "origin": LOCAL})
    assert r.status_code == 403, (r.status_code, r.text)
    _assert_nothing_happened(store, aid, calls, office)
