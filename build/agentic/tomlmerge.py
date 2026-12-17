"""Edit owned TOML keys while preserving the rest of a live configuration."""
from __future__ import annotations

from collections.abc import MutableMapping
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import InlineTable

from .io import write_text_atomic


def _read_config(path: Path):
    try:
        try:
            original = path.read_bytes().decode("utf-8")
        except FileNotFoundError:
            original = ""
        return tomlkit.parse(original), original, None
    except (OSError, ValueError, TOMLKitError):
        # The parser may quote a line containing credentials.
        return None, "", f"{path}: unreadable or invalid TOML"


def _parent(document, parts: list[str], *, create: bool = False):
    node = document
    for part in parts:
        if part not in node:
            if not create:
                return None
            node[part] = tomlkit.inline_table() if isinstance(node, InlineTable) else tomlkit.table()
        node = node[part]
        if not isinstance(node, MutableMapping):
            raise TypeError(part)
    return node


def _conflict(path: Path, document, keys: list[str], owned: set[str]) -> str | None:
    for dotted in keys:
        *parents, key = dotted.split(".")
        try:
            node = _parent(document, parents)
        except TypeError:
            return f"{path}: {dotted} has a parent that is not a table"
        if node is not None and key in node and dotted not in owned:
            return f"{dotted} is already set in {path} outside Mitos"
    return None


def config_conflict(path: Path, keys: list[str], owned: set[str]) -> str | None:
    document, _, error = _read_config(path)
    return error or _conflict(path, document, keys, owned)


def _save_config(path: Path, document, original: str) -> str | None:
    updated = tomlkit.dumps(document)
    if updated != original:
        try:
            write_text_atomic(path, updated)
        except OSError:
            return f"could not update {path}"
    return None


def merge_config(path: Path, content: str, keys: list[str], owned: set[str]) -> str | None:
    document, original, error = _read_config(path)
    error = error or _conflict(path, document, keys, owned)
    if error:
        return error
    incoming = tomlkit.parse(content)
    for dotted in keys:
        *parents, key = dotted.split(".")
        source = _parent(incoming, parents)
        value = source[key]
        node = _parent(document, parents, create=True)
        if key in node and node[key] == value:
            continue
        if isinstance(node, InlineTable):
            # TOML inline tables must contain their entire subtree on the same line.
            node[key] = source.item(key).unwrap()
        else:
            node[key] = value
    return _save_config(path, document, original)


def prune_config(path: Path, keys: list[str]) -> str | None:
    document, original, error = _read_config(path)
    if error:
        return error
    for dotted in keys:
        *parents, key = dotted.split(".")
        try:
            node = _parent(document, parents)
        except TypeError:
            return f"{path}: {dotted} has a parent that is not a table"
        if node is not None:
            node.pop(key, None)
    return _save_config(path, document, original)
