import json
import shutil
from pathlib import Path

import pytest

from office.agent_runner import load_tools
from office.config import load_agents
from office.handoff import END_WORDS, HANDOFF_WORDS, wants_end, wants_handoff
from office.secretary import handle, parse_plan
from office.store import Store
from tests.conftest import fake_response
from tests.test_secretary import ENV, make_office, route

ROOT = Path(__file__).resolve().parent.parent
SENTENCE = "/fizik Dünya dönüyor çünkü Güneş doğudan doğuyor"
KONU = "Dünya dönüyor çünkü Güneş doğudan doğuyor"


def turn(mesaj="Bunu neye dayandırıyorsun", hamle="soru", iddia_mi=False, **kw):
    base = {"hamle": hamle, "mesaj": mesaj, "iddia_mi": iddia_mi,
            "degerlendirme": {"durum": "henüz sınanmadı", "gerekce": "daha sınanmadı"},
            "basamak": 1, "acik_itiraz": "", "tarih_notlari": []}
    base.update(kw)
    return base


class Models:
    """Routes by system prompt; physics replies come from a queue of dicts / raw strings."""

    def __init__(self, physics, plan=None):
        self.physics = list(physics)
        self.plan = json.dumps(plan or route(("project-watch", "bak")))
        self.calls = []  # (kind, user)

    def __call__(self, model, messages, **kw):
        system, user = messages[0]["content"], messages[-1]["content"]
        if "birleştiriyorsun" in system:
            return fake_response("Birleşik cevap.")
        if "sekreterisin" in system:
            self.calls.append(("plan", user))
            return fake_response(self.plan)
        if system.startswith("AJAN"):
            self.calls.append(("agent", user))
            return fake_response("repolar tamam")
        self.calls.append(("physics", user))
        nxt = self.physics.pop(0)
        return fake_response(nxt if isinstance(nxt, str) else json.dumps(nxt, ensure_ascii=False))

    def kinds(self):
        return [k for k, _ in self.calls]


@pytest.fixture
def office(tmp_path, monkeypatch):
    monkeypatch.setenv("PHYSICS_DIR", str(ROOT / "examples" / "physics"))
    make_office(tmp_path, agents=("project-watch",))
    shutil.copytree(ROOT / "agents" / "physics-partner", tmp_path / "agents" / "physics-partner",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


@pytest.fixture
def mod():
    return load_tools(load_agents(ROOT / "agents")["physics-partner"])


def run(office, sentence, models):
    return handle(sentence, office_dir=office, call=models, env=ENV)


def sessions(office):
    return Store(office / "memory/office.db")


def test_card_values():
    spec = load_agents(ROOT / "agents")["physics-partner"]
    assert spec.model == "gemini/gemini-3.5-flash"
    assert spec.fallback == ["groq/openai/gpt-oss-120b", "ollama/qwen3:8b"]
    assert spec.handoff_only and spec.skills == ["sokratik-sorgu"] and not spec.sensitive
    assert spec.triggers == ["event: before_event:fizik|fens111:60"]


def test_handoff_words():
    assert "nasıl biliyoruz" in HANDOFF_WORDS and "yeter" in END_WORDS
    assert wants_handoff("/fizik selam") and not wants_handoff("Bunu neye dayanarak söylüyorlar")
    assert not wants_handoff("Remzi'yi ara")
    assert wants_end("bitir") and wants_end("Yeter.") and wants_end("bitir şunu")
    assert not wants_end("bitirdim sanırım") and not wants_end("")


def test_handoff_opens_session_and_passes_sentence_verbatim(office):
    models = Models([turn("Bunu neye dayandırıyorsun?")])
    reply = run(office, SENTENCE, models)
    assert reply.text == "Bunu neye dayandırıyorsun?"
    kind, user = models.calls[0]
    assert kind == "physics" and KONU in user and "/fizik" not in user
    assert models.kinds() == ["physics"]  # the secretary never planned or merged
    active = sessions(office).active_session()
    assert active["agent"] == "physics-partner" and active["state"]["konu"] == KONU


def test_iddia_only_from_user(mod, store):
    reply = turn("Başka bir iddia: Dünya düzdür", iddia_mi=True)
    models = Models([reply])
    sentence = "Bence Dünya dönüyor"
    msg, state, hamle = mod.take_turn(sentence, mod.new_state(sentence), store=store, task_id="t",
                                      call=models, env=ENV, chain=["groq/x"])
    assert state["iddia"][-1]["metin"] == sentence
    assert all("düzdür" not in i["metin"] for i in state["iddia"])


def test_two_questions_rejected_then_retry(mod, store):
    models = Models([turn("Neden? Nasıl?"), turn("Hangisini gözlüyorsun?")])
    msg, state, hamle = mod.take_turn("x", mod.new_state("x"), store=store, task_id="t",
                                      call=models, env=ENV, chain=["groq/x"])
    assert models.kinds() == ["physics", "physics"]
    assert msg == "Hangisini gözlüyorsun?"


def test_broken_turn_returns_fixed_question(mod, store):
    models = Models(["bu json değil", "{bozuk"])
    state0 = mod.new_state("Dünya dönüyor")
    msg, state, hamle = mod.take_turn("Dünya dönüyor", state0, store=store, task_id="t",
                                      call=models, env=ENV, chain=["groq/x"])
    assert msg == mod.FIXED_QUESTION == "Bu fikrini neye dayanarak söylüyorsun?"
    assert hamle == "soru" and state["iddia"] == [] and len(models.calls) == 2


def test_documented_note_needs_verbatim_passage(mod):
    sources = {"warmup s.1": "Yıldız kayması ilk kez 1838'de ölçüldü."}
    note = {"etiket": "belgelenmiş", "bilgi": "b", "kaynak": "warmup s.1",
            "pasaj": "1838'de ölçüldü", "destekler": "tarihi", "desteklemez": "nedeni"}
    assert mod.check_turn(turn(tarih_notlari=[note]), sources) == []
    bad = {**note, "pasaj": "1840'ta ölçüldü"}
    assert mod.check_turn(turn(tarih_notlari=[bad]), sources)
    assert mod.check_turn(turn(tarih_notlari=[{**note, "pasaj": ""}]), sources)
    assert mod.check_turn(turn(tarih_notlari=[{**note, "desteklemez": ""}]), sources)
    assert mod.check_turn(turn(tarih_notlari=[{**bad, "etiket": "makul varsayım"}]), sources) == []
    assert mod.check_turn(turn(hamle="uydur"), sources)
    assert mod.check_turn(turn(degerlendirme={"durum": "kesin doğru", "gerekce": "x"}), sources)


def test_documented_note_rejected_in_a_turn(mod, store):
    bad = {"etiket": "belgelenmiş", "bilgi": "b", "kaynak": "k", "pasaj": "uydurma pasaj",
           "destekler": "a", "desteklemez": "b"}
    models = Models([turn(tarih_notlari=[bad]), turn(tarih_notlari=[bad])])
    msg, state, hamle = mod.take_turn("x", mod.new_state("x"), store=store, task_id="t",
                                      call=models, env=ENV, chain=["groq/x"])
    assert msg == mod.FIXED_QUESTION and state["tarih_notlari"] == []


def test_off_topic_suspends_and_routes(office):
    run(office, SENTENCE, Models([turn("Neye dayanıyorsun?")]))
    models = Models([turn("", hamle="konu_disi")])
    reply = run(office, "repolarımın durumu ne?", models)
    store = sessions(office)
    assert store.active_session() is None
    assert store.suspended_session("physics-partner") is not None
    assert [o.agent for o in reply.outputs][0] == "project-watch"
    assert models.kinds()[:2] == ["physics", "plan"]


def test_resume_suspended_session(office):
    run(office, SENTENCE, Models([turn("Neye dayanıyorsun?")]))
    run(office, "repolarımın durumu ne?", Models([turn("", hamle="konu_disi")]))
    store = sessions(office)
    sid = store.suspended_session("physics-partner")["id"]
    reply = run(office, "/fizik devam", Models([turn("Kaldığımız yerden: neyi gözlüyorsun?")]))
    active = store.active_session()
    assert active["id"] == sid and active["status"] == "active"
    assert reply.text == "Kaldığımız yerden: neyi gözlüyorsun?"


def test_end_returns_closing_card(office):
    claim = "Dünya dönüyor çünkü gün doğuyor"
    run(office, "/fizik " + claim,
        Models([turn("Neyle ayırırdın?", iddia_mi=True, acik_itiraz="Gözlem iki açıklamayla da uyumlu")]))
    models = Models([])
    reply = run(office, "bitir", models)
    assert "Kendi cümlenle iddian: " + claim in reply.text
    assert "En güçlü itiraz: Gözlem iki açıklamayla da uyumlu" in reply.text
    assert "Hocana götüreceğin soru: bunu sen yaz." in reply.text
    assert models.calls == []  # closing needs no model
    store = sessions(office)
    assert store.active_session() is None and store.suspended_session("physics-partner") is None


def test_closing_card_without_claim(mod):
    card = mod.closing_card(mod.new_state("x"))
    assert "(henüz yazmadın)" in card and card.startswith("Kendi cümlenle iddian:")


def test_fetch_only_when_url(mod, store, monkeypatch):
    seen = []
    monkeypatch.setattr(mod, "call_tool", lambda server, tool, args: seen.append((server, tool, args)) or "sayfa")
    models = Models([turn(), turn()])
    kw = dict(store=store, task_id="t", call=models, env=ENV, chain=["groq/x"])
    mod.take_turn("nasıl biliyoruz", mod.new_state("a"), **kw)
    assert seen == []
    mod.take_turn("bak https://example.org/a nasıl biliyoruz", mod.new_state("a"), **kw)
    assert seen == [("fetch", "fetch", {"url": "https://example.org/a"})]


def test_gather_picks_newest_warmup(mod, tmp_path, monkeypatch):
    (tmp_path / "FENS111_WarmUp_3.txt").write_text("eski")
    (tmp_path / "FENS111_WarmUp_4.txt").write_text("yeni kağıt")
    monkeypatch.setenv("PHYSICS_DIR", str(tmp_path))
    src = mod.gather("hazırlan", {})
    assert src["warmup"] == "yeni kağıt"
    assert "nasıl biliyoruz" in src["gorev"]


def test_physics_not_routable(office):
    agents = load_agents(office / "agents")
    assert agents["physics-partner"].handoff_only
    plan = parse_plan(json.dumps(route(("physics-partner", "sorgula"))), agents)
    assert plan.kind == "ask"
    plan = parse_plan(json.dumps(route(("physics-partner", "sorgula"), ("project-watch", "bak"))), agents)
    assert plan.steps == [("project-watch", "bak")]
    from office.secretary import render_prompt
    assert "physics-partner" not in render_prompt(agents, "{agents}")


# --- fix round 1 ---

def proactive(mod, store, tmp_path, model_text):
    from office.agent_runner import run_agent
    spec = load_agents(ROOT / "agents")["physics-partner"]
    calls = []

    def call(model, messages, **kw):
        calls.append(messages)
        return fake_response(model_text)

    out = run_agent(spec, "hazırlan", {"trigger": "before_event"}, store=store, task_id="t",
                    call=call, env=ENV)
    return out, calls


@pytest.mark.parametrize("raw,expected", [
    (json.dumps(turn("Bunu nasıl biliyoruz?")), "Bunu nasıl biliyoruz?"),
    ("Dünya döndüğünü nasıl biliyoruz?", "Dünya döndüğünü nasıl biliyoruz?"),
])
def test_proactive_output_is_one_plain_question(mod, store, tmp_path, raw, expected):
    out, _ = proactive(mod, store, tmp_path, raw)
    assert out.text == expected


@pytest.mark.parametrize("raw", [
    json.dumps(turn("Neden? Nasıl?")),
    "Neden? Nasıl biliyoruz?",
    "{bozuk json ?",
    json.dumps(turn("x", hamle="uydur")),
    "",
])
def test_proactive_bad_output_falls_back_to_fixed_question(mod, store, tmp_path, raw):
    out, _ = proactive(mod, store, tmp_path, raw)
    if raw == "":
        # tur 7: ENV'de gemini anahtarı yok (atlandı), kalanlar "": gerçek hata da görünür; soru yine FIXED_QUESTION.
        # Atlamasız "" -> yalnız FIXED_QUESTION: tests/test_after_run_atlanan_model.py
        assert out.text.endswith(mod.FIXED_QUESTION) and "anahtar yok" in out.text
    else:
        assert out.text == mod.FIXED_QUESTION


def test_handoff_no_model_cannot_create_an_unsupported_delete_approval(office):
    def down(model, messages, **kw):
        if "sekreterisin" in messages[0]["content"]:
            raise AssertionError("plan must not run")
        raise RuntimeError("down")

    reply = handle("/fizik dosyayı sil, nasıl biliyoruz", office_dir=office, call=down, env=ENV)
    from office.models import NO_MODEL_USER_TEXT
    assert reply.text.startswith(NO_MODEL_USER_TEXT) and "Hiçbir modele ulaşamadım" not in reply.text
    assert not reply.pending_approvals and "Onayını bekliyor" not in reply.text
    assert not Store(office / "memory" / "office.db").approvals()


def test_non_user_callers_skip_handoff(office):
    """Scheduler / MCP calls (handoff=False) never enter or suspend the user's physics session."""
    models = Models([turn("Bunu nasıl biliyoruz?")])
    handle(SENTENCE, office_dir=office, call=models, env=ENV)  # The user opens a session
    store = Store(office / "memory" / "office.db")
    assert store.active_session() is not None

    models.calls.clear()
    reply = handle("Bu hafta ne var?", office_dir=office, call=models, env=ENV, handoff=False)
    assert "physics" not in models.kinds()
    assert store.active_session() is not None  # not suspended
    assert reply.text


def test_only_the_command_opens_the_partner():
    assert wants_handoff("/fizik çalışalım") and wants_handoff("/fizik warm-up")
    assert not wants_handoff("Fizik çalışalım")
    assert not wants_handoff("FENS111 warm-up sorusunu benimle tartış")
    assert not wants_handoff("Remzi'ye mail at")


def test_command_sentence_reaches_partner(office):
    models = Models([turn("Bu fikre nereden vardın?")])
    reply = run(office, "/fizik sürtünme yoksa cisim durmaz bence", models)
    assert models.kinds() == ["physics"]
    assert reply.text == "Bu fikre nereden vardın?"


def test_fresh_off_topic_physics_sentence_leaves_no_parked_session(office):
    # "/fizik dersim ne zaman" is a calendar question: partner declines, normal path runs,
    # and no half-born session is left to be resumed later with the wrong topic.
    models = Models([turn("", hamle="konu_disi")])
    reply = run(office, "/fizik dersim ne zaman", models)
    store = sessions(office)
    assert store.active_session() is None
    assert store.suspended_session("physics-partner") is None
    assert models.kinds()[:2] == ["physics", "plan"]
    assert [o.agent for o in reply.outputs][0] == "project-watch"


def test_invalid_model_output_still_asks_about_the_users_comparison(mod, store):
    claim = "Bence bir cisme aynı itişi uygularsam ağır olan daha az hızlanır."
    sentence = claim + " Fikrimi hocam gibi tek bir soruyla sorgula, yanıtı söyleme."
    msg, state, move = mod.take_turn(sentence, mod.new_state(sentence), store=store,
        task_id="grounded-fallback", call=Models(["bozuk", "bozuk"]), env=ENV,
        chain=["groq/x"])
    assert move == "soru" and msg.count("?") == 1
    assert "ağır olan daha az hızlanır" in msg and "hangi gözlem" in msg
    assert "Fikrimi hocam gibi" not in msg
    assert state["iddia"][-1]["metin"] == claim


def test_explicit_scene_leaves_physics_without_asking_physics_model(office):
    scene = office / "agents" / "threejs-explainer"
    shutil.copytree(office / "agents" / "project-watch", scene)
    models = Models([turn("Neye dayanıyorsun?"), turn("Ay'da ne görüyorsun?")])
    run(office, "/fizik Ay niye karanlık?", models)
    reply = handle("bana dönen bir küpü göster, 3 boyutlu sahne olsun", office_dir=office,
                   call=models, env=ENV, from_user=True)
    assert [out.agent for out in reply.outputs] == ["threejs-explainer"]
    assert models.kinds().count("physics") == 1
    assert sessions(office).suspended_session("physics-partner") is not None


def test_natural_explicit_physics_partner_prefix_only():
    from office.handoff import command_rest
    assert command_rest("Fizik düşünme partneri: bu gözlemi sorgula") == "bu gözlemi sorgula"
    assert command_rest("fizik partneri, fikrimi sorgula") == "fikrimi sorgula"
    assert command_rest("fizik partneri nedir?") is None


def test_question_mislabeled_as_claim_does_not_replace_user_statement(mod):
    first = "Top surtunme olmasa da bir sure sonra durur bence."
    state = mod.apply_turn(mod.new_state("hareket"), turn(iddia_mi=True), first)
    state = mod.apply_turn(state, turn(iddia_mi=True),
                           "peki aralrı eşit 3 çizgiyle neyi kıyaslaym? tek soru sor")
    assert f"Kendi cümlenle iddian: {first}" in mod.closing_card(state)
    assert len(state["iddia"]) == 1


def test_punctuation_free_physics_opens_partner_and_rejects_a_solution(office):
    topic = "ay tutulmasinda golgenin kenari neden hep kavisli olsun tek soru sor cevabi verme"
    models = Models([turn("Kenar yuvarlaktır. Bunu hangi gözlemle sınarsın?"),
                     turn("Gölgeyi farklı açılardan karşılaştırırsan neye bakarsın?"),
                     turn("Çünkü Dünya küredir.", hamle="kavram"),
                     turn("Bunu başka hangi gölgeyle karşılaştırırsın?")])
    reply = run(office, "fizik partneri " + topic, models)
    assert reply.text == "Gölgeyi farklı açılardan karşılaştırırsan neye bakarsın?"
    assert sessions(office).active_session()["state"]["konu"] == topic
    follow = run(office, "peki bakis yonumu degistirsem", models)
    assert follow.text == "Bunu başka hangi gölgeyle karşılaştırırsın?"
    assert models.kinds() == ["physics"] * 4


def test_natural_question_only_does_not_match_general_meta_mentions():
    from office.handoff import command_rest
    assert command_rest("fizik dusunme partneri ipucu verme tek bi soru sor") == "ipucu verme tek bi soru sor"
    assert command_rest("fizik partneri nasıl çalışıyor") is None
    assert command_rest("geçen fizik partneri vardı") is None
