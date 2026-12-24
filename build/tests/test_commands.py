"""Deploy, drift, adopt, harvest, lane, env, and classify tests."""
from __future__ import annotations

import sys

import yaml
from pathlib import Path

from conftest import (
    REPO_ROOT, TEST_CONNECTION, reg, loader, planner, render, classify_output,
    _inbox, _temp_registry, _mcp_rig, _doc, _write_graph,
    _plant_candidate, _skill_meta, _full_windows_rig, _connected_rig, _sandbox_deploy,
    _git_available, _run_git, _make_overlay_hub, _clone_overlay, _seed_overlay,
    _PAGE_EDITS, _adopt_quietly, _changed_files, _delete_rig, _deploy_quietly_on, _edited_acme, _identity_bytes,
    commands,
)

def test_idea_revision_targeting():
    import copy
    from agentic.loader import Skill
    rig = copy.deepcopy(reg)
    rig.skills["idea-revision"] = Skill(name="idea-revision", rel="skills/idea-revision/SKILL.md", frontmatter={"targets": ["antigravity"]}, body="")
    linux = [o.deploy_path for o in planner.plan_machine(rig, "example-linux")]
    assert not any("idea-revision" in p for p in linux)        # antigravity-only, not overlay-harness
    win = [o.deploy_path.replace("\\", "/") for o in planner.plan_machine(rig, "example-windows")]
    assert any("idea-revision/SKILL.md" in p for p in win)     # antigravity skill folder

def _config_rig(entries=None, *, targets=("tool-config",), paths=None):
    from agentic import commands

    _, root = _mcp_rig({}, "none", targets=("codex",))
    spec_file = root / "registry/local/targets/tool-config.yaml"
    spec_file.parent.mkdir(parents=True, exist_ok=True)
    default_entries = [{"filename": "settings.toml", "format": "toml", "default": "~/.tool",
                        "values": {"root": "{{project_roster}}", "returns": "{{returns_root}}"}}]
    spec = {"target": "tool-config",
            "project_roster": {"deploy_to_key": "roster_root", "fallback_key": "projects_root"},
            "config_files": default_entries if entries is None else entries}
    spec_file.write_text(yaml.safe_dump(spec), encoding="utf-8")
    (root / "machines/pm.yaml").write_text(yaml.safe_dump(
        {"name": "pm", "os": commands._local_os(), "targets": list(targets),
         "paths": {"projects_root": "D:/Projects", **(paths or {})}}), encoding="utf-8")
    return root, spec_file


def test_config_file_merge_keeps_user_keys_and_writes_no_inbox_candidate(tmp_path):
    import tomllib
    from agentic import commands

    root, _ = _config_rig()
    config = commands._dest("~/.tool/settings.toml", tmp_path)
    config.parent.mkdir(parents=True)
    config.write_text("# user settings\nport = 8765\n", encoding="utf-8")
    assert commands.cmd_deploy(loader.load(root), "pm", False, False, root=tmp_path) == 0
    assert tomllib.loads(config.read_text(encoding="utf-8")) == {
        "port": 8765, "root": "D:/Projects", "returns": "D:/Projects/.mitos-returns"}
    assert "# user settings" in config.read_text(encoding="utf-8")
    assert not loader.inbox_dir(loader.load(root), tmp_path).exists()


def test_custom_ca_config_compiles_deploys_and_prunes_only_its_key(tmp_path):
    import json
    import tomllib
    from conftest import TEST_CA_PEM
    from agentic import commands

    fixture = {"url": "https://fixture.test/mcp", "headers": {"Authorization": "Bearer ${FIXTURE_TOKEN}"}}
    _, root = _mcp_rig({"fixture": fixture}, "fixture", targets=(), checkouts=(),
                       extra_paths={"client_settings_dir": "~/machine-client"})
    overlay = root / "registry/local"
    cert = overlay / "connections/fixture-ca.pem"
    cert.write_text(TEST_CA_PEM, encoding="ascii")
    servers = overlay / "connections/servers.yaml"
    servers.write_text(yaml.safe_dump({"servers": {"fixture": {
        **fixture, "ca_cert": cert.relative_to(root).as_posix()}}}), encoding="utf-8")

    toml_target = {"default": "~/.my-client", "deploy_to_key": "client_settings_dir", "filename": "settings.toml",
                   "format": "toml", "key": "tls.ca_file"}
    json_target = {"default": "~/.json-client/settings.json", "key": "tls.trust.bundle"}
    targets = overlay / "targets"
    targets.mkdir(parents=True, exist_ok=True)
    for name, ca_config in (("toml-client", toml_target), ("json-client", json_target)):
        (targets / f"{name}.yaml").write_text(
            yaml.safe_dump({"target": name, "ca_config": ca_config}), encoding="utf-8")
    profile = root / "machines/pm.yaml"
    machine = yaml.safe_load(profile.read_text(encoding="utf-8"))
    machine["targets"] = ["toml-client", "json-client"]
    profile.write_text(yaml.safe_dump(machine), encoding="utf-8")
    rig = loader.load(root)

    cert_path = cert.resolve().as_posix()
    cases = {
        "~/machine-client/settings.toml": (tomllib.loads, '[tls]\nverify = true\n',
                                           {"tls": {"ca_file": cert_path}},
                                           {"tls": {"verify": True, "ca_file": cert_path}}),
        "~/.json-client/settings.json": (json.loads, '{"tls":{"trust":{"verify":true}}}',
                                         {"tls": {"trust": {"bundle": cert_path}}},
                                         {"tls": {"trust": {"verify": True, "bundle": cert_path}}}),
    }
    dist = tmp_path / "dist"
    deployed = tmp_path / "live"
    assert commands.cmd_compile(rig, dist) == 0
    for output in planner.plan_machine(rig, "pm"):
        parse, original, compiled, _ = cases[output.deploy_path]
        assert output.lane == "connections"
        assert parse((dist / "pm" / output.dist_rel).read_text(encoding="utf-8")) == compiled
        path = commands._dest(output.deploy_path, deployed)
        path.parent.mkdir(parents=True)
        path.write_text(original, encoding="utf-8")

    preview = commands.compute_deploy_plan(rig, "pm", root=deployed, lane="connections")
    assert not preview.outputs
    assert any("FIXTURE_TOKEN" in warning for warning in preview.secret_warnings)
    local = root / ".local"
    local.mkdir()
    (local / "fixture.env").write_text("FIXTURE_TOKEN=fixture-value\n", encoding="utf-8")
    _deploy_quietly(rig, deployed, lane="connections")
    for config, (parse, _, _, expected) in cases.items():
        assert parse(commands._dest(config, deployed).read_text(encoding="utf-8")) == expected

    conflict = commands._dest("~/.json-client/settings.json", deployed)
    wrong_parent = '{"tls":"user settings"}'
    conflict.write_text(wrong_parent, encoding="utf-8")
    output = _deploy_quietly(rig, deployed, lane="connections", force=True, expected=1)
    assert "tls.trust.bundle has a parent that is not a mapping" in output
    assert conflict.read_text(encoding="utf-8") == wrong_parent
    conflict.write_text(json.dumps(cases["~/.json-client/settings.json"][3]), encoding="utf-8")

    servers.write_text(yaml.safe_dump({"servers": {"fixture": fixture}}), encoding="utf-8")
    _deploy_quietly(loader.load(root), deployed, lane="connections", prune=True)
    for config, (parse, original, _, _) in cases.items():
        assert parse(commands._dest(config, deployed).read_text(encoding="utf-8")) == parse(original)
    assert not _inbox(deployed).exists()


def test_projects_root_fallback_compiles_and_plans_roster_and_config(tmp_path):
    import contextlib
    import io

    from agentic import commands

    root, _ = _config_rig()
    compiled = tmp_path / "compiled"
    deployment = tmp_path / "deployment"
    rig = loader.load(root)
    assert commands.cmd_compile(rig, compiled, only_target="tool-config") == 0
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        assert commands.cmd_deploy(rig, "pm", True, False, root=deployment) == 0
    assert "D:/Projects/AGENTS.md" in output.getvalue()
    assert "~/.tool/settings.toml" in output.getvalue()
    assert not deployment.exists()


def test_toml_merge_refuses_a_key_set_outside_mitos(tmp_path):
    from agentic import commands

    root, _ = _config_rig()
    config = commands._dest("~/.tool/settings.toml", tmp_path)
    config.parent.mkdir(parents=True)
    original = b'root = "keep this"\n'
    config.write_bytes(original)
    assert commands.cmd_deploy(loader.load(root), "pm", False, True, root=tmp_path) != 0
    assert config.read_bytes() == original
    assert not loader.inbox_dir(loader.load(root), tmp_path).exists()


def test_config_file_merge_keeps_user_keys_and_prunes_a_retired_key(tmp_path):
    import tomllib
    from agentic import commands, lockfile

    root, spec_file = _config_rig(targets=("codex", "tool-config"))
    config_path = "~/.tool/settings.toml"
    config = commands._dest(config_path, tmp_path)
    config.parent.mkdir(parents=True)
    original = b"port = 8765\n"
    config.write_bytes(original)
    rig = loader.load(root)
    assert commands.cmd_compile(rig, tmp_path / "dist", only_target="tool-config") == 0
    preview = commands.compute_deploy_plan(rig, "pm", root=tmp_path)
    assert {out.deploy_path for out in preview.outputs} >= {"D:/Projects/AGENTS.md", config_path}
    _deploy_quietly(rig, tmp_path, dry_run=True)
    assert config.read_bytes() == original
    assert not (tmp_path / ".deploy-lock.json").exists()
    assert not loader.inbox_dir(rig, tmp_path).exists()

    _deploy_quietly(rig, tmp_path)
    assert tomllib.loads(config.read_text(encoding="utf-8")) == {
        "port": 8765, "root": "D:/Projects", "returns": "D:/Projects/.mitos-returns"}
    tracked = lockfile.machine_files(lockfile.load(tmp_path), "pm")
    codex = {path: entry for path, entry in tracked.items() if entry.get("target") == "codex"}
    assert codex
    spec = yaml.safe_load(spec_file.read_text(encoding="utf-8"))
    del spec["config_files"][0]["values"]["returns"]
    spec_file.write_text(yaml.safe_dump(spec), encoding="utf-8")
    rig = loader.load(root)
    assert "returns" in _deploy_quietly(rig, tmp_path)
    assert "returns" in tomllib.loads(config.read_text(encoding="utf-8"))
    assert "pruned entry returns" in _deploy_quietly(rig, tmp_path, prune=True, target="tool-config")
    assert tomllib.loads(config.read_text(encoding="utf-8")) == {"port": 8765, "root": "D:/Projects"}
    tracked = lockfile.machine_files(lockfile.load(tmp_path), "pm")
    assert tracked[config_path]["owned_keys"] == ["root"]
    assert tracked[config_path]["target"] == "tool-config" and tracked[config_path]["lane"] == "content"
    assert all(tracked[path] == entry for path, entry in codex.items())
    assert "pruned entry" not in _deploy_quietly(rig, tmp_path, prune=True)
    assert not loader.inbox_dir(rig, tmp_path).exists()


def test_config_files_formats_destinations_and_retirement(tmp_path):
    import json
    import tomllib
    from agentic import commands, lockfile

    defaults = {"toml": "~/.tool-settings", "json": "D:/Explicit", "yaml": "D:/Fallback"}
    parses = {"toml": tomllib.loads, "json": json.loads, "yaml": yaml.safe_load}
    inputs = {"toml": '[paths]\ncache = "keep"\n', "json": '{"paths": {"cache": "keep"}}',
              "yaml": "paths:\n  cache: keep\n"}
    entries = [{"filename": f"{mode}.{fmt}", "format": fmt, "merge": mode == "merge",
                "deploy_to_key": f"{fmt}_primary", "fallback_key": f"{fmt}_fallback",
                "default": "~/.tool-settings", "values": {"paths": {"old": "retire", "root": "keep-live"}}}
               for fmt in parses for mode in ("merge", "whole")]
    root, target = _config_rig(entries, paths={"json_primary": "D:/Explicit",
                                               "json_fallback": "D:/Wrong", "yaml_fallback": "D:/Fallback"})
    files = {(mode, fmt): commands._dest(f"{dest}/{mode}.{fmt}", tmp_path)
             for fmt, dest in defaults.items() for mode in ("merge", "whole")}
    for fmt, original in inputs.items():
        path = files["merge", fmt]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(original, encoding="utf-8")
    user_file = files["merge", "toml"].with_name("user.txt")
    user_file.write_text("user file", encoding="utf-8")
    _deploy_quietly(loader.load(root), tmp_path)
    for (mode, fmt), file in files.items():
        values = parses[fmt](file.read_text(encoding="utf-8"))["paths"]
        assert values["root"] == "keep-live" and values["old"] == "retire"
        if mode == "merge":
            assert values["cache"] == "keep"

    spec = yaml.safe_load(target.read_text(encoding="utf-8"))
    for entry in spec["config_files"]:
        if entry["merge"]:
            del entry["values"]["paths"]["old"]
    target.write_text(yaml.safe_dump(spec), encoding="utf-8")
    rig = loader.load(root)
    assert _deploy_quietly(rig, tmp_path).count("paths.old") >= 3
    for fmt in parses:
        assert "old" in parses[fmt](files["merge", fmt].read_text(encoding="utf-8"))["paths"]
    assert _deploy_quietly(rig, tmp_path, prune=True).count("pruned entry paths.old") == 3

    lock = lockfile.load(tmp_path)
    legacy = lockfile.machine_files(lock, "pm")["D:/Explicit/whole.json"]
    del legacy["target"], legacy["lane"]
    lockfile.save(tmp_path, lock)
    profile = root / "machines/pm.yaml"
    machine = yaml.safe_load(profile.read_text(encoding="utf-8"))
    machine["targets"] = ["codex"]
    profile.write_text(yaml.safe_dump(machine), encoding="utf-8")
    rig = loader.load(root)
    assert "whole.json" in _deploy_quietly(rig, tmp_path)
    assert all(file.is_file() for file in files.values())
    _deploy_quietly(rig, tmp_path, prune=True)
    for fmt, parse in parses.items():
        assert not files["whole", fmt].exists()
        assert parse(files["merge", fmt].read_text(encoding="utf-8")) == {"paths": {"cache": "keep"}}
    assert user_file.read_text(encoding="utf-8") == "user file"
    assert not loader.inbox_dir(rig, tmp_path).exists()


def test_target_scoped_prune_leaves_another_targets_toml_keys(tmp_path):
    import tomllib
    from agentic import commands

    root, target = _config_rig(targets=("codex", "tool-config"))
    _deploy_quietly(loader.load(root), tmp_path)
    spec = yaml.safe_load(target.read_text(encoding="utf-8"))
    del spec["config_files"][0]["values"]["returns"]
    target.write_text(yaml.safe_dump(spec), encoding="utf-8")
    rig = loader.load(root)
    config = commands._dest("~/.tool/settings.toml", tmp_path)
    _deploy_quietly(rig, tmp_path, target="codex", prune=True)
    _deploy_quietly(rig, tmp_path, target="tool-config", lane="connections", prune=True)
    assert "returns" in tomllib.loads(config.read_text(encoding="utf-8"))
    _deploy_quietly(rig, tmp_path, target="tool-config", lane="content", prune=True)
    assert "returns" not in tomllib.loads(config.read_text(encoding="utf-8"))


def test_default_root_entries_survive_target_removal(tmp_path):
    from agentic import commands

    root, _ = _config_rig([{"filename": "whole.json", "format": "json", "merge": False,
                            "default": "~/.tool-default", "values": {"active": True}}])
    _deploy_quietly(loader.load(root), tmp_path)
    profile = root / "machines/pm.yaml"
    machine = yaml.safe_load(profile.read_text(encoding="utf-8"))
    machine["targets"] = ["codex"]
    profile.write_text(yaml.safe_dump(machine), encoding="utf-8")
    rig = loader.load(root)
    assert "~/.tool-default/whole.json" in _deploy_quietly(rig, tmp_path)
    assert commands._dest("~/.tool-default/whole.json", tmp_path).is_file()
    _deploy_quietly(rig, tmp_path, prune=True)
    assert not commands._dest("~/.tool-default/whole.json", tmp_path).exists()


def test_yaml_merge_creates_the_file_and_prunes_a_retired_key(tmp_path):
    from agentic import commands

    root, target = _config_rig([{"filename": "settings.yaml", "format": "yaml", "default": "~/.tool",
                                 "values": {"paths": {"root": "{{projects_root}}", "retired": True}}}])
    _deploy_quietly(loader.load(root), tmp_path)
    config = commands._dest("~/.tool/settings.yaml", tmp_path)
    assert yaml.safe_load(config.read_text(encoding="utf-8")) == {
        "paths": {"root": "D:/Projects", "retired": True}}
    spec = yaml.safe_load(target.read_text(encoding="utf-8"))
    del spec["config_files"][0]["values"]["paths"]["retired"]
    target.write_text(yaml.safe_dump(spec), encoding="utf-8")
    _deploy_quietly(loader.load(root), tmp_path, prune=True)
    assert yaml.safe_load(config.read_text(encoding="utf-8")) == {"paths": {"root": "D:/Projects"}}


def test_adopt_on_a_target_config_merge_points_to_the_target(tmp_path, monkeypatch):
    import contextlib
    import io
    from agentic import commands

    root, _ = _config_rig()
    output = next(out for out in planner.plan_machine(loader.load(root), "pm") if out.kind == "toml_merge")
    monkeypatch.setattr(commands, "_find_output", lambda reg, path: ("pm", output))
    display = io.StringIO()
    with contextlib.redirect_stdout(display):
        assert commands.cmd_adopt(loader.load(root), str(tmp_path / "settings.toml")) == 1
    assert "target 'tool-config'" in display.getvalue()
    assert "target spec or machine profile" in display.getvalue()


def test_classify_create_for_absent_path():
    o = planner.plan_machine(reg, "example-linux")[0]
    st = classify_output(reg, "example-linux", o, {"machines": {}})
    # ~/ContextTree/... does not exist on this box → create
    assert st.state in ("create", "merge")

def test_plain_document_is_clean_concatenation():
    doc = render.plain_document([("identity/a.md", "alpha\nline2"), ("context/b.md", "beta")])
    assert doc == "alpha\nline2\n\nbeta\n"
    assert "begin:" not in doc and "DO NOT EDIT" not in doc

def test_split_live_sections_attributes_edits():
    base = [("identity/a.md", "alpha one\nalpha two"),
            ("identity/b.md", "beta one"),
            ("context/c.md", "gamma one\ngamma two")]
    live = render.plain_document(base)
    # unchanged → each region maps back verbatim, in document order
    assert render.split_live_sections(base, live) == [
        ("identity/a.md", "alpha one\nalpha two"),
        ("identity/b.md", "beta one"),
        ("context/c.md", "gamma one\ngamma two")]
    # edit inside the middle section only → that one source changes, others intact
    edited = live.replace("beta one", "beta one EDITED\nbeta two")
    out = dict(render.split_live_sections(base, edited))
    assert out["identity/b.md"] == "beta one EDITED\nbeta two"
    assert out["identity/a.md"] == "alpha one\nalpha two"
    assert out["context/c.md"] == "gamma one\ngamma two"

def test_split_live_sections_keeps_repeated_source_regions_distinct():
    """One partial split around a generated region (a project node's prose either side of
    its generated `## Navigation` repo roster) contributes TWO regions. The carve must keep
    them separate and ordered — a source-keyed map would collapse them to the last one, so
    adopt would silently drop the head half of the prose."""
    base = [("context/p.md", "# Project\n\n## Navigation\n\nrouting prose"),
            (render.GENERATED_NAV, "- `acore/` — shared defaults"),
            ("context/p.md", "## Tools\n\nthe tools"),
            (render.GENERATED_SECTION, "### Documents\n\n- a doc")]
    live = render.plain_document(base)
    carved = render.split_live_sections(base, live)
    assert [s for s, _ in carved] == [
        "context/p.md", render.GENERATED_NAV, "context/p.md", render.GENERATED_SECTION]
    # the partial's own regions rejoin to exactly the prose it was deployed from
    assert render.rejoin_regions(carved, "context/p.md") == (
        "# Project\n\n## Navigation\n\nrouting prose\n\n## Tools\n\nthe tools")

def test_split_live_sections_attributes_an_edit_after_a_generated_region():
    """An edit in the prose AFTER a generated region routes to the partial, and the
    generated region itself is untouched — the round trip that lets a hand-edited repo
    roster regenerate while the prose around it stays adoptable."""
    base = [("context/p.md", "## Navigation\n\nrouting prose"),
            (render.GENERATED_NAV, "- `acore/` — shared defaults"),
            ("context/p.md", "## Tools\n\nthe tools")]
    live = render.plain_document(base).replace("the tools", "the tools EDITED")
    carved = render.split_live_sections(base, live)
    assert render.rejoin_regions(carved, "context/p.md") == (
        "## Navigation\n\nrouting prose\n\n## Tools\n\nthe tools EDITED")
    assert render.rejoin_regions(carved, render.GENERATED_NAV) == "- `acore/` — shared defaults"

def test_strip_frontmatter():
    skill = next(iter(reg.skills.values()))
    rendered = render.render_skill(skill, "overlay-harness")
    assert rendered.startswith("---")
    body = render.strip_frontmatter(rendered)
    assert not body.lstrip().startswith("---")
    assert skill.body.split("\n", 1)[0] in body

def test_overlay_harness_skill_keeps_declared_scripts():
    """A skill's `scripts:` (agent abilities) reaches the deployed overlay-harness SKILL.md
    as authored; the other targets' standard frontmatter never carries it."""
    from dataclasses import replace as _replace
    skill = next(iter(reg.skills.values()))
    decl = [{"name": "status", "file": "scripts/read_logs.py", "effect": "read",
             "argv": ["status"], "env": ["API_CONTROLLER_URL"],
             "args": {"since": {"type": "string", "pattern": "^[0-9]{1,4}[mhd]$"}}}]
    s = _replace(skill, frontmatter={**skill.frontmatter, "scripts": decl})
    fm = yaml.safe_load(render.render_skill(s, "overlay-harness").split("---")[1])
    assert fm["scripts"] == decl
    assert "scripts" not in render.render_skill(s, "claude-code").split("---")[1]
    assert "scripts" not in yaml.safe_load(render.render_skill(skill, "overlay-harness").split("---")[1])

def test_rewrite_registry_body_preserves_frontmatter(tmp_path=None):
    import tempfile
    from dataclasses import replace as _replace  # noqa: F401

    from agentic.commands import _rewrite_registry_body

    tmp = Path(tempfile.mkdtemp())
    f = tmp / "registry" / "identity" / "x.md"
    f.parent.mkdir(parents=True)
    f.write_text("---\naudience: [overlay-harness]\n---\nold body line\n", encoding="utf-8")
    stub = loader.Registry(root=tmp, partials={}, skills={}, servers={},
                           projects={}, targets={}, machines={})
    _rewrite_registry_body(stub, "identity/x.md", "new body line")
    out = f.read_text(encoding="utf-8")
    assert "audience: [overlay-harness]" in out          # frontmatter preserved
    assert "new body line" in out and "old body line" not in out

def test_machine_guard_refuses_cross_os():
    from agentic.commands import _local_os, cmd_deploy
    other = "example-linux" if _local_os() != "linux" else "example-windows"
    assert cmd_deploy(reg, other, dry_run=True, force=False, root=None) == 2

def test_sandbox_deploy_writes_lock_and_files():
    from agentic.io import safe_rel
    root = _sandbox_deploy("example-linux")
    assert (root / ".deploy-lock.json").exists()
    agents = next(o for o in planner.plan_machine(reg, "example-linux")
                  if o.deploy_path.endswith("AGENTS.md"))
    assert (root / safe_rel(agents.deploy_path)).read_text(encoding="utf-8") == agents.content

def test_deploy_captures_harvest_drift_to_inbox():
    import yaml as _yaml

    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    root = _sandbox_deploy("example-windows")
    skill = next(o for o in planner.plan_machine(reg, "example-windows")
                 if o.drift_policy == "harvest" and o.kind == "text")
    deployed = root / safe_rel(skill.deploy_path)
    edited = deployed.read_text(encoding="utf-8") + "\n## Curator improvement\nbetter\n"
    deployed.write_text(edited, encoding="utf-8", newline="\n")

    assert cmd_deploy(reg, "example-windows", dry_run=False, force=False, root=root) == 0
    candidates = [d for d in (_inbox(root)).iterdir() if d.is_dir()]
    assert len(candidates) == 1
    meta = _yaml.safe_load((candidates[0] / "meta.yaml").read_text(encoding="utf-8"))
    assert meta["registry_path"] == skill.sources[0]
    assert meta["kind"] == "drift"
    assert meta["source"]["machine"] == "example-windows"
    assert meta["base_hash"].startswith("sha256:")
    payload = (candidates[0] / "SKILL.md").read_text(encoding="utf-8")
    assert "## Curator improvement" in payload                 # proposal survived
    assert deployed.read_text(encoding="utf-8") == skill.content   # registry reinstated

def test_classify_resolved_when_live_matches_registry():
    from agentic.commands import classify_output
    from agentic.io import safe_rel, sha256
    root = _sandbox_deploy("example-linux")
    o = next(o for o in planner.plan_machine(reg, "example-linux") if o.kind == "text")
    # simulate a stale lock (e.g. the live file was adopted): hashes no longer match,
    # but disk already equals the fresh render → must be `resolved`, never `conflict`
    stale_lock = {"machines": {"example-linux": {"files": {
        o.deploy_path: {"source_hash": "sha256:stale", "deployed_hash": "sha256:stale"},
    }}}}
    st = classify_output(reg, "example-linux", o, stale_lock, root=root)
    assert st.state == "resolved", st.state
    assert (root / safe_rel(o.deploy_path)).exists()
    assert sha256(o.content) != "sha256:stale"

def test_env_overlay_merge_semantics():
    template = (TEST_CONNECTION / "env/gws.env.example").read_text(encoding="utf-8")
    merged = render.merge_env(template, "WORKSPACE_MCP_PORT=9999\nNEW_KEY=added\n")
    assert "WORKSPACE_MCP_PORT=9999" in merged          # overlay wins
    assert "WORKSPACE_MCP_PORT=8000" not in merged
    assert "USER_GOOGLE_EMAIL=user@example.com" in merged   # template kept
    assert "NEW_KEY=added" in merged                    # overlay-only key appended

def test_split_live_sections_flags_boundary_spanning_edit():
    base = [("identity/a.md", "alpha"), ("context/b.md", "beta")]
    live = render.plain_document(base)
    # collapse the gap between the two sections — the edit straddles the boundary
    spanning = live.replace("alpha\n\nbeta", "alpha and beta merged")
    assert render.split_live_sections(base, spanning) is None

def test_zip_bytes_deterministic():
    from agentic.io import zip_bytes
    a = zip_bytes("gws/SKILL.md", "body text")
    b = zip_bytes("gws/SKILL.md", "body text")
    assert a == b                                   # fixed timestamp → stable hashes
    assert zip_bytes("gws/SKILL.md", "other") != a

def test_lane_partition_is_total_and_clean():
    # every output is exactly one lane; all MCP wiring + env is connections, all
    # prose is content — no output straddles the moat boundary
    for machine in ("example-linux", "example-windows"):
        for o in planner.plan_machine(reg, machine):
            assert o.lane in ("content", "connections"), o.deploy_path
            if o.kind in ("env", "yaml_merge", "json_merge", "json"):
                assert o.lane == "connections", o.deploy_path
            else:
                assert o.lane == "content" and o.kind in ("text", "zip"), o.deploy_path

def test_lane_deploy_preserves_other_lanes_lock():
    import json as _json

    from agentic.commands import cmd_deploy
    rig = _full_windows_rig()
    root = Path(__import__("tempfile").mkdtemp(prefix="ae-lanes-"))
    assert cmd_deploy(rig, "example-windows", dry_run=False, force=False,
                      root=root) == 0                # full deploy: both lanes locked
    lock = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8"))
    files = lock["machines"]["example-windows"]["files"]
    content_paths = [p for p in files if p.endswith(("CLAUDE.md", "AGENTS.md"))]
    assert content_paths, "expected content entries after a full deploy"

    # connections-only redeploy must keep every content entry intact
    assert cmd_deploy(rig, "example-windows", dry_run=False, force=False,
                      root=root, lane="connections") == 0
    lock2 = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8"))
    files2 = lock2["machines"]["example-windows"]["files"]
    for p in content_paths:
        assert files2.get(p) == files[p], f"content lock entry lost: {p}"
    # the connections lane still ran: its merges re-applied into the sandbox and each merge
    # path keeps a key-only lock record (no content, no hash) naming the entries it owns
    from agentic.io import safe_rel
    for conn in ("~/.claude.json", "~/.gemini/config/mcp_config.json"):
        assert (root / safe_rel(conn)).is_file(), f"connections lane lost {conn}"
    rec = files2["~/.gemini/config/mcp_config.json"]
    assert rec["kind"] == "json_merge" and rec["owned_keys"]
    assert all(k.startswith("mcpServers.") for k in rec["owned_keys"])
    assert "source_hash" not in rec and "deployed_hash" not in rec

def test_json_merge_preserves_user_entries():
    import json as _json
    import tempfile

    from agentic.commands import _apply_json_merge
    from agentic.io import safe_rel
    perm = next(o for o in planner.plan_machine(reg, "example-windows")
                if o.kind == "json_merge" and o.target == "antigravity"
                and o.deploy_path.endswith("/config.json"))
    root = Path(tempfile.mkdtemp(prefix="ae-jsonmerge-"))
    tgt = root / safe_rel(perm.target_file)
    tgt.parent.mkdir(parents=True)
    live = {
        "sidecars": {"daily-analysis": {"enabled": False, "projectId": "abc"}},
        "userSettings": {"globalPermissionGrants": {"allow": [
            "command(Get-ChildItem)",
            "command(Select-String)",
            "mcp(http://localhost:8000/mcp)",
            "mcp(gws-mcp-local/some_stale_tool)",
        ]}},
        "otherTopLevel": True,
    }
    tgt.write_text(_json.dumps(live, indent=2), encoding="utf-8")

    assert _apply_json_merge(perm, root)
    merged = _json.loads(tgt.read_text(encoding="utf-8"))
    allow = merged["userSettings"]["globalPermissionGrants"]["allow"]
    assert "command(Get-ChildItem)" in allow                  # user grant preserved
    assert "mcp(http://localhost:8000/mcp)" in allow          # not ours (no alias prefix)
    assert "mcp(gws-mcp-local/some_stale_tool)" not in allow  # ours: stale entry replaced
    assert "mcp(gws-mcp-local/search_drive_files)" in allow   # ours: canonical set in
    assert merged["sidecars"]["daily-analysis"]["projectId"] == "abc"   # untouched
    assert merged["otherTopLevel"] is True

def test_adopt_round_trips_a_skill_edit():
    from agentic.commands import cmd_adopt, cmd_deploy, cmd_harvest
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    deployed = tmp / "home/ContextTree/skills/productivity/gws/SKILL.md"
    deployed.write_text(deployed.read_text(encoding="utf-8")
                        + "\n## Learned in the field\nnew guidance\n",
                        encoding="utf-8", newline="\n")
    assert cmd_harvest(treg, "rig", adopt_all=False) == 0   # surfaces the candidate
    assert cmd_adopt(treg, str(deployed)) == 0              # routes body back
    src = (tmp / "registry/skills/gws/SKILL.md").read_text(encoding="utf-8")
    assert "## Learned in the field" in src
    assert src.startswith("---\nname: gws\n")               # frontmatter preserved
    # convergence closes the loop: the next deploy relocks without --force
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0

def test_adopt_routes_multipartial_section_edit():
    from agentic.commands import cmd_adopt, cmd_deploy
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    soul = tmp / "home/ContextTree/SOUL.md"                     # 4 identity partials
    text = soul.read_text(encoding="utf-8")
    assert "DO NOT EDIT" not in text and "begin:" not in text   # clean artifact
    # derive the edit anchor from the registry itself — identity prose is rewritten
    # freely, and the suite must never depend on specific wording
    anchor = treg.partials["identity/who-i-am.md"].body.splitlines()[0]
    assert anchor in text
    soul.write_text(text.replace(anchor, anchor + " EDITED-IN-PLACE", 1),
                    encoding="utf-8", newline="\n")
    assert cmd_adopt(treg, str(soul)) == 0                  # reconstructs + routes
    who = (tmp / "registry/identity/who-i-am.md").read_text(encoding="utf-8")
    sec = (tmp / "registry/identity/security.md").read_text(encoding="utf-8")
    assert "EDITED-IN-PLACE" in who                        # routed to the right partial
    assert "EDITED-IN-PLACE" not in sec                    # the others untouched
    # convergence: a fresh registry load (as the CLI does each run) re-renders to
    # match the live file → `resolved`, so the next deploy relocks without --force
    assert cmd_deploy(loader.load(tmp), "rig", dry_run=False, force=False) == 0

def test_mixed_agents_md_protects_prose_regenerates_doc_block():
    """A project AGENTS.md is user prose + a generated document block in ONE file. The prose
    is protected (a hand-edit drifts and adopts back to its partial); the generated block is
    not (a hand-edit of it never blocks deploy and is silently regenerated). Marker-free:
    the split lives in the lockfile, nothing is written into the deployed file."""
    from agentic import lockfile, render
    from agentic.commands import classify_output, cmd_adopt, cmd_deploy
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    f = tmp / "home/ContextTree/Projects/Example Project/AGENTS.md"
    text = f.read_text(encoding="utf-8")
    assert "## Example Project — Documents" in text         # generated titles block present (H2)
    assert "<!-- " not in text                              # marker-free (invariant #5)

    o = next(o for o in planner.plan_machine(treg, "rig")
             if o.deploy_path.endswith("Projects/Example Project/AGENTS.md"))
    assert o.drift_policy == "protect" and o.sources == ["context/projects/example-project.md"]
    assert any(render.is_generated_source(s) for s, _ in o.section_bodies)

    def state():
        return classify_output(treg, "rig", o, lockfile.load(tmp)).state
    assert state() == "unchanged"

    # 1. hand-edit ONLY the generated block → not protected drift; deploy regenerates it
    f.write_text(text.replace("## Example Project — Documents",
                              "## Example Project — Documents\n\n- BOGUS TITLE"),
                 encoding="utf-8", newline="\n")
    assert state() == "unchanged", "a generated-block edit must not surface as prose drift"
    before = sorted(_inbox(tmp).iterdir()) if _inbox(tmp).exists() else []
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0   # NOT blocked
    assert "BOGUS TITLE" not in f.read_text(encoding="utf-8")          # regenerated
    after = sorted(_inbox(tmp).iterdir()) if _inbox(tmp).exists() else []
    assert before == after, "a generated-block edit must not capture an inbox candidate"

    # 2. hand-edit the PROSE → protected drift; deploy blocks; adopt routes ONLY the prose
    anchor = treg.partials["context/projects/example-project.md"].body.splitlines()[0]
    cur = f.read_text(encoding="utf-8")
    assert anchor in cur
    f.write_text(cur.replace(anchor, anchor + " PROSE-EDIT", 1),
                 encoding="utf-8", newline="\n")
    assert state() == "drift"
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 1   # protected, blocked
    assert cmd_adopt(treg, str(f)) == 0
    src = (tmp / "registry/context/projects/example-project.md").read_text(encoding="utf-8")
    assert "PROSE-EDIT" in src                              # prose routed back to its partial
    assert "## Example Project — Documents" not in src      # generated block never leaks in
    assert "**Domain:**" not in src                         # machine-derived line never leaks

def test_protect_drift_blocks_then_force_captures():
    from agentic.commands import cmd_deploy
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    soul = tmp / "home/ContextTree/SOUL.md"                     # drift_policy: protect
    soul.write_text(soul.read_text(encoding="utf-8") + "\nrogue edit\n",
                    encoding="utf-8", newline="\n")
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 1   # refused
    assert "rogue edit" in soul.read_text(encoding="utf-8")           # untouched
    assert cmd_deploy(treg, "rig", dry_run=False, force=True) == 0    # captured + reinstated
    assert "rogue edit" not in soul.read_text(encoding="utf-8")
    captured = [d for d in (_inbox(tmp)).iterdir() if (d / "SOUL.md").exists()]
    assert captured, "forced protect overwrite must capture to inbox first"

def test_env_drift_is_never_captured_to_inbox():
    from agentic.commands import cmd_deploy
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    env = tmp / "home/gws/.env"
    assert env.exists()
    env.write_text(env.read_text(encoding="utf-8") + "SECRET_KEY=hunter2\n",
                   encoding="utf-8", newline="\n")
    assert cmd_deploy(treg, "rig", dry_run=False, force=True) == 0    # overwrites
    assert "SECRET_KEY" not in env.read_text(encoding="utf-8")
    inbox = _inbox(tmp)
    leaked = [f for f in inbox.rglob("*") if f.is_file()
              and "hunter2" in f.read_text(encoding="utf-8", errors="ignore")]
    assert not leaked, "secrets must never reach the tracked inbox/"

def test_classify_conflict_and_untracked_states():
    from dataclasses import replace as _replace

    from agentic.commands import classify_output
    from agentic.io import safe_rel
    root = _sandbox_deploy("example-linux")
    import json as _json
    lock = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8"))
    o = next(x for x in planner.plan_machine(reg, "example-linux") if x.kind == "text")
    # the roster file is prose + a generated block (section-aware); this test pins the
    # whole-file compare, so drop the section split.
    o = _replace(o, section_bodies=[])
    dest = root / safe_rel(o.deploy_path)
    dest.write_text(dest.read_text(encoding="utf-8") + "\nlocal edit\n",
                    encoding="utf-8", newline="\n")
    # edited in place AND registry changed → conflict
    o2 = _replace(o, content=o.content + "\nregistry change\n")
    assert classify_output(reg, "example-linux", o2, lock, root=root).state == "conflict"
    # a file we never deployed, that doesn't match the render → conflict (untracked)
    del lock["machines"]["example-linux"]["files"][o.deploy_path]
    st = classify_output(reg, "example-linux", o, lock, root=root)
    assert (st.state, st.detail) == ("conflict", "untracked existing file")

def test_target_filter_deploys_subset_and_preserves_lock():
    import json as _json
    import tempfile

    from agentic.commands import cmd_deploy
    rig = _full_windows_rig()
    root = Path(tempfile.mkdtemp(prefix="ae-target-"))
    assert cmd_deploy(rig, "example-windows", dry_run=False, force=False, root=root) == 0
    files0 = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8")
                         )["machines"]["example-windows"]["files"]
    assert cmd_deploy(rig, "example-windows", dry_run=False, force=False, root=root,
                      target="claude-app") == 0
    files1 = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8")
                         )["machines"]["example-windows"]["files"]
    assert set(files1) == set(files0), "a target-filtered deploy must not drop entries"
    assert cmd_deploy(rig, "example-windows", dry_run=True, force=False,
                      target="no-such-tool") == 2

def test_duplicate_identities_fail_loudly():
    import tempfile

    from agentic.loader import RegistryError, _load_dir_of_yaml
    tmp = Path(tempfile.mkdtemp(prefix="ae-dup-"))
    (tmp / "a.yaml").write_text("name: same-box\nos: linux\n", encoding="utf-8")
    (tmp / "b.yaml").write_text("name: same-box\nos: windows\n", encoding="utf-8")
    try:
        _load_dir_of_yaml(tmp, key="name")
        raise AssertionError("expected RegistryError for duplicate name")
    except RegistryError as e:
        assert "same-box" in str(e)

def test_review_candidate_listing_and_staleness():
    from agentic import review
    from agentic.commands import cmd_deploy
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    deployed = tmp / "home/ContextTree/skills/productivity/gws/SKILL.md"
    deployed.write_text(deployed.read_text(encoding="utf-8")
                        + "\n## Field note\nrefined by the curator\n",
                        encoding="utf-8", newline="\n")
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0  # captures drift
    cands = review.load_candidates(treg)
    assert len(cands) == 1
    c = cands[0]
    assert c["registry_path"] == "skills/gws/SKILL.md" and c["acceptable"]
    assert any(r["t"] == "ins" and "Field note" in (r["r"] or "") for r in c["diff"])
    assert c["stale"] is False                      # registry untouched since capture
    skill_src = tmp / "registry/skills/gws/SKILL.md"
    skill_src.write_text(skill_src.read_text(encoding="utf-8")
                         + "\nregistry moved on\n", encoding="utf-8", newline="\n")
    assert review.load_candidates(loader.load(tmp))[0]["stale"] is True

def test_review_accept_routes_and_logs():
    import json as _json

    from agentic import review
    treg, tmp = _temp_registry()
    payload = ("---\nname: gws\ndescription: x\n---\n\n"
               + treg.skills["gws"].body + "\n\n## Field note\nadopted via console\n")
    _plant_candidate(tmp, "t1--rig--gws-skill", _skill_meta(), "SKILL.md", payload)
    out = review.decide(treg, "t1--rig--gws-skill", "accept", "useful refinement")
    assert out["ok"] and out["changed"] == ["skills/gws/SKILL.md"]
    src = (tmp / "registry/skills/gws/SKILL.md").read_text(encoding="utf-8")
    assert "## Field note" in src and src.startswith("---\nname: gws\n")
    assert not (_inbox(tmp) / "t1--rig--gws-skill").exists()
    line = _json.loads((_inbox(tmp) / "decisions.jsonl")
                       .read_text(encoding="utf-8").splitlines()[-1])
    assert (line["decision"], line["reason"]) == ("accept", "useful refinement")
    # idempotent accept of identical content: nothing to change, still a clean ok
    _plant_candidate(tmp, "t2--rig--gws-skill", _skill_meta(), "SKILL.md", payload)
    out2 = review.decide(loader.load(tmp), "t2--rig--gws-skill", "accept", "")
    assert out2["ok"] and out2["changed"] == []

def test_review_propose_edit_round_trips_through_accept():
    """A prompt-library save lands an inbox candidate the existing Accept path merges —
    the console never writes registry/ directly (invariant #3)."""
    from agentic import review
    treg, tmp = _temp_registry()

    # edit a skill in the console → propose
    body = treg.skills["gws"].body + "\n\n## Console edit\nfrom the prompt library\n"
    out = review.propose_edit(treg, "skill", "gws", body, "tightened wording")
    assert out["ok"] and out["registry_path"] == "skills/gws/SKILL.md"
    assert "--console--gws-skill" in out["id"]
    assert (_inbox(tmp) / out["id"] / "meta.yaml").is_file()

    # it lists as an acceptable candidate with the insertion visible in the diff
    cand = next(c for c in review.load_candidates(treg) if c["id"] == out["id"])
    assert cand["acceptable"] and cand["registry_path"] == "skills/gws/SKILL.md"
    assert any(r["t"] == "ins" and "Console edit" in (r["r"] or "") for r in cand["diff"])

    # accept routes the edit into the registry body, frontmatter preserved
    acc = review.decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"] and acc["changed"] == ["skills/gws/SKILL.md"]
    src = (tmp / "registry/skills/gws/SKILL.md").read_text(encoding="utf-8")
    assert "## Console edit" in src and src.startswith("---\nname: gws\n")
    assert not (_inbox(tmp) / out["id"]).exists()

    # a partial edit is proposable too (its rel is the registry_path verbatim)
    prel = sorted(treg.partials)[0]
    pout = review.propose_edit(loader.load(tmp), "partial", prel,
                               treg.partials[prel].body + "\n\nappended.\n", "")
    assert pout["ok"] and pout["registry_path"] == prel
    pcand = next(c for c in review.load_candidates(loader.load(tmp))
                 if c["id"] == pout["id"])
    assert pcand["acceptable"]

    # unknown ident / kind are refused without writing anything
    assert not review.propose_edit(treg, "skill", "no-such-skill", "x", "")["ok"]
    assert not review.propose_edit(treg, "bogus", "x", "x", "")["ok"]

def test_review_reject_logs_and_removes():
    import json as _json

    from agentic import review
    treg, tmp = _temp_registry()
    before = (tmp / "registry/skills/gws/SKILL.md").read_text(encoding="utf-8")
    _plant_candidate(tmp, "t1--rig--gws-skill", _skill_meta(), "SKILL.md", "rubbish")
    out = review.decide(treg, "t1--rig--gws-skill", "reject", "not wanted")
    assert out["ok"] and out["changed"] == []
    assert (tmp / "registry/skills/gws/SKILL.md").read_text(encoding="utf-8") == before
    assert not (_inbox(tmp) / "t1--rig--gws-skill").exists()
    line = _json.loads((_inbox(tmp) / "decisions.jsonl")
                       .read_text(encoding="utf-8").splitlines()[-1])
    assert line["decision"] == "reject"
    # traversal / bogus ids are refused without touching anything
    assert not review.decide(treg, "../registry", "reject", "")["ok"]
    assert not review.decide(treg, "nope", "reject", "")["ok"]
    assert not review.decide(treg, "t1", "maybe", "")["ok"]

def test_review_multisource_capture_and_accept():
    import yaml as _y

    from agentic import review
    from agentic.commands import cmd_deploy
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    soul = tmp / "home/ContextTree/SOUL.md"
    live = soul.read_text(encoding="utf-8")
    anchor = treg.partials["identity/who-i-am.md"].body.splitlines()[0]
    soul.write_text(live.replace(anchor, anchor + " EDITED-VIA-CONSOLE", 1),
                    encoding="utf-8", newline="\n")
    # SOUL.md is protect: --force overwrites but captures first, sections included
    assert cmd_deploy(treg, "rig", dry_run=False, force=True) == 0
    cand = next(p for p in (_inbox(tmp)).iterdir() if p.is_dir())
    meta = _y.safe_load((cand / "meta.yaml").read_text(encoding="utf-8"))
    assert meta["registry_path"] == "" and len(meta["sources"]) > 1
    assert meta["sections"] and any(s["source"] == "identity/who-i-am.md"
                                    for s in meta["sections"])
    c = next(c for c in review.load_candidates(treg) if c["id"] == cand.name)
    assert c["acceptable"]                       # sections make it mechanically routable
    out = review.decide(treg, cand.name, "accept", "")
    assert out["ok"] and out["changed"] == ["identity/who-i-am.md"]
    body = (tmp / "registry/identity/who-i-am.md").read_text(encoding="utf-8")
    assert "EDITED-VIA-CONSOLE" in body

def test_review_refuses_unroutable_candidates():
    from agentic import review
    treg, tmp = _temp_registry()
    # non-Markdown registry path: prose stays prose — never routed mechanically
    meta = _skill_meta(rp="mcp/servers.yaml")
    meta["sources"] = ["mcp/servers.yaml"]
    _plant_candidate(tmp, "t1--rig--cfg", meta, "servers.yaml", "servers: {}")
    c = next(c for c in review.load_candidates(treg) if c["id"] == "t1--rig--cfg")
    assert not c["acceptable"] and "not Markdown prose" in c["accept_note"]
    assert not review.decide(treg, "t1--rig--cfg", "accept", "")["ok"]
    assert (_inbox(tmp) / "t1--rig--cfg").exists()   # failed accept keeps the candidate
    # boundary-straddling multi-source edit: split fails, accept reports manual
    meta2 = {"registry_path": "", "kind": "drift", "source": {}, "base_hash": "",
             "deploy_path": "", "sources": ["identity/who-i-am.md",
                                            "identity/operating-rules.md"],
             "captured_at": "", "note": "",
             "sections": [{"source": "identity/who-i-am.md", "text": "alpha\nbeta"},
                          {"source": "identity/operating-rules.md", "text": "gamma"}]}
    _plant_candidate(tmp, "t2--rig--doc", meta2, "DOC.md", "alpha\nMERGED\n")
    # the synthetic section text ("alpha\nbeta"/"gamma") never matches the real partial
    # bodies, so this candidate also reads as stale (P0's gate) — force past that to
    # exercise the boundary-split failure this test actually targets.
    out = review.decide(treg, "t2--rig--doc", "accept", "", force=True)
    assert not out["ok"] and "boundary" in out["error"]
    assert (_inbox(tmp) / "t2--rig--doc").exists()

def test_review_http_smoke():
    import http.client
    import json as _json
    import threading

    from agentic import review
    treg, tmp = _temp_registry()
    _plant_candidate(tmp, "t1--rig--gws-skill", _skill_meta(), "SKILL.md", "x")
    server = review.make_server(treg, 0)            # ephemeral port, 127.0.0.1 only
    assert server.server_address[0] == "127.0.0.1"
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
        conn.request("GET", "/api/state")
        r = conn.getresponse()
        state = _json.loads(r.read())
        assert r.status == 200 and len(state["candidates"]) == 1
        assert state["prompts"]["skills"]
        assert any(g["slug"] == "example-project" for g in state["graphs"])   # graph tab data
        # POST /api/graph proposes a kind:graph candidate (writes inbox/ only)
        gbody = _json.dumps({"slug": "example-project", "documents": [
            {"id": "HTTPDOC", "name": "Via HTTP", "description": "d",
             "dateModified": "2026-06-20"}], "reason": "smoke"})
        conn.request("POST", "/api/graph", gbody, {"Content-Type": "application/json"})
        r = conn.getresponse()
        gout = _json.loads(r.read())
        assert r.status == 200 and gout["ok"] and (_inbox(tmp) / gout["id"]).is_dir()
        conn.request("GET", "/")
        r = conn.getresponse()
        assert r.status == 200 and b"Operator Console" in r.read()
        conn.request("GET", "/no-such-file.js")
        assert conn.getresponse().status == 404
        body = _json.dumps({"id": "t1--rig--gws-skill", "decision": "reject"})
        conn.request("POST", "/api/decide", body,
                     {"Content-Type": "application/json"})
        r = conn.getresponse()
        assert r.status == 200 and _json.loads(r.read())["ok"]
        assert not (_inbox(tmp) / "t1--rig--gws-skill").exists()
        body = _json.dumps({"id": "missing", "decision": "reject"})
        conn.request("POST", "/api/decide", body,
                     {"Content-Type": "application/json"})
        assert conn.getresponse().status == 400
    finally:
        server.shutdown()
        server.server_close()

def test_review_reload_endpoint_rereads_disk_and_survives_a_broken_registry():
    """The "Reload from disk" button. GET /api/state answers from the cached registry (it's
    polled); POST /api/reload is the only path that re-runs loader.load(). A broken overlay
    must NOT take the console down with it — the last good registry stays live."""
    import http.client
    import json as _json
    import threading

    from agentic import review
    treg, tmp = _temp_registry()
    server = review.make_server(treg, 0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1])

        # A skill added to the overlay AFTER startup is invisible to the cached state...
        skill_dir = tmp / "registry" / "local" / "skills" / "late-skill"
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: late-skill\ndescription: added after startup\n"
            "version: 0.1.0\ncategory: general\ntargets: [overlay-harness]\n---\n\nBody.\n",
            encoding="utf-8")
        conn.request("GET", "/api/state")
        cached = _json.loads(conn.getresponse().read())
        assert not any(s["name"] == "late-skill" for s in cached["prompts"]["skills"])

        # ...until the explicit reload, which re-reads registry/ + registry/local/.
        conn.request("POST", "/api/reload", "{}", {"Content-Type": "application/json"})
        r = conn.getresponse()
        out = _json.loads(r.read())
        assert r.status == 200 and out["ok"]
        assert any(s["name"] == "late-skill" for s in out["state"]["prompts"]["skills"])

        # A half-saved YAML answers 400 and leaves the server on its last good registry.
        (skill_dir / "SKILL.md").write_text("---\nname: [unclosed\n", encoding="utf-8")
        conn.request("POST", "/api/reload", "{}", {"Content-Type": "application/json"})
        r = conn.getresponse()
        bad = _json.loads(r.read())
        assert r.status == 400 and bad["ok"] is False and bad["error"]
        conn.request("GET", "/api/state")
        still = _json.loads(conn.getresponse().read())
        assert any(s["name"] == "late-skill" for s in still["prompts"]["skills"])
    finally:
        server.shutdown()
        server.server_close()


def test_deploy_refuses_example_template_but_allows_sandbox():
    from agentic.commands import cmd_deploy
    root = Path(__import__("tempfile").mkdtemp(prefix="ae-ex-deploy-"))
    # a real deploy (no --dry-run, no --root) of a template is refused before it can write
    assert cmd_deploy(reg, "example-windows", dry_run=False, force=False, root=None) == 2
    # sandboxing it (--root) is allowed — the quick-start rehearsal path
    assert cmd_deploy(reg, "example-windows", dry_run=False, force=False, root=root) == 0

# (removed) test_yaml_merge_preserves_user_entries — the mcp yaml_merge into overlay harness's
# config.yaml became a whole-file mcp.json (kind='json'); merge-preservation is still
# covered for the json_merge lane by test_json_merge_preserves_user_entries.

# (removed) test_yaml_merge_leaf_path_preserves_siblings and
# test_yaml_merge_whole_key_settings_preserve_unrelated_top_level — the overlay harness
# config.yaml settings/mcp yaml_merge lane retired with overlay harness. overlay harness writes a
# whole-file mcp.json (kind='json'); no target emits kind='yaml_merge' anymore.

def test_cmd_diff_smoke():
    import contextlib
    import io

    from agentic.commands import cmd_deploy, cmd_diff

    treg, _tmp = _temp_registry()
    # deploy first so cmd_diff sees [unchanged] rather than [create]
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cmd_diff(treg, "rig", lane="all")
    assert rc == 0
    report = out.getvalue()
    assert "drift report for rig" in report
    assert "[unchanged" in report   # at least one unchanged after a clean deploy

    # unknown machine returns 2
    out2 = io.StringIO()
    with contextlib.redirect_stdout(out2):
        rc2 = cmd_diff(treg, "no-such-machine")
    assert rc2 == 2

def test_cmd_graph_smoke():
    import contextlib
    import io

    from agentic.commands import cmd_graph

    treg, _tmp = _temp_registry()

    # no project: lists all graphs, returns 0
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cmd_graph(treg, None, "documents")
    assert rc == 0
    assert "example-project" in out.getvalue()

    # valid project + valid query: returns 0
    out2 = io.StringIO()
    with contextlib.redirect_stdout(out2):
        rc2 = cmd_graph(treg, "example-project", "documents")
    assert rc2 == 0

    # valid project + invalid query name: returns 2
    out3 = io.StringIO()
    with contextlib.redirect_stdout(out3):
        rc3 = cmd_graph(treg, "example-project", "invalid_query_name")
    assert rc3 == 2

    # invalid project: returns 2
    out4 = io.StringIO()
    with contextlib.redirect_stdout(out4):
        rc4 = cmd_graph(treg, "nonexistent-project", "documents")
    assert rc4 == 2

def test_cmd_connectors_smoke():
    import contextlib
    import importlib
    import io

    sys.path.insert(0, str(REPO_ROOT / "build"))
    mitos_mod = importlib.import_module("mitos")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = mitos_mod._cmd_connectors(None)
    assert rc == 0
    assert "available connectors" in out.getvalue()

def test_cmd_peek_prints_content_via_the_mock_backend():
    """Console-only verb behind review.peek_identity_effort (docs/implemented-document-identity.md):
    no staging, no proposing, just the raw content on stdout."""
    import argparse
    import contextlib
    import importlib
    import io

    sys.path.insert(0, str(REPO_ROOT / "build"))
    mitos_mod = importlib.import_module("mitos")
    args = argparse.Namespace(store=None, backend="mock", id="F1")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = mitos_mod._cmd_peek(args)
    assert rc == 0
    assert out.getvalue() == "(mock body for F1)"


def test_cmd_peek_reports_a_connector_error_on_stderr():
    import argparse
    import contextlib
    import importlib
    import io

    sys.path.insert(0, str(REPO_ROOT / "build"))
    mitos_mod = importlib.import_module("mitos")
    # no --store and no --backend: connector_for_store(reg, None, ...) can't resolve — this
    # is the "operator forgot --store" case, and it must fail loudly, never guess.
    args = argparse.Namespace(store="not-a-real-server", backend=None, id="F1")
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = mitos_mod._cmd_peek(args)
    assert rc == 1
    assert "connector error" in err.getvalue()


def test_peek_is_registered_as_an_interactive_verb_in_both_shims():
    """Guards the exact failure test_cli_shim_verbs_match_mitos_py describes: an unlisted
    verb would silently fall through to build/compile.py and answer `invalid choice`."""
    for shim in ("mitos", "mitos.cmd"):
        text = (REPO_ROOT / shim).read_text(encoding="utf-8")
        assert "peek" in text.split("MITOS_INTERACTIVE_VERBS")[1].splitlines()[0]


def test_cli_compile_and_mitos_entrypoints():
    import contextlib
    import importlib
    import io

    sys.path.insert(0, str(REPO_ROOT / "build"))
    compile_mod = importlib.import_module("compile")
    mitos_mod = importlib.import_module("mitos")

    # --help exits with 0 for both entrypoints
    for mod in (compile_mod, mitos_mod):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                mod.main(["--help"])
            raise AssertionError("expected SystemExit from --help")
        except SystemExit as e:
            assert e.code == 0

    # mock cmd_compile so no real dist/ write happens
    captured = {}
    orig_compile = compile_mod.commands.cmd_compile
    compile_mod.commands.cmd_compile = lambda reg, dist, target: (captured.update(t=target) or 0)
    try:
        rc = compile_mod.main(["compile", "--target", "overlay-harness"])
        assert rc == 0
        assert captured.get("t") == "overlay-harness"
    finally:
        compile_mod.commands.cmd_compile = orig_compile

    # mock _cmd_connectors so no side effects
    conn_called = []
    orig_conn = mitos_mod._cmd_connectors
    mitos_mod._cmd_connectors = lambda args: conn_called.append(True) or 0
    try:
        rc = mitos_mod.main(["connectors"])
        assert rc == 0 and conn_called
    finally:
        mitos_mod._cmd_connectors = orig_conn

def test_compile_status_stale_then_fresh_then_stale_again():
    """compile_status() is read-only and must track dist/'s manifest.json hashes exactly:
    never compiled -> stale; right after cmd_compile -> fresh; registry edited afterward
    -> stale again (console status pill relies on this three-beat cycle)."""
    from agentic.commands import cmd_compile, compile_status

    r, tmp = _temp_registry()
    dist_dir = tmp / "dist"

    status = compile_status(r, dist_dir)
    assert status["stale"] is True
    assert "rig" in status["stale_machines"]

    assert cmd_compile(r, dist_dir) == 0
    status = compile_status(r, dist_dir)
    assert status["stale"] is False
    assert status["stale_machines"] == []

    # mutate a partial the "rig" machine's SOUL.md renders from, then reload the registry
    # (compile_status takes a Registry, not a filesystem path — it must see the new content)
    # NOTE: must be one of targets/overlay-harness.yaml's context_file.sources — registry/identity/
    # also holds who-i-am-coding.md, which SOUL.md never reads, and glob("*.md") order is
    # filesystem-dependent (this previously picked that file on the Linux CI runner and never
    # on Windows, producing an intermittent false failure here).
    who = tmp / "registry" / "identity" / "who-i-am.md"
    who.write_text(who.read_text(encoding="utf-8") + "\nedited.\n", encoding="utf-8")
    r2 = loader.load(tmp)
    status = compile_status(r2, dist_dir)
    assert status["stale"] is True
    assert "rig" in status["stale_machines"]

def test_compute_deploy_plan_matches_cmd_deploy_dry_run_output():
    """Regression guard for the cmd_deploy refactor: compute_deploy_plan() must produce the
    exact same classification cmd_deploy's dry-run printout is built from — same states, same
    order, same orphan/blocked/clone/skill-warning sets. Sandboxed via --root so this doesn't
    depend on the host OS matching example-linux's profile, and never touches the real lockfile."""
    import contextlib
    import io
    import tempfile

    from agentic.commands import cmd_deploy, compute_deploy_plan

    root = Path(tempfile.mkdtemp(prefix="ae-planmatch-"))
    plan = compute_deploy_plan(reg, "example-linux", root=root)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cmd_deploy(reg, "example-linux", dry_run=True, force=False, root=root)
    assert rc == 0
    printed = out.getvalue()

    for s in plan.statuses:
        assert f"[{s.state:9}] {s.output.deploy_path}" in printed
    for p in plan.orphans:
        assert f"[orphan   ] {p}" in printed
    for w in plan.skill_warnings:
        assert f"[warn     ] {w}" in printed
    assert len(plan.blocked) == printed.count("<-- protected, blocked")


def test_run_deploy_outcome_reports_written_blocked_and_captured():
    from agentic.commands import run_deploy
    treg, tmp = _temp_registry()
    first = run_deploy(treg, "rig", dry_run=False, force=False)
    assert first.rc == 0 and first.error is None and not first.blocked
    assert any(p.endswith("SOUL.md") for p in first.written)
    assert sum(first.counts.values()) == len(first.written)
    soul = tmp / "home/ContextTree/SOUL.md"
    soul.write_text(soul.read_text(encoding="utf-8") + "\nrogue\n", encoding="utf-8")
    preview = run_deploy(treg, "rig", dry_run=True, force=False)
    assert preview.rc == 0 and preview.written == []
    assert [p for p in preview.blocked if p.endswith("SOUL.md")]
    refused = run_deploy(treg, "rig", dry_run=False, force=False)
    assert refused.rc == 1 and refused.written == [] and refused.blocked
    forced = run_deploy(treg, "rig", dry_run=False, force=True)
    assert forced.rc == 0 and forced.captured and forced.blocked == []

def test_deploy_lock_busy_refuses_and_leaves_the_lockfile_untouched():
    import time
    from agentic import lockfile
    from agentic.commands import cmd_deploy, run_deploy
    treg, tmp = _temp_registry()
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    before = (tmp / ".deploy-lock.json").read_bytes()
    with lockfile.deploy_lock(tmp):
        start = time.monotonic()
        real = lockfile.deploy_lock
        lockfile.deploy_lock = lambda base: real(base, wait=0.3)
        try:
            out = run_deploy(treg, "rig", dry_run=False, force=False)
            # a preview never takes the lock, so it is not blocked by one
            assert run_deploy(treg, "rig", dry_run=True, force=False).rc == 0
        finally:
            lockfile.deploy_lock = real
        assert time.monotonic() - start < 5
    assert out.rc == 1 and out.error.startswith("error: deploy in progress (pid")
    assert (tmp / ".deploy-lock.json").read_bytes() == before
    assert not (tmp / ".deploy-lock.json.lock").exists()     # released on exit

def test_stale_deploy_lock_is_broken_by_age():
    import os
    import time
    from agentic.commands import run_deploy
    treg, tmp = _temp_registry()
    lock = tmp / ".deploy-lock.json.lock"
    lock.write_text('{"pid": 1, "started": "long ago"}', encoding="utf-8")
    old = time.time() - 16 * 60
    os.utime(lock, (old, old))
    assert run_deploy(treg, "rig", dry_run=False, force=False).rc == 0
    assert not lock.exists()

def test_two_machines_deployed_in_sequence_keep_both_lock_sections():
    """A2 regression: one .deploy-lock.json carries a section per machine."""
    import copy
    import json

    import yaml as _y
    from agentic.commands import cmd_deploy
    treg, tmp = _temp_registry()
    profile = _y.safe_load((tmp / "machines" / "rig.yaml").read_text(encoding="utf-8"))
    profile["name"] = "rig2"
    profile["paths"] = {k: v.replace("/home/", "/home2/") for k, v in profile["paths"].items()}
    (tmp / "machines" / "rig2.yaml").write_text(_y.safe_dump(profile), encoding="utf-8")
    treg = loader.load(tmp)
    assert cmd_deploy(treg, "rig", dry_run=False, force=False) == 0
    assert cmd_deploy(copy.deepcopy(treg), "rig2", dry_run=False, force=False) == 0
    machines = json.loads((tmp / ".deploy-lock.json").read_text(encoding="utf-8"))["machines"]
    assert {"rig", "rig2"} <= set(machines) and machines["rig"]["files"]

# ── graph --complete-effort (propose-only) ────────────────────────────────────
def _graph_hashes(tmp):
    import hashlib
    root = tmp / "registry"
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for sub in ("graph", "local/graph") if (root / sub).is_dir()
            for p in sorted((root / sub).rglob("*")) if p.is_file()}


def _complete_rig():
    from agentic import loader as loadermod, review
    treg, tmp = _temp_registry()
    out = review.propose_graph_change(
        treg, "example-project",
        documents=[{"id": "EXAMPLEDOCID", "name": "Implemented", "dateModified": "2026-09-01",
                    "parentId": "ship"}],
        efforts=[{"id": "ship", "name": "Ship It", "goal": "g", "keywords": "alias"}])
    assert out["ok"], out
    assert review.decide(treg, out["id"], "accept", "")["ok"]
    return loadermod.load(tmp), tmp


def _run_graph(treg, *args, **kw):
    import contextlib
    import io
    from agentic.commands import cmd_graph
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_graph(treg, *args, **kw)
    return rc, buf.getvalue()


def test_cmd_graph_complete_effort_lands_an_inbox_candidate_only():
    import yaml as _y
    from agentic import loader as loadermod, review
    treg, tmp = _complete_rig()
    before = _graph_hashes(tmp)
    inbox_before = {p.name for p in _inbox(tmp).iterdir()} if _inbox(tmp).is_dir() else set()
    rc, out = _run_graph(treg, "example-project", "documents",
                         complete_effort="ship", evaluation_doc="EXAMPLEDOCID")
    assert rc == 0, out
    assert _graph_hashes(tmp) == before, "the CLI must not write the graph directly"
    new = [p for p in _inbox(tmp).iterdir() if p.name not in inbox_before]
    assert len(new) == 1 and new[0].name in out
    meta = _y.safe_load((new[0] / "meta.yaml").read_text(encoding="utf-8"))
    assert meta["kind"] == "graph" and meta["efforts_touched"] == ["ship"]
    assert '"creativeWorkStatus": "done"' in (new[0] / "graph.jsonld").read_text(encoding="utf-8")
    assert review.decide(treg, new[0].name, "accept", "")["ok"]
    e = next(e for e in loadermod.load(tmp).graphs["example-project"].efforts if e.id == "ship")
    assert (e.status, e.evaluation, e.goal, e.keywords) == ("done", "EXAMPLEDOCID", "g", "alias")


def test_cmd_graph_complete_effort_unknown_effort_returns_2_and_writes_nothing():
    treg, tmp = _complete_rig()
    before = _graph_hashes(tmp)
    inbox_before = sorted(p.name for p in _inbox(tmp).iterdir())
    for args, kw in (((treg, "example-project", "documents"), {"complete_effort": "nope"}),
                     ((treg, None, "documents"), {"complete_effort": "ship"}),
                     ((treg, "example-project", "documents"),
                      {"complete_effort": "ship", "evaluation_doc": "MISSINGDOC"})):
        rc, _out = _run_graph(treg, *args[1:], **kw)
        assert rc == 2, (kw, _out)
    assert _graph_hashes(tmp) == before
    assert sorted(p.name for p in _inbox(tmp).iterdir()) == inbox_before


def test_cmd_graph_evaluation_doc_requires_complete_effort():
    treg, tmp = _complete_rig()
    rc, out = _run_graph(treg, "example-project", "documents", evaluation_doc="EXAMPLEDOCID")
    assert rc == 2 and "--complete-effort" in out


def test_deploy_skipped_machine_exits_nonzero_and_touches_nothing(tmp_path):
    from agentic import commands
    treg, tmp = _temp_registry()
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    treg.skipped_machines["rig"] = ["nonexistent-target"]
    rc = commands.cmd_deploy(treg, "rig", dry_run=False, force=False, root=sandbox)
    assert rc != 0
    assert list(sandbox.iterdir()) == []



def test_cmd_graph_complete_effort_keeps_a_multi_goal_work_items_goals():
    """`graph --complete-effort` sends no `goals`, so the Work item's goal list and its goal
    documents survive the Done transition."""
    from agentic import graph, loader as loadermod, review
    treg, tmp = _temp_registry()
    out = review.propose_graph_change(
        treg, "example-project",
        documents=[{"id": "GSPEC", "name": "Spec", "dateModified": "2026-09-01",
                    "parentId": "auth/goal/1"},
                   {"id": "GPLAN", "name": "Plan", "dateModified": "2026-09-01",
                    "parentId": "auth/goal/2"}],
        efforts=[{"id": "auth", "name": "Auth", "goals": [
            {"key": 1, "text": "Spec the API"}, {"key": 2, "text": "Plan the rollout"}]}])
    assert out["ok"], out
    assert review.decide(treg, out["id"], "accept", "")["ok"]
    treg = loadermod.load(tmp)
    rc, text = _run_graph(treg, "example-project", "documents",
                          complete_effort="auth", evaluation_doc="GPLAN")
    assert rc == 0, text
    cand = next(c for c in review.load_candidates(treg) if c["id"] in text)
    assert "goals" not in cand["effort_delta"][0]       # the candidate changes no goal
    assert review.decide(treg, cand["id"], "accept", "")["ok"]
    pg = loadermod.load(tmp).graphs["example-project"]
    eff = next(e for e in pg.efforts if e.id == "auth")
    assert (eff.status, eff.evaluation) == ("done", "GPLAN")
    assert eff.goals == ((1, "Spec the API"), (2, "Plan the rollout")) and eff.goal == ""
    parents = {d.drive_id: d.is_part_of for d in pg.documents}
    assert parents["GSPEC"] == graph.goal_iri("auth", 1)
    assert parents["GPLAN"] == graph.goal_iri("auth", 2)


# ── --prune also removes the empty folders the retired files leave ─────────────
def _prune_rig():
    """A deployed `rig` sandbox: (registry, ctx logical path, sandbox root, lock helpers)."""
    import tempfile
    from agentic.commands import cmd_deploy
    treg, tmp = _temp_registry()
    root = Path(tempfile.mkdtemp(prefix="ae-sweep-"))
    assert cmd_deploy(treg, "rig", dry_run=False, force=False, root=root) == 0
    ctx = treg.machines["rig"]["paths"]["context_root"].rstrip("/")
    return treg, tmp, ctx, root


def _plant_orphans(treg, root, logical_paths, extra_files=()):
    """Write each logical path under the sandbox and record it in the lockfile as deployed
    by Mitos (so it is an orphan: in the lock, not planned); `extra_files` are written but
    NOT recorded — files the owner put there."""
    import json as _json

    from agentic.io import safe_rel, sha256
    lockp = root / ".deploy-lock.json"
    lock = _json.loads(lockp.read_text(encoding="utf-8"))
    files = lock["machines"]["rig"]["files"]
    for lp in logical_paths:
        text = f"retired {lp}\n"
        dest = root / safe_rel(lp)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
        h = sha256(text)
        files[lp] = {"source_hash": h, "deployed_hash": h, "drift_policy": "protect", "sources": []}
    for lp in extra_files:
        dest = root / safe_rel(lp)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("owner file\n", encoding="utf-8", newline="\n")
    lockp.write_text(_json.dumps(lock), encoding="utf-8")


def _prune_deploy(treg, root):
    import contextlib
    import io

    from agentic.commands import cmd_deploy
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_deploy(treg, "rig", dry_run=False, force=False, root=root, prune=True)
    return rc, buf.getvalue()


def test_prune_removes_emptied_legacy_folders():
    """FR-2: the retired tree files (the old root file, Assistant/ and the unreleased
    MitosProjects/ layout) are deleted, the folder that holds only them goes too, and a
    legacy folder that still holds an owner's checkout is kept, reported once and untouched."""
    from agentic.io import safe_rel
    treg, tmp, ctx, root = _prune_rig()
    _plant_orphans(
        treg, root,
        [f"{ctx}/AGENTS.md", f"{ctx}/Assistant/AGENTS.md", f"{ctx}/MitosProjects/AGENTS.md",
         f"{ctx}/MitosProjects/Alpha/AGENTS.md"],
        extra_files=[f"{ctx}/MitosProjects/Alpha/repo/README.md"])
    rc, out = _prune_deploy(treg, root)
    assert rc == 0
    assert f"pruned dir {ctx}/Assistant/" in out
    assert not (root / safe_rel(f"{ctx}/Assistant")).exists()
    kept_alpha = f"kept dir {ctx}/MitosProjects/Alpha/ (holds files Mitos did not deploy)"
    kept_projects = f"kept dir {ctx}/MitosProjects/ (holds files Mitos did not deploy)"
    assert out.count(kept_alpha) == 1 and out.count(kept_projects) == 1
    assert (root / safe_rel(f"{ctx}/MitosProjects/Alpha/repo/README.md")).exists()
    assert (root / safe_rel(ctx)).is_dir(), "the configured folder itself is never removed"
    assert not (root / safe_rel(f"{ctx}/AGENTS.md")).exists()
    assert "pruned 1 empty dir(s)" in out


def test_prune_sweep_removes_a_parent_emptied_by_two_branches():
    from agentic.io import safe_rel
    treg, tmp, ctx, root = _prune_rig()
    _plant_orphans(treg, root, [f"{ctx}/X/Y/f.md", f"{ctx}/X/Z/W/V/g.md"])
    rc, out = _prune_deploy(treg, root)
    assert rc == 0
    assert not (root / safe_rel(f"{ctx}/X")).exists(), "X/ and everything under it goes"
    assert (root / safe_rel(ctx)).is_dir()
    assert "pruned 5 empty dir(s)" in out


def test_prune_sweep_never_leaves_configured_folders():
    from agentic.commands import _sweep_empty_dirs
    from agentic.io import safe_rel
    treg, tmp, ctx, root = _prune_rig()
    home = ctx.rsplit("/", 1)[0]
    treg.machines["rig"]["paths"]["scratch"] = f"{home}/scratch"
    _plant_orphans(treg, root, [f"{home}/scratch/only.md"])
    rc, out = _prune_deploy(treg, root)
    assert rc == 0
    assert not (root / safe_rel(f"{home}/scratch/only.md")).exists()
    assert (root / safe_rel(f"{home}/scratch")).is_dir(), "the configured folder stays, empty"
    assert "pruned dir" not in out
    # a pruned path with no configured ancestor adds no candidates (the plan filters such
    # entries out of the orphan list already; the sweep must not rely on that)
    outside = f"{tmp.as_posix()}/elsewhere/sub"
    (root / safe_rel(outside)).mkdir(parents=True)
    assert _sweep_empty_dirs(treg, "rig", root, [f"{outside}/f.md"], set()) == 0
    assert (root / safe_rel(outside)).is_dir()


def test_prune_sweep_survives_rmdir_failure(monkeypatch):
    import json as _json

    from agentic.io import safe_rel
    treg, tmp, ctx, root = _prune_rig()
    _plant_orphans(treg, root, [f"{ctx}/Assistant/AGENTS.md"])

    def boom(self):
        raise OSError("busy")
    monkeypatch.setattr(Path, "rmdir", boom)
    rc, out = _prune_deploy(treg, root)
    assert rc == 0
    assert f"could not remove dir {ctx}/Assistant/ (busy)" in out
    files = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8")
                        )["machines"]["rig"]["files"]
    assert f"{ctx}/Assistant/AGENTS.md" not in files, "the lockfile is still written"
    assert (root / safe_rel(f"{ctx}/Assistant")).is_dir()


def test_deselected_skill_folder_is_removed_quietly():
    import json as _json
    import tempfile

    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    import contextlib
    import io
    reg2 = _connected_rig("example-windows")
    root = Path(tempfile.mkdtemp(prefix="ae-sweep-skill-"))
    assert cmd_deploy(reg2, "example-windows", dry_run=False, force=False, root=root) == 0
    gws_path = next(o.deploy_path for o in planner.plan_machine(reg2, "example-windows")
                    if o.target == "claude-code" and o.deploy_path.endswith("gws/SKILL.md"))
    skill_dir = gws_path.rsplit("/", 1)[0]
    reg2.machines["example-windows"]["skills"] = {"claude-code": {"exclude": ["gws"]}}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_deploy(reg2, "example-windows", dry_run=False, force=False, root=root, prune=True)
    out = buf.getvalue()
    assert rc == 0
    assert f"pruned dir {skill_dir}/" in out
    assert not (root / safe_rel(skill_dir)).exists()
    assert (root / safe_rel(skill_dir.rsplit("/", 1)[0])).is_dir(), "the skills folder keeps its siblings"
    assert "kept dir" not in out, "a routine prune stays quiet about folders still in use"


def test_prune_from_the_v020_layout_removes_only_the_root_file_and_assistant():
    """A machine on the v0.2.0 layout keeps every Projects/ file and checkout: the tree
    folder is the same, so only the root AGENTS.md and Assistant/ are retired."""
    from agentic.io import safe_rel
    treg, tmp, ctx, root = _prune_rig()
    _plant_orphans(treg, root, [f"{ctx}/AGENTS.md", f"{ctx}/Assistant/AGENTS.md"],
                   extra_files=[f"{ctx}/Projects/Example Project/repo/README.md"])
    rc, out = _prune_deploy(treg, root)
    assert rc == 0
    assert not (root / safe_rel(f"{ctx}/Assistant")).exists()
    assert f"pruned dir {ctx}/Assistant/" in out
    assert "kept dir" not in out
    assert (root / safe_rel(f"{ctx}/Projects/AGENTS.md")).is_file()
    assert (root / safe_rel(f"{ctx}/Projects/Example Project/AGENTS.md")).is_file()
    assert (root / safe_rel(f"{ctx}/Projects/Example Project/repo/README.md")).is_file()


def test_json_merge_skips_unchanged_and_survives_invalid_json():
    """The merge into a live harness config is skipped when it changes nothing (the file is
    not rewritten), replaces a null/scalar intermediate with a mapping, and leaves a file that
    is not valid JSON byte-identical while the deploy goes on to save its lockfile."""
    import contextlib
    import io
    import json as _json
    import os
    import tempfile

    from agentic.commands import _apply_json_merge, cmd_deploy
    from agentic.io import safe_rel
    from agentic.planner import Output
    from conftest import _mcp_rig

    root = Path(tempfile.mkdtemp(prefix="ae-merge-"))
    o = Output(target="t", kind="json_merge", deploy_path="~/cfg.json", dist_rel="x",
               content=_json.dumps({"mcpServers": {"a": {"url": "u"}}}), drift_policy="protect",
               owned_keys=["mcpServers.a"], target_file="~/cfg.json")
    tgt = root / safe_rel("~/cfg.json")
    assert _apply_json_merge(o, root) and tgt.is_file()          # absent target: created
    os.utime(tgt, (1_000_000_000, 1_000_000_000))
    assert _apply_json_merge(o, root)                            # unchanged: no write
    assert tgt.stat().st_mtime == 1_000_000_000, "an unchanged merge must not rewrite the file"

    tgt.write_text('{"mcpServers": null, "keep": 1}', encoding="utf-8")
    assert _apply_json_merge(o, root)                            # null intermediate: replaced
    assert _json.loads(tgt.read_text(encoding="utf-8")) == {
        "mcpServers": {"a": {"url": "u"}}, "keep": 1}

    tgt.write_text("{not json", encoding="utf-8")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert _apply_json_merge(o, root) is False
    assert tgt.read_text(encoding="utf-8") == "{not json" and "cfg.json" in out.getvalue()

    # through a real deploy: the invalid file is reported and left alone, the lockfile is saved
    r, tmp = _mcp_rig({"svc": {"description": "S", "url": "http://localhost:9100/mcp"}}, "svc")
    home = (tmp / "home").as_posix()
    sandbox = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    bad = sandbox / safe_rel(f"{home}/.claude.json")
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text("{oops", encoding="utf-8")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cmd_deploy(r, "pm", dry_run=False, force=False, root=sandbox) == 0
    assert bad.read_text(encoding="utf-8") == "{oops"
    assert ".claude.json is not valid JSON" in out.getvalue()
    assert (sandbox / ".deploy-lock.json").is_file()


def _two_servers():
    return {"svc-a": {"description": "A", "url": "http://localhost:9101/mcp",
                      "tools": {"t": ["a1"]}},
            "svc-b": {"description": "B", "url": "http://localhost:9102/mcp",
                      "tools": {"t": ["b1"]}}}


def _set_store(tmp, store):
    """Rewrite the rig machine's `document_store:` and reload the registry."""
    import yaml as _y
    f = tmp / "machines" / "pm.yaml"
    profile = _y.safe_load(f.read_text(encoding="utf-8"))
    if store is None:
        profile.pop("document_store", None)
    else:
        profile["document_store"] = store
    f.write_text(_y.safe_dump(profile), encoding="utf-8")
    return loader.load(tmp)


def _deploy_quietly(r, root, force=False, dry_run=False, *, expected=0, **kw):
    import contextlib
    import io

    from agentic.commands import cmd_deploy
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cmd_deploy(r, "pm", dry_run=dry_run, force=force, root=root, **kw)
    assert rc == expected, out.getvalue()
    return out.getvalue()


def test_mcp_merge_keeps_hand_added_servers_and_reports_orphans():
    """FR-9, FR-10 (T-4): a deploy over harness configs that hold hand-added servers keeps those
    servers (an entry under a wired name is replaced, with a notice); removing a wired server
    reports each of its entries as an orphan, leaves every one in place, and `--prune` removes
    exactly those entries — never a file, never a capture. The machine has `paths:` and no
    `claude_code_config` key, so Claude Code uses its ~/.claude.json default."""
    import json
    import tempfile

    from agentic import loader as _loader
    from agentic.commands import compute_deploy_plan
    from agentic.io import safe_rel
    r, tmp = _mcp_rig(_two_servers(), ["svc-a", "svc-b"], claude_code_config=False)
    home = (tmp / "home").as_posix()
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    paths = {"code": "~/.claude.json",
             "desktop": f"{home}/Claude/claude_desktop_config.json",
             "mcp": f"{home}/.gemini/config/mcp_config.json",
             "grants": f"{home}/.gemini/config/config.json"}
    hand = {"type": "stdio", "command": "by-hand"}
    seeds = {"code": {"mcpServers": {"hand": hand, "svc-a": {"type": "stdio", "command": "old"}},
                      "numStartups": 7},
             "desktop": {"mcpServers": {"hand": hand}, "theme": "dark"},
             "mcp": {"mcpServers": {"hand": hand}},
             "grants": {"userSettings": {"globalPermissionGrants": {"allow": ["command(ls)"]}}}}
    for key, doc in seeds.items():
        f = root / safe_rel(paths[key])
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc), encoding="utf-8")

    def live(key):
        return json.loads((root / safe_rel(paths[key])).read_text(encoding="utf-8"))

    out = _deploy_quietly(r, root)
    assert "replacing mcpServers.svc-a in ~/.claude.json: not written by Mitos" in out
    for key in ("code", "desktop", "mcp"):
        assert live(key)["mcpServers"]["hand"] == hand, f"{key}: a hand-added server was lost"
        assert {"svc-a", "svc-b"} <= set(live(key)["mcpServers"])
    assert live("code")["numStartups"] == 7 and live("desktop")["theme"] == "dark"
    assert live("code")["mcpServers"]["svc-a"]["url"] == "http://localhost:9101/mcp"
    assert live("grants")["userSettings"]["globalPermissionGrants"]["allow"] == [
        "command(ls)", "mcp(svc-a/a1)", "mcp(svc-b/b1)"]

    # drop svc-b: each of its entries is an orphan, and every file still holds it
    r2 = _set_store(tmp, ["svc-a"])
    plan = compute_deploy_plan(r2, "pm", root=root)
    assert plan.orphans == [], plan.orphans
    assert sorted(plan.entry_orphans) == sorted([
        f"{paths['code']} → mcpServers.svc-b", f"{paths['desktop']} → mcpServers.svc-b",
        f"{paths['mcp']} → mcpServers.svc-b", f"{paths['grants']} → mcp(svc-b/*"])
    out = _deploy_quietly(r2, root)
    assert out.count("[orphan   ]") == 4 and "mcpServers.svc-b" in out
    for key in ("code", "desktop", "mcp"):
        assert "svc-b" in live(key)["mcpServers"], f"{key}: an orphan entry must stay until --prune"
    assert "mcp(svc-b/b1)" in live("grants")["userSettings"]["globalPermissionGrants"]["allow"]

    # --prune removes exactly those entries
    _deploy_quietly(r2, root, prune=True)
    for key in ("code", "desktop", "mcp"):
        assert "svc-b" not in live(key)["mcpServers"] and "svc-a" in live(key)["mcpServers"]
        assert live(key)["mcpServers"]["hand"] == hand
    assert live("grants")["userSettings"]["globalPermissionGrants"]["allow"] == [
        "command(ls)", "mcp(svc-a/a1)"]
    inbox = _loader.inbox_dir(r2, root)
    assert not inbox.exists() or not any(inbox.iterdir()), "prune must capture nothing"
    assert not compute_deploy_plan(r2, "pm", root=root).entry_orphans


def test_merge_orphan_prune_keeps_files_and_leaks_no_secrets():
    """FR-10 (T-4): when the LAST server leaves, its entries are orphans, a plain deploy keeps
    them in the lock, and a later `--prune` removes only them: every config file stays with its
    hand-added entries and the user's own `command(...)` grants, no file lands in the inbox and
    no folder is removed. A pre-upgrade lock entry (a whole-file MCP config with no keys) is
    reported, dropped by `--prune`, and its file stays."""
    import json
    import tempfile

    from agentic import loader as _loader
    from agentic.commands import compute_deploy_plan
    from agentic.io import safe_rel
    servers = {"svc-a": _two_servers()["svc-a"]}
    r, tmp = _mcp_rig(servers, "svc-a", claude_code_config=False)
    home = (tmp / "home").as_posix()
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    cfg = {"code": "~/.claude.json", "mcp": f"{home}/.gemini/config/mcp_config.json",
           "grants": f"{home}/.gemini/config/config.json"}
    for key, doc in {"code": {"mcpServers": {"hand": {"type": "stdio", "command": "h"}}},
                     "mcp": {"mcpServers": {"hand": {"command": "h"}}},
                     "grants": {"userSettings": {"globalPermissionGrants": {"allow": ["command(ls)"]}}}}.items():
        f = root / safe_rel(cfg[key])
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc), encoding="utf-8")
    _deploy_quietly(r, root)

    def live(key):
        return json.loads((root / safe_rel(cfg[key])).read_text(encoding="utf-8"))

    r2 = _set_store(tmp, None)                           # the last server leaves
    plan = compute_deploy_plan(r2, "pm", root=root)
    assert plan.orphans == [] and len(plan.entry_orphans) == 4, plan.entry_orphans
    _deploy_quietly(r2, root)                            # a plain deploy keeps the records
    assert len(compute_deploy_plan(r2, "pm", root=root).entry_orphans) == 4
    assert "svc-a" in live("code")["mcpServers"]

    dirs_before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir())
    _deploy_quietly(r2, root, prune=True)
    for key in ("code", "mcp"):
        assert live(key)["mcpServers"] == {"hand": live(key)["mcpServers"]["hand"]}
    assert live("grants")["userSettings"]["globalPermissionGrants"]["allow"] == ["command(ls)"]
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir()) == dirs_before
    inbox = _loader.inbox_dir(r2, root)
    assert not inbox.exists() or not any(inbox.iterdir())
    assert not compute_deploy_plan(r2, "pm", root=root).entry_orphans

    # a lock written before entries were tracked: a whole-file MCP config with no keys
    legacy = f"{home}/.gemini/config/legacy_mcp_config.json"
    legacy_file = root / safe_rel(legacy)
    legacy_file.write_text('{"mcpServers": {"hand": {}}}', encoding="utf-8")
    lock_file = root / ".deploy-lock.json"
    lock = json.loads(lock_file.read_text(encoding="utf-8"))
    lock["machines"]["pm"]["files"][legacy] = {
        "source_hash": "s", "deployed_hash": "d", "drift_policy": "protect",
        "sources": ["connections/servers.yaml"]}
    lock_file.write_text(json.dumps(lock), encoding="utf-8")
    assert compute_deploy_plan(r2, "pm", root=root).orphans == [legacy]
    out = _deploy_quietly(r2, root, prune=True)
    assert f"kept {legacy}: MCP config written before entry tracking" in out
    assert legacy_file.is_file(), "a pre-upgrade MCP config stays on disk"
    assert legacy not in json.loads(lock_file.read_text(encoding="utf-8"))["machines"]["pm"]["files"]
    assert not inbox.exists() or not any(inbox.iterdir()), "nothing from connections/ is captured"


def _secret_rig_servers():
    return {
        "url-s": {"description": "U", "url": "http://localhost:9201/mcp",
                  "headers": {"Authorization": "Bearer ${TOKEN}", "X-Api-Key": "${API_KEY}"},
                  "tools": {"t": ["ping"]}},
        "cmd-s": {"description": "C", "command": "my-server", "args": ["--flag"],
                  "env": {"KEY": "${KEY}"}, "tools": {"t": ["run"]}},
    }


_SECRET_RIG = dict(targets=("claude-code", "antigravity", "claude-app", "overlay-harness",
                            "context-tree"),
                   extra_paths={"context_root": "{home}/ContextTree"})


def test_secret_values_reach_harness_configs_but_never_dist_or_inbox():
    """FR-19, FR-20, CON-6 (T-8): a deploy writes a server's secret header and a command server's
    secret env value from `.local/` into the harness configs, while the compiled output, the
    lockfile and agent mcp.json hold neither value. Deploy leaves the inbox empty when it
    replaces a drifted connection file or prunes a connection entry."""
    import contextlib
    import io
    import json
    import tempfile

    from agentic import loader as _loader
    from agentic.commands import cmd_compile
    from agentic.io import safe_rel
    r, tmp = _mcp_rig(_secret_rig_servers(), ["url-s", "cmd-s"], **_SECRET_RIG)
    local = tmp / ".local"
    local.mkdir()
    (local / "url-s.env").write_text("TOKEN=tok-abc123\nAPI_KEY=key-xyz789\n", encoding="utf-8")
    (local / "cmd-s.env").write_text("KEY=envval-555\n", encoding="utf-8")
    secrets = ["tok-abc123", "key-xyz789", "envval-555"]
    home = (tmp / "home").as_posix()

    with contextlib.redirect_stdout(io.StringIO()):
        assert cmd_compile(r, tmp / "dist") == 0          # `.local/` is on disk while compiling
    dist = "\n".join(f.read_bytes().decode("utf-8", "ignore")
                     for f in (tmp / "dist").rglob("*") if f.is_file())
    assert not [s for s in secrets if s in dist], "compiled output must hold only placeholders"
    assert "Bearer ${TOKEN}" in dist and "${KEY}" in dist

    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    _deploy_quietly(r, root)

    def live(path):
        return json.loads((root / safe_rel(path)).read_text(encoding="utf-8"))["mcpServers"]

    want_headers = {"Authorization": "Bearer tok-abc123", "X-Api-Key": "key-xyz789"}
    code = live(f"{home}/.claude.json")
    anti = live(f"{home}/.gemini/config/mcp_config.json")
    desktop = live(f"{home}/Claude/claude_desktop_config.json")
    assert code["url-s"]["headers"] == want_headers and anti["url-s"]["headers"] == want_headers
    for cfg in (code, anti, desktop):
        assert cfg["cmd-s"]["env"] == {"KEY": "envval-555"}
    args = desktop["url-s"]["args"]
    assert "Authorization:${MCP_HEADER_AUTHORIZATION}" in args and "X-Api-Key:${MCP_HEADER_X_API_KEY}" in args
    assert not [s for s in secrets if s in json.dumps(args)]
    assert desktop["url-s"]["env"] == {"MCP_HEADER_AUTHORIZATION": "Bearer tok-abc123",
                                       "MCP_HEADER_X_API_KEY": "key-xyz789"}
    mcp_text = (root / safe_rel(f"{home}/ContextTree/mcp.json")).read_text(encoding="utf-8")
    assert set(json.loads(mcp_text)["mcpServers"]) == {"url-s", "cmd-s"}
    assert "headers" not in mcp_text and '"env"' not in mcp_text
    assert not [s for s in secrets if s in mcp_text]
    assert not [s for s in secrets if s in (root / ".deploy-lock.json").read_text(encoding="utf-8")]

    # A tool can add credentials to a live connection file after deploy.
    mcp_file = root / safe_rel(f"{home}/ContextTree/mcp.json")
    edited = json.loads(mcp_text)
    edited["mcpServers"]["url-s"]["headers"] = {"Authorization": "Bearer hand-entered-fixture-token"}
    mcp_file.write_text(json.dumps(edited), encoding="utf-8")
    changed = _deploy_quietly(r, root, force=True)
    assert "will overwrite" in changed and "will capture to inbox" not in changed
    assert json.loads(mcp_file.read_text(encoding="utf-8")) == json.loads(mcp_text)
    r2 = _set_store(tmp, ["cmd-s"])
    _deploy_quietly(r2, root, prune=True)
    assert not _loader.inbox_dir(r2, root).exists()
    assert "url-s" not in live(f"{home}/.claude.json")
    assert "Authorization" not in json.dumps(live(f"{home}/Claude/claude_desktop_config.json"))


def test_missing_secret_names_server_and_leaves_it_unwired():
    """FR-21 (T-9): a server whose local secret is missing is named — with the secret and the
    file — in the deploy output and the console's plan, and left out of every harness config and
    the agent mcp.json, while a healthy server is wired. An entry an earlier deploy wrote for a
    server whose secret has since gone stays in place and is not an orphan."""
    import json
    import tempfile

    from agentic import review
    from agentic.commands import compute_deploy_plan
    from agentic.io import safe_rel
    servers = {
        "good": {"description": "G", "url": "http://localhost:9300/mcp", "tools": {"t": ["g"]}},
        "url-miss": {"description": "U", "url": "http://localhost:9301/mcp",
                     "headers": {"Authorization": "Bearer ${MISSING_TOKEN}"}, "tools": {"t": ["u"]}},
        "cmd-miss": {"description": "C", "command": "my-server", "env": {"K": "${MISSING_ENV}"},
                     "tools": {"t": ["c"]}},
    }
    r, tmp = _mcp_rig(servers, ["good", "url-miss", "cmd-miss"], **_SECRET_RIG)
    home = (tmp / "home").as_posix()
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    out = _deploy_quietly(r, root)
    assert ("server 'url-miss' needs secret 'MISSING_TOKEN', missing from .local/url-miss.env "
            "— left unwired") in out
    assert ("server 'cmd-miss' needs secret 'MISSING_ENV', missing from .local/cmd-miss.env "
            "— left unwired") in out

    def wired(path):
        return set(json.loads((root / safe_rel(path)).read_text(encoding="utf-8"))["mcpServers"])

    for path in (f"{home}/.claude.json", f"{home}/.gemini/config/mcp_config.json",
                 f"{home}/Claude/claude_desktop_config.json", f"{home}/ContextTree/mcp.json"):
        assert wired(path) == {"good"}, (path, wired(path))
    plan = review.run_deploy_plan(r, "pm")
    assert len(plan["secret_warnings"]) == 2 and plan["entry_orphans"] == []

    # wired while its secret was present, then the secret goes missing: the entry stays
    (tmp / ".local").mkdir()
    (tmp / ".local" / "url-miss.env").write_text("MISSING_TOKEN=tok-1\n", encoding="utf-8")
    _deploy_quietly(r, root)
    assert "url-miss" in wired(f"{home}/.claude.json")
    (tmp / ".local" / "url-miss.env").unlink()
    after = compute_deploy_plan(r, "pm", root=root)
    assert after.orphans == [] and after.entry_orphans == [], (after.orphans, after.entry_orphans)
    assert any("url-miss" in w for w in after.secret_warnings)
    out = _deploy_quietly(r, root, prune=True)
    for path in (f"{home}/.claude.json", f"{home}/.gemini/config/mcp_config.json",
                 f"{home}/Claude/claude_desktop_config.json"):
        assert "url-miss" in wired(path), f"{path}: a held entry is never pruned"
    # the agent mcp.json is a whole file regenerated from what is wired: it simply lacks the server
    assert "url-miss" not in wired(f"{home}/ContextTree/mcp.json")


def test_connection_bound_skill_follows_the_wired_server(tmp_path, monkeypatch):
    import socket

    from agentic.commands import cmd_compile

    def unexpected_connection(*args, **kwargs):
        raise AssertionError("compile or deploy attempted to contact the fixture server")

    monkeypatch.setattr(socket.socket, "connect", unexpected_connection)
    servers = {"fixture": {"url": "http://127.0.0.1:1/mcp",
                           "headers": {"Authorization": "Bearer ${FIXTURE_TOKEN}"}}}
    paths = {"claude_code_skills": "~/.claude/skills", "claude_skills_staging": "~/ClaudeSkills",
             "claude_code_agents": "~/.claude/agents", "claude_desktop_config": "~/Claude/config.json",
             "claude_code_config": "~/.claude.json"}
    _, root = _mcp_rig(servers, "fixture", targets=("claude-code", "claude-app"),
                       checkouts=(), extra_paths=paths)
    skill = root / "registry/local/skills/fixture-guide/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: fixture-guide\ndescription: Operate the fixture server.\n"
                     "targets: [claude-code, claude-app]\nrequires_server: fixture\n---\n"
                     "# Fixture guide\n", encoding="utf-8")
    rig = loader.load(root)
    dist = tmp_path / "compiled"
    assert cmd_compile(rig, dist) == 0
    assert any(dist.rglob("fixture-guide/SKILL.md")) and any(dist.rglob("fixture-guide.zip"))

    deployment = tmp_path / "deployment"
    keyless = _deploy_quietly(rig, deployment, dry_run=True)
    assert "fixture-guide" not in keyless
    assert "needs secret 'FIXTURE_TOKEN', missing from .local/fixture.env" in keyless
    _deploy_quietly(rig, deployment)
    assert not list(deployment.rglob("fixture-guide*"))

    local = root / ".local"
    local.mkdir()
    (local / "fixture.env").write_text("FIXTURE_TOKEN=local-fixture-value\n", encoding="utf-8")
    keyed = _deploy_quietly(rig, deployment, dry_run=True)
    assert "fixture-guide/SKILL.md" in keyed and "fixture-guide.zip" in keyed
    _deploy_quietly(rig, deployment)
    assert any(deployment.rglob("fixture-guide/SKILL.md")) and any(deployment.rglob("fixture-guide.zip"))


def test_forced_connection_conflict_is_never_captured(tmp_path):
    servers = {"fixture": {"url": "https://fixture.test/mcp",
                           "headers": {"Authorization": "Bearer ${FIXTURE_TOKEN}"}}}
    rig, root = _mcp_rig(servers, "fixture", targets=("codex",))
    local = root / ".local"
    local.mkdir()
    (local / "fixture.env").write_text("FIXTURE_TOKEN=local-fixture-value\n", encoding="utf-8")
    config = tmp_path / ".codex/config.toml"
    config.parent.mkdir()
    original = '[mcp_servers.fixture]\nurl = "https://other.test/mcp"\n'
    original += 'http_headers = {Authorization = "Bearer hand-entered-fixture-token"}\n'
    config.write_text(original, encoding="utf-8")

    output = _deploy_quietly(rig, tmp_path, force=True, expected=1)
    assert "conflict" in output and "refusing to deploy" in output
    assert config.read_text(encoding="utf-8") == original
    assert not _inbox(tmp_path).exists()
    assert "local-fixture-value" not in output and "hand-entered-fixture-token" not in output


def test_forced_merge_conflict_in_a_content_config_is_never_captured(tmp_path):
    root, _ = _config_rig()
    rig = loader.load(root)
    config = tmp_path / ".tool/settings.toml"
    config.parent.mkdir()
    original = 'root = "custom"\noperator_token = "hand-entered-fixture-token"\n'
    config.write_text(original, encoding="utf-8")

    output = _deploy_quietly(rig, tmp_path, force=True, expected=1)
    assert "conflict" in output and "refusing to deploy" in output
    assert config.read_text(encoding="utf-8") == original
    assert not _inbox(tmp_path).exists()
    assert "hand-entered-fixture-token" not in output


def test_sync_status_json_stdout_is_one_object_under_a_compiler_notice(monkeypatch):
    """ARB-02: `mitos sync status --json` writes exactly one JSON object to stdout even when the
    compiler self-check has a notice to print — the notice goes to stderr — and the object holds
    what the console's Commit dialog reads: behind, ahead and the changed files. The rig leaves
    `compiler_sync` on, as a real profile has it, and the self-check is stubbed so nothing
    touches the network."""
    if not _git_available():
        return
    import contextlib
    import io
    import json

    import mitos
    from agentic.sync import selfcheck
    from test_console_git import _dirty, _rig

    monkeypatch.setattr(selfcheck, "check_compiler", lambda *a, **k: "NOTICE: this compiler is behind")
    rig = _rig(compiler_sync=True)
    _dirty(rig, "identity/who.md", "edited\n")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = mitos.main(["sync", "--machine", "rig", "status", "--json", "--root", str(rig.root)])
    assert rc == 0, err.getvalue()
    obj = json.loads(out.getvalue())                    # one object: anything else is a decode error
    assert obj["ok"] is True and obj["behind"] == 0 and obj["ahead"] == 0
    assert obj["changes"] == [[" M", "identity/who.md"]] and obj["machine"] == "rig"
    assert "NOTICE" in err.getvalue() and "NOTICE" not in out.getvalue()
    # a failure is one object too, with the message on stderr
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = mitos.main(["sync", "--machine", "nope", "status", "--json", "--root", str(rig.root)])
    assert rc == 2 and json.loads(out.getvalue())["ok"] is False and "nope" in err.getvalue()


def test_split_live_sections_loses_no_line():
    """FR-6: every line of an edited page belongs to one section, wherever text was added; an
    edit that runs from one section into the next is still not attributed."""
    base = [("identity/a.md", "## A\n\nalpha one\nalpha two"), ("identity/b.md", "## B\n\nbeta one"),
            ("context/c.md", "# C\n\ngamma"), (render.GENERATED_SECTION, "## Docs\n\n- a doc")]
    live = render.plain_document(base)
    cases = {
        "top": ("Read me first.\n\n" + live, 0, "Read me first."),
        "paragraph at the end": (live.replace("beta one\n", "beta one\n\nbeta added.\n"), 1, "beta added."),
        "line at the end": (live.replace("beta one\n", "beta one\nbeta joined.\n"), 1, "beta joined."),
        "section at the end": (live.replace("beta one\n", "beta one\n\n### More\n\n- new\n"), 1, "### More\n\n- new"),
        "middle": (live.replace("alpha one", "alpha 1"), 0, "alpha 1"),
        "very end": (live + "\nlast line\n", 3, "last line"),
    }
    for name, (page, where, text) in cases.items():
        carved = render.split_live_sections(base, page)
        assert [s for s, _ in carved] == [s for s, _ in base], name
        assert [i for i, (_, b) in enumerate(carved) if text in b] == [where], (name, carved)
        kept = [ln for _, b in carved for ln in b.split("\n") if ln]
        assert kept == [ln for ln in page.split("\n") if ln], (name, "a line was lost")
        for i, (_, body) in enumerate(carved):
            assert i == where or body == base[i][1], (name, i)
    across = live.replace("alpha two\n\n## B\n\nbeta one", "one text now")
    assert render.split_live_sections(base, across) is None


def test_adopt_brings_a_project_edit_back_to_its_own_identity_file():
    """T-4 / FR-6: an edit anywhere in a project's Identity text comes back to the file it was
    made in, and every other Identity file stays the same byte for byte."""
    import json
    for name, (edit, file, text) in _PAGE_EDITS.items():
        r, tmp, page = _edited_acme(edit)
        before = _identity_bytes(tmp)
        blocked = _deploy_quietly_on(r, "claude", expected=1)      # the edit is seen, not overwritten
        assert "blocked" in blocked and text in page.read_text(encoding="utf-8"), (name, blocked)
        rc, said = _adopt_quietly(r, page)
        assert rc == 0 and f"registry/identity/{file}.md" in said, (name, said)
        after = _identity_bytes(tmp)
        assert _changed_files(before, after) == [f"registry/identity/{file}.md"], name
        assert text in after[f"registry/identity/{file}.md"].decode("utf-8").replace("\r\n", "\n"), name
        assert "{{users_given_name}}" in after["registry/identity/who-i-am-coding.md"].decode("utf-8"), name
        _deploy_quietly_on(loader.load(tmp), "claude")               # and the page is in step again

    # an edit across two texts changes nothing and says why
    r, tmp, page = _edited_acme(lambda t: t.replace(
        "request rests on a wrong premise.\n\n## Security & Privacy Philosophy", "request is odd. Security"))
    before = _identity_bytes(tmp)
    rc, said = _adopt_quietly(r, page)
    assert rc == 1 and "spans a section boundary" in said and "identity/security.md" in said
    assert _identity_bytes(tmp) == before

    # the overlay's own copy takes the edit; the shipped file is untouched
    own = "---\naudience: [assistant, coding]\n---\n## Security\n\n- Lock the door\n"
    r, tmp, page = _edited_acme(lambda t: t.replace("Lock the door", "Lock both doors"), own={"security": own})
    before = _identity_bytes(tmp)
    assert _adopt_quietly(r, page)[0] == 0
    after = _identity_bytes(tmp)
    assert _changed_files(before, after) == ["registry/local/identity/security.md"]
    assert after["registry/local/identity/security.md"].decode("utf-8").replace("\r\n", "\n") == own.replace(
        "the door", "both doors")

    # a text that was unticked but not yet deployed takes an edit made in it
    r, tmp, page = _edited_acme(lambda t: t.replace("Skip filler words", "Skip all filler words"),
                                identity=("who-i-am-coding", "security", "comms-style"))
    manifest = tmp / "registry" / "local" / "projects" / "acme-web.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("- comms-style\n", ""), encoding="utf-8")
    before = _identity_bytes(tmp)
    assert _adopt_quietly(loader.load(tmp), page)[0] == 0
    assert _changed_files(before, _identity_bytes(tmp)) == ["registry/identity/comms-style.md"]

    # a deploy record written before a project could choose: the standard texts, no other field
    r, tmp, page = _edited_acme(_PAGE_EDITS["a paragraph at the end"][0],
                                identity=("who-i-am-coding", "security", "comms-style"))
    lock = tmp / ".deploy-lock.json"
    data = json.loads(lock.read_text(encoding="utf-8"))
    record = commands.lockfile.machine_files(data, "claude")[page.as_posix()]
    for key in set(record) - {"source_hash", "deployed_hash", "drift_policy", "sources", "sections"}:
        record.pop(key)
    lock.write_text(json.dumps(data), encoding="utf-8")
    before = _identity_bytes(tmp)
    assert _adopt_quietly(loader.load(tmp), page)[0] == 0
    assert _changed_files(before, _identity_bytes(tmp)) == ["registry/identity/security.md"]


# ── what a deleted project leaves behind ─────────────────────────────────────────────
def test_decision_log_reader_returns_every_record():
    import tempfile
    from agentic.commands import read_decisions
    inbox = Path(tempfile.mkdtemp())
    assert read_decisions(inbox) == []
    rec = [f'{{"id": "{i}", "decision": "accept", "source": {{"machine": "claude"}}}}' for i in range(6)]
    (inbox / "decisions.jsonl").write_bytes(
        (rec[0] + "\r\n" + rec[1] + rec[2] + "\r\n\r\n" + rec[3][:-9] + "\n<<<<<<< HEAD\n" + rec[4] + "\n[1, 2]\n"
         + rec[5]).encode("utf-8") )
    assert [r["id"] for r in read_decisions(inbox)] == ["0", "1", "2", "4", "5"]
    (inbox / "decisions.jsonl").write_bytes(b"\xff\xfe not a log")
    assert read_decisions(inbox) == []


def _edit_manifest(tmp, slug: str, **keys) -> None:
    path = tmp / "registry" / "local" / "projects" / f"{slug}.yaml"
    path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text(encoding="utf-8")), **keys}, sort_keys=False),
                    encoding="utf-8")


def _recorded(tmp, pc: str) -> set:
    from agentic import lockfile
    return set(lockfile.machine_files(lockfile.load(tmp), pc))


def test_deploy_ignores_a_deleted_projects_files_on_every_pc():
    """FR-16: after Delete no deploy on any PC lists or removes what the project left: its page and
    CLAUDE.md, its skill, its page in a context tree, one mounted in another project's folder, a
    folder outside the projects folder, and the folder it was moved out of."""
    from agentic import commands as cmds, lockfile, review
    r, tmp = _delete_rig()
    _deploy_quietly_on(r, "all")                 # the project's first folder on this PC
    first = Path(planner._local(r, "all", r.projects["acme-web"]))
    outside = tmp / "home" / "elsewhere" / "acme"
    # it moved to a folder outside, and Blue Shop's folder carries a context tree of its own
    _edit_manifest(tmp, "acme-web", local_path={**r.projects["acme-web"]["local_path"], "all": outside.as_posix()})
    _edit_manifest(tmp, "blue-shop", context_tree="Tree")
    r = loader.load(tmp)
    for pc in ("claude", "all"):
        _deploy_quietly_on(r, pc)
    # the record of the PC `all` as an earlier release wrote it
    lock = lockfile.load(tmp)
    for entry in lock["machines"]["all"]["files"].values():
        if "owned_keys" not in entry:
            for key in ("target", "lane", "shared_targets", "sections"):
                entry.pop(key, None)
    lockfile.save(tmp, lock)
    files = {p: p.read_bytes() for p in (tmp / "home").rglob("*") if p.is_file() and "acme" in p.as_posix().lower()}
    names = {p.relative_to(tmp / "home").as_posix() for p in files}
    assert {"claude/Projects/acme-web/AGENTS.md", "claude/Projects/acme-web/CLAUDE.md",
            "claude/Projects/acme-web/.claude/skills/shop-skill/SKILL.md", "elsewhere/acme/AGENTS.md",
            "all/Projects/acme-web/AGENTS.md"} <= names, names
    assert any(n.startswith("all/ContextTree/") for n in names) and any("blue-shop/Tree/" in n for n in names), names

    assert review.delete_project(r, "acme-web", "Acme Web")["ok"]
    log = tmp / "registry" / "local" / "inbox" / "decisions.jsonl"
    line = log.read_bytes()
    r = loader.load(tmp)
    # without the line they are listed, so the test can fail
    log.write_bytes(b"")
    every = []
    for pc, some in (("claude", "claude/Projects/acme-web/AGENTS.md"), ("all", "all/Projects/acme-web/AGENTS.md")):
        listed = cmds.compute_deploy_plan(r, pc).orphans
        assert any(p.endswith(some) for p in listed), listed
        assert all("acme" in p.lower() for p in listed), listed
        every += listed
    assert any("/Tree/" in p for p in every) and any("/ContextTree/" in p for p in every), every
    log.write_bytes(line)
    for pc in ("claude", "all"):
        assert cmds.compute_deploy_plan(r, pc).orphans == [], pc
        kept = {p for p in _recorded(tmp, pc) if "acme" in p.lower()}
        for kw in ({}, {"prune": True}):
            out = _deploy_quietly_on(r, pc, **kw)
            assert "acme" not in out.lower() and "orphan" not in out, out
            assert {p: p.read_bytes() for p in files if p.is_file()} == files, (pc, kw)
        # the records stay where deploy keeps them, except of folders no profile or project names now
        assert {p for p in _recorded(tmp, pc) if "acme" in p.lower()} == kept - {
            p for p in kept if p.startswith(outside.as_posix())}
    # a sandboxed deploy reads the same log
    sandbox = tmp / "sandbox"
    lockfile.save(sandbox, {"machines": {"all": {"files": {(first / "AGENTS.md").as_posix(): {
        "kind": "text", "sources": ["context/projects/acme-web.md"]}}}}})
    assert cmds.compute_deploy_plan(r, "all", root=sandbox).orphans == []


def test_files_of_a_hidden_project_and_an_unticked_skill_are_still_cleaned():
    """CON-4: only a deleted project's files are ignored."""
    from agentic import commands as cmds, review
    r, tmp = _delete_rig()
    _identity = tmp / "registry" / "local" / "projects" / "corner-cafe.yaml"
    _identity.write_text("name: Corner Cafe\nslug: corner-cafe\nlocal_path: {claude: corner-cafe}\nskills: [shop-skill]\n",
                         encoding="utf-8")
    r = loader.load(tmp)
    _deploy_quietly_on(r, "claude")
    projects = tmp / "home" / "claude" / "Projects"
    skill = ".claude/skills/shop-skill/SKILL.md"
    assert (projects / "corner-cafe" / skill).is_file() and (projects / "blue-shop" / skill).is_file()
    assert review.delete_project(r, "acme-web", "Acme Web")["ok"]
    _edit_manifest(tmp, "blue-shop", hidden=True)
    _edit_manifest(tmp, "corner-cafe", skills=[])
    r = loader.load(tmp)
    listed = cmds.compute_deploy_plan(r, "claude").orphans
    assert {p.split("/Projects/")[1] for p in listed} == {
        "blue-shop/AGENTS.md", "blue-shop/CLAUDE.md", f"blue-shop/{skill}", f"corner-cafe/{skill}"}, listed
    out = _deploy_quietly_on(r, "claude", prune=True)
    assert out.count("  pruned ") >= 4 and "acme" not in out.lower(), out
    assert not (projects / "blue-shop" / "AGENTS.md").exists() and not (projects / "corner-cafe" / skill).exists()
    assert all((projects / "acme-web" / f).is_file() for f in ("AGENTS.md", "CLAUDE.md", skill))

    # created again in the same folder, the project is cleaned up as any other
    again = tmp / "registry" / "local" / "projects" / "acme-web.yaml"
    again.write_text("name: Acme Web\nslug: acme-web\nlocal_path: {claude: acme-web}\nskills: [shop-skill]\n", encoding="utf-8")
    _deploy_quietly_on(loader.load(tmp), "claude", force=True)
    _edit_manifest(tmp, "acme-web", skills=[])
    r = loader.load(tmp)
    assert [p.split("/Projects/")[1] for p in cmds.compute_deploy_plan(r, "claude").orphans] == [f"acme-web/{skill}"]
    _deploy_quietly_on(r, "claude", prune=True)
    assert not (projects / "acme-web" / skill).exists()
