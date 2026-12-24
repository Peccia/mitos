"""Shared fixtures and helpers for the mitos compiler test suite.

pytest auto-imports this file, making all helpers available to every test_*.py file.
"""
from __future__ import annotations

import contextlib
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "build"))

from agentic import loader, planner, render  # noqa: E402
from agentic import commands
from agentic.commands import classify_output  # noqa: E402

# Globally mock _git_clone/_git_pull for all tests to prevent real network calls and clone
# operations. Individual tests can still override these by monkeypatching commands._git_clone
# / commands._git_pull.
def _test_safe_git_clone(repo: str, dest: Path, branch: str = "", ssh_key: str = "") -> tuple[int, str]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    (dest / ".git").mkdir(parents=True, exist_ok=True)
    (dest / ".git" / "config").write_text("[core]\n\trepositoryformatversion = 0\n", encoding="utf-8")
    return 0, ""

def _test_safe_git_pull(dest: Path, branch: str = "", ssh_key: str = "") -> tuple[str, str]:
    # Existing checkouts are left untouched in tests — report a clean no-op skip so the
    # non-destructive contract holds without touching a real git tree.
    return "skipped", "test stub — checkout left untouched"

# Preserve the real implementations so unit tests can exercise them directly (driving the
# lower-level `commands._git` with a stub) even though the deploy path uses the safe stubs.
commands._real_git_clone = commands._git_clone
commands._real_git_pull = commands._git_pull
commands._git_clone = _test_safe_git_clone
commands._git_pull = _test_safe_git_pull

TEST_CONNECTION = REPO_ROOT / "build" / "tests" / "fixtures" / "test-connection"

TEST_CA_PEM = """-----BEGIN CERTIFICATE-----
MIIBjDCCATGgAwIBAgIUPNM7qrl2EWwfu6PAI5p+j7rQ0BQwCgYIKoZIzj0EAwIw
GjEYMBYGA1UEAwwPRml4dHVyZSBUZXN0IENBMCAXDTI2MTIyMDE0MTQ0OVoYDzIx
MjYxMTI2MTQxNDQ5WjAaMRgwFgYDVQQDDA9GaXh0dXJlIFRlc3QgQ0EwWTATBgcq
hkjOPQIBBggqhkjOPQMBBwNCAASr6JfQABXOsBGZy2fLfN0wy2g49rT7bU6HxDWY
lUVr0Z4DKHqouHug5YbJdGM+GgCabs/5r9d/M7cOxleOIy8bo1MwUTAdBgNVHQ4E
FgQUwa20kHZRZFGH9p2OXrBKvKR/1tYwHwYDVR0jBBgwFoAUwa20kHZRZFGH9p2O
XrBKvKR/1tYwDwYDVR0TAQH/BAUwAwEB/zAKBggqhkjOPQQDAgNJADBGAiEA/d9S
L8fvEd95g8mqPMdxZr7S+E+1JgaJYJey1TKv6/0CIQDzfdvy+4vYVIX42nz0RvKA
QojPzWm22JtCIerZuLDFNA==
-----END CERTIFICATE-----
"""


def _plant_test_connection(tmp: Path, hosted_on: str = "") -> None:
    """Give a temp registry copy the connection-bound content core no longer ships: a server
    definition (`gws`, with its `graph_enum`, tools, alias and env template), its env template
    file and the two skills that declare `requires_server: gws`. Core ships no default server,
    so the suite plants this test double — kept verbatim from what core once shipped, so every
    assertion keeps its intent — into each temp copy that needs a connection to exercise.
    `hosted_on` names the machine that runs the server (it must exist in the copy)."""
    import shutil
    text = (TEST_CONNECTION / "servers.yaml").read_text(encoding="utf-8")
    if hosted_on:
        text = text.replace("hosted_on: []", f"hosted_on: [{hosted_on}]")
    (tmp / "connections").mkdir(parents=True, exist_ok=True)
    (tmp / "connections" / "servers.yaml").write_text(text, encoding="utf-8")
    shutil.copytree(TEST_CONNECTION / "env", tmp / "connections" / "env", dirs_exist_ok=True)
    shutil.copytree(TEST_CONNECTION / "skills", tmp / "registry" / "skills", dirs_exist_ok=True)


def _plant_test_connection_in_memory(r) -> None:
    """The same test double, injected into an already-loaded core registry (the module-level
    `reg` below), so tests that deepcopy `reg` see a registry with one connection-bound server
    and its two skills without a temp copy on disk."""
    import tempfile

    import yaml as _y
    tmp = Path(tempfile.mkdtemp(prefix="ae-connection-"))
    _plant_test_connection(tmp)
    r.servers["servers"].update(_y.safe_load(
        (tmp / "connections" / "servers.yaml").read_text(encoding="utf-8"))["servers"])
    planted = loader._load_skills(tmp / "registry")
    r.skills.update({n: s for n, s in planted.items() if n in ("gws", "graph-bootstrap")})
    # The shipped example-windows declares no connection (a fresh machine wires nothing); this
    # shared registry wires the test double on it, so the connection-bound deploy behavior
    # the suite exercises through `reg` (MCP wiring, `requires_server:` skills) stays covered.
    r.machines["example-windows"]["document_store"] = "gws"


reg = loader.load(REPO_ROOT, ignore_local=True)
_plant_test_connection_in_memory(reg)


class _MonkeyPatch:
    """Minimal stand-in for pytest's `monkeypatch` fixture, for the stdlib runner.

    The runner (`test_compiler.py`) supplies one of these to any test that declares a
    `monkeypatch` parameter, so a test written against pytest's fixture runs identically
    under both. Only the operations the suite actually uses are implemented — anything
    else should be added here rather than worked around in a test."""

    def __init__(self) -> None:
        self._undo: list = []

    def setattr(self, target, name, value):
        old = getattr(target, name)
        self._undo.append(lambda: setattr(target, name, old))
        setattr(target, name, value)

    def delattr(self, target, name):
        old = getattr(target, name)
        self._undo.append(lambda: setattr(target, name, old))
        delattr(target, name)

    def setitem(self, mapping, key, value):
        missing = key not in mapping
        old = mapping.get(key)
        self._undo.append(
            (lambda: mapping.pop(key, None)) if missing
            else (lambda: mapping.__setitem__(key, old)))
        mapping[key] = value

    def delitem(self, mapping, key):
        old = mapping[key]
        self._undo.append(lambda: mapping.__setitem__(key, old))
        del mapping[key]

    def setenv(self, name, value):
        import os
        self.setitem(os.environ, name, str(value))

    def delenv(self, name, raising: bool = True):
        import os
        if name in os.environ:
            self.delitem(os.environ, name)
        elif raising:
            raise KeyError(name)

    def chdir(self, path):
        import os
        old = os.getcwd()
        self._undo.append(lambda: os.chdir(old))
        os.chdir(str(path))

    def syspath_prepend(self, path):
        old = list(sys.path)
        self._undo.append(lambda: sys.path.__setitem__(slice(None), old))
        sys.path.insert(0, str(path))

    def undo(self) -> None:
        for fn in reversed(self._undo):
            fn()
        self._undo.clear()


class _NonInteractiveStdin:
    """A stand-in for `sys.stdin` that is not a terminal and cannot be read — the same
    contract pytest's own capture gives a test by default.

    It exists because interactive code paths branch on `sys.stdin.isatty()`
    (`mitos._pick_folder` no-ops when stdin isn't a terminal) or read it outright
    (`mitos._ask`). Left to the ambient stdin, such a test passes in CI and under captured
    pytest, then fails the moment anyone runs it from a real terminal — the outcome depends
    on the shell, not the code. Reads raise rather than returning "" so a test that reaches
    a prompt it did not intend fails loudly instead of silently taking the blank-input
    branch."""

    def isatty(self) -> bool:
        return False

    def _unreadable(self, *_a, **_kw):
        raise OSError("stdin is not readable in tests — a prompt was reached unexpectedly")

    read = readline = readlines = _unreadable

    def __iter__(self):
        return iter(())

    def fileno(self) -> int:
        raise OSError("no fileno for the test stdin stand-in")

    def close(self) -> None:
        pass


@contextlib.contextmanager
def noninteractive_stdin():
    """Run a block with `sys.stdin` guaranteed non-interactive and unreadable.

    Used two ways: the stdlib runner wraps the WHOLE suite in it so it matches pytest's
    default capture (see test_compiler.main), and a test driving an interactive entrypoint
    uses it directly so it states the interactivity it expects instead of inheriting the
    shell's — which keeps it correct under `pytest -s` too."""
    original = sys.stdin
    sys.stdin = _NonInteractiveStdin()
    try:
        yield
    finally:
        sys.stdin = original


class _ExceptionInfo:
    """Carries the caught exception, matching pytest.raises exc_info.value ergonomics."""
    def __init__(self) -> None:
        self.value: Exception | None = None


@contextlib.contextmanager
def raises(expected_exception, match: str | None = None):
    """Context manager to assert that an exception is raised, with no pytest dependency.

    Provides `exc_info.value` matching pytest.raises ergonomics, runnable under both
    the stdlib test runner (test_compiler.py) and pytest without importing pytest.
    """
    info = _ExceptionInfo()
    try:
        yield info
    except expected_exception as e:
        info.value = e
        if match is not None:
            assert match in str(e), f"expected {match!r} in exception message, got {str(e)!r}"
    else:
        raise AssertionError(f"expected {expected_exception.__name__} to be raised")


def make_fixture(name: str):
    """Build the stdlib-runner stand-in for a pytest fixture, or raise if unsupported.

    Returns `(value, teardown)`. Keep the supported set here in sync with what the suite
    declares — an unknown fixture name fails loudly (a test that silently received `None`
    is how the CI/pytest divergence went unnoticed before)."""
    import tempfile
    if name == "monkeypatch":
        mp = _MonkeyPatch()
        return mp, mp.undo
    if name == "tmp_path":
        d = Path(tempfile.mkdtemp(prefix="ae-tmp-path-"))
        return d, lambda: None          # temp dirs are left for post-mortem, as elsewhere
    raise LookupError(
        f"unsupported fixture {name!r} in the stdlib test runner — add it to "
        f"conftest.make_fixture (build/tests/conftest.py)")

def _inbox(root: Path) -> Path:
    """Mirror of loader.inbox_dir for tests — inbox lives inside the overlay, not at repo root."""
    return root / "registry" / "local" / "inbox"

def _full_windows_rig():
    """A registry copy whose example-windows carries the canonical full target set —
    tests assert against this rig so a live machine config can be trimmed (an
    intentional, frequent experiment) without breaking the suite."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = [
        "claude-code", "antigravity", "context-tree", "claude-app"]
    # pin the canonical drive layout too — projects_root is per-PC config (drive letters
    # vary by machine); path-resolution tests assert against this fixed value
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    return r

def _connected_rig(machine: str, store: str = "gws", base=None):
    """A registry copy whose `machine` declares `store` as a wired connection.

    The shipped use-case templates (`machines/example-*.yaml`) deliberately declare NO
    `document_store:` — a brand-new box must not receive MCP wiring or a
    `requires_server:` skill for a server nobody set up (planner._gws /
    _selected_skills). Tests that assert on connection-bound output therefore have to
    state that precondition, the way `_full_windows_rig` states the target set."""
    import copy
    r = copy.deepcopy(base if base is not None else reg)
    r.machines[machine]["document_store"] = store
    return r

def _sandbox_deploy(machine: str) -> Path:
    """Deploy a machine into a fresh temp root; return the root."""
    import tempfile

    from agentic.commands import cmd_deploy
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    rc = cmd_deploy(reg, machine, dry_run=False, force=False, root=root)
    assert rc == 0, f"sandbox deploy failed (rc={rc})"
    return root

def _temp_registry():
    import shutil
    import tempfile

    import yaml as _y

    from agentic.commands import _local_os
    tmp = Path(tempfile.mkdtemp(prefix="ae-reg-"))
    for d in ("registry", "connections", "targets", "machines"):
        # exclude registry/local/ — it's gitignored private user data and must not leak
        # into test temp registries (its presence breaks tests that create local/ dirs)
        ignore = shutil.ignore_patterns("local") if d == "registry" else None
        shutil.copytree(REPO_ROOT / d, tmp / d, ignore=ignore)
    home = (tmp / "home").as_posix()
    # rig hosts gws too, so an env output is planned (exemption tests need one)
    _plant_test_connection(tmp, "rig")
    profile = {
        "name": "rig", "os": _local_os(), "targets": ["overlay-harness", "context-tree"],
        # rig is the fully-wired rig: it hosts gws AND declares the connection, so
        # connection-gated output (mcp.json, the `requires_server: gws` skills) is
        # planned here. The shipped machines/example-*.yaml deliberately do not.
        "document_store": "gws",
        "paths": {"context_root": f"{home}/ContextTree",   # single install root
                  "gws_env": f"{home}/gws/.env"},
    }
    _plant_overlay_target(tmp, "overlay-harness")
    (tmp / "machines" / "rig.yaml").write_text(_y.safe_dump(profile), encoding="utf-8")
    return loader.load(tmp), tmp

def _mcp_rig(servers: dict, store, *, targets=("claude-code", "antigravity", "claude-app"),
             checkouts=("example-project",), extra_paths: dict | None = None,
             claude_code_config: bool = True):
    """A temp registry whose machine `pm` wires MCP `servers` into the harness `targets`.

    `servers` (server key -> definition) is written to the overlay's
    `registry/local/connections/servers.yaml`; `store` is the machine's `document_store:`
    (a key or a list). `checkouts` names core project manifests that get a checkout on
    `pm`. Every harness config path lives under the temp `home/`, so a sandbox deploy
    (`cmd_deploy(..., root=...)`) or the test's own seeded files cannot touch the real
    machine. Returns `(registry, tmp)`; `tmp / "home"` is the machine's home."""
    import yaml as _y

    from agentic.commands import _local_os
    _r, tmp = _temp_registry()
    home = (tmp / "home").as_posix()
    conn = tmp / "registry" / "local" / "connections"
    conn.mkdir(parents=True, exist_ok=True)
    (conn / "servers.yaml").write_text(_y.safe_dump({"servers": servers}), encoding="utf-8")
    paths = {"projects_root": f"{home}/Projects",
             "claude_code_skills": f"{home}/.claude/skills",
             "claude_code_agents": f"{home}/.claude/agents",
             "claude_code_config": f"{home}/.claude.json",
             "antigravity_config": f"{home}/.gemini/config",
             "antigravity_skills": f"{home}/.gemini/config/skills",
             "claude_skills_staging": f"{home}/ClaudeSkills",
             "claude_desktop_config": f"{home}/Claude/claude_desktop_config.json",
             **{k: v.format(home=home) for k, v in (extra_paths or {}).items()}}
    profile = {"name": "pm", "os": _local_os(), "targets": list(targets),
               "document_store": store, "paths": paths}
    if not claude_code_config:
        paths.pop("claude_code_config")      # Claude Code falls back to its ~/.claude.json default
    (tmp / "machines" / "pm.yaml").write_text(_y.safe_dump(profile), encoding="utf-8")
    for slug in checkouts:
        manifest = tmp / "registry" / "projects" / f"{slug}.yaml"
        data = _y.safe_load(manifest.read_text(encoding="utf-8"))
        data.setdefault("local_path", {})["pm"] = slug
        manifest.write_text(_y.safe_dump(data, sort_keys=False), encoding="utf-8")
    return loader.load(tmp), tmp


def _identity_rig(projects: dict | None = None, identity: dict | None = None):
    """A temp registry with four made-up PCs and overlay projects, for tests about the Identity
    texts of a project's page. `projects` maps a slug to extra manifest keys (default: acme-web
    and blue-shop, both without a choice); `identity` maps a file name to the text of an Identity
    file that exists in the overlay only. The PCs: `all` runs Claude Code, Codex and a context
    tree, `claude`, `codex` and `tree` run one of them each. Returns `(registry, tmp)`."""
    import yaml as _y

    from agentic.commands import _local_os
    _r, tmp = _temp_registry()
    (tmp / "machines" / "rig.yaml").unlink()
    _plant_test_connection(tmp, "all")       # the planted server needs a host that exists
    home = (tmp / "home").as_posix()
    local = tmp / "registry" / "local"
    pcs = {"all": ["claude-code", "codex", "context-tree"], "claude": ["claude-code"],
           "codex": ["codex"], "tree": ["context-tree"]}
    for name, targets in pcs.items():
        root = f"{home}/{name}"
        paths = {"projects_root": f"{root}/Projects", "claude_code_skills": f"{root}/.claude/skills",
                 "claude_code_agents": f"{root}/.claude/agents",
                 "claude_code_config": f"{root}/.claude.json",
                 "codex_skills": f"{root}/.agents/skills", "codex_home": f"{root}/.codex"}
        if "context-tree" in targets:
            paths["context_root"] = f"{root}/ContextTree"
        (tmp / "machines" / f"{name}.yaml").write_text(_y.safe_dump(
            {"name": name, "os": _local_os(), "targets": targets, "paths": paths}), encoding="utf-8")
    for sub in ("projects", "context/projects", "identity"):
        (local / sub).mkdir(parents=True, exist_ok=True)
    (local / "user.yaml").write_text(
        "given_name: Sam\nfull_name: Sam Example\nemail: sam@example.com\nlocation: Northvale\n",
        encoding="utf-8")
    for name, text in (identity or {}).items():
        (local / "identity" / f"{name}.md").write_text(text, encoding="utf-8")
    for slug, extra in (projects or {"acme-web": {}, "blue-shop": {}}).items():
        title = slug.replace("-", " ").title()
        (local / "context" / "projects" / f"{slug}.md").write_text(
            f"---\naudience: [context-tree]\n---\n# {title}\n\n{title} prose.\n", encoding="utf-8")
        manifest = {"name": title, "slug": slug, "local_path": {pc: slug for pc in pcs},
                    "context": {"builder": f"registry/context/projects/{slug}.md"}, **extra}
        (local / "projects" / f"{slug}.yaml").write_text(
            _y.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    return loader.load(tmp), tmp


def _project_page(r, pc: str, slug: str):
    """The planned AGENTS.md in a project's own folder on one PC, as its Output."""
    folder = planner._local(r, pc, r.projects[slug]).rstrip("/")
    return next(o for o in planner.plan_machine(r, pc) if o.deploy_path == f"{folder}/AGENTS.md")


def _identity_parts(out) -> list[str]:
    """The Identity files a planned page carries, in page order, by name."""
    return [s[len("identity/"):-len(".md")] for s, _ in out.section_bodies if s.startswith("identity/")]


@contextlib.contextmanager
def _console(r):
    """The real console server over registry `r`. Yields `call(path, body=None, headers=None)`,
    which answers `(status, parsed JSON)`; a body makes it a POST. `call.port` is its port."""
    import json
    import threading
    import urllib.error
    import urllib.request

    from agentic import review
    server = review.make_server(r, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{call.port}{path}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    call.port = server.server_address[1]
    try:
        yield call
    finally:
        server.shutdown()
        server.server_close()


def _identity_bytes(tmp) -> dict:
    return {p.relative_to(tmp).as_posix(): p.read_bytes()
            for base in ("registry/identity", "registry/local/identity") for p in (tmp / base).glob("*.md")}


# where in Acme Web's page (who-i-am-coding, then security) an edit is made -> (edit, file, text)
_PAGE_EDITS = {
    "a changed line": (lambda t: t.replace("Never exfiltrate private data", "Never send out private data"),
                       "security", "Never send out private data"),
    "a paragraph at the end": (lambda t: t.replace("commands should be logged\n", "commands should be logged\n\nAsk Sam.\n"),
                               "security", "should be logged\n\nAsk Sam."),
    "a section at the end": (lambda t: t.replace("commands should be logged\n", "commands should be logged\n\n### Backups\n\n- Weekly\n"),
                             "security", "### Backups\n\n- Weekly"),
    "a line above the first heading": (lambda t: "Read this first.\n\n" + t, "who-i-am-coding", "Read this first.\n\n## About Me"),
}


def _edited_acme(edit, identity=("who-i-am-coding", "security"), own=None):
    """A deployed Acme Web page on the Claude Code PC with one edit made in it."""
    r, tmp = _identity_rig({"acme-web": {"identity": list(identity)}, "blue-shop": {}}, own)
    _deploy_quietly_on(r, "claude")
    page = Path(_project_page(r, "claude", "acme-web").deploy_path)
    text = page.read_text(encoding="utf-8")
    assert edit(text) != text
    page.write_text(edit(text), encoding="utf-8", newline="\n")
    return r, tmp, page


def _deploy_quietly_on(r, pc: str, expected: int = 0, **kw) -> str:
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = commands.cmd_deploy(r, pc, **{"dry_run": False, "force": False, **kw})
    assert rc == expected, out.getvalue()
    return out.getvalue()


def _adopt_quietly(r, page) -> tuple[int, str]:
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = commands.cmd_adopt(r, str(page))
    return rc, out.getvalue()


def _changed_files(before: dict, after: dict) -> list[str]:
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def _delete_rig():
    """Two overlay projects of one shape, Acme Web and Blue Shop, on the made-up PCs of
    `_identity_rig`: Work items with goals, a document, a context file, staged and dismissed
    documents, a bound skill, a deployed folder with files of its own on the PC `claude`, and waiting
    proposals of every kind. One is a capture of the project's AGENTS.md that also edits
    Communication style and names no project. Returns `(registry, tmp)`."""
    import json as _j

    from agentic import graph as g, review
    _r, tmp = _identity_rig()
    local = tmp / "registry" / "local"
    skill = local / "skills" / "shop-skill" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: shop-skill\ndescription: d\nversion: 1.0.0\nscope: project\n"
                     "targets: [claude-code, codex]\n---\n\nBody.\n", encoding="utf-8")
    (local / "graph").mkdir()
    staging = local / "inbox" / "staging"
    staging.mkdir(parents=True)
    for slug in ("acme-web", "blue-shop"):
        manifest = local / "projects" / f"{slug}.yaml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + "skills: [shop-skill]\n", encoding="utf-8")
        title = slug.replace("-", " ").title()
        pg = g.ProjectGraph(slug=slug, name=title, description="", documents=[], efforts=[], path=None)
        pg = g.upsert_effort(pg, g.CreativeWork(f"{slug}-checkout", "Checkout", "One step", pg.iri,
                                                goals=((1, "Pay on a phone"), (2, "Keep the receipt"))))
        pg = g.upsert_document(pg, g.Document(f"DOC-{slug}", "Notes", "What was agreed", "2026-06-14"))
        (local / "graph" / f"{slug}.jsonld").write_text(g.canonical_jsonld(pg), encoding="utf-8")
        for name, body in ((slug, {"slug": slug, "listings": []}),
                           (f"{slug}.dismissed", {"documents": [{"id": f"OLD-{slug}", "name": "Old"}]})):
            (staging / f"{name}.json").write_text(_j.dumps(body), encoding="utf-8")
    for name in ("unassigned", "unassigned.dismissed"):
        (staging / f"{name}.json").write_text('{"slug": "", "listings": [], "documents": []}', encoding="utf-8")
    r = loader.load(tmp)
    _deploy_quietly_on(r, "claude")
    for slug in ("acme-web", "blue-shop"):
        page = Path(_project_page(r, "claude", slug).deploy_path)
        (page.parent / "src").mkdir()
        (page.parent / "src" / "main.py").write_text("print('the shop')\n", encoding="utf-8")
        for out in (review.propose_project_edit(r, slug, {"description": "A shop"}),
                    review.propose_graph_change(r, slug, [{"id": f"NEW-{slug}", "name": "New", "description": "",
                                                           "dateModified": "2026-06-20"}]),
                    review.propose_edit(r, "partial", f"context/projects/{slug}.md", "# Changed\n")):
            assert out["ok"], out
        _plant_candidate(tmp, f"2026-06-21T1000Z--claude--{slug}-agents", {
            "registry_path": "", "kind": "drift", "source": {"machine": "claude", "tool": "claude-code"},
            "base_hash": "", "deploy_path": page.as_posix(), "captured_at": "2026-06-21T10:00:00Z",
            "sources": ["identity/comms-style.md"], "note": "an edit of Communication style"},
            "AGENTS.md", "## Communication style\n\nBe brief.\n")
    assert review.propose_new_skill(r, "tidy-inbox", {"targets": ["claude-code"], "description": "d"}, "Body.")["ok"]
    return loader.load(tmp), tmp


def _plant_overlay_target(tmp: Path, name: str = "overlay-harness") -> Path:
    dest_dir = tmp / "registry" / "local" / "targets"
    dest_dir.mkdir(parents=True, exist_ok=True)
    fixture_dir = REPO_ROOT / "build" / "tests" / "fixtures" / "overlay-agent"
    src = fixture_dir / f"{name}.yaml"
    dest = dest_dir / f"{name}.yaml"
    if src.is_file():
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    # Also bridge identity and skills needed by the overlay target in the temp registry's core
    proto_src = fixture_dir / "identity" / "session-protocol.md"
    if proto_src.is_file():
        core_id_dir = tmp / "registry" / "identity"
        (core_id_dir / "session-protocol.md").write_text(
            proto_src.read_text(encoding="utf-8"), encoding="utf-8")
    for id_file in ("who-i-am.md", "operating-rules.md", "security.md", "comms-style.md"):
        core_id = tmp / "registry" / "identity" / id_file
        if core_id.is_file():
            text = core_id.read_text(encoding="utf-8")
            if "audience: [" in text:
                text = text.replace("audience: [", f"audience: [{name}, ")
            core_id.write_text(text, encoding="utf-8")
    for s_file in (tmp / "registry" / "skills").glob("*/SKILL.md"):
        text = s_file.read_text(encoding="utf-8")
        if "targets: [" in text:
            text = text.replace("targets: [", f"targets: [{name}, ")
            s_file.write_text(text, encoding="utf-8")
    return dest

def _plant_candidate(tmp, cid, meta, payload_name, payload_text):
    import yaml as _y
    folder = _inbox(tmp) / cid
    folder.mkdir(parents=True)
    (folder / "meta.yaml").write_text(_y.safe_dump(meta), encoding="utf-8")
    (folder / payload_name).write_text(payload_text, encoding="utf-8", newline="\n")
    return folder

def _skill_meta(rp="skills/gws/SKILL.md"):
    return {"registry_path": rp, "kind": "drift",
            "source": {"machine": "rig", "tool": "overlay-harness"}, "base_hash": "",
            "deploy_path": "", "sources": [rp], "captured_at": "2026-06-12T00:00:00Z",
            "note": "test candidate"}

def _write_graph(text: str) -> Path:
    import tempfile
    p = Path(tempfile.mktemp(suffix=".jsonld"))
    p.write_text(text, encoding="utf-8")
    return p

def _doc(drive_id, name, desc, modified):
    from agentic import graph
    return graph.Document(drive_id, name, desc, modified)

def _git_available() -> bool:
    import shutil
    return shutil.which("git") is not None

def _run_git(cwd, *args):
    import subprocess
    return subprocess.run(["git", *args], cwd=str(cwd), check=True,
                          capture_output=True, text=True)

def _make_overlay_hub(tmp):
    """A bare hub seeded with one commit on `main`; returns the hub path."""
    hub = tmp / "hub.git"
    _run_git(tmp, "init", "--bare", str(hub))
    _run_git(hub, "symbolic-ref", "HEAD", "refs/heads/main")
    seed = tmp / "seed"
    _run_git(tmp, "clone", str(hub), str(seed))
    _run_git(seed, "config", "user.email", "t@example.com")
    _run_git(seed, "config", "user.name", "t")
    (seed / "identity").mkdir()
    (seed / "identity" / "who.md").write_text("v0\n", encoding="utf-8")
    dest_dir = seed / "targets"
    dest_dir.mkdir(parents=True, exist_ok=True)
    target_fixture = REPO_ROOT / "build" / "tests" / "fixtures" / "overlay-agent" / "overlay-harness.yaml"
    if target_fixture.exists():
        shutil.copyfile(target_fixture, dest_dir / "overlay-harness.yaml")
    _run_git(seed, "add", "-A")
    _run_git(seed, "commit", "-m", "init")
    _run_git(seed, "branch", "-M", "main")
    _run_git(seed, "push", "-u", "origin", "main")
    return hub

def _clone_overlay(tmp, hub, name):
    """A repo_root whose registry/local is a clone of `hub`; returns (repo_root, overlay)."""
    root = tmp / name
    (root / "registry").mkdir(parents=True)
    overlay = root / "registry" / "local"
    _run_git(tmp, "clone", str(hub), str(overlay))
    _run_git(overlay, "config", "user.email", f"{name}@example.com")
    _run_git(overlay, "config", "user.name", name)
    return root, overlay

def _seed_overlay(root):
    """A repo_root with a non-empty registry/local/ (not yet a git repo); returns the overlay."""
    overlay = root / "registry" / "local"
    (overlay / "identity").mkdir(parents=True)
    (overlay / "identity" / "who.md").write_text("v0\n", encoding="utf-8")
    return overlay

def _run() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"ERROR {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0

