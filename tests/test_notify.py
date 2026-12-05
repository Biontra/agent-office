import sys

from office import notify as notify_mod
from office.notify import notify


class Done:
    returncode = 0


def test_notify_passes_text_as_argv(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    calls = []
    body = '"; do shell script "rm -rf ~'
    assert notify("ajan", body, run=lambda cmd, **k: calls.append(cmd) or Done()) is True
    cmd = calls[0]
    assert cmd[0] == "osascript" and cmd[-2:] == ["ajan", body]
    assert all(body not in part for part in cmd[:-2]) and all("rm -rf" not in p for p in cmd[:-2])
    assert "on run argv" in cmd and "end run" in cmd


def test_notify_false_off_macos(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    calls = []
    assert notify("a", "b", run=lambda *a, **k: calls.append(a)) is False
    assert calls == []


def test_notify_false_when_command_fails(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")

    def boom(*a, **k):
        raise OSError("yok")

    assert notify("a", "b", run=boom) is False
    assert notify_mod.notify("a", "b", run=lambda *a, **k: type("R", (), {"returncode": 1})()) is False
