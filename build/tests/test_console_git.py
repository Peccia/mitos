"""The console's Pull and Commit for the overlay (`registry/local`), against a temporary hub.

The rig is a temp registry root (a copy of the core registry from `_temp_registry`) whose
`registry/local` is a clone of a bare hub with `mitos.machine rig` recorded, and whose `rig` profile
carries `sync: {compiler_sync: false, git: {hub: <hub>}}`. A second clone of the hub is the peer. The
tests drive `review.overlay_status`, `overlay_pull` and `overlay_commit`, which spawn the real
`mitos sync … --root <rig>` CLI, so what they prove is what the console's buttons do. Every test
returns early when git is not installed.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import yaml

from conftest import (
    REPO_ROOT, _clone_overlay, _git_available, _make_overlay_hub, _run_git, _temp_registry, loader,
)

_PROMPT = "---\nname: {name}\ndescription: {desc}\nversion: 1\ncategory: general\n---\n{body}\n"


def _rig(compiler_sync: bool = False) -> SimpleNamespace:
    """The console's registry (`reg`, `root`, `overlay`), the bare `hub`, and the `peer` clone.
    `compiler_sync=True` leaves the compiler self-check on, as a real profile has it."""
    _treg, root = _temp_registry()
    scratch = Path(tempfile.mkdtemp(prefix="ae-console-git-"))
    hub = _make_overlay_hub(scratch)
    overlay = root / "registry" / "local"
    import shutil
    shutil.rmtree(overlay)                       # _temp_registry planted files here; the clone replaces them
    _run_git(scratch, "clone", str(hub), str(overlay))
    _run_git(overlay, "config", "user.email", "owner@example.com")
    _run_git(overlay, "config", "user.name", "owner")
    _run_git(overlay, "config", "mitos.machine", "rig")
    profile_path = root / "machines" / "rig.yaml"
    profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    profile["sync"] = {"git": {"hub": str(hub)}}
    if not compiler_sync:
        profile["sync"]["compiler_sync"] = False
    profile_path.write_text(yaml.safe_dump(profile), encoding="utf-8")
    _peer_root, peer = _clone_overlay(scratch, hub, "peer")
    return SimpleNamespace(reg=loader.load(root), root=root, overlay=overlay, hub=hub, peer=peer)


def _head(repo) -> str:
    return _run_git(repo, "rev-parse", "HEAD").stdout.strip()


def _subjects(repo, ref="HEAD", n=5) -> list[str]:
    return _run_git(repo, "log", f"-{n}", "--format=%s", ref).stdout.splitlines()


def _peer_push(rig, rel: str, text: str, message: str) -> None:
    path = rig.peer / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    _run_git(rig.peer, "add", "-A")
    _run_git(rig.peer, "commit", "-m", message)
    _run_git(rig.peer, "push", "origin", "main")


def _dirty(rig, rel: str, text: str) -> None:
    path = rig.overlay / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _porcelain(repo) -> str:
    return _run_git(repo, "status", "--porcelain").stdout.strip()


def _no_rebase(overlay) -> bool:
    return not (overlay / ".git" / "rebase-merge").exists() and not (overlay / ".git" / "rebase-apply").exists()


def test_pull_brings_peer_commit_and_deploys_nothing():
    """T-1 / FR-1: Pull brings in a peer's commit and deploys nothing. The overlay carries the real
    post-merge auto-deploy hook, and a stand-in compile.py writes a sentinel if it runs; a plain
    `git pull --rebase` (the control) fires it, a console Pull does not."""
    if not _git_available():
        return
    from agentic import review
    from agentic.sync import git as gitsync
    rig = _rig()
    gitsync._install_post_merge_hook(rig.overlay, sys.executable, rig.root)
    (rig.root / "build").mkdir(exist_ok=True)
    sentinel = rig.root / "deployed.sentinel"
    (rig.root / "build" / "compile.py").write_text(
        f"from pathlib import Path\nPath({sentinel.as_posix()!r}).write_text('ran')\n", encoding="utf-8")

    _peer_push(rig, "prompts/peer.md", _PROMPT.format(name="peer-prompt", desc="from the peer", body="hi"),
               "peer adds a prompt")
    before = _head(rig.overlay)
    res = review.overlay_pull(rig.reg)
    assert res["ok"], res
    assert _head(rig.overlay) != before
    assert (rig.overlay / "prompts" / "peer.md").is_file(), "the peer's prompt is on disk"
    assert not sentinel.exists(), "a console Pull must run no deploy hook"

    # control: the same fast-forward through plain git fires the real hook
    _peer_push(rig, "prompts/peer2.md", _PROMPT.format(name="peer-two", desc="d", body="b"), "peer adds two")
    _run_git(rig.overlay, "pull", "--rebase", "origin", "main")
    assert sentinel.exists(), "the control pull must fire the hook, or the test above proves nothing"


def test_commit_publishes_message_with_every_change():
    """T-1 / FR-2: Commit publishes the typed message with every overlay change, and leaves the
    overlay clean."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    _dirty(rig, "prompts/mine.md", _PROMPT.format(name="mine", desc="d", body="b"))
    _dirty(rig, "identity/who.md", "v1\n")
    res = review.overlay_commit(rig.reg, "add my prompt and edit who")
    assert res["ok"], res
    assert _subjects(rig.hub, "main")[0] == "add my prompt and edit who"
    files = set(_run_git(rig.hub, "show", "--name-only", "--format=", "main").stdout.split())
    assert files == {"prompts/mine.md", "identity/who.md"}
    assert _porcelain(rig.overlay) == "", "the overlay shows no uncommitted change"
    assert _head(rig.overlay) == _head(rig.hub)


def test_empty_message_and_cancel_commit_nothing():
    """T-1 / FR-8 / FR-9: the dialog opens on a status listing both changed files; Cancel is just
    not calling Commit; an empty or blank message is refused, by the console and by the CLI
    beneath it, and HEAD never moves."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    _dirty(rig, "prompts/one.md", _PROMPT.format(name="one", desc="d", body="b"))
    _dirty(rig, "prompts/two.md", _PROMPT.format(name="two", desc="d", body="b"))
    before, hub_before = _head(rig.overlay), _head(rig.hub)

    status = review.overlay_status(rig.reg)
    assert status["ok"], status
    assert {p for _xy, p in status["changes"]} == {"prompts/one.md", "prompts/two.md"}
    assert status["machine"] == "rig"

    for blank in ("", "   "):
        res = review.overlay_commit(rig.reg, blank)
        assert not res["ok"] and "Enter a commit message" in res["error"], res
        proc = review._run_sync_cli(rig.reg, "rig", ["commit", "--message", blank], 60)
        assert proc.returncode == 1 and "Enter a commit message" in proc.stderr, proc.stderr
    assert _head(rig.overlay) == before and _head(rig.hub) == hub_before
    assert len(review.overlay_status(rig.reg)["changes"]) == 2, "Cancel leaves both changes uncommitted"


def test_pull_with_uncommitted_change_is_refused_naming_the_file():
    """T-1 / FR-3: Pull with an uncommitted change pulls nothing and names the file."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    _peer_push(rig, "prompts/peer.md", _PROMPT.format(name="peer-prompt", desc="d", body="b"), "peer adds")
    _dirty(rig, "identity/who.md", "edited here\n")
    before = _head(rig.overlay)
    res = review.overlay_pull(rig.reg)
    assert not res["ok"], res
    assert "identity/who.md" in res["files"], res
    assert "identity/who.md" in res["error"]
    assert _head(rig.overlay) == before, "nothing was pulled"
    assert not (rig.overlay / "prompts" / "peer.md").exists()
    assert (rig.overlay / "identity" / "who.md").read_text(encoding="utf-8") == "edited here\n"


def test_commit_dialog_warns_of_one_hub_commit():
    """T-5 / FR-10: with the hub one commit ahead, the status the Commit dialog opens on says the
    hub holds 1 commit this machine lacks, and nothing has changed."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    _peer_push(rig, "prompts/peer.md", _PROMPT.format(name="peer-prompt", desc="d", body="b"), "peer adds")
    _dirty(rig, "prompts/mine.md", _PROMPT.format(name="mine", desc="d", body="b"))
    before = _head(rig.overlay)
    status = review.overlay_status(rig.reg)
    assert status["ok"] and status["behind"] == 1 and status["ahead"] == 0, status
    assert [p for _xy, p in status["changes"]] == ["prompts/mine.md"]
    assert _head(rig.overlay) == before


def test_confirmed_commit_lands_after_the_peer():
    """T-5 / FR-11: a confirmed commit, with the hub holding a peer's commit this machine lacks,
    lands after the peer's on the hub."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    _peer_push(rig, "prompts/peer.md", _PROMPT.format(name="peer-prompt", desc="d", body="b"), "peer commit")
    _dirty(rig, "prompts/mine.md", _PROMPT.format(name="mine", desc="d", body="b"))
    res = review.overlay_commit(rig.reg, "owner commit")
    assert res["ok"], res
    assert _subjects(rig.hub, "main", 3) == ["owner commit", "peer commit", "init"]
    assert (rig.overlay / "prompts" / "peer.md").is_file()
    assert _porcelain(rig.overlay) == ""


def _shared_prompt(rig) -> str:
    """A prompt both sides hold at the same base; returns the base text."""
    base = _PROMPT.format(name="shared", desc="d", body="the original line")
    _peer_push(rig, "prompts/shared.md", base, "peer adds shared")
    from agentic import review
    assert review.overlay_pull(rig.reg)["ok"]
    return base


def test_conflicting_commit_pushes_nothing_and_names_the_file():
    """T-5 / FR-12 / CON-1: when the hub's commit and the owner's change touch the same line of one
    prompt, Commit pushes nothing and names the file, the hub's newest commit is still the peer's,
    and the owner's work survives: the commit is local, the rebase is undone and no marker is left."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    base = _shared_prompt(rig)
    _peer_push(rig, "prompts/shared.md", base.replace("the original line", "the peer's line"), "peer edits shared")
    _dirty(rig, "prompts/shared.md", base.replace("the original line", "the owner's line"))
    hub_before = _head(rig.hub)

    res = review.overlay_commit(rig.reg, "owner edits shared")
    assert not res["ok"], res
    assert "prompts/shared.md" in res["files"] and "prompts/shared.md" in res["error"], res
    assert "stays on this machine" in res["error"]
    assert _head(rig.hub) == hub_before and _subjects(rig.hub, "main", 1) == ["peer edits shared"]
    assert _no_rebase(rig.overlay), "the stopped rebase must be undone"
    assert _subjects(rig.overlay, "HEAD", 1) == ["owner edits shared"]
    text = (rig.overlay / "prompts" / "shared.md").read_text(encoding="utf-8")
    assert "the owner's line" in text and "<<<<<<<" not in text
    assert _porcelain(rig.overlay) == ""
    assert _run_git(rig.overlay, "log", "--format=%s", "origin/main..HEAD").stdout.splitlines() == [
        "owner edits shared"]


def test_conflicting_pull_names_the_file_and_forces_neither_side():
    """T-9 / FR-19 / CON-1: a Pull whose commits conflict with an unpushed local commit names the
    file and leaves HEAD, the file and the hub exactly as they were: no rebase, no force."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    base = _shared_prompt(rig)
    _dirty(rig, "prompts/shared.md", base.replace("the original line", "the owner's line"))
    _run_git(rig.overlay, "commit", "-am", "owner local edit")
    _peer_push(rig, "prompts/shared.md", base.replace("the original line", "the peer's line"), "peer edits shared")
    head_before, hub_before = _head(rig.overlay), _head(rig.hub)
    text_before = (rig.overlay / "prompts" / "shared.md").read_text(encoding="utf-8")

    res = review.overlay_pull(rig.reg)
    assert not res["ok"], res
    assert "prompts/shared.md" in res["files"], res
    assert "overlay's — nothing was forced" in res["error"], res["error"]   # UTF-8 survives the pipe
    assert _head(rig.overlay) == head_before
    assert (rig.overlay / "prompts" / "shared.md").read_text(encoding="utf-8") == text_before
    assert "<<<<<<<" not in text_before
    assert _no_rebase(rig.overlay) and _porcelain(rig.overlay) == ""
    assert _head(rig.hub) == hub_before


def test_pull_route_reloads_state_with_the_peer_prompt():
    """FR-1: POST /api/overlay/pull reloads the registry and answers the new state, so the Prompt
    Library lists the peer's prompt without a console restart; a later GET /api/state still does."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    _peer_push(rig, "prompts/peer.md", _PROMPT.format(name="peer-prompt", desc="from the peer", body="hi"),
               "peer adds a prompt")
    server = review.make_server(rig.reg, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def names(state):
            return {p.get("name") for p in state["prompts"]["prompts"]}

        with urllib.request.urlopen(base + "/api/state") as resp:
            assert "peer-prompt" not in names(json.loads(resp.read()))
        req = urllib.request.Request(base + "/api/overlay/pull", data=b"{}",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read())
        assert resp.status == 200 and data["ok"] is True, data
        assert "peer-prompt" in names(data["state"])
        with urllib.request.urlopen(base + "/api/state") as resp:
            assert "peer-prompt" in names(json.loads(resp.read()))
        with urllib.request.urlopen(base + "/api/overlay/status") as resp:
            status = json.loads(resp.read())
        assert status["ok"] and status["behind"] == 0 and status["changes"] == []
    finally:
        server.shutdown()
        server.server_close()


def test_pull_and_commit_refuse_while_an_op_runs():
    """FR-1: Pull and Commit take the console's one operation lock without waiting, so while a
    compile or deploy runs they answer 'an operation is already running' and change nothing."""
    if not _git_available():
        return
    from agentic import review
    rig = _rig()
    _dirty(rig, "prompts/mine.md", _PROMPT.format(name="mine", desc="d", body="b"))
    before = _head(rig.overlay)
    assert review._OPS_LOCK.acquire(blocking=False)
    try:
        assert review.overlay_pull(rig.reg) == {"ok": False, "error": "an operation is already running"}
        assert review.overlay_commit(rig.reg, "msg") == {"ok": False, "error": "an operation is already running"}
    finally:
        review._OPS_LOCK.release()
    assert _head(rig.overlay) == before and _head(rig.hub) != ""
    assert _porcelain(rig.overlay) != "", "the uncommitted change is untouched"
