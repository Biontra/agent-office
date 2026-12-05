# MCP servers

`servers.yaml` lists the servers the office calls through `office/mcp_client.py`.
Python code does not live in this folder (the name would clash with the `mcp` pip package).

- `filesystem`, `fetch`: external packages. The office never downloads them on its own: `servers.yaml` uses
  `npx --no-install` and `uvx --offline`, so a missing package shows as "MCP kapalı" (agents fall back to local files).
  One-time install, only after Kaan approves:

      npm install -g @modelcontextprotocol/server-filesystem
      uv tool install mcp-server-fetch

- `calendar`: the office's own read-only ICS server, `uv run python -m office.calendar_server`.
- `github`: optional, needs `GITHUB_PERSONAL_ACCESS_TOKEN`.

To use the calendar from Claude Desktop / Claude Code (not registered automatically; Kaan approves):

    claude mcp add office-calendar -- uv --directory /path/to/agent-office run python -m office.calendar_server

## The office as an MCP server

`office/mcp_server.py` exposes the office itself (stdio, server name `agent-office`) with two tools:

- `sekretere_gorev_ver(cumle)`: gives a Turkish task sentence to the secretary and returns her reply.
- `bekleyen_onaylar()`: lists pending approvals (`id`, `action`, `agent`, `reason`; the payload is never shown).

There is no approve tool: approvals are only given by Kaan in the panel.
`OFFICE_DIR` selects the office folder (default: the repo root); `.env` is loaded by the entry point.
Not registered automatically; Kaan approves adding it.

Claude Code:

    claude mcp add agent-office -- uv --directory <repo path> run python -m office.mcp_server

Claude Desktop (`claude_desktop_config.json`):

    {
      "mcpServers": {
        "agent-office": {
          "command": "uv",
          "args": ["--directory", "<repo path>", "run", "python", "-m", "office.mcp_server"]
        }
      }
    }

## Connected servers (3 + 1) and who uses them

| Server | Kind | Used by |
| --- | --- | --- |
| `filesystem` | external (`npx --no-install`) | agents that read course material |
| `fetch` | external (`uvx --offline`) | agents that read web pages |
| `calendar` | own, read-only ICS (`office.calendar_server`) | planning agents (week-tracker, secretary) |
| `github` | optional, needs `GITHUB_PERSONAL_ACCESS_TOKEN` | project-watch |
| `agent-office` | own, the office itself (`office.mcp_server`) | outside clients: Claude Code / Claude Desktop |
