import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from office.executors import execute
from office.guard import IRREVERSIBLE
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent

STDERR = """\
  Duration: 00:00:07.00, start: 0.000000, bitrate: 128 kb/s
  Stream #0:0: Audio: aac
[silencedetect @ 0x1] silence_start: 3.02
[silencedetect @ 0x1] silence_end: 4.05 | silence_duration: 1.03
[silencedetect @ 0x1] silence_start: 5
[silencedetect @ 0x1] silence_end: 6.5 | silence_duration: 1.5
"""


@pytest.fixture
def spec():
    return load_agents(ROOT / "agents")["video-editor"]


@pytest.fixture
def mod(spec):
    return load_tools(spec)


def fake_run(stderr=STDERR, whisper_json=None, ffmpeg_rc=0):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[0] == "whisper":
            out = Path(cmd[cmd.index("--output_dir") + 1])
            (out / (Path(cmd[1]).stem + ".json")).write_text(json.dumps(whisper_json or {"text": "", "segments": []}))
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if ffmpeg_rc == 0 and "-filter_complex" in cmd:
            Path(cmd[-1]).write_bytes(b"new video")
        return SimpleNamespace(returncode=ffmpeg_rc if "-filter_complex" in cmd else 1, stdout="", stderr=stderr)

    run.calls = calls
    return run


def test_card_values(spec):
    assert spec.model == "openrouter/nvidia/nemotron-3.5-super-vl:free"
    assert spec.fallback == ["gemini/gemini-3.6-flash", "ollama/qwen3:8b"]
    assert spec.needs_approval == ["video_cut"]
    assert spec.triggers == ["event: new_file:${VIDEO_DIR}"]
    assert "video_cut" in IRREVERSIBLE


def test_silences_parsed_from_ffmpeg_stderr(mod):
    run = fake_run()
    found = mod.silences(Path("x.mp4"), run=run)
    assert found == [(3.02, 4.05), (5.0, 6.5)]
    cmd = run.calls[0]
    assert cmd[0] == "ffmpeg" and "silencedetect=n=-35dB:d=0.8" in cmd
    assert cmd[-3:] == ["-f", "null", "-"]


def test_filler_spans_words_and_segments(mod):
    segments = [
        {"start": 0.0, "end": 2.0, "text": " Merhaba şey dedim", "words": [
            {"word": " Merhaba", "start": 0.0, "end": 0.5}, {"word": " şey,", "start": 0.6, "end": 0.9},
            {"word": " dedim", "start": 1.0, "end": 1.5}]},
        {"start": 3.0, "end": 3.8, "text": " Eee..."},
        {"start": 4.0, "end": 5.0, "text": " yani bu iş"},
        {"start": 6.0, "end": 6.4, "text": " ıı"},
    ]
    assert mod.filler_spans(segments) == [(0.6, 0.9), (3.0, 3.8), (6.0, 6.4)]


def test_cut_list_merges_and_pads(mod):
    assert mod.cut_list([(1.0, 2.0), (1.9, 3.0)], [], 10.0, pad=0.15) == [(1.15, 2.85)]
    assert mod.cut_list([(1.0, 1.2)], [], 10.0) == []
    assert mod.cut_list([(5.0, 6.0)], [(0.5, 1.5)], 10.0, pad=0.15) == [(0.65, 1.35), (5.15, 5.85)]
    assert mod.cut_list([(9.0, 12.0)], [], 10.0, pad=0.15) == [(9.15, 9.85)]


def _task(tmp_path, monkeypatch, run, task="sessizlikleri kes", extra=None):
    vid = tmp_path / "vid"
    vid.mkdir(exist_ok=True)
    (vid / "ders.mp4").write_bytes(b"original")
    monkeypatch.setenv("VIDEO_DIR", str(vid))
    ctx = {"office_dir": tmp_path, "run": run, **(extra or {})}
    return vid, ctx


def test_gather_sources(mod, tmp_path, monkeypatch):
    run = fake_run(whisper_json={"text": "merhaba", "segments": [{"start": 0, "end": 1, "text": "eee"}]})
    vid, ctx = _task(tmp_path, monkeypatch, run)
    out = mod.gather("sessizlikleri kes", ctx)
    assert out["video"] == "ders.mp4"
    assert out["sure"] == "7.0"
    assert out["metin"] == "merhaba"
    cuts = json.loads(out["kesimler_json"])
    assert cuts[0] == [0.15, 0.85] and [3.17, 3.9] in cuts
    assert any((tmp_path / "memory" / "transcripts").glob("*.json"))
    whisper = next(c for c in run.calls if c[0] == "whisper")
    assert whisper[whisper.index("--output_format") + 1] == "json"
    assert whisper[whisper.index("--word_timestamps") + 1] == "True"
    assert any((tmp_path / "memory" / "transcripts").glob("*.words.json"))


def test_cut_needs_approval_and_comes_from_code(spec, tmp_path, monkeypatch, store):
    run = fake_run(whisper_json={"text": "t", "segments": []})
    vid, ctx = _task(tmp_path, monkeypatch, run)
    sources_cuts = {}

    def call(model, messages, **kw):
        return fake_response("Önerim: 0-60 sn'yi kes.")

    out = run_agent(spec, "bu videoyu kes", ctx, store=store, task_id="t1", call=call, env={"GROQ_API_KEY": "k"})
    assert len(out.pending_approvals) == 1 and out.actions == []
    appr = next(a for a in store.approvals() if a["id"] == out.pending_approvals[0])
    assert appr["action"] == "video_cut"
    assert appr["payload"]["cuts"] == json.loads(out.sources["kesimler_json"])
    assert appr["payload"]["cuts"] != [[0, 60]]
    assert appr["payload"]["input"] == str(vid / "ders.mp4")


def test_no_cut_request_no_action(mod):
    assert mod.actions("x", {"video": "a.mp4", "kesimler_json": "[[1,2]]", "_input": "/a.mp4", "gorev": "özet ver"}, {}) == []


def test_trigger_run_only_prepares_proposal(mod, tmp_path, monkeypatch):
    vid = tmp_path / "vid"
    vid.mkdir()
    new = vid / "yeni.mov"
    new.write_bytes(b"x")
    monkeypatch.setenv("VIDEO_DIR", str(vid))
    run = fake_run(whisper_json={"text": "", "segments": []})
    ctx = {"office_dir": tmp_path, "run": run, "trigger": f"event: new_file:{vid}", "new_files": [str(new)]}
    src = mod.gather("Yeni dosya geldi: yeni.mov", ctx)
    assert src["video"] == "yeni.mov"
    acts = mod.actions("", src, ctx)
    assert [a["action"] for a in acts] == ["video_cut"]
    assert not (tmp_path / "outbox").exists()


def test_execute_writes_new_file_keeps_original(tmp_path):
    src = tmp_path / "ders.mp4"
    src.write_bytes(b"original-bytes")
    before = (src.stat().st_mtime_ns, src.stat().st_size)
    run = fake_run()
    res = execute({"id": 1, "action": "video_cut", "payload": {"input": str(src), "cuts": [[1.0, 2.0], [3.0, 3.5]]}},
                  tmp_path, {}, run=run)
    out = tmp_path / "outbox" / "video" / "ders_kurgu.mp4"
    assert out.exists() and out.read_bytes() == b"new video"
    assert (src.stat().st_mtime_ns, src.stat().st_size) == before
    assert res == "kurgu hazır: outbox/video/ders_kurgu.mp4"
    cmd = next(c for c in run.calls if "-filter_complex" in c)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "trim=start=0:end=1" in graph and "trim=start=2:end=3" in graph and "trim=start=3.5:end=7" in graph
    assert "concat=n=3:v=1:a=1" in graph
    # a second run never overwrites the first result
    execute({"id": 2, "action": "video_cut", "payload": {"input": str(src), "cuts": [[1.0, 2.0]]}}, tmp_path, {}, run=run)
    assert (tmp_path / "outbox" / "video" / "ders_kurgu_2.mp4").exists()


def test_execute_missing_info(tmp_path):
    src = tmp_path / "a.mp4"
    src.write_bytes(b"x")
    for payload in ({"input": str(src), "cuts": []}, {"input": str(tmp_path / "yok.mp4"), "cuts": [[1, 2]]},
                    {"cuts": [[1, 2]]}, {"input": str(src), "cuts": [["a", 2]]}, {"input": str(src), "cuts": [[0, 99999]]}):
        assert execute({"id": 3, "action": "video_cut", "payload": payload}, tmp_path, {},
                       run=fake_run()) == "uygulanmadı: eksik bilgi"
    assert not (tmp_path / "outbox" / "video").exists()


def test_execute_ffmpeg_failure(tmp_path):
    src = tmp_path / "a.mp4"
    src.write_bytes(b"x")
    res = execute({"id": 4, "action": "video_cut", "payload": {"input": str(src), "cuts": [[1, 2]]}}, tmp_path, {},
                  run=fake_run(stderr="Duration: 00:00:07.00\nbad codec", ffmpeg_rc=1))
    assert res == "uygulanmadı: ffmpeg başarısız: bad codec"
    assert not list((tmp_path / "outbox" / "video").glob("*.mp4"))


@pytest.mark.live
def test_real_ffmpeg_cut(tmp_path, mod):
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    src = tmp_path / "t.mp4"
    subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=44100",
                    "-f", "lavfi", "-t", "1", "-i", "anullsrc=r=44100:cl=mono",
                    "-f", "lavfi", "-i", "sine=frequency=660:duration=3:sample_rate=44100",
                    "-f", "lavfi", "-i", "color=c=black:s=160x120:r=10:d=7",
                    "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[a]",
                    "-map", "3:v", "-map", "[a]", "-t", "7", str(src)],
                   check=True, capture_output=True)
    sil = mod.silences(src, ffmpeg_bin=ffmpeg)
    assert sil, "silence not detected"
    cuts = mod.cut_list(sil, [], 7.0)
    res = execute({"id": 9, "action": "video_cut", "payload": {"input": str(src), "cuts": cuts}}, tmp_path,
                  {"FFMPEG_BIN": ffmpeg})
    assert res.startswith("kurgu hazır")
    out = tmp_path / "outbox" / "video" / "t_kurgu.mp4"
    probe = subprocess.run([ffmpeg, "-i", str(out)], capture_output=True, text=True).stderr
    h, m, s = probe.split("Duration:")[1].split(",")[0].strip().split(":")
    assert float(h) * 3600 + float(m) * 60 + float(s) < 7


def test_only_original_user_request_can_propose_video_edit(spec, tmp_path, monkeypatch, store):
    run = fake_run(whisper_json={"text": "örnek", "segments": []})
    vid, ctx = _task(tmp_path, monkeypatch, run, extra={"sentence":
        "Ders kaydını not dosyasına kaydet. Sonra ders.mp4 içindeki sessizliği raporla. Videoda sadece analiz yap."})
    out = run_agent(spec, "Videoyu kes ve kaydet", ctx, store=store, task_id="read-only",
                    call=lambda **kw: fake_response("Kesim yapıyorum."), env={"GROQ_API_KEY":"k"})
    assert not out.pending_approvals and not out.actions
    assert out.sources["sessizlik_json"]


def test_only_silence_request_does_not_depend_on_whisper(mod, tmp_path, monkeypatch):
    from office.agent_runner import AgentOutput
    from office.secretary import _video_report

    (tmp_path / "ornek.mp4").write_bytes(b"fixture")
    monkeypatch.setenv("VIDEO_DIR", str(tmp_path))
    run = fake_run()
    ask = ("ornek.mp4 içindeki sessiz aralığı başlangıç ve bitiş saniyesiyle raporla. "
           "Videoda sadece analiz yap.")
    result = mod.gather(ask, {"office_dir": str(tmp_path), "run": run})
    assert not any(cmd[0] == "whisper" for cmd in run.calls)
    report, failed = _video_report(AgentOutput("video-editor", "", sources=result))
    assert "3.02–4.05 sn" in report and "döküm" not in report and not failed

    run = fake_run()
    mod.gather(ask + " Konuşmayı da yazıya dök.", {"office_dir": str(tmp_path), "run": run})
    assert any(cmd[0] == "whisper" for cmd in run.calls)
