"""Minimal stdio MCP client: load server specs, call one tool, return its text."""

import asyncio
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class ServerSpec:
    name: str
    command: list[str]
    env_keys: list[str] = field(default_factory=list)
    optional: bool = False
    enabled: bool = True
    reason: str = ""
    install: str = ""  # one-time install command; shown when the package is missing


class McpUnavailable(Exception):
    def __init__(self, server: str, reason: str):
        super().__init__(f"{server}: {reason}")
        self.server = server
        self.reason = reason


REPO_ROOT = Path(__file__).resolve().parent.parent
PASS_THROUGH = ("CALENDAR_ICS", "COURSE_DIR")
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand(text: str, env) -> tuple[str, str | None]:
    """Expand ${VAR} / ${VAR:-default}; returns (text, first_missing_var)."""
    missing: list[str] = []

    def sub(m):
        value = env.get(m.group(1)) or m.group(2)
        if value is None:
            missing.append(m.group(1))
            return ""
        return value

    return _VAR.sub(sub, text), (missing[0] if missing else None)


def load_servers(path: Path = REPO_ROOT / "mcp" / "servers.yaml", env=os.environ) -> dict[str, ServerSpec]:
    data = yaml.safe_load(Path(path).read_text()) or {}
    servers: dict[str, ServerSpec] = {}
    for name, raw in data.items():
        if isinstance(raw, list):
            raw = {"command": raw}
        enabled, reason = True, ""
        command = []
        for part in raw["command"]:
            text, missing = _expand(str(part), env)
            if missing and enabled:
                enabled, reason = False, f"{missing} yok"
            command.append(text)
        env_keys = list(raw.get("env_keys", []))
        for key in env_keys:
            if enabled and not env.get(key):
                enabled, reason = False, f"{key} yok"
        servers[name] = ServerSpec(
            name=name,
            command=command,
            env_keys=env_keys,
            optional=bool(raw.get("optional", False)),
            enabled=enabled,
            reason=reason,
            install=str(raw.get("install", "")),
        )
    return servers


async def _call(spec: ServerSpec, tool: str, args: dict) -> str:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import get_default_environment, stdio_client
    from mcp.types import TextContent

    # Safe default env plus only the keys this server needs (no other secrets leak).
    child_env = dict(get_default_environment())
    for key in (*spec.env_keys, *PASS_THROUGH):
        if key in os.environ:
            child_env[key] = os.environ[key]
    params = StdioServerParameters(
        command=spec.command[0], args=spec.command[1:], env=child_env, cwd=REPO_ROOT
    )
    initialized = False
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                initialized = True
                result = await session.call_tool(tool, args)
    except Exception as exc:  # ExceptionGroup included; cancellation (timeout) passes through untouched
        if initialized:
            raise _CrashedAfterInit(exc) from exc
        raise
    text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
    if result.isError:
        raise _ToolError(text or "araç hata verdi")
    return text


class _ToolError(RuntimeError):
    """The server initialized and answered, reporting a tool error: its text is the real error, never "not installed"."""


def _leaves(exc: BaseException):
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            yield from _leaves(sub)
    else:
        yield exc


class _CrashedAfterInit(RuntimeError):
    """The server started and answered initialize, then failed: a real error, never "not installed"."""

    def __init__(self, exc: BaseException):
        detail = "; ".join(f"{type(e).__name__}: {e}" for e in _leaves(exc))
        super().__init__(f"sunucu çalışırken hata verdi ya da kapandı ({detail})")


def _not_installed(exc: BaseException) -> bool:
    """Command missing, or the server process died before it answered initialize (what an absent package
    looks like). A failure after initialize is wrapped in _CrashedAfterInit and never lands here as missing."""
    if isinstance(exc, (_CrashedAfterInit, _ToolError)):
        return False
    from anyio import ClosedResourceError, EndOfStream
    return any(isinstance(e, (FileNotFoundError, ClosedResourceError, EndOfStream)) or "Connection closed" in str(e)
               for e in _leaves(exc))


def call_tool(
    server: str,
    tool: str,
    args: dict,
    *,
    servers: dict[str, ServerSpec] | None = None,
    timeout: float = 60,
) -> str:
    if servers is None:
        servers = load_servers()
    spec = servers.get(server)
    if spec is None:
        raise McpUnavailable(server, "tanımlı değil")
    if not spec.enabled:
        raise McpUnavailable(server, spec.reason or "kapalı")
    try:
        return asyncio.run(asyncio.wait_for(_call(spec, tool, args), timeout))
    except McpUnavailable:
        raise
    except asyncio.TimeoutError:
        raise McpUnavailable(server, f"zaman aşımı ({timeout:g} sn)") from None
    except BaseException as exc:  # includes ExceptionGroup from anyio task groups
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        if spec.install and _not_installed(exc):  # external package missing (we never download on our own)
            raise McpUnavailable(
                server, f"kurulu değil ya da açılamadı; kullanıcı onaylarsa tek seferlik kur: {spec.install}") from exc
        if isinstance(exc, _CrashedAfterInit):
            raise McpUnavailable(server, str(exc)) from exc
        raise McpUnavailable(server, f"{type(exc).__name__}: {exc}") from exc
