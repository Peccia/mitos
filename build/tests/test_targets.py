"""Claude-code, Antigravity, overlay harness, skill, prompt, and git-sync tests."""
from __future__ import annotations

import sys
from pathlib import Path

from conftest import raises as conftest_raises
from conftest import (
    REPO_ROOT, reg, loader, planner, render, classify_output,
    _inbox, _temp_registry, _mcp_rig, _doc, _write_graph,
    _plant_candidate, _skill_meta, _full_windows_rig, _connected_rig, _sandbox_deploy,
    _git_available, _run_git, _make_overlay_hub, _clone_overlay, _seed_overlay,
    _identity_rig, _project_page, _identity_parts,
)

def _lint(path, content):
    from agentic.planner import Output, lint_node_markdown
    return lint_node_markdown(Output(
        target="context-tree", kind="text", deploy_path=path, dist_rel="x",
        content=content, drift_policy="protect"))


def test_lint_node_markdown_accepts_conformant_node():
    body = ("# Sample Analytics\n\nA project.\n\n"
            "## Navigation\n- repos\n\n## Tools\n- gws\n\n## Skills\n- a skill\n\n"
            "## Google Workspace suite (`gws`)\n\n- paths\n\n### Launch\n- Doc\n")
    assert _lint("x/Projects/SampleAnalytics/AGENTS.md", body) == []


def test_lint_node_markdown_flags_double_h1():
    # the original regression: a generated block that opened a second H1
    body = "# Project\n\nprose.\n\n# Google Workspace suite (`gws`)\n\n- Doc\n"
    problems = _lint("x/Projects/P/AGENTS.md", body)
    assert any("exactly one H1" in p for p in problems)


def test_lint_node_markdown_flags_level_skip_and_reserved_misuse():
    skip = "# P\n\n### Deep\n"                        # H1 → H3, no H2
    assert any("skips" in p for p in _lint("x/AGENTS.md", skip))
    mislevel = "# P\n\n### Tools\n"                   # reserved name at wrong level
    assert any("must be H2" in p for p in _lint("x/AGENTS.md", mislevel))


def test_lint_node_markdown_flags_reserved_out_of_order():
    body = "# P\n\n## Skills\n- s\n\n## Navigation\n- n\n"  # Skills before Navigation
    assert any("out of order" in p for p in _lint("x/AGENTS.md", body))


def test_lint_node_markdown_skips_non_node_files():
    # SOUL.md (all-H2 system prompt) and CLAUDE.md stubs are not node files → not linted
    assert _lint("x/ContextTree/SOUL.md", "## About Me\n\n## How to work\n") == []
    assert _lint("x/Projects/P/CLAUDE.md", "@AGENTS.md\n") == []
    assert _lint("x/SKILL.md", "# Instructions\n\n## Description\n") == []


def test_lint_node_markdown_ignores_headings_in_code_fences():
    body = "# P\n\nprose.\n\n```\n# not a heading\n## also not\n```\n\n## Tools\n- t\n"
    assert _lint("x/AGENTS.md", body) == []


def _wired(server: dict, entry: str, key: str = "srv") -> dict:
    """The one-server map the MCP renderers take: server key -> a resolved copy of the
    definition carrying its harness `entry` name (see planner.wired_servers)."""
    return {key: {**server, "entry": entry}}


_CA_SERVER = {"url": "https://fixture.test/mcp", "ca_cert": "registry/local/connections/fixture.pem",
              "headers": {"Authorization": "Bearer ${FIXTURE_TOKEN}"}}


def test_wired_servers_resolve_a_relative_ca_cert():
    rig, root = _mcp_rig({"fixture": {"url": _CA_SERVER["url"]}}, "fixture")
    rig.servers["servers"]["fixture"].update(_CA_SERVER)
    wired, _ = planner.wired_servers(rig, "pm")
    assert wired["fixture"]["ca_cert"] == (root / _CA_SERVER["ca_cert"]).resolve().as_posix()
    assert rig.servers["servers"]["fixture"]["ca_cert"] == _CA_SERVER["ca_cert"]


def test_claude_app_desktop_render_adds_the_connection_ca():
    servers = _wired(_CA_SERVER, "fixture")
    servers["other"] = {"entry": "other", "url": "https://other.test/mcp"}
    entries = render.claude_desktop_mcp_config(servers, os_name="windows")["mcpServers"]
    assert entries["fixture"]["env"] == {"NODE_EXTRA_CA_CERTS": _CA_SERVER["ca_cert"],
                                          "MCP_HEADER_AUTHORIZATION": "Bearer ${FIXTURE_TOKEN}"}
    assert "env" not in entries["other"]


def test_mcp_servers_json_carries_ca_cert_and_no_secret():
    entries = render.mcp_servers_json(_wired({**_CA_SERVER, "env": {"OTHER": "secret"}}, "fixture"))
    entry = entries["mcpServers"]["srv"]
    assert entry["ca_cert"] == _CA_SERVER["ca_cert"]
    assert {"headers", "env"}.isdisjoint(entry)


def test_claude_code_plans_one_ca_settings_merge():
    import json

    targets = ("claude-code",)
    urls = {key: {"url": "https://fixture.test/mcp"} for key in ("first", "second")}
    rig, root = _mcp_rig(urls, list(urls), targets=targets)

    def settings():
        return [out for out in planner.plan_machine(rig, "pm") if out.deploy_path == "~/.claude/settings.json"]

    assert settings() == []
    definitions = rig.servers["servers"]
    definitions["first"]["ca_cert"] = _CA_SERVER["ca_cert"]
    output, = settings()
    assert output.kind == "json_merge" and output.lane == "connections"
    assert output.owned_keys == ["env.NODE_EXTRA_CA_CERTS"]
    cert = (root / _CA_SERVER["ca_cert"]).resolve().as_posix()
    assert json.loads(output.content) == {"env": {"NODE_EXTRA_CA_CERTS": cert}}

    definitions["second"]["ca_cert"] = _CA_SERVER["ca_cert"]
    assert len(settings()) == 1
    definitions["second"]["ca_cert"] = "registry/local/connections/other.pem"
    with conftest_raises(loader.RegistryError) as error:
        settings()
    assert "'first'" in str(error.value) and "'second'" in str(error.value)


def test_no_target_disables_certificate_checks_for_a_ca_server():
    servers = _wired(_CA_SERVER, "fixture")
    for renderer in (render.claude_code_mcp_config, render.claude_desktop_mcp_config, render.antigravity_mcp_config,
                     render.codex_mcp_config, render.mcp_servers_json):
        content = str(renderer(servers, os_name="windows")).lower()
        assert not any(flag in content for flag in ("--allow-http", "node_tls_reject_unauthorized", "insecure"))


def test_antigravity_grants_normalized():
    grants = render.antigravity_permission_grants(
        _wired(reg.servers["servers"]["gws"], "gws-mcp-local", "gws"))
    allow = grants["userSettings"]["globalPermissionGrants"]["allow"]
    assert "mcp(gws-mcp-local/search_drive_files)" in allow
    # normalization dropped the extended-tier tools Antigravity used to grant
    assert not any("draft_gmail_message" in a for a in allow)
    assert len(allow) == 31

def test_mcp_servers_json_shape():
    # Whole-file mcp.json (not a merge block): one mcpServers entry per wired store, keyed
    # by server name, carrying url/transport/flat-tools. Keep the flat-tool-count assertion.
    tools = render.flat_tools(reg.servers["servers"]["gws"])
    assert len(tools) == 31
    assert tools[0] == "list_calendars"
    gws = dict(reg.servers["servers"]["gws"])
    cfg = render.mcp_servers_json({"gws": gws})
    assert set(cfg["mcpServers"]) == {"gws"}
    assert cfg["mcpServers"]["gws"]["tools"] == tools
    assert cfg["mcpServers"]["gws"]["url"] == gws["url"]
    # multi-store: one entry per store (the §5.4 resolve regression)
    cfg2 = render.mcp_servers_json({"gws": gws, "notion": {"url": "http://x", "tools": {}}})
    assert set(cfg2["mcpServers"]) == {"gws", "notion"}

def test_non_assistant_machine_coproduces_agents_md():
    """Claude-code machines without context-tree emit a co-located AGENTS.md (full graph
    context + prose) and a stub CLAUDE.md at each graph project's local_path.
    Where this machine's context tree already writes a folder's AGENTS.md (a builder
    project), claude-code writes only the pointer there."""
    import copy
    rig = copy.deepcopy(reg)
    if "apoc" not in rig.projects:
        rig.projects["apoc"] = {"name": "Apocalyptic Adventure", "slug": "apoc", "local_path": {}, "context": {}}
    from agentic.graph import ProjectGraph
    rig.graphs["apoc"] = ProjectGraph(slug="apoc", name="Apocalyptic Adventure", description="test description", documents=[], efforts=[], path=None)
    # configure example-windows as a pure workstation: remove context-tree and its root
    rig.machines["example-windows"]["targets"] = ["claude-code"]
    rig.machines["example-windows"]["paths"].pop("context_root", None)
    # give apoc a local_path on example-windows so _local() resolves it
    rig.projects["apoc"]["local_path"]["example-windows"] = "apocalyptic_adventure"

    outs = planner.plan_machine(rig, "example-windows")
    by_path = {o.deploy_path: o for o in outs}

    agents_path = "C:/Projects/apocalyptic_adventure/AGENTS.md"
    claude_path = "C:/Projects/apocalyptic_adventure/CLAUDE.md"
    assert agents_path in by_path, "co-located AGENTS.md must be planned at local_path"
    assert claude_path in by_path, "stub CLAUDE.md must be planned at local_path"

    agents_out = by_path[agents_path]
    claude_out = by_path[claude_path]

    # AGENTS.md: full inline graph context (IDs visible) from claude-code target
    assert agents_out.target == "claude-code"
    assert "**ID:**" in agents_out.content or "_No documents mapped yet._" in agents_out.content
    # CLAUDE.md: thin stub, no section_bodies
    assert claude_out.content.strip() == "@AGENTS.md"
    assert not claude_out.section_bodies

    # context-tree machine: the tree writes this folder's AGENTS.md (apoc binds a builder
    # context), so claude-code must NOT emit a second one — only the pointer
    rig_agent = copy.deepcopy(reg)
    if "apoc" not in rig_agent.projects:
        rig_agent.projects["apoc"] = {"name": "Apocalyptic Adventure", "slug": "apoc", "local_path": {}, "context": {}}
    from agentic.graph import ProjectGraph
    rig_agent.graphs["apoc"] = ProjectGraph(slug="apoc", name="Apocalyptic Adventure", description="test description", documents=[], efforts=[], path=None)
    rig_agent.machines["example-windows"]["targets"] = ["claude-code", "context-tree"]
    rig_agent.projects["apoc"]["local_path"]["example-windows"] = "apocalyptic_adventure"
    rig_agent.projects["apoc"]["context"] = {"builder": "registry/context/projects/example-project.md"}
    planned = [(o.target, o.deploy_path) for o in planner.plan_machine(rig_agent, "example-windows")]
    assert ("context-tree", agents_path) in planned
    assert ("claude-code", claude_path) in planned
    assert not any(t == "claude-code" and p.endswith("apocalyptic_adventure/AGENTS.md")
                   for t, p in planned), \
        "a folder whose AGENTS.md the context tree writes gets only the pointer from claude-code"

def test_project_node_does_not_repeat_repo_builder_context():
    """The mitos project node and this repo's own AGENTS.md are two documents with two
    jobs, and must not carry the same prose.

    They were one partial until the node — deployed to the project FOLDER that holds the
    checkout — repeated all 57KB of builder prose the repo artifact already carries, so a
    session started inside the repo loaded both. The node answers "which checkout, and what
    is this project for"; selfdoc.SOURCE answers "how do I change code in here". Pinning
    the negative: the node must never regrow the deep sections."""
    from agentic import selfdoc
    node_key = "context/projects/mitos.md"
    repo_key = selfdoc.SOURCE.relative_to(selfdoc.REPO_ROOT / "registry").as_posix()
    assert node_key in reg.partials and repo_key in reg.partials
    assert node_key != repo_key, "the node and the repo artifact must not share a partial"

    node_body = reg.partials[node_key].body
    repo_body = reg.partials[repo_key].body
    # The deep builder sections belong to the repo artifact alone.
    for section in ("## Invariants", "## To change X, edit Y", "## Verifying changes"):
        assert section in repo_body, f"{repo_key} lost its {section!r} section"
        assert section not in node_body, (
            f"{node_key} regrew {section!r} — the project node must not repeat the repo's "
            f"builder context; both load when a session starts inside the checkout")
    assert len(node_body) < len(repo_body) / 4, (
        "the project node has grown toward repo-artifact size again — it is orientation "
        "plus the generated document map, not a builder manual")


def test_builder_context_project_agents_md_includes_graph_docs():
    """A `context.builder` project (e.g. Mitos self-hosting) with a knowledge graph must
    get the same lightweight titles-index + companion AGENTS_DETAILS.md that every other
    project in the overlay harness tree gets (the context.assistant / ctx_key branch) — the
    connection/document-store heading and document titles in AGENTS.md, full per-document
    detail (raw IDs) in AGENTS_DETAILS.md — not just persona/prose."""
    import copy
    from agentic import graph as graphmod
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["targets"] = ["claude-code", "context-tree"]
    rig.projects["mitos"]["local_path"]["example-windows"] = "Mitos"
    rig.projects["mitos"]["document_store"] = "gws"
    rig.graphs["mitos"] = graphmod.ProjectGraph(
        slug="mitos", name="Mitos", description="test description",
        documents=[_doc("MITOS_DOC_1", "Design Review", "a design review", "2026-06-27")],
        efforts=[], path=None)

    outs = planner.plan_machine(rig, "example-windows")
    by_path = {o.deploy_path: o for o in outs}
    agents_path = "C:/Projects/Mitos/AGENTS.md"
    details_path = "C:/Projects/Mitos/AGENTS_DETAILS.md"
    assert agents_path in by_path
    assert details_path in by_path, "AGENTS_DETAILS.md must be emitted alongside, like other projects"
    out = by_path[agents_path]
    det = by_path[details_path]
    assert out.target == "context-tree" and det.target == "context-tree"
    assert det.drift_policy == "generated"

    # persona/builder prose survives, plus the connection heading + doc title (index only)
    assert "agentic SDLC loop" in out.content
    assert "Google Workspace suite" in out.content
    assert "Design Review" in out.content
    assert "`MITOS_DOC_1`" not in out.content, "raw ID belongs in details, not the index"

    # full detail (raw ID) lives in the companion file, under the same connection heading
    assert "Google Workspace suite" in det.content
    assert "`MITOS_DOC_1`" in det.content

    # section-aware drift tracking: prose sections stay separate from the generated tail
    assert out.section_bodies
    assert any(render.is_generated_source(s) for s, _ in out.section_bodies)

def _builder_rig(targets, repos=True, context_root=None):
    import copy
    from agentic import graph as graphmod
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["targets"] = targets
    if context_root:
        rig.machines["example-windows"]["paths"]["context_root"] = context_root
    else:
        rig.machines["example-windows"]["paths"].pop("context_root", None)
    rig.projects["mitos"]["local_path"]["example-windows"] = "Mitos"
    rig.projects["mitos"]["document_store"] = "gws"
    if repos:
        rig.projects["mitos"]["repo"] = [
            "https://github.com/you/mitos.git", "https://github.com/you/overlay-harness.git"]
        rig.projects["mitos"]["repo_notes"] = {"mitos": "the compiler"}
    else:
        rig.projects["mitos"].pop("repo", None)
    rig.graphs["mitos"] = graphmod.ProjectGraph(
        slug="mitos", name="Mitos", description="test description",
        documents=[_doc("MITOS_DOC_1", "Design Review", "a design review", "2026-06-27")],
        efforts=[], path=None)
    outs = planner.plan_machine(rig, "example-windows")
    return next(o for o in outs if o.deploy_path == "C:/Projects/Mitos/AGENTS.md"
                and o.target == "context-tree")


def test_builder_lane_renders_repo_roster_on_assistant_host():
    """On a machine that hosts the assistant tree, plan_clones puts the project's checkouts
    beside the builder-context node, so the node lists them as the generated `## Navigation`
    roster. Without it the agent host grounded on a node that named no checkout."""
    out = _builder_rig(["claude-code", "context-tree"], context_root="C:/ContextTree")
    assert "## Navigation" in out.content
    assert "- `mitos/` — the compiler" in out.content
    assert "- `overlay-harness/`" in out.content
    assert "github.com/you/mitos.git" not in out.content
    assert render.GENERATED_NAV in [s for s, _ in out.section_bodies]
    assert "Design Review" in out.content          # the document index still follows


def test_builder_lane_no_roster_without_assistant_tree():
    """Only where the checkouts sit beside the node: an context-tree-only machine gets none."""
    out = _builder_rig(["claude-code", "context-tree"], context_root=None)
    assert render.GENERATED_NAV not in [s for s, _ in out.section_bodies]
    assert "- `mitos/`" not in out.content


def test_builder_lane_no_roster_without_repos():
    out = _builder_rig(["claude-code", "context-tree"], repos=False, context_root="C:/ContextTree")
    assert render.GENERATED_NAV not in [s for s, _ in out.section_bodies]


def test_multi_store_project_renders_one_connection_section_per_store():
    """A project bound to two stores (document_store: a list) gets one `## <Name>
    (`key`)` section per store in its generated AGENTS.md, each holding only that
    store's documents — the render primitive already produces one section per call;
    multi-store just calls it once per store (planner._project_doc_block)."""
    import copy
    from agentic import graph as graphmod
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["targets"] = ["claude-code", "context-tree"]
    rig.projects["mitos"]["local_path"]["example-windows"] = "Mitos"
    rig.servers["servers"]["fake2"] = {"description": "Fake Store — a second test store.", "url": "http://localhost:9000/mcp"}
    rig.projects["mitos"]["document_store"] = ["gws", "fake2"]
    rig.graphs["mitos"] = graphmod.ProjectGraph(
        slug="mitos", name="Mitos", description="test description",
        documents=[
            graphmod.Document("GWS_DOC", "Gws Design", "a gws doc", "2026-06-27", store="gws"),
            graphmod.Document("FAKE_DOC", "Fake Plan", "a fake2 doc", "2026-06-27",
                              store="fake2"),
        ], efforts=[], path=None)

    outs = planner.plan_machine(rig, "example-windows")
    by_path = {o.deploy_path: o for o in outs}
    out = by_path["C:/Projects/Mitos/AGENTS.md"]
    det = by_path["C:/Projects/Mitos/AGENTS_DETAILS.md"]

    # AGENTS.md nests under the project's prose H1, so BOTH store sections render as H2.
    assert out.content.count("## Google Workspace suite") == 1
    assert out.content.count("## Fake Store") == 1
    # AGENTS_DETAILS.md is standalone: the FIRST store's heading is the file's own H1
    # identity (invariant #12 — exactly one H1), the second nests as a sibling H2.
    assert det.content.count("# Google Workspace suite") == 1
    assert "## Google Workspace suite" not in det.content
    assert det.content.count("## Fake Store") == 1
    for content in (out.content, det.content):
        assert "Gws Design" in content
        assert "Fake Plan" in content
    # each doc's raw ID lives only in the details file, under its OWN store's section —
    # not leaked into the other store's section
    gws_section, fake_section = det.content.split("## Fake Store", 1)
    assert "`GWS_DOC`" in gws_section and "`FAKE_DOC`" not in gws_section
    assert "`FAKE_DOC`" in fake_section and "`GWS_DOC`" not in fake_section

def test_two_context_files_in_one_root_drops_identity():
    """When another target on the machine writes a context_file into the same root directory,
    context-tree drops identity partials from project_agents at that root so identity is not
    duplicated across multiple context files."""
    import copy

    def _rig(with_other_target):
        rig = copy.deepcopy(reg)
        rig.machines["example-windows"]["targets"] = ["claude-code", "context-tree"]
        rig.projects["mitos"]["local_path"]["example-windows"] = "Mitos"
        if with_other_target:
            # Add a target that writes a context_file to the same root (C:/Projects/Mitos)
            rig.targets["other-harness"] = {
                "target": "other-harness",
                "context_file": {
                    "filename": "PROMPT.md",
                    "sources": ["identity/who-i-am.md"],
                    "deploy_to_key": "other_root",
                },
            }
            rig.machines["example-windows"]["targets"].append("other-harness")
            rig.machines["example-windows"]["paths"]["other_root"] = "C:/Projects/Mitos"
        return rig

    agents_path = "C:/Projects/Mitos/AGENTS.md"

    # Other target writes context_file into the same root -> identity dropped
    outs = planner.plan_machine(_rig(True), "example-windows")
    out = next(o for o in outs if o.deploy_path == agents_path and o.target == "context-tree")
    assert "About Me" not in out.content, "identity must not duplicate other target's context file"
    assert not any(s.startswith("identity/") for s in out.sources)
    assert "agentic SDLC loop" in out.content

    # No other target writing context_file into same root -> full persona header stays
    outs2 = planner.plan_machine(_rig(False), "example-windows")
    out2 = next(o for o in outs2 if o.deploy_path == agents_path and o.target == "context-tree")
    assert "About Me" in out2.content
    assert any(s.startswith("identity/") for s in out2.sources)

def test_context_tree_project_mount_emits_full_tree():
    """A workstation project with context_tree: gets the project roster tree (the same
    Projects/ shape an overlay harness machine gets at its context_root)
    at <local_path>/<subdir>/Projects/ — protect policy, edits reconcile back to the registry."""
    import copy
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["targets"] = ["claude-code", "context-tree"]
    rig.machines["example-windows"]["paths"].pop("context_root", None)
    proj = rig.projects["example-project"]
    proj.pop("example", None)  # don't let the shipped-sample guard suppress it
    proj["context_tree"] = "ContextTree"
    proj["local_path"]["example-windows"] = "example-project"

    outs = planner.plan_machine(rig, "example-windows")
    mount_root = "C:/Projects/example-project/ContextTree"
    by_path = {o.deploy_path: o for o in outs}

    roster = by_path.get(f"{mount_root}/Projects/AGENTS.md")
    assert roster is not None, "project mount must emit its own roster AGENTS.md"
    assert roster.target == "context-tree"
    assert roster.drift_policy == "protect"
    assert "example-project" in roster.content, "roster must list the mounting project"
    assert f"{mount_root}/AGENTS.md" not in by_path, "no root file beside Projects/"

    per_project = by_path.get(f"{mount_root}/Projects/Example Project/AGENTS.md")
    assert per_project is not None, "the ctx_key entry must also render under the mount"

def test_context_tree_cross_reference_note_on_claude_code_graph_lane():
    """A workstation project with BOTH a knowledge graph and context_tree: gets a
    generated cross-reference note in its normal doc-index AGENTS.md pointing at the
    separate operating-tree mount — two AGENTS.md-shaped files legitimately coexist, so
    the split is named rather than left for a reader to guess at."""
    import copy
    from agentic import graph as graphmod
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["targets"] = ["claude-code"]
    proj = rig.projects["example-project"]
    proj.pop("example", None)
    proj["context_tree"] = "ContextTree"
    proj["local_path"]["example-windows"] = "example-project"
    rig.graphs["example-project"] = graphmod.ProjectGraph(
        slug="example-project", name="Example Project", description="",
        documents=[_doc("EX_DOC_1", "Notes", "notes", "2026-06-27")],
        efforts=[], path=None)

    outs = planner.plan_machine(rig, "example-windows")
    by_path = {o.deploy_path: o for o in outs}
    out = by_path.get("C:/Projects/example-project/AGENTS.md")
    assert out is not None
    assert "Operating Tree" in out.content
    assert "ContextTree/Projects/AGENTS.md" in out.content
    assert "Navigation/Workflows/Skills" not in out.content

def test_context_tree_cross_reference_note_on_project_agents_lane():
    """The overlay-harness-style project_agents lane (context.builder projects) gets the same
    cross-reference note when context_tree: is set — consistent with the claude-code
    graph lane above."""
    import copy
    from agentic import graph as graphmod
    rig = copy.deepcopy(reg)
    rig.machines["example-windows"]["targets"] = ["claude-code", "context-tree"]
    rig.projects["mitos"]["local_path"]["example-windows"] = "Mitos"
    rig.projects["mitos"]["document_store"] = "gws"
    rig.projects["mitos"]["context_tree"] = "ContextTree"
    rig.graphs["mitos"] = graphmod.ProjectGraph(
        slug="mitos", name="Mitos", description="test description",
        documents=[_doc("MITOS_DOC_1", "Design Review", "a design review", "2026-06-27")],
        efforts=[], path=None)

    outs = planner.plan_machine(rig, "example-windows")
    by_path = {o.deploy_path: o for o in outs}
    out = by_path["C:/Projects/Mitos/AGENTS.md"]
    assert "Operating Tree" in out.content
    assert "ContextTree/Projects/AGENTS.md" in out.content
    assert "Navigation/Workflows/Skills" not in out.content


def test_workstation_produces_no_clones_and_context_root_produces_clones():
    """Workstations (claude-code without context-tree) never auto-clone or pull checkouts.
    A context-tree machine with a context_root clones beside each project node."""
    import copy
    rig = copy.deepcopy(reg)
    if "apoc" not in rig.projects:
        rig.projects["apoc"] = {"name": "Apocalyptic Adventure", "slug": "apoc", "local_path": {}, "context": {}}
    rig.machines["example-windows"]["targets"] = ["claude-code"]
    rig.machines["example-windows"]["paths"].pop("context_root", None)
    rig.projects["apoc"]["local_path"]["example-windows"] = "apocalyptic_adventure"
    rig.projects["apoc"]["repo"] = "git@github.com:Peccia/apoc.git"

    clones = planner.plan_clones(rig, "example-windows")
    assert clones == [], "workstations must never auto-clone into local_path"

    # the context_root lane fires when context-tree + context_root are present
    rig2 = copy.deepcopy(reg)
    if "apoc" not in rig2.projects:
        rig2.projects["apoc"] = {"name": "Apocalyptic Adventure", "slug": "apoc", "local_path": {}, "context": {}}
    rig2.machines["example-windows"]["targets"] = ["claude-code", "context-tree"]
    rig2.machines["example-windows"]["paths"]["context_root"] = "C:/ContextTree"
    rig2.projects["apoc"]["local_path"]["example-windows"] = "apocalyptic_adventure"
    rig2.projects["apoc"]["repo"] = "git@github.com:Peccia/apoc.git"
    clones2 = planner.plan_clones(rig2, "example-windows")
    dests = {c.dest for c in clones2 if c.slug == "apoc"}
    assert dests == {"C:/ContextTree/Projects/Apocalyptic Adventure/apoc"}, dests
    assert not any("apocalyptic_adventure" in d for d in dests), "local_path lane must not fire"

def test_hidden_project_disappears_from_every_planned_output():
    """`hidden: true` (registry/projects/<slug>.yaml): no tree node, no roster entry, no
    clone, no per-project AGENTS.md/CLAUDE.md — on EVERY machine, not just one lane. Its
    graph still loads and queries (untouched — only planning is blind to it), and un-hiding
    restores byte-identical outputs, proving the filter adds no side effect of its own."""
    import copy
    rig = _full_windows_rig()
    rig.machines["example-windows"]["paths"]["context_root"] = "C:/ContextTree"
    proj = rig.projects["example-project"]
    proj.pop("example", None)                    # don't let the shipped-sample guard hide it
    proj["local_path"]["example-windows"] = "example-project"
    proj["repo"] = "git@github.com:Peccia/example.git"   # so the clone lane has something to suppress
    assert "example-project" in rig.graphs, "fixture must ship a graph to prove it survives"

    def _plan():
        outs = planner.plan_machine(rig, "example-windows")
        clones = planner.plan_clones(rig, "example-windows")
        return outs, clones

    before, clones_before = _plan()
    paths_before = {o.deploy_path for o in before}
    assert any("example-project" in p or "Example Project" in p for p in paths_before), \
        "sanity: the project must actually plan something before it's hidden"
    assert any(c.slug == "example-project" for c in clones_before), \
        "sanity: the project must actually clone something before it's hidden"

    proj["hidden"] = True
    after, clones_after = _plan()
    paths_after = {o.deploy_path for o in after}
    assert not any("example-project" in p or "Example Project" in p for p in paths_after), \
        f"hidden project still planned: {[p for p in paths_after if 'example' in p.lower()]}"
    assert not any(c.slug == "example-project" for c in clones_after), \
        "hidden project must not clone"
    # the graph itself is untouched — still loadable/queryable outside planning
    assert "example-project" in rig.graphs
    assert rig.graphs["example-project"].efforts, "graph content must survive being hidden"

    proj["hidden"] = False
    restored, clones_restored = _plan()
    assert {o.deploy_path for o in restored} == paths_before, "un-hiding must restore identical outputs"
    assert {(c.slug, c.dest) for c in clones_restored} == {(c.slug, c.dest) for c in clones_before}

def test_hidden_field_must_be_a_bool():
    import copy
    rig = copy.deepcopy(reg)
    rig.projects["example-project"]["hidden"] = "yes"
    try:
        loader._validate(rig)
        raise AssertionError("expected RegistryError")
    except loader.RegistryError as e:
        assert "hidden" in str(e)

def test_claude_app_target_stages_uploadable_zip():
    import copy
    import json as _json
    import tempfile
    import zipfile

    from agentic.commands import classify_output, cmd_deploy
    from agentic.io import safe_rel
    # This test is about the ZIP FORMAT, not about how many skills opt into claude-app —
    # selecting gws by name rather than asserting a count keeps it from breaking (and being
    # rubber-stamped into a new number) every time a skill is added.
    # example-windows sets claude_skills_staging but NOT claude_desktop_config, so every
    # claude-app output here is a skill zip (the Desktop-MCP half is opt-in by path key).
    reg2 = copy.deepcopy(reg)
    outs = [o for o in planner.plan_machine(reg2, "example-windows")
            if o.target == "claude-app"]
    assert all(o.kind == "zip" for o in outs), [o.kind for o in outs]
    o = next(o for o in outs if o.deploy_path.endswith("gws.zip"))
    assert (o.kind, o.lane, o.drift_policy) == ("zip", "content", "protect")
    assert o.deploy_path.endswith("ClaudeSkills/gws.zip")

    root = Path(tempfile.mkdtemp(prefix="ae-claudeai-"))
    assert cmd_deploy(reg2, "example-windows", dry_run=False, force=False, root=root) == 0
    dest = root / safe_rel(o.deploy_path)
    with zipfile.ZipFile(dest) as zf:                # official format: folder/SKILL.md
        assert zf.namelist() == ["gws/SKILL.md"]
        text = zf.read("gws/SKILL.md").decode("utf-8")
        assert text.startswith("---\nname: gws\n")   # Agent Skills frontmatter
        assert "description:" in text.split("---")[1]
    # idempotent: an unedited skill classifies unchanged on the next run
    lock = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8"))
    st = classify_output(reg2, "example-windows", o, lock, root=root)
    assert st.state == "unchanged", st.state
    # a registry edit flips the staged zip to pending — the re-upload reminder
    o2 = type(o)(**{**o.__dict__, "content": o.content + "\nedited\n"})
    assert classify_output(reg2, "example-windows", o2, lock, root=root).state == "pending"

def test_skill_selection_layers():
    # Curation (pull layer) now lives on the machine profile, not the target spec —
    # a personal choice belongs on the (overlayable) machine, never on core targets/*.yaml.
    from agentic.planner import _selected_skills
    base = {"include_target": "claude-code"}
    # `gws` declares requires_server: gws, so every layer below is exercised on a machine
    # that actually has the connection wired (see test_requires_server_gates_skill).
    wired = {"document_store": "gws"}
    all_claude = {s.name for s in _selected_skills(reg, base, wired)}
    assert "gws" in all_claude and "idea-revision" not in all_claude  # push layer
    only = _selected_skills(reg, base, {**wired, "skills": {"claude-code": {"include": ["graph-bootstrap", "gws"]}}})
    assert {s.name for s in only} == {"graph-bootstrap", "gws"}                  # pull: include
    rest = _selected_skills(reg, base, {**wired, "skills": {"claude-code": {"exclude": ["gws"]}}})
    assert {s.name for s in rest} == all_claude - {"gws"}             # pull: exclude
    # include cannot smuggle a skill the frontmatter doesn't target
    assert not _selected_skills(
        reg, {"include_target": "context-tree"},
        {**wired, "skills": {"context-tree": {"include": ["graph-bootstrap"]}}})

def test_requires_server_gates_skill():
    """A skill declaring `requires_server:` reaches only a machine that declares that
    server in its `document_store:`. The regression this guards: a brand-new
    coding-harness box (no workspace wired) used to receive the `gws` SKILL.md — a page
    of instructions for MCP tools it cannot call — as the ONLY thing deploy gave it."""
    from agentic.planner import _selected_skills
    for tgt in ("claude-code", "claude-app", "antigravity"):
        spec = {"include_target": tgt}
        if tgt not in reg.skills["gws"].targets:
            continue
        assert "gws" not in {s.name for s in _selected_skills(reg, spec, {})}
        assert "gws" not in {s.name for s in _selected_skills(reg, spec, {"document_store": "none"})}
        assert "gws" in {s.name for s in _selected_skills(reg, spec, {"document_store": "gws"})}
        # a multi-store machine counts as wired when gws is anywhere in the list
        assert "gws" in {s.name for s in
                         _selected_skills(reg, spec, {"document_store": ["gws"]})}
    # curation cannot smuggle it back in: the connection gate is not a preference
    assert "gws" not in {s.name for s in _selected_skills(
        reg, {"include_target": "claude-code"}, {"skills": {"claude-code": {"include": ["gws"]}}})}

def test_fresh_coding_machine_deploys_no_workspace_content():
    """End-to-end guard for the fresh-user path: a machine built from init's
    coding-harness use cases must not receive a workspace skill or MCP wiring for a
    connection it never declared, and its CLAUDE.md must not name a agent-only skill."""
    import copy

    from agentic.init import MACHINE_USE_CASES
    for use_case in ("workstation", "coding"):
        rig = copy.deepcopy(reg)
        m = rig.machines["example-windows"]
        m["targets"] = list(MACHINE_USE_CASES[use_case])
        m.pop("document_store", None)
        outs = planner.plan_machine(rig, "example-windows")
        assert not [o for o in outs if "/gws/" in o.deploy_path or o.deploy_path.endswith("gws.zip")], \
            f"{use_case}: workspace skill deployed without a declared connection"
        assert not [o for o in outs if o.lane == "connections"], \
            f"{use_case}: MCP wiring planned without a declared connection"
        # the context-tree operating rules never reach a coding-harness identity header —
        # they route through an AGENTS.md tree that a coding-harness box does not have.
        for o in outs:
            if o.deploy_path.endswith("CLAUDE.md"):
                assert "The *project root* is `" not in o.content, \
                    f"{use_case}: CLAUDE.md carries the context-tree operating rules"
                assert "Always read `AGENTS.md` within" not in o.content, \
                    f"{use_case}: CLAUDE.md routes through an agentic tree that isn't here"

def test_deployed_workspace_skill_names_no_assistant_machinery():
    """The `gws` skill is the one core skill a coding-harness box can receive. Its BODY
    must not reference machinery only the agentic harness has — `SOUL.md`, overlay harness, or
    overlay harness's `config.yaml` — since those name files that box does not have. (The gate in
    test_requires_server_gates_skill stops it deploying UNWIRED; this covers the wired
    case.)"""
    import copy

    rig = _connected_rig("example-windows")           # document_store: gws → skill deploys
    rig = copy.deepcopy(rig)
    outs = [o for o in planner.plan_machine(rig, "example-windows")
            if "gws" in o.deploy_path and o.target != "overlay-harness"]
    assert outs, "expected the gws skill on a wired coding-harness machine"
    for o in outs:
        body = "\n".join(o.zip_members.values()) if o.zip_members else o.content
        for term in ("SOUL", "overlay harness", "config.yaml"):
            assert term not in body, \
                f"{o.deploy_path}: names agent-only machinery '{term}'"

def test_target_side_skill_curation_rejected():
    """include:/exclude: under a targets/*.yaml skills: block is core, shared by every
    user, and not overlayable — curation belongs on the machine profile instead."""
    import copy

    from agentic.loader import RegistryError, _validate
    for bad_skills in ({"include": ["gws"]}, {"exclude": ["gws"]}):
        reg2 = copy.deepcopy(reg)
        reg2.targets["claude-code"]["skills"].update(bad_skills)
        try:
            _validate(reg2)
            raise AssertionError(f"expected RegistryError for {bad_skills}")
        except RegistryError as e:
            assert "not allowed in targets" in str(e)

def test_machine_side_skill_curation_validation():
    import copy

    from agentic.loader import RegistryError, _validate
    bad_cases = (
        {"claude-code": {"include": ["no-such-skill"]}},
        {"claude-code": {"include": ["gws"], "exclude": ["gws"]}},
        {"not-a-target": {"include": ["gws"]}},
    )
    for bad in bad_cases:
        reg2 = copy.deepcopy(reg)
        reg2.machines["example-windows"]["skills"] = bad
        try:
            _validate(reg2)
            raise AssertionError(f"expected RegistryError for {bad}")
        except RegistryError:
            pass
    # a valid machine-side curation block passes
    reg2 = copy.deepcopy(reg)
    reg2.machines["example-windows"]["skills"] = {"claude-code": {"include": ["gws"]}}
    _validate(reg2)

def test_machine_side_curation_of_a_manual_target_rejected():
    """A manual target stages a menu the operator picks from at upload time, so the planner
    ignores curation there. Rejected loudly rather than silently ignored — the same posture
    the target-side rejection takes, and for the same reason: a list that quietly does nothing
    is worse than one that fails."""
    import copy

    from agentic.loader import RegistryError, _validate
    reg2 = copy.deepcopy(reg)
    reg2.machines["example-windows"]["skills"] = {"claude-app": {"exclude": ["gws"]}}
    try:
        _validate(reg2)
        raise AssertionError("expected RegistryError for curation on a manual target")
    except RegistryError as e:
        assert "cannot be curated" in str(e) and "upload" in str(e)

def test_deselect_then_prune():
    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    reg2 = _connected_rig("example-windows")   # gws needs its connection to deploy at all
    root = Path(__import__("tempfile").mkdtemp(prefix="ae-prune-"))
    assert cmd_deploy(reg2, "example-windows", dry_run=False, force=False, root=root) == 0
    gws_path = next(o.deploy_path for o in planner.plan_machine(reg2, "example-windows")
                    if o.target == "claude-code" and o.deploy_path.endswith("gws/SKILL.md"))
    dest = root / safe_rel(gws_path)
    assert dest.exists()

    # deselect via machine-side exclude: deploy reports an orphan but keeps the file
    reg2.machines["example-windows"]["skills"] = {"claude-code": {"exclude": ["gws"]}}
    assert cmd_deploy(reg2, "example-windows", dry_run=False, force=False, root=root) == 0
    assert dest.exists(), "without --prune the deployed copy must remain"
    import json as _json
    files = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8")
                        )["machines"]["example-windows"]["files"]
    assert gws_path in files, "orphan lock entry must be kept for a later --prune"

    # drift the orphan, then prune: captured to inbox, deleted, lock entry dropped
    dest.write_text(dest.read_text(encoding="utf-8") + "\nlate tool edit\n",
                    encoding="utf-8", newline="\n")
    assert cmd_deploy(reg2, "example-windows", dry_run=False, force=False, root=root,
                      prune=True) == 0
    assert not dest.exists()
    captured = [d for d in (_inbox(root)).iterdir()
                if d.is_dir() and (d / "SKILL.md").exists()
                and "late tool edit" in (d / "SKILL.md").read_text(encoding="utf-8")]
    assert captured, "drifted orphan must be captured before deletion"
    files = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8")
                        )["machines"]["example-windows"]["files"]
    assert gws_path not in files

def test_parse_fragment_rejects_wrong_project_and_bad_shape():
    from agentic import graph
    SC = '{"@vocab":"https://schema.org/"}'
    # a document belonging to a different project than the candidate's slug
    wrong = ('{"@context":%s,"@graph":[{"@id":"http://peccia.net/document/D1",'
             '"@type":"DigitalDocument","identifier":"D1","name":"x","description":"y",'
             '"dateModified":"2026-01-01",'
             '"isPartOf":{"@id":"http://peccia.net/project/OTHER"}}]}' % SC)
    try:
        graph.parse_fragment(wrong, "example-project")
        raise AssertionError("expected GraphError for cross-project fragment")
    except graph.GraphError:
        pass
    # a clean doc-only fragment for the right project parses to one Document
    good = ('{"@context":%s,"@graph":[{"@id":"http://peccia.net/document/D2",'
            '"@type":"DigitalDocument","identifier":"D2","name":"Spec","description":"d",'
            '"dateModified":"2026-02-02",'
            '"isPartOf":{"@id":"http://peccia.net/project/example-project"}}]}' % SC)
    name, desc, docs, efforts = graph.parse_fragment(good, "example-project")
    assert name is None and [d.drive_id for d in docs] == ["D2"]

def test_per_project_binding_deploys_skills():
    """Per-project skill binding: a manifest-bound scope:project skill deploys to that
    project's checkout; a skill not in the manifest does not. Uses an isolated rig so
    the test is independent of overlay local_path config."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["claude-code"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["proj-skill"] = loader.Skill(
        name="proj-skill", rel="local/skills/proj-skill/SKILL.md",
        frontmatter={"targets": ["claude-code"], "scope": "project"}, body="proj body")
    # give example-project a local_path so _local() resolves it (core registry has this)
    r.projects["example-project"]["local_path"]["example-windows"] = "example-project"
    r.projects["example-project"]["skills"] = ["proj-skill"]
    outs = planner.plan_machine(r, "example-windows")
    paths = [o.deploy_path for o in outs]
    # bound skill deployed to this project
    assert any(p.endswith("example-project/.claude/skills/proj-skill/SKILL.md") for p in paths)
    # graph-bootstrap skill not bound → not deployed
    assert not any(p.endswith("example-project/.claude/skills/graph-bootstrap/SKILL.md") for p in paths)

def test_binding_validation_rejects_unknown_and_incompatible():
    import copy

    from agentic import loader
    from agentic.loader import RegistryError, _validate
    r_base = copy.deepcopy(reg)
    r_base.skills["incomp-skill"] = loader.Skill(
        name="incomp-skill", rel="local/skills/incomp-skill/SKILL.md",
        frontmatter={"name": "incomp-skill", "targets": ["context-tree"]}, body="body")
    for mutate in (
        lambda p: p.update(skills=["no-such-skill"]),
        lambda p: p.update(skills=["incomp-skill"]),  # exists but not claude-code-compatible
        lambda p: p.update(skills="plan"),           # not a list
    ):
        r = copy.deepcopy(r_base)
        mutate(r.projects["example-project"])
        try:
            _validate(r)
            raise AssertionError("expected RegistryError")
        except RegistryError:
            pass

def test_agents_manifest_field_rejected_loudly():
    """The agents lane was retired (0.1.3 batch 1) — any manifest `agents:` key, even
    an empty list, is a loud RegistryError, mirroring the retired `org:` field."""
    import copy

    from agentic.loader import RegistryError, _validate
    r = copy.deepcopy(reg)
    r.projects["example-project"]["agents"] = []
    try:
        _validate(r)
        raise AssertionError("expected RegistryError")
    except RegistryError as e:
        assert "agents" in str(e)

def test_repo_basename_forms():
    from agentic.planner import _repo_basename
    assert _repo_basename("git@github.com:Peccia/mitos.git") == \
        "mitos"
    assert _repo_basename("https://github.com/Peccia/foo.git") == "foo"
    assert _repo_basename("https://example.com/bar/") == "bar"

_EX_PARTIAL = "context/projects/example-project.md"


def _rig_with_repos(prose_body: str | None = None):
    """example-windows with example-project carrying two repos (one described), and
    optionally a replacement prose body for its context partial."""
    import copy
    from dataclasses import replace as _replace
    rig = _full_windows_rig()
    rig.projects["example-project"] = copy.deepcopy(rig.projects["example-project"])
    rig.projects["example-project"]["repo"] = [
        "https://github.com/you/frontend.git", "https://github.com/you/backend.git"]
    rig.projects["example-project"]["repo_notes"] = {"frontend": "client UI"}
    if prose_body is not None:
        rig.partials = dict(rig.partials)
        rig.partials[_EX_PARTIAL] = _replace(rig.partials[_EX_PARTIAL], body=prose_body)
    return rig


def _example_node(rig):
    from agentic import planner
    return next(o for o in planner.plan_machine(rig, "example-windows")
                if o.target == "context-tree"
                and o.deploy_path.endswith("Projects/Example Project/AGENTS.md"))


def test_project_node_renders_repo_roster_inside_navigation():
    """A project node's cloned checkouts render as the GENERATED `## Navigation` roster —
    the single source for the repo list — ahead of the generated document block, with no
    `## Workspace Layout` section and no clone URLs. This fixture's prose carries no `##`
    of its own, so the roster supplies the heading."""
    from agentic import render
    node = _example_node(_rig_with_repos())
    assert "## Workspace Layout" not in node.content
    assert "## Navigation" in node.content
    assert "- `frontend/` — client UI" in node.content
    assert "- `backend/`" in node.content          # no note → bare checkout dir
    assert "github.com/you/frontend.git" not in node.content   # URL is deploy machinery
    # Navigation leads the generated document block (reserved-section order, invariant #12)
    assert node.content.index("## Navigation") < node.content.index(
        "Document titles from the knowledge graph")
    assert render.GENERATED_NAV in [s for s, _ in node.section_bodies]


def test_project_node_roster_attaches_under_authored_navigation():
    """When the prose already opens `## Navigation` (the apdict shape), the roster attaches
    beneath the author's routing text instead of emitting a second heading — which splits
    the partial into TWO regions around the generated one. The carve must keep both, or
    adopt would silently drop the half above the roster."""
    from agentic import render
    prose = ("# Example Project\n\nintro line\n\n"
             "## Navigation\n\nrouting prose here\n\n"
             "## Tools\n\n- the browser\n")
    node = _example_node(_rig_with_repos(prose))
    assert node.content.count("## Navigation") == 1      # no duplicate heading
    # roster lands under the authored routing prose, above the next reserved section
    nav = node.content.index("routing prose here")
    assert nav < node.content.index("- `frontend/` — client UI") < node.content.index("## Tools")

    kinds = [s for s, _ in node.section_bodies]
    assert kinds.count(_EX_PARTIAL) == 2, \
        "prose is split around the generated roster, so it contributes two regions"
    carved = render.split_live_sections(node.section_bodies, node.content)
    assert carved is not None
    # the partial's regions rejoin to exactly its authored prose — nothing generated leaks
    # into what adopt would write back
    rejoined = render.rejoin_regions(carved, _EX_PARTIAL)
    assert "frontend/" not in rejoined
    assert "routing prose here" in rejoined and "- the browser" in rejoined

def test_project_node_without_repos_has_no_navigation_roster():
    """A project with no repos degrades to exactly the shape it had before the roster
    existed — no bare `## Navigation` heading, no empty region in the lockfile."""
    from agentic import planner, render
    rig = _full_windows_rig()   # example-project ships repo: "" (absent)
    outs = planner.plan_machine(rig, "example-windows")
    node = next(o for o in outs if o.target == "context-tree"
                and o.deploy_path.endswith("Projects/Example Project/AGENTS.md"))
    assert "## Navigation" not in node.content
    assert render.GENERATED_NAV not in [s for s, _ in node.section_bodies]
    assert [s for s, _ in node.section_bodies].count(
        "context/projects/example-project.md") == 1

def test_plan_clones_lands_in_the_right_tree_per_machine():
    from agentic.planner import plan_clones
    # overlay-harness machine: clones land beside the tree's project node, keyed by the
    # project NAME (_emit_tree uses the name), so the harness resolves a checkout structurally.
    linux = plan_clones(reg, "example-linux")
    lslugs = [c.slug for c in linux]
    assert "mitos" in lslugs                                # non-empty repo → included
    assert "example-project" not in lslugs                 # repo "" → excluded
    lc = next(c for c in linux if c.slug == "mitos")
    assert lc.dest.endswith("context/Projects/Mitos/mitos")   # project NAME "Mitos"
    assert lc.repo == "https://github.com/Peccia/mitos.git"   # HTTPS: clones without a GitHub SSH key
    # claude-code + context-tree machine: the same tree, the same NAME-keyed folder.
    win = plan_clones(reg, "example-windows")
    wc = next(c for c in win if c.slug == "mitos")
    assert wc.dest == "C:/ContextTree/Projects/Mitos/mitos"
    # workstation machine (claude-code only / no agents-md): workstation checkouts are
    # never auto-cloned or pulled.
    workstation = plan_clones(reg, "example-workstation")
    assert workstation == [], "workstations must never auto-clone or pull checkouts"

def test_clone_is_idempotent_and_nondestructive():
    from agentic import commands
    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    from agentic.planner import plan_clones
    calls: list = []

    def fake_clone(repo, dest, branch="", ssh_key=""):
        calls.append(repo)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / ".git").write_text("fake", encoding="utf-8")
        return 0, ""

    mitos_clone = next(c for c in plan_clones(reg, "example-windows")
                       if c.slug == "mitos")
    dest_rel = safe_rel(mitos_clone.dest)
    root = Path(__import__("tempfile").mkdtemp(prefix="ae-clone-"))
    orig = commands._git_clone
    commands._git_clone = fake_clone
    try:
        assert cmd_deploy(reg, "example-windows", dry_run=False, force=False, root=root) == 0
        first_calls = list(calls)
        assert "https://github.com/Peccia/mitos.git" in first_calls  # mitos cloned on first deploy
        assert (root / dest_rel / ".git").exists()
        # a sentinel proves the existing checkout is never touched on redeploy
        (root / dest_rel / "local-work.txt").write_text("mine", encoding="utf-8")
        assert cmd_deploy(reg, "example-windows", dry_run=False, force=False, root=root) == 0
        assert calls == first_calls  # NOT re-cloned (idempotent)
        assert (root / dest_rel / "local-work.txt").read_text(encoding="utf-8") == "mine"
    finally:
        commands._git_clone = orig

def test_clone_failure_is_reported_not_fatal():
    from agentic import commands
    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    from agentic.planner import plan_clones

    def failing_clone(repo, dest, branch="", ssh_key=""):
        return 1, "fatal: could not read Username (auth)"

    dest_rel = safe_rel(plan_clones(reg, "example-windows")[0].dest)
    root = Path(__import__("tempfile").mkdtemp(prefix="ae-clonefail-"))
    orig = commands._git_clone
    commands._git_clone = failing_clone
    try:
        # deploy still succeeds (rc 0) — a clone failure is reported, never fatal
        assert cmd_deploy(reg, "example-windows", dry_run=False, force=False, root=root) == 0
        assert not (root / dest_rel).exists()
    finally:
        commands._git_clone = orig

def test_project_agents_md_includes_graph_index_and_emits_details():
    """Per-project AGENTS.md in assistant_root = prose context + graph titles-index;
    AGENTS_DETAILS.md is emitted alongside it. Projects without a graph get prose only."""
    from agentic import graph as graphmod
    treg, tmp = _temp_registry()
    outputs = planner.plan_machine(treg, "rig")

    # example-project has both context.assistant (prose) and a graph
    proj_agents = [o for o in outputs if "Example Project" in o.deploy_path
                   and o.deploy_path.endswith("AGENTS.md")]
    assert len(proj_agents) == 1, "expected exactly one per-project AGENTS.md"
    pa = proj_agents[0]
    # must contain prose (the assistant context partial has project description content)
    assert len(pa.content) > 200
    # must contain the graph titles-index connection section (H2, under the prose H1)
    assert "## Example Project — Documents" in pa.content
    # titles-only index (no Drive URL or raw ID in index)
    assert "https://drive.google.com/open?id=" not in pa.content
    assert "`EXAMPLE_DOC_ID" not in pa.content

    # AGENTS_DETAILS.md must be emitted alongside
    details = [o for o in outputs if "Example Project" in o.deploy_path
               and o.deploy_path.endswith(graphmod.DETAILS_FILENAME)]
    assert len(details) == 1, "AGENTS_DETAILS.md must be emitted for projects with a graph"
    det = details[0]
    assert "EXAMPLE_DOC_ID_1" in det.content   # raw ID in details (condensed, inline)
    assert "https://drive.google.com/open?id=" not in det.content  # no URL — resolved by ID
    assert det.drift_policy == "generated"

def test_context_tree_plans_no_assistant_branch():
    """The context tree plans no Assistant/ or Collaboration/ branch. SOUL.md stays
    LEAN (the less-is-more lesson): the session protocol only."""
    treg, tmp = _temp_registry()
    outputs = planner.plan_machine(treg, "rig")
    paths = [o.deploy_path for o in outputs]
    assert not any("/Assistant/" in p or "Collaboration/" in p for p in paths), \
        "the context tree has no Assistant/ or Collaboration/ branch"

    # SOUL carries the session protocol, not the org detail
    soul = next(o for o in outputs if o.deploy_path.endswith("SOUL.md"))
    assert "new session" in soul.content
    assert "org-software" not in soul.content, "org detail must not bloat the lean SOUL"

def test_context_tree_root_is_the_project_roster():
    """FR-1: the deployed root of the context tree is Projects/AGENTS.md, the projects
    index with the generated roster; there is no root AGENTS.md beside it."""
    treg, tmp = _temp_registry()
    outputs = planner.plan_machine(treg, "rig")
    root = treg.machines["rig"]["paths"]["context_root"].rstrip("/")
    assert not any(o.deploy_path == f"{root}/AGENTS.md" for o in outputs), \
        "no root AGENTS.md (the retired routing entry point)"
    roster = next((o for o in outputs if o.deploy_path == f"{root}/Projects/AGENTS.md"), None)
    assert roster is not None, "Projects/AGENTS.md (the roster) must be planned"
    assert roster.target == "context-tree" and roster.drift_policy == "protect"
    assert roster.content.startswith("# Projects")
    assert "## Project Roster" in roster.content
    assert "- `Example Project/` (example-project)" in roster.content
    assert planner.lint_node_markdown(roster) == []

def test_context_tree_targets_name_no_assistant_tree():
    """CON-2: no shipped target names the retired Assistant tree, the agentic-root partial
    or an `assistant:` tree key. (`project_context_key: assistant` is the project partial
    key, CON-1, and is allowed.)"""
    import re as _re
    for f in sorted((REPO_ROOT / "targets").glob("*.yaml")):
        text = f.read_text(encoding="utf-8")
        assert "Assistant" not in text, f"{f.name} names Assistant"
        assert "agentic-root" not in text, f"{f.name} names agentic-root"
        assert not _re.search(r"^\s*assistant:\s*$", text, _re.M), f"{f.name} has an assistant: tree key"

def test_context_builder_key_feeds_project_node():
    """FR-18: a manifest's context.builder partial renders the project's node at
    <root>/Projects/<Name>/AGENTS.md, and the loader accepts the key — `builder` is the only
    context label."""
    treg, tmp = _temp_registry()
    treg.projects["example-project"].pop("example", None)
    loader._validate(treg)
    outputs = planner.plan_machine(treg, "rig")
    root = treg.machines["rig"]["paths"]["context_root"].rstrip("/")
    node = next(o for o in outputs if o.deploy_path == f"{root}/Projects/Example Project/AGENTS.md")
    assert node.sources == ["context/projects/example-project.md"]
    assert node.content.startswith("# Example Project")

def test_context_tree_outputs_and_clones_land_under_projects():
    """CON-3: every context-tree output and every clone destination on a context_root
    machine lands under <context_root>/Projects/."""
    treg, tmp = _temp_registry()
    root = treg.machines["rig"]["paths"]["context_root"].rstrip("/")
    prefix = f"{root}/Projects/"
    tree = [o for o in planner.plan_machine(treg, "rig") if o.target == "context-tree"]
    assert tree
    for o in tree:
        assert o.deploy_path.startswith(prefix), o.deploy_path
    clones = planner.plan_clones(treg, "rig")
    assert clones
    for c in clones:
        assert c.dest.startswith(prefix), c.dest

def test_builder_folder_inside_tree_root_plans_one_agents_md():
    """FR-18 / ARB-09: the tree is keyed on `builder`, so a builder project whose folder lies
    inside this machine's tree root (<context_root>/Projects/) gets its AGENTS.md from the tree
    alone — `project_agents` skips it, and plan_machine raises on two outputs for one path.
    A folder outside the root gets project_agents' file, and the project is on the roster
    either way."""
    import copy
    treg, tmp = _temp_registry()
    rig = copy.deepcopy(treg)
    root = rig.machines["rig"]["paths"]["context_root"].rstrip("/")
    home = (tmp / "home").as_posix()

    rig.projects["mitos"]["local_path"]["rig"] = f"{root}/Projects/Mitos"
    outs = planner.plan_machine(rig, "rig")
    page = [o for o in outs if o.deploy_path == f"{root}/Projects/Mitos/AGENTS.md"]
    assert len(page) == 1 and page[0].target == "context-tree"
    assert page[0].sources == ["context/projects/mitos.md"], page[0].sources
    roster = next(o for o in outs if o.deploy_path == f"{root}/Projects/AGENTS.md")
    assert "- `Mitos/` (mitos)" in roster.content

    rig.projects["mitos"]["local_path"]["rig"] = f"{home}/code/Mitos"
    outs = planner.plan_machine(rig, "rig")
    own = [o for o in outs if o.deploy_path == f"{home}/code/Mitos/AGENTS.md"]
    assert len(own) == 1 and own[0].target == "context-tree"
    assert "context/projects/mitos.md" in own[0].sources
    roster = next(o for o in outs if o.deploy_path == f"{root}/Projects/AGENTS.md")
    assert "- `Mitos/` (mitos)" in roster.content

def test_compiler_selfcheck_prefers_upstream_then_origin():
    """The compiler self-check compares against the OFFICIAL remote: `upstream` when a
    contributor's fork added it, else `origin` for a plain user. None when no remotes."""
    if not _git_available():
        return
    import tempfile

    from agentic.sync.selfcheck import _pick_remote
    tmp = Path(tempfile.mkdtemp(prefix="ae-selfcheck-"))
    _run_git(tmp, "init")
    assert _pick_remote(tmp) is None, "no remotes → nothing to compare against"
    _run_git(tmp, "remote", "add", "origin", "https://example.com/fork.git")
    assert _pick_remote(tmp) == "origin", "plain user: origin is the official remote"
    _run_git(tmp, "remote", "add", "upstream", "https://example.com/official.git")
    assert _pick_remote(tmp) == "upstream", "contributor: upstream wins over origin"

def test_git_sync_flow_pull_deploy_push():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-gitsync-flow-"))
    hub = _make_overlay_hub(tmp)
    ra, oa = _clone_overlay(tmp, hub, "machineA")
    rb, ob = _clone_overlay(tmp, hub, "machineB")
    cfg = {"backend": "git",
           "git": {"hub": _run_git(oa, "remote", "get-url", "origin").stdout.strip()}}
    deployed: list = []
    dep = lambda m: deployed.append(m) or 0

    # A authors a change, commits, and syncs → deploy(A) runs between pull and push
    (oa / "identity" / "who.md").write_text("v1-from-A\n", encoding="utf-8")
    _run_git(oa, "commit", "-am", "A edit")
    out = gitsync.git_sync(ra, "machineA", cfg, deploy=dep)
    assert any(line.startswith("push:") for line in out) and deployed == ["machineA"]

    # B syncs → pulls A's change, deploys B, nothing of its own to push
    gitsync.git_sync(rb, "machineB", cfg, deploy=dep)
    assert (ob / "identity" / "who.md").read_text(encoding="utf-8") == "v1-from-A\n"
    assert deployed == ["machineA", "machineB"]

def test_git_sync_halts_on_conflict_without_forcing():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import SyncError
    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-gitsync-conflict-"))
    hub = _make_overlay_hub(tmp)
    ra, oa = _clone_overlay(tmp, hub, "A")
    rb, ob = _clone_overlay(tmp, hub, "B")
    cfg = {"backend": "git",
           "git": {"hub": _run_git(oa, "remote", "get-url", "origin").stdout.strip()}}
    nodep = lambda m: 0

    (oa / "identity" / "who.md").write_text("A-line\n", encoding="utf-8")
    _run_git(oa, "commit", "-am", "A")
    gitsync.git_sync(ra, "A", cfg, deploy=nodep)                 # A pushes

    (ob / "identity" / "who.md").write_text("B-line\n", encoding="utf-8")  # same line, differs
    _run_git(ob, "commit", "-am", "B")
    try:
        gitsync.git_sync(rb, "B", cfg, deploy=nodep)
        raise AssertionError("expected SyncError on rebase conflict")
    except SyncError as e:
        assert "conflict" in str(e).lower() or "rebase" in str(e).lower()
    # B never forced its change onto the hub — a fresh clone still shows A's version
    _rc, oc = _clone_overlay(tmp, hub, "check")
    assert (oc / "identity" / "who.md").read_text(encoding="utf-8") == "A-line\n"

def test_git_sync_refuses_a_remote_that_is_not_the_hub():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import SyncError
    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-gitsync-refuse-"))
    hub = _make_overlay_hub(tmp)
    ra, _oa = _clone_overlay(tmp, hub, "A")                      # origin = hub
    cfg = {"backend": "git", "git": {"hub": "https://example.com/not-your-hub/overlay.git"}}
    try:
        gitsync.git_sync(ra, "A", cfg, deploy=lambda m: 0, dry_run=True)
        raise AssertionError("expected SyncError for a remote that isn't the configured hub")
    except SyncError as e:
        assert "hub" in str(e).lower()

def test_machine_sync_git_needs_hub():
    import copy

    from agentic.loader import RegistryError, _validate
    bad = copy.deepcopy(reg)
    bad.machines["example-linux"]["sync"] = {"backend": "git", "git": {}}
    try:
        _validate(bad)
        raise AssertionError("expected RegistryError (git needs hub)")
    except RegistryError as e:
        assert "hub" in str(e)
    ok = copy.deepcopy(reg)
    ok.machines["example-linux"]["sync"] = {"backend": "git",
                                            "git": {"hub": "ssh://h/overlay.git"}}
    _validate(ok)   # well-formed → no raise

# (removed) the third-party settings-merge validation lane retired with overlay harness, which
# owns its config file whole (no settings-leaf merge). A leftover settings block in a profile
# is now silently ignored, not an error (see loader._validate note 5).

def test_git_sync_init_creates_bare_hub_and_pushes():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-gitinit-"))
    hub = tmp / "hub.git"                       # a LOCAL path that does not exist yet
    root = tmp / "boxA"
    _seed_overlay(root)
    out = gitsync.git_init(root, "boxA", str(hub))
    overlay = root / "registry" / "local"
    # repo made, hook installed, machine recorded, bare hub auto-created
    assert (overlay / ".git").exists()
    assert (overlay / ".git" / "hooks" / "post-merge").exists()
    assert _run_git(overlay, "config", "mitos.machine").stdout.strip() == "boxA"
    assert (hub / "HEAD").exists()              # bare repo created
    assert any("pushed initial overlay" in line for line in out)
    # the hub really holds the overlay — a fresh clone sees who.md
    check = tmp / "check"
    _run_git(tmp, "clone", str(hub), str(check))
    assert (check / "identity" / "who.md").read_text(encoding="utf-8") == "v0\n"

def test_git_sync_clone_onboards_a_new_machine():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-gitclone-"))
    hub = tmp / "hub.git"
    ra = tmp / "boxA"
    _seed_overlay(ra)
    gitsync.git_init(ra, "boxA", str(hub))
    # a brand-new machine clones it
    rb = tmp / "boxB"
    rb.mkdir()
    out = gitsync.git_clone(rb, "boxB", str(hub))
    ob = rb / "registry" / "local"
    assert (ob / "identity" / "who.md").read_text(encoding="utf-8") == "v0\n"
    assert (ob / ".git" / "hooks" / "post-merge").exists()
    assert _run_git(ob, "config", "mitos.machine").stdout.strip() == "boxB"
    assert any("cloned overlay" in line for line in out)

def test_git_sync_init_then_clone_then_sync_end_to_end():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-gite2e-"))
    hub = tmp / "hub.git"
    ra = tmp / "boxA"
    _seed_overlay(ra)
    gitsync.git_init(ra, "boxA", str(hub))
    rb = tmp / "boxB"
    rb.mkdir()
    gitsync.git_clone(rb, "boxB", str(hub))
    oa, ob = ra / "registry" / "local", rb / "registry" / "local"
    cfg = {"git": {"hub": _run_git(oa, "remote", "get-url", "origin").stdout.strip()}}
    deployed: list = []
    dep = lambda m: deployed.append(m) or 0

    # A edits + syncs (push); B syncs (pull → deploy) and sees A's change
    (oa / "identity" / "who.md").write_text("v1-from-A\n", encoding="utf-8")
    _run_git(oa, "commit", "-am", "A edit")
    gitsync.git_sync(ra, "boxA", cfg, deploy=dep)
    gitsync.git_sync(rb, "boxB", cfg, deploy=dep)
    assert (ob / "identity" / "who.md").read_text(encoding="utf-8") == "v1-from-A\n"
    assert deployed == ["boxA", "boxB"]

def test_post_merge_hook_is_installed_guarded_and_targets_deploy():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-githook-"))
    hub = tmp / "hub.git"
    root = tmp / "boxA"
    _seed_overlay(root)
    gitsync.git_init(root, "boxA", str(hub))
    body = (root / "registry" / "local" / ".git" / "hooks" / "post-merge").read_text(
        encoding="utf-8")
    # auto-deploys only when the overlay changed, guarded so it no-ops outside a real checkout
    assert "build/compile.py" in body and "deploy" in body
    assert 'git config mitos.machine' in body
    assert '[ -f "$MITOS_ROOT/build/compile.py" ] || exit 0' in body
    assert "ORIG_HEAD HEAD" in body
    assert "--force" not in body                # never force from the hook

def test_git_sync_init_refuses_an_existing_repo():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import SyncError
    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-gitinit2-"))
    root = tmp / "boxA"
    _seed_overlay(root)
    gitsync.git_init(root, "boxA", str(tmp / "hub.git"))
    try:
        gitsync.git_init(root, "boxA", str(tmp / "hub2.git"))
        raise AssertionError("expected SyncError re-initializing an existing overlay repo")
    except SyncError as e:
        assert "already a git repo" in str(e)

def test_post_merge_hook_fires_deploy_only_on_overlay_change():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-hookfire-"))
    hub = tmp / "hub.git"
    ra = tmp / "boxA"
    _seed_overlay(ra)
    gitsync.git_init(ra, "boxA", str(hub))
    rb = tmp / "boxB"
    rb.mkdir()
    gitsync.git_clone(rb, "boxB", str(hub))
    oa, ob = ra / "registry" / "local", rb / "registry" / "local"
    # plant a stand-in compile.py in boxB so the hook's guard passes and we can see it fire
    (rb / "build").mkdir(parents=True, exist_ok=True)
    sentinel = rb / "deploy-ran.txt"
    (rb / "build" / "compile.py").write_text(
        "import sys, pathlib\n"
        f"pathlib.Path(r'{sentinel}').write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n",
        encoding="utf-8")

    # no change yet → a pull with nothing new must NOT fire the hook
    _run_git(ob, "pull", "origin", "main")
    assert not sentinel.exists()

    # A pushes a real change; B's plain `git pull` (the cron/consumer path) fast-forwards →
    # post-merge fires → deploy runs for THIS machine
    (oa / "identity" / "who.md").write_text("v1\n", encoding="utf-8")
    _run_git(oa, "commit", "-am", "A edit")
    _run_git(oa, "push", "origin", "main")
    _run_git(ob, "pull", "origin", "main")
    assert sentinel.exists(), "post-merge hook did not fire deploy on overlay change"
    assert sentinel.read_text(encoding="utf-8").strip() == "deploy --machine boxB"

def test_git_sync_ssh_key_pins_core_sshcommand_on_init_and_clone():
    if not _git_available():
        return
    import tempfile

    from agentic.sync import git as gitsync
    tmp = Path(tempfile.mkdtemp(prefix="ae-sshkey-"))
    hub = tmp / "hub.git"
    key = tmp / "mitos_id"
    key.write_text("dummy-key\n", encoding="utf-8")   # must exist — init/clone fail-fast otherwise
    ra = tmp / "boxA"
    _seed_overlay(ra)
    out = gitsync.git_init(ra, "boxA", str(hub), ssh_key=str(key))
    oa = ra / "registry" / "local"
    cmd = _run_git(oa, "config", "core.sshCommand").stdout.strip()
    assert "mitos_id" in cmd and "IdentitiesOnly=yes" in cmd
    assert any("ssh key:" in line for line in out)

    # clone carries the same key into the new machine's overlay repo
    rb = tmp / "boxB"
    rb.mkdir()
    gitsync.git_clone(rb, "boxB", str(hub), ssh_key=str(key))
    ob = rb / "registry" / "local"
    assert "mitos_id" in _run_git(ob, "config", "core.sshCommand").stdout.strip()

    # day-to-day sync reconciles from the profile: dropping the key clears core.sshCommand
    import subprocess
    cfg = {"git": {"hub": _run_git(oa, "remote", "get-url", "origin").stdout.strip()}}
    gitsync.git_sync(ra, "boxA", cfg, action="refresh", deploy=lambda m: 0)
    got = subprocess.run(["git", "-C", str(oa), "config", "--get", "core.sshCommand"],
                         capture_output=True, text=True)   # exit 1 when unset
    assert got.returncode != 0 or not got.stdout.strip(), "key not cleared when profile drops it"

def test_machine_sync_git_ssh_key_must_be_a_string():
    import copy

    from agentic.loader import RegistryError, _validate
    bad = copy.deepcopy(reg)
    bad.machines["example-linux"]["sync"] = {
        "git": {"hub": "ssh://h/overlay.git", "ssh_key": ["not", "a", "string"]}}
    try:
        _validate(bad)
        raise AssertionError("expected RegistryError (ssh_key must be a string)")
    except RegistryError as e:
        assert "ssh_key" in str(e)
    ok = copy.deepcopy(reg)
    ok.machines["example-linux"]["sync"] = {
        "git": {"hub": "ssh://h/overlay.git", "ssh_key": "~/.ssh/mitos_id"}}
    _validate(ok)   # well-formed → no raise

def test_ssh_key_bare_name_resolves_to_an_absolute_dot_ssh_path():
    # the Linux failure: a bare `-i id_github_mitos` resolves against git's cwd, not ~/.ssh, so
    # ssh can't find the key and (IdentitiesOnly) fails hard. A bare name must become ~/.ssh/<name>.
    from agentic.sync import git as gitsync
    cmd = gitsync._ssh_command("id_github_mitos")
    expected = (Path.home() / ".ssh" / "id_github_mitos").as_posix()
    assert f'-i "{expected}"' in cmd and "IdentitiesOnly=yes" in cmd
    # an absolute path is honored unchanged
    abs_key = (Path.home() / "keys" / "k").as_posix()
    assert f'-i "{abs_key}"' in gitsync._ssh_command(abs_key)
    # ~ is expanded to an absolute path
    assert (Path.home() / ".ssh" / "k").as_posix() in gitsync._ssh_command("~/.ssh/k")

def test_ssh_key_missing_file_fails_clearly_not_with_rc128():
    from agentic.sync import SyncError
    from agentic.sync import git as gitsync
    gitsync._check_key(None)        # no key → no-op
    try:
        gitsync._check_key("definitely-not-a-real-key-9d3f1a")
        raise AssertionError("expected SyncError for a missing key file")
    except SyncError as e:
        assert "ssh key not found" in str(e) and ".ssh" in str(e)

def test_prompt_example_loads():
    """The shipped example-prompt loads with the expected frontmatter fields and no targets."""
    p = reg.prompts.get("example-prompt")
    assert p is not None, "example-prompt not found in registry"
    assert p.frontmatter.get("category") == "example"
    assert "targets" not in p.frontmatter       # a prompt has no targets and no deployment
    assert not any("example-prompt" in w for w in reg.warnings), "the shipped prompt compiles clean"

def test_prompt_without_targets_is_not_an_error():
    """A prompt with no targets: compiles clean, appears in prompt_index."""
    import copy
    r = copy.deepcopy(reg)
    r.prompts["console-only"] = loader.Prompt(
        name="console-only", rel="prompts/console-only.md",
        frontmatter={"name": "console-only", "category": "test"},
        body="just a prompt",
    )
    loader._validate(r)   # must not raise
    from agentic.review import prompt_index
    idx = prompt_index(r)
    names = [p["name"] for p in idx["prompts"]]
    assert "console-only" in names

def test_prompt_duplicate_name_refused():
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    pdir = tmp / "prompts"
    pdir.mkdir()
    body = "---\nname: dup\ncategory: test\n---\nbody\n"
    (pdir / "a.md").write_text(body, encoding="utf-8")
    (pdir / "b.md").write_text(body, encoding="utf-8")
    try:
        loader._load_prompts(tmp)
        assert False, "should have raised"
    except loader.RegistryError as e:
        assert "duplicate prompt name" in str(e)

def test_prompt_declared_targets_are_retired_not_refused():
    """FR-3: a prompt that still declares `targets:` — empty, a real target, the retired
    `agents-md` or an unknown harness — is reported as retired and never validated."""
    import copy
    for i, declared in enumerate(([], ["claude-code"], ["agents-md", "unknown-harness"],
                                  ["nonexistent-harness"])):
        r = copy.deepcopy(reg)
        rel = f"local/prompts/legacy-{i}.md"
        r.prompts[f"legacy-{i}"] = loader.Prompt(
            name=f"legacy-{i}", rel=rel,
            frontmatter={"name": f"legacy-{i}", "targets": declared}, body="x")
        loader._validate(r)    # must not raise
        notices = [w for w in r.warnings if rel in w]
        assert len(notices) == 1 and "'targets' is retired" in notices[0], notices
        assert "never deploy" in notices[0]

def test_prompt_overlay_replaces_by_name():
    import copy
    r = copy.deepcopy(reg)
    r.prompts["example-prompt"] = loader.Prompt(
        name="example-prompt", rel="local/prompts/example-prompt.md",
        frontmatter={"name": "example-prompt", "category": "overridden"},
        body="overlay body",
    )
    p = r.prompts["example-prompt"]
    assert p.category == "overridden"
    assert p.rel.startswith("local/")

def test_deploy_plans_no_prompt_output():
    """FR-1, FR-3, FR-4 (T-1): a machine with Claude Code, Antigravity and Claude Desktop plans
    no prompt output — including for a prompt that still lists targets and a manifest that
    still lists prompts. Compile passes and reports each as retired; a sandbox deploy writes no
    `.claude/commands/` folder."""
    import contextlib
    import io
    import tempfile

    import yaml as _y

    from agentic.commands import _local_os, cmd_compile, cmd_deploy
    _r, tmp = _temp_registry()
    home = (tmp / "home").as_posix()
    profile = {
        "name": "pm", "os": _local_os(),
        "targets": ["claude-code", "antigravity", "claude-app"],
        "paths": {"projects_root": f"{home}/Projects",
                  "claude_code_skills": f"{home}/.claude/skills",
                  "claude_code_agents": f"{home}/.claude/agents",
                  "antigravity_config": f"{home}/.gemini/config",
                  "antigravity_skills": f"{home}/.gemini/config/skills",
                  "claude_skills_staging": f"{home}/ClaudeSkills",
                  "claude_desktop_config": f"{home}/Claude/claude_desktop_config.json"},
    }
    (tmp / "machines" / "pm.yaml").write_text(_y.safe_dump(profile), encoding="utf-8")
    pdir = tmp / "registry" / "local" / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    for name, targets in (("p-claude", "[claude-code]"), ("p-empty", "[]"),
                          ("p-mixed", "[agents-md, unknown-harness]")):
        (pdir / f"{name}.md").write_text(
            f"---\nname: {name}\ndescription: d\nversion: 1.0.0\ncategory: general\n"
            f"targets: {targets}\n---\n\nBody of {name}.\n", encoding="utf-8")
    manifest = tmp / "registry" / "projects" / "example-project.yaml"
    mdata = _y.safe_load(manifest.read_text(encoding="utf-8"))
    mdata.setdefault("local_path", {})["pm"] = "example-project"
    mdata["prompts"] = ["p-claude", "no-such-prompt"]
    manifest.write_text(_y.safe_dump(mdata, sort_keys=False), encoding="utf-8")

    r = loader.load(tmp)                              # must not raise
    for name in ("p-claude", "p-empty", "p-mixed"):
        assert any(f"local/prompts/{name}.md" in w and "'targets' is retired" in w
                   for w in r.warnings), r.warnings
    assert any("project example-project" in w and "'prompts:' is retired and ignored" in w
               for w in r.warnings), r.warnings
    assert "prompts" not in r.projects["example-project"], "the manifest list is dropped"

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cmd_compile(r, tmp / "dist") == 0
    printed = out.getvalue()
    assert printed.count("'targets' is retired") == 3, printed
    assert "'prompts:' is retired and ignored" in printed

    outputs = planner.plan_machine(r, "pm")
    assert outputs, "the machine plans real output"
    assert not any(s.startswith(("prompts/", "local/prompts/")) for o in outputs for s in o.sources)
    assert not any(".claude/commands" in o.deploy_path or n in o.deploy_path
                   for o in outputs for n in ("p-claude", "p-empty", "p-mixed"))

    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    assert cmd_deploy(r, "pm", dry_run=False, force=False, root=root) == 0
    assert not [d for d in root.rglob("commands") if ".claude" in d.as_posix()], \
        "a deploy must create no .claude/commands folder"

def test_claude_app_desktop_mcp_config_planned():
    """When claude_desktop_config is set, claude-app plans a json_merge MCP bridge."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["claude-app"]
    r.machines["example-windows"]["paths"]["claude_desktop_config"] = (
        "C:/Users/Paul/AppData/Roaming/Claude/claude_desktop_config.json"
    )
    outputs = planner.plan_machine(r, "example-windows")
    mcp_outs = [o for o in outputs if o.target == "claude-app" and o.kind == "json_merge"]
    assert mcp_outs, "no claude-app MCP output"
    o = mcp_outs[0]
    gws = r.servers["servers"]["gws"]
    assert o.owned_keys == [f"mcpServers.{gws['alias']}"]
    assert o.target_file == o.deploy_path
    assert o.lane == "connections"
    assert "claude_desktop_config.json" in o.deploy_path
    import json
    parsed = json.loads(o.content)
    assert "mcpServers" in parsed
    alias = gws["alias"]
    assert alias in parsed["mcpServers"]
    # example-windows is os: windows -> npx is bridged via `cmd /c` (Electron can't
    # spawn the .cmd shim directly). gws is streamable-http, so it gets the bridge.
    entry = parsed["mcpServers"][alias]
    assert entry["command"] == "cmd"
    assert entry["args"][:3] == ["/c", "npx", "-y"]

def test_claude_app_no_desktop_path_no_mcp_output():
    """Without claude_desktop_config, claude-app emits no MCP config (skills still ok)."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["claude-app"]
    # deliberately no claude_desktop_config key in paths
    r.machines["example-windows"]["paths"].pop("claude_desktop_config", None)
    outputs = planner.plan_machine(r, "example-windows")
    assert not any(o.target == "claude-app" and o.kind == "json_merge" for o in outputs)

def test_claude_app_bridge_pins_exact_version():
    """SECURITY: the bridge package must be pinned to an exact version, never a bare or
    floating spec — a floating tag would let a hijacked publish run on every launch."""
    from agentic.render import claude_desktop_mcp_config, MCP_REMOTE_SPEC
    assert "@" in MCP_REMOTE_SPEC, "bridge spec must carry an exact @version"
    assert not MCP_REMOTE_SPEC.endswith("@latest")
    server = {"url": "http://x/mcp", "transport": "streamable-http"}
    for os_name in ("windows", "linux", "darwin"):
        args = claude_desktop_mcp_config(_wired(server, "a"), os_name=os_name)["mcpServers"]["a"]["args"]
        assert MCP_REMOTE_SPEC in args, "bridge must reference the pinned spec"
        assert "mcp-remote" not in args, "bare/floating package name must not appear"

def test_claude_app_desktop_render():
    """A streamable-http server over plain http: bridged via pinned mcp-remote with
    `--transport http-only` (no SSE fallback) AND `--allow-http` (http opt-in), OS-aware."""
    from agentic.render import claude_desktop_mcp_config, MCP_REMOTE_SPEC
    server = {"url": "http://localhost:8000/mcp", "transport": "streamable-http", "tools": {}}
    win = claude_desktop_mcp_config(_wired(server, "my-alias"), os_name="windows")
    assert win == {"mcpServers": {"my-alias": {
        "command": "cmd",
        "args": ["/c", "npx", "-y", MCP_REMOTE_SPEC, "http://localhost:8000/mcp",
                 "--transport", "http-only", "--allow-http"]}}}
    nix = claude_desktop_mcp_config(_wired(server, "my-alias"), os_name="linux")
    assert nix == {"mcpServers": {"my-alias": {
        "command": "npx",
        "args": ["-y", MCP_REMOTE_SPEC, "http://localhost:8000/mcp",
                 "--transport", "http-only", "--allow-http"]}}}

def test_claude_app_desktop_render_https_no_allow_http():
    """An https server gets no --allow-http (only plain http needs the opt-in)."""
    from agentic.render import claude_desktop_mcp_config
    server = {"url": "https://remote.example/mcp", "transport": "streamable-http"}
    args = claude_desktop_mcp_config(_wired(server, "a"), os_name="linux")["mcpServers"]["a"]["args"]
    assert "--allow-http" not in args
    assert args[-2:] == ["--transport", "http-only"]

def test_claude_app_desktop_render_sse_transport():
    """An SSE server forces --transport sse-only."""
    from agentic.render import claude_desktop_mcp_config
    server = {"url": "https://remote.example/sse", "transport": "sse"}
    args = claude_desktop_mcp_config(_wired(server, "a"), os_name="linux")["mcpServers"]["a"]["args"]
    assert args[-2:] == ["--transport", "sse-only"]

def test_claude_app_desktop_render_stdio_passthrough():
    """A native stdio server (command/args) is passed through unbridged."""
    from agentic.render import claude_desktop_mcp_config
    server = {"command": "my-server", "args": ["--flag"], "transport": "stdio"}
    result = claude_desktop_mcp_config(_wired(server, "my-alias"), os_name="windows")
    assert result == {"mcpServers": {"my-alias": {"command": "my-server", "args": ["--flag"]}}}

def test_claude_app_in_known_targets():
    """claude-app is a valid KNOWN_TARGET — machines can list it without error."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["claude-app"]
    loader._validate(r)   # must not raise


def test_load_machine_yaml_prefers_local_overlay():
    """_load_machine_yaml reads local overlay first; falls back to core machines/."""
    import tempfile, shutil
    import yaml as _y
    from mitos import _load_machine_yaml

    tmp = Path(tempfile.mkdtemp(prefix="ae-mymach-"))
    try:
        core_machines = tmp / "registry" / "machines"
        local_machines = tmp / "registry" / "local" / "machines"
        core_machines.mkdir(parents=True)
        local_machines.mkdir(parents=True)

        # core declares "boxA"
        (core_machines / "boxa.yaml").write_text(
            "name: boxA\nos: linux\nsync:\n  git:\n    hub: ssh://core/hub.git\n",
            encoding="utf-8")

        # local overrides "boxA" with a different hub
        (local_machines / "boxa.yaml").write_text(
            "name: boxA\nos: linux\nsync:\n  git:\n    hub: ssh://local/hub.git\n",
            encoding="utf-8")

        # local overlay wins
        result = _load_machine_yaml(tmp, "boxA")
        assert result is not None
        assert result["sync"]["git"]["hub"] == "ssh://local/hub.git"

        # unknown machine → None
        assert _load_machine_yaml(tmp, "ghost") is None

        # core-only machine (not in local) is still found
        (core_machines / "boxc.yaml").write_text(
            "name: boxC\nos: windows\n", encoding="utf-8")
        result_c = _load_machine_yaml(tmp, "boxC")
        assert result_c is not None and result_c["os"] == "windows"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_cmd_sync_proceeds_with_stale_registry():
    """_cmd_sync must NOT abort when loader.load() raises RegistryError on pull/all actions, and
    the deploy step must reload the registry FRESH (post-pull), not reuse a captured stale one.

    The chicken-and-egg: a stale overlay (e.g. skill referencing a removed target) blocks
    loader.load(), which previously prevented the pull that would have fixed it. Now _cmd_sync
    falls back to _load_machine_yaml() for the sync config so the pull can fix the overlay,
    then reloads the registry fresh for the deploy step.
    """
    import argparse
    from unittest.mock import patch, MagicMock
    from agentic.loader import RegistryError
    from mitos import _cmd_sync

    hub_cfg = "ssh://hub.example/overlay.git"
    machine_cfg = {"name": "stale-box", "os": "linux",
                   "sync": {"git": {"hub": hub_cfg, "branch": "main"}}}

    args = argparse.Namespace(machine="stale-box", action="pull",
                              dry_run=False, hub=None, remote=None, branch=None,
                              ssh_key=None)

    # loader.load: 1st call (top of _cmd_sync) raises (stale overlay), 2nd call (inside the
    # deploy closure, AFTER the pull) returns a fresh registry sentinel — the pull fixed it.
    fresh_reg = MagicMock(name="fresh_reg")
    load_mock = MagicMock(side_effect=[RegistryError("stale target 'claude-ai'"), fresh_reg])

    deploy_args: list = []

    def fake_cmd_deploy(reg, machine, prune, force):
        deploy_args.append((reg, machine, prune, force))
        return 0

    # fake git_sync mirrors the real pull/all path: it INVOKES the deploy callable between
    # pull and push, so the fresh-reload closure is actually exercised.
    sync_calls: list = []

    def fake_git_sync(root, machine, cfg, *, action, dry_run, deploy):
        sync_calls.append((machine, action))
        rc = deploy(machine)        # the real git_sync raises SyncError if this is nonzero
        assert rc == 0
        return iter([f"deploy: applied overlay to {machine}"])

    with patch("agentic.loader.load", load_mock):
        with patch("mitos._load_machine_yaml", return_value=machine_cfg):
            with patch("agentic.commands.cmd_deploy", side_effect=fake_cmd_deploy):
                with patch("agentic.sync.git_sync", side_effect=fake_git_sync):
                    with patch("mitos._compiler_check"):
                        rc = _cmd_sync(args)

    # must NOT have returned 2 (the old abort-on-RegistryError path)
    assert rc == 0, f"expected 0 (sync proceeded), got {rc}"
    # git_sync was actually called — sync was not short-circuited
    assert sync_calls == [("stale-box", "pull")]
    # loader.load was called twice: the failed pre-pull load + the fresh post-pull reload
    assert load_mock.call_count == 2, "deploy must reload the registry fresh, not reuse the stale one"
    # cmd_deploy received the FRESH registry (the 2nd load), never the stale pre-pull snapshot
    assert len(deploy_args) == 1
    assert deploy_args[0][0] is fresh_reg, "deploy must run against the post-pull registry"
    assert deploy_args[0][1] == "stale-box"

    # init/clone still abort on RegistryError — they need a valid registry to proceed
    for bad_action in ("init", "clone"):
        args2 = argparse.Namespace(machine="stale-box", action=bad_action,
                                   dry_run=False, hub="ssh://h/x.git", remote=None,
                                   branch=None, ssh_key=None)
        with patch("agentic.loader.load", side_effect=RegistryError("stale target")):
            with patch("mitos._compiler_check"):
                rc2 = _cmd_sync(args2)
        assert rc2 == 2, f"expected 2 (abort) for action={bad_action!r}, got {rc2}"


def test_cmd_sync_deploy_fails_when_pull_did_not_fix_overlay():
    """If the registry is STILL invalid after the pull (the fix wasn't in the hub, or it's a
    genuine corruption), the deploy step must fail (rc 1 → SyncError), so a bad deploy is never
    followed by a push."""
    import argparse
    from unittest.mock import patch, MagicMock
    from agentic.loader import RegistryError
    from agentic.sync import SyncError
    from mitos import _cmd_sync

    machine_cfg = {"name": "stale-box", "os": "linux",
                   "sync": {"git": {"hub": "ssh://h/x.git", "branch": "main"}}}
    args = argparse.Namespace(machine="stale-box", action="all",
                              dry_run=False, hub=None, remote=None, branch=None, ssh_key=None)

    # both loads raise — pre-pull AND post-pull (the pull did not carry a fix)
    load_mock = MagicMock(side_effect=RegistryError("still stale"))

    def fake_git_sync(root, machine, cfg, *, action, dry_run, deploy):
        rc = deploy(machine)                 # the deploy closure reloads → still raises → rc 1
        if rc != 0:
            raise SyncError(f"deploy --machine {machine} failed (rc {rc})")
        return iter([])

    with patch("agentic.loader.load", load_mock):
        with patch("mitos._load_machine_yaml", return_value=machine_cfg):
            with patch("agentic.sync.git_sync", side_effect=fake_git_sync):
                with patch("mitos._compiler_check"):
                    rc = _cmd_sync(args)

    assert rc == 1, "a deploy that fails on a still-invalid registry must surface as rc 1"



# ── skill extensions (render-time splice only) — R1/R2 ─────────────────────────
# ── skill scope: global (default) | project ─────────────────────────────────────
def test_antigravity_deploys_global_scope_skill_to_shared_dir():
    """Default scope (global): an antigravity-targeted skill deploys to the shared
    antigravity_skills directory, whether or not any project binds it."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["antigravity"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["global-skill"] = loader.Skill(
        name="global-skill", rel="local/skills/global-skill/SKILL.md",
        frontmatter={"targets": ["antigravity"]}, body="global body")
    outputs = planner.plan_machine(r, "example-windows")
    matches = [o for o in outputs if "global-skill" in o.deploy_path]
    assert len(matches) == 1
    assert matches[0].target == "antigravity"
    # Agent Skills standard shape: a folder per skill, SKILL.md inside, with
    # name/description frontmatter (description drives Antigravity's discovery).
    assert matches[0].deploy_path.replace("\\", "/").endswith("global-skill/SKILL.md")
    assert matches[0].content.startswith("---\n")
    assert "name: global-skill" in matches[0].content

def test_antigravity_excludes_unbound_project_scoped_skill_from_shared_dir_and_everywhere():
    """scope: project skill targeting antigravity, not bound to any project, deploys
    nowhere — NOT the shared antigravity_skills dir (that's the point of scoping it), and
    no project picks it up because none binds it."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["antigravity"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["proj-skill"] = loader.Skill(
        name="proj-skill", rel="local/skills/proj-skill/SKILL.md",
        frontmatter={"targets": ["antigravity"], "scope": "project"}, body="proj body")
    outputs = planner.plan_machine(r, "example-windows")
    assert not any("proj-skill" in o.deploy_path for o in outputs)

def test_antigravity_deploys_project_scoped_skill_only_to_bound_project_local_path():
    """scope: project skill bound via a project's skills: list deploys to that project's
    own <local_path>/.agents/skills/ — never the shared antigravity_skills directory."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["antigravity"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["proj-skill"] = loader.Skill(
        name="proj-skill", rel="local/skills/proj-skill/SKILL.md",
        frontmatter={"targets": ["antigravity"], "scope": "project"}, body="proj body")
    r.projects["example-project"]["local_path"]["example-windows"] = "example-project"
    r.projects["example-project"]["skills"] = ["proj-skill"]
    outputs = planner.plan_machine(r, "example-windows")
    matches = [o for o in outputs if "proj-skill" in o.deploy_path]
    assert len(matches) == 1, "must deploy exactly once — project path only, no shared copy"
    o = matches[0]
    assert o.target == "antigravity"
    assert ("example-project/.agents/skills/proj-skill/SKILL.md"
            in o.deploy_path.replace("\\", "/"))

def test_antigravity_project_scoped_skill_not_deployed_to_other_projects():
    """A project-scoped skill bound to one project does not leak into a sibling project
    that doesn't bind it."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["antigravity"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["proj-skill"] = loader.Skill(
        name="proj-skill", rel="local/skills/proj-skill/SKILL.md",
        frontmatter={"targets": ["antigravity"], "scope": "project"}, body="proj body")
    r.projects["example-project"]["local_path"]["example-windows"] = "example-project"
    r.projects["example-project"]["skills"] = ["proj-skill"]
    r.projects["mitos"]["local_path"]["example-windows"] = "Mitos"
    # mitos does NOT bind proj-skill
    outputs = planner.plan_machine(r, "example-windows")
    matches = [o for o in outputs if "proj-skill" in o.deploy_path]
    assert len(matches) == 1
    assert "example-project" in matches[0].deploy_path.replace("\\", "/")
    assert "Mitos" not in matches[0].deploy_path

def test_overlay_harness_ignores_scope_and_still_deploys_project_scoped_skill_globally():
    """overlay harness deliberately does not participate in scoping — a scope: project skill
    that also targets overlay-harness still ships to the global overlay-harness skills dir."""
    treg, tmp = _temp_registry()
    treg.skills["proj-and-overlay-harness"] = loader.Skill(
        name="proj-and-overlay-harness", rel="local/skills/proj-and-overlay-harness/SKILL.md",
        frontmatter={"name": "proj-and-overlay-harness", "targets": ["overlay-harness", "antigravity"],
                    "scope": "project"}, body="body")
    outputs = planner.plan_machine(treg, "rig")
    matches = [o for o in outputs if o.target == "overlay-harness" and "proj-and-overlay-harness" in o.deploy_path]
    assert len(matches) == 1, "overlay-harness must still deploy a scope:project skill globally"

def test_claude_code_deploys_global_scope_skill_to_personal_skills_dir():
    """Default scope (global): a claude-code-targeted skill deploys once to the personal
    claude_code_skills directory (~/.claude/skills/) — no project binding needed. This is
    the new capability that closes the historical claude-code/antigravity asymmetry."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["claude-code"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["personal-skill"] = loader.Skill(
        name="personal-skill", rel="local/skills/personal-skill/SKILL.md",
        frontmatter={"name": "personal-skill", "targets": ["claude-code"]}, body="global body")
    outputs = planner.plan_machine(r, "example-windows")
    matches = [o for o in outputs if "personal-skill" in o.deploy_path]
    assert len(matches) == 1
    assert matches[0].target == "claude-code"
    assert matches[0].deploy_path.replace("\\", "/").endswith("personal-skill/SKILL.md")

def test_claude_code_project_scoped_skill_deploys_only_to_bound_project():
    """scope: project skill bound via a project's skills: list deploys only to that
    project's .claude/skills/ — never the personal claude_code_skills directory."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["claude-code"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["proj-cc-skill"] = loader.Skill(
        name="proj-cc-skill", rel="local/skills/proj-cc-skill/SKILL.md",
        frontmatter={"name": "proj-cc-skill", "targets": ["claude-code"], "scope": "project"},
        body="proj body")
    r.projects["example-project"]["local_path"]["example-windows"] = "example-project"
    r.projects["example-project"]["skills"] = ["proj-cc-skill"]
    outputs = planner.plan_machine(r, "example-windows")
    matches = [o for o in outputs if "proj-cc-skill" in o.deploy_path]
    assert len(matches) == 1, "must deploy exactly once — project path only, no personal-dir copy"
    assert ("example-project/.claude/skills/proj-cc-skill/SKILL.md"
            in matches[0].deploy_path.replace("\\", "/"))

def test_claude_code_global_scope_skill_unbound_to_any_project_still_deploys():
    """Unlike scope: project (which requires a project binding to deploy anywhere),
    scope: global needs no project manifest entry at all."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["claude-code"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["unbound-global"] = loader.Skill(
        name="unbound-global", rel="local/skills/unbound-global/SKILL.md",
        frontmatter={"name": "unbound-global", "targets": ["claude-code"]}, body="body")
    # no project manifest lists "unbound-global" in skills:
    outputs = planner.plan_machine(r, "example-windows")
    assert any("unbound-global" in o.deploy_path for o in outputs)


def test_skill_deploy_warnings_flags_machine_curated_exclusion():
    """A skill compatible with a target (its own frontmatter says so) but filtered out
    by this machine's curation is reported as a warning — the filter is never silent."""
    r = _connected_rig("example-windows")   # gws is otherwise filtered by requires_server
    r.machines["example-windows"]["skills"] = {"claude-code": {"exclude": ["gws"]}}
    warnings = planner.skill_deploy_warnings(r, "example-windows")
    assert any("'gws'" in w and "'claude-code'" in w and "curation" in w for w in warnings)

def test_skill_deploy_warnings_name_the_missing_connection():
    """A requires_server drop is reported as such, not misattributed to curation — the
    operator needs to know the fix is `document_store:`, not an exclude list."""
    warnings = planner.skill_deploy_warnings(reg, "example-workstation")   # ships unconnected
    assert any("'gws'" in w and "requires the 'gws' connection" in w
               and "document_store" in w for w in warnings)
    assert not any("curation" in w for w in warnings)


# ── manual targets stage a menu: no curation, no leak ─────────────────────────
def test_a_manual_target_stages_every_compatible_skill_ignoring_curation():
    """claude-app STAGES a zip; a human uploads it. The choice already happens at upload time,
    so curating the pile only removes options the operator can no longer reach without a
    registry edit and a redeploy."""
    import copy
    r = copy.deepcopy(reg)
    r.skills["stage-me"] = loader.Skill(
        name="stage-me", rel="local/skills/stage-me/SKILL.md",
        frontmatter={"name": "stage-me", "targets": ["claude-app"]}, body="body")
    # a curation list the loader would now reject, forced in to prove the planner ignores it
    r.machines["example-windows"]["skills"] = {"claude-app": {"exclude": ["stage-me"]}}
    sk_spec = r.targets["claude-app"]["skills"]
    selected = {s.name for s in planner._selected_skills(r, sk_spec,
                                                         r.machines["example-windows"])}
    assert "stage-me" in selected


def test_a_manual_target_never_reports_a_scope_leak_or_a_curation_exclusion():
    """Every diagnostic has to leave a configuration that is correct AND quiet. On claude-app
    both lines used to fire whatever the operator did — exclude the skill and it warned that it
    was excluded, keep it and it warned that it leaked — so the only silent configuration was to
    drop the target from the skill's frontmatter, i.e. to give the capability up."""
    import copy
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["skills"] = {}
    r.skills["proj-and-claude-app"] = loader.Skill(
        name="proj-and-claude-app", rel="local/skills/proj-and-claude-app/SKILL.md",
        frontmatter={"name": "proj-and-claude-app", "targets": ["claude-app"],
                     "scope": "project"}, body="body")
    warnings = planner.skill_deploy_warnings(r, "example-windows")
    assert not any("proj-and-claude-app" in w for w in warnings)


def test_a_manual_target_still_honours_requires_server():
    """Which MCP connections a box has is a fact about the box, not a preference. A skill that
    is nothing but instructions for a server this machine never wired is a dangling instruction
    whether a human uploaded it or the compiler wrote it."""
    import copy
    r = copy.deepcopy(reg)
    r.skills["needs-gws"] = loader.Skill(
        name="needs-gws", rel="local/skills/needs-gws/SKILL.md",
        frontmatter={"name": "needs-gws", "targets": ["claude-app"],
                     "requires_server": "gws"}, body="body")
    r.machines["example-windows"].pop("document_store", None)
    sk_spec = r.targets["claude-app"]["skills"]
    selected = {s.name for s in planner._selected_skills(r, sk_spec,
                                                         r.machines["example-windows"])}
    assert "needs-gws" not in selected
    assert any("needs-gws" in w and "requires the 'gws' connection" in w
               for w in planner.skill_deploy_warnings(r, "example-windows"))

def test_skill_deploy_warnings_silent_when_nothing_filtered_or_leaked():
    warnings = planner.skill_deploy_warnings(_connected_rig("example-windows"), "example-windows")
    assert warnings == []


# ── skill supporting files (examples/, scripts/) — R5/R6 ───────────────────────
def test_plan_overlay_harness_emits_skill_resource_outputs():
    from agentic.loader import SkillResource
    treg, tmp = _temp_registry()
    skill = treg.skills["gws"]
    skill.resources = {
        "examples/sample.md": SkillResource(text="ex\n", rel="skills/gws/examples/sample.md"),
        "scripts/check.sh": SkillResource(text="#!/bin/sh\necho ok\n",
                                          rel="skills/gws/scripts/check.sh"),
    }
    outs = planner.plan_machine(treg, "rig")
    skill_md = next(o for o in outs if o.target == "overlay-harness"
                    and o.deploy_path.endswith("gws/SKILL.md"))
    base_dir = skill_md.deploy_path.rsplit("/", 1)[0]
    example_out = next(o for o in outs if o.deploy_path == f"{base_dir}/examples/sample.md")
    script_out = next(o for o in outs if o.deploy_path == f"{base_dir}/scripts/check.sh")
    assert example_out.content == "ex\n"
    assert example_out.sources == ["skills/gws/examples/sample.md"]   # routes to its OWN file
    assert example_out.drift_policy == skill_md.drift_policy
    assert script_out.executable is True
    assert example_out.executable is False

def test_plan_antigravity_emits_skill_resources_alongside_skill_md():
    """Antigravity mirrors claude-code: supporting files deploy alongside SKILL.md, each
    routing back to its OWN registry path — the historical antigravity path dropped them."""
    import copy
    from agentic.loader import Skill, SkillResource
    r = copy.deepcopy(reg)
    r.machines["example-windows"]["targets"] = ["antigravity"]
    r.machines["example-windows"]["paths"]["projects_root"] = "C:/Projects"
    r.skills["ag-skill"] = Skill(
        name="ag-skill", rel="local/skills/ag-skill/SKILL.md",
        frontmatter={"name": "ag-skill", "targets": ["antigravity"]},
        body="base body",
        resources={"scripts/check.sh": SkillResource(
            text="#!/bin/sh\necho ok\n", rel="local/skills/ag-skill/scripts/check.sh")})
    outs = planner.plan_machine(r, "example-windows")
    skill_md = next(o for o in outs if o.target == "antigravity"
                    and o.deploy_path.replace("\\", "/").endswith("ag-skill/SKILL.md"))
    assert "base body" in skill_md.content
    base_dir = skill_md.deploy_path.rsplit("/", 1)[0]
    script_out = next(o for o in outs if o.deploy_path == f"{base_dir}/scripts/check.sh")
    assert script_out.executable is True
    assert script_out.sources == ["local/skills/ag-skill/scripts/check.sh"]

def test_plan_claude_app_zip_bundles_resources_deterministically():
    import dataclasses

    from agentic.commands import _payload
    from agentic.loader import SkillResource
    rig = _full_windows_rig()
    rig.skills["gws"].resources = {
        "examples/sample.md": SkillResource(text="ex\n", rel="skills/gws/examples/sample.md"),
    }
    outs = planner.plan_machine(rig, "example-windows")
    # by NAME: `next(...)` used to work only because gws was the sole claude-app skill, so
    # this started picking whichever one sorts first the moment another shipped.
    zip_out = next(o for o in outs if o.target == "claude-app" and o.kind == "zip"
                   and o.deploy_path.endswith("gws.zip"))
    assert zip_out.zip_members
    assert zip_out.zip_members["gws/SKILL.md"] == zip_out.content
    assert zip_out.zip_members["gws/examples/sample.md"] == "ex\n"
    # deterministic payload bytes regardless of dict insertion order (R3)
    payload1 = _payload(zip_out)
    reordered = dataclasses.replace(
        zip_out, zip_members={k: zip_out.zip_members[k]
                              for k in reversed(list(zip_out.zip_members))})
    assert payload1 == _payload(reordered)

def test_plan_claude_app_zip_without_resources_uses_plain_zip_member():
    # the common case (no resources) must not regress to the multi-member path —
    # zip_members stays empty so _payload falls back to zip_member+content.
    rig = _full_windows_rig()
    outs = planner.plan_machine(rig, "example-windows")
    # by NAME: `next(...)` used to work only because gws was the sole claude-app skill, so
    # this started picking whichever one sorts first the moment another shipped.
    zip_out = next(o for o in outs if o.target == "claude-app" and o.kind == "zip"
                   and o.deploy_path.endswith("gws.zip"))
    assert zip_out.zip_members == {}
    assert zip_out.zip_member == "gws/SKILL.md"


def test_project_roster_block_aliases():
    """project_roster_block emits [aliases: ...] between the slug and description."""
    from agentic import render
    projects = [
        {"name": "Apdict", "slug": "apdict", "aliases": ["sensual predictions", "apdicts"],
         "description": "Financial narrative processing"},
        {"name": "Mitos", "slug": "mitos", "description": "Human-agentic harness"},
    ]
    roster = render.project_roster_block(projects)
    assert "- `Apdict/` (apdict) [aliases: sensual predictions, apdicts] — Financial narrative processing" in roster
    assert "- `Mitos/` (mitos) — Human-agentic harness" in roster

def test_agent_only_skills_have_no_harness_shell_steps():
    """A skill deployed only to overlay-harness is read by a harness that runs no shell. A step telling
    it to run git, python, or a Mitos verb is inert at best and a false promise at worst — unless the
    line hands the command to the owner. Checks fenced-block lines and inline code spans."""
    import re

    import yaml as _y
    rule = re.compile(r"^(git |python|py |build/\.venv|\.?/?mitos (sync|deploy|update|compile)"
                      r"|.*compile\.py (compile|deploy))")
    problems = []
    for path in sorted((REPO_ROOT / "registry" / "skills").glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        _, head, body = text.split("---", 2)
        if (_y.safe_load(head) or {}).get("targets") != ["overlay-harness"]:
            continue
        in_fence = False
        for n, line in enumerate(body.splitlines(), 1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            snippets = [line.strip()] if in_fence else re.findall(r"`([^`]+)`", line)
            if "the owner" in line:
                continue
            for s in snippets:
                if rule.match(s.strip()):
                    problems.append(f"{path.parent.name}: body line {n}: `{s}` "
                                    f"(agent-only skill runs a shell step; hand it to the owner)")
    assert not problems, "\n".join(problems)


def test_agents_md_image_hint_line():
    """A project holding an image renders `(date · image)` and one hint line after the
    intro in the details and full views; the titles-only index never carries it, and a
    project without images renders byte-identically to before (no hint)."""
    from agentic import graph as g
    plain = g.ProjectGraph(slug="p", name="P", description="", documents=[
        g.Document("D1", "Spec", "s", "2026-01-02", doc_type="document")])
    with_img = g.ProjectGraph(slug="p", name="P", description="", documents=[
        g.Document("D1", "Spec", "s", "2026-01-02", doc_type="document"),
        g.Document("I1", "Board", "whiteboard", "2026-01-01", doc_type="image")])
    for render in (g.project_details_markdown, g.project_full_markdown):
        out = render(with_img)
        assert out.count(g.IMAGE_HINT) == 1
        intro_at = out.index("Resolve a document by its ID.")
        assert intro_at < out.index(g.IMAGE_HINT) < out.index("Spec")
        assert "(2026-01-01 · image)" in out
        assert g.IMAGE_HINT not in render(plain)
    assert g.IMAGE_HINT not in g.project_index_markdown(with_img)
    assert ("Knowledge-graph documents for this project. Resolve a document by its ID.\n\n- "
            in g.project_full_markdown(plain, emit_heading=False))
    # the default kind is never labeled; every other kind is
    assert "`D1` (2026-01-02)" in g.project_full_markdown(with_img)


def test_only_non_document_kinds_are_labeled():
    """`document` is the default kind, so its line carries the date alone; a sheet, a pdf or
    a picture keeps its `· <type>` label in both the details and the full views."""
    from agentic import graph as g
    pg = g.ProjectGraph(slug="p", name="P", description="", documents=[
        g.Document("D1", "Spec", "s", "2026-01-02", doc_type="document"),
        g.Document("S1", "Budget", "b", "2026-01-03", doc_type="spreadsheet"),
        g.Document("U1", "Notes", "n", "2026-01-04")])
    for render in (g.project_details_markdown, g.project_full_markdown):
        out = render(pg)
        assert "`D1` (2026-01-02) —" in out and "· document" not in out
        assert "`S1` (2026-01-03 · spreadsheet)" in out
        assert "`U1` (2026-01-04) —" in out


def test_plan_overlay_harness_emits_agents():
    import copy
    from agentic import planner
    from agentic.loader import Agent
    treg, tmp = _temp_registry()
    treg.agents["crm"] = Agent(
        name="crm",
        description="Personal CRM agent",
        targets=["overlay-harness"],
        goal="Manage personal relationships and notes",
        skills=["gws"],
        body="# Instructions\nManage contacts.\n",
        source=Path("registry/agents/crm.md")
    )
    outs = planner.plan_machine(treg, "rig")
    agent_outs = [o for o in outs if o.deploy_path.endswith("agents/crm.md")]
    assert len(agent_outs) == 1
    out = agent_outs[0]
    assert out.target == "overlay-harness"
    assert out.drift_policy == "harvest"
    assert out.deploy_path.endswith("/agents/crm.md")
    expected = (
        "---\n"
        "name: crm\n"
        "description: Personal CRM agent\n"
        "goal: Manage personal relationships and notes\n"
        "skills:\n"
        "- gws\n"
        "---\n\n"
        "# Instructions\n"
        "Manage contacts.\n"
    )
    assert out.content == expected


def test_no_agents_output_byte_identical():
    treg, tmp = _temp_registry()
    treg.agents = {}
    outs = planner.plan_machine(treg, "rig")
    assert not any("/agents/" in o.deploy_path for o in outs)


def test_deselected_agent_then_prune():
    import json as _json
    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    from agentic.loader import Agent
    treg, tmp = _temp_registry()
    treg.agents["crm"] = Agent(
        name="crm",
        description="Personal CRM agent",
        targets=["overlay-harness"],
        goal="Manage personal relationships and notes",
        skills=["gws"],
        body="# Instructions\nManage contacts.\n",
        source=Path("registry/agents/crm.md")
    )
    root = Path(__import__("tempfile").mkdtemp(prefix="ae-prune-agent-"))
    assert cmd_deploy(treg, "rig", dry_run=False, force=False, root=root) == 0
    crm_path = next(o.deploy_path for o in planner.plan_machine(treg, "rig")
                    if o.deploy_path.endswith("agents/crm.md"))
    dest = root / safe_rel(crm_path)
    assert dest.exists()

    # deselect via machine-side exclude: deploy reports an orphan but keeps the file
    treg.machines["rig"]["agents"] = {"exclude": ["crm"]}
    assert cmd_deploy(treg, "rig", dry_run=False, force=False, root=root) == 0
    assert dest.exists(), "without --prune the deployed agent copy must remain"
    files = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8")
                        )["machines"]["rig"]["files"]
    assert crm_path in files, "orphan lock entry must be kept for a later --prune"

    # prune: deleted, lock entry dropped
    assert cmd_deploy(treg, "rig", dry_run=False, force=False, root=root,
                      prune=True) == 0
    assert not dest.exists()
    files = _json.loads((root / ".deploy-lock.json").read_text(encoding="utf-8")
                        )["machines"]["rig"]["files"]
    assert crm_path not in files


def test_overlay_target_with_a_new_name_is_planned():
    import yaml as _y
    treg, tmp = _temp_registry()
    overlay_targets = tmp / "registry" / "local" / "targets"
    overlay_targets.mkdir(parents=True, exist_ok=True)
    custom_spec = {
        "target": "custom-harness",
        "deploy_to_key": "custom_root",
        "context_file": {
            "deploy_to_key": "custom_root",
            "name": "CUSTOM.md",
            "render": "claude_md_body",
        },
        "skills": {
            "deploy_to_key": "custom_skills",
            "subdir": "{name}",
            "frontmatter": "full",
        },
    }
    (overlay_targets / "custom-harness.yaml").write_text(_y.safe_dump(custom_spec), encoding="utf-8")
    rig_file = tmp / "machines" / "rig.yaml"
    rig_cfg = _y.safe_load(rig_file.read_text(encoding="utf-8"))
    rig_cfg["targets"].append("custom-harness")
    rig_cfg["paths"]["custom_root"] = f"{tmp.as_posix()}/custom"
    rig_cfg["paths"]["custom_skills"] = f"{tmp.as_posix()}/custom/skills"
    rig_file.write_text(_y.safe_dump(rig_cfg), encoding="utf-8")

    fresh = loader.load(tmp)
    assert "custom-harness" in fresh.target_names
    planned = planner.plan_machine(fresh, "rig")
    context_out = next((p for p in planned if p.deploy_path.endswith("CUSTOM.md")), None)
    assert context_out is not None
    assert context_out.target == "custom-harness"


def test_overlay_target_same_name_as_core_is_rejected():
    import yaml as _y
    treg, tmp = _temp_registry()
    overlay_targets = tmp / "registry" / "local" / "targets"
    overlay_targets.mkdir(parents=True, exist_ok=True)
    (overlay_targets / "claude-code.yaml").write_text(_y.safe_dump({"target": "claude-code"}), encoding="utf-8")
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError")
    except loader.RegistryError as exc:
        assert "overlay target collisions not allowed: ['claude-code']" in str(exc)


def test_skill_render_full_preserves_unknown_frontmatter_keys():
    import yaml as _y
    from agentic.loader import Skill
    fm = {
        "name": "custom-skill",
        "description": "desc",
        "targets": ["claude-code", "custom-target"],
        "overlay_harness": {"special": "config"},
        "org_domain": "engineering",
        "delivers": "custom-artifact",
    }
    skill = Skill(name="custom-skill", rel="skills/custom-skill/SKILL.md", frontmatter=fm, body="Instructions body\n")
    rendered = render.render_skill(skill, frontmatter="full")
    assert rendered.startswith("---\n")
    raw_fm = rendered.split("---")[1]
    parsed = _y.safe_load(raw_fm)
    assert parsed["overlay_harness"] == {"special": "config"}
    assert parsed["org_domain"] == "engineering"
    assert parsed["delivers"] == "custom-artifact"
    assert "targets" not in parsed
    assert rendered.endswith("Instructions body\n")


# ── TEST-11: Core lane agent deployment and validation ────────────────────────
def test_claude_code_agent_deployment_and_keys():
    """Agent deployed to claude-code folds goal into body, splices claude-code harness
    block into frontmatter, and deploys to claude_code_agents path under sandbox."""
    import tempfile
    import yaml as _y
    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    from agentic import planner
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    agent_file = adir / "coder.md"
    agent_file.write_text(
        "---\n"
        "name: coder\n"
        "description: Code specialist agent\n"
        "targets: [claude-code]\n"
        "goal: Write pristine code\n"
        "skills: [gws]\n"
        "claude-code:\n"
        "  model: sonnet\n"
        "---\n"
        "# Instructions\n"
        "Write clean Python.\n",
        encoding="utf-8"
    )
    # Ensure rig machine has claude_code_agents path and claude-code target
    rig_file = tmp / "machines" / "rig.yaml"
    rig_cfg = _y.safe_load(rig_file.read_text(encoding="utf-8"))
    rig_cfg["targets"] = ["claude-code"]
    rig_cfg["paths"]["projects_root"] = f"{tmp.as_posix()}/projects"
    rig_cfg["paths"]["claude_code_skills"] = f"{tmp.as_posix()}/claude/skills"
    rig_cfg["paths"]["claude_code_agents"] = f"{tmp.as_posix()}/claude/agents"
    rig_file.write_text(_y.safe_dump(rig_cfg), encoding="utf-8")

    fresh = loader.load(tmp)
    assert "coder" in fresh.agents
    planned = planner.plan_machine(fresh, "rig")
    coder_out = next((p for p in planned if p.deploy_path.endswith("claude/agents/coder.md")), None)
    assert coder_out is not None
    assert coder_out.target == "claude-code"

    # Check rendered content: model spliced in, goal folded into body, no top-level goal in frontmatter
    fm_part, body_part = coder_out.content.split("---\n\n", 1)
    fm = _y.safe_load(fm_part.replace("---\n", ""))
    assert fm["name"] == "coder"
    assert fm["description"] == "Code specialist agent"
    assert fm["model"] == "sonnet"
    assert "goal" not in fm
    assert "claude-code" not in fm
    assert fm["skills"] == ["gws"]
    assert "## Goal\n\nWrite pristine code\n\n# Instructions\nWrite clean Python." in body_part

    # Deploy under sandbox
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-agent-"))
    rc = cmd_deploy(fresh, "rig", dry_run=False, force=False, root=root)
    assert rc == 0
    deployed_file = root / safe_rel(coder_out.deploy_path)
    assert deployed_file.is_file()
    assert deployed_file.read_text(encoding="utf-8") == coder_out.content


def test_agent_refuses_unknown_scalar_key_and_warns_on_unknown_block():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    bad_agent = adir / "bad-scalar.md"
    bad_agent.write_text(
        "---\n"
        "name: bad-scalar\n"
        "description: Bad\n"
        "targets: [claude-code]\n"
        "unknown_scalar: val\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError")
    except loader.RegistryError as exc:
        assert "unknown frontmatter key(s)" in str(exc)
        assert "unknown_scalar" in str(exc)

    # An unknown block warns rather than errors
    bad_agent.write_text(
        "---\n"
        "name: bad-scalar\n"
        "description: Bad\n"
        "targets: [claude-code]\n"
        "some_unknown_harness:\n"
        "  custom: true\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    loaded = loader.load(tmp)
    assert "bad-scalar" in loaded.agents
    assert any("unknown block 'some_unknown_harness' ignored" in w for w in loaded.warnings)


def test_agent_warns_on_block_for_harness_not_in_targets():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    agent_file = adir / "agent-block.md"
    agent_file.write_text(
        "---\n"
        "name: agent-block\n"
        "description: Agent with mismatched block\n"
        "targets: [claude-code]\n"
        "overlay-harness:\n"
        "  prompt: special\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    loaded = loader.load(tmp)
    assert "agent-block" in loaded.agents
    assert any("block ignored: 'overlay-harness' not in targets" in w for w in loaded.warnings)


def test_agent_missing_targets_is_error():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    agent_file = adir / "no-targets.md"
    agent_file.write_text(
        "---\n"
        "name: no-targets\n"
        "description: Missing targets\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError")
    except loader.RegistryError as exc:
        assert "no-targets.md: agent has no 'targets'" in str(exc)


def test_agent_listed_skill_not_deploying_to_target_is_error():
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    agent_file = adir / "bad-skill.md"
    sdir = tmp / "registry" / "skills" / "claude-only"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "SKILL.md").write_text(
        "---\n"
        "name: claude-only\n"
        "description: Claude only skill\n"
        "targets: [claude-code]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    agent_file.write_text(
        "---\n"
        "name: bad-skill\n"
        "description: Bad skill targets\n"
        "targets: [claude-code, overlay-harness]\n"
        "skills: [claude-only]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    try:
        loader.load(tmp)
        raise AssertionError("expected RegistryError")
    except loader.RegistryError as exc:
        assert "bad-skill" in str(exc)
        assert "claude-only" in str(exc)
        assert "overlay-harness" in str(exc)


def test_agent_target_supports_skills_false_warns():
    import yaml as _y
    treg, tmp = _temp_registry()
    overlay_targets = tmp / "registry" / "local" / "targets"
    overlay_targets.mkdir(parents=True, exist_ok=True)
    custom_target = {
        "target": "noskills-target",
        "agents": {
            "deploy_to_key": "noskills_agents",
            "supports_skills": False,
        }
    }
    (overlay_targets / "noskills-target.yaml").write_text(_y.safe_dump(custom_target), encoding="utf-8")

    sdir = tmp / "registry" / "skills" / "shared-skill"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "SKILL.md").write_text(
        "---\n"
        "name: shared-skill\n"
        "description: Shared skill\n"
        "targets: [noskills-target]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    agent_file = adir / "warn-agent.md"
    agent_file.write_text(
        "---\n"
        "name: warn-agent\n"
        "description: Agent targeting noskills\n"
        "targets: [noskills-target]\n"
        "skills: [shared-skill]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    loaded = loader.load(tmp)
    assert "warn-agent" in loaded.agents
    assert any("target 'noskills-target' has supports_skills: false" in w for w in loaded.warnings)


def test_agent_with_overlay_harness_target_does_not_reach_claude_code_on_dual_machine():
    import yaml as _y
    from agentic import planner
    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    agent_file = adir / "mitos-only.md"
    agent_file.write_text(
        "---\n"
        "name: mitos-only\n"
        "description: overlay harness only\n"
        "targets: [overlay-harness]\n"
        "skills: [gws]\n"
        "---\n"
        "body\n",
        encoding="utf-8"
    )
    # Configure rig machine with dual coding harnesses (claude-code and antigravity)
    rig_file = tmp / "machines" / "rig.yaml"
    rig_cfg = _y.safe_load(rig_file.read_text(encoding="utf-8"))
    rig_cfg["targets"] = ["claude-code", "antigravity"]
    rig_cfg["paths"]["projects_root"] = f"{tmp.as_posix()}/projects"
    rig_cfg["paths"]["claude_code_skills"] = f"{tmp.as_posix()}/claude/skills"
    rig_cfg["paths"]["claude_code_agents"] = f"{tmp.as_posix()}/claude/agents"
    rig_cfg["paths"]["antigravity_skills"] = f"{tmp.as_posix()}/antigravity/skills"
    rig_cfg["paths"]["antigravity_config"] = f"{tmp.as_posix()}/antigravity/config"
    rig_file.write_text(_y.safe_dump(rig_cfg), encoding="utf-8")

    fresh = loader.load(tmp)
    planned = planner.plan_machine(fresh, "rig")
    # Agent with targets: [overlay-harness] does not reach claude-code or antigravity on this machine
    agent_outs = [p for p in planned if "mitos-only.md" in p.deploy_path]
    assert len(agent_outs) == 0


def test_overlay_agent_target_golden():
    """Milestone 5 contract golden test (TEST-06).

    Renders SOUL.md, skills/<cat>/<name>/SKILL.md, agents/<name>.md and mcp.json
    for the overlay agent target from fixture inputs, and compares them with
    checked-in golden files.
    """
    import yaml as _y
    fixture_dir = Path(__file__).parent / "fixtures" / "overlay-agent"
    target_yaml = (fixture_dir / "overlay-harness.yaml").read_text(encoding="utf-8")
    agent_md = (fixture_dir / "agents" / "sample-agent.md").read_text(encoding="utf-8")

    treg, tmp = _temp_registry()

    # Configure rig machine with deterministic context_root matching golden outputs
    rig_file = tmp / "machines" / "rig.yaml"
    rig_cfg = _y.safe_load(rig_file.read_text(encoding="utf-8"))
    rig_cfg["paths"]["context_root"] = "/opt/overlay-harness"
    rig_file.write_text(_y.safe_dump(rig_cfg), encoding="utf-8")

    # Install sample agent into registry/local/agents/
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "sample-agent.md").write_text(agent_md, encoding="utf-8")

    # the gws definition an owner's overlay holds (alias set): the mcp.json below stays keyed
    # by the server's own name, never its alias
    odir = tmp / "registry" / "local" / "connections"
    odir.mkdir(parents=True, exist_ok=True)
    (odir / "servers.yaml").write_text(
        (fixture_dir / "connections" / "servers.yaml").read_text(encoding="utf-8"),
        encoding="utf-8")

    fresh = loader.load(tmp)
    assert fresh.servers["servers"]["gws"]["alias"] == "gws-mcp-local"
    outs = planner.plan_machine(fresh, "rig")

    golden_dir = fixture_dir / "golden"
    expected_soul = (golden_dir / "SOUL.md").read_text(encoding="utf-8")
    expected_mcp = (golden_dir / "mcp.json").read_text(encoding="utf-8")
    expected_agent = (golden_dir / "agents" / "sample-agent.md").read_text(encoding="utf-8")
    expected_skill = (golden_dir / "skills" / "productivity" / "gws" / "SKILL.md").read_text(encoding="utf-8")

    actual_soul = next(o for o in outs if o.deploy_path == "/opt/overlay-harness/SOUL.md")
    actual_mcp = next(o for o in outs if o.deploy_path == "/opt/overlay-harness/mcp.json")
    actual_agent = next(o for o in outs if o.deploy_path == "/opt/overlay-harness/agents/sample-agent.md")
    actual_skill = next(o for o in outs if o.deploy_path == "/opt/overlay-harness/skills/productivity/gws/SKILL.md")

    assert actual_soul.content.replace("\r\n", "\n") == expected_soul.replace("\r\n", "\n")
    assert actual_mcp.content.replace("\r\n", "\n") == expected_mcp.replace("\r\n", "\n")
    assert actual_agent.content.replace("\r\n", "\n") == expected_agent.replace("\r\n", "\n")
    assert actual_skill.content.replace("\r\n", "\n") == expected_skill.replace("\r\n", "\n")


def test_core_machines_deploy_no_org_or_deliverable_content():
    """TEST-13: for every machines/example-*.yaml, there is no skill with delivers:/org_domain:,
    no templates/org/ output, and no session-protocol.md deployed."""
    for mname, mcfg in reg.machines.items():
        if not mcfg.get("example"):
            continue
        outs = planner.plan_machine(reg, mname)
        for o in outs:
            assert "templates/org" not in o.deploy_path, f"{mname}: deployed templates/org"
            assert not o.deploy_path.endswith("session-protocol.md"), f"{mname}: deployed session-protocol.md"
            if "skills" in o.deploy_path:
                content = o.content or ("\n".join(o.zip_members.values()) if o.zip_members else "")
                assert "delivers:" not in content, f"{mname}: deployed skill with delivers: in {o.deploy_path}"
                assert "org_domain:" not in content, f"{mname}: deployed skill with org_domain: in {o.deploy_path}"



# ── project_roster: target block ─────────────────────────────────────────────
_ROSTER_SPEC = {"target": "roster-demo", "project_roster": {
    "deploy_to_key": "demo_root", "filename": "AGENTS.md", "title": "Projects",
    "drift_policy": "generated"}}


def _roster_rig(projects, root="D:/Projects", targets=("roster-demo",), with_graphs=False):
    """A registry copy whose example-windows deploys an overlay-style target carrying a
    `project_roster:` block over exactly `projects` (slug → (name, local_path or None))."""
    import copy
    from agentic import graph as graphmod
    rig = copy.deepcopy(reg)
    rig.targets["roster-demo"] = dict(_ROSTER_SPEC)
    m = rig.machines["example-windows"]
    m["targets"] = list(targets)
    m["paths"]["demo_root"] = root
    m["paths"]["projects_root"] = root
    rig.projects = {}
    rig.graphs = {}
    for slug, (name, local) in projects.items():
        proj = {"name": name, "slug": slug, "description": f"the {name} project"}
        if local:
            proj["local_path"] = {"example-windows": local}
        rig.projects[slug] = proj
        if with_graphs:
            rig.graphs[slug] = graphmod.ProjectGraph(
                slug=slug, name=name, description="d",
                documents=[_doc(f"{slug}-1", "A Doc", "a doc", "2026-06-27")],
                efforts=[], path=None)
    return rig


def _roster_out(rig):
    return next(o for o in planner.plan_machine(rig, "example-windows")
                if o.target == "roster-demo")


def test_block_destination_uses_key_then_fallback_then_default():
    from copy import deepcopy

    rig = _full_windows_rig()
    rig.targets["roster-demo"] = deepcopy(_ROSTER_SPEC)
    blocks = [spec[name] for spec in rig.targets.values() for name in
              ("skills", "agents", "mcp_config", "mcp", "permissions", "project_roster")
              if name in spec]
    blocks += list(rig.targets["context-tree"]["trees"].values())
    blocks.append({"deploy_to_key": "context_root"})
    for original in blocks:
        block = {**original, "fallback_key": "projects_root", "default": "~/demo"}
        key = block.get("deploy_to_key") or block["root_key"]
        assert planner._block_root(block, {key: "D:/Primary", "projects_root": "D:/Projects"}) == "D:/Primary"
        if key != "projects_root":
            assert planner._block_root(block, {"projects_root": "D:/Projects"}) == "D:/Projects"
        assert planner._block_root(block, {}) == "~/demo"


def test_config_files_block_formats():
    import json
    import tomllib
    from copy import deepcopy

    import yaml

    parsers = {"toml": tomllib.loads, "json": json.loads, "yaml": yaml.safe_load}
    rig = _roster_rig({"demo": ("Demo", "demo")})
    spec = deepcopy(rig.targets["roster-demo"])
    spec["config_files"] = [{"filename": f"{merge}.{fmt}", "format": fmt, "merge": merge,
                              "default": "~/.demo", "values": {
                                  "paths": {"root": "{{project_roster}}"},
                                  "extra": ["{{projects_root}}", "data"]}}
                             for fmt in parsers for merge in (False, True)]
    rig.targets["roster-demo"] = spec
    outputs = [out for out in planner.plan_machine(rig, "example-windows")
               if out.deploy_path.startswith("~/.demo/")]
    assert len(outputs) == 6
    for out in outputs:
        mode, fmt = out.deploy_path.rsplit("/", 1)[1].split(".")
        merge = mode == "True"
        assert out.kind == (f"{fmt}_merge" if merge else fmt)
        assert out.drift_policy == ("protect" if merge else "generated")
        assert out.lane == "content" and not out.sources
        assert out.owned_keys == (["paths.root", "extra"] if merge else [])
        assert parsers[fmt](out.content) == {"paths": {"root": "D:/Projects"},
                                            "extra": ["D:/Projects", "data"]}
    spec["config_files"][0]["values"]["paths"]["root"] = "{{missing}}"
    with conftest_raises(loader.RegistryError, match="config file False.toml: paths.root has unresolved token {{missing}}"):
        planner.plan_machine(rig, "example-windows")
    spec["config_files"][0]["values"]["paths"]["root"] = "{{project_roster}}"
    spec["config_files"][-1]["filename"] = spec["config_files"][1]["filename"]
    with conftest_raises(loader.RegistryError, match="config path collision"):
        planner.plan_machine(rig, "example-windows")


def _project_agents_sharing_rig():
    from copy import deepcopy

    rig = deepcopy(reg)
    spec = rig.targets["claude-code"]
    rig.targets["other-coder"] = {"target": "other-coder", "role": "coding",
                                  "project_agents": deepcopy(spec["project_agents"])}
    rig.machines["example-windows"]["targets"] = ["other-coder", "claude-code"]
    return rig


def test_identical_project_files_from_two_targets_are_planned_once():
    rig = _project_agents_sharing_rig()
    outputs = planner.plan_machine(rig, "example-windows")
    project_pages = [out for out in outputs if out.deploy_path.endswith("/AGENTS.md")]
    assert project_pages
    assert len(project_pages) == len({out.deploy_path for out in project_pages})
    assert all(out.target == "claude-code" and out.shared_targets == ("other-coder",)
               for out in project_pages)


def test_differing_project_files_from_two_targets_are_refused():
    rig = _project_agents_sharing_rig()
    rig.targets["other-coder"]["project_agents"]["sources"] = []
    with conftest_raises(loader.RegistryError, match="'claude-code' and 'other-coder'"):
        planner.plan_machine(rig, "example-windows")


def test_codex_only_machine_writes_project_agents_md():
    from agentic.loader import Skill

    rig, root = _mcp_rig({}, "none", targets=("codex",))
    rig.projects["mitos"].setdefault("local_path", {})["pm"] = root.as_posix()
    rig.projects["example-project"]["skills"] = ["project-notes"]
    rig.skills["project-notes"] = Skill(
        name="project-notes", rel="skills/project-notes/SKILL.md", body="Project notes",
        frontmatter={"name": "project-notes", "scope": "project", "targets": ["codex"]})
    paths = [out.deploy_path for out in planner.plan_machine(rig, "pm")]
    checkout = (root / "home/Projects/example-project").as_posix()
    assert paths.count(f"{checkout}/AGENTS.md") == 1
    assert f"{checkout}/.agents/skills/project-notes/SKILL.md" in paths
    assert f"{root.as_posix()}/AGENTS.md" not in paths
    assert not any(path.endswith("/CLAUDE.md") for path in paths)


def test_overlay_target_with_project_surface_gets_project_agents_and_skills():
    from copy import deepcopy

    from agentic.loader import Skill

    rig, root = _mcp_rig({}, "none", targets=("codex",))
    spec = deepcopy(rig.targets["codex"])
    spec["target"] = spec["skills"]["include_target"] = "other-coder"
    rig.targets["other-coder"] = spec
    rig.machines["pm"]["targets"] = ["other-coder"]
    rig.projects["example-project"]["skills"] = ["project-notes"]
    rig.skills["project-notes"] = Skill(
        name="project-notes", rel="skills/project-notes/SKILL.md", body="Project notes",
        frontmatter={"name": "project-notes", "scope": "project", "targets": ["other-coder"]})
    paths = [out.deploy_path for out in planner.plan_machine(rig, "pm")]
    checkout = (root / "home/Projects/example-project").as_posix()
    assert paths.count(f"{checkout}/AGENTS.md") == 1
    assert f"{checkout}/.agents/skills/project-notes/SKILL.md" in paths
    assert not any(path.endswith("/mitos/AGENTS.md") for path in paths)


def test_project_agents_md_is_planned_once_and_shared():
    rig, _ = _mcp_rig({}, "none", targets=("codex", "claude-code"))
    outputs = [out for out in planner.plan_machine(rig, "pm") if out.deploy_path.endswith("/AGENTS.md")]
    assert outputs
    assert len(outputs) == len({out.deploy_path for out in outputs})
    assert all(out.target == "claude-code" and out.shared_targets == ("codex",) for out in outputs)


def test_bound_project_skill_follows_curation_and_connection_gates_on_every_target():
    from copy import deepcopy

    from agentic.loader import Skill

    rig = deepcopy(reg)
    names = ["claude-code", "antigravity", "codex"]
    machine = rig.machines["example-windows"]
    machine["targets"] = names
    rig.projects["example-project"]["skills"] = ["gated-test-skill"]
    rig.skills["gated-test-skill"] = Skill(
        name="gated-test-skill", rel="skills/gated-test-skill/SKILL.md", body="Skill body",
        frontmatter={"name": "gated-test-skill", "scope": "project", "targets": names})
    plan = lambda: planner.plan_machine(rig, "example-windows")
    assert any("gated-test-skill" in out.deploy_path for out in plan())
    machine["skills"] = {name: {"exclude": ["gated-test-skill"]} for name in names}
    assert all("gated-test-skill" not in out.deploy_path for out in plan())
    machine.pop("skills")
    rig.skills["gated-test-skill"].frontmatter["requires_server"] = "gws"
    machine.pop("document_store", None)
    assert all("gated-test-skill" not in out.deploy_path for out in plan())


def test_renamed_copy_of_a_shipped_target_plans_the_same_files():
    from copy import deepcopy

    rig = deepcopy(reg)
    machine = rig.machines["example-windows"]
    machine["targets"] = ["claude-code"]
    machine.pop("skills", None)
    before = planner.plan_machine(rig, "example-windows")
    spec = deepcopy(rig.targets["claude-code"])
    spec["target"] = "renamed-tool"
    rig.targets["renamed-tool"] = spec
    machine["targets"] = ["renamed-tool"]
    assert {(out.deploy_path, out.content) for out in before} == {
        (out.deploy_path, out.content) for out in planner.plan_machine(rig, "example-windows")}


def test_planning_ignores_target_and_registry_order():
    from copy import deepcopy

    from agentic.commands import _payload

    rig = deepcopy(_full_windows_rig())
    rig.targets["roster-demo"] = deepcopy(_ROSTER_SPEC)
    rig.machines["example-windows"]["targets"] = [
        "claude-code", "codex", "antigravity", "context-tree", "claude-app", "roster-demo"]
    rig.machines["example-windows"]["paths"]["demo_root"] = "D:/Roster"
    before = planner.plan_machine(rig, "example-windows")
    rig.machines["example-windows"]["targets"].reverse()
    rig.targets = dict(reversed(rig.targets.items()))
    rig.projects = dict(reversed(rig.projects.items()))
    assert {(out.deploy_path, _payload(out)) for out in before} == {
        (out.deploy_path, _payload(out)) for out in planner.plan_machine(rig, "example-windows")}


def test_project_roster_target_renders_relative_and_absolute_paths():
    """FR-5: the block names each project's real folder — relative to the root when under
    it (a folder with a space intact), absolute when outside — and omits a project with
    no folder on this machine."""
    rig = _roster_rig({
        "mitos": ("Mitos", "Mitos"),
        "personal-brand": ("Personal Brand", "Personal Brand"),
        "elsewhere": ("Elsewhere", "E:/Other/Elsewhere"),
        "nowhere": ("Nowhere", None),
    })
    out = _roster_out(rig)
    assert out.deploy_path == "D:/Projects/AGENTS.md"
    assert out.drift_policy == "generated"
    assert out.content.startswith("# Projects\n\n## Project Roster\n")
    assert "- `Mitos/` (mitos) — the Mitos project" in out.content
    assert "- `Personal Brand/` (personal-brand) — the Personal Brand project" in out.content
    assert "- `E:/Other/Elsewhere/` (elsewhere) — the Elsewhere project" in out.content
    assert "nowhere" not in out.content
    assert "Projects/Mitos" not in out.content
    # the file is a node file, so it must satisfy the header taxonomy
    assert planner.lint_node_markdown(out) == []


def test_project_roster_root_match_ignores_drive_letter_case():
    """A drive path has no case: `d:/projects/Mitos` is under root `D:/Projects`."""
    rig = _roster_rig({"mitos": ("Mitos", "d:/projects/Mitos")}, root="D:/Projects")
    assert "- `Mitos/` (mitos)" in _roster_out(rig).content


def test_project_roster_block_malformed_is_refused():
    """Each bad key is refused at load, with the key named."""
    import copy
    cases = [
        ({"project_roster": "nope"}, "project_roster must be a mapping"),
        ({"project_roster": {"filename": "AGENTS.md"}}, "project_roster.deploy_to_key"),
        ({"project_roster": {"deploy_to_key": "k", "filename": 3}}, "project_roster.filename"),
        ({"project_roster": {"deploy_to_key": "k", "title": []}}, "project_roster.title"),
        ({"project_roster": {"deploy_to_key": "k", "drift_policy": "wild"}},
         "project_roster.drift_policy"),
    ]
    for spec, needle in cases:
        rig = copy.deepcopy(reg)
        rig.targets["roster-demo"] = {"target": "roster-demo", **spec}
        with conftest_raises(loader.RegistryError, match=needle):
            loader._validate(rig)
    # a machine deploying the target must define the path key the roster lands in
    rig = copy.deepcopy(reg)
    rig.targets["roster-demo"] = dict(_ROSTER_SPEC)
    rig.machines["example-windows"]["targets"] = ["roster-demo"]
    rig.machines["example-windows"]["paths"].pop("demo_root", None)
    with conftest_raises(loader.RegistryError, match="paths.demo_root"):
        loader._validate(rig)


def test_context_tree_roster_names_folders_beside_the_root_file():
    """The context-tree's own roster names each project folder beside its root file:
    `paths` is opt-in and the default output is `<name>/`."""
    projects = [
        {"name": "Alpha", "slug": "alpha", "description": "first"},
        {"name": "Beta Two", "slug": "beta", "aliases": ["b2", "bt"]},
    ]
    assert render.project_roster_block(projects) == (
        "## Project Roster\n\n"
        "- `Alpha/` (alpha) — first\n"
        "- `Beta Two/` (beta) [aliases: b2, bt]\n")
    assert render.project_roster_block([]) == ""


def test_project_roster_matches_claude_code_project_folders():
    """The roster lists exactly the folders the claude-code target deploys a project
    AGENTS.md into: same filter, so a roster folder always holds Mitos's AGENTS.md."""
    rig = _roster_rig({
        "mitos": ("Mitos", "Mitos"),
        "personal-brand": ("Personal Brand", "Personal Brand"),
        "elsewhere": ("Elsewhere", "E:/Other/Elsewhere"),
        "nowhere": ("Nowhere", None),
    }, targets=("claude-code", "roster-demo"), with_graphs=True)
    outs = planner.plan_machine(rig, "example-windows")
    deployed = {o.deploy_path.rsplit("/", 1)[0] for o in outs
                if o.target == "claude-code" and o.deploy_path.endswith("/AGENTS.md")
                and o.deploy_path.count("/") >= 2 and "/.claude/" not in o.deploy_path
                and "skills" not in o.deploy_path}
    roster = next(o for o in outs if o.target == "roster-demo")
    import re as _re
    listed = {("D:/Projects/" + f).rstrip("/") if not _re.match(r"^[A-Za-z]:/", f) else f.rstrip("/")
              for f in _re.findall(r"^- `([^`]+)/` \(", roster.content, _re.M)}
    assert deployed and listed == deployed, (listed, deployed)


def test_compile_and_deploy_plan_with_console_prefs_emit_none_of_them():
    """CON-4 (T-5): with a `console:` block in the overlay user.yaml, every machine's compile and dry-run
    deploy plan succeeds and no output contains the block, its keys or its colours."""
    _treg, tmp = _temp_registry()
    local = tmp / "registry" / "local"
    local.mkdir(parents=True, exist_ok=True)
    (local / "user.yaml").write_text(
        "given_name: Sam" + chr(10) + "console:" + chr(10) + "  theme: dark" + chr(10) + "  appearance:" + chr(10)
        + "    dark: {border: '#a1b2c3', border_strength: 37, primary: '#d4e5f6'}" + chr(10)
        + "  skill_filters: ['zz-filter-zz']" + chr(10), encoding="utf-8")
    rig = loader.load(tmp)
    assert rig.console["theme"] == "dark" and not rig.warnings
    planned = 0
    for name in sorted(rig.machines):
        for out in planner.plan_machine(rig, name):
            content = out.content if isinstance(out.content, str) else bytes(out.content or b"").decode("utf-8", "ignore")
            for needle in ("console:", "border_strength", "a1b2c3", "d4e5f6", "zz-filter-zz"):
                assert needle not in content, f"{needle!r} reached {out.deploy_path}"
            planned += 1
    assert planned > 0


def test_deploy_wires_url_and_command_servers_into_three_harnesses():
    """FR-6, FR-7, FR-8, FR-11, FR-22 (T-3): a sandboxed deploy with two user-defined servers —
    one reached by URL (an `alias`, no headers: an OAuth server) and one started by a command —
    wires both into Claude Code, Claude Desktop and Antigravity under their entry names."""
    import json
    import tempfile

    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    servers = {
        "svc-url": {"description": "URL server", "url": "http://localhost:9100/mcp",
                    "alias": "url-entry", "tools": {"a": ["ping", "echo"]}},
        "svc-cmd": {"description": "Command server", "command": "my-server",
                    "args": ["--flag", "x"], "tools": {"a": ["run"]}},
    }
    r, tmp = _mcp_rig(servers, ["svc-url", "svc-cmd"])
    home = (tmp / "home").as_posix()
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    assert cmd_deploy(r, "pm", dry_run=False, force=False, root=root) == 0

    def read(path):
        return json.loads((root / safe_rel(path)).read_text(encoding="utf-8"))["mcpServers"]

    code = read(f"{home}/.claude.json")
    assert code["url-entry"] == {"type": "http", "url": "http://localhost:9100/mcp"}
    assert code["svc-cmd"] == {"type": "stdio", "command": "my-server", "args": ["--flag", "x"]}
    desktop = read(f"{home}/Claude/claude_desktop_config.json")
    assert desktop["url-entry"]["command"] in ("cmd", "npx")
    assert "http://localhost:9100/mcp" in desktop["url-entry"]["args"]
    assert desktop["svc-cmd"] == {"command": "my-server", "args": ["--flag", "x"]}
    anti = read(f"{home}/.gemini/config/mcp_config.json")
    assert anti["url-entry"] == {"url": "http://localhost:9100/mcp",
                                 "serverUrl": "http://localhost:9100/mcp"}
    assert anti["svc-cmd"] == {"command": "my-server", "args": ["--flag", "x"]}
    grants = json.loads((root / safe_rel(f"{home}/.gemini/config/config.json"))
                        .read_text(encoding="utf-8"))["userSettings"]["globalPermissionGrants"]["allow"]
    assert grants == ["mcp(url-entry/ping)", "mcp(url-entry/echo)", "mcp(svc-cmd/run)"]
    # an OAuth server carries no secret in any harness: nothing but the address
    for cfg in (code, anti):
        assert "headers" not in cfg["url-entry"] and "env" not in cfg["url-entry"]


def test_claude_code_mcp_wired_once_per_machine():
    """FR-23 (T-11): a machine with two project checkouts writes the server once, into Claude
    Code's machine-wide config, and no MCP file into either checkout."""
    import json
    import tempfile

    from agentic.commands import cmd_deploy
    servers = {"svc": {"description": "S", "url": "http://localhost:9100/mcp"}}
    r, tmp = _mcp_rig(servers, "svc", targets=("claude-code",),
                      checkouts=("example-project", "mitos"))
    outs = planner.plan_machine(r, "pm")
    mcp = [o for o in outs if o.target == "claude-code" and o.lane == "connections"]
    assert len(mcp) == 1 and mcp[0].kind == "json_merge", [o.deploy_path for o in mcp]
    assert mcp[0].deploy_path.endswith("/.claude.json")
    claude_md = [o.deploy_path for o in outs if o.deploy_path.endswith("/CLAUDE.md")]
    assert len(claude_md) == 2, f"two checkouts expected: {claude_md}"

    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    assert cmd_deploy(r, "pm", dry_run=False, force=False, root=root) == 0
    written = list(root.rglob(".claude.json"))
    assert len(written) == 1
    assert list(json.loads(written[0].read_text(encoding="utf-8"))["mcpServers"]) == ["svc"]
    assert not list(root.rglob(".mcp.json")), "no checkout gains an MCP file of its own"
    assert len(list(root.rglob("CLAUDE.md"))) == 2


def test_agent_mcp_json_keeps_server_name_keys():
    """CON-3 (T-7): a harness target's mcp.json stays keyed by the server's own name — never its
    `alias` — with the same bytes as before; a command server renders `command`/`args` and no
    `headers` or `env`, even when its definition has them."""
    import json

    import yaml as _y
    treg, tmp = _temp_registry()
    odir = tmp / "registry" / "local" / "connections"
    odir.mkdir(parents=True, exist_ok=True)
    fixture = Path(__file__).parent / "fixtures" / "overlay-agent" / "connections" / "servers.yaml"
    defs = _y.safe_load(fixture.read_text(encoding="utf-8"))
    defs["servers"]["svc-cmd"] = {
        "description": "C", "command": "my-server", "args": ["--flag"],
        "headers": {"X-Test": "${SECRET}"}, "env": {"KEY": "${SECRET}"}, "tools": {"a": ["run"]}}
    (odir / "servers.yaml").write_text(_y.safe_dump(defs), encoding="utf-8")
    rig_file = tmp / "machines" / "rig.yaml"
    rig_cfg = _y.safe_load(rig_file.read_text(encoding="utf-8"))
    rig_cfg["document_store"] = ["gws", "svc-cmd"]
    rig_file.write_text(_y.safe_dump(rig_cfg), encoding="utf-8")
    fresh = loader.load(tmp)
    mcp = next(o for o in planner.plan_machine(fresh, "rig") if o.deploy_path.endswith("/mcp.json"))
    cfg = json.loads(mcp.content)["mcpServers"]
    assert list(cfg) == ["gws", "svc-cmd"], "keyed by server key, not by alias"
    assert cfg["gws"]["url"] == "http://localhost:8000/mcp" and "gws-mcp-local" not in mcp.content
    assert cfg["svc-cmd"] == {"command": "my-server", "args": ["--flag"], "transport": "stdio",
                              "tools": ["run"]}
    assert "headers" not in mcp.content and "env" not in mcp.content and "SECRET" not in mcp.content


def test_desktop_bridge_header_form_on_windows_and_posix():
    """FR-19: Claude Desktop reaches a URL server's header through the bridge's `--header`
    argument naming an environment variable, with the value in the entry's `env` — never in
    `args`, whose `Bearer <token>` would be split at its space under `cmd /c`."""
    from agentic.render import MCP_REMOTE_SPEC, claude_desktop_mcp_config
    server = {"url": "https://remote.example/mcp", "transport": "streamable-http",
              "headers": {"Authorization": "Bearer abc 123", "X-Api-Key": "k-1"}}
    want_env = {"MCP_HEADER_AUTHORIZATION": "Bearer abc 123", "MCP_HEADER_X_API_KEY": "k-1"}
    win = claude_desktop_mcp_config(_wired(server, "e"), os_name="windows")["mcpServers"]["e"]
    nix = claude_desktop_mcp_config(_wired(server, "e"), os_name="linux")["mcpServers"]["e"]
    assert win["command"] == "cmd" and win["args"][:4] == ["/c", "npx", "-y", MCP_REMOTE_SPEC]
    assert nix["command"] == "npx" and nix["args"][:3] == ["-y", MCP_REMOTE_SPEC, "https://remote.example/mcp"]
    for entry in (win, nix):
        args = entry["args"]
        assert args.count("--header") == 2
        assert "Authorization:${MCP_HEADER_AUTHORIZATION}" in args
        assert "X-Api-Key:${MCP_HEADER_X_API_KEY}" in args
        assert not any("Bearer" in a or "abc" in a or "k-1" in a for a in args), args
        assert entry["env"] == want_env
    assert win["args"][2:] == nix["args"], "the same bridge arguments on both systems"
    # no header, no env: an OAuth server stays a bare bridge
    assert "env" not in claude_desktop_mcp_config(
        _wired({"url": "https://x/mcp"}, "e"), os_name="linux")["mcpServers"]["e"]


def _vendor_hits(text: str) -> list[str]:
    """Whole-word `google` or `gws` in any case, or a capitalised whole-word `Drive`."""
    import re
    return sorted({m.group(0) for m in re.finditer(r"\b(?:google|gws)\b|\bDrive\b", text, re.I)
                   if m.group(0).lower() in ("google", "gws") or m.group(0) == "Drive"})


def _core_copy_without_overlay():
    """A temp copy of the shipped core (no overlay, no test double): what a fresh clone is."""
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="ae-fresh-"))
    for d in ("registry", "connections", "targets", "machines"):
        ignore = shutil.ignore_patterns("local") if d == "registry" else None
        shutil.copytree(REPO_ROOT / d, tmp / d, ignore=ignore)
    return tmp


def test_fresh_clone_with_user_server_mentions_no_google(monkeypatch):
    """FR-12, FR-13 (T-5): on a fresh clone `init` offers no named server — None alone, naming the
    connection guide — and with one user-defined server as the machine's only connection, the
    machine profile `init` writes, every file a sandbox deploy writes, the console's state and the
    console's labels and links name no whole-word `google` or `gws` and no capitalised `Drive`."""
    import contextlib
    import importlib
    import io
    import json
    import tempfile

    from agentic import init as initmod
    from agentic import review
    from agentic.commands import _local_os, cmd_deploy
    tmp = _core_copy_without_overlay()
    sys.path.insert(0, str(REPO_ROOT / "build"))
    mitos = importlib.import_module("mitos")
    monkeypatch.setattr(mitos, "REPO_ROOT", tmp)
    monkeypatch.setattr(mitos, "_ask", lambda prompt="": "")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert mitos._ask_document_store(initmod) is None
    asked = out.getvalue()
    assert "[0] None" in asked and "[1]" not in asked, asked
    assert "docs/connectors/custom-servers.md" in asked

    # one user-defined server, the machine's only connection
    conn = tmp / "registry" / "local" / "connections"
    conn.mkdir(parents=True, exist_ok=True)
    (conn / "servers.yaml").write_text(
        "servers:\n  my-server:\n    description: My server — the documents I keep.\n"
        "    url: http://localhost:9500/mcp\n    tools:\n      docs: [read_doc]\n", encoding="utf-8")
    initmod.scaffold_machine(tmp, name="box", os_name=_local_os(),
                             targets=["claude-code", "antigravity", "claude-app"],
                             document_store="my-server")
    profile_file = tmp / "registry" / "local" / "machines" / "box.yaml"
    profile = profile_file.read_text(encoding="utf-8")
    home = (tmp / "home").as_posix()
    profile_file.write_text(profile + f'  claude_desktop_config: "{home}/Claude/claude_desktop_config.json"\n'
                            f'  claude_code_config: "{home}/.claude.json"\n', encoding="utf-8")
    r = loader.load(tmp)
    texts = {"init machine profile": profile}
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    with contextlib.redirect_stdout(io.StringIO()):
        assert cmd_deploy(r, "box", dry_run=False, force=False, root=root) == 0
    for f in root.rglob("*"):
        if f.is_file() and f.name != ".deploy-lock.json":
            texts[f"deployed {f.relative_to(root).as_posix()}"] = f.read_bytes().decode("utf-8", "ignore")
    texts["console state"] = json.dumps(review.state(r), ensure_ascii=False)
    ui = REPO_ROOT / "build" / "review_ui"
    texts["console labels and links"] = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(ui.rglob("*"))
        if p.suffix in (".js", ".html") and ".min." not in p.name and p.name != "marked.min.js")
    assert any(k.startswith("deployed ") for k in texts) and len(texts) > 5
    leaks = {k: _vendor_hits(v) for k, v in texts.items() if _vendor_hits(v)}
    assert not leaks, f"a store-neutral setup must name no vendor: {leaks}"


def test_example_skill_walkthrough_wires_copied_example_server():
    """FR-15, FR-18 (T-10): following the example skill — copy the shipped example entry into the
    overlay, fill in the address, name it in a machine's `document_store:` — wires the server into
    all three harnesses; every setting the example file teaches is present with a comment; and
    neither the example skill nor the example server appears in any shipped example machine's plan."""
    import json
    import re
    import tempfile

    import yaml as _y
    from agentic.commands import cmd_deploy
    from agentic.io import safe_rel
    text = (REPO_ROOT / "connections" / "servers.example.yaml").read_text(encoding="utf-8")
    entry = _y.safe_load(text)["servers"]["example-server"]
    for setting in ("transport", "url", "urls", "hosted_on", "returns_container",
                    "exclude_folders", "tools", "description"):
        assert setting in entry, f"the example entry must carry `{setting}`"
    lines = text.splitlines()
    for setting in ("command", "args", "env", "alias", "headers", "env_local", "env_template",
                    "graph_enum", "repo", "urls", "tools", "url"):
        idx = [i for i, l in enumerate(lines) if re.match(rf"\s*#?\s*{setting}:", l)]
        assert idx, f"the example file never shows `{setting}`"
        i = idx[0]
        assert "#" in lines[i].split(f"{setting}:", 1)[1] or lines[i - 1].lstrip().startswith("#"), (
            f"`{setting}` is shown without a comment on what it controls")
    assert "${EXAMPLE_API_TOKEN}" in text and "OAuth" in text      # the secret form and the OAuth note

    copied = dict(entry, url="http://localhost:9400/mcp")           # "fill url" as the skill says
    r, tmp = _mcp_rig({"my-server": copied}, "my-server")           # compiles first time
    home = (tmp / "home").as_posix()
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    from contextlib import redirect_stdout
    import io
    with redirect_stdout(io.StringIO()):
        assert cmd_deploy(r, "pm", dry_run=False, force=False, root=root) == 0
    for path in (f"{home}/.claude.json", f"{home}/Claude/claude_desktop_config.json",
                 f"{home}/.gemini/config/mcp_config.json"):
        servers = json.loads((root / safe_rel(path)).read_text(encoding="utf-8"))["mcpServers"]
        assert "my-server" in servers, f"{path} does not list the copied server"
    # the shipped entry as it stands also loads (nothing in it is refused)
    _mcp_rig({"example-server": entry}, "example-server")

    core = loader.load(REPO_ROOT, ignore_local=True)
    skill = core.skills["example-mcp-connection"]
    assert skill.scope == "project" and not any(p.get("skills") for p in core.projects.values()
                                                if "example-mcp-connection" in (p.get("skills") or []))
    for name in sorted(core.machines):
        for o in planner.plan_machine(core, name):
            blob = o.deploy_path + "\n" + (o.content if isinstance(o.content, str) else "")
            assert "example-mcp-connection" not in blob and "example-server" not in blob, (name, o.deploy_path)


def test_assistant_harness_context_carries_the_personal_persona():
    """Role split: a target that declares `role: assistant` receives the personal persona, the
    operating rules, security, communication style and the session protocol in its context
    file (SOUL.md) — through the identity partials' ROLE audiences, not by naming the target.
    The fixture's planted audiences are replaced with the shipped core's, so only the role
    can make them visible."""
    treg, tmp = _temp_registry()
    for rel in ("identity/who-i-am.md", "identity/operating-rules.md", "identity/security.md",
                "identity/comms-style.md"):
        treg.partials[rel].audience = list(reg.partials[rel].audience)
    assert "assistant" in treg.partials["identity/who-i-am.md"].audience
    assert "overlay-harness" not in treg.partials["identity/who-i-am.md"].audience
    root = treg.machines["rig"]["paths"]["context_root"].rstrip("/")
    soul = next(o for o in planner.plan_machine(treg, "rig") if o.deploy_path == f"{root}/SOUL.md")
    for needle in ("personal assistant", "The *project root* is", "Security & Privacy Philosophy",
                   "Communication style", "Session Protocol"):
        assert needle in soul.content, f"SOUL.md lacks {needle!r}"
    assert "coding agent" not in soul.content, "the coding persona must not reach an assistant harness"


def _builder_projects_rig(base, machine: str, folder_a: str, folder_b: str):
    """A registry copy with two builder projects on `machine`: `alpha` with a knowledge graph
    and `beta` without. Returns (rig, [alpha folder, beta folder])."""
    import copy
    from agentic import graph as graphmod
    from agentic.loader import Partial
    rig = copy.deepcopy(base)
    for slug, name, folder in (("alpha", "Alpha", folder_a), ("beta", "Beta", folder_b)):
        rig.projects[slug] = {"name": name, "slug": slug, "_is_local": True,
                              "local_path": {machine: folder},
                              "context": {"builder": f"registry/context/projects/{slug}.md"}}
        rig.partials[f"context/projects/{slug}.md"] = Partial(
            rel=f"context/projects/{slug}.md", audience=["context-tree"],
            body=f"# {name}\n\n{name} prose")
    rig.graphs["alpha"] = graphmod.upsert_document(
        graphmod.ProjectGraph(slug="alpha", name="Alpha", description="d", efforts=[], path=None),
        _doc("ALPHA_DOC", "Alpha Spec", "spec", "2026-06-14"))
    folders = [planner._local(rig, machine, rig.projects[s]).rstrip("/") for s in ("alpha", "beta")]
    return rig, folders


def test_project_folder_files_carry_no_personal_facts():
    """Personal facts never reach the checkout of a project that listed no personal Identity file,
    whatever shape of machine deploys it:
    a claude-code-only workstation, claude-code plus the context tree, and a tree-only box
    with a checkout outside its tree. Every output under a project's folder — with a graph
    and without — carries no personal-assistant persona, no owner email or location and no
    operating-rules text."""
    from agentic.init import MACHINE_USE_CASES
    user = reg.user or {}
    shapes: list[tuple[str, object, str, list[str]]] = []
    for use_case in ("workstation", "coding"):
        base = _full_windows_rig()
        base.machines["example-windows"]["targets"] = list(MACHINE_USE_CASES[use_case])
        base.machines["example-windows"].pop("document_store", None)
        rig, folders = _builder_projects_rig(base, "example-windows", "alpha", "beta")
        shapes.append((use_case, rig, "example-windows", folders))
    rig, folders = _builder_projects_rig(_full_windows_rig(), "example-windows", "alpha", "beta")
    shapes.append(("claude-code+context-tree", rig, "example-windows", folders))
    rig, folders = _builder_projects_rig(reg, "example-linux", "~/code/alpha", "~/code/beta")
    shapes.append(("tree-only", rig, "example-linux", folders))

    for label, rig, machine, folders in shapes:
        checked = 0
        for out in planner.plan_machine(rig, machine):
            path = out.deploy_path.replace("\\", "/")
            if not any(path.startswith(f + "/") for f in folders):
                continue
            checked += 1
            assert "personal assistant" not in out.content, f"{label}: {path} casts the assistant persona"
            assert "The *project root* is" not in out.content, f"{label}: {path} carries operating rules"
            for field in ("email", "location"):
                value = (user.get(field) or "").strip()
                if value:
                    assert value not in out.content, f"{label}: {path} leaks the owner's {field}"
        assert checked >= 2, f"{label}: planned only {checked} file(s) under the project folders"


def test_claude_code_deploy_writes_agents_and_pointer_in_every_project_folder():
    """FR-21 / T-11 / CON-5: deploying a Claude Code machine writes an AGENTS.md and a CLAUDE.md
    whose only line points to it into every project folder, including a project with no
    knowledge graph and one with no context file at all."""
    from agentic.io import safe_rel
    treg, tmp = _temp_registry()
    for slug, name in (("acme", "Acme"), ("bare", "Bare")):
        treg.projects[slug] = {"name": name, "slug": slug, "_is_local": True,
                               "local_path": {"example-workstation": slug}}
    treg.projects["acme"]["context"] = {"builder": "registry/context/projects/example-project.md"}
    root = _sandbox_deploy_of(treg, "example-workstation")
    for slug in ("acme", "bare"):
        agents = root / safe_rel(f"C:/Projects/{slug}/AGENTS.md")
        claude = root / safe_rel(f"C:/Projects/{slug}/CLAUDE.md")
        assert agents.is_file(), f"{slug}: no AGENTS.md"
        assert claude.is_file(), f"{slug}: no CLAUDE.md"
        assert claude.read_text(encoding="utf-8").strip().splitlines() == ["@AGENTS.md"]
        text = agents.read_text(encoding="utf-8")
        assert text.count("\n# ") + text.startswith("# ") == 1, f"{slug}: not exactly one H1"
    assert "Example Project" in (root / safe_rel("C:/Projects/acme/AGENTS.md")).read_text(encoding="utf-8")


def _sandbox_deploy_of(rig, machine: str) -> Path:
    """Deploy `machine` of the registry `rig` into a fresh temp root; return the root."""
    import tempfile

    from agentic.commands import cmd_deploy
    root = Path(tempfile.mkdtemp(prefix="ae-sandbox-"))
    assert cmd_deploy(rig, machine, dry_run=False, force=False, root=root) == 0
    return root


def test_claude_code_skips_agents_md_in_the_registry_root():
    """FR-21: the Mitos checkout holds its own tracked AGENTS.md, compiled from mitos-repo.md, so
    a project whose folder is the registry root gets the pointer CLAUDE.md and no AGENTS.md."""
    import copy
    rig = copy.deepcopy(reg)
    rig.machines["example-workstation"]["targets"] = ["claude-code"]
    rig.projects["mitos"]["local_path"]["example-workstation"] = str(reg.root).replace("\\", "/")
    folder = str(reg.root).replace("\\", "/").rstrip("/")
    outs = planner.plan_machine(rig, "example-workstation")
    by_path = {o.deploy_path.replace("\\", "/"): o for o in outs}
    assert by_path[f"{folder}/CLAUDE.md"].content.strip() == "@AGENTS.md"
    assert f"{folder}/AGENTS.md" not in by_path


def test_context_tree_skips_agents_md_in_the_registry_root():
    """The context tree's per-project AGENTS.md never lands in the Mitos checkout either, with
    or without a knowledge graph: a machine that also hosts the tree gives the checkout the
    pointer CLAUDE.md alone, and a tree-only machine plans nothing there."""
    from agentic import graph as graphmod
    folder = str(reg.root).replace("\\", "/").rstrip("/")
    for targets in (["claude-code", "context-tree"], ["context-tree"]):
        for with_graph in (False, True):
            rig = _full_windows_rig()
            rig.machines["example-windows"]["targets"] = targets
            rig.projects["mitos"]["local_path"]["example-windows"] = folder
            if with_graph:
                rig.graphs["mitos"] = graphmod.upsert_document(
                    graphmod.ProjectGraph(slug="mitos", name="Mitos", description="d",
                                          efforts=[], path=None),
                    _doc("MITOS_DOC", "Mitos Spec", "spec", "2026-06-14"))
            outs = {o.deploy_path.replace("\\", "/"): o
                    for o in planner.plan_machine(rig, "example-windows")}
            case = (targets, with_graph)
            assert f"{folder}/AGENTS.md" not in outs, case
            assert f"{folder}/AGENTS_DETAILS.md" not in outs, case
            if "claude-code" in targets:
                assert outs[f"{folder}/CLAUDE.md"].content.strip() == "@AGENTS.md", case


def test_project_folder_agents_md_starts_with_the_coding_persona():
    """Role split: every AGENTS.md planned in a project folder opens with the coding persona
    (who-i-am-coding, then security, then communication style), holds no personal facts, and
    carries the builder prose and the generated blocks after it; the folder's CLAUDE.md is the
    pointer. Runs on a Claude Code box and on one that also hosts the context tree, for a
    builder project with a knowledge graph and one without."""
    user = reg.user or {}
    rigs = []
    base = _full_windows_rig()
    base.machines["example-workstation"]["targets"] = ["claude-code"]
    rigs.append(("example-workstation", _builder_projects_rig(base, "example-workstation", "alpha", "beta")))
    rigs.append(("example-windows", _builder_projects_rig(_full_windows_rig(), "example-windows", "alpha", "beta")))
    for machine, (rig, folders) in rigs:
        outs = {o.deploy_path.replace("\\", "/"): o for o in planner.plan_machine(rig, machine)}
        for folder, slug, name in zip(folders, ("alpha", "beta"), ("Alpha", "Beta")):
            agents = outs[f"{folder}/AGENTS.md"].content
            assert outs[f"{folder}/CLAUDE.md"].content.strip() == "@AGENTS.md", (machine, slug)
            assert agents.startswith("## About Me"), (machine, slug, agents[:60])
            order = [agents.index(needle) for needle in (
                "coding agent", "Security & Privacy Philosophy", "Communication style", f"{name} prose")]
            assert order == sorted(order), (machine, slug, order)
            assert "personal assistant" not in agents and "The *project root* is" not in agents
            for field in ("email", "location"):
                value = (user.get(field) or "").strip()
                assert not value or value not in agents, (machine, slug, field)
            assert agents.count("\n# ") + agents.startswith("# ") == 1, (machine, slug, "H1 count")
        if machine == "example-workstation":
            # claude-code writes the file: the generated document map is there even for a
            # project with no graph, which renders as an empty one
            assert "Alpha Spec" in outs[f"{folders[0]}/AGENTS.md"].content
            assert "No documents mapped yet" in outs[f"{folders[1]}/AGENTS.md"].content
            assert outs[f"{folders[1]}/AGENTS.md"].target == "claude-code"
        else:
            # the context tree already writes this folder's AGENTS.md: claude-code adds the pointer
            assert outs[f"{folders[0]}/AGENTS.md"].target == "context-tree"
            assert outs[f"{folders[1]}/CLAUDE.md"].target == "claude-code"


_PCS = ("all", "claude", "codex", "tree")
_STANDARD = ["who-i-am-coding", "security", "comms-style"]


def test_untouched_projects_keep_their_identity_text():
    """T-1 / CON-1: a project without an Identity choice gets the full texts of the three standard
    files, in the target's order, on a PC with Claude Code, Codex and a context tree and on a PC
    with each alone. A page whose folder holds a second context file still carries none."""
    from agentic import render
    r, tmp = _identity_rig()
    for pc in _PCS:
        for slug in ("acme-web", "blue-shop"):
            page = _project_page(r, pc, slug)
            want = [render.expand_placeholders(r, r.partials[f"identity/{n}.md"].body, {}, {})
                    for n in _STANDARD]
            got = [b for s, b in page.section_bodies if s.startswith("identity/")]
            assert _identity_parts(page) == _STANDARD, (pc, slug, _identity_parts(page))
            assert [b.strip("\n") for b in got] == [w.strip("\n") for w in want], (pc, slug)
            assert page.content.startswith("\n\n".join(b for b in got)), (pc, slug)

    # a harness that writes its own context file into the same folder already carries the persona
    r.machines["tree"]["targets"] = ["overlay-harness", "context-tree"]
    for proj in (r.projects["acme-web"], r.projects["blue-shop"]):
        proj["local_path"]["tree"] = f"{r.machines['tree']['paths']['context_root']}/{proj['slug']}"
    for slug in ("acme-web", "blue-shop"):
        page = _project_page(r, "tree", slug)
        assert _identity_parts(page) == [] and "About Me" not in page.content, slug


def test_a_project_gets_exactly_the_identity_files_it_lists():
    """FR-2 / CON-2: a project's `identity:` list is the whole choice, on every writer, and
    changes no other project's page."""
    before, _ = _identity_rig()
    r, _tmp = _identity_rig({"acme-web": {"identity": ["security", "who-i-am-coding", "security"]},
                             "blue-shop": {}})
    for pc in _PCS:
        page = _project_page(r, pc, "acme-web")
        assert _identity_parts(page) == ["who-i-am-coding", "security"], pc    # the target's order
        for name in ("who-i-am-coding", "security"):
            assert dict(page.section_bodies)[f"identity/{name}.md"].strip() in page.content
        assert "coding agent" in page.content and "Privacy-first" in page.content
        assert "Communication style" not in page.content, pc
        assert "identity/comms-style.md" not in page.sources, pc
        assert _project_page(r, pc, "blue-shop").content == _project_page(before, pc, "blue-shop").content, pc

    # an empty list leaves only the project's own context: no Identity heading, no stray line
    r, _tmp = _identity_rig({"acme-web": {"identity": []}})
    for pc in _PCS:
        page = _project_page(r, pc, "acme-web")
        assert _identity_parts(page) == [] and page.content.startswith("# Acme Web\n\nAcme Web prose."), pc

    # a personal file goes out with its placeholders filled in, and so does an overlay-only file
    r, _tmp = _identity_rig({"acme-web": {"identity": ["who-i-am", "house-rules"]}, "blue-shop": {}},
                            {"house-rules": "## House rules\n\nAsk before Friday deploys.\n"})
    for pc in _PCS:
        page = _project_page(r, pc, "acme-web")
        assert _identity_parts(page) == ["who-i-am", "house-rules"], pc
        assert "sam@example.com" in page.content and "Northvale" in page.content, pc
        assert "{{" not in page.content and "Ask before Friday deploys." in page.content, pc
        other = _project_page(r, pc, "blue-shop").content
        assert "sam@example.com" not in other and "House rules" not in other, pc


def test_a_new_section_follows_its_identity_file():
    """FR-4: a section added to an Identity file reaches each project that gets that file, and
    no project that left the file out."""
    _r, tmp = _identity_rig({"acme-web": {"identity": ["who-i-am-coding", "security"]}, "blue-shop": {}})
    style = tmp / "registry" / "identity" / "comms-style.md"
    style.write_text(style.read_text(encoding="utf-8").rstrip("\n")
                     + "\n\n### Meetings\n\n- Keep them short\n", encoding="utf-8")
    r = loader.load(tmp)
    for pc in _PCS:
        assert "### Meetings\n\n- Keep them short" in _project_page(r, pc, "blue-shop").content, pc
        page = _project_page(r, pc, "acme-web").content
        assert "Meetings" not in page and "Communication style" not in page, pc


def test_personal_identity_text_stays_in_the_project_that_ticked_it():
    """T-3 / CON-2 / FR-25 / FR-4: the personal About Me of one project puts the email and location
    in that project's page and in no other planned file, apart from the assistant's own files that
    carry them today. Text added to it later follows it into that page only."""
    import yaml as _y

    def plan(tmp):
        r = loader.load(tmp)
        files = {}
        for pc in _PCS:
            for o in planner.plan_machine(r, pc):
                files[o.deploy_path] = "\n".join([o.content, *(o.zip_members or {}).values()])
        return files, {_project_page(r, pc, "acme-web").deploy_path for pc in _PCS}

    def with_assistant(tmp):                     # the tree PC also runs an assistant harness
        f = tmp / "machines" / "tree.yaml"
        data = _y.safe_load(f.read_text(encoding="utf-8"))
        f.write_text(_y.safe_dump({**data, "targets": ["overlay-harness", "context-tree"]}), encoding="utf-8")
        return tmp

    personal = ("sam@example.com", "Northvale")
    before, _pages = plan(with_assistant(_identity_rig()[1]))
    today = {p.rsplit("/", 1)[-1] for p, text in before.items() if any(v in text for v in personal)}
    assert today == {"SOUL.md"}, today

    tmp = with_assistant(_identity_rig({"acme-web": {"identity": ["who-i-am", "security"]}, "blue-shop": {}})[1])
    after, pages = plan(tmp)
    assert len(pages) == 4
    for value in personal:
        holders = {p for p, text in after.items() if value in text}
        assert {p for p in holders if not p.endswith("/SOUL.md")} == pages, (value, holders)
    for p in pages:
        assert after[p].count("## About Me") == 1 and "personal assistant" in after[p], p
        assert "coding agent" not in after[p], p

    mine = tmp / "registry" / "identity" / "who-i-am.md"
    original = mine.read_text(encoding="utf-8").rstrip("\n")
    for added in ("\n- Phone: 555-0100\n", "\n\n### Reach me\n\n555-0100\n"):
        mine.write_text(original + added, encoding="utf-8")
        later, _ = plan(tmp)
        changed = {p for p in later if later[p] != after.get(p)}
        assert later.keys() == after.keys()
        assert {p for p in changed if not p.endswith("/SOUL.md")} == pages, changed
        assert all("555-0100" in later[p] for p in pages)
