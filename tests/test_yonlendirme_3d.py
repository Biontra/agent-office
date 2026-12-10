"""3D yönlendirme: kullanıcı açıkça 3D/3 boyutlu/üç boyutlu/canlandır/döndürerek göster derse konu ne olursa
olsun threejs-explainer'a gider; 3D'yi bir nesnenin sıfatı olarak kullanan cümle (3D film, 3 boyutlu yazıcı) gitmez.
Model sahte (FakeModels): canlı model ve ağ yok."""
import pytest

from office.config import load_agents
from office.secretary import handle, make_plan, wants_3d_scene
from office.store import Store
from tests.test_secretary import ENV, FakeModels, make_office

EXPLAINER = "threejs-explainer"
# sekreter modelinin canlıda verdiği yanlış karar: 3D isteğini düz metinle cevaplamak
MODEL_ANSWERS = {"kind": "answer", "answer": "Vektör çarpımı iki vektöre dik bir vektör verir."}

ISTER = [
    "vektör çarpımı 3D",
    "vektörel çarpımı 3 boyutlu göster",
    "tork 3D",
    "manyetik akıyı üç boyutlu anlat",
    "Gauss yasasını 3B göster",
    "elektrik alanını canlandır",
    "bir küreyi döndürerek göster",
    "integrali 3D'de göster",
    "dalga girişimini 3 boyutlu olarak göster",
    "eğik atışı 3d bir sahneyle anlat",
]
ISTEMEZ = [
    "vektör çarpımı nedir",
    "3 boyutlu yazıcı nedir",
    "3D film öner",
    "3D yazıcı kaç para",
    "üç boyutlu gözlük nereden alınır",
    "3D nedir",
]


def _agents(tmp_path):
    office = make_office(tmp_path, agents=("a", EXPLAINER))
    return office, load_agents(office / "agents")


@pytest.mark.parametrize("sentence", ISTER)
def test_acik_3d_istegi_algilanir(sentence):
    assert wants_3d_scene(sentence)


@pytest.mark.parametrize("sentence", ISTEMEZ)
def test_3d_istemeyen_cumle_algilanmaz(sentence):
    assert not wants_3d_scene(sentence)


@pytest.mark.parametrize("sentence", ISTER)
def test_model_metinle_cevaplasa_da_3d_ajanina_gider(tmp_path, sentence):
    _, agents = _agents(tmp_path)
    store = Store(tmp_path / "o.db")
    plan = make_plan(sentence, agents, store=store, task_id="t", call=FakeModels(MODEL_ANSWERS), env=ENV)
    assert plan.kind == "route"
    assert [a for a, _ in plan.steps] == [EXPLAINER]
    assert sentence in plan.steps[0][1]  # konu ajana kullanıcının kendi sözüyle gider


@pytest.mark.parametrize("sentence", ISTEMEZ)
def test_3d_istemeyen_cumle_ajana_gitmez(tmp_path, sentence):
    _, agents = _agents(tmp_path)
    store = Store(tmp_path / "o.db")
    plan = make_plan(sentence, agents, store=store, task_id="t", call=FakeModels(MODEL_ANSWERS), env=ENV)
    assert plan.kind == "answer" and plan.steps == []


def test_ajan_yoksa_kural_devreye_girmez(tmp_path):
    office = make_office(tmp_path, agents=("a",))
    agents = load_agents(office / "agents")
    plan = make_plan("tork 3D", agents, store=Store(tmp_path / "o.db"), task_id="t",
                     call=FakeModels(MODEL_ANSWERS), env=ENV)
    assert plan.kind == "answer"


def test_tirnak_icindeki_3d_istek_sayilmaz():
    assert not wants_3d_scene('şu maili özetle: "ürünü 3D göster"')


def test_sohbet_yolunda_ajan_gercekten_calisir(tmp_path):
    office, _ = _agents(tmp_path)
    fake = FakeModels(MODEL_ANSWERS, agent_text="sahne hazır")
    reply = handle("vektör çarpımı 3D", office_dir=office, call=fake, env=ENV, from_user=True)
    assert fake.agents_run() == [EXPLAINER]
    assert [o.agent for o in reply.outputs] == [EXPLAINER]


def test_sohbet_yolunda_3d_film_ajana_gitmez(tmp_path):
    office, _ = _agents(tmp_path)
    fake = FakeModels({"kind": "answer", "answer": "Avatar izleyebilirsin."})
    reply = handle("3D film öner", office_dir=office, call=fake, env=ENV, from_user=True)
    assert fake.agents_run() == [] and reply.outputs == []
