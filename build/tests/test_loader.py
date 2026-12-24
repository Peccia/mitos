"""Loader, overlay, machine, project, and init tests."""
from __future__ import annotations

import sys
from pathlib import Path

from conftest import (
    REPO_ROOT, TEST_CONNECTION, reg, loader, planner, render, classify_output,
    _inbox, _temp_registry, _doc, _write_graph,
    _plant_candidate, _skill_meta, _full_windows_rig, _connected_rig, _sandbox_deploy,
    _git_available, _run_git, _make_overlay_hub, _clone_overlay, _seed_overlay,
    _identity_rig, _project_page, _identity_parts, commands, raises,
)

def test_registry_validates():
    assert reg.skills and reg.partials and reg.projects
    assert "gws" in reg.servers["servers"]


def test_roster_block_needs_a_resolvable_destination():
    from conftest import raises

    _, root = _temp_registry()
    targets = root / "registry/local/targets"
    targets.mkdir(parents=True, exist_ok=True)
    (targets / "test-roster.yaml").write_text(
        "target: test-roster\nproject_roster:\n  deploy_to_key: roster_root\n"
        "  fallback_key: projects_root\n", encoding="utf-8")
    profile = root / "machines/test-roster.yaml"
    declaration = "name: test-roster\nos: windows\ntargets: [test-roster]\n"
    profile.write_text(declaration + "paths: {projects_root: 'D:/Projects'}\n", encoding="utf-8")
    loader.load(root)
    profile.write_text(declaration, encoding="utf-8")
    with raises(loader.RegistryError) as error:
        loader.load(root)
    for source in ("paths.roster_root", "paths.projects_root", "default"):
        assert source in str(error.value)


def test_config_files_entries_are_validated():
    import yaml
    from conftest import raises

    _, root = _temp_registry()
    targets = root / "registry/local/targets"
    targets.mkdir(parents=True, exist_ok=True)
    (root / "machines/config-demo.yaml").write_text(
        "name: config-demo\nos: windows\ntargets: [config-demo]\n", encoding="utf-8")
    base = {"format": "toml", "filename": "settings.toml", "values": {"root": "~/Projects"},
            "default": "~/tool"}
    for patch, issue in (({"format": "ini"}, ".format"), ({"values": {}}, ".values"),
                         ({"merge": "false"}, ".merge"), ({"filename": "../bad"}, ".filename"),
                         ({"deploy_to_key": "missing"}, "has no destination")):
        entry = {**base, **patch}
        if issue == "has no destination":
            entry.pop("default")
        (targets / "config-demo.yaml").write_text(yaml.safe_dump(
            {"target": "config-demo", "config_files": [entry]}), encoding="utf-8")
        with raises(loader.RegistryError, match=issue):
            loader.load(root)


def test_ca_config_requires_a_declarative_key_and_destination():
    import yaml
    from conftest import raises

    _, root = _temp_registry()
    spec = root / "registry/local/targets/ca-demo.yaml"
    spec.parent.mkdir(parents=True, exist_ok=True)
    base = {"key": "tls.ca_file", "default": "~/.client/settings.json"}
    for block, issue in (
        ({"default": base["default"]}, "ca_config.key"),
        ({**base, "key": ["tls", "ca_file"]}, "ca_config.key"),
        ({**base, "key": "tls..ca_file"}, "ca_config.key"),
        ({"key": base["key"]}, "ca_config.deploy_to_key"),
        ({**base, "render": "old_renderer"}, "Replace 'render' with 'key'"),
        ({**base, "filename": "../settings.json"}, "ca_config.filename"),
        ({**base, "format": "ini"}, "ca_config.format"),
        ({**base, "drift_policy": "unknown"}, "ca_config.drift_policy"),
    ):
        spec.write_text(yaml.safe_dump({"target": "ca-demo", "ca_config": block}), encoding="utf-8")
        with raises(loader.RegistryError, match=issue):
            loader.load(root)


def test_core_registry_integrity():
    """Guard against man-in-the-middle tampering and unauthorized repo cloning.

    The public-track core must ship with no production endpoints, no sync hubs,
    and no external server URLs. All real addresses belong in registry/local/
    (gitignored). This prevents a compromised or cloned registry from silently
    routing agent traffic or overlay syncs to an attacker-controlled server.

    Agents are instructed (via the builder context Invariants) never to write
    directly into registry/. This test verifies those guard rules are present
    and that the structural guardrails in the core remain intact.
    """
    import tempfile, shutil
    tmp = Path(tempfile.mkdtemp(prefix="ae-integrity-"))
    for d in ("registry", "connections", "targets", "machines"):
        ignore = shutil.ignore_patterns("local") if d == "registry" else None
        shutil.copytree(REPO_ROOT / d, tmp / d, ignore=ignore)
    core_reg = loader.load(tmp)

    # 1. All MCP server URLs must be localhost — no production/LAN addresses in core.
    #    Real endpoints belong in registry/local/connections/servers.yaml.
    for name, server in (core_reg.servers.get("servers") or {}).items():
        url = server.get("url", "")
        if url:
            assert "localhost" in url, (
                f"server {name!r}: core must not ship production URLs; got {url!r} — "
                f"put real addresses in registry/local/connections/servers.yaml")
        for machine_name, override_url in (server.get("urls") or {}).items():
            assert "localhost" in override_url, (
                f"server {name!r} machine-url for {machine_name!r}: "
                f"got {override_url!r} — LAN overrides belong in registry/local/")

    # 2. core ships no MCP server at all — so none can be hosted by a machine hardcoded into
    #    the core. Servers are defined in registry/local/connections/servers.yaml.
    assert not (core_reg.servers.get("servers") or {}), (
        "core must ship no default server; define yours in registry/local/connections/servers.yaml")

    # 3. No machine may have a sync hub in the public core.
    #    sync.git.hub routes private overlay data to an external repo — if set in the
    #    core and committed, any clone of this repo could receive your private context.
    for name, machine in core_reg.machines.items():
        hub = ((machine.get("sync") or {}).get("git") or {}).get("hub", "")
        assert not hub, (
            f"machine {name!r}: sync.git.hub found in public-track core — "
            f"move it to registry/local/machines/ to prevent overlay data leaking "
            f"to unauthorized repos")

    # 4. The partial that compiles into this repo's own AGENTS.md must carry the
    #    write-guard Invariants. That artifact is what an agent working IN this repo
    #    reads, so its absence would let an impostor AGENTS.md instruct agents without
    #    the repo-write prohibition and inbox-only proposal rule.
    #    Bound to selfdoc.SOURCE rather than a hardcoded path so the guard follows the
    #    artifact's source wherever it moves (it was context.builder until the project
    #    node and the repo artifact were split onto separate partials).
    from agentic import selfdoc
    repo_ctx_key = selfdoc.SOURCE.relative_to(selfdoc.REPO_ROOT / "registry").as_posix()
    assert repo_ctx_key in core_reg.partials, (
        f"selfdoc source partial {repo_ctx_key!r} missing from the core registry — "
        f"this repo's AGENTS.md cannot be compiled and write-guard Invariants are absent")
    builder_body = core_reg.partials[repo_ctx_key].body
    assert "Invariants" in builder_body, (
        "the repo's builder context is missing the Invariants section — possible tampering; "
        "agents would operate without structural guardrails")
    assert "Never write into" in builder_body, (
        "the repo's builder context is missing the registry write-guard rule — possible "
        "tampering; agents and humans could bypass the inbox and modify the registry directly")

    # The mitos project node must still resolve its own prose partial — separate file,
    # separate job (orientation + document map), but a missing one means no node at all.
    builder_rel = (core_reg.projects.get("mitos") or {}).get("context", {}).get("builder", "")
    assert builder_rel, "mitos project missing context.builder — project node cannot be generated"
    assert builder_rel.removeprefix("registry/") in core_reg.partials, (
        f"mitos context.builder partial {builder_rel!r} missing from registry")

def test_inbox_dir_resolves_under_overlay_not_repo_root():
    # inbox_dir points into registry/local/ (syncs with mitos-local overlay), not at
    # the repo root — private state must never land in the public-track repo.
    from agentic.loader import inbox_dir
    treg, tmp = _temp_registry()
    assert inbox_dir(treg) == treg.root / "registry" / "local" / "inbox"
    assert inbox_dir(treg, tmp / "sandbox") == tmp / "sandbox" / "registry" / "local" / "inbox"
    assert inbox_dir(treg) == _inbox(treg.root)

def test_env_planned_only_for_hosting_machines():
    # the neutral public core ships no server, so no machine hosts one — a user defines one and
    # sets which machine runs it in their overlay. With no host, no env output is planned
    # anywhere. Use a clean temp copy without local overlay or _temp_registry()'s test double.
    import tempfile, shutil
    tmp = Path(tempfile.mkdtemp(prefix="ae-env-"))
    for d in ("registry", "connections", "targets", "machines"):
        ignore = shutil.ignore_patterns("local") if d == "registry" else None
        shutil.copytree(REPO_ROOT / d, tmp / d, ignore=ignore)
    core_reg = loader.load(tmp)
    assert core_reg.servers["servers"] == {}
    for machine in ("example-windows", "example-linux"):
        assert not [o for o in planner.plan_machine(core_reg, machine) if o.kind == "env"]

def test_materialize_env_merges_overlay():
    from dataclasses import replace as _replace

    from agentic.commands import _materialize_env
    tmpl = (TEST_CONNECTION / "env/gws.env.example").read_text(encoding="utf-8")
    base = planner.Output(target="env", kind="env", deploy_path="~/x/.env",
                          dist_rel="env/x.env", content=tmpl, drift_policy="protect",
                          lane="connections")
    # no overlay configured → template passes through
    assert "WORKSPACE_MCP_PORT=8000" in _materialize_env(reg, base).content
    # overlay (in gitignored .local/) wins over template values
    tmp_overlay = REPO_ROOT / ".local" / "test-tmp-overlay.env"
    tmp_overlay.parent.mkdir(exist_ok=True)  # .local/ is gitignored — absent on fresh checkouts
    tmp_overlay.write_text("WORKSPACE_MCP_PORT=9999\n", encoding="utf-8")
    try:
        merged = _materialize_env(
            reg, _replace(base, env_local=".local/test-tmp-overlay.env")).content
        assert "WORKSPACE_MCP_PORT=9999" in merged
        assert "WORKSPACE_MCP_PORT=8000" not in merged
    finally:
        tmp_overlay.unlink()

def test_local_path_resolution():
    from agentic.loader import RegistryError, resolve_local_path
    win = {"paths": {"projects_root": "C:/Projects"}}
    # relative dir resolves against the machine's projects_root (per-PC drive letters)
    assert resolve_local_path("example-windows", win, "example-project") == \
        "C:/Projects/example-project"
    # absolute forms pass through untouched: drive-letter, ~, /
    assert resolve_local_path("example-windows", win, "C:/Elsewhere/x") == "C:/Elsewhere/x"
    assert resolve_local_path("example-linux", {}, "~/Projects/x") == "~/Projects/x"
    assert resolve_local_path("example-linux", {}, "/srv/x") == "/srv/x"
    # relative without a projects_root fails loudly at validation time
    try:
        resolve_local_path("bare-box", {}, "some-project")
        raise AssertionError("expected RegistryError")
    except RegistryError:
        pass

def test_resolved_project_paths_unchanged():
    # the manifests' relative entries must land exactly where the absolute ones did;
    # uses only example-project (core registry, no overlay dependency)
    rig = _full_windows_rig()
    assert planner._local(rig, "example-windows", rig.projects["example-project"]) == (
        "C:/Projects/example-project")

def test_per_machine_server_url():
    # the neutral core ships gws at localhost with no per-machine overrides (urls: {}).
    # Use a temp registry (no registry/local/) so a user's LAN overlay doesn't bleed in.
    treg, _ = _temp_registry()
    assert treg.servers["servers"]["gws"]["urls"] == {}
    treg.machines["example-windows"]["document_store"] = "gws"    # the shipped example wires none
    win = planner.plan_machine(treg, "example-windows")
    mcp_cfg = next(o for o in win if o.deploy_path.endswith("mcp_config.json"))
    assert "http://localhost:8000/mcp" in mcp_cfg.content
    # rig has document_store="gws" and targets ["overlay-harness", "context-tree"]
    rig_plan = planner.plan_machine(treg, "rig")
    mcp_json = next(o for o in rig_plan if o.deploy_path.endswith("mcp.json"))
    assert "http://localhost:8000/mcp" in mcp_json.content

    treg.servers["servers"]["gws"]["urls"] = {"rig": "https://alternate.test/mcp"}
    assert planner.wired_servers(treg, "rig")[0]["gws"]["url"] == "https://alternate.test/mcp"
    assert planner.wired_servers(treg, "example-windows")[0]["gws"]["url"] == "http://localhost:8000/mcp"


def test_server_ca_cert_validation():
    import yaml
    from conftest import TEST_CA_PEM, raises

    _, root = _temp_registry()
    connection = root / "registry/local/connections"
    connection.mkdir(parents=True, exist_ok=True)
    cert = connection / "fixture-ca.pem"
    valid = TEST_CA_PEM
    relative = cert.relative_to(root).as_posix()
    server = {"url": "https://fixture.test/mcp", "ca_cert": relative}
    declaration = connection / "servers.yaml"

    def load(spec):
        declaration.write_text(yaml.safe_dump({"servers": {"fixture": spec}}), encoding="utf-8")
        return loader.load(root)

    cert.write_text(valid + "\n" + valid, encoding="ascii")
    assert load(server).servers["servers"]["fixture"]["ca_cert"] == relative

    outside = root / "fixture-ca.pem"
    outside.write_text(valid, encoding="ascii")
    for spec, reason in (
        ({"command": "fixture", "ca_cert": relative}, "requires HTTPS"),
        ({**server, "ca_cert": 1}, "non-empty file path"),
        ({**server, "ca_cert": " "}, "non-empty file path"),
        ({**server, "ca_cert": "registry/local/missing.pem"}, "readable PEM"),
        ({**server, "ca_cert": str(cert)}, "relative path"),
        ({**server, "ca_cert": "C:/fixture-ca.pem"}, "relative path"),
        ({**server, "ca_cert": "fixture-ca.pem"}, "relative path"),
        ({**server, "ca_cert": "registry/local/../../fixture-ca.pem"}, "relative path"),
        ({**server, "url": "http://fixture.test/mcp"}, "requires HTTPS"),
        ({**server, "urls": {"rig": "http://alternate.test/mcp"}}, "requires HTTPS"),
    ):
        with raises(loader.RegistryError) as error:
            load(spec)
        message = str(error.value)
        assert "servers.fixture: ca_cert" in message and reason in message
        if isinstance(spec["ca_cert"], str) and spec["ca_cert"].strip():
            assert repr(spec["ca_cert"]) in message

    for contents in ("private-content-marker",
                     valid + "-----BEGIN PRIVATE KEY-----\nprivate-content-marker\n-----END PRIVATE KEY-----",
                     "-----BEGIN CERTIFICATE-----\nYWJj\n-----END CERTIFICATE-----"):
        cert.write_text(contents, encoding="ascii")
        with raises(loader.RegistryError) as error:
            load(server)
        message = str(error.value)
        assert "servers.fixture: ca_cert" in message and relative in message
        assert "private-content-marker" not in message and "YWJj" not in message


def test_retired_user_keys_warn_naming_the_line():
    """user.yaml key 'default_deliverables' was retired in M6.
    If present, loader emits a warning naming the file and the line number to delete.
    Unknown keys still raise RegistryError."""
    from agentic.loader import RegistryError
    _treg, tmp = _temp_registry()
    user_file = tmp / "registry" / "user.yaml"
    user_file.write_text("given_name: User\ndefault_deliverables:\n  - tests\n", encoding="utf-8")
    loaded = loader.load(tmp)
    assert any("default_deliverables" in w and "line 2" in w for w in loaded.warnings)

    # An unknown non-retired key raises RegistryError
    user_file.write_text("given_name: User\nbogus_key: val\n", encoding="utf-8")
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError for unknown key")
    except RegistryError as e:
        assert "bogus_key" in str(e)


def test_path_validation_control_characters():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects\x07"
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError due to control character")
    except RegistryError as e:
        assert "contains invalid/garbled characters" in str(e)


def test_retired_agentic_context_root_key_is_refused():
    """The reference-tree lane (`agentic_context_root`) is retired: a leftover key stops the
    load and names `context_root` as the replacement, rather than silently deploying nothing."""
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["paths"]["agentic_context_root"] = "C:/ContextTree"
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for the retired agentic_context_root key")
    except RegistryError as e:
        assert "'agentic_context_root' is retired" in str(e) and "context_root" in str(e)



def test_context_tree_valid():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["context_tree"] = "ContextTree"
    _validate(rig)  # must not raise

def test_context_tree_rejects_path_separators():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["context_tree"] = "sub/dir"
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for path-like context_tree")
    except RegistryError as e:
        assert "must be a single directory name" in str(e)

def test_context_tree_rejects_empty():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["context_tree"] = "   "
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for empty context_tree")
    except RegistryError as e:
        assert "must be a non-empty string" in str(e)

def test_context_tree_collides_with_repo_checkout_dir():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "git@github.com:example/ContextTree.git"
    rig.projects["example-project"]["context_tree"] = "ContextTree"
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for context_tree/repo checkout collision")
    except RegistryError as e:
        assert "collides with the checkout dir of repo" in str(e)

def test_renamed_keys_fail_naming_the_new_key():
    """TEST-14: Renamed keys/targets fail validation naming the new key explicitly."""
    import copy
    from agentic.loader import _validate, RegistryError

    # 1. assistant_root in machine paths -> 'context_root'
    rig1 = copy.deepcopy(reg)
    rig1.machines["example-linux"]["paths"]["assistant_root"] = "~/ContextTree"
    try:
        _validate(rig1)
        raise AssertionError("expected RegistryError for assistant_root")
    except RegistryError as e:
        assert "assistant_root" in str(e) and "context_root" in str(e)

    # 2. agentic_tree in project -> 'context_tree'
    rig2 = copy.deepcopy(reg)
    rig2.projects["example-project"]["agentic_tree"] = "ContextTree"
    try:
        _validate(rig2)
        raise AssertionError("expected RegistryError for agentic_tree")
    except RegistryError as e:
        assert "agentic_tree" in str(e) and "context_tree" in str(e)

    # 3. agents-md in machine targets -> 'context-tree'
    rig3 = copy.deepcopy(reg)
    rig3.machines["example-linux"]["targets"] = ["overlay-harness", "agents-md"]
    try:
        _validate(rig3)
        raise AssertionError("expected RegistryError for agents-md machine target")
    except RegistryError as e:
        assert "agents-md" in str(e) and "context-tree" in str(e)

    # 4. agents-md in partial audience -> 'context-tree'
    rig4 = copy.deepcopy(reg)
    p = next(iter(rig4.partials.values()))
    p.audience.append("agents-md")
    try:
        _validate(rig4)
        raise AssertionError("expected RegistryError for agents-md in audience")
    except RegistryError as e:
        assert "agents-md" in str(e) and "context-tree" in str(e)

def test_repo_branches_validates_against_checkout_basenames():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "git@github.com:example/thing.git"
    # a branch keyed by a basename that isn't one of the project's repos → loud error
    rig.projects["example-project"]["repo_branches"] = {"nope": "main"}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for unknown repo_branches key")
    except RegistryError as e:
        assert "does not match any 'repo' checkout basename" in str(e)
    # a valid basename + a non-empty branch validates cleanly
    rig.projects["example-project"]["repo_branches"] = {"thing": "develop"}
    _validate(rig)
    # an empty branch value is rejected
    rig.projects["example-project"]["repo_branches"] = {"thing": ""}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for empty branch")
    except RegistryError as e:
        assert "must be a non-empty string" in str(e)

def test_repo_branches_threads_into_clonespec():
    import copy
    from agentic.planner import plan_clones
    rig = copy.deepcopy(reg)
    rig.projects["mitos"]["repo_branches"] = {"mitos": "release/0.1.4"}
    spec = next(c for c in plan_clones(rig, "example-linux") if c.slug == "mitos")
    assert spec.branch == "release/0.1.4"
    # a project without a repo_branches entry carries an empty branch (its default)
    rig.projects["mitos"].pop("repo_branches")
    spec = next(c for c in plan_clones(rig, "example-linux") if c.slug == "mitos")
    assert spec.branch == ""

def test_repo_ssh_keys_validates_against_checkout_basenames():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "git@github.com:example/thing.git"
    # a key keyed by a basename that isn't one of the project's repos → loud error
    rig.projects["example-project"]["repo_ssh_keys"] = {"nope": "id_github_thing"}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for unknown repo_ssh_keys key")
    except RegistryError as e:
        assert "does not match any 'repo' checkout basename" in str(e)
    # a valid basename + a non-empty key name validates cleanly
    rig.projects["example-project"]["repo_ssh_keys"] = {"thing": "id_github_thing"}
    _validate(rig)
    # an empty key value is rejected
    rig.projects["example-project"]["repo_ssh_keys"] = {"thing": ""}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for empty ssh key")
    except RegistryError as e:
        assert "must be a non-empty string" in str(e)

def test_repo_ssh_keys_threads_into_clonespec():
    import copy
    from agentic.planner import plan_clones
    rig = copy.deepcopy(reg)
    rig.projects["mitos"]["repo_ssh_keys"] = {"mitos": "id_github_mitos"}
    spec = next(c for c in plan_clones(rig, "example-linux") if c.slug == "mitos")
    assert spec.ssh_key == "id_github_mitos"
    # a project without a repo_ssh_keys entry carries an empty key (ambient default identity)
    rig.projects["mitos"].pop("repo_ssh_keys")
    spec = next(c for c in plan_clones(rig, "example-linux") if c.slug == "mitos")
    assert spec.ssh_key == ""

def test_git_clone_pins_core_ssh_command_for_the_chosen_key():
    """`_git_clone` passes `-c core.sshCommand=...` on the clone itself (so the network call
    authenticates with the right key) and persists it on the checkout afterwards (so later
    pulls, including a bare cron `git pull`, keep using it without mitos re-stating it)."""
    import tempfile
    from agentic import commands
    git_clone = commands._real_git_clone
    calls: list[list[str]] = []

    def fake_git(args, cwd=None, timeout=600):
        calls.append(args)
        return 0, "", ""

    tmp = Path(tempfile.mkdtemp(prefix="ae-sshkey-"))
    dest = tmp / "y"
    # a real file so the ssh-key-exists preflight check passes and the clone actually proceeds
    key_file = tmp / "id_github_y"
    key_file.write_text("fake key", encoding="utf-8")
    orig = commands._git
    try:
        commands._git = fake_git
        rc, err = git_clone("git@github.com:x/y.git", dest, ssh_key=str(key_file))
        assert rc == 0 and err == ""
        clone_call = calls[0]
        assert clone_call[0] == "-c" and "core.sshCommand=" in clone_call[1]
        assert key_file.as_posix() in clone_call[1]
        assert "clone" in clone_call
        # persisted onto the checkout for future pulls
        config_call = calls[-1]
        assert config_call[:2] == ["config", "core.sshCommand"]
    finally:
        commands._git = orig

def test_git_clone_reports_missing_key_file_without_touching_the_network():
    """A `repo_ssh_keys:` entry naming a file this machine doesn't have fails fast with a
    named path — never git's cryptic 'Permission denied (publickey)' / '...and the repository
    exists.' after a real network round-trip."""
    import tempfile
    from agentic import commands
    git_clone = commands._real_git_clone
    calls: list[list[str]] = []

    def fake_git(args, cwd=None, timeout=600):
        calls.append(args)
        return 0, "", ""

    dest = Path(tempfile.mkdtemp(prefix="ae-sshkey-")) / "y"
    orig = commands._git
    try:
        commands._git = fake_git
        rc, err = git_clone("git@github.com:x/y.git", dest,
                            ssh_key="definitely-not-a-real-key-9d3f1a")
        assert rc != 0
        assert "ssh key not found" in err and ".ssh" in err
        assert calls == []   # no git invocation at all — failed before touching the network
    finally:
        commands._git = orig

def test_git_pull_reconciles_ssh_key_before_fetching():
    """`_git_pull` reconciles the checkout's `core.sshCommand` with `repo_ssh_keys:` before any
    fetch, so a key changed (or removed) in the manifest takes effect on the very next deploy."""
    import tempfile
    from agentic import commands
    git_pull = commands._real_git_pull
    calls: list[list[str]] = []

    def fake_git(args, cwd=None, timeout=600):
        calls.append(args)
        if args[:1] == ["status"]:
            return 0, "", ""
        if args[:1] == ["symbolic-ref"]:
            return 0, "main", ""
        if args[:1] == ["rev-parse"]:
            return 0, "origin/main", ""
        return 0, "", ""

    # a real file so the ssh-key-exists check passes and the pull actually proceeds
    key_file = Path(tempfile.mkdtemp(prefix="ae-sshkey-")) / "id_github_mitos"
    key_file.write_text("fake key", encoding="utf-8")
    orig = commands._git
    try:
        commands._git = fake_git
        outcome, detail = git_pull(Path("x"), "main", str(key_file))
        assert outcome == "pulled"
        assert calls[0][:2] == ["config", "core.sshCommand"]
        assert key_file.as_posix() in calls[0][2]
        # no key configured → the checkout's core.sshCommand is cleared, not left stale
        commands._git = fake_git
        calls.clear()
        git_pull(Path("x"), "main", "")
        assert calls[0] == ["config", "--unset", "core.sshCommand"]
    finally:
        commands._git = orig

def test_git_pull_is_fast_forward_only_and_nondestructive():
    """_git_pull refuses to touch a dirty or diverged checkout — it only ever fast-forwards
    a clean, tracking branch. Driven by a stubbed `_git` so no real repo is needed."""
    from agentic import commands
    git_pull = commands._real_git_pull   # the real impl (conftest stubs the module attr)
    calls: list[list[str]] = []

    def make_git(status="", branch="main", upstream_ok=True, ff_ok=True):
        def _git(args, cwd=None, timeout=600):
            calls.append(args)
            if args[:1] == ["status"]:
                return 0, status, ""
            if args[:1] == ["symbolic-ref"]:
                return (0, branch, "") if branch else (1, "", "detached")
            if args[:1] == ["rev-parse"]:
                return (0, "origin/main", "") if upstream_ok else (1, "", "no upstream")
            if args[:1] == ["fetch"]:
                return 0, "", ""
            if args[:1] == ["merge"]:
                return (0, "", "") if ff_ok else (1, "", "not ff")
            return 0, "", ""
        return _git

    orig = commands._git
    try:
        commands._git = make_git(status=" M file.py")     # dirty tree
        assert git_pull(Path("x"))[0] == "skipped"
        commands._git = make_git(branch="")               # detached HEAD
        assert git_pull(Path("x"))[0] == "skipped"
        commands._git = make_git(branch="feature")        # wrong branch vs manifest
        assert git_pull(Path("x"), "main")[0] == "skipped"
        commands._git = make_git(upstream_ok=False)       # no upstream
        assert git_pull(Path("x"))[0] == "skipped"
        commands._git = make_git(ff_ok=False)             # diverged — cannot ff
        assert git_pull(Path("x"))[0] == "skipped"
        commands._git = make_git()                        # clean, tracking, ff-able
        outcome, detail = git_pull(Path("x"), "main")
        assert outcome == "pulled" and detail == "main"
        # a fast-forward run never issues a destructive verb
        flat = [a for c in calls for a in c]
        assert "reset" not in flat and "checkout" not in flat and "stash" not in flat
    finally:
        commands._git = orig

def test_planner_output_path_collision():
    import copy
    from agentic import planner
    from agentic.loader import RegistryError, Skill
    rig = copy.deepcopy(reg)
    # inject a second skill targeting antigravity to force a collision
    rig.skills["mock-skill"] = Skill(name="mock-skill", rel="skills/mock-skill/SKILL.md", frontmatter={"targets": ["antigravity"]}, body="")
    rig.machines["example-windows"]["paths"]["antigravity_skills"] = "C:/AntigravityPrompts"
    rig.targets["antigravity"]["skills"]["subdir"] = "AGENTS.md"
    try:
        planner.plan_machine(rig, "example-windows")
        raise AssertionError("expected RegistryError due to duplicate output path")
    except RegistryError as e:
        assert "output path collision on" in str(e)
        assert "Target 'antigravity'" in str(e)

def test_filter_prior_by_machine_paths():
    from agentic.commands import _filter_prior_by_machine_paths
    import copy
    rig = copy.deepcopy(reg)

    # Configure path keys
    rig.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    rig.machines["example-windows"]["paths"]["antigravity_config"] = "~/.gemini/config"

    prior = {
        "C:/Projects/mitos/CLAUDE.md": {"deployed_hash": "h1"},
        "~/.gemini/config/mcp_config.json": {"deployed_hash": "h2"},
        "D:/Projects/mitos/CLAUDE.md": {"deployed_hash": "h3"},  # stale drive
        "/etc/somewhere/else": {"deployed_hash": "h4"}                       # stale absolute path
    }

    filtered = _filter_prior_by_machine_paths(rig, "example-windows", prior)

    assert "C:/Projects/mitos/CLAUDE.md" in filtered
    assert "~/.gemini/config/mcp_config.json" in filtered
    assert "D:/Projects/mitos/CLAUDE.md" not in filtered
    assert "/etc/somewhere/else" not in filtered

def test_overlay_precedence_last_layer_wins():
    # registry/local/ overlays the core with a documented last-layer-wins contract
    treg, tmp = _temp_registry()
    local = tmp / "registry" / "local"
    (local / "identity").mkdir(parents=True)
    (local / "identity" / "comms-style.md").write_text(           # override same-key core
        "---\naudience: [overlay-harness]\n---\nOVERLAY comms rules\n", encoding="utf-8")
    (local / "skills" / "extra").mkdir(parents=True)              # add a new local skill
    (local / "skills" / "extra" / "SKILL.md").write_text(
        "---\nname: extra\ndescription: d\ntargets: [overlay-harness]\ncategory: productivity\n---\n"
        "body\n", encoding="utf-8")
    (local / "projects").mkdir(parents=True)                     # add a new local project
    (local / "projects" / "zeta.yaml").write_text(
        "slug: zeta\nname: Zeta\nstage: build\n", encoding="utf-8")
    reg2 = loader.load(tmp)
    # local replaced the same-key core partial; its rel points back into the overlay so an
    # adopt would route there, not into the core
    assert "OVERLAY comms rules" in reg2.partials["identity/comms-style.md"].body
    assert reg2.partials["identity/comms-style.md"].rel == "local/identity/comms-style.md"
    # new local key added; core-only keys remain untouched
    assert "extra" in reg2.skills and reg2.skills["extra"].rel == "local/skills/extra/SKILL.md"
    assert "gws" in reg2.skills                                   # core-only skill remains
    assert "zeta" in reg2.projects                               # new local project added
    assert reg2.partials["identity/who-i-am.md"].rel == "identity/who-i-am.md"  # untouched

def test_scaffold_machine_use_cases_gate_orgs_and_agents_md():
    """scaffold_machine writes a registry/local/machines/<name>.yaml whose `targets:` list
    matches the chosen use case."""
    from agentic import init as initmod

    for use_case, expected_targets in initmod.MACHINE_USE_CASES.items():
        treg, tmp = _temp_registry()
        written = initmod.scaffold_machine(tmp, name="box", os_name="windows",
                                           use_case=use_case)
        assert written == "local/machines/box.yaml"
        profile_path = tmp / "registry" / "local" / "machines" / "box.yaml"
        assert profile_path.exists()
        reg2 = loader.load(tmp)
        assert reg2.machines["box"]["targets"] == expected_targets
        outputs = planner.plan_machine(reg2, "box")
        skill_paths = [o.deploy_path for o in outputs if "SKILL.md" in o.deploy_path]
        assert not any("org-" in p for p in skill_paths)

def test_scaffold_machine_never_clobbers_existing_profile():
    from agentic import init as initmod
    treg, tmp = _temp_registry()
    written = initmod.scaffold_machine(tmp, name="box", os_name="linux",
                                       use_case="workstation")
    assert written == "local/machines/box.yaml"
    original = (tmp / "registry/local/machines/box.yaml").read_text(encoding="utf-8")
    again = initmod.scaffold_machine(tmp, name="box", os_name="linux", use_case="coding")
    assert again is None
    assert (tmp / "registry/local/machines/box.yaml").read_text(encoding="utf-8") == original
    forced = initmod.scaffold_machine(tmp, name="box", os_name="linux",
                                      use_case="coding", overwrite=True)
    assert forced == "local/machines/box.yaml"
    assert "antigravity" in (tmp / "registry/local/machines/box.yaml").read_text(encoding="utf-8")

def test_scaffold_machine_rejects_unknown_use_case():
    from agentic import init as initmod
    treg, tmp = _temp_registry()
    try:
        initmod.scaffold_machine(tmp, name="box", os_name="linux", use_case="no-such")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass

def test_scaffold_machine_accepts_any_coding_harness_subset():
    """The presets are a wizard convenience, not the set of legal machines: ANY non-empty
    subset of the coding harnesses scaffolds a profile that loads, validates, and plans.
    The regression this guards is `mitos init` offering Claude Code as the only
    single-harness option — an Antigravity-only or Claude-Desktop-only box was always
    legal, nobody had just written down the preset."""
    import itertools

    from agentic import init as initmod

    harnesses = list(initmod.CODING_TARGETS)
    assert set(harnesses) == {"claude-code", "codex", "antigravity", "claude-app"}
    for size in range(1, len(harnesses) + 1):
        for combo in itertools.combinations(harnesses, size):
            treg, tmp = _temp_registry()
            written = initmod.scaffold_machine(tmp, name="box", os_name="windows",
                                               targets=list(combo))
            assert written == "local/machines/box.yaml"
            reg2 = loader.load(tmp)          # loader._validate runs inside load()
            assert set(reg2.machines["box"]["targets"]) == set(combo)
            planner.plan_machine(reg2, "box")
            # the paths block is the UNION of what those targets need — no more, no less
            expected = {k for t in combo for k in initmod._TARGET_PATH_KEYS[t]}
            assert set(reg2.machines["box"]["paths"]) == expected, combo
            # a coding-harness machine never carries the agentic tree or an org skill
            assert "context-tree" not in reg2.machines["box"]["targets"]

def test_scaffold_machine_rejects_illegal_target_sets():
    from agentic import init as initmod
    bad = (
        {"targets": ["agents-md"]},                    # renamed target
        {"targets": []},                               # nothing to deploy
        {"targets": ["no-such-tool"]},
        {},                                            # neither use_case nor targets
        {"use_case": "coding", "targets": ["claude-code"]},   # both
    )
    for kwargs in bad:
        treg, tmp = _temp_registry()
        try:
            initmod.scaffold_machine(tmp, name="box", os_name="linux", **kwargs)
            raise AssertionError(f"expected ValueError for {kwargs}")
        except ValueError:
            pass
        assert not (tmp / "registry/local/machines/box.yaml").exists(), \
            f"{kwargs}: refused, but still wrote a profile"

def test_scaffold_machine_document_store_is_asked_not_assumed(tmp_path):
    """`document_store:` is written only when the user names a store. Omitting it is the
    honest state for a box whose server isn't running — and it is the one signal every
    connection-bound output is gated on, so a wrong default silently deploys MCP wiring
    and `requires_server:` skills for a connection the user never had."""
    import shutil
    from agentic import init as initmod

    shutil.copytree(REPO_ROOT / "connections", tmp_path / "connections")
    assert initmod.known_servers(tmp_path) == []         # core ships no default server

    treg, tmp = _temp_registry()
    assert initmod.known_servers(tmp) == ["gws"]         # the choices are read, not hardcoded
    initmod.scaffold_machine(tmp, name="box", os_name="windows", targets=["claude-code"])
    reg2 = loader.load(tmp)
    assert "document_store" not in reg2.machines["box"]
    assert not [o for o in planner.plan_machine(reg2, "box") if o.lane == "connections"]

    treg2, tmp2 = _temp_registry()
    initmod.scaffold_machine(tmp2, name="box", os_name="windows",
                             targets=["claude-code"], document_store="gws")
    reg3 = loader.load(tmp2)
    assert reg3.machines["box"]["document_store"] == "gws"

def test_init_fresh_scaffold_runs_to_completion(tmp_path, monkeypatch):
    """`mitos init` → [1] answers every question and writes a machine profile. Guards the
    path end to end: it once referenced variables that no longer existed and crashed with a
    NameError after the user had answered everything."""
    import mitos
    from agentic import init as initmod
    answers = iter(["Ada", "Lovelace", "", "ada@example.com", "",   # identity
                    "0",                                             # no document store
                    "1",                                             # first coding harness
                    "n",                                             # no context tree
                    "box", "windows"])                               # machine name, OS
    monkeypatch.setattr(mitos, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(mitos, "_ask", lambda prompt: next(answers))
    assert mitos._init_scaffold_fresh(initmod, has_local=False) == 0
    profile = tmp_path / "registry" / "local" / "machines" / "box.yaml"
    assert profile.is_file()
    assert "targets: [" + next(iter(initmod.CODING_TARGETS)) in profile.read_text(encoding="utf-8")


def test_example_project_suppressed_when_overlay_projects_exist():
    """An `example: true` sample steps aside once overlay projects exist — on every machine
    that hosts the context tree, and in the clone plan beside it."""
    rig = _full_windows_rig()
    # Inject a local project and its graph to trigger example project suppression hermetically
    rig.projects["apdict"] = {"name": "Apdict", "slug": "apdict", "_is_local": True, "local_path": {"example-windows": "apdict"}}
    from agentic.graph import ProjectGraph
    rig.graphs["apdict"] = ProjectGraph(slug="apdict", name="Apdict", description="test description", documents=[], efforts=[], path=None)
    outs = planner.plan_machine(rig, "example-windows")
    tree_paths = [o.deploy_path for o in outs if o.target == "context-tree"]
    assert not any("Example Project" in p for p in tree_paths), (
        "Example Project tree node appeared despite overlay projects being present")
    # context tree on the other example machine: "Example Project" folder must not be emitted
    assistant_paths = [o.deploy_path for o in planner.plan_machine(rig, "example-linux")
                       if o.target == "context-tree"]
    assert not any("Example Project" in p for p in assistant_paths), (
        "Example Project assistant-tree entry leaked despite overlay projects being present")
    # the suppression helper reports exactly the example slug
    assert planner._suppressed_examples(rig) == {"example-project"}

def test_example_project_rendered_on_fresh_clone():
    """With no overlay projects (_temp_registry excludes registry/local/), the example sample
    renders — the quick-start fallback must remain intact in both trees."""
    treg, tmp = _temp_registry()
    # no overlay projects → nothing suppressed
    assert treg.projects["example-project"].get("example") is True
    assert planner._suppressed_examples(treg) == set()
    # the assistant tree (rig target = context-tree) still emits the Example Project entry
    assistant_paths = [o.deploy_path for o in planner.plan_machine(treg, "rig")]
    assert any("Example Project" in p for p in assistant_paths)

def test_overlay_machines_and_connections_precedence():
    # the Mitos overlay also covers machine profiles and server connections (last-layer-wins),
    # so private hostnames/IPs and LAN server URLs stay out of the public core.
    import yaml as _y
    treg, tmp = _temp_registry()
    local = tmp / "registry" / "local"
    (local / "machines").mkdir(parents=True, exist_ok=True)
    # override an existing machine's paths, and add a brand-new private machine
    (local / "machines" / "example-windows.yaml").write_text(
        "name: example-windows\nos: windows\ntargets: [claude-code]\n"
        'paths:\n  projects_root: "D:/Private"\n', encoding="utf-8")
    (local / "machines" / "home-server.yaml").write_text(
        "name: home-server\nos: linux\ntargets: [overlay-harness, context-tree]\n"
        'paths:\n  context_root: "~/ContextTree"\n',
        encoding="utf-8")
    # override the gws server URL with a private LAN address (synthetic, not real)
    (local / "connections").mkdir(parents=True, exist_ok=True)
    core_servers = _y.safe_load(
        (tmp / "connections" / "servers.yaml").read_text(encoding="utf-8"))
    core_servers["servers"]["gws"]["url"] = "http://10.0.0.1:8000/mcp"
    (local / "connections" / "servers.yaml").write_text(
        _y.safe_dump(core_servers), encoding="utf-8")

    reg2 = loader.load(tmp)
    assert reg2.machines["example-windows"]["paths"]["projects_root"] == "D:/Private"  # overridden
    assert "home-server" in reg2.machines                                              # added
    assert "example-linux" in reg2.machines                                            # core-only remains
    assert reg2.servers["servers"]["gws"]["url"] == "http://10.0.0.1:8000/mcp"        # overridden

def test_accept_routes_overlay_content_into_local_not_core():
    # updating your personal moat: a candidate for a partial that the overlay overrides
    # must route the accepted edit into registry/local/, leaving the public core untouched.
    from agentic import review
    treg, tmp = _temp_registry()
    overlay = tmp / "registry" / "local" / "identity"
    overlay.mkdir(parents=True, exist_ok=True)
    (overlay / "comms-style.md").write_text(
        "---\naudience: [overlay-harness]\n---\nOVERLAY body line\n", encoding="utf-8")
    treg = loader.load(tmp)
    assert treg.partials["identity/comms-style.md"].rel == "local/identity/comms-style.md"

    meta = {"registry_path": "identity/comms-style.md", "kind": "drift",
            "source": {"machine": "rig", "tool": "overlay-harness"}, "base_hash": "",
            "deploy_path": "", "sources": ["identity/comms-style.md"],
            "captured_at": "t", "note": "n"}
    _plant_candidate(tmp, "t1--rig--comms", meta, "comms-style.md",
                     "OVERLAY body line\n\n## Personal tweak\nmine\n")
    out = review.decide(treg, "t1--rig--comms", "accept", "")
    assert out["ok"] and out["changed"] == ["local/identity/comms-style.md"]   # overlay, not core
    assert "## Personal tweak" in (tmp / "registry/local/identity/comms-style.md").read_text(
        encoding="utf-8")
    assert "## Personal tweak" not in (tmp / "registry/identity/comms-style.md").read_text(
        encoding="utf-8")   # public core untouched

def test_compile_skips_example_templates_once_a_real_machine_exists():
    import copy

    from agentic.commands import cmd_compile
    tmp = Path(__import__("tempfile").mkdtemp(prefix="ae-compile-ex-"))
    # only example machines (a fresh clone) → all of them compile, so the quick-start works
    examples_only = copy.deepcopy(reg)
    examples_only.machines = {n: m for n, m in examples_only.machines.items()
                              if m.get("example")}
    assert cmd_compile(examples_only, tmp / "a") == 0
    assert (tmp / "a" / "example-windows" / "manifest.json").exists()
    # add one real machine → the examples step aside; only the real machine renders
    withreal = copy.deepcopy(examples_only)
    mybox = copy.deepcopy(reg.machines["example-linux"])
    mybox["name"] = "my-box"
    mybox.pop("example", None)
    withreal.machines["my-box"] = mybox
    assert cmd_compile(withreal, tmp / "b") == 0
    assert (tmp / "b" / "my-box" / "manifest.json").exists()        # real machine rendered
    assert not (tmp / "b" / "example-linux").exists()              # examples skipped
    assert not (tmp / "b" / "example-windows").exists()

def test_scaffold_overlay_preserves_existing_user_files():
    # init must finish AROUND a user's existing custom data, never clobber it
    from agentic import init as initmod
    _treg, tmp = _temp_registry()
    overlay = tmp / "registry" / "local"
    (overlay / "identity").mkdir(parents=True)
    (overlay / "identity" / "who-i-am.md").write_text("MY CUSTOM IDENTITY\n", encoding="utf-8")
    (overlay / "skills" / "mine").mkdir(parents=True)
    (overlay / "skills" / "mine" / "SKILL.md").write_text("mine\n", encoding="utf-8")

    written = initmod.scaffold_overlay(tmp, given_name="Jane", backend="mock")
    # the user's files are untouched and were NOT re-written
    assert (overlay / "identity" / "who-i-am.md").read_text(encoding="utf-8") == \
        "MY CUSTOM IDENTITY\n"
    assert "local/identity/who-i-am.md" not in written
    assert (overlay / "skills" / "mine" / "SKILL.md").read_text(encoding="utf-8") == "mine\n"
    # overwrite=True forces a clean re-scaffold when asked
    written2 = initmod.scaffold_overlay(tmp, given_name="Jane", backend="mock", overwrite=True)
    assert "local/identity/who-i-am.md" in written2
    assert "Jane" in (overlay / "identity" / "who-i-am.md").read_text(encoding="utf-8")


def test_sync_config_capture_writes_a_valid_block_into_the_profile():
    import tempfile

    import yaml as _yaml
    from agentic.sync.config import ensure_profile_sync_block
    tmp = Path(tempfile.mkdtemp(prefix="ae-synccfg-"))
    md = tmp / "registry" / "local" / "machines"
    md.mkdir(parents=True)
    prof = md / "boxA.yaml"
    prof.write_text("name: boxA\nos: linux\ntargets: [context-tree]\n", encoding="utf-8")

    msg = ensure_profile_sync_block(tmp, "boxA", "ssh://h/mitos-local.git",
                                    branch="trunk", ssh_key="~/.ssh/k")
    assert "captured" in msg
    data = _yaml.safe_load(prof.read_text(encoding="utf-8"))   # appended block is valid YAML
    assert data["name"] == "boxA"                              # existing content preserved
    assert data["sync"]["git"] == {"hub": "ssh://h/mitos-local.git",
                                    "branch": "trunk", "ssh_key": "~/.ssh/k"}

    # never overwrites an existing sync block
    msg2 = ensure_profile_sync_block(tmp, "boxA", "ssh://h/mitos-local.git")
    assert "already has a sync block" in msg2

    # missing profile → an instructive message containing the block, no crash
    msg3 = ensure_profile_sync_block(tmp, "ghost", "ssh://h/x.git")
    assert "not found" in msg3 and "sync:" in msg3


# ── repo field validation ──────────────────────────────────────────────────────────────────

def test_repo_validation_accepts_string():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "https://github.com/you/x.git"
    _validate(rig)  # must not raise

def test_repo_validation_accepts_list():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = [
        "https://github.com/you/frontend.git",
        "https://github.com/you/backend.git",
    ]
    _validate(rig)  # must not raise

def test_repo_validation_accepts_empty_string_placeholder():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = ""   # placeholder — treated as absent
    _validate(rig)  # must not raise

def test_repo_validation_rejects_whitespace_only_string():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "   "
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "must not be empty" in str(e)

def test_repo_validation_rejects_empty_list():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = []
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "list must not be empty" in str(e)

def test_repo_validation_rejects_non_string_element():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = ["https://github.com/you/x.git", 42]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "list[1] must be a non-empty string" in str(e)

def test_repo_validation_rejects_duplicate_url():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = [
        "https://github.com/you/x.git",
        "https://github.com/you/x.git",
    ]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "duplicate repo URL" in str(e)

def test_repo_validation_rejects_basename_collision():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    # different owners, same repo name → same checkout dirname
    rig.projects["example-project"]["repo"] = [
        "https://github.com/alice/myapp.git",
        "https://github.com/bob/myapp.git",
    ]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "collides" in str(e) and "myapp" in str(e)

def test_repo_validation_rejects_wrong_type():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = {"url": "https://github.com/you/x.git"}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "string or a list of strings" in str(e)

# ── repo_notes field validation ──────────────────────────────────────────────────────────────

def test_repo_notes_validation_accepts_matching_basename():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "https://github.com/you/x.git"
    rig.projects["example-project"]["repo_notes"] = {"x": "the main checkout"}
    _validate(rig)  # must not raise

def test_repo_notes_validation_rejects_unknown_basename():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "https://github.com/you/x.git"
    rig.projects["example-project"]["repo_notes"] = {"nope": "wrong key"}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "does not match any" in str(e)

def test_repo_notes_validation_rejects_empty_description():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "https://github.com/you/x.git"
    rig.projects["example-project"]["repo_notes"] = {"x": "   "}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "must be a non-empty string" in str(e)

def test_repo_notes_validation_rejects_without_repo():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo_notes"] = {"x": "orphaned note"}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "does not match any" in str(e)

def test_repo_notes_validation_rejects_non_dict():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "https://github.com/you/x.git"
    rig.projects["example-project"]["repo_notes"] = ["x", "the main checkout"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "must be a mapping" in str(e)

# ── multi-store document_store validation ───────────────────────────────────────────────────

def test_document_store_validation_accepts_string():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["document_store"] = "gws"
    _validate(rig)  # must not raise

def test_document_store_validation_accepts_list():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.servers["servers"]["fake2"] = {"description": "Second store — for tests.", "url": "http://localhost:9000/mcp"}
    rig.projects["example-project"]["document_store"] = ["gws", "fake2"]
    _validate(rig)  # must not raise

def test_document_store_validation_rejects_empty_list():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["document_store"] = []
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "list must not be empty" in str(e)

def test_document_store_validation_rejects_duplicate():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["document_store"] = ["gws", "gws"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "duplicate server name" in str(e)

def test_document_store_validation_rejects_unknown_server_in_list():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["document_store"] = ["gws", "not-a-server"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "not-a-server" in str(e)

def test_document_store_validation_rejects_none_combined_with_real_store():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["document_store"] = ["gws", "none"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "cannot be combined" in str(e)

def test_document_store_validation_rejects_wrong_type():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["document_store"] = {"server": "gws"}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "string or a list of strings" in str(e)

def test_machine_document_store_validation_accepts_list():
    import copy
    from agentic.loader import _validate
    rig = copy.deepcopy(reg)
    rig.servers["servers"]["fake2"] = {"description": "Second store — for tests.", "url": "http://localhost:9000/mcp"}
    rig.machines["rig"] = {
        "name": "rig", "os": "windows", "targets": ["claude-code"],
        "document_store": ["gws", "fake2"],
    }
    _validate(rig)  # must not raise

def test_machine_document_store_validation_rejects_duplicate():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.machines["rig"] = {
        "name": "rig", "os": "windows", "targets": ["claude-code"],
        "document_store": ["gws", "gws"],
    }
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "duplicate server name" in str(e)

def test_document_stores_helper_normalizes_str_list_none():
    from agentic.loader import document_stores
    assert document_stores(None) == []
    assert document_stores("gws") == ["gws"]
    assert document_stores(["gws", "fake2"]) == ["gws", "fake2"]

# ── multi-repo clone planning ──────────────────────────────────────────────────────────────

def test_plan_clones_multi_repo():
    import copy
    rig = copy.deepcopy(reg)
    # Use example-linux (assistant_root lane)
    rig.projects["example-project"]["repo"] = [
        "https://github.com/you/frontend.git",
        "https://github.com/you/backend.git",
    ]
    clones = planner.plan_clones(rig, "example-linux")
    ep_clones = [c for c in clones if c.slug == "example-project"]
    assert len(ep_clones) == 2
    dests = {c.dest for c in ep_clones}
    assert any("frontend" in d for d in dests)
    assert any("backend" in d for d in dests)
    # each dest is unique (no collision)
    assert len(dests) == 2

def test_plan_clones_single_string_repo_still_works():
    import copy
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["repo"] = "https://github.com/you/myapp.git"
    clones = planner.plan_clones(rig, "example-linux")
    ep_clones = [c for c in clones if c.slug == "example-project"]
    assert len(ep_clones) == 1
    assert "myapp" in ep_clones[0].dest


# ── skill scope: global (default) | project ─────────────────────────────────────
def test_skill_scope_defaults_global():
    from agentic.loader import Skill
    s = Skill(name="x", rel="skills/x/SKILL.md", frontmatter={"targets": ["claude-code"]}, body="")
    assert s.scope == "global"

def test_skill_scope_reads_frontmatter():
    from agentic.loader import Skill
    s = Skill(name="x", rel="skills/x/SKILL.md",
              frontmatter={"targets": ["antigravity"], "scope": "project"}, body="")
    assert s.scope == "project"

def test_validate_skill_scope_rejects_unknown_value():
    from agentic.loader import validate_skill_scope
    err = validate_skill_scope("x", {"targets": ["antigravity"], "scope": "workspace"})
    assert err and "invalid scope" in err

def test_validate_skill_scope_accepts_global_and_project_on_capable_targets():
    from agentic.loader import validate_skill_scope
    assert validate_skill_scope("x", {"targets": ["claude-code"]}) is None
    assert validate_skill_scope("x", {"targets": ["antigravity"], "scope": "project"}) is None
    assert validate_skill_scope(
        "x", {"targets": ["claude-code", "antigravity"], "scope": "project"}) is None

def test_validate_skill_scope_project_scope_ignores_claude_app_pairing():
    """A skill may target claude-app alongside a project-scope-capable target —
    claude-app has no project-scoped surface, so it just ignores `scope` (always ships
    globally) rather than being flagged incompatible."""
    from agentic.loader import validate_skill_scope
    assert validate_skill_scope(
        "x", {"targets": ["claude-app", "claude-code"], "scope": "project"}) is None
    assert validate_skill_scope("x", {"targets": ["claude-app"], "scope": "project"}) is None

def test_registry_load_rejects_bad_skill_scope():
    import copy
    from agentic.loader import RegistryError, Skill, _validate
    rig = copy.deepcopy(reg)
    rig.skills["bad-scope"] = Skill(
        name="bad-scope", rel="local/skills/bad-scope/SKILL.md",
        frontmatter={"targets": ["claude-code"], "scope": "workspace"}, body="body")
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "invalid scope" in str(e)

def test_project_can_bind_skill_that_only_targets_antigravity():
    """The project skills: binding check accepts any project-scope-capable target
    (claude-code OR antigravity), not just claude-code."""
    import copy
    from agentic.loader import Skill, _validate
    rig = copy.deepcopy(reg)
    rig.skills["antigravity-only"] = Skill(
        name="antigravity-only", rel="local/skills/antigravity-only/SKILL.md",
        frontmatter={"targets": ["antigravity"], "scope": "project"}, body="body")
    rig.projects["example-project"]["skills"] = ["antigravity-only"]
    _validate(rig)  # must not raise

def test_project_cannot_bind_skill_with_no_project_scope_capable_target():
    import copy
    from agentic.loader import RegistryError, Skill, _validate
    rig = copy.deepcopy(reg)
    rig.skills["app-only"] = Skill(
        name="app-only", rel="local/skills/app-only/SKILL.md",
        frontmatter={"targets": ["claude-app"]}, body="body")
    rig.projects["example-project"]["skills"] = ["app-only"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "project-scoped skill surface" in str(e)


# ── skill supporting files (examples/, scripts/) — R5/R6 ───────────────────────
def test_skill_resources_loaded_from_examples_and_scripts():
    treg, tmp = _temp_registry()
    skill_dir = tmp / "registry" / "skills" / "res-skill"
    (skill_dir / "examples").mkdir(parents=True)
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: res-skill\ndescription: d\ntargets: [overlay-harness]\ncategory: general\n---\n"
        "body\n", encoding="utf-8")
    (skill_dir / "examples" / "sample.md").write_text("expected output\n", encoding="utf-8")
    (skill_dir / "scripts" / "validate.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    reg2 = loader.load(tmp)
    skill = reg2.skills["res-skill"]
    assert set(skill.resources) == {"examples/sample.md", "scripts/validate.sh"}
    assert skill.resources["examples/sample.md"].text == "expected output\n"
    assert skill.resources["examples/sample.md"].rel == "skills/res-skill/examples/sample.md"
    assert skill.resources["scripts/validate.sh"].rel == "skills/res-skill/scripts/validate.sh"

def test_skill_resources_loaded_from_all_harness_convention_dirs():
    """_SKILL_RESOURCE_DIRS is the union of the harnesses' documented conventions:
    examples/scripts (Claude Code, Antigravity), references/templates (overlay harness),
    resources (Antigravity). A file under any of them loads; anything else is ignored."""
    treg, tmp = _temp_registry()
    skill_dir = tmp / "registry" / "skills" / "conv-skill"
    for sub in ("references", "templates", "resources", "unrelated"):
        (skill_dir / sub).mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: conv-skill\ndescription: d\ntargets: [overlay-harness]\ncategory: general\n---\n"
        "body\n", encoding="utf-8")
    (skill_dir / "references" / "api.md").write_text("api\n", encoding="utf-8")
    (skill_dir / "templates" / "config.yaml").write_text("k: v\n", encoding="utf-8")
    (skill_dir / "resources" / "notes.md").write_text("notes\n", encoding="utf-8")
    (skill_dir / "unrelated" / "junk.md").write_text("junk\n", encoding="utf-8")
    reg2 = loader.load(tmp)
    assert set(reg2.skills["conv-skill"].resources) == {
        "references/api.md", "templates/config.yaml", "resources/notes.md"}

def test_skill_resource_binary_file_rejected():
    from agentic.loader import RegistryError
    treg, tmp = _temp_registry()
    skill_dir = tmp / "registry" / "skills" / "bin-skill"
    (skill_dir / "examples").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: bin-skill\ndescription: d\ntargets: [overlay-harness]\ncategory: general\n---\n"
        "body\n", encoding="utf-8")
    (skill_dir / "examples" / "asset.bin").write_bytes(b"\xff\xfe\x00\x01binary")
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError for binary resource")
    except RegistryError as e:
        assert "must be UTF-8 text" in str(e)


def test_project_description_must_be_a_nonempty_string():
    """`description:` feeds the generated Project Roster — a non-string (or blank)
    value fails loudly at load, same posture as every other manifest field."""
    from agentic.loader import RegistryError
    treg, tmp = _temp_registry()
    py = tmp / "registry" / "projects" / "example-project.yaml"
    txt = py.read_text(encoding="utf-8")
    assert "description:" in txt, "example manifest should demonstrate description:"
    py.write_text(txt.replace(
        "description: one-line summary shown on the generated Project Roster (Projects/AGENTS.md)",
        "description: 42"), encoding="utf-8")
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError for non-string description")
    except RegistryError as e:
        assert "'description' must be a non-empty string" in str(e)


def test_project_aliases_validation():
    """Project aliases must be a list of non-empty strings, free of ']' and '_'."""
    import copy
    from agentic.loader import RegistryError, _validate
    rig = copy.deepcopy(reg)
    slug = "example-project"

    # Non-list fails
    rig.projects[slug]["aliases"] = "not a list"
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for non-list aliases")
    except RegistryError as e:
        assert "'aliases' must be a list of strings" in str(e)

    # Non-string item fails
    rig.projects[slug]["aliases"] = [123]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for non-string alias")
    except RegistryError as e:
        assert "'aliases' must be a list of strings" in str(e)

    # Empty string alias fails
    rig.projects[slug]["aliases"] = [""]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for empty alias")
    except RegistryError as e:
        assert "alias in 'aliases' cannot be empty" in str(e)

    # Alias containing ']' fails
    rig.projects[slug]["aliases"] = ["bad]alias"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for alias with ']'")
    except RegistryError as e:
        assert "contains invalid character" in str(e)

    # Alias containing '_' fails
    rig.projects[slug]["aliases"] = ["bad_alias"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for alias with '_'")
    except RegistryError as e:
        assert "contains invalid character" in str(e)

    # Valid aliases list passes
    rig.projects[slug]["aliases"] = ["sensual predictions", "apdicts"]
    _validate(rig)


# ── Agent loading, curation, and validation ──────────────────────────────────
def test_agent_loads_and_validates():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "agents"
    adir.mkdir(parents=True)
    agent_file = adir / "personal-crm.md"
    agent_file.write_text(
        "---\n"
        "name: personal-crm\n"
        "description: Manage personal contacts and CRM\n"
        "targets: [overlay-harness]\n"
        "goal: Keep relationships organized and up to date\n"
        "skills: [graph-bootstrap]\n"
        "---\n"
        "# Instructions\n"
        "Help the owner manage personal contacts.\n",
        encoding="utf-8"
    )
    reg2 = loader.load(tmp)
    assert "personal-crm" in reg2.agents
    ag = reg2.agents["personal-crm"]
    assert ag.name == "personal-crm"
    assert ag.description == "Manage personal contacts and CRM"
    assert ag.targets == ["overlay-harness"]
    assert ag.goal == "Keep relationships organized and up to date"
    assert ag.skills == ["graph-bootstrap"]
    assert "Help the owner manage personal contacts." in ag.body
    assert ag.source == agent_file


def test_agent_refuses_unknown_skill():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "agents"
    adir.mkdir(parents=True)
    agent_file = adir / "bad-skill-agent.md"
    agent_file.write_text(
        "---\n"
        "name: bad-skill-agent\n"
        "description: desc\n"
        "targets: [overlay-harness]\n"
        "goal: goal\n"
        "skills: [unknown-skill]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError for unknown skill in agent")
    except loader.RegistryError as e:
        assert "bad-skill-agent" in str(e)
        assert "unknown-skill" in str(e)


def test_agent_refuses_non_overlay_harness_skill():
    # Skill exists, but doesn't target overlay-harness
    treg, tmp = _temp_registry()
    sdir = tmp / "registry" / "skills" / "claude-only"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\n"
        "name: claude-only\n"
        "description: only for claude\n"
        "targets: [claude-code]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    adir = tmp / "registry" / "agents"
    adir.mkdir(parents=True)
    agent_file = adir / "bad-target-agent.md"
    agent_file.write_text(
        "---\n"
        "name: bad-target-agent\n"
        "description: desc\n"
        "targets: [overlay-harness]\n"
        "goal: goal\n"
        "skills: [claude-only]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError for agent skill not targeting overlay-harness")
    except loader.RegistryError as e:
        assert "bad-target-agent" in str(e)
        assert "claude-only" in str(e)


def test_agent_refuses_name_mismatch():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "agents"
    adir.mkdir(parents=True)
    agent_file = adir / "agent-one.md"
    agent_file.write_text(
        "---\n"
        "name: agent-different\n"
        "description: desc\n"
        "targets: [overlay-harness]\n"
        "goal: goal\n"
        "skills: [gws]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError for agent name mismatch")
    except loader.RegistryError as e:
        assert "agent-one" in str(e)
        assert "does not match filename stem" in str(e)


def test_agent_refuses_unknown_key():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "agents"
    adir.mkdir(parents=True)
    agent_file = adir / "agent-bad-key.md"
    agent_file.write_text(
        "---\n"
        "name: agent-bad-key\n"
        "description: desc\n"
        "targets: [overlay-harness]\n"
        "goal: goal\n"
        "skills: [gws]\n"
        "extra_key: foo\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError for unknown frontmatter key in agent")
    except loader.RegistryError as e:
        assert "agent-bad-key" in str(e)
        assert "unknown frontmatter key(s)" in str(e)


def test_curation_accepts_twenty_agents():
    import copy
    from agentic.loader import Agent, _validate
    rig = copy.deepcopy(reg)
    rig.machines["example-linux"]["targets"] = ["claude-code"]
    # Populate rig with 20 agents
    for i in range(20):
        name = f"agent-{i:02d}"
        rig.agents[name] = Agent(
            name=name, description=f"Agent {i}", targets=["claude-code"], goal=f"Goal {i}",
            skills=["graph-bootstrap"], body="body", source=Path(f"/fake/{name}.md")
        )
    _validate(rig)
    selected = loader.selected_agents(rig, rig.machines["example-linux"])
    assert len(selected) == 20


def test_loader_accepts_twenty_one_agents():
    import copy
    from agentic.loader import Agent, _validate
    rig = copy.deepcopy(reg)
    rig.machines["example-linux"]["targets"] = ["claude-code"]
    for i in range(21):
        name = f"agent-{i:02d}"
        rig.agents[name] = Agent(
            name=name, description=f"Agent {i}", targets=["claude-code"], goal=f"Goal {i}",
            skills=["graph-bootstrap"], body="body", source=Path(f"/fake/{name}.md")
        )
    _validate(rig)
    selected = loader.selected_agents(rig, rig.machines["example-linux"])
    assert len(selected) == 21


def test_machine_agent_missing_curated_skill():
    import copy
    from agentic.loader import Agent, _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.machines["example-linux"]["targets"] = ["claude-code"]
    rig.agents["crm-agent"] = Agent(
        name="crm-agent", description="CRM", targets=["claude-code"], goal="Goal",
        skills=["graph-bootstrap"], body="body", source=Path("/fake/crm-agent.md")
    )
    # Exclude graph-bootstrap skill from claude-code target on a real (non-template) machine
    rig.machines["example-linux"]["example"] = False
    rig.machines["example-linux"]["skills"] = {"claude-code": {"exclude": ["graph-bootstrap"]}}
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for missing curated skill")
    except RegistryError as e:
        msg = str(e)
        assert "crm-agent" in msg
        assert "graph-bootstrap" in msg


def test_example_machine_skips_agent_skill_check():
    import copy
    from agentic.loader import Agent, _validate
    rig = copy.deepcopy(reg)
    rig.machines["example-linux"]["targets"] = ["claude-code"]
    rig.agents["crm-agent"] = Agent(
        name="crm-agent", description="CRM", targets=["claude-code"], goal="Goal",
        skills=["graph-bootstrap"], body="body", source=Path("/fake/crm-agent.md")
    )
    assert rig.machines["example-linux"].get("example") is True
    rig.machines["example-linux"]["skills"] = {"claude-code": {"exclude": ["graph-bootstrap"]}}
    _validate(rig)          # a template is never deployed, so it cannot strand the agent


def test_manifest_agents_key_still_rejected():
    import copy
    from agentic.loader import _validate, RegistryError
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["agents"] = ["something"]
    try:
        _validate(rig)
        raise AssertionError("expected RegistryError for project agents key")
    except RegistryError as e:
        assert "'agents' is not a manifest field — agents are registry resources in registry/agents/, curated per machine under `agents:`" in str(e)


# ── Milestone 2: unknown target skip & project_surface ─────────────────────────
def test_machine_with_unknown_target_is_skipped_with_warning():
    import yaml as _y
    from agentic import planner
    treg, tmp = _temp_registry()
    mach_file = tmp / "machines" / "unknown-mach.yaml"
    mach_cfg = {
        "name": "unknown-mach",
        "targets": ["nonexistent-target"],
        "paths": {"projects_root": "C:/Projects"},
    }
    mach_file.write_text(_y.safe_dump(mach_cfg), encoding="utf-8")
    loaded = loader.load(tmp)
    assert "unknown-mach" in loaded.skipped_machines
    assert any("machine unknown-mach: target 'nonexistent-target' is not defined — machine skipped." in w and "accept its seed in the inbox" in w for w in loaded.warnings)
    # plan_machine for the skipped machine is refused with RegistryError
    try:
        planner.plan_machine(loaded, "unknown-mach")
        raise AssertionError("expected RegistryError")
    except loader.RegistryError as exc:
        assert "machine unknown-mach: target 'nonexistent-target' is not defined — machine skipped" in str(exc)
    # other machines plan without error
    rig_planned = planner.plan_machine(loaded, "rig")
    assert rig_planned


def test_project_scope_follows_target_spec():
    import copy
    from agentic.loader import RegistryError, Skill, _validate
    r = copy.deepcopy(reg)
    # custom target with project_surface: true
    r.targets["custom-proj-capable"] = {"project_surface": True}
    r.skills["custom-skill"] = Skill(
        name="custom-skill", rel="local/skills/custom-skill/SKILL.md",
        frontmatter={"targets": ["custom-proj-capable"]}, body="body")
    r.projects["example-project"]["skills"] = ["custom-skill"]
    _validate(r)  # must not raise

    # custom target with project_surface: false
    r2 = copy.deepcopy(reg)
    r2.targets["custom-not-capable"] = {"project_surface": False}
    r2.skills["custom-skill2"] = Skill(
        name="custom-skill2", rel="local/skills/custom-skill2/SKILL.md",
        frontmatter={"targets": ["custom-not-capable"]}, body="body")
    r2.projects["example-project"]["skills"] = ["custom-skill2"]
    try:
        _validate(r2)
        raise AssertionError("expected RegistryError")
    except RegistryError as exc:
        assert "project-scoped skill surface" in str(exc)



# ── user.yaml `console:` block (mitos-qol-enhance M3) ────────────────────────────────────
def test_user_yaml_console_block_loads_and_never_becomes_a_token():
    """FR-16 / CON-4 (T-5): a `console:` block in either layer loads (overlay over core, key by key), is
    not an identity key, and never becomes a {{user_*}} template token or reaches a deployed file."""
    from agentic import render
    _treg, tmp = _temp_registry()
    (tmp / "registry" / "user.yaml").write_text(
        "given_name: Core\nconsole:\n  theme: light\n  appearance:\n    dark: {border: '#111111', primary: '#222222'}\n",
        encoding="utf-8")
    local = tmp / "registry" / "local"
    local.mkdir(parents=True, exist_ok=True)
    (local / "user.yaml").write_text(
        "given_name: Sam\nconsole:\n  theme: dark\n  appearance:\n    dark: {border: '#ABCDEF', border_strength: 30}\n"
        "  skill_filters: ['-review']\n", encoding="utf-8")
    reg2 = loader.load(tmp)
    assert reg2.console["theme"] == "dark"                                       # overlay wins
    assert reg2.console["appearance"]["dark"] == {"border": "#abcdef", "primary": "#222222", "border_strength": 30}
    assert reg2.console["skill_filters"] == ["-review"]
    assert "console" not in reg2.user and reg2.user["given_name"] == "Sam"
    assert not any("console" in w for w in reg2.warnings)
    assert "console" not in render.user_token_map(reg2)
    assert render.expand_placeholders(reg2, "{{user_console}} {{console}}") == "{{user_console}} {{console}}"
    assert loader.KNOWN_USER_KEYS == {"given_name", "full_name", "email", "location"}


def test_malformed_console_block_warns_and_still_loads():
    """CON-4: a malformed `console:` block, an unknown sub-key or a bad value is a load warning and
    that part is dropped; the registry still loads (unlike an unknown identity key, which raises)."""
    _treg, tmp = _temp_registry()
    local = tmp / "registry" / "local"
    local.mkdir(parents=True, exist_ok=True)
    user_file = local / "user.yaml"
    user_file.write_text("given_name: Sam\nconsole: nonsense\n", encoding="utf-8")
    reg2 = loader.load(tmp)
    assert reg2.console == {} and reg2.user["given_name"] == "Sam"
    assert any("console" in w and "mapping" in w for w in reg2.warnings)
    user_file.write_text(
        "given_name: Sam\nconsole:\n  theme: purple\n  bogus: 1\n  appearance:\n    dark: {border: red, border_strength: 500, primary: '#123456', shadow: x}\n"
        "    sepia: {border: '#000000'}\n  skill_filters: [ok, 5]\n", encoding="utf-8")
    reg3 = loader.load(tmp)
    assert reg3.console == {"appearance": {"dark": {"primary": "#123456"}}, "skill_filters": ["ok"]}
    warned = " ".join(reg3.warnings)
    for needle in ("console.theme", "console.bogus", "border_strength", "console.appearance.dark.border", "shadow",
                   "sepia", "skill_filters"):
        assert needle in warned, needle
    # identity validation is unchanged
    user_file.write_text("given_name: Sam\nbogus_key: y\nconsole: {theme: dark}\n", encoding="utf-8")
    try:
        loader.load(tmp)
        raise AssertionError("an unknown identity key must still raise")
    except loader.RegistryError as e:
        assert "bogus_key" in str(e)


def test_server_schema_validation_alias_transport_and_headers():
    """FR-6, FR-7, FR-8: a server is reached by `url` or started by `command` (exactly one,
    `args` a list of strings), and the entry name its harness entries use — its `alias`, else
    its key — is letters, digits, hyphens and underscores only and unique per machine."""
    import copy
    from conftest import raises
    from agentic.loader import RegistryError, _validate

    def rig_with(**servers):
        r = copy.deepcopy(reg)
        r.servers["servers"] = {**r.servers["servers"], **servers}     # keep core's own servers
        r.machines["example-windows"]["document_store"] = list(servers)
        return r

    url = {"url": "http://localhost:9100/mcp"}
    cmd = {"command": "my-server", "args": ["--flag"]}
    _validate(rig_with(a=url, b=cmd, c={**url, "alias": "c-alias_2"}))      # all valid
    _validate(rig_with(a={**url, "headers": {"Authorization": "Bearer ${T}", "X-Api-Key": "${K}"}},
                       b={**cmd, "env": {"KEY": "${K}"}}))                   # secrets by reference

    for label, servers, needle in (
        ("alias with a dot", {"a": {**url, "alias": "a.b"}}, "a.b"),
        ("alias with a space", {"a": {**url, "alias": "a b"}}, "a b"),
        ("alias not a string", {"a": {**url, "alias": 3}}, "alias must be a string"),
        ("dotted key, no alias", {"a.b": url}, "a.b"),
        ("both url and command", {"a": {**url, "command": "x"}}, "exactly one"),
        ("neither url nor command", {"a": {"description": "d"}}, "exactly one"),
        ("args not a list", {"a": {**cmd, "args": "--flag"}}, "args must be a list"),
        ("args not strings", {"a": {**cmd, "args": ["ok", 3]}}, "args must be a list"),
        ("duplicate entry names", {"a": {**url, "alias": "same"}, "b": {**cmd, "alias": "same"}}, "same"),
        ("alias collides with a key", {"a": {**url, "alias": "b"}, "b": cmd}, "'b'"),
        ("headers not a mapping", {"a": {**url, "headers": ["X"]}}, "headers must be a mapping"),
        ("header value not a string", {"a": {**url, "headers": {"X": 3}}}, "headers must be a mapping"),
        ("env value not a string", {"a": {**cmd, "env": {"K": 1}}}, "env must be a mapping"),
        ("headers sharing a bridge variable", {"a": {**url, "headers": {"X-Api": "1", "X_Api": "2"}}},
         "MCP_HEADER_X_API"),
    ):
        with raises(RegistryError) as e:
            _validate(rig_with(**servers))
        assert needle in str(e.value), f"{label}: {e.value}"
    with raises(RegistryError) as e:                     # the error names machine and both servers
        _validate(rig_with(a={**url, "alias": "same"}, b={**cmd, "alias": "same"}))
    assert "example-windows" in str(e.value) and "'a'" in str(e.value) and "'b'" in str(e.value)


def _write_manifest(tmp, slug: str, body: str) -> None:
    d = tmp / "registry" / loader.LOCAL_OVERLAY / "projects"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{slug}.yaml").write_text(body, encoding="utf-8")


def test_any_stage_value_is_ignored():
    """FR-17: a manifest's `stage:` is retired. A leftover line of ANY value loads, draws no
    warning, reaches no deployed output, and the console state carries no stage."""
    from agentic import commands, review
    _treg, tmp = _temp_registry()
    # the label the context tree reads, so the project reaches a deployed node
    key = loader.load(tmp).targets["context-tree"]["trees"]["projects"]["project_context_key"]
    _write_manifest(tmp, "zeta", "slug: zeta\nname: Zeta\nstage: banana\n"
                                 f"context:\n  {key}: registry/context/projects/example-project.md\n")
    from agentic.graph import ProjectGraph, canonical_jsonld
    gdir = tmp / "registry" / loader.LOCAL_OVERLAY / "graph"
    gdir.mkdir(parents=True, exist_ok=True)
    (gdir / "zeta.jsonld").write_text(canonical_jsonld(ProjectGraph(
        slug="zeta", name="Zeta", description="", documents=[], efforts=[], path=None)),
        encoding="utf-8")
    reg2 = loader.load(tmp)
    assert "zeta" in reg2.projects
    assert any(o.deploy_path.endswith("Zeta/AGENTS.md") for o in planner.plan_machine(reg2, "rig")), (
        "the project reaches no deployed output, so the banana check below proves nothing")
    assert not [w for w in reg2.warnings if "stage" in w.lower() or "banana" in w], reg2.warnings
    for machine in reg2.machines:
        for out in planner.plan_machine(reg2, machine):
            assert "banana" not in out.content, (machine, out.deploy_path)
    st_projects = review.state(reg2)["graphs"]
    assert any(g["slug"] == "zeta" for g in st_projects)
    assert all("stage" not in g for g in st_projects)
    assert commands.cmd_compile(reg2, tmp / "dist-ignored") == 0


def test_manifest_without_stage_loads():
    """FR-20: a manifest that holds no `stage:` line loads, and compile reports no error."""
    from agentic import commands
    _treg, tmp = _temp_registry()
    _write_manifest(tmp, "eta", "slug: eta\nname: Eta\n")
    reg2 = loader.load(tmp)
    assert reg2.projects["eta"]["name"] == "Eta"
    assert "stage" not in reg2.projects["eta"]
    assert commands.cmd_compile(reg2, tmp / "dist-eta") == 0


def test_context_label_other_than_builder_is_refused():
    """FR-16 / T-7: a manifest that binds context under any label but `builder` is refused at
    load, and the error names the project, the label and the rule."""
    from conftest import raises
    for label in ("assistant", "repo"):
        _treg, tmp = _temp_registry()
        _write_manifest(tmp, "badlabel", "slug: badlabel\nname: Bad Label\n"
                                         f"context:\n  {label}: registry/context/projects/example-project.md\n")
        with raises(loader.RegistryError) as e:
            loader.load(tmp)
        msg = str(e.value)
        assert "project badlabel" in msg and repr(label) in msg, msg
        assert "builder is the only context label" in msg, msg


def test_builder_only_context_is_accepted():
    """T-7: a manifest binding only `builder` loads, and its partial is the one it names."""
    _treg, tmp = _temp_registry()
    _write_manifest(tmp, "goodlabel", "slug: goodlabel\nname: Good Label\n"
                                      "context:\n  builder: registry/context/projects/example-project.md\n")
    reg2 = loader.load(tmp)
    assert reg2.projects["goodlabel"]["context"] == {
        "builder": "registry/context/projects/example-project.md"}


def _plant_target_spec(tmp, name: str, body: str) -> None:
    d = tmp / "registry" / loader.LOCAL_OVERLAY / "targets"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yaml").write_text(body, encoding="utf-8")


def test_target_role_is_validated():
    """A target declares `role: assistant | coding`. An unknown role is refused, a target that
    lists `identity/` partials in a sources list must declare one, a target named after a role
    is refused (an audience would be ambiguous), and a valid role loads."""
    from conftest import raises
    identity = ("context_file:\n  sources: [identity/security.md]\n"
                "  deploy_to_key: context_root\n  filename: SOUL.md\n  drift_policy: protect\n")
    # 1. an unknown role
    _treg, tmp = _temp_registry()
    _plant_target_spec(tmp, "bananatool", "target: bananatool\nrole: banana\n")
    with raises(loader.RegistryError) as e:
        loader.load(tmp)
    assert "bananatool" in str(e.value) and "'banana'" in str(e.value)
    assert "assistant" in str(e.value) and "coding" in str(e.value)
    # 2. identity sources with no role
    _treg, tmp = _temp_registry()
    _plant_target_spec(tmp, "soultool", "target: soultool\n" + identity)
    with raises(loader.RegistryError) as e:
        loader.load(tmp)
    assert "soultool" in str(e.value) and "role" in str(e.value)
    # 3. a target named after a role
    _treg, tmp = _temp_registry()
    _plant_target_spec(tmp, "coding", "target: coding\nrole: coding\n")
    with raises(loader.RegistryError) as e:
        loader.load(tmp)
    assert "'coding'" in str(e.value) and "named after a harness role" in str(e.value)
    # 4. a valid role loads, with and without identity sources
    _treg, tmp = _temp_registry()
    _plant_target_spec(tmp, "soultool", "target: soultool\nrole: assistant\n" + identity)
    _plant_target_spec(tmp, "plaintool", "target: plaintool\n")
    reg2 = loader.load(tmp)
    assert reg2.targets["soultool"]["role"] == "assistant"
    assert "role" not in reg2.targets["plaintool"]
    assert {t: reg2.targets[t]["role"] for t in ("claude-code", "antigravity", "context-tree", "claude-app")} == {
        "claude-code": "coding", "antigravity": "coding",
        "context-tree": "assistant", "claude-app": "assistant"}


def test_audience_accepts_roles_and_refuses_unknown_names():
    """A partial's `audience:` names targets and roles. `[assistant]` and `[coding, claude-code]`
    load, and visibility follows the target or its role; `[banana]` is refused, naming it."""
    from conftest import raises
    _treg, tmp = _temp_registry()
    ctx = tmp / "registry" / loader.LOCAL_OVERLAY / "context"
    ctx.mkdir(parents=True, exist_ok=True)
    (ctx / "for-assistants.md").write_text("---\naudience: [assistant]\n---\n# A\n", encoding="utf-8")
    (ctx / "for-coders.md").write_text("---\naudience: [coding, claude-code]\n---\n# C\n", encoding="utf-8")
    reg2 = loader.load(tmp)
    a = reg2.partials["context/for-assistants.md"]
    c = reg2.partials["context/for-coders.md"]
    assert a.visible_to("context-tree", "assistant") and not a.visible_to("claude-code", "coding")
    assert not a.visible_to("context-tree") and not a.visible_to("context-tree", "coding")
    assert c.visible_to("claude-code") and c.visible_to("antigravity", "coding")
    assert not c.visible_to("context-tree", "assistant")
    (ctx / "for-nobody.md").write_text("---\naudience: [banana]\n---\n# B\n", encoding="utf-8")
    with raises(loader.RegistryError) as e:
        loader.load(tmp)
    assert "for-nobody.md" in str(e.value) and "'banana'" in str(e.value)
    assert "target or a role" in str(e.value)


def test_a_missing_identity_file_is_named_and_the_rest_still_goes_out():
    """FR-5: a listed Identity file that was renamed or removed is one warning naming the project
    and the file; the registry loads and the rest of the choice still goes out."""
    import contextlib
    import io
    rules = "## House rules\n\n### Fridays\n\nAsk before Friday deploys.\n"
    for case in ("renamed", "removed"):
        _r, tmp = _identity_rig({"acme-web": {"identity": ["house-rules", "security"]}, "blue-shop": {}},
                                {"house-rules": rules})
        mine = tmp / "registry" / "local" / "identity" / "house-rules.md"
        # a renamed SECTION inside a listed file is no reason to warn
        mine.write_text(rules.replace("### Fridays", "### Weekends"), encoding="utf-8")
        r = loader.load(tmp)
        assert not [w for w in r.warnings if "Identity text" in w], r.warnings
        assert "### Weekends" in _project_page(r, "claude", "acme-web").content
        mine.rename(mine.with_name("rules-of-the-house.md")) if case == "renamed" else mine.unlink()
        r = loader.load(tmp)
        loader._validate(r)                       # validated again: still one line
        said = [w for w in r.warnings if "Identity text" in w]
        assert said == ["Acme Web: the Identity text house-rules is gone. The project still gets its "
                        "other texts. Open Edit properties to check the ticks and clear the old name."], case
        page = _project_page(r, "claude", "acme-web")
        assert _identity_parts(page) == ["security"] and "Friday" not in page.content, case
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert commands.cmd_compile(r, tmp / "dist") == 0
        assert (out.getvalue() + err.getvalue()).count("the Identity text house-rules is gone") == 1, case


def test_identity_list_shape_is_checked():
    """A project's `identity:` is a list of file names: anything else is refused, naming the
    project and the key. An empty list is a choice of its own."""
    for bad in ("security", {"security": True}, ["security", 3], ["security", " "], None):
        with raises(loader.RegistryError) as e:
            _identity_rig({"acme-web": {"identity": bad}})
        assert "acme-web" in str(e.value) and "'identity'" in str(e.value), (bad, str(e.value))
    r, _tmp = _identity_rig({"acme-web": {"identity": []}})
    answer = loader.identity_choice(r, r.projects["acme-web"])
    assert answer["own"] and answer["missing"] == [] and not any(f["on"] for f in answer["files"])


def test_identity_choice_order_does_not_follow_load_order():
    """The files come in the targets' order, then by name, and each says who it is written for,
    whatever order the registry loaded in."""
    r, _tmp = _identity_rig({"acme-web": {"identity": ["zebra", "security", "gone"]}, "blue-shop": {}},
                            {"zebra": "No heading here.\n", "apple": "---\naudience: [codex]\n---\n## Apple\n"})
    asked = [loader.identity_choice(r, r.projects[s]) for s in ("acme-web", "blue-shop")]
    r.partials = dict(reversed(list(r.partials.items())))
    r.targets = dict(reversed(list(r.targets.items())))
    assert asked == [loader.identity_choice(r, r.projects[s]) for s in ("acme-web", "blue-shop")]
    chosen, standard = asked
    assert [f["name"] for f in chosen["files"]] == [
        "who-i-am", "who-i-am-coding", "security", "comms-style", "operating-rules",
        "apple", "session-protocol", "zebra"]
    assert [f["name"] for f in chosen["files"] if f["on"]] == ["security", "zebra"]
    assert chosen["own"] and chosen["missing"] == ["gone"]
    assert not standard["own"] and standard["missing"] == []
    assert [f["name"] for f in standard["files"] if f["on"]] == ["who-i-am-coding", "security", "comms-style"]
    facts = {f["name"]: (f["title"], f["reader"], f["assistant"]) for f in standard["files"]}
    assert facts["who-i-am"] == ("About Me", "personal assistant", True)
    assert facts["who-i-am-coding"] == ("About Me", "coding", False)
    assert facts["security"] == ("Security & Privacy Philosophy", "", False)
    assert facts["zebra"] == ("zebra", "", False) and facts["apple"] == ("Apple", "coding", False)


def test_button_outline_is_a_console_setting_per_theme():
    """FR-28: `button_outline` is a colour per theme, checked like the others; an Appearance saved
    before it loads as it is; the server and the browser list the same keys."""
    import re
    from conftest import REPO_ROOT

    clean = loader.clean_console
    for theme, other in (("dark", "light"), ("light", "dark")):
        out, problems = clean({"appearance": {theme: {"button_outline": "#AA3300"}, other: {"primary": "#112233"}}})
        assert not problems and out["appearance"] == {theme: {"button_outline": "#aa3300"}, other: {"primary": "#112233"}}
    for bad in ("red", "#fff", 12, None, "#11223344"):
        out, problems = clean({"appearance": {"dark": {"button_outline": bad, "error": "#445566"}}})
        assert out == {"appearance": {"dark": {"error": "#445566"}}}, bad
        assert problems == ["console.appearance.dark.button_outline: must be a #rrggbb colour"], problems
    before = {"theme": "dark", "appearance": {"dark": {"border": "#94a3b8", "border_strength": 14, "primary": "#38bdf8"}}}
    assert clean(before) == (before, [])
    js = (REPO_ROOT / "build" / "review_ui" / "core" / "prefs.js").read_text(encoding="utf-8")
    listed = lambda name: tuple(re.findall(r'"(\w+)"', re.search(rf"export const {name} = \[(.*?)\]", js).group(1)))
    assert listed("KEYS") == loader.CONSOLE_APPEARANCE_KEYS and listed("COLOR_KEYS") == loader.CONSOLE_COLOR_KEYS
