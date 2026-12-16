"""Codex target behavior through the normal compile, deploy, and review paths."""
from __future__ import annotations

import contextlib
import io
import json
import tomllib

import yaml

from conftest import _mcp_rig
from agentic import commands, loader, lockfile, planner, review


CODEX_PATHS = {"codex_home": "{home}/Codex Profile", "codex_skills": "{home}/.agents/skills"}


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _skill(root, name, targets, scope="global", requires=""):
    path = root / "registry" / "local" / "skills" / name / "SKILL.md"
    fields = {"name": name, "description": "Check the release notes", "targets": targets,
              "scope": scope}
    if requires:
        fields["requires_server"] = requires
    _write(path, "---\n" + yaml.safe_dump(fields) + "---\n\nCheck the notes.\n")
    return path


def _profile(root, **fields):
    path = root / "machines" / "pm.yaml"
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    profile.update(fields)
    _write(path, yaml.safe_dump(profile))


def _bind(root, name):
    path = root / "registry" / "projects" / "example-project.yaml"
    project = yaml.safe_load(path.read_text(encoding="utf-8"))
    project["skills"] = [name]
    _write(path, yaml.safe_dump(project))


def test_codex_only_content_and_review():
    _, root = _mcp_rig({}, "none", targets=("codex",), extra_paths=CODEX_PATHS)
    _skill(root, "global-notes", ["codex"])
    _skill(root, "excluded", ["codex"])
    _skill(root, "unused", ["codex"], "project")
    skill = _skill(root, "project-notes", ["codex"], "project")
    _write(skill.parent / "references" / "example.md", "A supporting example.\n")
    _write(skill.parent / "scripts" / "example.sh", "#!/bin/sh\n")
    _bind(root, "project-notes")
    project_path = root / "registry/projects/example-project.yaml"
    manifest = yaml.safe_load(project_path.read_text(encoding="utf-8"))
    checkout = root / "other-checkouts/example-project"
    manifest["local_path"]["pm"] = checkout.as_posix()
    _write(project_path, yaml.safe_dump(manifest))
    _profile(root, skills={"codex": {"exclude": ["excluded"]}}, agents={"include": ["release-reviewer"]})
    _write(root / "registry/local/agents/release-reviewer.md",
           '---\nname: release-reviewer\ndescription: Review releases\ntargets: [codex]\n'
           'goal: Check the changelog\n---\n\nRead `C:\\Notes` and say "ready".\n')
    _write(root / "registry/local/agents/unused-agent.md",
           '---\nname: unused-agent\ndescription: Unused\ntargets: [codex]\n---\n\nSkip.\n')
    reg = loader.load(root)
    outputs = planner.plan_machine(reg, "pm")
    assert sorted(o.deploy_path.rsplit("/", 1)[1] for o in outputs) == [
        "AGENTS.md", "SKILL.md", "SKILL.md", "example.md", "example.sh", "release-reviewer.toml"]
    assert any(o.deploy_path.endswith("/home/.agents/skills/global-notes/SKILL.md") for o in outputs)
    assert any(o.deploy_path.endswith("/example-project/.agents/skills/project-notes/SKILL.md")
               for o in outputs)
    agent = next(o for o in outputs if o.kind == "codex_agent")
    assert agent.deploy_path.endswith("/Codex Profile/agents/release-reviewer.toml")
    assert tomllib.loads(agent.content) == {
        "name": "release-reviewer", "description": "Review releases",
        "developer_instructions": '## Goal\n\nCheck the changelog\n\nRead `C:\\Notes` and say "ready".',
    }
    assert commands.cmd_deploy(reg, "pm", False, False, target="codex") == 0
    assert (checkout / "AGENTS.md").is_file()
    deployed = checkout / ".agents/skills/project-notes/SKILL.md"
    assert "targets:" not in deployed.read_text(encoding="utf-8")
    assert (deployed.parent / "references/example.md").read_text(encoding="utf-8") == "A supporting example.\n"
    _write(deployed, deployed.read_text(encoding="utf-8") + "Verify the tag.\n")
    plan = commands.compute_deploy_plan(reg, "pm", target="codex")
    assert any(status.state == "drift" and status.output.deploy_path == deployed.as_posix()
               for status in plan.statuses)
    assert commands.cmd_harvest(reg, "pm", adopt_all=True) == 0
    assert "Verify the tag." in skill.read_text(encoding="utf-8")
    assert "targets:\n- codex" in skill.read_text(encoding="utf-8")
    result = review.propose_meta_edit(reg, "skill", "project-notes", {"targets": ["codex"]}, "Check.")
    assert result["ok"], result
    bad = review.propose_meta_edit(reg, "skill", "project-notes", {"targets": ["claude-app"]}, "Check.")
    assert not bad["ok"]


def test_codex_and_antigravity_share_project_skill_lifecycle(tmp_path):
    _, root = _mcp_rig({}, "none", targets=("codex", "antigravity"), extra_paths=CODEX_PATHS)
    skill = _skill(root, "shared-notes", ["codex", "antigravity"], "project")
    _write(skill.parent / "references/example.md", "An example.\n")
    _bind(root, "shared-notes")
    reg = loader.load(root)
    outputs = [o for o in planner.plan_machine(reg, "pm") if "shared-notes" in o.deploy_path]
    assert len(outputs) == 2
    assert all(o.includes_target("codex") and o.includes_target("antigravity") for o in outputs)
    for target in ("codex", "antigravity"):
        dist = tmp_path / "dist"
        assert commands.cmd_compile(reg, dist, only_target=target) == 0
        manifest = json.loads((dist / "pm/manifest.json").read_text(encoding="utf-8"))
        assert len([f for f in manifest["files"] if "shared-notes" in f["deploy_path"]]) == 2
    assert commands.cmd_deploy(reg, "pm", False, False, target="codex") == 0
    deployed = root / "home/Projects/example-project/.agents/skills/shared-notes/SKILL.md"
    _profile(root, targets=["antigravity"])
    assert commands.cmd_deploy(loader.load(root), "pm", False, False, prune=True, target="codex") == 0
    assert deployed.is_file()
    _profile(root, targets=["codex", "antigravity"], skills={"codex": {"include": []}})
    only_ag = [o for o in planner.plan_machine(loader.load(root), "pm") if "shared-notes" in o.deploy_path]
    assert all(o.includes_target("antigravity") and not o.includes_target("codex") for o in only_ag)
    _profile(root, targets=["codex"])
    assert commands.cmd_deploy(loader.load(root), "pm", False, False, prune=True, target="codex") == 0
    assert not deployed.exists()


def test_codex_mcp_merge_missing_secrets_and_prune(tmp_path):
    servers = {
        "remote": {"alias": "local-http", "url": "http://localhost:9400/mcp", "transport": "http",
                   "urls": {"pm": "http://localhost:9500/mcp"},
                   "headers": {"Authorization": "Bearer ${TOKEN}"}},
        "stdio": {"command": "python", "args": ["server.py"], "env": {"TOKEN": "${TOKEN}"}},
        "legacy": {"url": "http://localhost:9500/sse", "transport": "sse"},
    }
    reg, root = _mcp_rig(servers, list(servers), targets=("codex",), extra_paths=CODEX_PATHS)
    config = root / "home/Codex Profile/config.toml"
    original = '# Keep this file\nmodel = "fixture" # keep inline comment\n\n' \
               '[mcp_servers.manual]\nurl = "http://localhost:9000/mcp"\n'
    _write(config, original)
    log = io.StringIO()
    secret = "fixture-token-for-codex"
    for server in ("remote", "stdio"):
        _write(root / f".local/{server}.env", f"TOKEN={secret}\n")
    with contextlib.redirect_stdout(log):
        assert commands.cmd_compile(reg, tmp_path / "dist", only_target="codex") == 0
        assert commands.cmd_deploy(reg, "pm", True, False, lane="connections") == 0
        assert config.read_text(encoding="utf-8") == original
        assert commands.cmd_deploy(reg, "pm", False, False, lane="connections") == 0
        deployed = config.read_text(encoding="utf-8")
        assert tomllib.loads(deployed)["mcp_servers"] == {
            "manual": {"url": "http://localhost:9000/mcp"},
            "local-http": {"url": "http://localhost:9500/mcp", "http_headers": {"Authorization": f"Bearer {secret}"}},
            "stdio": {"command": "python", "args": ["server.py"], "env": {"TOKEN": secret}},
        }
        assert original in deployed
        stamp = config.stat().st_mtime_ns
        assert commands.cmd_deploy(reg, "pm", False, False, lane="connections") == 0
        assert config.stat().st_mtime_ns == stamp
        _write(root / ".local/remote.env", "")
        assert commands.cmd_deploy(reg, "pm", False, False, lane="connections", prune=True) == 0
        assert config.read_text(encoding="utf-8") == deployed
        _profile(root, document_store="none")
        reg = loader.load(root)
        assert commands.cmd_deploy(reg, "pm", False, False, lane="content", prune=True) == 0
        assert config.read_text(encoding="utf-8") == deployed
        assert commands.cmd_deploy(reg, "pm", False, False, lane="connections", prune=True) == 0
    assert tomllib.loads(config.read_text(encoding="utf-8")) == tomllib.loads(original)
    assert "legacy" in log.getvalue() and "needs secret 'TOKEN'" in log.getvalue()
    assert secret not in log.getvalue()
    assert all(secret not in p.read_text(encoding="utf-8") for p in (tmp_path / "dist").rglob("*.toml"))
    assert secret not in (root / lockfile.LOCK_NAME).read_text(encoding="utf-8")
    assert not list((root / "registry/local/inbox").rglob("*.toml"))


def test_codex_mcp_refuses_unowned_alias_and_invalid_config():
    reg, root = _mcp_rig({"example": {"command": "local-server"}}, "example",
                         targets=("codex",), extra_paths=CODEX_PATHS)
    config = root / "home/Codex Profile/config.toml"
    for original in ('[mcp_servers.example]\ncommand = "manual"\n', 'token = "invalid scratch'):
        _write(config, original)
        plan = commands.compute_deploy_plan(reg, "pm", target="codex")
        assert len(plan.blocked) == 1
        assert "invalid scratch" not in plan.blocked[0].detail
        assert commands.cmd_deploy(reg, "pm", False, True, target="codex") == 1
        assert config.read_text(encoding="utf-8") == original
    assert not lockfile.machine_files(lockfile.load(root), "pm")


def test_codex_default_paths_and_unsupported_transport_gate():
    _, root = _mcp_rig({"legacy": {"url": "http://localhost:9500/sse", "transport": "sse"}},
                        "legacy", targets=("codex",))
    _skill(root, "global-notes", ["codex"])
    _skill(root, "legacy-notes", ["codex"], requires="legacy")
    _write(root / "registry/local/agents/test-agent.md",
           "---\nname: test-agent\ndescription: Test agent\ntargets: [codex]\n---\n\nReview notes.")
    reg = loader.load(root)
    assert {o.deploy_path for o in planner.plan_machine(reg, "pm")} == {
        "~/.codex/agents/test-agent.toml", "~/.agents/skills/global-notes/SKILL.md",
        (root / "home/Projects/example-project/AGENTS.md").as_posix(),
    }
    permissions = review.permissions_index(reg)
    reach = next(r for r in permissions["skill_reach"] if r["target"] == "codex" and r["skill"] == "legacy-notes")
    assert not reach["reaches"] and "unsupported" in reach["reason"]
