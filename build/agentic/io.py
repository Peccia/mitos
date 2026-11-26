"""Paths, hashing, and lockfile I/O.

All registry/target/machine data stores POSIX-style forward-slash paths. Native
conversion happens only at the edge, here, when we touch the real filesystem.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path, PurePosixPath


def expand(path_str: str, *, home: str | None = None) -> Path:
    """Resolve a registry path string to a native absolute Path.

    Supports a leading ``~`` (current user, or an explicit machine ``home`` override)
    and normalizes separators. ``home`` lets a deploy target a machine whose home dir
    differs from the box actually running the compiler.
    """
    s = str(path_str).strip()
    if s.startswith("~"):
        rest = s[1:].lstrip("/\\")
        base = Path(home) if home else Path(os.path.expanduser("~"))
        return (base / rest) if rest else base
    return Path(s)


def safe_rel(deploy_path: str) -> PurePosixPath:
    """Turn an absolute/`~` deploy path into a dist-safe relative path.

    Strips leading ``~``, drive letters (``D:``), and leading slashes so the rendered
    artifact can be mirrored under dist/<machine>/ for review.
    """
    s = str(deploy_path).replace("\\", "/").lstrip("~")
    # drop a Windows drive prefix like "D:"
    if len(s) >= 2 and s[1] == ":":
        s = s[2:]
    return PurePosixPath(s.lstrip("/"))


def sha256(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def zip_bytes(member: str, text: str) -> bytes:
    """A single-member zip with a FIXED timestamp: identical content must produce
    identical bytes, or every compile would look like a change to drift detection."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo(member, date_time=(1980, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        zf.writestr(info, text)
    return buf.getvalue()


def zip_bytes_multiple(members: dict[str, str]) -> bytes:
    """A deterministic multi-member zip: members written in SORTED order, each with the
    same fixed timestamp as zip_bytes — identical content must produce identical bytes
    regardless of dict iteration order, or every compile would look like a change to
    drift detection. Used for skill zips that bundle examples/scripts alongside SKILL.md."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for member in sorted(members):
            info = zipfile.ZipInfo(member, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            zf.writestr(info, members[member])
    return buf.getvalue()


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def write_text_atomic(path: Path, content: str) -> None:
    """Write through a temp file in the target's own folder, then `os.replace` it into place,
    so a reader (or a crash mid-write) never sees half a file. Meant for files another program
    owns and may read at any moment (a harness's live config); keeps the original's permission
    bits, since such a file can hold credentials and the replacement must not widen them."""
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        try:
            os.chmod(tmp, path.stat().st_mode & 0o7777)
        except OSError:
            pass                        # no original to copy from, or a filesystem without modes
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def parse_env(text: str) -> dict[str, str]:
    """KEY=VALUE lines of an env file as a mapping (blank lines and `#` comments skipped)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def read_server_secrets(root: Path, name: str, server: dict) -> dict[str, str]:
    """The local secret values of one MCP server: the KEY=VALUE pairs of its `env_local` file
    (default `.local/<name>.env`) under `root`, or {} when the file is absent. `.local/` is
    gitignored, so these never reach git; callers read them at deploy and connect time only —
    never at compile — so `dist/` and the inbox cannot hold a value."""
    rel = server.get("env_local") or f".local/{name}.env"
    path = Path(root) / rel
    if not path.is_file():
        return {}
    return parse_env(path.read_text(encoding="utf-8"))


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(read_text(path))


def dump_json(path: Path, data: dict) -> None:
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
