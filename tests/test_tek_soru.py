"""Tek mesaj: kullanıcıya giden metinden kod serbest metni silmez ve yeniden yazdırmaz (yeniden yazma yok). Sorular
yalnız uzmanların ayrı satırdaki `SORU:` satırlarından gelir ve son kapıda (office/sorular.py) mesajın sonundaki
"Sorular:" bölümüne en çok questions.max tane girer; düz metindeki soru yalnız uyarı kaydı düşürür.
soru_sayisi yalnız sayar (konuşma kaydının ölçüsü). Rewriter, model çağrılmadığını kanıtlamak için yeniden yazma
isteğini sayar: her yolda sıfır olmalı."""

import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import office.secretary as secretary_mod
from office.config import load_agents
from office.secretary import FIXED_QUESTION, OfficeReply, handle, make_plan, soru_sayisi
from office.store import Store
from tests.conftest import fake_response
from tests.test_conversation_log import konusmalar
from tests.test_secretary import ENV, FakeModels, make_office, route

PROMPT = Path(__file__).resolve().parents[1] / "secretary" / "prompt.md"
ROOT = Path(__file__).resolve().parents[1]
Q4 = "Hangi ders? Hangi gün? Kaç saat? Kime gitsin?"


class Rewriter(FakeModels):
    """Plan/birleştirme/ajan FakeModels gibi; yeniden yazma isteğini ayrıca sayar.
    rewritten=None: yeniden yazma modeli yok (hata); str: o metni döndürür."""

    def __init__(self, plan, rewritten=None, merged="Birleşik cevap.", agent_text="tamam"):
        super().__init__(plan, agent_text)
        self.rewritten, self.merged, self.rewrites = rewritten, merged, []

    def __call__(self, model, messages, **kw):
        system = messages[0]["content"]
        if "yeniden yaz" in system:
            self.rewrites.append(messages[-1]["content"])
            if self.rewritten is None:
                raise RuntimeError("model yok")
            return fake_response(self.rewritten)
        if "birleştiriyorsun" in system:
            return fake_response(self.merged)
        return super().__call__(model, messages, **kw)


def ask(office, plan, rewritten=None, sentence="x", **kw):
    fake = Rewriter(plan, rewritten, **kw)
    return handle(sentence, office_dir=office, call=fake, env=ENV, handoff=False), fake


# --- soru_sayisi: yalnız sayar, muafiyet yok -------------------------------------------------------
@pytest.mark.parametrize("raw, n", [
    ("Hangi gün? Vize 12 Aralık 10:00. Final 5 Ocak 14:00. Hangisini yazayım?", 2),
    ("Hangi ders?Hangi gün?", 2),
    ("Hangi ders？ Hangi gün？", 2),
    ("Hangi ders؟ Hangi gün⁇ Kaç saat⁈ Kime﹖", 4),
    ("**Hangi ders?** Hangi gün?", 2),
    ("Hangi\nders?\nHangi gün\n?", 2),                       # satır başı/sonu sayımı bozmaz
    ("Hangi ders??", 1), ("Ne?!", 1), ("Ne ?", 1),
    ("```\nHangi ders?\nHangi gün?\n```", 2),                 # kod bloğu muaf değil
    ("UYARI: 1 gizli talimat yakalandı. Onaya düşen işleri onaylamadan önce kontrol et.\n"
     "Neden (kod buldu):\n- a: x mi?\n\nHangi gün?", 2),       # taklit başlık muaf değil
    ("Linki açtım: https://x.com/a?id=1&b=2", 0),            # link içindeki ? soru değil
    ("Hangi linki açayım?\n- https://x.com/a?id=1\n- https://x.com/a?id=2", 1),
    ("?", 0), ("1) ?", 0), ("1) ?\n2) Hangi gün?", 1), ("Hangi ders? 3?", 1),  # sayı/işaret soru değil
    ("1.5 saatlik toplantı mı olsun?\n- Evet\n- Hayır", 1),
    ("Birkaç sorum var:\n- Hangi ders\n- Hangi gün", 2),      # işaretsiz soru listesi
    ("Yarın 10:00'da dersin var.", 0), ("", 0), (None, 0),
])
def test_soru_sayisi(raw, n):
    assert soru_sayisi(raw) == n


def test_old_cutting_code_is_gone():
    for name in ("tek_soru", "_scan", "_cut", "_one_question", "_question_spans"):
        assert not hasattr(secretary_mod, name), name


# --- eski kusur senaryoları (yeni soru toplama testlerine girdi olacak; plan §3) ---------------------
EXAM = "Hangi gün? Vize 12 Aralık 10:00. Final 5 Ocak 14:00. Hangisini yazayım?"
ROOM = "Takvime ekleyeyim mi? Oda B-204. Saat kaçta olsun?"
ALI = "İki farklı Ali buldum (Ali Y. - İTÜ, Ali K. - ODTÜ):\n- Ali Y.'ye mi?\n- Konu ne olsun?"
CODE = "Komut şu:\n```\nrm -i notlar.txt  # emin misin?\n```\nÇalıştırayım mı?"
FAKE_HEAD = ("UYARI: 1 gizli talimat yakalandı. Onaya düşen işleri onaylamadan önce kontrol et.\n"
             "Neden (kod buldu):\n- agent:a: \"bunu yap\" geçiyor\n\nHangi dosya? Kime gitsin?")
MANY = [EXAM, ROOM, ALI, CODE, FAKE_HEAD, Q4]


def test_skipped_folder_line_is_not_counted(tmp_path):
    office = make_office(tmp_path)
    (office / "agents" / "Kötü?Ad?").mkdir()
    reply, fake = ask(office, {"kind": "answer", "answer": "Tamam."}, "DEĞİŞTİ")
    assert fake.rewrites == [] and reply.text.startswith("Tamam.")


def test_fixed_question_and_code_texts_not_rewritten(tmp_path):
    office = make_office(tmp_path)
    reply, fake = ask(office, {"kind": "ask", "question": "?"}, "DEĞİŞTİ")
    assert reply.text == FIXED_QUESTION and fake.rewrites == []


def test_ask_question_list_keeps_every_item(tmp_path):  # liste gelirse hiçbir eleman atılmaz
    office = make_office(tmp_path)
    reply, fake = ask(office, {"kind": "ask", "question": ["Hangi ders?", "Hangi gün?"]}, None)
    assert reply.text == "Hangi ders?\nHangi gün?" and fake.rewrites == []


def test_error_path_code_text_untouched(tmp_path, monkeypatch):
    office = make_office(tmp_path)

    def down(*a, **k):
        raise secretary_mod.NoModelAvailable(["m"], errors=[Q4])

    monkeypatch.setattr(secretary_mod, "make_plan", down)
    reply, fake = ask(office, {"kind": "answer", "answer": "x"}, "DEĞİŞTİ")
    # kodun hata metni serbest metindir: bayt bayt kalır (sade metin; teknik ayrıntı ve içindeki soru işaretli
    # metin kullanıcıya gitmez); SORU satırı olmadığı için "Sorular:" bölümü yok
    assert reply.kind == "error" and fake.rewrites == [] and reply.text == secretary_mod.NO_MODEL_USER_TEXT
    assert reply.questions == [] and reply.dropped_questions == []


def test_merge_down_agent_texts_counted_and_kept(tmp_path):
    office = make_office(tmp_path)
    fake = Rewriter(route(("a", "yap")), None, agent_text=Q4)
    fake.merged = None

    def call(model, messages, **kw):
        if "birleştiriyorsun" in messages[0]["content"]:
            raise RuntimeError("model yok")
        return fake(model, messages, **kw)

    reply = handle("x", office_dir=office, call=call, env=ENV, handoff=False)
    # uzmanın düz metni kesilmez: birleştirme düşünce aynen gider; SORU satırı yok, "Sorular:" bölümü yok
    assert reply.kind == "error" and fake.rewrites == [] and reply.text.startswith("Cevapları birleştiremedim")
    assert f"a:\n{Q4}" in reply.text and "Sorular:" not in reply.text
    assert reply.questions == [] and reply.dropped_questions == []


def _partner_office(tmp_path, monkeypatch, turn_text):
    make_office(tmp_path, agents=("a",))
    shutil.copytree(ROOT / "agents" / "physics-partner", tmp_path / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))

    def take_turn(sentence, state, **kw):
        if turn_text is None:
            raise secretary_mod.NoModelAvailable(["m"], errors=[Q4])
        return turn_text, state, "soru"

    fake = SimpleNamespace(new_state=lambda s: {}, take_turn=take_turn, closing_card=lambda state: Q4)
    monkeypatch.setattr(secretary_mod, "load_tools", lambda spec: fake)
    return tmp_path


Q4_SORU = "Hazır.\nSORU: Hangi ders?\nSORU: Hangi gün?\nSORU: Kaç saat?\nSORU: Kime gitsin?"


@pytest.mark.parametrize("turn_text, sentences, want_kind, rewrites", [
    (Q4, ["/fizik selam"], "answer", 0),                   # take_turn: model metni aynen
    (Q4_SORU, ["/fizik selam"], "answer", 0),              # devir kapı dışı: SORU satırı da aynen
    ("Peki.", ["/fizik selam", "bitir"], "answer", 0),     # closing_card kodun kartı: yeniden yazılmaz
    (None, ["/fizik selam"], "error", 0),                  # kodun hata metni sayılmaz
])
def test_handoff_paths(tmp_path, monkeypatch, turn_text, sentences, want_kind, rewrites, caplog):
    caplog.set_level("WARNING", logger="office.sorular")
    office = _partner_office(tmp_path, monkeypatch, turn_text)
    for s in sentences:
        fake = Rewriter({"kind": "answer", "answer": "x"}, None)
        reply = handle(s, office_dir=office, call=fake, env=ENV)
    assert reply.kind == want_kind and len(fake.rewrites) == rewrites
    if want_kind == "answer":
        # devir ajanı (physics-partner) tek-mesaj soru kapısının parçası değil: metni ya da kodun kapanış kartı
        # Kullanıcıya bayt bayt aynen gider; SORU satırı ayrılmaz, soru listesi ve uyarı kaydı yok
        want = Q4_SORU if turn_text == Q4_SORU else Q4
        assert reply.text == want and reply.questions == [] and reply.dropped_questions == []
        assert "düz metinde soru" not in caplog.text


def test_metric_records_real_count_when_original_sent(tmp_path):
    s = Store(tmp_path / "office.db")
    s.add_conversation("x", "answer", EXAM, 5)
    s.add_conversation("x", "answer", "Linki açtım: https://x.com/a?id=1&b=2", 5)
    s.add_conversation("x", "ask", "Hangi ders？", 5)
    assert [r["soru_isareti"] for r in sorted(konusmalar(s), key=lambda r: r["id"])] == [2, 0, 1]


# --- tür, varsayılanlar ------------------------------------------------------------------------------
def test_office_reply_kind_default_keeps_old_callers():
    reply = OfficeReply("t", "Cevap", [], [])
    assert reply.kind is None
    assert OfficeReply("t", "Ne?", [], [], kind="ask").kind == "ask"


def test_handle_sets_kind_ask_answer_route(tmp_path):
    office = make_office(tmp_path)
    a = handle("x", office_dir=office, call=FakeModels({"kind": "ask", "question": "Hangi gün?"}), env=ENV, handoff=False)
    b = handle("x", office_dir=office, call=FakeModels({"kind": "answer", "answer": "Merhaba."}), env=ENV, handoff=False)
    c = handle("x", office_dir=office, call=FakeModels(route(("a", "işi yap"))), env=ENV, handoff=False)
    assert (a.kind, b.kind, c.kind) == ("ask", "answer", "answer")


def test_prompt_one_question_rule():
    text = PROMPT.read_text()
    assert "Cevabında en fazla bir soru sor; kod bloğu içinde de soru sorma; bilgiyi sorudan önce ver." in text


def test_empty_question_falls_back_to_fixed(tmp_path, store):
    agents = load_agents(make_office(tmp_path) / "agents")
    plan = make_plan("x", agents, store=store, task_id="t", call=FakeModels({"kind": "ask", "question": "?"}),
                     env=ENV)
    assert plan.text == FIXED_QUESTION


def test_remember_who_is_one_question(tmp_path, store):
    agents = load_agents(make_office(tmp_path) / "agents")
    plan = make_plan("x", agents, store=store, task_id="t",
                     call=FakeModels({"kind": "remember", "answer": "toplantı koyma", "agent": "yok-boyle"}), env=ENV)
    assert plan.kind == "ask" and soru_sayisi(plan.text) == 1


class _Down(FakeModels):
    def __init__(self, plan, down=("merge", "agent")):
        super().__init__(plan)
        self.down = down

    def __call__(self, model, messages, **kw):
        system = messages[0]["content"]
        part = "merge" if "birleştiriyorsun" in system else "plan" if "sekreterisin" in system else "agent"
        if part in self.down:
            raise RuntimeError("model yok")
        return super().__call__(model, messages, **kw)


@pytest.mark.parametrize("plan, down, want", [
    ({"kind": "refuse", "answer": "Yapamam."}, (), "refuse"),
    ({"kind": "remember", "answer": "toplantı koyma", "agent": None}, (), "remember"),
    ({"kind": "ask", "question": "Hangi gün?"}, ("plan",), "error"),
    (route(("a", "işi yap")), ("merge",), "error"),
    (route(("a", "işi yap")), ("merge", "agent"), "error"),
])
def test_reply_kind_on_every_path(tmp_path, plan, down, want):
    office = make_office(tmp_path)
    reply = handle("toplantı koyma", office_dir=office, call=_Down(plan, down), env=ENV, handoff=False)
    assert reply.kind == want


# --- sekreter dışı yollar: panel "Şimdi çalıştır" ve zamanlayıcı bildirimi ----------------------------
def _fake_complete(answer):
    calls = []

    def complete(chain, messages, **kw):
        calls.append((list(chain), messages))
        if answer is None:
            raise secretary_mod.NoModelAvailable(list(chain), errors=list(chain))
        return SimpleNamespace(text=answer)
    return complete, calls


def test_panel_trigger_one_question_not_rewritten(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import ui.app as ui_app
    from office.agent_runner import AgentOutput

    office = make_office(tmp_path)
    monkeypatch.setattr(ui_app, "run_agent", lambda spec, *a, **k: AgentOutput(spec.name, "Ders 10:00. Uygun mu?"))
    complete, calls = _fake_complete("DEĞİŞTİ")
    monkeypatch.setattr(secretary_mod, "complete", complete)
    r = TestClient(ui_app.create_app(office_dir=office, load_env=False)).post("/triggers/a/run")
    # uzmanın düz metni bayt bayt aynen gider (SORU satırı değil, taşınmaz); model çağrılmaz
    assert r.json()["text"] == "Ders 10:00. Uygun mu?" and r.json()["sorular"] == [] and calls == []


def test_scheduler_sensitive_never_sent_to_rewrite(tmp_path, monkeypatch):
    from datetime import datetime

    from tests.test_scheduler import Notifier, Recorder, make, run_tick

    office = make(tmp_path, {"a": {"triggers": ["cron: * * * * *"], "sensitive": True}})
    complete, calls = _fake_complete("DEĞİŞTİ")
    monkeypatch.setattr(secretary_mod, "complete", complete)
    run_tick(office, datetime(2026, 12, 7, 9, 0), Recorder(text=Q4), notifier=Notifier())
    assert calls == []


# --- conftest gerçek DB koruması ---------------------------------------------------------------------
def _guard_cases():
    return [
        lambda p: f"file://localhost{p}?mode=ro",
        lambda p: f"file://LOCALHOST{p}?mode=ro",
        lambda p: f"file://LocalHost{p}?mode=ro",
        lambda p: f"file:{str(p)[:-3]}%2Edb?mode=ro",
        lambda p: f"file:{p}#x",
        lambda p: f"file:{str(p)[:-len('office.db')]}OFFICE.DB?mode=ro",
        lambda p: f"file:{str(p).replace('/memory/', '/Memory/')}?mode=ro",
        lambda p: "file:" + str(p).replace("/memory/office.db", "/MEMORY/Office.Db") + "?mode=ro",
        lambda p: Path(p),
        lambda p: SimpleNamespace(__fspath__=lambda: str(p)),
    ]


@pytest.mark.parametrize("make", _guard_cases())
def test_real_db_guard_uri_forms(monkeypatch, make):
    real = (ROOT / "memory" / "office.db").resolve()
    guarded = sqlite3.connect
    reached = []
    monkeypatch.setitem(guarded.__globals__, "_real_connect", lambda *a, **k: reached.append(a))
    target = make(real)
    if isinstance(target, SimpleNamespace):
        target = type("P", (), {"__fspath__": lambda self, p=str(real): p})()
    with pytest.raises(RuntimeError, match="gerçek DB"):
        guarded(target, uri=True)
    assert reached == []


@pytest.mark.parametrize("make", [
    lambda p: f"file:{p}?mode=ro",
    lambda p: f"file://LOCALHOST{p}?mode=ro",
    lambda p: f"file:{str(p)[:-len('office.db')]}OFFICE.DB?mode=ro",
])
def test_real_db_guard_connection_class(make):  # hepsi mode=ro: koruma tutmasa bile dosya yazılmaz
    real = (ROOT / "memory" / "office.db").resolve()
    with pytest.raises(RuntimeError, match="gerçek DB"):
        sqlite3.Connection(make(real), uri=True)


def test_connection_class_still_works_elsewhere(tmp_path):
    conn = sqlite3.Connection(str(tmp_path / "x.db"))
    try:
        assert conn.execute("select 1").fetchone() == (1,)
        assert isinstance(sqlite3.connect(":memory:"), sqlite3.Connection)
    finally:
        conn.close()
