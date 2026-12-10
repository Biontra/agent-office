"""after_run görev metnini context["task"] ile görür; sources_override (değerlendirme kipi) olsa da."""
import shutil
from pathlib import Path

from office.agent_runner import run_agent
from office.config import load_agents
from tests.conftest import fake_response

FIXTURES = Path(__file__).parent / "fixtures" / "agents"
TOOLS = ("def after_run(out, sources, context):\n"
         "    out.text = 'GOREV=' + str(context.get('task'))\n")


def _spec(tmp_path):
    d = tmp_path / "agents" / "echo"
    shutil.copytree(FIXTURES / "echo", d)
    (d / "tools.py").write_text(TOOLS)
    return load_agents(tmp_path / "agents")["echo"]


def test_after_run_gorev_metnini_gorur(store, tmp_path):
    ctx = {}
    out = run_agent(_spec(tmp_path), "notu oku", ctx, store=store, task_id="t",
                    call=lambda **k: fake_response("x"))
    assert out.text == "GOREV=notu oku" and "task" not in ctx  # çağıranın context'i değişmez


def test_sources_override_ile_de_gorur(store, tmp_path):
    out = run_agent(_spec(tmp_path), "özetle", {}, store=store, task_id="t",
                    call=lambda **k: fake_response("x"), sources_override={"a": "b"})
    assert out.text == "GOREV=özetle"


def test_hepsi_bos_after_run_yine_bos_metni_gorur(store, tmp_path):
    """Boş cevap yedeğe devredilir; hepsi boşsa after_run eski yoldaki gibi "" ile çalışır (son kapı)."""
    d = tmp_path / "agents" / "echo"
    shutil.copytree(FIXTURES / "echo", d)
    (d / "tools.py").write_text("def after_run(out, sources, context):\n"
                                "    out.text = 'SABIT' if not out.text.strip() else out.text\n")
    spec = load_agents(tmp_path / "agents")["echo"]
    out = run_agent(spec, "x", {}, store=store, task_id="t", call=lambda **k: fake_response("  "))
    assert out.text == "SABIT" and any("Hiçbir modele" in e for e in out.errors)


def test_hepsi_bos_after_run_yoksa_hata_metni(store):
    spec = load_agents(FIXTURES)["echo"]
    out = run_agent(spec, "x", {}, store=store, task_id="t", call=lambda **k: fake_response(""))
    assert out.text.startswith("Hiçbir modele ulaşamadım")


def test_model_hatasinda_after_run_calismaz(store, tmp_path):
    d = tmp_path / "agents" / "echo"
    shutil.copytree(FIXTURES / "echo", d)
    (d / "tools.py").write_text("def after_run(out, sources, context):\n    out.text = 'SABIT'\n")
    spec = load_agents(tmp_path / "agents")["echo"]

    def down(**k):
        raise RuntimeError("down")
    out = run_agent(spec, "x", {}, store=store, task_id="t", call=down)
    assert out.text.startswith("Hiçbir modele ulaşamadım")


def test_hepsi_bos_after_run_metni_doldurmazsa_durust_mesaj(store, tmp_path):
    """after_run'ı boş metni doldurmayan ajan (recording-notes, threejs-explainer...) kullanıcıya "" vermez."""
    d = tmp_path / "agents" / "echo"
    shutil.copytree(FIXTURES / "echo", d)
    (d / "tools.py").write_text("def after_run(out, sources, context):\n    pass\n")
    spec = load_agents(tmp_path / "agents")["echo"]
    out = run_agent(spec, "x", {}, store=store, task_id="t", call=lambda **k: fake_response(""))
    assert out.text == "Hiçbir model cevap vermedi, sonra tekrar dene."
    assert any("Hiçbir modele" in e for e in out.errors)  # ayrıntı errors'ta kalır


# --- madde 5: ilk model anahtar/kota yüzünden atlanıp son model boş dönerse gerçek hata örtülmez -------------
def _skip_then_empty_spec(tmp_path):
    d = tmp_path / "agents" / "echo"
    shutil.copytree(FIXTURES / "echo", d)
    (d / "agent.yaml").write_text("role: Test ajanı.\nmodel: groq/x\nfallback: [ollama/echo]\n"
                                  "tools: []\nneeds_approval: []\nsensitive: false\n")
    (d / "tools.py").write_text("def after_run(out, sources, context):\n    pass\n")
    return load_agents(tmp_path / "agents")["echo"]


def test_anahtar_yok_arti_bos_gercek_hata_gorunur(store, tmp_path):
    out = run_agent(_skip_then_empty_spec(tmp_path), "x", {}, store=store, task_id="t", env={},
                    call=lambda **k: fake_response(""))
    assert "Hiçbir model cevap vermedi" not in out.text
    assert "anahtar yok" in out.text and "groq/x" in out.text and "ollama/echo" in out.text


def test_kota_arti_bos_gercek_hata_gorunur(store, tmp_path):
    ctx = {"quota": {"groq": {"daily_requests": 0}}}
    out = run_agent(_skip_then_empty_spec(tmp_path), "x", ctx, store=store, task_id="t",
                    env={"GROQ_API_KEY": "k"}, call=lambda **k: fake_response(""))
    assert "Hiçbir model cevap vermedi" not in out.text
    assert "kota" in out.text and "groq/x" in out.text


def test_only_empty_nothing_skipped_anahtar_ya_da_kota_varsa_yanlis():
    from office.models import NoModelAvailable, only_empty_nothing_skipped as f
    assert f(NoModelAvailable(["a"], errors=["a"], empty=["a"]))
    assert not f(NoModelAvailable(["k", "a"], no_key=["k"], errors=["a"], empty=["a"]))
    assert not f(NoModelAvailable(["q", "a"], quota=["q"], errors=["a"], empty=["a"]))


def test_scoped_specialist_does_not_answer_sibling_request(store, tmp_path):
    prompts = []
    def provider(**kwargs):
        prompts.append(kwargs["messages"][-1]["content"])
        return fake_response("Özet.")

    run_agent(_spec(tmp_path), "Bu WAV dosyasını özetle",
              {"sentence": "Bu WAV dosyasını özetle, diğer videonun sessizliğini ölç.",
               "append_original_message": False}, store=store, task_id="scoped", call=provider)
    assert "Bu WAV dosyasını özetle" in prompts[0]
    assert "diğer videonun sessizliğini" not in prompts[0]
