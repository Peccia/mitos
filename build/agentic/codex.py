"""Codex's standalone agent and MCP configuration formats."""
from __future__ import annotations

from collections.abc import MutableMapping
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import InlineTable

from .io import write_text_atomic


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


def mcp_toml(entries: dict) -> str:
    return tomlkit.dumps({"mcp_servers": entries})


def _read_config(path: Path):
    try:
        try:
            original = path.read_bytes().decode("utf-8")
        except FileNotFoundError:
            original = ""
        document = tomlkit.parse(original)
    except (OSError, ValueError, TOMLKitError):
        # Parse exceptions can quote the invalid line, which may contain credentials.
        return None, "", "Codex config is unreadable or invalid TOML"
    if not isinstance(document.get("mcp_servers", {}), MutableMapping):
        return None, "", "Codex config's mcp_servers must be a table"
    return document, original, None


def _alias_conflict(document, keys: list[str], owned: set[str]) -> str | None:
    existing = document.get("mcp_servers", {})
    conflicts = [key for key in keys if key not in owned and key.split(".", 1)[1] in existing]
    if conflicts:
        return "Codex server already configured outside Mitos: " + ", ".join(conflicts)
    return None


def config_conflict(path: Path, keys: list[str], owned: set[str]) -> str | None:
    document, _, error = _read_config(path)
    return error or _alias_conflict(document, keys, owned)


def _save_config(path: Path, document, original: str) -> str | None:
    updated = tomlkit.dumps(document)
    if original == updated:
        return None
    try:
        write_text_atomic(path, updated)
    except OSError:
        return "could not update Codex config"
    return None


def merge_config(path: Path, content: str, keys: list[str], owned: set[str]) -> str | None:
    document, original, error = _read_config(path)
    error = error or _alias_conflict(document, keys, owned)
    if error:
        return error
    servers = document.setdefault("mcp_servers", tomlkit.table())
    incoming = tomlkit.parse(content)["mcp_servers"]
    for alias, entry in incoming.items():
        if servers.get(alias) == entry:
            continue
        if isinstance(servers, InlineTable):
            # TOML inline tables must stay self-contained, including env and headers.
            inline = tomlkit.inline_table()
            inline.update(entry.unwrap())
            servers[alias] = inline
        else:
            servers[alias] = entry
    return _save_config(path, document, original)


def prune_config(path: Path, keys: list[str]) -> str | None:
    document, original, error = _read_config(path)
    if error:
        return error
    servers = document.get("mcp_servers", {})
    for key in keys:
        servers.pop(key.split(".", 1)[1], None)
    return _save_config(path, document, original)
