import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
COURSES = {"FENS111": "Fizik 1", "MATH101": "Matematik 1"}


@pytest.fixture
def spec():
    return load_agents(ROOT / "agents")["recording-notes"]


@pytest.fixture
def mod(spec):
    return load_tools(spec)


def fake_whisper(text="merhaba dünya", code=0, stderr=""):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if code == 0:
            out = Path(cmd[cmd.index("--output_dir") + 1])
            (out / (Path(cmd[1]).stem + ".txt")).write_text(text)
        return SimpleNamespace(returncode=code, stdout="", stderr=stderr)

    run.calls = calls
    return run


@pytest.fixture
def rec(tmp_path, monkeypatch):
    d = tmp_path / "rec"
    d.mkdir()
    (d / "FENS-111 ders.m4a").write_bytes(f"audio-{tmp_path.name}".encode())
    monkeypatch.setenv("RECORDINGS_DIR", str(d))
    monkeypatch.setenv("COURSES_FILE", str(ROOT / "examples" / "courses.yaml"))
    return d


def test_card_values(spec):
    assert spec.model == "cloudflare/@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert spec.fallback == ["gemini/gemini-3.6-flash", "ollama/qwen3:8b"]
    assert not spec.sensitive
    assert any(t.startswith("event: new_file:") for t in spec.triggers)


def test_transcribe_uses_cache(mod, tmp_path):
    f = tmp_path / "a.m4a"
    f.write_bytes(b"xyz")
    run = fake_whisper("ilk metin")
    cache = tmp_path / "cache"
    assert mod.transcribe(f, cache_dir=cache, run=run) == "ilk metin"
    assert mod.transcribe(f, cache_dir=cache, run=run) == "ilk metin"
    assert len(run.calls) == 1
    cmd = run.calls[0]
    assert cmd[0] == "whisper" and cmd[cmd.index("--model") + 1] == "small"
    assert cmd[cmd.index("--language") + 1] == "Turkish"
    assert cmd[cmd.index("--output_format") + 1] == "txt"


def test_transcribe_failure_raises(mod, tmp_path):
    f = tmp_path / "a.m4a"
    f.write_bytes(b"xyz")
    with pytest.raises(RuntimeError, match="whisper başarısız: boom"):
        mod.transcribe(f, cache_dir=tmp_path / "c", run=fake_whisper(code=1, stderr="x\nboom\n"))


def test_transcribe_failure_reported(mod, rec, tmp_path):
    src = mod.gather("özetle", {"run": fake_whisper(code=1, stderr="boom"), "office_dir": str(tmp_path / "office")})
    assert src["metin"] == "okunamadı: whisper başarısız: boom"
    assert src["kayit"] == "FENS-111 ders.m4a"


def test_match_course_variants(mod):
    assert mod.match_course("FENS111_ders.m4a", COURSES) == "FENS111"
    assert mod.match_course("fens-111 hafta3.mp3", COURSES) == "FENS111"
    assert mod.match_course("Math 101.wav", COURSES) == "MATH101"
    assert mod.match_course("random.m4a", COURSES) is None


def test_long_transcript_cut_and_marked(mod, rec, tmp_path):
    src = mod.gather("özetle", {"run": fake_whisper("a" * 25000), "office_dir": str(tmp_path / "office")})
    assert src["metin"].startswith("a" * 20000)
    assert src["metin"].endswith("[kesildi: 5000 karakter]")
    assert src["ders"] == "FENS111"


def test_gather_task_names_file_and_no_course(mod, rec, tmp_path):
    (rec / "notes.mp3").write_bytes(f"other-{rec}".encode())
    src = mod.gather("notes.mp3 özetle", {"run": fake_whisper("x"), "office_dir": str(tmp_path / "office")})
    assert src["kayit"] == "notes.mp3" and src["ders"] == "ders bulunamadı"


def test_note_saved_under_course(mod, spec, rec, tmp_path, store):
    office = tmp_path / "office"
    (office / "memory").mkdir(parents=True)
    ctx = {"run": fake_whisper("transkript"), "office_dir": str(office)}
    out = run_agent(spec, "özetle", ctx, store=store, task_id="t1",
                    call=lambda **k: fake_response("Özet metni"))
    note = office / "memory" / "notes" / "FENS111" / "FENS-111 ders.md"
    assert note.read_text().strip().endswith("Özet metni")
    assert out.errors == []


def test_save_note_direct(mod, tmp_path):
    p = mod.save_note("Özet", {"kayit": "x.m4a", "ders": "MATH101"}, tmp_path)
    assert p == tmp_path / "memory" / "notes" / "MATH101" / "x.md"


@pytest.mark.live
def test_real_whisper_on_say_file(mod, tmp_path):
    f = tmp_path / "FENS111.aiff"
    subprocess.run(["say", "-v", "Yelda", "Newton'un üçüncü yasası", "-o", str(f)], check=True)
    assert "Newton" in mod.transcribe(f, cache_dir=tmp_path / "c")


def test_transcribe_word_timestamps_separate_cache(mod, tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"wt-cache")
    cache = tmp_path / "c"
    plain = fake_whisper("düz")
    assert mod.transcribe(f, cache_dir=cache, run=plain) == "düz"
    assert "--word_timestamps" not in plain.calls[0]
    assert (cache / f"{__import__('hashlib').sha1(b'wt-cache').hexdigest()}.txt").exists()
    words = fake_whisper("{}")
    # produced file name follows output_format
    def run(cmd, **kw):
        words.calls.append(cmd)
        out = Path(cmd[cmd.index("--output_dir") + 1])
        (out / "a.json").write_text("{}")
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    assert mod.transcribe(f, cache_dir=cache, run=run, output_format="json", word_timestamps=True) == "{}"
    assert words.calls[0][words.calls[0].index("--word_timestamps") + 1] == "True"
    assert len(list(cache.glob("*.words.json"))) == 1


def test_recording_is_hashed_in_chunks_not_read_whole(mod, tmp_path, monkeypatch):
    f = tmp_path / "big.mp4"
    f.write_bytes(b"x" * 5000)

    def boom(self):
        raise AssertionError("whole recording read into memory")

    monkeypatch.setattr(type(f), "read_bytes", boom)
    cache = tmp_path / "cache"
    assert mod.transcribe(f, cache_dir=cache, run=fake_whisper("metin")) == "metin"
    assert (cache / f"{__import__('hashlib').sha1(b'x' * 5000).hexdigest()}.txt").exists()


# --- tur 6 (Gemini iddiası, yeniden üretildi): yalnız başlık ve ders/kayıt adı not değildir ----------------
@pytest.mark.parametrize("text", [
    "## Ana konular\n## Tanımlar ve formüller",
    "Ders: FENS111 - FENS111_hafta4.m4a",
    "# FENS111\nDers: FENS111 - FENS111_hafta4.m4a\n## Ana konular\n-",
    # tur 7 (Gemini iddiası): kalın başlık ve başlıksız ad satırı da not değildir
    "**Ana konular**\n**Tanımlar ve formüller**",
    "FENS111 - FENS111_hafta4.m4a",
    "__Ana konular__\n- **Özet**",
])
def test_has_content_baslik_ve_ad_icerik_sayilmaz(mod, text):
    assert not mod.has_content(text, {"ders": "FENS111", "kayit": "FENS111_hafta4.m4a"})


def test_has_content_gercek_not_icerik_sayilir(mod):
    src = {"ders": "FENS111", "kayit": "FENS111_hafta4.m4a"}
    assert mod.has_content("## Ana konular\n- Newton'un ikinci yasası: F = ma", src)
    assert mod.has_content("Ders: FENS111 - momentum korunumu", src)
    assert mod.has_content("**Ana konular**\n- **Momentum** korunur", src)
    assert mod.has_content("**Momentum korunumu kapalı sistemde geçerlidir.**", src)
    assert mod.has_content("Momentum korunur", src)



def test_latest_course_request_does_not_pick_unrelated_newer_file(mod, tmp_path):
    old = tmp_path / "fizik-hafta1.wav"
    new = tmp_path / "kimya-hafta2.wav"
    old.touch()
    new.touch()
    import os
    os.utime(old, (1, 1))
    os.utime(new, (2, 2))
    assert mod._choose(tmp_path, "En son fizik kaydını özetle") == (old, "")
    assert mod._choose(tmp_path, "En son matematik kaydını özetle")[0] is None
