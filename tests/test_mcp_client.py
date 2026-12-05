import shutil
import sys
from pathlib import Path

import pytest

from office.mcp_client import McpUnavailable, ServerSpec, call_tool, load_servers

EXAMPLE = Path("examples/calendar/kaan.ics")


def test_load_servers_expands_defaults():
    servers = load_servers(Path("mcp/servers.yaml"), env={})
    assert servers["filesystem"].command[-1] == "examples/courses"
    assert servers["filesystem"].enabled
    gh = servers["github"]
    assert gh.optional and not gh.enabled
    assert gh.reason == "GITHUB_PERSONAL_ACCESS_TOKEN yok"
    assert servers["calendar"].command[:3] == ["uv", "run", "python"]


def test_load_servers_uses_env_and_empty_means_default():
    s = load_servers(Path("mcp/servers.yaml"), env={"COURSE_DIR": "/c", "GITHUB_PERSONAL_ACCESS_TOKEN": "t"})
    assert s["filesystem"].command[-1] == "/c"
    assert s["github"].enabled
    s = load_servers(Path("mcp/servers.yaml"), env={"COURSE_DIR": ""})
    assert s["filesystem"].command[-1] == "examples/courses"


def test_call_tool_calendar_roundtrip(tmp_path, monkeypatch):
    ics = tmp_path / "c.ics"
    shutil.copy(EXAMPLE, ics)
    monkeypatch.setenv("CALENDAR_ICS", str(ics))
    servers = {
        "calendar": ServerSpec("calendar", [sys.executable, "-m", "office.calendar_server"], [], False, True, "")
    }
    out = call_tool(
        "calendar", "list_events", {"start": "2026-12-07", "end": "2026-12-21"}, servers=servers, timeout=30
    )
    assert "FENS111" in out


def test_unavailable_server_raises_mcp_unavailable():
    servers = {"x": ServerSpec("x", ["olmayan-komut-xyz"], [], False, True, "")}
    with pytest.raises(McpUnavailable) as ei:
        call_tool("x", "t", {}, servers=servers, timeout=10)
    assert ei.value.reason


def test_disabled_and_unknown_server():
    servers = {"x": ServerSpec("x", ["a"], ["K"], True, False, "K yok")}
    with pytest.raises(McpUnavailable) as ei:
        call_tool("x", "t", {}, servers=servers)
    assert ei.value.reason == "K yok"
    with pytest.raises(McpUnavailable):
        call_tool("nope", "t", {}, servers=servers)


@pytest.mark.live
def test_filesystem_and_fetch_servers_start():
    servers = load_servers(Path("mcp/servers.yaml"))
    for name, tool, args in [("filesystem", "list_allowed_directories", {}), ("fetch", "fetch", {"url": "https://example.com"})]:
        assert call_tool(name, tool, args, servers=servers, timeout=120)


def test_load_servers_default_path_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert "calendar" in load_servers(env={})


def test_external_servers_never_auto_download():
    servers = load_servers(Path("mcp/servers.yaml"), env={})
    fs, fetch = servers["filesystem"].command, servers["fetch"].command
    assert fs[0] == "npx" and "--no-install" in fs and "-y" not in fs and "--yes" not in fs
    assert fetch[0] == "uvx" and "--offline" in fetch
    for name in ("filesystem", "fetch"):
        assert servers[name].install  # one-time install command for Kaan, after approval


def test_missing_package_becomes_turkish_unavailable():
    spec = ServerSpec("fetch", [sys.executable, "-c", "import sys; sys.exit(1)"], [], False, True, "",
                      install="uv tool install mcp-server-fetch")
    with pytest.raises(McpUnavailable) as ei:
        call_tool("fetch", "fetch", {}, servers={"fetch": spec}, timeout=15)
    assert "kurulu değil" in ei.value.reason
    assert "Kaan" in ei.value.reason and "uv tool install mcp-server-fetch" in ei.value.reason
