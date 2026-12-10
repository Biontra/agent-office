"""Sohbet ekranından takvim isteği: tanı -> onay -> yerel takvime yaz -> net sonuç."""
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from ui.app import create_app

HTML = Path(__file__).resolve().parents[1] / "ui" / "dot-chat.html"


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "office.yaml").write_text("{}\n")
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.setenv("CALENDAR_ICS", str(tmp_path / "yerel.ics"))
    (tmp_path / "yerel.ics").write_bytes(b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n")
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))

    def no_model(*a, **k):
        raise AssertionError("takvim isteği modele gitmemeli")

    with TestClient(create_app(tmp_path, handler=no_model, load_env=False), base_url="http://localhost") as c:
        c.ics = tmp_path / "yerel.ics"
        yield c


@pytest.mark.parametrize("chat_id", ["uuid", None])
def test_saatli_cumle_dogrudan_onay_ister_ve_onayla_eklenir(client, chat_id):
    body = {"sentence": "yarın 15:00'e fizik quizi ekle"}
    if chat_id:
        body["chat_id"] = str(uuid4())
    r = client.post("/task", json=body).json()
    assert len(r["pending_approvals"]) == 1, r["text"]
    assert "onay" in r["text"].lower()
    approval = client.get("/approvals").json()[0]
    assert approval["payload"] == {"summary": "fizik quizi", "start": "2026-12-11T15:00:00",
                                   "end": "2026-12-11T16:00:00"}
    assert b"VEVENT" not in client.ics.read_bytes()  # onaydan önce yazılmaz
    done = client.post(f"/approvals/{approval['id']}", json={"approved": True}).json()
    assert done["result"].startswith("takvime eklendi:")
    assert b"SUMMARY:fizik quizi" in client.ics.read_bytes()
    assert b"DTSTART:20261211T150000" in client.ics.read_bytes()


def test_saatsiz_cumle_chat_id_olmadan_da_saati_sorar(client):
    r = client.post("/task", json={"sentence": "29 aralığa tarih finali kaydet"}).json()
    assert "29.12.2026" in r["text"] and "saat" in r["text"].lower()
    assert r["pending_approvals"] == []


def test_saatsiz_cumle_saat_cevabiyla_onaya_gider(client):
    k = str(uuid4())
    r = client.post("/task", json={"sentence": "29 aralığa tarih finali kaydet", "chat_id": k}).json()
    assert "saat" in r["text"].lower()
    r = client.post("/task", json={"sentence": "10:00", "chat_id": k}).json()
    assert len(r["pending_approvals"]) == 1
    approval = client.get("/approvals").json()[0]
    done = client.post(f"/approvals/{approval['id']}", json={"approved": True}).json()
    assert done["result"] == "takvime eklendi: tarih finali 2026-12-29T10:00:00"


def _calendar_receipt():
    src = HTML.read_text(encoding="utf-8")
    m = re.search(r"function calendarReceipt\(.*?\n}\n", src, re.S)
    assert m, "dot-chat.html içinde calendarReceipt yok"
    return m.group(0)


@pytest.mark.skipif(not shutil.which("node"), reason="node yok")
@pytest.mark.parametrize("decision, beklenen", [
    ({"status": "approved", "action": "calendar_write", "result": "takvime eklendi: fizik quizi 2026-12-11T15:00:00",
      "payload": {"summary": "fizik quizi", "start": "2026-12-11T15:00:00"}},
     "Eklendi: fizik quizi - 11.12.2026 15:00 (yerel takvim)."),
    ({"status": "approved", "action": "calendar_write", "result": "uygulanmadı: takvim yazılamadı",
      "payload": {"summary": "fizik quizi", "start": "2026-12-11T15:00:00"}},
     "Eklenemedi: takvim dosyasına yazılamadı."),
    ({"status": "approved", "action": "calendar_write", "result": "uygulanmadı: eksik bilgi",
      "payload": {"istek": "takvime quiz ekle"}},
     "Eklenemedi: tarih, saat ya da başlık eksik. Örnek: yarın 15:00'e fizik quizi ekle."),
    ({"status": "rejected", "action": "calendar_write", "payload": {"summary": "x"}},
     "Reddedildi, takvime eklemedim."),
    ({"status": "approved", "action": "send", "result": "taslak"}, None),
])
def test_sohbet_onay_sonucu_net_cumle(decision, beklenen):
    js = _calendar_receipt() + f"\nconsole.log(JSON.stringify(calendarReceipt({json.dumps(decision)})));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == beklenen


def _node(fn_names, call):
    src = HTML.read_text(encoding="utf-8")
    parts = []
    for name in fn_names:
        m = re.search(r"function " + name + r"\(.*?\n}\n", src, re.S)
        assert m, f"dot-chat.html içinde {name} yok"
        parts.append(m.group(0))
    out = subprocess.run(["node", "-e", "".join(parts) + f"\nconsole.log(JSON.stringify({call}));"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _receipt(approval, decision_or_error):
    """Çağrı yerindeki gibi: başarılı yanıtta karar + payload, 409'da hata metni (detail) + action."""
    d = {**decision_or_error, "action": approval["action"], "payload": approval["payload"]} \
        if "detail" in decision_or_error else {**decision_or_error, "payload": approval["payload"]}
    return _node(["calendarReceipt"], f"calendarReceipt({json.dumps(d, ensure_ascii=False)})")


def _yeni_onay(client, sentence="yarın 15:00'e fizik quizi ekle"):
    r = client.post("/task", json={"sentence": sentence, "chat_id": str(uuid4())}).json()
    aid = r["pending_approvals"][0]
    return next(a for a in client.get("/approvals").json() if a["id"] == aid)


@pytest.mark.skipif(not shutil.which("node"), reason="node yok")
def test_makbuz_gercek_yanit_bicimleriyle(client, monkeypatch):
    from office.store import Store
    # 1) başarı
    a = _yeni_onay(client)
    done = client.post(f"/approvals/{a['id']}", json={"approved": True}).json()
    assert _receipt(a, done) == "Eklendi: fizik quizi - 11.12.2026 15:00 (yerel takvim)."
    # 2) yazma hatası: takvim dosyası yazılamaz
    def bozuk(*a, **k):
        raise OSError("disk dolu")
    monkeypatch.setattr("office.executors.add_event", bozuk)
    a = _yeni_onay(client, "yarın 16:00'da kimya dersi ekle")
    done = client.post(f"/approvals/{a['id']}", json={"approved": True}).json()
    assert done["result"] == "uygulanmadı: takvim yazılamadı"
    assert _receipt(a, done) == "Eklenemedi: takvim dosyasına yazılamadı."
    # 3) red
    a = _yeni_onay(client, "yarın 17:00'de biyoloji dersi ekle")
    done = client.post(f"/approvals/{a['id']}", json={"approved": False}).json()
    assert _receipt(a, done) == "Reddedildi, takvime eklemedim."
    # 4) süresi dolmuş / iptal edilmiş onay: sunucu 409 ve detail döner
    a = _yeni_onay(client, "yarın 18:00'de tarih dersi ekle")
    Store(client.ics.parent / "memory" / "office.db").set_approval_status(a["id"], "cancelled")
    r = client.post(f"/approvals/{a['id']}", json={"approved": True})
    assert r.status_code == 409
    text = _receipt(a, r.json())
    assert text == "Onay süresi doldu, takvime eklemedim."
    # aynı onaya ikinci kez basmak
    a = _yeni_onay(client, "yarın 19:00'da kimya sınavı ekle")
    client.post(f"/approvals/{a['id']}", json={"approved": False})
    r = client.post(f"/approvals/{a['id']}", json={"approved": True})
    assert _receipt(a, r.json()) == "Bu onay zaten reddedilmişti."


def test_makbuz_cagri_yeri_hata_yolunda_da_calisir():
    src = HTML.read_text(encoding="utf-8")
    catch = re.search(r"\}catch\((\w+)\)\{[^\n]*calendarReceipt", src)
    assert catch, "onay hata yolu (409) calendarReceipt ile kısa metin göstermiyor"


@pytest.mark.skipif(not shutil.which("node"), reason="node yok")
def test_onay_karti_baslik_tarih_saat_gosterir(client):
    a = _yeni_onay(client)
    card = _node(["calendarCard"], f"calendarCard({json.dumps(a, ensure_ascii=False)})")
    assert card == "Takvime eklenecek: fizik quizi - 11.12.2026 15:00-16:00"
    src = HTML.read_text(encoding="utf-8")
    assert re.search(r"calendar_write'\?calendarCard\(a\)", src), "kart calendarCard'ı kullanmıyor"


def test_ayni_etkinlik_ikinci_kez_ayni_onayi_gosterir(client):
    k = str(uuid4())
    r1 = client.post("/task", json={"sentence": "yarın 15:00'e fizik quizi ekle", "chat_id": k}).json()
    r2 = client.post("/task", json={"sentence": "yarın 15:00'e fizik quizi ekle", "chat_id": k}).json()
    assert len(client.get("/approvals").json()) == 1
    assert r2["pending_approvals"] == r1["pending_approvals"]
    assert "zaten onay bekliyor" in r2["text"]
