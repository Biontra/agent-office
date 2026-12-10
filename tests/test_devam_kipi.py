"""Devam (continuing) kipi: ilk mesajdan sonraki sohbet mesajları.

(a) bulut zinciri zorla yerele çevrilmemeli,
(b) konusu farklı yeni istek önceki işe bağlanmamalı,
(c) tamamlanmış takvim taslağı onaya gitmeli; eksik taslak onay kuyruğuna girmemeli,
(d) bulut tükenip yerele düşülürse cevapta görünür satır olmalı.
Sahte model, ağ yok.
"""
import json
from datetime import date

import pytest

from office.secretary import LOCAL_FALLBACK_NOTE, handle
from office.store import Store
from tests.conftest import fake_response
from tests.test_secretary import ENV, FakeModels, make_office, route

MAIL_TURN = (("en son gelen maillerimi özetle", "Son 3 mail: fatura, staj, kulüp duyurusu."),)


def _ask(root, sentence, call, context=MAIL_TURN):
    return handle(sentence, office_dir=root, call=call, env=ENV, handoff=False,
                  from_user=True, chat_context=context)


def test_devam_kipinde_sekreter_ve_uzman_bulut_zincirini_kullanir(tmp_path):
    root = make_office(tmp_path, agents=("a",))
    fake = FakeModels(route(("a", "Kısa bir not hazırla.")))
    _ask(root, "Peki bir de kısa not hazırla", fake)
    plan_models = [m for k, m, _ in fake.log if k == "plan"]
    agent_models = [m for k, m, _ in fake.log if k == "a"]
    assert plan_models and plan_models[0] == "groq/plan", fake.log
    assert agent_models and agent_models[0] == "groq/a", fake.log


def test_devam_kipinde_bulut_tukenince_yerel_yedek_kalir(tmp_path):
    root = make_office(tmp_path, agents=("a",))
    seen = []

    def call(model, messages, **kw):
        seen.append(model)
        if model.startswith("groq/"):
            raise RuntimeError("bulut kapalı")
        if "sekreterisin" in messages[0]["content"]:
            return fake_response(json.dumps({"kind": "answer", "answer": "Yerelden cevap."}))
        return fake_response("tamam")

    reply = _ask(root, "Peki bir de kısa not hazırla", call)
    assert seen[0] == "groq/plan" and "ollama/local" in seen, seen
    assert "Yerelden cevap." in reply.text
    assert LOCAL_FALLBACK_NOTE in reply.text, reply.text


def test_bulut_calisirken_yerele_dusme_satiri_yok(tmp_path):
    root = make_office(tmp_path, agents=("a",))
    reply = _ask(root, "Peki bir de kısa not hazırla", FakeModels(route(("a", "Kısa bir not hazırla."))))
    assert LOCAL_FALLBACK_NOTE not in reply.text


def test_farkli_konulu_yeni_istek_onceki_mail_isine_baglanmaz(tmp_path):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    systems = []

    def call(model, messages, **kw):
        system, user = messages[0]["content"], messages[-1]["content"]
        if "sekreterisin" in system:
            systems.append(system)
            # sahte planlayıcı: geçmişte mail işi görünürse oraya bağlar (hatalı model davranışı)
            agent = "inbox" if "maillerimi" in user else "course-librarian"
            return fake_response(json.dumps(route((agent, "İsteği karşıla."))))
        if "birleştiriyorsun" in system:
            return fake_response("Birleşik cevap.")
        return fake_response("tamam")

    reply = _ask(root, "matematikten bana türev ile ilgili limitten türev bulma kısmını getirir misin", call)
    assert [o.agent for o in reply.outputs if o.agent != "quality-gate"] == ["course-librarian"]



def test_akademik_olmayan_yeni_konu_kendi_uzmanina_gider(tmp_path):
    """Anahtar kelimesiz yeni konu: kod geçmişi silmez; planlayıcıya verilen kural sayesinde uyan
    (sahte) model yeni konuyu kendi uzmanına yollar. Kural istemden düşerse model eski mail işine bağlar."""
    root = make_office(tmp_path, agents=("inbox", "planner"))

    def call(model, messages, **kw):
        system, user = messages[0]["content"], messages[-1]["content"]
        if "birleştiriyorsun" in system:
            return fake_response("Birleşik cevap.")
        if "sekreterisin" in system:
            follows_rule = "Konusu farklı" in system and "kendi uzmanına" in system
            agent = "planner" if follows_rule or "maillerimi" not in user else "inbox"
            return fake_response(json.dumps(route((agent, "İsteği karşıla."))))
        return fake_response("tamam")

    reply = _ask(root, "bu haftaki kulüp etkinliklerini listeler misin", call)
    assert [o.agent for o in reply.outputs if o.agent != "quality-gate"] == ["planner"]


@pytest.fixture
def sabit_bugun(monkeypatch):
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))


def test_devam_kipinde_saatli_ekleme_istegi_soruya_donmez_ve_onaya_gider(tmp_path, sabit_bugun):
    root = make_office(tmp_path, agents=("planner",))
    fake = FakeModels({"kind": "answer", "answer": "İsteğini aldım."})
    reply = _ask(root, "yarın saat 15:00 fizik quizi ekle", fake)
    row, = Store(root / "memory/office.db").approvals()
    assert reply.kind != "ask" and reply.pending_approvals == [row["id"]]
    assert row["action"] == "calendar_write"
    assert row["payload"]["start"] == "2026-12-11T15:00:00"


# --- (a) yerele düşme notu yalnız kullanıcıya giden cevabı üreten adım düştüyse ---

def test_bulut_birlestirme_basariliysa_onceki_bulut_hatasi_not_bastirmaz(tmp_path):
    """Plan buluttan yerele düştü ama cevabı üreten birleştirme bulutta başarılı: not yok."""
    root = make_office(tmp_path, agents=("a",))

    def call(model, messages, **kw):
        system = messages[0]["content"]
        if "birleştiriyorsun" in system:
            return fake_response("Buluttan birleşik cevap.")
        if "sekreterisin" in system:
            if model.startswith("groq/"):
                raise RuntimeError("bulut anlık hata")
            return fake_response(json.dumps(route(("a", "Kısa bir not hazırla."))))
        return fake_response("tamam")

    reply = _ask(root, "Peki bir de kısa not hazırla", call)
    assert "Buluttan birleşik cevap." in reply.text, reply.text
    assert LOCAL_FALLBACK_NOTE not in reply.text, reply.text


def test_bulut_atlaninca_yerelden_gelen_cevapta_not_cikar(tmp_path):
    """Bulut anahtarı yok (skipped): cevap yerelden geldi, not görünmeli."""
    root = make_office(tmp_path, agents=("a",))

    def call(model, messages, **kw):
        if "sekreterisin" in messages[0]["content"]:
            return fake_response(json.dumps({"kind": "answer", "answer": "Yerelden cevap."}))
        return fake_response("tamam")

    reply = handle("Peki bir de kısa not hazırla", office_dir=root, call=call, env={}, handoff=False,
                   from_user=True, chat_context=MAIL_TURN)
    assert "Yerelden cevap." in reply.text
    assert LOCAL_FALLBACK_NOTE in reply.text, reply.text


def test_bulut_bos_donunce_yerelden_gelen_birlestirmede_not_cikar(tmp_path):
    """Birleştirmede bulut boş döndü (empty), yerel yazdı: not görünmeli."""
    root = make_office(tmp_path, agents=("a",))

    def call(model, messages, **kw):
        system = messages[0]["content"]
        if "birleştiriyorsun" in system:
            return fake_response("" if model.startswith("groq/") else "Yerel birleşik cevap.")
        if "sekreterisin" in system:
            return fake_response(json.dumps(route(("a", "Kısa bir not hazırla."))))
        return fake_response("tamam")

    reply = _ask(root, "Peki bir de kısa not hazırla", call)
    assert "Yerel birleşik cevap." in reply.text, reply.text
    assert LOCAL_FALLBACK_NOTE in reply.text, reply.text


# --- (b) aynı sohbette konu değişimi: Türkçe harfli akademik kelimeler ---

def _planner_that_sticks_to_mail(systems=None):
    """Hatalı sahte planlayıcı: geçmişte mail işi görünürse oraya bağlar."""
    def call(model, messages, **kw):
        system, user = messages[0]["content"], messages[-1]["content"]
        if "birleştiriyorsun" in system:
            return fake_response("Birleşik cevap.")
        if "sekreterisin" in system:
            if systems is not None:
                systems.append(user)
            agent = "inbox" if "maillerimi" in user else "course-librarian"
            return fake_response(json.dumps(route((agent, "İsteği karşıla."))))
        return fake_response("tamam")
    return call



@pytest.mark.parametrize("sentence", [
    "türev konusunu bana göster",
    "şu türev sorusunu çöz",
    "fizik ödevini göster",
    "ödevdeki türevi açıkla",
])
def test_turkce_harfli_akademik_istek_onceki_mail_isine_baglanmaz(tmp_path, sentence):
    root = make_office(tmp_path, agents=("inbox", "course-librarian"))
    reply = _ask(root, sentence, _planner_that_sticks_to_mail())
    assert [o.agent for o in reply.outputs if o.agent != "quality-gate"] == ["course-librarian"], sentence


def test_ayni_sohbette_konu_akisi_her_adim_dogru_ajana_gider(tmp_path, sabit_bugun):
    """mail özeti -> türev anlat -> üç maddeye indir (devam) -> yarın 15:00 fizik quizi ekle (onay)."""
    root = make_office(tmp_path, agents=("inbox", "course-librarian", "planner"))
    history: list = []
    turev = "Türev, limit ile tanımlanan anlık değişim oranıdır."

    def call(model, messages, **kw):
        system, user = messages[0]["content"], messages[-1]["content"]
        if "birleştiriyorsun" in system:
            return fake_response(turev if "course-librarian" in user else "Birleşik cevap.")
        if "sekreterisin" in system:
            if "quizi" in user:
                return fake_response(json.dumps({"kind": "answer", "answer": "İsteğini aldım."}))
            if "üç maddeye" in user:
                assert turev in user, "devam mesajı önceki türev cevabını görmeli"
                return fake_response(json.dumps({"kind": "answer",
                                                 "answer": "- Türev\n- Limit\n- Anlık değişim"}))
            agent = "inbox" if "maillerimi" in user else "course-librarian"
            return fake_response(json.dumps(route((agent, "İsteği karşıla."))))
        if "AJAN planner" in system:
            return fake_response("Yarın fizik quizi takvime eklenecek.\nACTION: calendar_write")
        return fake_response("tamam")

    def say(sentence):
        reply = handle(sentence, office_dir=root, call=call, env=ENV, handoff=False,
                       from_user=True, chat_context=tuple(history))
        history.append((sentence, reply.text))
        return reply

    def ran(reply):
        return [o.agent for o in reply.outputs if o.agent != "quality-gate"]

    assert ran(say("son maillerimi özetle")) == ["inbox"]
    assert ran(say("matematikten türev konusunu bana anlat")) == ["course-librarian"]
    third = say("bunu üç maddeye indir")
    assert third.kind == "answer" and "Anlık değişim" in third.text and ran(third) == []
    fourth = say("yarın saat 15:00 fizik quizi ekle")
    assert all(name != "inbox" for name in ran(fourth))
    assert fourth.kind != "ask", fourth.text
    actions = [r["action"] for r in Store(root / "memory/office.db").approvals(None) if r["status"] == "pending"]
    assert "calendar_write" in actions, actions
    assert fourth.pending_approvals


# --- (d) model adımı riskli kelime yazmasa da kullanıcının açık ekleme isteği onaya gider ---

def test_devam_kipinde_uzman_tam_taslak_sunarsa_onaya_gider(tmp_path):
    root = make_office(tmp_path, agents=("planner",))
    # A specialist with a verified appointment time can supply a complete draft.
    tools = root / "agents" / "planner" / "tools.py"
    tools.write_text(tools.read_text() + """
def actions(*args):
    return [{'action': 'calendar_write', 'payload': {
        'summary': 'fizik quizi', 'start': '2026-12-11T15:00:00', 'end': '2026-12-11T16:00:00'}}]
""")
    fake = FakeModels(route(("planner", "fizik quizi için takvim")), agent_text="Okul duyurusunda saat 15:00.")
    reply = _ask(root, "yarına fizik quizi ekle", fake)
    row, = Store(root / "memory/office.db").approvals()
    assert row["agent"] == "planner" and row["payload"]["start"] == "2026-12-11T15:00:00"
    assert reply.kind != "ask" and reply.pending_approvals == [row["id"]]


@pytest.mark.parametrize("sentence,step", [
    ("iki gün sonraya matematik quizi ekle", "İki gün sonra matematik quizi ekle."),
    ("29 aralığa tarhi finali ekle", "29 Aralık tarih finali kaydı oluştur."),
    ("yarına fizik quizi ekle", "fizik quizi için takvim"),
])
def test_devam_kipinde_saatsiz_taslak_onaya_gitmez(tmp_path, sentence, step):
    """Bir tarih ve riskli fiil, eksik saatle yazılabilir bir takvim kaydı oluşturmaz."""
    root = make_office(tmp_path, agents=("planner", "inbox"))
    fake = FakeModels(route(("planner", step)), agent_text="Takvime eklenecek.\nACTION: calendar_write")
    reply = _ask(root, sentence, fake)
    assert reply.pending_approvals == []
    assert Store(root / "memory/office.db").approvals(None) == []


def test_onceki_turun_bekleyen_onayi_tamam_ile_onaylanmaz(tmp_path, sabit_bugun):
    """Kontrolcü S3: 'tamam' önceki turun bekleyen onayını onaylamaz, yeni eylem de açmaz."""
    root = make_office(tmp_path, agents=("planner", "inbox"))
    first = FakeModels({"kind": "answer", "answer": "İsteğini aldım."})
    first_request = "yarın saat 15:00 fizik quizi takvime ekle"
    r1 = handle(first_request, office_dir=root, call=first, env=ENV, handoff=False,
                from_user=True)
    assert r1.pending_approvals
    store = Store(root / "memory/office.db")
    before = {r["id"]: r["status"] for r in store.approvals(None)}
    for step in ("Önceki önerilen takvim kaydını uygula, takvime ekle.", "Önceki işi tamamla."):
        fake = FakeModels(route(("planner", step)), agent_text="Takvime eklenecek.\nACTION: calendar_write")
        _ask(root, "tamam", fake, context=((first_request, r1.text[:430]),))
    rows = store.approvals(None)
    assert all(r["status"] != "approved" for r in rows), rows
    assert {r["id"]: r["status"] for r in rows} == before, rows
