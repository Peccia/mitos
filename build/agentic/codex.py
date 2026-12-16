"""Codex's standalone agent and MCP configuration formats."""
from __future__ import annotations

import tomlkit


def supports_server(server: dict) -> bool:
    return bool(server.get("command") or
                (server.get("url") and server.get("transport") in (None, "http", "streamable-http")))


def mcp_servers(servers: dict) -> dict:
    entries = {}
    for server in servers.values():
        if not supports_server(server):
            continue
        if server.get("command"):
            entry = {"command": server["command"]}
            for field in ("args", "env"):
                if server.get(field):
                    entry[field] = server[field]
        else:
            entry = {"url": server["url"]}
            if server.get("headers"):
                entry["http_headers"] = server["headers"]
        entries[server["entry"]] = entry
    return entries


def agent_toml(name: str, description: str, instructions: str) -> str:
    # Let the serializer escape strings after personalization, including quotes,
    # backslashes and newlines in Markdown and platform-specific paths.
    document = tomlkit.document()
    document["name"] = name
    document["description"] = description
    document["developer_instructions"] = tomlkit.string(instructions, multiline=True)
    return tomlkit.dumps(document)
