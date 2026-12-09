import subprocess
import sys
import threading
from pathlib import Path

from office.heavy import HEAVY_LOCK
from office.models import complete
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
MSG = [{"role": "user", "content": "merhaba"}]


def _other_thread_can_take() -> bool:
    got = []

    def probe():
        ok = HEAVY_LOCK.acquire(blocking=False)
        got.append(ok)
        if ok:
            HEAVY_LOCK.release()

    t = threading.Thread(target=probe)
    t.start()
    t.join()
    return got[0]


def test_lock_is_reentrant_for_the_same_thread(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_DIR", str(tmp_path))
    with HEAVY_LOCK:
        with HEAVY_LOCK:  # Whisper code holding it must not deadlock a nested local call
            assert not _other_thread_can_take()
        assert not _other_thread_can_take()
    assert _other_thread_can_take()


def test_lock_excludes_another_process(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_DIR", str(tmp_path))
    code = ("import sys, time\nfrom office.heavy import HEAVY_LOCK\n"
            "with HEAVY_LOCK:\n    print('held', flush=True)\n    sys.stdin.readline()\n")
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, env={**__import__("os").environ, "OFFICE_DIR": str(tmp_path)})
    try:
        assert proc.stdout.readline().strip() == "held"
        assert HEAVY_LOCK.acquire(blocking=False) is False
    finally:
        proc.stdin.write("\n")
        proc.stdin.flush()
        proc.wait(timeout=10)
    assert HEAVY_LOCK.acquire(blocking=False) is True
    HEAVY_LOCK.release()


def test_local_model_call_runs_under_heavy_lock(store, tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_DIR", str(tmp_path))
    seen = {}

    def call(model, messages, **kw):
        seen[model] = not _other_thread_can_take()
        return fake_response("ok")

    complete(["ollama/qwen3:4b-instruct"], MSG, store=store, task_id="t", agent="x", call=call, env={})
    complete(["groq/a"], MSG, store=store, task_id="t", agent="x", call=call, env={"GROQ_API_KEY": "k"})
    assert seen == {"ollama/qwen3:4b-instruct": True, "groq/a": False}
