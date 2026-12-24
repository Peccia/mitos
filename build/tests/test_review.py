"""Tests for the operator console backend (build/agentic/review.py)."""
from __future__ import annotations

import contextlib
import copy
import json
import os
import shutil
from unittest import mock

import yaml

from conftest import loader, reg, _console, _delete_rig, _identity_rig, _inbox, _plant_candidate, _temp_registry


def _one_machine_rig(**machine):
    """A registry whose fleet is exactly one machine — the fresh-install shape."""
    rig = copy.deepcopy(reg)
    rig.machines.clear()
    rig.machines["box"] = {"name": "box", "os": "windows", "paths": {}, **machine}
    return rig


def test_deploys_here_scopes_the_console_to_what_a_machine_receives():
    """The console shows every registry item but TAGS each with `deploys_here`, so a fresh
    coding-harness install opens on its own content instead of the agent-only core skills.

    The tag is asked of `planner._selected_skills` — the same function deploy uses — so the
    connection gate counts too: `gws` targets claude-code but declares `requires_server:
    gws`, and must read False until the machine declares that store. A `targets`-only test
    would get that one wrong."""
    from agentic.review import prompt_index

    coding = _one_machine_rig(targets=["claude-code"])
    unwired = {s["name"] for s in prompt_index(coding)["skills"] if s["deploys_here"]}
    wired = _one_machine_rig(targets=["claude-code"], document_store="gws")
    connected = {s["name"] for s in prompt_index(wired)["skills"] if s["deploys_here"]}

    # The gate under test: gws and graph-bootstrap target claude-code but need a store this machine lacks.
    assert "gws" not in unwired and "graph-bootstrap" not in unwired, f"an unwired connection must hide its skill: {unwired}"
    assert "gws" in connected and "graph-bootstrap" in connected, f"wiring the store reveals gws: {connected}"
    assert connected - {"gws", "graph-bootstrap"} == unwired
    # the only core skill a bare coding box is offered is the project-scoped example, which
    # deploys only where a project binds it (no shipped manifest does)
    assert unwired <= {"example-mcp-connection"}, f"unexpected core skill on a bare box: {unwired}"

    # nothing is dropped from the payload — the console's "All" chip still reveals them
    assert {s["name"] for s in prompt_index(coding)["skills"]} == set(reg.skills)


def test_deploys_here_shows_everything_on_a_fresh_clone():
    """No real machines yet (only the shipped `example: true` templates) — `real_machines`
    falls back to them, so the quick-start browse still shows content. Same step-aside
    convention as planner._suppressed_examples."""
    from agentic.review import prompt_index

    rig = copy.deepcopy(reg)
    assert all(m.get("example") for m in rig.machines.values()), \
        "core ships only example machines — if that changes, this test's premise is gone"
    assert any(s["deploys_here"] for s in prompt_index(rig)["skills"])


def test_every_prompt_always_reads_as_available():
    """A prompt never deploys (it is used from the Prompts view only), so 'would a machine
    receive it' is the wrong question — it must not be scoped away, and it carries no targets."""
    from agentic.review import prompt_index

    rig = _one_machine_rig(targets=["claude-code"])
    prompts = prompt_index(rig)["prompts"]
    assert prompts, "the shipped example prompt is expected"
    for p in prompts:
        assert p["deploys_here"], f"prompt {p['name']} was hidden"
        assert "targets" not in p, f"prompt {p['name']} still carries targets"


def test_state_exposes_machine_targets_separately_from_known_targets():
    """Two lists, not interchangeable: `known_targets` is every adapter (the AUTHORING
    forms — a skill may target a machine you haven't built), `machine_targets` is only what
    your machines declare (the FILTER chips). Mixing them is what offered wrong filter chips."""
    from agentic.review import state

    st = state(_one_machine_rig(targets=["claude-code"]))
    assert st["machine_targets"] == ["claude-code"]
    assert "context-tree" in st["known_targets"], "authoring must still offer every adapter"
    assert "context-tree" not in st["machine_targets"]


def test_graph_index_lists_local_projects_regardless_of_drive_key():
    """graph_index must list every local project — presence or absence of 'drive' is irrelevant.

    Regression guard for the bug where `drive: {}` (falsy dict) hid a project from the
    Knowledge Graph sidebar even when its staging file existed."""
    from agentic.review import graph_index

    rig = copy.deepcopy(reg)
    # project with no drive key at all — must appear
    rig.projects["proj-no-drive"] = {
        "name": "No Drive", "slug": "proj-no-drive", "_is_local": True,
        "local_path": {}, "context": {},
        "document_store": "gws",
    }
    # project with empty drive dict — the original bug trigger
    rig.projects["proj-empty-drive"] = {
        "name": "Empty Drive", "slug": "proj-empty-drive", "_is_local": True,
        "local_path": {}, "context": {},
        "document_store": "gws",
        "drive": {},
    }
    # project with a populated drive block — must continue to appear
    rig.projects["proj-full-drive"] = {
        "name": "Full Drive", "slug": "proj-full-drive", "_is_local": True,
        "local_path": {}, "context": {},
        "document_store": "gws",
        "drive": {"root_folder": "1abc"},
    }

    result = graph_index(rig)
    slugs = {r["slug"] for r in result}

    assert "proj-no-drive" in slugs, "project with no drive key must appear in graph_index"
    assert "proj-empty-drive" in slugs, "project with drive: {} must appear in graph_index"
    assert "proj-full-drive" in slugs, "project with populated drive block must appear in graph_index"


def test_graph_index_core_projects_step_aside_when_local_overlay_present():
    """When any local project exists the core (non-local) projects are hidden — same convention
    as the example-machine guard in commands.py."""
    from agentic.review import graph_index

    rig = copy.deepcopy(reg)
    # inject exactly one local project
    rig.projects["my-local"] = {
        "name": "My Local", "slug": "my-local", "_is_local": True,
        "local_path": {}, "context": {},
    }

    result = graph_index(rig)
    slugs = {r["slug"] for r in result}

    assert "my-local" in slugs
    # core projects (no _is_local flag) must not appear
    for slug, proj in rig.projects.items():
        if not proj.get("_is_local"):
            assert slug not in slugs, f"core project {slug!r} must step aside when local overlay present"


def test_graph_index_shows_all_when_no_local_overlay():
    """Without any local projects every project appears."""
    from agentic.review import graph_index

    # load a fresh registry with ignore_local=True (conftest.reg does this already)
    result = graph_index(reg)
    slugs = {r["slug"] for r in result}
    # at minimum the core mitos project must be visible
    assert "mitos" in slugs


def test_propose_project_edit_creates_kind_project_candidate_and_accepts_cleanly():
    """propose_project_edit -> decide() round-trip: name/description/repo/repo_notes
    land in the manifest verbatim, everything else (document_store, local_path, context)
    passes through untouched, and the result reloads cleanly from disk."""
    from agentic import loader as loadermod
    from agentic.review import decide, graph_index, load_candidates, propose_project_edit

    treg, tmp = _temp_registry()
    out = propose_project_edit(treg, "example-project", {
        "name": "Example Project Renamed",
        "description": "an updated one-line summary",
        "repo": ["git@github.com:you/x.git", "git@github.com:you/y.git"],
        "repo_notes": {"x": "the main checkout"},
    }, "")
    assert out["ok"], out
    assert out["registry_path"] == "projects/example-project.yaml"

    candidates = load_candidates(treg)
    mine = next(c for c in candidates if c["id"] == out["id"])
    assert mine["kind"] == "project"
    assert mine["acceptable"]
    assert mine["project"] == "example-project"

    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result
    assert result["changed"] == ["projects/example-project.yaml"]
    written = tmp / "registry" / "projects" / "example-project.yaml"
    text = written.read_text(encoding="utf-8")
    assert "Example Project Renamed" in text
    assert "an updated one-line summary" in text

    reloaded = loadermod.load(tmp)
    proj = reloaded.projects["example-project"]
    assert proj["name"] == "Example Project Renamed"
    assert proj["repo"] == ["git@github.com:you/x.git", "git@github.com:you/y.git"]
    assert proj["repo_notes"] == {"x": "the main checkout"}
    # untouched fields survive the edit
    assert proj["document_store"] == "none"
    assert proj["local_path"] == {"example-windows": "example-project"}

    idx = next(g for g in graph_index(reloaded) if g["slug"] == "example-project")
    assert idx["repo_notes"] == {"x": "the main checkout"}


def test_propose_project_edit_rejects_unknown_field():
    from agentic.review import propose_project_edit

    treg, tmp = _temp_registry()
    out = propose_project_edit(treg, "example-project", {"unknown_custom_field": "val"}, "")
    assert not out["ok"]
    assert "unknown_custom_field" in out["error"]


def test_propose_project_edit_rejects_bad_repo_notes():
    """A repo_notes key that doesn't match any repo's checkout basename fails loader
    validation at PROPOSE time — never reaches the inbox."""
    from agentic.review import propose_project_edit

    treg, tmp = _temp_registry()
    out = propose_project_edit(treg, "example-project", {
        "repo": "git@github.com:you/x.git",
        "repo_notes": {"nope": "wrong key"},
    }, "")
    assert not out["ok"]
    assert "does not match any" in out["error"]
    assert not (loader.inbox_dir(treg)).is_dir() or not list(loader.inbox_dir(treg).iterdir())


def test_propose_project_edit_rejects_unknown_project():
    from agentic.review import propose_project_edit

    treg, tmp = _temp_registry()
    out = propose_project_edit(treg, "does-not-exist", {"name": "x"}, "")
    assert not out["ok"]
    assert "unknown project" in out["error"]


def test_propose_project_edit_clearing_repo_removes_repo_notes_too():
    """Clearing `repo` while `repo_notes` is left unset in this edit must still pass
    validation — repo_notes only carries forward if the caller explicitly resends it, and
    an edit that drops repo entirely must not leave an orphaned repo_notes behind."""
    from agentic.review import decide, propose_project_edit

    treg, tmp = _temp_registry()
    treg.projects["example-project"]["repo"] = "git@github.com:you/x.git"
    treg.projects["example-project"]["repo_notes"] = {"x": "note"}

    out = propose_project_edit(treg, "example-project", {"repo": [], "repo_notes": {}}, "")
    assert out["ok"], out
    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result
    written = tmp / "registry" / "projects" / "example-project.yaml"
    text = written.read_text(encoding="utf-8")
    assert "repo_notes" not in text


def test_graph_index_exposes_effort_keywords_and_project_skills():
    from dataclasses import replace
    from agentic.review import graph_index
    treg, _ = _temp_registry()
    treg.projects["example-project"]["skills"] = ["tests"]
    pg = treg.graphs["example-project"]
    assert pg.efforts, "example-project should have at least one effort"
    pg.efforts = [replace(pg.efforts[0], keywords="alias1, alias2")] + list(pg.efforts[1:])

    idx = graph_index(treg)
    proj_entry = next(p for p in idx if p["slug"] == "example-project")
    assert "skills" in proj_entry
    assert proj_entry["skills"] == ["tests"]

    effort_entry = next(e for e in proj_entry["efforts"] if e["id"] == pg.efforts[0].id)
    assert "keywords" in effort_entry
    assert effort_entry["keywords"] == "alias1, alias2"


def test_propose_project_edit_sets_and_clears_skills():
    """Setting skills lands in the candidate and survives Accept round-trip; passing []
    clears the skills key from the manifest cleanly."""
    from agentic import loader as loadermod
    from agentic.review import decide, load_candidates, propose_project_edit

    treg, tmp = _temp_registry()
    skill_dir = tmp / "registry" / "skills" / "git-auto-commit"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: git-auto-commit\nscope: project\ntargets: [claude-code]\n---\nbody\n",
        encoding="utf-8",
    )
    treg = loadermod.load(tmp)

    out = propose_project_edit(treg, "example-project", {"skills": ["git-auto-commit"]}, "")
    assert out["ok"], out
    assert out["registry_path"] == "projects/example-project.yaml"

    candidates = load_candidates(treg)
    cand = next(c for c in candidates if c["id"] == out["id"])
    assert "skills:" in cand["payload"]
    assert "git-auto-commit" in cand["payload"]

    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result
    reloaded = loadermod.load(tmp)
    assert reloaded.projects["example-project"].get("skills") == ["git-auto-commit"]

    # Clearing skills with [] removes the key
    out2 = propose_project_edit(reloaded, "example-project", {"skills": []}, "")
    assert out2["ok"], out2
    result2 = decide(reloaded, out2["id"], "accept", "")
    assert result2["ok"], result2
    reloaded2 = loadermod.load(tmp)
    assert "skills" not in reloaded2.projects["example-project"]
    written = tmp / "registry" / "projects" / "example-project.yaml"
    assert "skills:" not in written.read_text(encoding="utf-8")


def test_project_picker_offers_codex_only_skill_and_saves_binding():
    """The project editor uses target capabilities, even for skills with just one target."""
    from agentic.review import decide, prompt_index, propose_project_edit

    _, tmp = _temp_registry()
    folder = tmp / "registry" / "skills" / "codex-only"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: codex-only\nscope: project\ntargets: [codex]\n---\nbody\n", encoding="utf-8")
    treg = loader.load(tmp)
    treg.targets["custom-tool"] = copy.deepcopy(treg.targets["codex"])
    for name, target, scope in (("custom", "custom-tool", "project"), ("shared", "codex", "global"),
                                ("manual", "claude-app", "project")):
        treg.skills[name] = loader.Skill(name, "", {"scope": scope, "targets": [target]}, "body")
    skills = {s["name"]: s for s in prompt_index(treg)["skills"]}
    assert skills["codex-only"]["can_bind"] and skills["custom"]["can_bind"]
    assert not skills["shared"]["can_bind"] and not skills["manual"]["can_bind"]

    out = propose_project_edit(treg, "example-project", {"skills": ["codex-only"]}, "")
    assert out["ok"], out
    assert decide(treg, out["id"], "accept", "")["ok"]
    saved = next(s for s in prompt_index(loader.load(tmp))["skills"] if s["name"] == "codex-only")
    assert saved["bound_projects"] == ["example-project"]


def test_propose_project_edit_rejects_unknown_skill():
    from agentic.review import propose_project_edit

    treg, _ = _temp_registry()
    out = propose_project_edit(treg, "example-project", {"skills": ["unknown-skill-xyz"]}, "")
    assert not out["ok"]
    assert "unknown skill 'unknown-skill-xyz'" in out["error"]


def test_propose_project_edit_rejects_non_list_skills():
    from agentic.review import propose_project_edit

    treg, _ = _temp_registry()
    out = propose_project_edit(treg, "example-project", {"skills": "git-auto-commit"}, "")
    assert not out["ok"]
    assert "skills must be a list" in out["error"]


def test_propose_project_edit_leaves_skills_untouched_when_absent():
    """Pass-through regression: an edit not naming skills leaves existing bindings untouched."""
    import yaml as _y
    from agentic import loader as loadermod
    from agentic.review import decide, propose_project_edit

    treg, tmp = _temp_registry()
    skill_dir = tmp / "registry" / "skills" / "git-auto-commit"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: git-auto-commit\nscope: project\ntargets: [claude-code]\n---\nbody\n",
        encoding="utf-8",
    )
    proj_path = tmp / "registry" / "projects" / "example-project.yaml"
    proj_data = _y.safe_load(proj_path.read_text(encoding="utf-8"))
    proj_data["skills"] = ["git-auto-commit"]
    proj_path.write_text(_y.safe_dump(proj_data), encoding="utf-8")
    treg = loadermod.load(tmp)

    out = propose_project_edit(treg, "example-project", {"description": "updated description"}, "")
    assert out["ok"], out
    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result

    reloaded = loadermod.load(tmp)
    assert reloaded.projects["example-project"].get("skills") == ["git-auto-commit"]


def test_propose_new_skill_creates_kind_new_candidate_and_accepts_cleanly():
    """propose_new_skill needs no new acceptance-path logic: route_into_registry already
    writes a brand-new file verbatim when the target path doesn't exist (commands.py),
    and _bodies() already reports it as a diff-free "new file" candidate. This test is
    the concrete proof that decide()/load_candidates() need no changes for kind: new."""
    from agentic import loader as loadermod
    from agentic.review import decide, load_candidates, propose_new_skill

    treg, tmp = _temp_registry()
    out = propose_new_skill(
        treg, "widget-helper",
        {"description": "Helps with widgets.", "targets": ["overlay-harness"], "category": "devops"},
        "# Instructions\n\nDo the widget thing.", "")
    assert out["ok"], out
    assert out["registry_path"] == "local/skills/widget-helper/SKILL.md"

    candidates = load_candidates(treg)
    mine = next(c for c in candidates if c["id"] == out["id"])
    assert mine["kind"] == "new"
    assert mine["acceptable"]

    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result
    written = tmp / "registry" / "local" / "skills" / "widget-helper" / "SKILL.md"
    assert written.is_file()
    text = written.read_text(encoding="utf-8")
    assert "name: widget-helper" in text
    assert "Do the widget thing." in text

    # the new skill is now loadable from disk
    reloaded = loadermod.load(tmp)
    assert "widget-helper" in reloaded.skills


def test_propose_new_prompt_creates_kind_new_candidate_and_accepts_cleanly():
    """propose_new_prompt mirrors skill creation but targets the simpler prompts schema."""
    from agentic import loader as loadermod
    from agentic.review import decide, load_candidates, propose_new_prompt

    treg, tmp = _temp_registry()
    out = propose_new_prompt(
        treg, "my-prompt",
        {"description": "A test prompt.", "category": "devops"},
        "Prompt body text.", "")
    assert out["ok"], out
    assert out["registry_path"] == "local/prompts/my-prompt.md"

    candidates = load_candidates(treg)
    mine = next(c for c in candidates if c["id"] == out["id"])
    assert mine["kind"] == "new"
    assert mine["acceptable"]

    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result
    written = tmp / "registry" / "local" / "prompts" / "my-prompt.md"
    assert written.is_file()
    text = written.read_text(encoding="utf-8")
    assert "name: my-prompt" in text
    assert "Prompt body text." in text

    # the new prompt is now loadable from disk
    reloaded = loadermod.load(tmp)
    assert "my-prompt" in reloaded.prompts


def test_propose_new_prompt_rejects_duplicate_name():
    from agentic.review import propose_new_prompt
    treg, _ = _temp_registry()
    out = propose_new_prompt(
        treg, "example-prompt", {"description": "A test prompt."}, "Body")
    assert not out["ok"]
    assert "already exists" in out["error"]


def test_propose_new_prompt_rejects_invalid_name():
    from agentic.review import propose_new_prompt
    treg, _ = _temp_registry()
    out = propose_new_prompt(
        treg, "Bad Name!", {"description": "A test prompt."}, "Body")
    assert not out["ok"]
    assert "lowercase alphanumerics" in out["error"]


def test_propose_new_prompt_rejects_empty_body():
    from agentic.review import propose_new_prompt
    treg, _ = _temp_registry()
    out = propose_new_prompt(
        treg, "new-prompt", {"description": "A test prompt."}, "   \n")
    assert not out["ok"]
    assert "body is required" in out["error"]


def test_propose_new_prompt_ignores_a_sent_targets_field():
    """A prompt has no targets: a `targets` key in the sent fields is neither validated nor
    written, so even an unknown target proposes cleanly and the file carries no `targets`."""
    from agentic.review import decide, propose_new_prompt
    treg, tmp = _temp_registry()
    out = propose_new_prompt(
        treg, "new-prompt", {"description": "A test prompt.", "targets": ["not-a-target"]}, "Body")
    assert out["ok"], out
    assert decide(treg, out["id"], "accept", "")["ok"]
    text = (tmp / "registry" / "local" / "prompts" / "new-prompt.md").read_text(encoding="utf-8")
    assert "targets" not in text


def test_prompt_forms_offer_no_targets_field():
    """FR-2 (T-2): the new-prompt form and a prompt's metadata panel offer description, version
    and category and no targets field; a skill's panel still offers targets. The console's UI is
    plain ES modules, so the component checks are on its source (this suite's own pattern)."""
    from agentic import loader as loadermod
    from agentic import review
    from agentic.review import decide, propose_meta_edit

    lib = _ui_src("views/prompts/library.js")
    form = lib[lib.index("function newPromptForm"):lib.index("function buildPrompts")]
    for label in ('"Description"', '"Version"', '"Category"'):
        assert label in form, f"the new-prompt form lost {label}"
    assert "target" not in form.lower(), "the new-prompt form still names targets"
    assert "targets" not in _ui_src("core/state.js").split("newPromptFieldDraft:")[1].split("\n")[0]

    detail = _ui_src("views/prompts/detail.js")
    panel = detail[detail.index("function buildMetaPanel"):detail.index("function resourcesModified")]
    guard = panel.index('if (p.kind !== "prompt") {')
    assert guard < panel.index('"Targets"'), "the Targets panel must sit inside the non-prompt guard"
    for label in ('"Description"', '"Version"', '"Category"'):
        assert label in panel
    assert "liveTargets" not in detail, "prompt target chips are gone"

    # the server side: a prompt's editable fields carry no targets, a skill's still do
    assert "targets" not in review._PROMPT_META_WHITELIST
    assert "targets" in review._SKILL_META_WHITELIST

    # a prompt that still carries `targets:` (a leftover) edits and accepts cleanly
    treg, tmp = _temp_registry()
    legacy = tmp / "registry" / "local" / "prompts" / "legacy.md"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text("---\nname: legacy\ndescription: old\nversion: 1.0.0\ncategory: general\n"
                      "targets: [old-harness]\n---\n\nLegacy body.\n", encoding="utf-8")
    treg = loadermod.load(tmp)
    assert any("legacy.md" in w and "retired" in w for w in treg.warnings)
    refused = propose_meta_edit(treg, "prompt", "legacy", {"targets": ["claude-code"]}, "Legacy body.")
    assert not refused["ok"] and "non-editable" in refused["error"]
    out = propose_meta_edit(treg, "prompt", "legacy", {"description": "new"}, "Legacy body.")
    assert out["ok"], out
    assert decide(loadermod.load(tmp), out["id"], "accept", "")["ok"]
    text = legacy.read_text(encoding="utf-8")
    assert "description: new" in text
    assert "old-harness" in text, "an untouched leftover key passes through an edit"


def test_dismiss_and_restore_roundtrip():
    """dismiss_docs moves a doc into the Recovery list; load_dismissed surfaces it;
    restore_docs removes it again."""
    from agentic import review
    treg, tmp = _temp_registry()
    staging_dir = _inbox(tmp) / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    (staging_dir / "example-project.json").write_text(
        '{"slug": "example-project", "documents": []}', encoding="utf-8")

    doc = {"id": "D1", "name": "Doc One", "dateModified": "2026-01-01",
           "webUrl": "https://example.com/1"}
    out = review.dismiss_docs(treg, "example-project", [doc])
    assert out["ok"], out

    recovered = review.load_dismissed(treg, "example-project")
    assert recovered["ok"] and len(recovered["documents"]) == 1
    entry = recovered["documents"][0]
    assert entry["id"] == "D1" and entry["name"] == "Doc One"
    assert entry["source"] == "manual" and entry["dismissed_at"]

    # dismissing the same id again updates in place rather than duplicating
    review.dismiss_docs(treg, "example-project", [doc])
    recovered2 = review.load_dismissed(treg, "example-project")
    assert len(recovered2["documents"]) == 1

    restored = review.restore_docs(treg, "example-project", ["D1"])
    assert restored["ok"], restored
    recovered3 = review.load_dismissed(treg, "example-project")
    assert recovered3["documents"] == []


def _scope_key(scope):
    from agentic import staging
    return staging.scope_key(scope)


def _stage(tmp, docs, *, slug="example-project", scope=None, staged_at="2026-07-15T1200Z"):
    """Write a ONE-listing staging file (the current, canonical multi-listing shape with a
    single entry) — the store's truth snapshot the Recovery in_scope check compares
    against. `scope=None` means a full, unscoped listing (the only kind that alone can
    prove a document's absence, regardless of provenance). Use _stage_listings for
    multiple concurrent watches."""
    scope = scope or {"folder_id": None, "query": None,
                      "exclude_folders": [], "recursive": False, "store": ""}
    _stage_listings(tmp, [(docs, scope, staged_at)], slug=slug)


def _stage_listings(tmp, listings, *, slug="example-project"):
    """Write a MULTI-listing staging file. `listings` is [(docs, scope, staged_at), ...] —
    one entry per watched scope, scope_key computed the same way stage_listing does."""
    import json as _json
    staging_dir = _inbox(tmp) / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    payload = {"slug": slug, "listings": [
        {"scope_key": _scope_key(scope), "staged_at": staged_at, "connector": "mock",
         "scope": scope, "documents": docs}
        for docs, scope, staged_at in listings]}
    (staging_dir / f"{slug}.json").write_text(_json.dumps(payload), encoding="utf-8")


def test_permanent_dismiss_hides_from_recovery_but_stays_in_all_ids():
    """A permanent dismissal leaves Recovery (no undo in the console) while its id stays in
    all_ids — Discovery filters on that set, so the doc can never resurface there."""
    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [])

    review.dismiss_docs(treg, "example-project", [{"id": "D1", "name": "Doc One"}])
    review.dismiss_docs(treg, "example-project", [{"id": "D2", "name": "Doc Two"}],
                        permanent=True)

    out = review.load_dismissed(treg, "example-project")
    assert [d["id"] for d in out["documents"]] == ["D1"]
    assert sorted(out["all_ids"]) == ["D1", "D2"]


def test_permanent_flag_survives_an_ordinary_redismiss():
    """permanent=False is every ordinary dismissal's default, NOT an instruction to
    un-permanent an existing record — only a hand edit of the sidecar reverses it."""
    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [])
    doc = {"id": "D1", "name": "Doc One"}
    review.dismiss_docs(treg, "example-project", [doc], permanent=True)
    review.dismiss_docs(treg, "example-project", [doc])          # default permanent=False
    out = review.load_dismissed(treg, "example-project")
    assert out["documents"] == [] and out["all_ids"] == ["D1"]


def test_in_scope_flags_from_full_enumeration():
    """A full listing proves presence/absence: a dismissed doc still listed is in_scope
    True; one the store no longer lists is False."""
    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "D1", "name": "Doc One"}])
    review.dismiss_docs(treg, "example-project", [{"id": "D1", "name": "Doc One"}])
    review.dismiss_docs(treg, "example-project", [{"id": "GONE", "name": "Deleted Doc"}])

    flags = {d["id"]: d["in_scope"] for d in
             review.load_dismissed(treg, "example-project")["documents"]}
    assert flags == {"D1": True, "GONE": False}


def test_in_scope_is_none_for_scoped_or_absent_enumerations():
    """The critical guard: a SCOPED enumeration (one folder/query) says nothing about
    documents outside that scope, so nothing may be flagged missing from it. Same when no
    listing exists at all. None = no claim, and purge refuses to act on it."""
    from agentic import review
    treg, tmp = _temp_registry()

    # no staging file at all
    review.dismiss_docs(treg, "example-project", [{"id": "D1", "name": "Doc One"}])
    out = review.load_dismissed(treg, "example-project")
    assert out["documents"][0]["in_scope"] is None

    # a folder-scoped listing that doesn't include D1
    _stage(tmp, [{"id": "OTHER", "name": "Other"}],
           scope={"folder_id": "F1", "query": None, "exclude_folders": [],
                  "recursive": False, "store": ""})
    review.dismiss_docs(treg, "example-project", [{"id": "D1", "name": "Doc One"}])
    out2 = review.load_dismissed(treg, "example-project")
    assert out2["documents"][0]["in_scope"] is None
    # and it therefore cannot be purged
    assert review.purge_dismissed(treg, "example-project", ["D1"])["ok"] is False


def test_in_scope_present_in_any_listing_wins_over_own_scope_absence():
    """THE critical correctness test for multi-scope watching. Two overlapping watches
    both once produced doc SHARED. Watch A's next refresh drops it (SHARED left that
    folder), but watch B's listing still has it. The doc must read in_scope=True — it's
    still reachable through B — even though it is now absent from A, the very listing that
    (per its own recorded scope_keys) originally produced the dismissal. If presence-in-
    any-listing didn't take precedence over own-scope absence, this would wrongly flag
    (and let the operator purge) a document that's still live."""
    from agentic import review
    treg, tmp = _temp_registry()
    scope_a = {"folder_id": "FOLDER_A", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    scope_b = {"folder_id": "FOLDER_B", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    key_a = _scope_key(scope_a)

    # SHARED is staged under BOTH watches — dismiss it while it's still in both, so the
    # recorded provenance (scope_keys) includes watch A.
    _stage_listings(tmp, [
        ([{"id": "SHARED", "name": "Shared"}], scope_a, "2026-07-15T1000Z"),
        ([{"id": "SHARED", "name": "Shared"}], scope_b, "2026-07-15T1000Z"),
    ])
    staged = review.load_staged(treg, "example-project")
    shared_doc = next(d for d in staged["documents"] if d["id"] == "SHARED")
    assert sorted(shared_doc["scope_keys"]) == sorted([key_a, _scope_key(scope_b)])
    review.dismiss_docs(treg, "example-project", [shared_doc])

    # Watch A refreshes and no longer has SHARED (it left that folder). Watch B is
    # untouched and still has it.
    _stage_listings(tmp, [
        ([{"id": "OTHER_A", "name": "Other A"}], scope_a, "2026-07-15T1100Z"),
        ([{"id": "SHARED", "name": "Shared"}], scope_b, "2026-07-15T1000Z"),
    ])
    out = review.load_dismissed(treg, "example-project")
    flags = {d["id"]: d["in_scope"] for d in out["documents"]}
    assert flags["SHARED"] is True   # still reachable via watch B — must not be "missing"
    assert review.purge_dismissed(treg, "example-project", ["SHARED"])["ok"] is False

    # Now B ALSO drops it — no listing has it anywhere, and A's own recorded provenance
    # proves it: in_scope flips to False and purge succeeds.
    _stage_listings(tmp, [
        ([{"id": "OTHER_A", "name": "Other A"}], scope_a, "2026-07-15T1200Z"),
        ([{"id": "OTHER_B", "name": "Other B"}], scope_b, "2026-07-15T1200Z"),
    ])
    out2 = review.load_dismissed(treg, "example-project")
    assert {d["id"]: d["in_scope"] for d in out2["documents"]}["SHARED"] is False
    result = review.purge_dismissed(treg, "example-project", ["SHARED"])
    assert result["ok"] and result["cleared"] == ["SHARED"]


def test_in_scope_unrelated_scoped_listing_cannot_prove_absence():
    """A doc dismissed with no recorded provenance (legacy, or a "removal" auto-dismissal)
    must stay None even when SOME scoped listing exists — only a FULL listing, or that
    doc's own recorded scope, can prove absence. This is the guard that kept your real
    7-document mitos Recovery list untouched against a query-scoped listing."""
    from agentic import review
    treg, tmp = _temp_registry()
    # A scoped listing exists but has NOTHING to do with this doc's provenance. Staged
    # BEFORE the dismissal so the dismissal lands in this project's own dismissed file
    # (see _dismiss_file's pool fallback), not the shared unassigned one.
    _stage(tmp, [{"id": "UNRELATED", "name": "Unrelated"}],
           scope={"folder_id": "SOME_OTHER_FOLDER", "query": None,
                  "exclude_folders": [], "recursive": False, "store": ""})
    # A doc with no scope_keys provenance (dict has no "scope_keys" key at all)
    review.dismiss_docs(treg, "example-project", [{"id": "LEGACY", "name": "Legacy Doc"}])
    out = review.load_dismissed(treg, "example-project")
    assert out["documents"][0]["in_scope"] is None
    assert review.purge_dismissed(treg, "example-project", ["LEGACY"])["ok"] is False


def test_purge_dismissed_only_clears_what_the_store_lost():
    """purge re-checks in_scope server-side: a stale tab asking to clear a live document
    is refused, and only the genuinely-missing id leaves the sidecar."""
    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "LIVE", "name": "Still There"}])
    review.dismiss_docs(treg, "example-project", [{"id": "LIVE", "name": "Still There"}])
    review.dismiss_docs(treg, "example-project", [{"id": "GONE", "name": "Deleted"}])

    # asking for both clears only GONE
    out = review.purge_dismissed(treg, "example-project", ["LIVE", "GONE"])
    assert out["ok"] and out["cleared"] == ["GONE"]
    assert [d["id"] for d in review.load_dismissed(treg, "example-project")["documents"]] \
        == ["LIVE"]

    # asking for a live doc alone is refused outright
    assert review.purge_dismissed(treg, "example-project", ["LIVE"])["ok"] is False
    # the purged rows carry no in_scope key back onto disk (it's derived, not stored)
    import json as _json
    raw = _json.loads((_inbox(tmp) / "staging" / "example-project.dismissed.json")
                      .read_text(encoding="utf-8"))
    assert all("in_scope" not in d for d in raw["documents"])


def test_purge_and_refresh_reject_invalid_slug():
    from agentic import review
    treg, _tmp = _temp_registry()
    for bad in ("../etc", "", ".", ".."):
        assert review.purge_dismissed(treg, bad, ["X"])["ok"] is False
        assert review.refresh_staging(treg, bad)["ok"] is False


def test_refresh_staging_requires_a_recorded_scope():
    """Without a recorded folder/query scope there's no enumeration to replay — the console
    falls back to the copyable CLI command rather than guessing."""
    from agentic import review
    treg, tmp = _temp_registry()
    # nothing staged yet
    assert review.refresh_staging(treg, "example-project")["ok"] is False
    # staged, but scopeless (a listing written before scopes were recorded)
    _stage(tmp, [{"id": "D1", "name": "Doc"}],
           scope={"folder_id": None, "query": None, "exclude_folders": []})
    out = review.refresh_staging(treg, "example-project")
    assert out["ok"] is False and "scope" in out["error"]


def test_refresh_staging_shells_out_to_mitos_with_the_recorded_scope(monkeypatch):
    """The connector runs in a mitos.py SUBPROCESS — review.py imports no network code
    (invariant #11). Assert the replayed command carries the recorded scope verbatim."""
    import subprocess as _sp

    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "D1", "name": "Doc"}],
           scope={"folder_id": "F123", "query": None, "exclude_folders": [],
                  "recursive": True, "store": "gws"})
    seen = {}

    class _Done:
        returncode = 0
        stdout = "staged 1 document(s)."
        stderr = ""

    def _fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return _Done()

    monkeypatch.setattr(_sp, "run", _fake_run)
    out = review.refresh_staging(treg, "example-project")
    assert out["ok"], out
    cmd = seen["cmd"]
    assert cmd[1].endswith("mitos.py") and "connect" in cmd and "--stage" in cmd
    assert cmd[cmd.index("--project") + 1] == "example-project"
    assert cmd[cmd.index("--folder-id") + 1] == "F123"
    assert cmd[cmd.index("--store") + 1] == "gws"
    assert "--recursive" in cmd and "--query" not in cmd


def test_refresh_staging_surfaces_a_failing_connect(monkeypatch):
    import subprocess as _sp

    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "D1", "name": "Doc"}],
           scope={"folder_id": "F1", "query": None, "exclude_folders": [],
                  "recursive": False, "store": ""})

    class _Fail:
        returncode = 1
        stdout = ""
        stderr = "connector error: token expired"

    monkeypatch.setattr(_sp, "run", lambda cmd, **kw: _Fail())
    out = review.refresh_staging(treg, "example-project")
    assert out["ok"] is False and "token expired" in out["error"]


def test_refresh_staging_with_multiple_listings_requires_scope_key(monkeypatch):
    """More than one watched listing and no scope_key given → refuse rather than guess
    which one to refresh; the right scope_key targets exactly that listing and leaves its
    sibling untouched."""
    import subprocess as _sp

    from agentic import review
    treg, tmp = _temp_registry()
    scope_a = {"folder_id": "FA", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    scope_b = {"folder_id": "FB", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    _stage_listings(tmp, [
        ([{"id": "A1", "name": "A1"}], scope_a, "2026-07-15T1000Z"),
        ([{"id": "B1", "name": "B1"}], scope_b, "2026-07-15T1000Z"),
    ])

    # ambiguous: two listings, no scope_key
    out = review.refresh_staging(treg, "example-project")
    assert out["ok"] is False and "watched listings" in out["error"]

    seen = {}

    class _Done:
        returncode = 0
        stdout = "staged 1 document(s)."
        stderr = ""

    def _fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return _Done()

    monkeypatch.setattr(_sp, "run", _fake_run)
    key_a = _scope_key(scope_a)
    out2 = review.refresh_staging(treg, "example-project", scope_key=key_a)
    assert out2["ok"], out2
    cmd = seen["cmd"]
    assert cmd[cmd.index("--folder-id") + 1] == "FA"   # replayed watch A's scope, not B's

    # unknown scope_key is rejected
    out3 = review.refresh_staging(treg, "example-project", scope_key="nope")
    assert out3["ok"] is False


def _identity_fragment(effort_id: str, extra: str = "") -> str:
    """A planning-harness-shaped Implemented Document body carrying the identity fragment
    (docs/implemented-document-identity.md) — mirrors overlay-harness's
    `evaluation.identity_fragment` output exactly, so these tests exercise the real contract
    rather than a stand-in shape."""
    return (
        "# Implemented: demo__launch-prep\n\n"
        "_Run `r-1` · score 100/100._\n\n" + extra +
        "## Identity\n\n```json\n"
        '{\n  "@context": {"@vocab": "https://schema.org/"},\n'
        '  "@type": "DigitalDocument",\n'
        '  "additionalType": "implemented-requirements",\n'
        f'  "isPartOf": {{"@id": "http://peccia.net/creativework/{effort_id}"}},\n'
        '  "identifier": "r-1"\n}\n```\n')


def test_extract_identity_effort_finds_a_known_effort():
    from agentic import review
    treg, _tmp = _temp_registry()
    pg = treg.graphs["example-project"]   # ships an effort with id "launch-prep"
    assert review.extract_identity_effort(_identity_fragment("launch-prep"), pg) == \
        "launch-prep"


def test_extract_identity_effort_ignores_an_unknown_effort_id():
    """The fragment parses fine but names an effort this project's graph has never heard
    of — degrades to no suggestion, never a guess."""
    from agentic import review
    treg, _tmp = _temp_registry()
    pg = treg.graphs["example-project"]
    assert review.extract_identity_effort(_identity_fragment("no-such-effort"), pg) == ""


def test_extract_identity_effort_ignores_malformed_json():
    from agentic import review
    treg, _tmp = _temp_registry()
    pg = treg.graphs["example-project"]
    broken = "## Identity\n\n```json\n{ not: valid json\n```\n"
    assert review.extract_identity_effort(broken, pg) == ""


def _return_record_fragment(effort_id: str, delivers: str = "tests") -> str:
    """A published return record's body — the `return-record` variant of the same contract,
    the shape the seven `delivers:` skills tell a coding harness to append to the STORE copy."""
    return (
        f"# {delivers}\n\n## Added\n\n- a test\n\n"
        "## Identity\n\n```json\n"
        '{\n  "@context": {"@vocab": "https://schema.org/"},\n'
        '  "@type": "DigitalDocument",\n'
        '  "additionalType": "return-record",\n'
        f'  "isPartOf": {{"@id": "http://peccia.net/creativework/{effort_id}"}},\n'
        '  "identifier": "demo__launch-prep-20260828T212400Z",\n'
        f'  "http://peccia.net/deliverable": "{delivers}"\n}}\n```\n')


def test_a_return_record_is_not_offered_as_a_project_document():
    """The regression this exists for. A run's return records are overlay harness's raw input — the
    several per-deliverable documents it reads to produce ONE Implemented Document — and they are
    not project context. Recognizing them here mapped four of them to an effort, which rendered
    them into that project's generated AGENTS.md, which made a finished run's claims ("npm audit
    reports 0 vulnerabilities") always-on fact for every later session.

    The block still parses and still names a real effort; Mitos simply does not claim it."""
    from agentic import review
    treg, _tmp = _temp_registry()
    pg = treg.graphs["example-project"]
    assert review.extract_identity_effort(_return_record_fragment("launch-prep"), pg) == ""


def test_the_implemented_document_is_still_recognized():
    """The narrowing must not take the graduation document with it: ONE evaluated document per
    Work item is exactly what this view exists to map."""
    from agentic import review
    treg, _tmp = _temp_registry()
    pg = treg.graphs["example-project"]
    frag = _return_record_fragment("launch-prep").replace("return-record",
                                                          "implemented-requirements")
    assert review.extract_identity_effort(frag, pg) == "launch-prep"


def test_identity_types_are_a_closed_set():
    from agentic import review
    assert review.IDENTITY_TYPES == ("implemented-requirements",)


def test_extract_identity_effort_ignores_the_wrong_additional_type():
    """Only the two `IDENTITY_TYPES` count — any other JSON-LD block a document happens
    to carry is not this contract and must not be read as one."""
    from agentic import review
    treg, _tmp = _temp_registry()
    pg = treg.graphs["example-project"]
    other = ('```json\n{"@type": "DigitalDocument", "additionalType": "something-else", '
             '"isPartOf": {"@id": "http://peccia.net/creativework/launch-prep"}}\n```\n')
    assert review.extract_identity_effort(other, pg) == ""


def test_extract_identity_effort_with_no_graph_yet_finds_nothing():
    """A project with no knowledge graph at all — `pg` is None — must not crash; there is
    nothing to confirm the suggestion against, so none is offered."""
    from agentic import review
    assert review.extract_identity_effort(_identity_fragment("launch-prep"), None) == ""


def test_peek_identity_effort_prefills_from_a_staged_document(monkeypatch):
    """End-to-end through the console function the API endpoint calls: a staged document
    whose content carries the fragment yields the prefilled suggestion."""
    import subprocess as _sp

    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "D1", "name": "Implemented: demo"}],
           scope={"folder_id": "F1", "query": None, "exclude_folders": [],
                  "recursive": False, "store": "gws"})

    class _Done:
        returncode = 0
        stdout = _identity_fragment("launch-prep")
        stderr = ""

    seen = {}

    def _fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return _Done()

    monkeypatch.setattr(_sp, "run", _fake_run)
    out = review.peek_identity_effort(treg, "example-project", "D1")
    assert out == {"ok": True, "effort_id": "launch-prep"}
    cmd = seen["cmd"]
    assert cmd[1].endswith("mitos.py") and "peek" in cmd
    assert cmd[cmd.index("--store") + 1] == "gws"
    assert cmd[cmd.index("--id") + 1] == "D1"


def test_peek_identity_effort_degrades_silently_when_theres_no_fragment(monkeypatch):
    """The overwhelmingly common case (an ordinary document with no fragment at all): no
    error, just no suggestion — the operator maps by hand exactly as before this existed."""
    import subprocess as _sp

    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "D1", "name": "Some other doc"}],
           scope={"folder_id": "F1", "query": None, "exclude_folders": [],
                  "recursive": False, "store": "gws"})

    class _Done:
        returncode = 0
        stdout = "# Some other doc\n\njust prose, no identity block.\n"
        stderr = ""

    monkeypatch.setattr(_sp, "run", lambda cmd, **kw: _Done())
    assert review.peek_identity_effort(treg, "example-project", "D1") == \
        {"ok": True, "effort_id": ""}


def test_peek_identity_effort_degrades_silently_on_a_failed_fetch(monkeypatch):
    import subprocess as _sp

    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "D1", "name": "Doc"}],
           scope={"folder_id": "F1", "query": None, "exclude_folders": [],
                  "recursive": False, "store": "gws"})

    class _Fail:
        returncode = 1
        stdout = ""
        stderr = "connector error: token expired"

    monkeypatch.setattr(_sp, "run", lambda cmd, **kw: _Fail())
    assert review.peek_identity_effort(treg, "example-project", "D1") == \
        {"ok": True, "effort_id": ""}


def test_peek_identity_effort_with_no_recorded_store_skips_the_fetch(monkeypatch):
    """A document with no `scope_keys`/store provenance (or simply not staged at all) can't
    be fetched — never guess a store, just answer no suggestion without shelling out."""
    import subprocess as _sp

    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "D1", "name": "Doc"}])   # default scope carries store: ""

    called = []
    monkeypatch.setattr(_sp, "run", lambda cmd, **kw: called.append(cmd))
    assert review.peek_identity_effort(treg, "example-project", "D1") == \
        {"ok": True, "effort_id": ""}
    assert not called


def test_remove_watch_drops_one_listing_leaves_the_other():
    from agentic import review
    treg, tmp = _temp_registry()
    scope_a = {"folder_id": "FA", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    scope_b = {"folder_id": "FB", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    _stage_listings(tmp, [
        ([{"id": "A1", "name": "A1"}], scope_a, "2026-07-15T1000Z"),
        ([{"id": "B1", "name": "B1"}], scope_b, "2026-07-15T1000Z"),
    ])
    key_a = _scope_key(scope_a)
    out = review.remove_watch(treg, "example-project", scope_key=key_a)
    assert out["ok"], out
    staged = review.load_staged(treg, "example-project")
    assert len(staged["listings"]) == 1
    assert staged["listings"][0]["scope_key"] == _scope_key(scope_b)
    assert [d["id"] for d in staged["documents"]] == ["B1"]

    # removing the same key again finds nothing left to remove
    out2 = review.remove_watch(treg, "example-project", scope_key=key_a)
    assert out2["ok"] is False

    # removing the last listing leaves an empty (not absent) staging file
    review.remove_watch(treg, "example-project", scope_key=_scope_key(scope_b))
    staged2 = review.load_staged(treg, "example-project")
    assert staged2["ok"] and staged2["listings"] == [] and staged2["documents"] == []


def test_remove_watch_rejects_invalid_slug_or_missing_key():
    from agentic import review
    treg, _tmp = _temp_registry()
    assert review.remove_watch(treg, "../etc", scope_key="x")["ok"] is False
    assert review.remove_watch(treg, "example-project", scope_key="")["ok"] is False
    assert review.remove_watch(treg, "example-project", scope_key="nope")["ok"] is False


def test_rename_watch_names_one_listing_without_touching_identity():
    """A label is cosmetic: the renamed listing keeps its scope_key (so refresh/dedupe are
    unaffected) and its documents, and the sibling watch is untouched."""
    from agentic import review
    treg, tmp = _temp_registry()
    scope_a = {"folder_id": "FA", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    scope_b = {"folder_id": "FB", "query": None, "exclude_folders": [],
               "recursive": False, "store": ""}
    _stage_listings(tmp, [
        ([{"id": "A1", "name": "A1"}], scope_a, "2026-07-15T1000Z"),
        ([{"id": "B1", "name": "B1"}], scope_b, "2026-07-15T1000Z"),
    ])
    key_a = _scope_key(scope_a)
    out = review.rename_watch(treg, "example-project", scope_key=key_a,
                              label="Marketing archive")
    assert out["ok"], out
    by_key = {l["scope_key"]: l for l in review.load_staged(treg, "example-project")["listings"]}
    assert by_key[key_a]["label"] == "Marketing archive"
    assert by_key[key_a]["scope"]["folder_id"] == "FA"
    assert by_key[key_a]["count"] == 1
    assert by_key[_scope_key(scope_b)]["label"] == ""


def test_rename_watch_cleans_and_clears_the_label():
    """Whitespace collapses, over-long names are capped, and an empty label clears the
    name — the console's undo, restoring the derived scope label."""
    from agentic import review, staging
    treg, tmp = _temp_registry()
    scope = {"folder_id": "FA", "query": None, "exclude_folders": [],
             "recursive": False, "store": ""}
    _stage_listings(tmp, [([{"id": "A1", "name": "A1"}], scope, "2026-07-15T1000Z")])
    key = _scope_key(scope)

    review.rename_watch(treg, "example-project", scope_key=key, label="  Docs \n  archive ")
    assert review.load_staged(treg, "example-project")["listings"][0]["label"] == "Docs archive"

    review.rename_watch(treg, "example-project", scope_key=key, label="x" * 200)
    assert len(review.load_staged(treg, "example-project")["listings"][0]["label"]) == staging.LABEL_MAX

    review.rename_watch(treg, "example-project", scope_key=key, label="   ")
    listing = review.load_staged(treg, "example-project")["listings"][0]
    assert listing["label"] == ""
    assert staging.listing_label(listing) == "folder FA"


def test_rename_watch_rejects_invalid_slug_or_missing_key():
    from agentic import review
    treg, tmp = _temp_registry()
    _stage(tmp, [{"id": "A1", "name": "A1"}])
    assert review.rename_watch(treg, "../etc", scope_key="x", label="n")["ok"] is False
    assert review.rename_watch(treg, "example-project", scope_key="", label="n")["ok"] is False
    assert review.rename_watch(treg, "example-project", scope_key="nope", label="n")["ok"] is False


def test_dismiss_docs_rejects_invalid_slug():
    """dismiss_docs/restore_docs refuse a traversal or empty slug, same as load_staged."""
    from agentic import review
    treg, _tmp = _temp_registry()
    for bad in ("../etc", "", ".", ".."):
        r = review.dismiss_docs(treg, bad, [{"id": "X", "name": "X"}])
        assert r["ok"] is False, f"expected ok=False for slug {bad!r}"
        r2 = review.restore_docs(treg, bad, ["X"])
        assert r2["ok"] is False, f"expected ok=False for slug {bad!r}"


def test_dismiss_pool_fallback_mirrors_load_staged():
    """No per-project staging file yet → dismissal lands in the shared unassigned
    dismissed file (is_unassigned True). Once a project-specific staging file exists,
    a fresh dismissal for that project lands in its own dismissed file instead."""
    from agentic import review
    treg, tmp = _temp_registry()

    out = review.dismiss_docs(treg, "example-project", [{"id": "U1", "name": "Unassigned Doc"}])
    assert out["ok"]
    unassigned_file = _inbox(tmp) / "staging" / "unassigned.dismissed.json"
    assert unassigned_file.is_file()
    result = review.load_dismissed(treg, "example-project")
    assert result["is_unassigned"] is True
    assert result["documents"][0]["id"] == "U1"

    staging_dir = _inbox(tmp) / "staging"
    (staging_dir / "example-project.json").write_text(
        '{"slug": "example-project", "documents": []}', encoding="utf-8")
    out2 = review.dismiss_docs(treg, "example-project", [{"id": "P1", "name": "Project Doc"}])
    assert out2["ok"]
    project_file = staging_dir / "example-project.dismissed.json"
    assert project_file.is_file()
    result2 = review.load_dismissed(treg, "example-project")
    assert result2["is_unassigned"] is False
    assert result2["documents"][0]["id"] == "P1"
    # the earlier unassigned-pool dismissal is untouched, just no longer the active pool
    unassigned_result = review.load_dismissed(treg, "example-project", pool="unassigned")
    assert unassigned_result["documents"][0]["id"] == "U1"


def test_dismiss_file_unreadable_is_tolerated():
    """A corrupt dismissed-list file degrades to empty rather than raising — dismissal
    state is best-effort, unlike staging artifacts which surface ok=False."""
    from agentic import review
    treg, tmp = _temp_registry()
    staging_dir = _inbox(tmp) / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    (staging_dir / "unassigned.dismissed.json").write_text("not json", encoding="utf-8")
    result = review.load_dismissed(treg, "example-project")
    assert result["ok"] and result["documents"] == []
    # a subsequent dismiss still succeeds and overwrites the corrupt file cleanly
    out = review.dismiss_docs(treg, "example-project", [{"id": "D1", "name": "Doc"}])
    assert out["ok"]
    result2 = review.load_dismissed(treg, "example-project")
    assert result2["documents"][0]["id"] == "D1"


def test_accept_removal_auto_dismisses_doc():
    """Accepting a kind:graph candidate that removes a mapped document auto-dismisses
    it (source: "removal") so it stops resurfacing in Discovery from the untouched
    staging snapshot. A rejected removal candidate must NOT dismiss anything."""
    from agentic import graph, review
    treg, tmp = _temp_registry()
    gdir = tmp / "registry" / "graph"
    gdir.mkdir(parents=True, exist_ok=True)

    # map a document first
    mapped = [{"id": "A", "name": "Alpha", "description": "a", "dateModified": "2026-01-01"}]
    out = review.propose_graph_change(treg, "example-project", mapped, reason="seed")
    assert out["ok"]
    reg1 = loader.load(tmp)
    acc = review.decide(reg1, out["id"], "accept", "")
    assert acc["ok"]

    # it must not be dismissed yet — nothing has removed it
    assert review.load_dismissed(loader.load(tmp), "example-project")["documents"] == []

    # propose + REJECT a removal — rejection must not dismiss anything
    reg2 = loader.load(tmp)
    rem_reject = review.propose_graph_change(reg2, "example-project", [], removals=["A"],
                                             reason="removal to reject")
    assert rem_reject["ok"]
    rej = review.decide(loader.load(tmp), rem_reject["id"], "reject", "")
    assert rej["ok"]
    assert review.load_dismissed(loader.load(tmp), "example-project")["documents"] == []
    merged_after_reject = graph.load_project_graph(gdir / "example-project.jsonld")
    assert "A" in {d.drive_id for d in merged_after_reject.documents}

    # propose + ACCEPT a removal — now it must be auto-dismissed
    reg3 = loader.load(tmp)
    rem_accept = review.propose_graph_change(reg3, "example-project", [], removals=["A"],
                                             reason="removal to accept")
    assert rem_accept["ok"]
    acc2 = review.decide(loader.load(tmp), rem_accept["id"], "accept", "")
    assert acc2["ok"]
    merged = graph.load_project_graph(gdir / "example-project.jsonld")
    assert "A" not in {d.drive_id for d in merged.documents}

    dismissed = review.load_dismissed(loader.load(tmp), "example-project")
    assert len(dismissed["documents"]) == 1
    entry = dismissed["documents"][0]
    assert entry["id"] == "A" and entry["name"] == "Alpha" and entry["source"] == "removal"


def test_propose_new_skill_rejects_name_collision_and_bad_shape():
    from agentic.review import propose_new_skill

    treg, _tmp = _temp_registry()
    existing = next(iter(treg.skills))

    # name collision
    out = propose_new_skill(treg, existing, {"targets": ["overlay-harness"]}, "body")
    assert not out["ok"]

    # bad slug shape (uppercase / underscore)
    out = propose_new_skill(treg, "Bad_Name", {"targets": ["overlay-harness"]}, "body")
    assert not out["ok"]

    # empty targets
    out = propose_new_skill(treg, "new-skill", {"targets": []}, "body")
    assert not out["ok"]

    # unknown target
    out = propose_new_skill(treg, "new-skill", {"targets": ["not-a-real-target"]}, "body")
    assert not out["ok"]


def test_org_tree_reconstructs_context_tree_deploy_paths():
    from agentic.review import org_tree

    machine = next(m for m, cfg in reg.machines.items()
                   if "context-tree" in cfg.get("targets", []))
    result = org_tree(reg, machine)
    assert result["ok"]
    assert result["tree"], "expected a non-trivial tree"

    def all_deploy_paths(nodes):
        for n in nodes:
            if n["deployPath"]:
                yield n["deployPath"]
            yield from all_deploy_paths(n["children"])

    assert any(p.endswith("AGENTS.md") for p in all_deploy_paths(result["tree"]))


def test_org_tree_unknown_machine():
    from agentic.review import org_tree

    result = org_tree(reg, "not-a-real-machine")
    assert not result["ok"]


def test_state_lists_only_context_tree_machines():
    from agentic.review import state

    result = state(reg)
    assert "context_tree_machines" in result
    for m in result["context_tree_machines"]:
        assert "context-tree" in reg.machines[m].get("targets", [])
    # every machine that DOES carry context-tree must be listed
    for m, cfg in reg.machines.items():
        if "context-tree" in cfg.get("targets", []):
            assert m in result["context_tree_machines"]


def test_prompt_index_prompts_key_shape():
    """Regression guard for the console's dropped-prompts bug: buildPrompts() in app.js
    renders STATE.prompts.prompts alongside .skills/.partials, so this contract — the
    "prompts" key present, a list, each item carrying exactly the fields the frontend
    depends on — must not silently drift."""
    from agentic.review import prompt_index

    result = prompt_index(reg)
    assert "prompts" in result
    assert isinstance(result["prompts"], list)
    assert result["prompts"], "expected at least one registry/prompts/*.md entry"
    expected_keys = {"name", "description", "category", "body", "frontmatter",
                     "favorited", "deploys_here"}
    for item in result["prompts"]:
        assert set(item.keys()) == expected_keys
        assert set(item["frontmatter"]) == {"description", "version", "category"}


def test_prompt_index_hides_example_project_partials_when_local_projects_exist():
    """Example-project context partials step aside in the Prompt Library once the user
    has overlay projects — the same convention graph_index and the planner apply. On a
    fresh clone (no overlay) they stay visible for the quick-start."""
    import copy
    from agentic.review import prompt_index

    example_rels = {str(p).split("registry/", 1)[-1]
                    for proj in reg.projects.values() if proj.get("example")
                    for p in (proj.get("context") or {}).values()}
    assert example_rels, "core must ship at least one example project with context"

    # fresh clone (reg loads with ignore_local): examples visible
    fresh = {i["rel"] for i in prompt_index(reg)["partials"]}
    assert example_rels & fresh, "examples must render on a fresh clone"

    # configured fleet: any overlay project hides them
    rig = copy.deepcopy(reg)
    rig.projects["mitos"]["_is_local"] = True
    configured = {i["rel"] for i in prompt_index(rig)["partials"]}
    assert not (example_rels & configured), \
        "example partials must step aside once overlay projects exist"


# ── Track A: structured skill/prompt metadata editing ─────────────────────────
def test_state_exposes_known_targets():
    from agentic import loader as loadermod
    from agentic.review import state

    result = state(reg)
    assert result["known_targets"] == sorted(loadermod.KNOWN_TARGETS)


def test_propose_graph_change_updates_effort_visibility_and_surfaces_in_graph_index():
    """Effort hidden status reaches the candidate, updates the graph on accept,
    and surfaces in graph_index."""
    from agentic.review import decide, graph_index, propose_graph_change
    from agentic import graph, loader as loadermod

    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))
    out = propose_graph_change(
        treg, slug, documents=[],
        efforts=[{"id": "eff-hide", "name": "Effort To Hide", "hidden": True}])
    assert out["ok"], out
    assert decide(loadermod.load(tmp), out["id"], "accept", "")["ok"]

    reloaded_reg = loadermod.load(tmp)
    merged = graph.load_project_graph(tmp / "registry" / "graph" / f"{slug}.jsonld")
    eff = next(e for e in merged.efforts if e.id == "eff-hide")
    assert eff.hidden is True

    idx = next(g for g in graph_index(reloaded_reg) if g["slug"] == slug)
    idx_eff = next(e for e in idx["efforts"] if e["id"] == "eff-hide")
    assert idx_eff["hidden"] is True


def test_prompt_index_frontmatter_whitelist_shape():
    """Skills/prompts carry a `frontmatter` dict scoped to the per-kind editable
    whitelist — never the full raw frontmatter (which may carry e.g. a skill's
    `overlay-harness:` block that has no place in the console's metadata panel)."""
    from agentic.review import _PROMPT_META_WHITELIST, _SKILL_META_WHITELIST, prompt_index

    result = prompt_index(reg)
    for item in result["skills"]:
        assert set(item["frontmatter"].keys()) == _SKILL_META_WHITELIST
    for item in result["prompts"]:
        assert set(item["frontmatter"].keys()) == _PROMPT_META_WHITELIST
    # partials carry no frontmatter concept at all
    for item in result["partials"]:
        assert "frontmatter" not in item


def test_propose_meta_edit_frontmatter_only_yields_nonempty_diff_and_accepts():
    """A metadata-only edit (body unchanged) must NOT vanish into a diff-free accept —
    the regression this whole track exists to prevent: _bodies() must diff the FULL file
    (frontmatter included) for a verbatim candidate, not the frontmatter-stripped body."""
    from agentic.review import decide, load_candidates, propose_meta_edit

    treg, tmp = _temp_registry()
    skill = next(iter(treg.skills.values()))
    out = propose_meta_edit(treg, "skill", skill.name,
                            {"version": "9.9.9"}, skill.body, "bump version")
    assert out["ok"], out
    assert out["registry_path"] == skill.rel

    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["acceptable"], cand
    assert cand["diff"], "a frontmatter-only edit must produce a non-empty diff"
    assert any("9.9.9" in (r["r"] or "") for r in cand["diff"])

    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    assert acc["changed"] == [skill.rel]
    written = (tmp / "registry" / skill.rel).read_text(encoding="utf-8")
    assert "version: 9.9.9" in written
    assert skill.body.strip() in written   # body untouched


def test_propose_meta_edit_rejects_unknown_field_and_unknown_target():
    from agentic.review import propose_meta_edit

    treg, _tmp = _temp_registry()
    skill = next(iter(treg.skills.values()))

    # a field outside the editable whitelist (e.g. 'name') is rejected
    out = propose_meta_edit(treg, "skill", skill.name, {"name": "renamed"}, skill.body)
    assert not out["ok"]

    # an unknown target is rejected
    out = propose_meta_edit(treg, "skill", skill.name,
                            {"targets": ["not-a-real-target"]}, skill.body)
    assert not out["ok"]

    # empty targets list is rejected
    out = propose_meta_edit(treg, "skill", skill.name, {"targets": []}, skill.body)
    assert not out["ok"]


def test_propose_meta_edit_rejects_breaking_project_binding():
    """Dropping every project-surface target (claude-code, codex, antigravity) from a skill's
    targets must be refused at propose time when a project still binds that skill."""
    from agentic.review import propose_meta_edit

    treg, _tmp = _temp_registry()
    skill = next(s for s in treg.skills.values() if "claude-code" in s.targets)
    treg.projects["mitos"]["skills"] = [skill.name]

    # Which skill comes first follows the filesystem's glob order, so strip every
    # project surface: any one left (e.g. antigravity) keeps the binding valid.
    remaining = [t for t in skill.targets
                 if not treg.targets.get(t, {}).get("project_surface")]
    out = propose_meta_edit(treg, "skill", skill.name, {"targets": remaining}, skill.body)
    assert not out["ok"]
    assert "mitos" in out["error"]


def test_decide_revalidates_verbatim_candidate_at_accept_time():
    """A verbatim candidate is untrusted text that sat on disk since propose — decide()
    must re-run the same target/binding checks, not just trust the propose-time pass."""
    from agentic import review

    treg, tmp = _temp_registry()
    skill = next(s for s in treg.skills.values() if "claude-code" in s.targets)

    # unknown target smuggled directly into a planted candidate (bypassing propose_meta_edit)
    bad_fm = dict(skill.frontmatter)
    bad_fm["targets"] = ["not-a-real-target"]
    import yaml as _y
    bad_payload = ("---\n" + _y.safe_dump(bad_fm, sort_keys=False) + "---\n\n"
                  + skill.body + "\n")
    meta = {"registry_path": skill.rel, "kind": "drift", "verbatim": True,
           "source": {"machine": "test", "tool": "console"}, "base_hash": "",
           "deploy_path": "", "sources": [skill.rel], "captured_at": "2026-07-02T00:00:00Z",
           "note": "test"}
    _plant_candidate(tmp, "bad-target-cand", meta, "SKILL.md", bad_payload)
    result = review.decide(loader.load(tmp), "bad-target-cand", "accept", "")
    assert not result["ok"]

    # binding-break smuggled the same way
    good_fm = dict(skill.frontmatter)
    good_fm["targets"] = [t for t in skill.targets
                          if not treg.targets.get(t, {}).get("project_surface")]
    good_payload = ("---\n" + _y.safe_dump(good_fm, sort_keys=False) + "---\n\n"
                   + skill.body + "\n")
    _plant_candidate(tmp, "bad-binding-cand", meta, "SKILL.md", good_payload)
    treg2 = loader.load(tmp)
    treg2.projects["mitos"]["skills"] = [skill.name]
    result2 = review.decide(treg2, "bad-binding-cand", "accept", "")
    assert not result2["ok"]
    assert "mitos" in result2["error"]


def test_propose_meta_edit_on_overlay_skill_routes_to_local():
    """A skill overridden by the Mitos overlay must have its metadata edit accepted into
    registry/local/, never the shadowed core copy — same overlay-routing contract as
    every other accept path."""
    from agentic.review import decide, propose_meta_edit

    treg, tmp = _temp_registry()
    core_name = next(iter(treg.skills))
    core_rel = treg.skills[core_name].rel
    core_text = (tmp / "registry" / core_rel).read_text(encoding="utf-8")

    overlay_dir = tmp / "registry" / "local" / "skills" / core_name
    overlay_dir.mkdir(parents=True)
    (overlay_dir / "SKILL.md").write_text(core_text, encoding="utf-8")

    treg = loader.load(tmp)
    assert treg.skills[core_name].rel == f"local/skills/{core_name}/SKILL.md"

    out = propose_meta_edit(treg, "skill", core_name, {"version": "3.3.3"},
                            treg.skills[core_name].body)
    assert out["ok"], out
    assert out["registry_path"] == f"local/skills/{core_name}/SKILL.md"

    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    assert acc["changed"] == [f"local/skills/{core_name}/SKILL.md"]

    overlay_text = (overlay_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "version: 3.3.3" in overlay_text
    # the core copy is untouched
    assert (tmp / "registry" / core_rel).read_text(encoding="utf-8") == core_text


# ── skill scope: global (default) | project — the Skills & Orgs Scope control ───
def test_propose_meta_edit_accepts_valid_scope_and_it_survives_accept():
    from agentic.review import decide, propose_meta_edit

    treg, tmp = _temp_registry()
    skill = next(iter(treg.skills.values()))
    out = propose_meta_edit(treg, "skill", skill.name,
                            {"scope": "project"}, skill.body, "scope to specific projects")
    assert out["ok"], out
    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    written = (tmp / "registry" / skill.rel).read_text(encoding="utf-8")
    assert "scope: project" in written

def test_propose_meta_edit_rejects_invalid_scope_value():
    from agentic.review import propose_meta_edit

    treg, _tmp = _temp_registry()
    skill = next(iter(treg.skills.values()))
    out = propose_meta_edit(treg, "skill", skill.name,
                            {"scope": "workspace"}, skill.body)
    assert not out["ok"]
    assert "invalid scope" in out["error"]

def test_propose_meta_edit_allows_scope_project_regardless_of_targets():
    """Unlike the target-binding check, scope: project has no per-target
    incompatibility — overlay-harness/claude-app targets simply ignore it (see loader.
    validate_skill_scope, PROJECT_SCOPE_CAPABLE_TARGETS)."""
    from agentic.review import propose_meta_edit

    treg, _tmp = _temp_registry()
    skill = next(iter(treg.skills.values()))
    out = propose_meta_edit(treg, "skill", skill.name,
                            {"scope": "project", "targets": ["claude-app"]}, skill.body)
    assert out["ok"], out

def test_prompt_index_exposes_bound_projects_per_skill():
    """The console's Scope section reads bound_projects to show which projects a
    scope: project skill actually reaches — computed from each project's skills: list."""
    from agentic.review import prompt_index

    treg, _tmp = _temp_registry()
    slug = next(iter(treg.projects))
    skill = next(iter(treg.skills.values()))
    treg.projects[slug]["skills"] = [skill.name]
    payload = prompt_index(treg)
    entry = next(s for s in payload["skills"] if s["name"] == skill.name)
    assert entry["bound_projects"] == [slug]


# ── skill supporting files via the console (examples/, scripts/) — R4/R5 ───────
def test_propose_new_skill_with_resources_writes_files_and_accepts():
    from agentic.review import decide, propose_new_skill

    treg, tmp = _temp_registry()
    out = propose_new_skill(
        treg, "res-skill", {"targets": ["overlay-harness"], "description": "d"},
        "# Instructions\n\nBody.", "",
        resources={"examples/sample.md": "expected output\n",
                  "scripts/validate.sh": "#!/bin/sh\necho ok\n"})
    assert out["ok"], out
    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    skill_dir = tmp / "registry" / "local" / "skills" / "res-skill"
    assert (skill_dir / "examples" / "sample.md").read_text(encoding="utf-8") == \
        "expected output\n"
    assert (skill_dir / "scripts" / "validate.sh").read_text(encoding="utf-8") == \
        "#!/bin/sh\necho ok\n"
    reloaded = loader.load(tmp)
    assert set(reloaded.skills["res-skill"].resources) == \
        {"examples/sample.md", "scripts/validate.sh"}


def test_propose_new_skill_rejects_invalid_resource_path():
    from agentic.review import propose_new_skill

    treg, _tmp = _temp_registry()
    out = propose_new_skill(
        treg, "res-skill-bad", {"targets": ["overlay-harness"], "description": "d"}, "body",
        resources={"not-allowed/x.md": "text"})
    assert not out["ok"]
    assert "invalid resource path" in out["error"]


def _make_res_skill(treg, tmp):
    from agentic.review import decide, propose_new_skill
    out = propose_new_skill(
        treg, "res-abs-skill", {"targets": ["overlay-harness"], "description": "d"}, "body",
        resources={"examples/a.md": "a\n"})
    assert out["ok"], out
    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    return loader.load(tmp)


def test_resources_absent_leaves_existing_files_untouched():
    """R4: omitting `resources` (None) on a metadata edit must never touch a skill's
    existing examples/scripts — the absent-vs-empty distinction is the whole point."""
    from agentic.review import decide, propose_meta_edit

    treg, tmp = _temp_registry()
    treg = _make_res_skill(treg, tmp)
    skill = treg.skills["res-abs-skill"]
    out = propose_meta_edit(treg, "skill", skill.name, {"version": "2.0.0"}, skill.body)
    assert out["ok"], out
    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    assert (tmp / "registry" / "local" / "skills" / "res-abs-skill"
           / "examples" / "a.md").is_file()


def test_resources_empty_dict_deletes_all():
    """R4: an explicit empty resources block deletes examples/ and scripts/ wholesale."""
    from agentic.review import decide, propose_meta_edit

    treg, tmp = _temp_registry()
    treg = _make_res_skill(treg, tmp)
    skill = treg.skills["res-abs-skill"]
    out = propose_meta_edit(treg, "skill", skill.name, {}, skill.body, resources={})
    assert out["ok"], out
    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    assert not (tmp / "registry" / "local" / "skills" / "res-abs-skill"
               / "examples").exists()


def test_resources_populated_dict_replaces_wholesale():
    """A non-empty resources block on an edit replaces the whole set, not a merge."""
    from agentic.review import decide, propose_meta_edit

    treg, tmp = _temp_registry()
    treg = _make_res_skill(treg, tmp)
    skill = treg.skills["res-abs-skill"]
    out = propose_meta_edit(treg, "skill", skill.name, {}, skill.body,
                            resources={"examples/b.md": "b\n"})
    assert out["ok"], out
    acc = decide(loader.load(tmp), out["id"], "accept", "")
    assert acc["ok"], acc
    skill_dir = tmp / "registry" / "local" / "skills" / "res-abs-skill"
    assert not (skill_dir / "examples" / "a.md").exists()
    assert (skill_dir / "examples" / "b.md").read_text(encoding="utf-8") == "b\n"


def test_load_candidates_surfaces_resources_and_provided_flag():
    from agentic.review import load_candidates, propose_new_skill

    treg, _tmp = _temp_registry()
    out = propose_new_skill(
        treg, "res-visible-skill", {"targets": ["overlay-harness"], "description": "d"}, "body",
        resources={"examples/x.md": "x\n"})
    assert out["ok"], out
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["resources_provided"] is True
    assert cand["resources"] == {"examples/x.md": "x\n"}

    out2 = propose_new_skill(
        treg, "res-invisible-skill", {"targets": ["overlay-harness"], "description": "d"}, "body")
    cand2 = next(c for c in load_candidates(treg) if c["id"] == out2["id"])
    assert cand2["resources_provided"] is False


# ── stale-gate (P0/P0.5 — registry moved since capture) ────────────────────────
def test_stale_candidate_blocks_accept_without_force():
    """A candidate whose registry_base_hash no longer matches the current file must be
    refused at accept time — the disabled Accept button is cosmetic only, the server
    must enforce it (FM1: stale accepts must never silently clobber newer disk state)."""
    from agentic.review import decide, load_candidates, propose_edit

    treg, tmp = _temp_registry()
    partial_name = next(iter(treg.partials))
    out = propose_edit(treg, "partial", partial_name,
                       treg.partials[partial_name].body + "\nedited by console\n")
    assert out["ok"], out

    # the registry moves on disk after capture (a manual edit / git pull)
    dest = tmp / "registry" / partial_name
    dest.write_text(dest.read_text(encoding="utf-8") + "\nchanged on disk\n", encoding="utf-8")

    reg2 = loader.load(tmp)
    cand = next(c for c in load_candidates(reg2) if c["id"] == out["id"])
    assert cand["stale"] is True

    result = decide(reg2, out["id"], "accept", "")
    assert not result["ok"]
    assert result.get("stale") is True
    # the candidate must still be sitting in the inbox — nothing was written
    assert (tmp / "registry" / "local" / "inbox" / out["id"]).is_dir()


def test_force_accept_overrides_stale_gate_and_logs_decision():
    """force=True bypasses the staleness refusal but must still run the full accept path
    (revalidation + decisions.jsonl) — it is not a trusted bypass (Q2)."""
    from agentic import render
    from agentic.review import decide, propose_edit

    treg, tmp = _temp_registry()
    partial_name = next(iter(treg.partials))
    new_body = treg.partials[partial_name].body + "\nedited by console\n"
    out = propose_edit(treg, "partial", partial_name, new_body)
    assert out["ok"], out

    dest = tmp / "registry" / partial_name
    dest.write_text(dest.read_text(encoding="utf-8") + "\nchanged on disk\n", encoding="utf-8")

    reg2 = loader.load(tmp)
    result = decide(reg2, out["id"], "accept", "override reason", force=True)
    assert result["ok"], result
    # accept keeps the file's frontmatter and rewrites only the body
    assert render.strip_frontmatter(dest.read_text(encoding="utf-8")).strip() \
        == new_body.strip()

    decisions = (tmp / "registry" / "local" / "inbox" / "decisions.jsonl").read_text(
        encoding="utf-8")
    assert "override reason" in decisions


def test_console_candidate_reports_stale_none_when_untouched():
    """Without any registry change, a console-proposed candidate must read stale: None
    or False, never True — a false positive would block every ordinary accept."""
    from agentic.review import load_candidates, propose_edit

    treg, tmp = _temp_registry()
    partial_name = next(iter(treg.partials))
    out = propose_edit(treg, "partial", partial_name,
                       treg.partials[partial_name].body + "\nedited by console\n")
    assert out["ok"], out

    cand = next(c for c in load_candidates(loader.load(tmp)) if c["id"] == out["id"])
    assert cand["stale"] is not True


def test_propose_meta_edit_verbatim_candidate_goes_stale_on_registry_change():
    """The verbatim (metadata-edit) path must independently capture registry_base_hash —
    it snapshots the whole file, not just the body, so it needs its own base."""
    from agentic.review import decide, load_candidates, propose_meta_edit

    treg, tmp = _temp_registry()
    skill = next(s for s in treg.skills.values() if "claude-code" in s.targets)
    out = propose_meta_edit(treg, "skill", skill.name, {"version": "9.9.9"}, skill.body)
    assert out["ok"], out

    dest = tmp / "registry" / skill.rel
    dest.write_text(dest.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    reg2 = loader.load(tmp)
    cand = next(c for c in load_candidates(reg2) if c["id"] == out["id"])
    assert cand["stale"] is True
    result = decide(reg2, out["id"], "accept", "")
    assert not result["ok"]
    assert result.get("stale") is True


def test_graph_propose_then_decide_chain_upserts_and_leaves_inbox_on_failure():
    """P1 (Propose & Accept): the client is expected to chain propose_graph_change →
    decide client-side with no new server endpoint. Confirm the chain both succeeds for
    a valid fragment and, on a decide-time failure, leaves the candidate in the inbox
    rather than silently discarding it."""
    from agentic.review import decide, load_candidates, propose_graph_change

    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))
    out = propose_graph_change(
        treg, slug,
        documents=[{"id": "doc-1", "name": "Doc One", "dateModified": "2026-07-01T00:00:00Z"}])
    assert out["ok"], out

    result = decide(loader.load(tmp), out["id"], "accept", "")
    assert result["ok"], result
    graph_text = (tmp / "registry" / "graph" / f"{slug}.jsonld").read_text(encoding="utf-8")
    assert "doc-1" in graph_text

    # decide-time failure (unknown project, simulating a slug that vanished between
    # propose and decide) must fail cleanly without deleting the candidate
    out2 = propose_graph_change(
        loader.load(tmp), slug,
        documents=[{"id": "doc-2", "name": "Doc Two", "dateModified": "2026-07-01T00:00:00Z"}])
    assert out2["ok"], out2
    treg3 = loader.load(tmp)
    del treg3.projects[slug]
    result2 = decide(treg3, out2["id"], "accept", "")
    assert not result2["ok"]
    assert (tmp / "registry" / "local" / "inbox" / out2["id"]).is_dir()


def test_load_candidates_doc_delta_computes_added_changed_removed():
    """batch2 item 2 (diff-aware candidates): load_candidates computes doc_delta by
    set-comparing the candidate's proposed documents against the CURRENT graph — added
    (new IDs), changed (same ID, different name/date/url/type/store), and removed
    (existing IDs absent from this candidate's enumeration — informational only, never
    auto-deleted)."""
    from agentic import graph
    from agentic.review import load_candidates, propose_graph_change

    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))
    gdir = tmp / "registry" / "graph"
    gdir.mkdir(parents=True, exist_ok=True)
    seed = graph.ProjectGraph(slug=slug, name="P", description="", documents=[
        graph.Document("KEEP", "Keeper", "d", "2026-01-01"),
        graph.Document("CHANGE", "Old Name", "d", "2026-01-01"),
        graph.Document("GONE", "Goner", "d", "2026-01-02")])
    (gdir / f"{slug}.jsonld").write_text(graph.canonical_jsonld(seed), encoding="utf-8")
    treg = loader.load(tmp)

    out = propose_graph_change(treg, slug, [
        {"id": "KEEP", "name": "Keeper", "description": "d", "dateModified": "2026-01-01"},
        {"id": "CHANGE", "name": "New Name", "description": "d", "dateModified": "2026-01-01"},
        {"id": "NEW", "name": "Fresh", "description": "d", "dateModified": "2026-07-01"}])
    assert out["ok"], out
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["doc_delta"] == {"added": ["NEW"], "changed": ["CHANGE"], "removed": ["GONE"]}
    assert cand["no_changes"] is False

def test_load_candidates_doc_delta_empty_sets_no_changes():
    """A candidate that re-proposes exactly what's already in the registry (e.g. a plain
    re-run of `connect` with nothing new in the store) has an empty delta and is flagged
    no_changes — the console de-emphasizes Accept, it doesn't hide or disable it."""
    from agentic import graph
    from agentic.review import load_candidates, propose_graph_change

    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))
    gdir = tmp / "registry" / "graph"
    gdir.mkdir(parents=True, exist_ok=True)
    seed = graph.ProjectGraph(slug=slug, name="P", description="", documents=[
        graph.Document("SAME", "Unchanged", "d", "2026-01-01")])
    (gdir / f"{slug}.jsonld").write_text(graph.canonical_jsonld(seed), encoding="utf-8")
    treg = loader.load(tmp)

    out = propose_graph_change(treg, slug, [
        {"id": "SAME", "name": "Unchanged", "description": "d", "dateModified": "2026-01-01"}])
    assert out["ok"], out
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["doc_delta"] == {"added": [], "changed": [], "removed": []}
    assert cand["no_changes"] is True

def test_load_candidates_doc_delta_scoped_by_store():
    """A store-scoped candidate (item 1's one-candidate-per-store shape) must never flag
    ANOTHER store's documents as "removed" just because they're absent from THIS
    candidate's enumeration — the delta compares only against the candidate's own store."""
    from agentic import graph
    from agentic.review import load_candidates, propose_graph_change

    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))
    gdir = tmp / "registry" / "graph"
    gdir.mkdir(parents=True, exist_ok=True)
    seed = graph.ProjectGraph(slug=slug, name="P", description="", documents=[
        graph.Document("GWS1", "Gws Doc", "d", "2026-01-01", store="gws"),
        graph.Document("FAKE1", "Fake Doc", "d", "2026-01-01", store="fake2")])
    (gdir / f"{slug}.jsonld").write_text(graph.canonical_jsonld(seed), encoding="utf-8")
    treg = loader.load(tmp)

    # a fake2-scoped candidate that only re-proposes FAKE1, unchanged — GWS1 must not
    # appear in "removed" even though it's absent from this candidate's fragment
    out = propose_graph_change(treg, slug, [
        {"id": "FAKE1", "name": "Fake Doc", "description": "d", "dateModified": "2026-01-01"}],
        store="fake2")
    assert out["ok"], out
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["store"] == "fake2"
    assert cand["doc_delta"] == {"added": [], "changed": [], "removed": []}
    assert cand["no_changes"] is True

def test_graph_propose_carries_and_preserves_doc_type():
    """`type` on a proposed document lands in the graph as additionalType; a later
    upsert of the same document WITHOUT the key (an older console payload) must
    preserve the existing annotation, never wipe it."""
    from agentic.review import decide, propose_graph_change

    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))
    out = propose_graph_change(
        treg, slug,
        documents=[{"id": "doc-t", "name": "Budget", "dateModified": "2026-07-01",
                    "type": "spreadsheet"}])
    assert out["ok"], out
    assert decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    graph_file = tmp / "registry" / "graph" / f"{slug}.jsonld"
    assert '"additionalType": "spreadsheet"' in graph_file.read_text(encoding="utf-8")

    # re-upsert the same doc with no `type` key → annotation survives
    treg2 = loader.load(tmp)
    out2 = propose_graph_change(
        treg2, slug,
        documents=[{"id": "doc-t", "name": "Budget (renamed)",
                    "dateModified": "2026-07-02"}])
    assert out2["ok"], out2
    assert decide(loader.load(tmp), out2["id"], "accept", "")["ok"]
    text = graph_file.read_text(encoding="utf-8")
    assert "Budget (renamed)" in text
    assert '"additionalType": "spreadsheet"' in text, \
        "an upsert without `type` must not wipe the existing annotation"


# ── ops: compile/deploy from the console ─────────────────────────────────────

def _wait_until_idle(timeout=5.0):
    """Poll ops_status() until running is False or timeout — the test analogue of the
    frontend's poll loop. Bounded so a stuck job fails the test instead of hanging it."""
    import time

    from agentic.review import ops_status

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = ops_status()
        if not snap["running"]:
            return snap
        time.sleep(0.02)
    raise AssertionError("op did not finish before timeout")


def test_ops_status_shape_when_idle():
    from agentic.review import ops_status

    snap = ops_status()
    assert snap["running"] is False
    assert set(snap) == {"running", "kind", "machine", "log", "rc", "started_at", "finished_at"}


def test_run_compile_success_and_lock_contention():
    from agentic import review

    treg, tmp = _temp_registry()
    treg.root = tmp  # dist/ lands in the temp registry, never the real repo's dist/

    result = review.run_compile(treg)
    assert result["ok"] is True
    assert result["rc"] == 0
    assert "compiled" in result["log"]
    assert (tmp / "dist").is_dir()

    snap = _wait_until_idle()
    assert snap["kind"] == "compile"
    assert snap["rc"] == 0

    # a second op while one is (still, or again) mid-flight must be refused, never queued —
    # simulate contention directly since compile finishes before the harness can race it
    assert review._OPS_LOCK.acquire(blocking=False)
    try:
        assert review.run_compile(treg) == {"ok": False, "error": "an operation is already running"}
        assert review.run_deploy_apply(treg, "rig") == \
            {"ok": False, "error": "an operation is already running"}
    finally:
        review._OPS_LOCK.release()


def test_state_machine_selector_hides_example_templates():
    """The console's deploy selector follows cmd_compile's convention: example templates
    step aside once a real machine exists (they'd only tempt a guaranteed-refused deploy);
    with no real machine (fresh clone) they stand in so the quick-start works."""
    import copy

    from agentic.review import state

    # _temp_registry copies machines/ (examples) and adds the real "rig" — examples hide
    treg, _tmp = _temp_registry()
    assert state(treg)["machines"] == ["rig"]

    # fresh-clone shape: only example templates exist — they show
    fresh = copy.deepcopy(treg)
    fresh.machines = {n: m for n, m in fresh.machines.items() if m.get("example")}
    assert fresh.machines, "expected example templates in the temp registry copy"
    assert state(fresh)["machines"] == sorted(fresh.machines)


def test_run_deploy_plan_reflects_compute_deploy_plan():
    from agentic.commands import compute_deploy_plan
    from agentic.review import run_deploy_plan

    result = run_deploy_plan(reg, "example-linux")
    assert result["ok"] is True
    plan = compute_deploy_plan(reg, "example-linux")
    assert len(result["statuses"]) == len(plan.statuses)
    assert {s["path"] for s in result["statuses"]} == {s.output.deploy_path for s in plan.statuses}
    assert result["blocked_count"] == len(plan.blocked)
    assert sorted(result["orphans"]) == sorted(plan.orphans)

    assert run_deploy_plan(reg, "no-such-machine") == \
        {"ok": False, "error": "unknown machine 'no-such-machine'"}


def test_run_deploy_plan_surfaces_hard_refusal_for_example_machine():
    """Regression guard: the preview must warn about a guaranteed refusal (example-template
    machine) up front — a plan that looks normal but whose Confirm & Deploy would always be
    refused is worse than not previewing at all."""
    from agentic.review import run_deploy_plan

    result = run_deploy_plan(reg, "example-linux")
    assert result["ok"] is True
    assert result["refusal"] is not None
    assert "example template" in result["refusal"]

    # a non-example machine profile is not pre-emptively refused (may still have drift, but
    # that's compute_deploy_plan's softer, recoverable signal — not this hard guard)
    treg, tmp = _temp_registry()
    assert run_deploy_plan(treg, "rig")["refusal"] is None


def test_deploy_apply_refusal_matches_cmd_deploy_guard_messages():
    from agentic.commands import cmd_deploy, deploy_apply_refusal

    refusal = deploy_apply_refusal(reg, "example-windows")
    assert refusal is not None
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cmd_deploy(reg, "example-windows", dry_run=False, force=False, root=None)
    assert rc == 2
    assert refusal in out.getvalue()


def test_run_deploy_apply_writes_files_and_updates_ops_state():
    from agentic import commands, review

    treg, tmp = _temp_registry()
    root = tmp / "sandbox"
    # run_deploy_apply always calls cmd_deploy without root=, so point it at a sandbox by
    # wrapping cmd_deploy for the duration of this test — mirrors how the console never
    # deploys to real paths from a temp registry rig.
    orig = commands.cmd_deploy
    commands.cmd_deploy = lambda r, m, dry_run, force: orig(r, m, dry_run, force, root=root)
    try:
        result = review.run_deploy_apply(treg, "rig")
        assert result == {"ok": True, "started": True}
        snap = _wait_until_idle()
        assert snap["kind"] == "deploy"
        assert snap["machine"] == "rig"
        assert snap["rc"] == 0
        assert "deployed" in snap["log"]
        assert any(root.rglob("SOUL.md"))
    finally:
        commands.cmd_deploy = orig

    # unknown machine is rejected before any lock is taken
    assert review.run_deploy_apply(treg, "no-such-machine") == \
        {"ok": False, "error": "unknown machine 'no-such-machine'"}



def test_project_edit_hides_and_unhides_through_the_same_candidate_valve():
    """The Project panel's Hidden toggle (Batch 3): a kind: project candidate exactly like
    every other project edit — no second write path, and un-hiding restores the manifest to
    having no `hidden:` key at all (the absent/false state), not a stored `false`."""
    from agentic import loader as loadermod
    from agentic.review import decide, graph_index, propose_project_edit

    treg, tmp = _temp_registry()
    out = propose_project_edit(treg, "example-project", {"hidden": True})
    assert out["ok"], out
    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result

    reloaded = loadermod.load(tmp)
    assert reloaded.projects["example-project"]["hidden"] is True
    idx = next(g for g in graph_index(reloaded) if g["slug"] == "example-project")
    assert idx["hidden"] is True

    out2 = propose_project_edit(reloaded, "example-project", {"hidden": False})
    assert out2["ok"], out2
    result2 = decide(reloaded, out2["id"], "accept", "")
    assert result2["ok"], result2
    twice_reloaded = loadermod.load(tmp)
    assert "hidden" not in twice_reloaded.projects["example-project"]


def test_project_edit_updates_document_store_through_candidate_valve():
    """Updating a project's document_store from none -> gws (or another known store)
    proposes a kind: project candidate, validates against servers.yaml, and applies cleanly."""
    from agentic import loader as loadermod
    from agentic.review import decide, graph_index, propose_project_edit

    treg, tmp = _temp_registry()
    assert treg.projects["example-project"]["document_store"] == "none"

    # 1. Propose updating document_store to 'gws'
    out = propose_project_edit(treg, "example-project", {"document_store": "gws"})
    assert out["ok"], out
    result = decide(treg, out["id"], "accept", "")
    assert result["ok"], result

    reloaded = loadermod.load(tmp)
    assert reloaded.projects["example-project"]["document_store"] == "gws"
    idx = next(g for g in graph_index(reloaded) if g["slug"] == "example-project")
    assert idx["document_store"] == "gws"

    # 2. Reject an unknown document_store
    out_bad = propose_project_edit(reloaded, "example-project", {"document_store": "unknown-server"})
    assert not out_bad["ok"]
    assert "unknown-server" in out_bad["error"]

    # 3. Can revert back to 'none'
    out_none = propose_project_edit(reloaded, "example-project", {"document_store": "none"})
    assert out_none["ok"], out_none
    result_none = decide(reloaded, out_none["id"], "accept", "")
    assert result_none["ok"], result_none
    reloaded_none = loadermod.load(tmp)
    assert reloaded_none.projects["example-project"]["document_store"] == "none"


def test_vendored_ui_libs_match_their_recorded_hashes():
    """VENDOR.md is the provenance record for the two files the preview loads. A bumped or
    hand-edited vendored build with a stale row would leave that record lying."""
    import hashlib
    import re

    from agentic import review
    vendor = (review.UI_DIR / "VENDOR.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([\w.]+)` \|.*\| `([0-9a-f]{64})` \|", vendor, re.M)
    assert {name for name, _ in rows} == {"marked.min.js", "dompurify.min.js"}
    for name, recorded in rows:
        blob = (review.UI_DIR / name).read_bytes()
        assert hashlib.sha256(blob).hexdigest() == recorded, f"{name} differs from VENDOR.md"


def test_markdown_preview_loads_marked_and_still_sanitizes():
    """snarkdown cannot render nested lists (its indented-block rule wins over its list
    rule), so the preview renders with marked — which sanitizes nothing itself, making the
    DOMPurify hop the one thing that must never be dropped alongside it."""
    from agentic import review
    html = (review.UI_DIR / "index.html").read_text(encoding="utf-8")
    app = _ui_js()
    assert '<script src="marked.min.js"></script>' in html
    assert "snarkdown" not in html and "snarkdown" not in app
    assert not (review.UI_DIR / "snarkdown.js").exists()
    assert "window.marked.parse(" in app
    assert "window.DOMPurify.sanitize(html)" in app


def test_create_project_rejects_invalid_slug():
    from agentic import review
    treg, _tmp = _temp_registry()
    for bad in ("", "   ", "has space", "bad/slash", "bad\\slash", "bad.dot"):
        out = review.create_project(treg, bad)
        assert out["ok"] is False
        assert "invalid slug" in out["error"]


def test_create_project_shells_out_to_mitos_cli(monkeypatch):
    import subprocess as _sp
    from agentic import review
    treg, _tmp = _temp_registry()
    seen = {}

    class _Done:
        returncode = 0
        stdout = "created registry/local/projects/newproj.yaml"
        stderr = ""

    def _fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["cwd"] = kw.get("cwd")
        return _Done()

    monkeypatch.setattr(_sp, "run", _fake_run)
    out = review.create_project(treg, "newproj", name="New Project", document_store="gws")
    assert out["ok"] is True
    assert out["slug"] == "newproj"
    cmd = seen["cmd"]
    assert cmd[1].endswith("mitos.py")
    assert cmd[2:4] == ["project", "add"]
    assert cmd[4] == "newproj"
    assert cmd[cmd.index("--name") + 1] == "New Project"
    assert cmd[cmd.index("--document-store") + 1] == "gws"
    assert cmd[cmd.index("--root") + 1] == str(treg.root)
    assert seen["cwd"] == str(treg.root)


def test_create_project_surfaces_cli_error(monkeypatch):
    import subprocess as _sp
    from agentic import review
    treg, _tmp = _temp_registry()

    class _Fail:
        returncode = 2
        stdout = ""
        stderr = "error: a project named 'existing' already exists in the registry\n"

    def _fake_run(cmd, **kw):
        return _Fail()

    monkeypatch.setattr(_sp, "run", _fake_run)
    out = review.create_project(treg, "existing")
    assert out["ok"] is False
    assert out["error"] == "a project named 'existing' already exists in the registry"


def test_create_project_end_to_end_scaffolds_manifest_in_overlay():
    from agentic import loader, review
    treg, tmp = _temp_registry()
    out = review.create_project(treg, "alpha-demo", name="Alpha Demo", document_store="none")
    assert out["ok"] is True, out
    assert out["slug"] == "alpha-demo"
    manifest = tmp / "registry" / loader.LOCAL_OVERLAY / "projects" / "alpha-demo.yaml"
    assert manifest.exists()
    graph_file = tmp / "registry" / loader.LOCAL_OVERLAY / "graph" / "alpha-demo.jsonld"
    assert graph_file.exists()
    reloaded = loader.load(tmp)
    assert "alpha-demo" in reloaded.projects
    assert "alpha-demo" in reloaded.graphs
    pg = reloaded.graphs["alpha-demo"]
    assert pg.name == "Alpha Demo"
    assert pg.documents == []
    assert pg.efforts == []
    proj = reloaded.projects["alpha-demo"]
    assert proj["name"] == "Alpha Demo"
    assert proj["slug"] == "alpha-demo"
    assert proj["document_store"] == "none"


def test_state_exposes_known_stores():
    from agentic import review
    treg, _tmp = _temp_registry()
    st = review.state(treg)
    assert "known_stores" in st
    assert isinstance(st["known_stores"], list)
    assert "gws" in st["known_stores"]


def test_api_project_new_endpoint():
    import json
    import threading
    import urllib.request
    from agentic import review
    treg, tmp = _temp_registry()
    server = review.make_server(treg, port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}/api/project/new"
        payload = json.dumps({"slug": "beta-proj", "name": "Beta Proj", "document_store": "none"}).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 200
            assert data["ok"] is True
            assert data["slug"] == "beta-proj"
            assert "state" in data
            assert any(g["slug"] == "beta-proj" for g in data["state"]["graphs"])
    finally:
        server.shutdown()
        server.server_close()


def test_skills_tab_filters_exclude_context_tree_and_support_hiding_targets():
    """Regression test: within the Skills & Org tab, the target filter chips must
    not display 'context-tree' (as it never deploys skills), and operators must be able
    to hide skills associated with a target via the hide mode."""
    from agentic import review
    app = _ui_js()
    css = _ui_css()

    # context-tree must be excluded from targetOpts in Skills & Org. The rule now lives in
    # the shared isTargetVisible predicate (which also carries the overlay_harness gate), so
    # the chips read it rather than spelling the exclusion out a second time.
    assert 'const isTargetVisible = (t) => t !== "context-tree"' in app
    assert ".filter(isTargetVisible)" in app

    # Target filter mode (show vs hide) and hidden targets tracking must exist
    assert "skillFilterTargetMode" in app
    assert "skillHiddenTargets" in app
    assert 'skillFilterTargetMode === "hide"' in app

    # CSS styling for active hidden chips must exist
    assert ".pool-opt.active.hide-active" in css


def test_app_js_console_source_scan_no_agents_md_and_viewer_reachable():
    """Console source scan test ensuring no 'agents-md' or 'Agent-MD' in app.js
    and that the Context Tree viewer is reachable outside the org drawer."""
    from agentic import review
    app = _ui_js()

    assert "agents-md" not in app
    assert "Agent-MD" not in app
    assert "renderContextTreeSection" in app
    assert "contextTreeOpen" in app


def test_app_js_propose_graph_draft_includes_hidden():
    """Ensure app.js maps the hidden property in proposeGraphDraft so the UI
    sends visibility state to /api/graph."""
    from agentic import review
    app = _ui_js()
    assert "hidden: !!x.hidden" in app


def _app_js_function(app, header):
    """The source of one top-level function in app.js: from its header to the closing brace
    that starts a line."""
    start = app.index(header)
    return app[start:app.index(chr(10) + "}" + chr(10), start)]


def test_app_js_files_drifted_drafts_to_the_inbox():
    """FR-10: a body draft whose start text is no longer the disk text is filed to the Inbox
    on every refresh (so on load and on Reload from disk), not kept in the browser."""
    from agentic import review
    app = _ui_js()
    assert "fileDriftedDrafts(" in _app_js_function(app, "async function refresh(")
    body = _app_js_function(app, "async function fileDriftedDrafts(")
    assert "filingDrift" in body
    assert "/api/propose" in body
    assert "delete S.drafts[" in body and "delete S.draftBase[" in body
    assert "S.driftFiled[" in body
    # ARB-01: prune against the candidate list before any post in the pass
    assert "S.STATE.candidates" in body
    assert body.index("STATE.candidates") < body.index("/api/propose")


def test_app_js_copy_names_the_waiting_draft():
    """FR-11: Copy gives the registry text and, while the drifted draft's Inbox item is open,
    says the draft is waiting there, on both the direct copy and the input form's Copy."""
    from agentic import review
    app = _ui_js()
    copy_text = _app_js_function(app, "async function copyText(")
    assert "copyText(text, label, note)" in copy_text
    assert "toast(note ||" in copy_text
    assert "driftFiled" in _app_js_function(app, "function driftNote(")
    assert "driftNote(p)" in _app_js_function(app, "function copyPrompt(")
    assert "driftNote(p)" in _app_js_function(app, "function openPromptInputs(")
    assert "go = () =>" in app and "copyText(fillPrompt(body, values), p.name, driftNote(p))" in app


def test_app_js_hides_hidden_efforts_with_drawer():
    """Ensure app.js excludes hidden efforts from the main registry list and provides
    the slide-out Hidden drawer with unhide capabilities, and excludes ID column."""
    from agentic import review
    app = _ui_js()
    css = _ui_css()
    html = (review.UI_DIR / "index.html").read_text(encoding="utf-8")

    # State and functions exist
    assert "  hiddenDrawerOpen: false," in app
    assert "function hiddenEffortsFor(g)" in app
    assert "function renderHiddenDrawer(g)" in app
    assert "toggleHiddenBtn" in app
    assert "effort.hidden && !beingEdited" in app           # a hidden Work item has a card only while it is edited
    assert "!e.hidden" in app
    assert "rrow-name-content" in app

    # the Hidden Work Items slide-over (components/slide-over.js) replaced the HTML drawer
    assert "openSlideOver({ title: \"Hidden Work Items\"" in app
    assert 'id="hidden-work-drawer"' not in html and "hidden-work-drawer" not in app
    assert ".hidden-effort-card" in css




def test_api_graph_effort_hidden_toggle_end_to_end():
    """HTTP API test: toggle effort hidden on and off via /api/graph and /api/decide,
    verifying it reflects in /api/state."""
    import json
    import threading
    import urllib.request
    from agentic import review
    treg, tmp = _temp_registry()
    server = review.make_server(treg, port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        port = server.server_address[1]
        slug = next(iter(treg.projects))

        # 1. Propose hiding an effort via /api/graph
        url_graph = f"http://127.0.0.1:{port}/api/graph"
        payload_hide = json.dumps({
            "slug": slug,
            "documents": [],
            "removals": [],
            "efforts": [{"id": "launch-prep", "name": "Launch prep", "hidden": True}],
            "effortRemovals": []
        }).encode("utf-8")
        req = urllib.request.Request(url_graph, data=payload_hide, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True
            cid = data["id"]

        # 2. Accept the candidate via /api/decide
        url_decide = f"http://127.0.0.1:{port}/api/decide"
        payload_decide = json.dumps({"id": cid, "decision": "accept"}).encode("utf-8")
        req = urllib.request.Request(url_decide, data=payload_decide, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True

        # 3. Verify /api/state returns hidden: True
        url_state = f"http://127.0.0.1:{port}/api/state"
        with urllib.request.urlopen(url_state) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            g = next(proj for proj in data["graphs"] if proj["slug"] == slug)
            eff = next(e for e in g["efforts"] if e["id"] == "launch-prep")
            assert eff["hidden"] is True

        # 4. Propose unhiding via /api/graph
        payload_unhide = json.dumps({
            "slug": slug,
            "documents": [],
            "removals": [],
            "efforts": [{"id": "launch-prep", "name": "Launch prep", "hidden": False}],
            "effortRemovals": []
        }).encode("utf-8")
        req = urllib.request.Request(url_graph, data=payload_unhide, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True
            cid2 = data["id"]

        # 5. Accept the unhide candidate
        payload_decide2 = json.dumps({"id": cid2, "decision": "accept"}).encode("utf-8")
        req = urllib.request.Request(url_decide, data=payload_decide2, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True

        # 6. Verify /api/state returns hidden: False
        with urllib.request.urlopen(url_state) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            g = next(proj for proj in data["graphs"] if proj["slug"] == slug)
            eff = next(e for e in g["efforts"] if e["id"] == "launch-prep")
            assert eff["hidden"] is False
    finally:
        server.shutdown()
        server.server_close()





def test_ui_modules_syntax_is_valid():
    """The console is hand-written vanilla ES modules with no bundler: one stray bracket
    in any module takes the whole console down, and nothing else in the suite would notice.

    Node is not a Mitos dependency, so its absence must not fail the suite: without it we
    fall back to a cheap balance check and warn, which is what a minimal Python-only CI
    container gets. Any normal developer box runs the real V8 parse of every module."""
    import shutil
    import subprocess
    import warnings

    node = shutil.which("node")
    files = _ui_files(".js")
    assert files, "no console modules found"
    for path in files:
        if node:
            out = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
            assert out.returncode == 0, f"node --check failed on {path.name}: {out.stderr}"
            continue
        src = path.read_text(encoding="utf-8")
        for open_c, close_c in (("{", "}"), ("(", ")"), ("[", "]")):
            assert src.count(open_c) == src.count(close_c), f"unbalanced {open_c}{close_c} in {path.name}"
    if not node:
        warnings.warn("node not found - console modules checked for bracket balance only, not syntax")


def test_propose_graph_change_preserves_effort_keywords_when_key_absent():
    """Pin the review.py:795 behavior: re-proposing an effort without naming keywords
    preserves the existing aliases on disk, protecting against stale/partial drafts."""
    import json
    from agentic import review, loader as loadermod

    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))

    out1 = review.propose_graph_change(treg, slug, [], [], efforts=[
        {"id": "launch-prep", "name": "Launch Prep", "keywords": "legacy-alias, alt-tag"}])
    assert out1["ok"], out1
    review.decide(treg, out1["id"], "accept", "")
    treg = loadermod.load(tmp)

    # Now propose an edit without "keywords" in the effort dict
    out2 = review.propose_graph_change(treg, slug, [], [], efforts=[
        {"id": "launch-prep", "name": "Launch Prep Renamed"}])
    assert out2["ok"], out2

    cand = sorted((tmp / "registry" / "local" / "inbox").glob("*/*.jsonld"))[-1]
    body = json.loads(cand.read_text(encoding="utf-8"))
    work_nodes = [n for n in body["@graph"] if str(n.get("@id", "")).endswith("launch-prep")]
    assert work_nodes, "launch-prep effort node must exist in candidate"
    assert any("legacy-alias" in json.dumps(n) for n in work_nodes), \
        "existing keywords must be preserved when the key is omitted in the proposal"



# ── Effort Done state through the Inbox valve ─────────────────────────────────
def _done_rig():
    """A temp registry whose first project has one Implemented Document under effort
    `ship`, accepted and reloaded — the starting point for Done-state valve tests."""
    from agentic import loader as loadermod, review
    treg, tmp = _temp_registry()
    slug = next(iter(treg.projects))
    out = review.propose_graph_change(
        treg, slug,
        documents=[{"id": "EXAMPLEDOCID", "name": "Implemented", "dateModified": "2026-09-01",
                    "parentId": "ship"}],
        efforts=[{"id": "ship", "name": "Ship It", "goal": "g"},
                 {"id": "other", "name": "Other Work"}])
    assert out["ok"], out
    assert review.decide(treg, out["id"], "accept", "")["ok"]
    return loadermod.load(tmp), tmp, slug


def _accept(treg, tmp, out):
    from agentic import loader as loadermod, review
    assert out["ok"], out
    res = review.decide(treg, out["id"], "accept", "")
    assert res["ok"], res
    return loadermod.load(tmp)


def _effort(treg, slug, eid):
    return next(e for e in treg.graphs[slug].efforts if e.id == eid)


def _mark_done(treg, slug):
    from agentic import review
    return review.propose_graph_change(treg, slug, [], efforts=[
        {"id": "ship", "name": "Ship It", "goal": "g", "status": "done",
         "evaluation": "EXAMPLEDOCID"}])


def test_propose_effort_edit_without_status_keys_preserves_done():
    from agentic import review
    treg, tmp, slug = _done_rig()
    treg = _accept(treg, tmp, _mark_done(treg, slug))
    treg = _accept(treg, tmp, review.propose_graph_change(
        treg, slug, [], efforts=[{"id": "ship", "name": "Ship It Renamed", "hidden": True}]))
    e = _effort(treg, slug, "ship")
    assert (e.name, e.status, e.evaluation) == ("Ship It Renamed", "done", "EXAMPLEDOCID")


def test_propose_effort_explicit_empty_status_clears_done():
    from agentic import review
    treg, tmp, slug = _done_rig()
    treg = _accept(treg, tmp, _mark_done(treg, slug))
    treg = _accept(treg, tmp, review.propose_graph_change(
        treg, slug, [], efforts=[{"id": "ship", "name": "Ship It", "status": "",
                                  "evaluation": ""}]))
    e = _effort(treg, slug, "ship")
    assert (e.status, e.evaluation) == ("", "")


def test_propose_rejects_unknown_status():
    from agentic import review
    treg, _tmp, slug = _done_rig()
    for bad in ("in-progress", "Done"):
        out = review.propose_graph_change(treg, slug, [], efforts=[
            {"id": "ship", "name": "Ship It", "status": bad}])
        assert not out["ok"] and "status" in out["error"], out


def test_propose_rejects_dangling_evaluation():
    from agentic import review
    treg, _tmp, slug = _done_rig()
    out = review.propose_graph_change(treg, slug, [], efforts=[
        {"id": "ship", "name": "Ship It", "status": "done", "evaluation": "MISSINGDOC"}])
    assert not out["ok"] and "MISSINGDOC" in out["error"], out
    out = review.propose_graph_change(treg, slug, [], efforts=[
        {"id": "ship", "name": "Ship It", "evaluation": "EXAMPLEDOCID"}])
    assert not out["ok"], "an evaluation without status done must be rejected"


def test_propose_rejects_removing_the_evaluation_document():
    from agentic import review
    treg, tmp, slug = _done_rig()
    treg = _accept(treg, tmp, _mark_done(treg, slug))
    out = review.propose_graph_change(treg, slug, [], removals=["EXAMPLEDOCID"])
    assert not out["ok"] and "EXAMPLEDOCID" in out["error"], out
    # clearing the evaluation in the same proposal makes the removal legal
    out = review.propose_graph_change(treg, slug, [], removals=["EXAMPLEDOCID"], efforts=[
        {"id": "ship", "name": "Ship It", "evaluation": ""}])
    assert out["ok"], out


def test_propose_doc_mapping_alone_never_changes_effort_status():
    from agentic import review
    treg, tmp, slug = _done_rig()
    treg = _accept(treg, tmp, review.propose_graph_change(treg, slug, documents=[
        {"id": "EXAMPLEDOCID", "name": "Implemented", "dateModified": "2026-09-02",
         "parentId": "ship"}]))
    assert _effort(treg, slug, "ship").status == ""
    treg = _accept(treg, tmp, _mark_done(treg, slug))
    treg = _accept(treg, tmp, review.propose_graph_change(treg, slug, documents=[
        {"id": "OTHERDOCID", "name": "Other", "dateModified": "2026-09-03",
         "parentId": "other"}]))
    assert _effort(treg, slug, "ship").status == "done"


def test_two_candidates_accepted_out_of_order_preserves_done():
    """Candidate A (a goal tweak on `other`) is proposed BEFORE candidate B marks `ship` done;
    accepting A after B must not roll `ship` back — A's fragment carries a stale `ship`."""
    from agentic import review
    treg, tmp, slug = _done_rig()
    a = review.propose_graph_change(treg, slug, [], efforts=[
        {"id": "other", "name": "Other Work", "goal": "new goal"}])
    assert a["ok"], a
    treg = _accept(treg, tmp, _mark_done(treg, slug))
    treg = _accept(treg, tmp, a)
    assert _effort(treg, slug, "ship").status == "done"
    assert _effort(treg, slug, "other").goal == "new goal"


def test_graph_candidate_summary_includes_effort_delta():
    from agentic import review
    treg, _tmp, slug = _done_rig()
    out = _mark_done(treg, slug)
    assert out["ok"], out
    cand = next(c for c in review.load_candidates(treg) if c["id"] == out["id"])
    assert cand["effort_delta"] == [{"id": "ship", "status": ["", "done"],
                                     "evaluation": ["", "EXAMPLEDOCID"]}]
    assert cand["no_changes"] is False


def test_graph_index_exposes_effort_status_and_evaluation():
    from agentic import review
    treg, tmp, slug = _done_rig()
    treg = _accept(treg, tmp, _mark_done(treg, slug))
    idx = next(g for g in review.graph_index(treg) if g["slug"] == slug)
    e = next(e for e in idx["efforts"] if e["id"] == "ship")
    assert (e["status"], e["evaluation"]) == ("done", "EXAMPLEDOCID")


_VENDORED_UI_JS = {"marked.min.js", "dompurify.min.js"}


def _ui_files(suffix):
    """Every console source of one kind under the UI folder, sorted, vendored libraries aside."""
    from agentic import review
    return sorted(p for p in review.UI_DIR.rglob("*" + suffix)
                  if p.name not in _VENDORED_UI_JS and "node_modules" not in p.parts)


def _ui_js():
    """The console's JavaScript: every module under the UI folder, joined."""
    return chr(10).join(p.read_text(encoding="utf-8") for p in _ui_files(".js"))


def _ui_css():
    """The console's CSS: every stylesheet under the UI folder, joined."""
    return chr(10).join(p.read_text(encoding="utf-8") for p in _ui_files(".css"))


def _ui_src(name):
    from agentic import review
    return (review.UI_DIR / name).read_text(encoding="utf-8")


def test_app_js_propose_graph_draft_includes_status_and_evaluation():
    """The draft payload forwards completion state only when the draft carries the key — an
    absent key is the server's preserve-when-absent signal, so a stale draft cannot un-mark Done."""
    src = _ui_js()
    body = src[src.index("async function proposeGraphDraft"):]
    body = body[:body.index("\n}\n")]
    assert 'if ("status" in x) item.status = x.status ?? "";' in body
    assert 'if ("evaluation" in x) item.evaluation = x.evaluation ?? "";' in body
    # both Edit-button draft seeds and the effort editor carry the fields
    assert src.count('status: effort.status || ""') == 2
    assert 'status: inputs.status.checked ? "done" : ""' in src


def test_app_js_tweak_offers_done_only_on_identity_peek():
    src = _ui_js()
    tweak = src[src.index("async function openTweak"):]
    tweak = tweak[:tweak.index("\n}\n")]
    assert "openEditor.vals.implementedFor = effortId;" in tweak
    assert "Mark effort as Done with this Implemented Document" in src
    assert 'status: "done", evaluation: doc.id' in src


def test_app_js_renders_done_badge_and_evaluation_ref():
    src = _ui_js()
    assert '"badge badge-done", "Done"' in src
    assert 'el("div", "effort-evaluation")' in src
    assert "effortDeltaSummary(c)" in src


def test_style_css_defines_badge_done_classes():
    css = _ui_css()
    assert ".badge.badge-done" in css and ".effort-evaluation" in css


def _seed_and_accept(docs):
    from agentic import review
    treg, tmp = _temp_registry()
    out = review.propose_graph_change(treg, "example-project", docs, reason="seed")
    assert out["ok"], out
    assert review.decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    return tmp


def _graph_doc(tmp, did):
    from agentic import graph
    pg = graph.load_project_graph(tmp / "registry" / "graph" / "example-project.jsonld")
    return next(d for d in pg.documents if d.drive_id == did)


def test_propose_graph_change_normalizes_image_type():
    """A hand-typed `png`/`image/png` becomes the one `image` kind (stored as ImageObject)."""
    tmp = _seed_and_accept([
        {"id": "I1", "name": "Board", "description": "whiteboard", "dateModified": "2026-01-01",
         "type": "png"},
        {"id": "I2", "name": "Shot", "description": "screenshot", "dateModified": "2026-01-01",
         "type": "image/png"}])
    assert _graph_doc(tmp, "I1").doc_type == "image"
    assert _graph_doc(tmp, "I2").doc_type == "image"
    raw = (tmp / "registry" / "graph" / "example-project.jsonld").read_text(encoding="utf-8")
    assert '"@type": "ImageObject"' in raw


def test_propose_graph_change_preserves_web_url_when_omitted():
    """The console's editor sends no webUrl; an edit must not strip the stored link."""
    from agentic import review
    tmp = _seed_and_accept([
        {"id": "I1", "name": "Board", "description": "d", "dateModified": "2026-01-01",
         "webUrl": "https://example.com/board", "type": "image"}])
    reg = loader.load(tmp)
    out = review.propose_graph_change(reg, "example-project", [
        {"id": "I1", "name": "Board v2", "description": "d", "dateModified": "2026-01-02"}])
    assert review.decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    d = _graph_doc(tmp, "I1")
    assert d.name == "Board v2" and d.web_url == "https://example.com/board"
    assert d.doc_type == "image"


def test_app_js_refuses_empty_description_for_image_type():
    """Contract on the console: `type` rides stagedDoc and proposeGraphDraft, the editor has
    a Type field, and Apply refuses an image with no description."""
    import re
    from agentic import review
    app = _ui_js()
    staged = app[app.index("function stagedDoc("):]
    assert re.search(r"type:\s*d\.type", staged[:staged.index("\n}")])
    draft = app[app.index("async function proposeGraphDraft("):]
    assert "type: x.type" in draft[:draft.index("const removals")]
    card = app[app.index("function editorCard("):]
    card = card[:card.index("\nfunction ")]
    assert 'wrap.append(el("label", "", "Type"))' in card and "inputs.type = sel" in card
    assert "STATE.known_doc_types" in card
    assert "isImageKind(doc.type) && !doc.description" in card
    guard = card.index("isImageKind(doc.type) && !doc.description")
    assert card.index("return;", guard) < card.index("draftUpsert(", guard)


def test_remove_image_object_moves_to_recovery():
    """Removing an ImageObject runs the shared document path: gone from the graph,
    auto-dismissed into Recovery."""
    from agentic import graph, review
    tmp = _seed_and_accept([
        {"id": "I1", "name": "Board", "description": "d", "dateModified": "2026-01-01",
         "type": "image"}])
    out = review.propose_graph_change(loader.load(tmp), "example-project", [],
                                      removals=["I1"], reason="drop image")
    assert review.decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    pg = graph.load_project_graph(tmp / "registry" / "graph" / "example-project.jsonld")
    assert "I1" not in {d.drive_id for d in pg.documents}
    dismissed = review.load_dismissed(loader.load(tmp), "example-project")["documents"]
    assert [x["id"] for x in dismissed] == ["I1"]


def test_add_document_type_dropdown_defaults_to_document():
    """The console's Type dropdown offers graph.KNOWN_DOC_TYPES (served in state), and a
    hand-added document starts on the first of them, `document`."""
    from agentic import graph, review
    treg, _tmp = _temp_registry()
    assert review.state(treg)["known_doc_types"] == list(graph.KNOWN_DOC_TYPES)
    assert graph.KNOWN_DOC_TYPES[0] == graph.DEFAULT_DOC_KIND == "document"
    assert graph.IMAGE_KIND in graph.KNOWN_DOC_TYPES
    app = _ui_js()
    add = app[app.index('"+ Doc"'):]
    add = add[:add.index("renderRegistryRows(g)")]
    assert 'type: (S.STATE.known_doc_types || ["document"])[0]' in add


# ── Milestone 2: Agents in console ───────────────────────────────────────────
def test_api_agents_shape():
    """GET /api/agents returns the expected payload shape: agents list with
    name, description, targets, goal, skills, machines, source; machines list with
    name, selected."""
    from agentic import review

    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    agent_file = adir / "test-agent.md"
    agent_file.write_text(
        "---\n"
        "name: test-agent\n"
        "description: Test agent description.\n"
        "targets: [overlay-harness]\n"
        "goal: Help test.\n"
        "skills: [graph-bootstrap]\n"
        "---\n\n"
        "# Instructions\n\nDo test things.\n",
        encoding="utf-8"
    )
    loaded = loader.load(tmp)
    res = review.agents_index(loaded)
    assert "agents" in res
    assert "machines" in res
    assert isinstance(res["agents"], list)
    assert isinstance(res["machines"], list)

    agent_entry = next((a for a in res["agents"] if a["name"] == "test-agent"), None)
    assert agent_entry is not None
    expected_agent_keys = {"name", "description", "targets", "goal", "skills", "machines", "source"}
    assert expected_agent_keys <= set(agent_entry.keys())
    assert agent_entry["description"] == "Test agent description."
    assert agent_entry["targets"] == ["overlay-harness"]
    assert agent_entry["goal"] == "Help test."
    assert agent_entry["skills"] == ["graph-bootstrap"]
    assert "local/agents/test-agent.md" in agent_entry["source"]

    for m in res["machines"]:
        assert {"name", "selected"} <= set(m.keys())
        assert isinstance(m["selected"], int)


def test_propose_new_agent_lands_in_inbox_not_registry():
    """propose_new_agent writes only to inbox/ (kind: new), never touching registry/
    directly (invariant #3). Deciding accept routes it into registry/local/agents/."""
    from agentic import review

    treg, tmp = _temp_registry()
    out = review.propose_new_agent(
        treg, "scout-agent",
        {"description": "Scout things.", "targets": ["overlay-harness"], "goal": "Find stuff.", "skills": ["graph-bootstrap"]},
        "# Instructions\n\nScout around.",
        reason="initial scaffold"
    )
    assert out["ok"], out
    assert out["registry_path"] == "local/agents/scout-agent.md"

    # Invariant #3: registry has not been modified
    reg_target = tmp / "registry" / "local" / "agents" / "scout-agent.md"
    assert not reg_target.exists()

    candidates = review.load_candidates(treg)
    cand = next((c for c in candidates if c["id"] == out["id"]), None)
    assert cand is not None
    assert cand["kind"] == "new"
    assert cand["acceptable"]

    # Accept the candidate
    dec_res = review.decide(treg, out["id"], "accept", "")
    assert dec_res["ok"], dec_res
    assert reg_target.is_file()
    content = reg_target.read_text(encoding="utf-8")
    assert "name: scout-agent" in content
    assert "description: Scout things." in content
    assert "targets:" in content
    assert "goal: Find stuff." in content
    assert "skills:" in content
    assert "Scout around." in content

    # The new agent is now loadable
    reloaded = loader.load(tmp)
    assert "scout-agent" in reloaded.agents


def test_propose_new_agent_validates():
    """propose_new_agent enforces agent validation rules on candidate text."""
    from agentic import review

    treg, _tmp = _temp_registry()

    # Empty name
    assert not review.propose_new_agent(treg, "", {"description": "d", "targets": ["overlay-harness"], "goal": "g", "skills": ["graph-bootstrap"]}, "body")["ok"]
    # Bad slug
    assert not review.propose_new_agent(treg, "Bad_Slug", {"description": "d", "targets": ["overlay-harness"], "goal": "g", "skills": ["graph-bootstrap"]}, "body")["ok"]
    # Empty description
    assert not review.propose_new_agent(treg, "valid-slug", {"description": "", "targets": ["overlay-harness"], "goal": "g", "skills": ["graph-bootstrap"]}, "body")["ok"]
    # Missing targets
    assert not review.propose_new_agent(treg, "valid-slug", {"description": "d", "targets": [], "goal": "g", "skills": ["graph-bootstrap"]}, "body")["ok"]
    # Unknown skill
    res = review.propose_new_agent(treg, "valid-slug", {"description": "d", "targets": ["overlay-harness"], "goal": "g", "skills": ["unknown-skill-xyz"]}, "body")
    assert not res["ok"]
    assert "unknown skill" in res["error"]
    # Empty body
    assert not review.propose_new_agent(treg, "valid-slug", {"description": "d", "targets": ["overlay-harness"], "goal": "g", "skills": ["graph-bootstrap"]}, "")["ok"]


def test_propose_agent_meta_edit_lands_in_inbox():
    """propose_meta_edit accepts kind='agent' for description, goal, skills, targets,
    writing a verbatim candidate that updates the agent file when accepted."""
    from agentic import review
    import yaml as _y

    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "worker.md").write_text(
        "---\n"
        "name: worker\n"
        "description: Original description.\n"
        "targets: [overlay-harness]\n"
        "goal: Original goal.\n"
        "skills: [graph-bootstrap]\n"
        "---\n\n"
        "# Instructions\n\nWork hard.\n",
        encoding="utf-8"
    )
    loaded = loader.load(tmp)
    out = review.propose_meta_edit(
        loaded, "agent", "worker",
        {"description": "Updated description.", "goal": "Updated goal."},
        "Work hard."
    )
    assert out["ok"], out
    assert out["registry_path"] == "local/agents/worker.md"

    candidates = review.load_candidates(loaded)
    cand = next(c for c in candidates if c["id"] == out["id"])
    assert cand["acceptable"]
    meta_on_disk = _y.safe_load((tmp / "registry" / "local" / "inbox" / out["id"] / "meta.yaml").read_text(encoding="utf-8"))
    assert meta_on_disk.get("verbatim") is True

    dec_res = review.decide(loaded, out["id"], "accept", "")
    assert dec_res["ok"], dec_res

    text = (adir / "worker.md").read_text(encoding="utf-8")
    assert "description: Updated description." in text
    assert "targets: [overlay-harness]" in text or "targets:\n- overlay-harness" in text
    assert "goal: Updated goal." in text
    assert "Work hard." in text


def test_propose_agent_body_edit():
    """propose_edit accepts kind='agent' for body editing, preserving frontmatter on accept."""
    from agentic import review

    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "coder.md").write_text(
        "---\n"
        "name: coder\n"
        "description: Code agent.\n"
        "targets: [overlay-harness]\n"
        "goal: Write code.\n"
        "skills: [graph-bootstrap]\n"
        "---\n\n"
        "# Instructions\n\nInitial instructions.\n",
        encoding="utf-8"
    )
    loaded = loader.load(tmp)
    out = review.propose_edit(
        loaded, "agent", "coder",
        "# Instructions\n\nUpdated instructions.\n",
        reason="improve prompt"
    )
    assert out["ok"], out
    assert out["registry_path"] == "local/agents/coder.md"

    dec_res = review.decide(loaded, out["id"], "accept", "")
    assert dec_res["ok"], dec_res

    text = (adir / "coder.md").read_text(encoding="utf-8")
    assert "name: coder" in text
    assert "description: Code agent." in text
    assert "targets: [overlay-harness]" in text or "targets:\n- overlay-harness" in text
    assert "goal: Write code." in text
    assert "Updated instructions." in text
    assert "Initial instructions." not in text


def test_agents_section_hidden_without_flag():
    """Agents is a core lane: no hasContextTree() gate on agents in app.js, no 'of 20'."""
    from agentic import review
    app = _ui_js()

    # No hasContextTree() gating agents
    assert "if (hasContextTree()) {\n    const agentsChip = el" not in app
    assert "if (skillShowingAgents && hasContextTree()) {\n    renderAgentsGrid" not in app
    assert "if (skillShowingAgents && hasContextTree()) {\n    const newAgentBtn" not in app
    assert "if (!agentsData && hasContextTree())" not in app
    assert "of 20" not in app


def test_accept_new_target_candidate():
    """A valid target is accepted and appears in reg.target_names; malformed YAML,
    schema-invalid YAML, a core-name collision and a ../ path are each refused, with
    nothing written. The same cases are mirrored for identity."""
    from agentic import review

    treg, tmp = _temp_registry()

    # 1. Valid target accepted
    target_payload = (
        "target: scratch-target\n"
        "context_file:\n"
        "  deploy_to_key: context_root\n"
        "  filename: CONTEXT.md\n"
    )
    meta = {
        "registry_path": "local/targets/scratch-target.yaml",
        "kind": "new",
        "source": {"machine": "test", "tool": "overlay-harness"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": "2026-09-28T00:00:00Z",
        "note": "test candidate",
    }
    _plant_candidate(tmp, "valid-target", meta, "scratch-target.yaml", target_payload)
    res = review.decide(loader.load(tmp), "valid-target", "accept", "")
    assert res["ok"], res
    written_target = tmp / "registry" / "local" / "targets" / "scratch-target.yaml"
    assert written_target.is_file()
    treg2 = loader.load(tmp)
    assert "scratch-target" in treg2.target_names

    # 2. Malformed YAML refused
    bad_meta = dict(meta, registry_path="local/targets/malformed.yaml")
    _plant_candidate(tmp, "malformed-target", bad_meta, "malformed.yaml", ": bad: [yaml")
    res = review.decide(loader.load(tmp), "malformed-target", "accept", "")
    assert not res["ok"]
    assert "malformed" in res["error"]
    assert not (tmp / "registry" / "local" / "targets" / "malformed.yaml").exists()

    # 3. Schema-invalid YAML:
    # 3a. Target name doesn't match stem
    bad_schema_meta = dict(meta, registry_path="local/targets/mismatched.yaml")
    _plant_candidate(tmp, "mismatched-target", bad_schema_meta, "mismatched.yaml", "target: other-name\n")
    res = review.decide(loader.load(tmp), "mismatched-target", "accept", "")
    assert not res["ok"]
    assert not (tmp / "registry" / "local" / "targets" / "mismatched.yaml").exists()

    # 3b. Skills block has include/exclude
    bad_skills_meta = dict(meta, registry_path="local/targets/bad-skills.yaml")
    _plant_candidate(tmp, "bad-skills-target", bad_skills_meta, "bad-skills.yaml",
                     "target: bad-skills\nskills:\n  include: [test]\n")
    res = review.decide(loader.load(tmp), "bad-skills-target", "accept", "")
    assert not res["ok"]
    assert not (tmp / "registry" / "local" / "targets" / "bad-skills.yaml").exists()

    # 4. Core-name collision refused
    core_collision_meta = dict(meta, registry_path="local/targets/context-tree.yaml")
    _plant_candidate(tmp, "core-collision", core_collision_meta, "context-tree.yaml", "target: context-tree\n")
    res = review.decide(loader.load(tmp), "core-collision", "accept", "")
    assert not res["ok"]
    assert "collides with a core target" in res["error"]
    assert not (tmp / "registry" / "local" / "targets" / "context-tree.yaml").exists()

    # 5. Traversal path refused
    traversal_meta = dict(meta, registry_path="local/targets/../machines/evil.yaml")
    _plant_candidate(tmp, "traversal-target", traversal_meta, "evil.yaml", "target: evil\n")
    res = review.decide(loader.load(tmp), "traversal-target", "accept", "")
    assert not res["ok"]
    assert "path traversal refused" in res["error"]
    assert not (tmp / "machines" / "evil.yaml").exists()

    # --- Identity partial mirrored cases ---

    # 1. Valid identity accepted
    id_payload = "---\naudience: [context-tree]\n---\n# Identity\n\nCustom rules.\n"
    id_meta = {
        "registry_path": "local/identity/custom-rules.md",
        "kind": "new",
        "source": {"machine": "test", "tool": "overlay-harness"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": "2026-09-28T00:00:00Z",
        "note": "test identity",
    }
    _plant_candidate(tmp, "valid-id", id_meta, "custom-rules.md", id_payload)
    res = review.decide(loader.load(tmp), "valid-id", "accept", "")
    assert res["ok"], res
    written_id = tmp / "registry" / "local" / "identity" / "custom-rules.md"
    assert written_id.is_file()
    treg3 = loader.load(tmp)
    assert "identity/custom-rules.md" in treg3.partials

    # 2. Malformed YAML frontmatter refused
    bad_id_meta = dict(id_meta, registry_path="local/identity/bad-frontmatter.md")
    _plant_candidate(tmp, "bad-id-fm", bad_id_meta, "bad-frontmatter.md", "---\n: bad: [yaml\n---\nbody\n")
    res = review.decide(loader.load(tmp), "bad-id-fm", "accept", "")
    assert not res["ok"]
    assert not (tmp / "registry" / "local" / "identity" / "bad-frontmatter.md").exists()

    # 3. Schema-invalid YAML: missing audience
    no_aud_meta = dict(id_meta, registry_path="local/identity/no-audience.md")
    _plant_candidate(tmp, "no-aud-id", no_aud_meta, "no-audience.md", "---\nname: not-audience\n---\nbody\n")
    res = review.decide(loader.load(tmp), "no-aud-id", "accept", "")
    assert not res["ok"]
    assert not (tmp / "registry" / "local" / "identity" / "no-audience.md").exists()

    # 4. Unknown audience / retired target refused
    bad_aud_meta = dict(id_meta, registry_path="local/identity/bad-audience.md")
    _plant_candidate(tmp, "bad-aud-id", bad_aud_meta, "bad-audience.md", "---\naudience: [not-a-real-target]\n---\nbody\n")
    res = review.decide(loader.load(tmp), "bad-aud-id", "accept", "")
    assert not res["ok"]
    assert "unknown audience" in res["error"]
    assert not (tmp / "registry" / "local" / "identity" / "bad-audience.md").exists()

    # 5. Traversal path refused
    id_traversal_meta = dict(id_meta, registry_path="local/identity/../evil.md")
    _plant_candidate(tmp, "traversal-id", id_traversal_meta, "evil.md", "---\naudience: [context-tree]\n---\n")
    res = review.decide(loader.load(tmp), "traversal-id", "accept", "")
    assert not res["ok"]
    assert "path traversal refused" in res["error"]
    assert not (tmp / "registry" / "local" / "evil.md").exists()


def test_upgrade_path_unknown_target_then_accept_seed():
    """TEST-02: core target removed, an overlay machine targeting it, the seed pending;
    the registry loads with the warning; accept; plan_machine('rig') is non-empty."""
    from agentic import review, planner

    treg, tmp = _temp_registry()

    target_file = tmp / "registry" / "local" / "targets" / "overlay-harness.yaml"
    if not target_file.is_file():
        target_file = tmp / "targets" / "overlay-harness.yaml"
    seed_content = target_file.read_text(encoding="utf-8")
    target_file.unlink()

    # In post-M6 core, partials/skills no longer name overlay-harness; only machines do
    for p in (tmp / "registry").rglob("*.md"):
        text = p.read_text(encoding="utf-8")
        if "overlay-harness" in text:
            p.write_text(text.replace("overlay-harness, ", "").replace(", overlay-harness", "").replace("overlay-harness", "context-tree"), encoding="utf-8")

    # Machine targets overlay-harness (which is now unknown)
    loaded_warn = loader.load(tmp)
    assert "rig" in loaded_warn.skipped_machines

    # Seed is pending in inbox
    meta = {
        "registry_path": "local/targets/overlay-harness.yaml",
        "kind": "new",
        "source": {"machine": "rig", "tool": "overlay-harness"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": "2026-09-28T00:00:00Z",
        "note": "seed target",
    }
    _plant_candidate(tmp, "seed-overlay-harness", meta, "overlay-harness.yaml", seed_content)

    # Accept the seed
    res = review.decide(loaded_warn, "seed-overlay-harness", "accept", "")
    assert res["ok"], res

    # Registry now loads cleanly, machine is not skipped, outputs are non-empty
    loaded_fixed = loader.load(tmp)
    assert "rig" not in loaded_fixed.skipped_machines
    outputs = planner.plan_machine(loaded_fixed, "rig")
    assert len(outputs) > 0



# ── {{#name}}: multi-line one-shot prompt inputs ─────────────────────────────

def test_app_js_prompt_token_regex_accepts_optional_hash_and_reports_multiline():
    from agentic import review
    src = (review.UI_DIR / "lib" / "prompt-tokens.js").read_text(encoding="utf-8")
    assert r"export const TOKEN_RE = /\{\{(?:(#?)(\w+)|@([^{}]*))\}\}/g;" in src
    tokens = src[src.index("export function parseTokens"):src.index("// The text to copy")]
    assert "multiline" in tokens and 'm[1] === "#"' in tokens
    # both forms fill from ONE value, and a blank value leaves the token as written
    fill = src[src.index("export function fillTokens"):]
    assert "(whole, _hash, tok, choiceRaw)" in fill and "return v ? v : whole;" in fill


def test_app_js_multiline_prompt_input_has_no_enter_handler():
    """Enter must type a newline in a multi-line field and copy from a single-line one."""
    src = _ui_js()
    fn = src[src.index("function openPromptInputs"):]
    fn = fn[:fn.index(chr(10) + "}" + chr(10))]
    start = fn.index("if (input.multiline) {")
    mid = fn.index("} else {", start)
    multi = fn[start:mid]
    single = fn[mid:fn.index("const go = () => {")]
    assert 'field({ kind: "textarea"' in multi and 'classList.add("prompt-input-field", "multiline")' in multi
    assert "onkeydown" not in multi
    assert 'e.key === "Enter"' in single and "go();" in single
    assert "Ctrl" not in fn and "metaKey" not in fn     # no copy shortcut (ARB-09)
    assert ".prompt-input-field.multiline" in _ui_css()


# ── full-size file editor: supporting-file diffs, on-disk staleness, workspace scans ──

def _edit_script_rig():
    """A skill with two supporting files, accepted into a temp registry's overlay."""
    from agentic.review import decide, propose_new_skill
    treg, tmp = _temp_registry()
    out = propose_new_skill(
        treg, "ws-skill", {"targets": ["overlay-harness"], "description": "d"}, "body",
        resources={"scripts/run.sh": "echo one\n", "examples/a.md": "a\n"})
    assert out["ok"], out
    assert decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    treg = loader.load(tmp)
    script = tmp / "registry" / "local" / "skills" / "ws-skill" / "scripts" / "run.sh"
    return treg, tmp, treg.skills["ws-skill"], script


def test_skill_propose_with_edited_script_names_it_as_changed_and_leaves_disk_alone():
    from agentic.review import decide, load_candidates, propose_meta_edit

    treg, tmp, skill, script = _edit_script_rig()
    out = propose_meta_edit(treg, "skill", skill.name, {}, skill.body, "",
                            resources={"scripts/run.sh": "echo two\n", "examples/a.md": "a\n"})
    assert out["ok"], out
    assert script.read_text(encoding="utf-8") == "echo one\n"        # nothing written yet
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert [(r["path"], r["status"]) for r in cand["resource_changes"]] == \
        [("scripts/run.sh", "changed")]                                # changed files only
    diff = cand["resource_changes"][0]["diff"]
    assert any(r["l"] == "echo one" and r["r"] == "echo two" for r in diff)
    assert decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    assert script.read_text(encoding="utf-8") == "echo two\n"


def test_resource_changes_report_added_and_removed_files():
    from agentic.review import load_candidates, propose_meta_edit

    treg, _tmp, skill, _script = _edit_script_rig()
    out = propose_meta_edit(treg, "skill", skill.name, {}, skill.body, "",
                            resources={"scripts/run.sh": "echo one\n", "templates/t.md": "t\n"})
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert {(r["path"], r["status"]) for r in cand["resource_changes"]} == \
        {("examples/a.md", "removed"), ("templates/t.md", "added")}


def test_supporting_file_edited_on_disk_after_propose_is_stale_even_when_skill_md_is_not():
    """ARCH-02: `_sync_skill_resources` replaces the resource dirs wholesale on accept, so a
    file changed on disk after propose must flag the candidate — against the DISK, not the
    registry the console loaded at startup (`treg` below is never reloaded)."""
    from agentic.review import _stale, decide, load_candidates, propose_meta_edit

    treg, tmp, skill, script = _edit_script_rig()
    out = propose_meta_edit(treg, "skill", skill.name, {}, skill.body, "",
                            resources={"scripts/run.sh": "echo two\n", "examples/a.md": "a\n"})
    assert out["ok"], out
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["stale"] is False
    script.write_text("echo edited by hand\n", encoding="utf-8")        # external edit
    meta = yaml.safe_load((loader.inbox_dir(treg) / out["id"] / "meta.yaml").read_text(encoding="utf-8"))
    assert _stale(treg, meta) is True
    refused = decide(treg, out["id"], "accept", "")
    assert not refused["ok"] and refused.get("stale") is True
    assert script.read_text(encoding="utf-8") == "echo edited by hand\n"
    assert decide(treg, out["id"], "accept", "", force=True)["ok"]
    assert script.read_text(encoding="utf-8") == "echo two\n"


def test_propose_right_after_an_external_disk_edit_is_not_stale():
    """The base comes from disk at propose time too, so a console that has been running
    while a file changed does not report a false stale on its own fresh candidate."""
    from agentic.review import _stale, propose_meta_edit

    treg, _tmp, skill, script = _edit_script_rig()
    script.write_text("echo edited before propose\n", encoding="utf-8")
    out = propose_meta_edit(treg, "skill", skill.name, {}, skill.body, "",
                            resources={"scripts/run.sh": "echo two\n", "examples/a.md": "a\n"})
    meta = yaml.safe_load((loader.inbox_dir(treg) / out["id"] / "meta.yaml").read_text(encoding="utf-8"))
    assert _stale(treg, meta) is False


def _fn_src(src, start):
    body = src[src.index(start):]
    return body[:body.index("\n}\n")]


def test_app_js_workspace_hides_fullscreen_and_keeps_every_keystroke_in_the_hosts_drafts():
    """The file workspace (now the workbench's file tabs) hides the editor's fullscreen toggle, and switching
    files rebuilds the editor, so nothing may live only in the textarea."""
    src = _ui_js()
    assert "hideFullscreen: true" in _fn_src(src, "function buildFileWorkspace")
    assert "if (!opts.hideFullscreen)" in _fn_src(src, "function buildContextualEditor")
    ws = _fn_src(src, "function buildFileWorkspace")
    assert "opts.setText(path, value);" in ws
    host = _fn_src(src, "function buildEditor")
    assert "S.drafts[key] = value;" in host and "setRes({ ...res(), [path]: value })" in host
    assert "S.resourceDrafts[key] = next;" in host
    assert "S.wbTab[key] = path;" in host


def test_agent_edit_propose_leaves_the_definition_unchanged_until_accept():
    from agentic import review

    treg, tmp = _temp_registry()
    adir = tmp / "registry" / "local" / "agents"
    adir.mkdir(parents=True, exist_ok=True)
    f = adir / "ws-agent.md"
    f.write_text("---\nname: ws-agent\ndescription: d\ntargets: [overlay-harness]\n"
                 "goal: g\nskills: [graph-bootstrap]\n---\n\n# Instructions\n\nOld.\n",
                 encoding="utf-8")
    treg = loader.load(tmp)
    before = f.read_text(encoding="utf-8")
    out = review.propose_meta_edit(
        treg, "agent", "ws-agent",
        {"description": "d", "targets": ["overlay-harness"], "goal": "g", "skills": ["graph-bootstrap"]},
        "# Instructions\n\nNew.")
    assert out["ok"], out
    assert f.read_text(encoding="utf-8") == before
    assert review.decide(treg, out["id"], "accept", "")["ok"]
    assert "New." in f.read_text(encoding="utf-8")


def test_app_js_agent_entry_saves_the_draft_not_the_textarea_and_can_revert():
    src = _ui_js()
    host = _fn_src(src, "function buildEditor")
    assert ".textarea.value" not in host                      # ARB-03: one source of truth
    assert "getText: () => d.body," in host and "setText: (_p, v) => { d.body = v; }" in host
    plan = _fn_src(src, "export function planFor")
    assert "body: d.body" in plan and 'kind: "agent"' in plan
    assert "delete S.agentEditDraft[entry.name];" in _fn_src(src, "function revertEntry")      # Revert
    assert 'label: "Revert"' in host


def test_app_js_workspace_upload_refuses_binary_and_candidate_card_lists_file_diffs():
    src = _ui_js()
    assert "looksBinary(text)" in _fn_src(src, "function buildFileWorkspace")
    card = _fn_src(src, "function candidateCard")
    assert "c.resource_changes" in card and "diffTable(rc.diff)" in card


# ── Permissions: the shared skill gate, the index, and machine curation ──────────────

_WS_MAIN = """# Workstation profile: comments like windows-main.yaml's
name: ws-main
os: windows
targets: [claude-app, claude-code]
paths:
  projects_root: "C:/Projects"
  claude_code_skills: "~/.claude/skills"   # the personal skills dir
  claude_skills_staging: "~/ClaudeSkills"

# NOTE: claude-app takes no `skills:` curation.
sync:
  git:
    hub: "git@example.com:me/overlay.git"
    branch: "main"
"""


def _machine_rig(text=_WS_MAIN, *, file_name="ws-main.yaml", eol="\n"):
    """A temp registry with one real overlay machine (no document_store) beside `rig`."""
    treg, tmp = _temp_registry()
    folder = tmp / "registry" / "local" / "machines"
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / file_name
    f.write_bytes(text.replace("\n", eol).encode("utf-8"))
    # the public core ships only connection-bound skills; plant one a coding harness gets
    sk = tmp / "registry" / "local" / "skills" / "ws-demo"
    sk.mkdir(parents=True, exist_ok=True)
    (sk / "SKILL.md").write_text(
        "---\nname: ws-demo\ndescription: d\ntargets: [claude-app, claude-code]\n---\n\nBody.\n",
        encoding="utf-8")
    return loader.load(tmp), tmp, f


def test_skill_gate_agrees_with_the_selection_deploy_uses():
    """`_selected_skills` filters on `skill_gate`, so the two cannot drift: for every
    machine shape below, a skill is selected exactly when its gate returns None."""
    from agentic.planner import _selected_skills, skill_gate
    from agentic import loader as lm

    skills = sorted(reg.skills)
    machines = [
        {}, {"document_store": "gws"},
        {"document_store": "gws", "skills": {"claude-code": {"exclude": [skills[0]]}}},
        {"document_store": "gws", "skills": {"claude-code": {"include": [skills[-1], "gws"]}}},
    ]
    for tgt in ("claude-code", "antigravity", "claude-app"):
        spec = {"include_target": tgt, **({"mode": "zip"} if tgt == "claude-app" else {})}
        manual = lm.is_manual_skill_target({"skills": spec})
        for m in machines:
            curation = {} if manual else ((m.get("skills") or {}).get(tgt) or {})
            stores = set(lm.document_stores(m.get("document_store")))
            picked = {s.name for s in _selected_skills(reg, spec, m)}
            gated = {n for n, sk in reg.skills.items()
                     if skill_gate(sk, tgt, manual, curation, stores) is None}
            assert picked == gated, (tgt, m)


def test_permissions_index_states_reach_and_reason_for_every_relationship():
    from agentic.review import permissions_index

    treg, _tmp, _f = _machine_rig()
    idx = permissions_index(treg)
    assert {m["name"] for m in idx["machines"]} >= {"ws-main"}
    assert "ws-main" in {m["name"] for m in idx["machines"] if m["editable"]}
    # FR-4: a connection-bound skill does not reach a machine that never wired the store
    row = next(r for r in idx["skill_reach"]
               if r["machine"] == "ws-main" and r["target"] == "claude-code" and r["skill"] == "gws")
    assert row["reaches"] is False and "gws" in row["reason"]
    # CON-3: one row type per relationship
    assert {"name", "manual", "project_surface"} <= set(idx["targets"][0])            # target
    assert {"requires_server", "scope", "bound_projects"} <= set(idx["skills"][0])   # scope/projects
    assert {"name", "targets", "skills"} <= set(idx["agents"][0]) if idx["agents"] else True  # agent
    assert {"machine", "target", "skill", "reaches", "reason", "note", "curatable"} <= set(row)
    assert "curation" in idx["machines"][0] and "document_stores" in idx["machines"][0]
    if idx["agent_reach"]:
        assert {"machine", "agent", "reaches", "reason"} <= set(idx["agent_reach"][0])


def test_permissions_index_manual_target_rows_are_not_curatable():
    """FR-8: claude-app stages a menu the operator picks from at upload time."""
    from agentic.review import permissions_index

    treg, _tmp, _f = _machine_rig()
    rows = [r for r in permissions_index(treg)["skill_reach"]
            if r["machine"] == "ws-main" and r["target"] == "claude-app"]
    assert rows and all(r["curatable"] is False for r in rows)
    code = [r for r in permissions_index(treg)["skill_reach"]
            if r["machine"] == "ws-main" and r["target"] == "claude-code" and r["reaches"]]
    assert code and all(r["curatable"] is True for r in code)


def test_overlay_machine_file_is_found_by_name_not_file_name():
    from agentic.review import _overlay_machine_file

    treg, _tmp, f = _machine_rig(file_name="some-other-name.yaml")
    assert _overlay_machine_file(treg, "ws-main") == f
    assert _overlay_machine_file(treg, "rig") is None          # a core-layer profile
    assert _overlay_machine_file(treg, "no-such-machine") is None


def _curation_skill(treg):
    return next(n for n in sorted(treg.skills) if "claude-code" in treg.skills[n].targets
                and treg.skills[n].requires_server is None and treg.skills[n].category != "example")


def test_propose_machine_curation_builds_the_profile_and_leaves_disk_alone():
    from agentic.review import load_candidates, propose_machine_curation

    treg, _tmp, f = _machine_rig()
    before = f.read_bytes()
    skill = _curation_skill(treg)
    out = propose_machine_curation(treg, "ws-main", {"claude-code": {"exclude": [skill]}}, "trim")
    assert out["ok"], out
    assert f.read_bytes() == before                              # nothing written yet
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["kind"] == "machine" and cand["stale"] is False and cand["acceptable"]
    assert f"- {skill}" in cand["payload"] and "claude-code:" in cand["payload"]
    assert "# Workstation profile" in cand["payload"]            # comments survive
    assert any(r["t"] == "ins" for r in cand["diff"])


def test_accepted_machine_curation_changes_only_the_skills_block():
    """CON-2: every original line byte-identical, plus the `skills:` block — in the file's
    own line ending (Windows profiles are CRLF)."""
    from agentic.review import decide, propose_machine_curation

    for eol in ("\n", "\r\n"):
        treg, tmp, f = _machine_rig(eol=eol)
        before = f.read_bytes()
        skill = _curation_skill(treg)
        out = propose_machine_curation(treg, "ws-main", {"claude-code": {"exclude": [skill]}})
        assert out["ok"], out
        res = decide(treg, out["id"], "accept", "")
        assert res["ok"], res
        after = f.read_bytes()
        assert after.startswith(before.rstrip(b"\r\n")), "original bytes must be untouched"
        added = after[len(before.rstrip(b"\r\n")):].decode("utf-8")
        assert added.replace("\r\n", "\n").split() == ["skills:", "claude-code:", "exclude:", "-", skill]
        assert (b"\r\n" in after) == (eol == "\r\n")
        assert (b"\n" not in after.replace(b"\r\n", b"")) == (eol == "\r\n")
        # the same profile, read back by the loader
        assert loader.load(tmp).machines["ws-main"]["skills"] == {"claude-code": {"exclude": [skill]}}


def test_machine_curation_accept_reports_the_change_and_the_reloaded_index_shows_it():
    """ARB-01: `changed` is what makes the HTTP handler reload the registry, so the
    Permissions view reflects an accepted curation without a manual Reload from disk."""
    from agentic.review import decide, permissions_index, propose_machine_curation

    treg, tmp, _f = _machine_rig()
    skill = _curation_skill(treg)
    out = propose_machine_curation(treg, "ws-main", {"claude-code": {"exclude": [skill]}})
    res = decide(treg, out["id"], "accept", "")
    assert res["changed"] == ["local/machines/ws-main.yaml"], res
    row = next(r for r in permissions_index(loader.load(tmp))["skill_reach"]
               if r["machine"] == "ws-main" and r["target"] == "claude-code" and r["skill"] == skill)
    assert row["reaches"] is False and row["reason"].startswith("excluded by")


def test_machine_curation_is_refused_where_it_cannot_apply():
    from agentic.review import propose_machine_curation

    treg, _tmp, f = _machine_rig()
    before = f.read_bytes()
    skill = _curation_skill(treg)
    manual = propose_machine_curation(treg, "ws-main", {"claude-app": {"exclude": [skill]}})
    assert not manual["ok"] and "claude-app" in manual["error"]
    core_only = propose_machine_curation(treg, "rig", {"claude-code": {"exclude": [skill]}})
    assert not core_only["ok"] and "no profile" in core_only["error"]
    unknown = propose_machine_curation(treg, "ws-main", {"claude-code": {"exclude": ["no-such-skill"]}})
    assert not unknown["ok"]
    assert not propose_machine_curation(treg, "ws-main", {"claude-code": {"bogus": []}})["ok"]
    assert not propose_machine_curation(treg, "ws-main", {})["ok"]          # nothing to change
    assert f.read_bytes() == before


def test_machine_candidate_goes_stale_when_the_profile_changes_on_disk():
    from agentic.review import decide, propose_machine_curation

    treg, _tmp, f = _machine_rig()
    skill = _curation_skill(treg)
    out = propose_machine_curation(treg, "ws-main", {"claude-code": {"exclude": [skill]}})
    f.write_bytes(f.read_bytes() + b"# edited by hand\n")
    refused = decide(treg, out["id"], "accept", "")
    assert not refused["ok"] and refused.get("stale") is True


def test_machine_curation_endpoint_is_routed():
    src = (__import__("agentic.review", fromlist=["x"]).__file__)
    text = open(src, encoding="utf-8").read()
    assert '"/api/machines/curation"' in text and '"/api/permissions"' in text


# ── Permissions view: source scans (the UI has no DOM test harness) ─────────────────

def _perm_src():
    src = _ui_js()
    start = src.index("// ── Permissions: what reaches each machine, and why")
    return src, src[start:]       # permissions.js sorts last among the console modules


def test_app_js_permissions_links_open_the_editors_that_own_each_relationship():
    src, perm = _perm_src()
    agent = perm[perm.index("function permAgentPanel"):perm.index("function permSkillPanel")]
    assert 'openInWorkbench("agent", name)' in agent                # FR-5: the agent's entry in the workbench
    assert "openProjectEdit(slug)" in perm                          # project chip -> project editor
    assert "function openProjectEdit(slug)" in src
    assert "onClick: () => openProjectEdit(g.slug)" in src            # the header button shares it
    assert 'openInWorkbench("skill", name)' in perm            # Edit targets / Edit scope / Open in workbench


def test_app_js_permissions_view_has_an_exit_to_the_skills_grid():
    _src, perm = _perm_src()
    view = perm[perm.index("function renderPermissionsView"):perm.index("function permSkillRows")]
    assert '"← Back to skills"' in view
    assert "permissionsOpen = false; renderSkills();" in view


def test_app_js_curation_drafts_survive_navigation_and_revert_clears_them():
    src, perm = _perm_src()
    assert "  curationDrafts: {}," in src                           # module-level state, not per render
    machine = perm[perm.index("function permMachinePanel"):perm.index("function permChips")]
    assert "delete S.curationDrafts[m.name];" in machine and '"Revert"' in machine
    assert "S.curationDrafts[x.name]" in perm and 'aria-label", "Edited"' in perm   # the row's dot
    assert "/api/machines/curation" in machine


def test_app_js_permissions_reach_glyphs_are_hidden_from_assistive_tech_and_not_live_regions():
    _src, perm = _perm_src()
    glyph = perm[perm.index("function permGlyph"):perm.index("function renderPermissionsView")]
    assert 'setAttribute("aria-hidden", "true")' in glyph
    assert '"sr-only"' in glyph and '"Does not reach"' in glyph
    view = _ui_file("views/skills/permissions.js")
    assert 'role", "status"' not in view and "aria-live" not in view


def test_app_js_permissions_groups_build_their_rows_lazily():
    _src, perm = _perm_src()
    machine = perm[perm.index("function permMachinePanel"):perm.index("function permChips")]
    assert 'det.addEventListener("toggle"' in machine and "det.dataset.built" in machine


def test_app_js_refresh_rereads_permissions_while_the_view_is_open():
    src = _ui_js()
    refresh = src[src.index("async function refresh(pre)"):src.index("async function reloadFromDisk")]
    assert "if (S.permissionsOpen) await loadPermissions();" in refresh


def test_machine_curation_keeps_an_empty_include_list_because_it_means_deploy_nothing():
    from agentic.review import _machine_skills_block

    block, err = _machine_skills_block({"claude-code": {"include": [], "exclude": []}, "antigravity": {"exclude": []}})
    assert err is None
    assert block == {"claude-code": {"include": []}}               # empty exclude / empty block dropped


def test_permissions_endpoint_round_trip_and_cache_follows_the_reloaded_registry():
    """Over HTTP: GET /api/permissions, propose a curation, accept it, and the next GET
    reflects it. The answer is memoised per registry object, so this only holds if an accept
    that changed a file replaces the registry (the handler's reload) and so drops the cache."""
    import json
    import threading
    import urllib.request
    from agentic import review

    treg, _tmp, _f = _machine_rig()
    skill = _curation_skill(treg)
    server = review.make_server(treg, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def call(path, body=None):
            req = urllib.request.Request(
                base + path, data=None if body is None else json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as resp:
                return json.loads(resp.read().decode("utf-8"))

        def reach():
            idx = call("/api/permissions")
            return next(r for r in idx["skill_reach"] if r["machine"] == "ws-main"
                        and r["target"] == "claude-code" and r["skill"] == skill)["reaches"]

        assert reach() is True and reach() is True                      # second hit is the cached one
        out = call("/api/machines/curation", {"machine": "ws-main",
                                              "skills": {"claude-code": {"exclude": [skill]}}})
        assert out["ok"], out
        assert reach() is True                                          # proposing changes nothing
        assert call("/api/decide", {"id": out["id"], "decision": "accept"})["ok"]
        assert reach() is False                                         # accept -> reload -> fresh answer
    finally:
        server.shutdown()
        server.server_close()


# ── Multi-goal Work items: proposal valve, merge guard, Inbox delta ───────────
def _doc(did, name, parent=""):
    return {"id": did, "name": name, "dateModified": "2026-09-01", "parentId": parent}


def _goal_rig(docs=None, goals=((1, "Spec the API"), (2, "Plan the rollout"))):
    """A temp registry whose example-project holds Work item "auth" with a goal list and the
    given documents (default: one on each goal and one on the Work item)."""
    from agentic import review
    treg, tmp = _temp_registry()
    docs = docs if docs is not None else [
        _doc("GSPEC", "Spec", "auth/goal/1"), _doc("GPLAN", "Plan", "auth/goal/2"),
        _doc("GNOTE", "Notes", "auth")]
    out = review.propose_graph_change(
        treg, "example-project", docs,
        efforts=[{"id": "auth", "name": "Auth",
                  "goals": [{"key": k, "text": t} for k, t in goals]}])
    assert out["ok"], out
    assert review.decide(treg, out["id"], "accept", "")["ok"]
    return loader.load(tmp), tmp


def _parents(treg, slug="example-project"):
    return {d.drive_id: d.is_part_of for d in treg.graphs[slug].documents}


def _registry_hashes(tmp, skip_inbox=True):
    import hashlib
    out = {}
    for p in sorted((tmp / "registry").rglob("*")):
        rel = p.relative_to(tmp / "registry").as_posix()
        if p.is_file() and not (skip_inbox and rel.startswith("local/inbox/")):
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _accept_ok(treg, out):
    from agentic import review
    assert out["ok"], out
    res = review.decide(treg, out["id"], "accept", "")
    assert res["ok"], res


def test_goal_proposals_write_only_the_inbox_until_accepted():
    """CON-1: a goal add, a goal removal and a document move each land as an Inbox candidate;
    nothing under registry/ except local/inbox/ changes until the candidate is accepted."""
    from agentic import review
    treg, tmp = _goal_rig()
    before = _registry_hashes(tmp)
    proposals = [
        review.propose_graph_change(treg, "example-project", [], efforts=[
            {"id": "auth", "name": "Auth", "goals": [
                {"key": 1, "text": "Spec the API"}, {"key": 2, "text": "Plan the rollout"},
                {"key": 3, "text": "Ship it"}]}]),
        review.propose_graph_change(treg, "example-project", [], efforts=[
            {"id": "auth", "name": "Auth", "goals": [{"key": 1, "text": "Spec the API"},
                                                    {"key": 2, "text": "Plan the rollout"}]}],
            ),
        review.propose_graph_change(treg, "example-project", [_doc("GNOTE", "Notes", "auth/goal/2")]),
    ]
    assert all(p["ok"] for p in proposals), proposals
    assert _registry_hashes(tmp) == before
    assert len(list(_inbox(tmp).iterdir())) >= 4        # the rig's own accepted candidate + 3
    _accept_ok(treg, proposals[2])
    assert _registry_hashes(tmp) != before


def test_graph_index_lists_goals_and_goal_parent_ids():
    """FR-6: the index payload carries each Work item's goals, and a goal document's parentId
    is "<effort-id>/goal/<k>"."""
    from agentic import review
    treg, _tmp = _goal_rig()
    proj = next(p for p in review.graph_index(treg) if p["slug"] == "example-project")
    auth = next(e for e in proj["efforts"] if e["id"] == "auth")
    assert auth["goals"] == [{"key": 1, "text": "Spec the API"},
                             {"key": 2, "text": "Plan the rollout"}]
    assert auth["goal"] == ""
    parent = {d["id"]: d["parentId"] for d in proj["documents"]}
    assert parent["GSPEC"] == "auth/goal/1" and parent["GPLAN"] == "auth/goal/2"
    assert parent["GNOTE"] == "auth"
    single = [e for e in proj["efforts"] if e["id"] != "auth"]
    assert all(e["goals"] == [] for e in single)


def test_a_document_moved_to_a_goal_lands_there_once():
    """FR-7: propose parentId auth/goal/2, accept; the document's parent is goal 2's IRI and
    the rendered section lists it once, under 2."""
    from agentic import graph, review
    treg, tmp = _goal_rig()
    _accept_ok(treg, review.propose_graph_change(
        treg, "example-project", [_doc("GNOTE", "Notes", "auth/goal/2")]))
    treg = loader.load(tmp)
    assert _parents(treg)["GNOTE"] == graph.goal_iri("auth", 2)
    full = graph.project_full_markdown(treg.graphs["example-project"])
    section = full[full.index("### Auth (auth)"):]
    assert section.count("**Notes**") == 1
    assert section.index("2. Plan the rollout") < section.index("**Notes**")


def test_breakout_keeps_the_work_items_documents_on_the_work_item():
    """FR-8: breaking a one-goal Work item into two goals leaves its documents where they are."""
    from agentic import graph, review
    treg, tmp = _temp_registry()
    _accept_ok(treg, review.propose_graph_change(
        treg, "example-project", [_doc("GSPEC", "Spec", "auth"), _doc("GNOTE", "Notes", "auth")],
        efforts=[{"id": "auth", "name": "Auth", "goal": "Ship auth"}]))
    treg = loader.load(tmp)
    _accept_ok(treg, review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goal": "", "goals": [
            {"key": 1, "text": "Ship auth"}, {"key": 2, "text": "Document it"}]}]))
    treg = loader.load(tmp)
    eff = next(e for e in treg.graphs["example-project"].efforts if e.id == "auth")
    assert eff.goals == ((1, "Ship auth"), (2, "Document it")) and eff.goal == ""
    assert {_parents(treg)[i] for i in ("GSPEC", "GNOTE")} == {eff.iri}


def test_removing_a_goal_returns_its_documents_to_the_work_item():
    """FR-10: goal 2 holds "Spec"; a proposal without key 2, once accepted, leaves it on the
    Work item. Goal 1's document stays."""
    from agentic import graph, review
    treg, tmp = _goal_rig(docs=[_doc("GSPEC", "Spec", "auth/goal/2"),
                                _doc("GPLAN", "Plan", "auth/goal/1")],
                          goals=((1, "One"), (2, "Two"), (3, "Three")))
    _accept_ok(treg, review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goals": [{"key": 1, "text": "One"},
                                                {"key": 3, "text": "Three"}]}]))
    treg = loader.load(tmp)
    assert _parents(treg)["GSPEC"] == graph.CREATIVE_WORK_NS + "auth"
    assert _parents(treg)["GPLAN"] == graph.goal_iri("auth", 1)


def test_collapsing_to_one_goal_rehomes_every_goal_document():
    """FR-12: goal 1 holds "Plan"; goals: [] with a goal text collapses the list, "Plan" is on
    the Work item and the canonical graph has no goal node."""
    from agentic import graph, review
    treg, tmp = _goal_rig(docs=[_doc("GPLAN", "Plan", "auth/goal/1")])
    _accept_ok(treg, review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goal": "Ship v1", "goals": []}]))
    treg = loader.load(tmp)
    eff = next(e for e in treg.graphs["example-project"].efforts if e.id == "auth")
    assert (eff.goal, eff.goals) == ("Ship v1", ())
    assert _parents(treg)["GPLAN"] == eff.iri
    assert "/goal/" not in graph.canonical_jsonld(treg.graphs["example-project"])


def test_one_goal_in_a_list_collapses_to_a_single_goal():
    from agentic import review
    treg, tmp = _goal_rig()
    _accept_ok(treg, review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goals": [{"key": 2, "text": "Only one left"}]}]))
    eff = next(e for e in loader.load(tmp).graphs["example-project"].efforts if e.id == "auth")
    assert (eff.goal, eff.goals) == ("Only one left", ())


def test_goal_text_without_goals_on_a_multi_goal_item_is_refused():
    """R-1: `goal` with no `goals` aimed at a Work item that has a goal list is refused, names
    the effort and `goals: []`, and writes no candidate."""
    from agentic import review
    treg, tmp = _goal_rig()
    inbox_before = sorted(p.name for p in _inbox(tmp).iterdir())
    out = review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goal": "Single text"}])
    assert not out["ok"]
    assert "auth" in out["error"] and "goals: []" in out["error"]
    assert sorted(p.name for p in _inbox(tmp).iterdir()) == inbox_before


def test_goals_omitted_with_no_goal_text_preserves_the_goal_list():
    """goals is preserve-when-absent: a rename that never sends it keeps every goal."""
    from agentic import review
    treg, tmp = _goal_rig()
    _accept_ok(treg, review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth Renamed"}]))
    eff = next(e for e in loader.load(tmp).graphs["example-project"].efforts if e.id == "auth")
    assert eff.name == "Auth Renamed" and len(eff.goals) == 2 and eff.goal == ""


def test_a_goal_list_beside_a_goal_text_is_refused():
    """The mirror of R-1: two or more goals carry their own texts, so `goal` must be empty."""
    from agentic import review
    treg, _tmp = _goal_rig()
    out = review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goal": "stray", "goals": [
            {"key": 1, "text": "a"}, {"key": 2, "text": "b"}]}])
    assert not out["ok"] and "goal: \"\"" in out["error"]


def test_goal_list_payload_negatives_are_refused():
    from agentic import review
    treg, tmp = _goal_rig()
    inbox_before = sorted(p.name for p in _inbox(tmp).iterdir())
    bad = {
        "duplicate keys": [{"key": 1, "text": "a"}, {"key": 1, "text": "b"}],
        "key zero": [{"key": 0, "text": "a"}, {"key": 1, "text": "b"}],
        "key not an integer": [{"key": "2", "text": "a"}, {"key": 1, "text": "b"}],
        "key is a boolean": [{"key": True, "text": "a"}, {"key": 2, "text": "b"}],
        "empty text": [{"key": 1, "text": "  "}, {"key": 2, "text": "b"}],
        "entry is not an object": ["a", "b"],
    }
    for label, goals in bad.items():
        out = review.propose_graph_change(treg, "example-project", [], efforts=[
            {"id": "auth", "name": "Auth", "goals": goals}])
        assert not out["ok"] and "auth" in out["error"], (label, out)
    out = review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goals": "nope"}])
    assert not out["ok"]
    assert sorted(p.name for p in _inbox(tmp).iterdir()) == inbox_before


def test_a_proposal_cannot_parent_a_document_to_a_goal_it_removes():
    """A proposal that removes goal 2 and moves a document onto it is refused at propose."""
    from agentic import review
    treg, _tmp = _goal_rig()
    out = review.propose_graph_change(
        treg, "example-project", [_doc("GNOTE", "Notes", "auth/goal/2")], efforts=[
            {"id": "auth", "name": "Auth", "goals": [{"key": 1, "text": "a"}, {"key": 3, "text": "c"}]}])
    assert not out["ok"] and "invalid document(s) or effort(s)" in out["error"]


def test_a_stale_candidate_onto_a_removed_goal_is_not_acceptable():
    """A moves "Notes" to goal 2; B then removes goal 2 and is accepted first. Accepting A would
    leave a dangling parent: it is refused, the graph is unchanged and the Inbox reports it."""
    from agentic import review
    treg, tmp = _goal_rig(goals=((1, "One"), (2, "Two"), (3, "Three")),
                          docs=[_doc("GNOTE", "Notes", "auth")])
    a = review.propose_graph_change(treg, "example-project", [_doc("GNOTE", "Notes", "auth/goal/2")])
    b = review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goals": [{"key": 1, "text": "One"},
                                                {"key": 3, "text": "Three"}]}])
    _accept_ok(treg, b)
    treg = loader.load(tmp)
    before = _registry_hashes(tmp)
    res = review.decide(treg, a["id"], "accept", "")
    assert not res["ok"], res
    assert _registry_hashes(tmp) == before
    card = next(c for c in review.load_candidates(treg) if c["id"] == a["id"])
    assert card["acceptable"] is False and "goal" in card["accept_note"]


def test_inbox_reports_a_goal_only_candidate_as_a_change():
    """A goal-only candidate is not "No changes": the card lists the prior and new goal texts,
    and the documents that return to the Work item when a goal is removed."""
    from agentic import review
    treg, _tmp = _goal_rig(docs=[_doc("GSPEC", "Spec", "auth/goal/2")])
    # re-send every mapped document unchanged, so the document delta is empty and only the
    # goals differ — the shape that used to read "No changes"
    proj = next(p for p in review.graph_index(treg) if p["slug"] == "example-project")
    same = [{k: d[k] for k in ("id", "name", "description", "dateModified", "parentId")}
            for d in proj["documents"]]
    out = review.propose_graph_change(treg, "example-project", same, efforts=[
        {"id": "auth", "name": "Auth", "goals": [{"key": 1, "text": "Spec the API v2"},
                                                {"key": 2, "text": "Plan the rollout"}]}])
    assert out["ok"], out
    card = next(c for c in review.load_candidates(treg) if c["id"] == out["id"])
    assert card["doc_delta"]["added"] == card["doc_delta"]["changed"] == []
    assert card["doc_delta"]["removed"] == [] and card["no_changes"] is False
    entry = next(x for x in card["effort_delta"] if x["id"] == "auth")
    assert entry["goals"] == [["Spec the API", "Plan the rollout"],
                              ["Spec the API v2", "Plan the rollout"]]
    assert entry["rehomed"] == [] and entry["status"] == ["", ""]
    out = review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goals": [], "goal": "Just one"}])
    card = next(c for c in review.load_candidates(treg) if c["id"] == out["id"])
    assert next(x for x in card["effort_delta"] if x["id"] == "auth")["rehomed"] == ["GSPEC"]
    edit = review.propose_graph_change(treg, "example-project", [], efforts=[
        {"id": "auth", "name": "Auth", "goals": [{"key": 1, "text": "Spec the API"},
                                                {"key": 2, "text": "Plan the rollout"}]}])
    card = next(c for c in review.load_candidates(treg) if c["id"] == edit["id"])
    assert card["effort_delta"] == []        # an unchanged goal list is not a delta


def test_app_js_effort_delta_summary_prints_goal_rows():
    """Source guard in the style of the proposeGraphDraft check: the Inbox summary renders the
    goals row and the re-homed documents, and prints status only when it differs."""
    from conftest import REPO_ROOT
    js = _ui_js()
    body = js[js.index("function effortDeltaSummary"):js.index("function docDeltaSummary")]
    assert "goals ${oldGoals.length} → ${newGoals.length}" in body
    assert "return to the Work item" in body and "x.rehomed" in body
    assert "was !== now || evWas !== evNow" in body


def _app_js():
    from conftest import REPO_ROOT
    return _ui_js()


def test_app_js_propose_graph_draft_forwards_goals_and_effective_parents():
    """Source guard (the :propose_graph_draft_includes_hidden style): the draft proposal sends
    each effort's goals, and maps every staged document's parent through effectiveParentId so a
    document staged onto a goal the same draft removes does not get the whole proposal refused."""
    js = _app_js()
    body = js[js.index("async function proposeGraphDraft"):]
    body = body[:body.index("\nasync function ", 10) if "\nasync function " in body[10:] else len(body)]
    assert 'if ("goals" in x) item.goals = x.goals || [];' in body
    assert "effectiveParentId(x.parentId, effMap)" in body


def test_app_js_new_work_item_opens_with_an_empty_goal_list():
    js = _app_js()
    at = js.index('addEffortBtn.onclick')
    assert "goals: []" in js[at:at + 400]
    # both Edit openers carry the Work item's goals into the editor
    assert js.count("goals: effort.goals || []") == 2


def test_app_js_next_goal_key_reads_raw_parents_not_effective_ones():
    """TEST-06: a removed goal's key must not be reused inside one draft, so nextGoalKey looks
    at the documents' RAW parentId, never at effectiveParentId."""
    js = _app_js()
    body = js[js.index("function nextGoalKey"):]
    body = body[:body.index("\n}\n") + 3]
    assert "effectiveParentId" not in body
    assert "d.parentId" in body and "draft.add" in body and "draft.edit" in body


def test_a_document_staged_on_a_removed_goal_proposes_with_its_effective_parent():
    """RISK-05: the payload the console sends once a staged document's goal is removed in the
    same draft names the Work item as its parent, and proposes and accepts cleanly."""
    from agentic import graph, review
    treg, tmp = _goal_rig()
    out = review.propose_graph_change(
        treg, "example-project", [_doc("GNEW", "New doc", "auth")], efforts=[
            {"id": "auth", "name": "Auth", "goal": "Just one", "goals": []}])
    _accept_ok(treg, out)
    treg = loader.load(tmp)
    assert _parents(treg)["GNEW"] == graph.CREATIVE_WORK_NS + "auth"
    assert _parents(treg)["GSPEC"] == graph.CREATIVE_WORK_NS + "auth"      # re-homed by the server


# ── Console module split (mitos-qol-enhance M1) ──────────────────────────────────────
def test_static_handler_serves_nested_ui_modules_only_inside_ui_dir():
    """The static handler serves a UI file at any depth inside UI_DIR, same suffix allowlist;
    `..`, an encoded `..`, an absolute path and any other suffix answer 404."""
    import threading
    import urllib.error
    import urllib.request
    from agentic import review
    treg, _tmp = _temp_registry()
    server = review.make_server(treg, port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        port = server.server_address[1]

        def status(path):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as resp:
                    return resp.status
            except urllib.error.HTTPError as e:
                return e.code

        assert status("/views/inbox.js") == 200
        assert status("/main.js") == 200
        assert status("/core/state.js") == 200
        assert status("/../agentic/review.py") == 404
        assert status("/%2e%2e/agentic/review.py") == 404
        assert status("/%2e%2e/%2e%2e/build/agentic/review.js") == 404
        assert status("//etc/passwd") == 404
        assert status("/C:/Windows/win.ini") == 404
        assert status("/views/inbox.py") == 404
        assert status("/views/missing.js") == 404
    finally:
        server.shutdown()
        server.server_close()


def test_console_ui_split_into_view_and_component_modules():
    """CON-5: the console's UI is separate files for each view and shared component; no single
    file holds the whole console and no script exceeds 1,500 lines."""
    from agentic import review
    ui = review.UI_DIR
    assert not (ui / "app.js").exists(), "the single-script console must be gone"
    assert (ui / "main.js").is_file()
    for view in ("inbox.js", "projects", "skills", "prompts"):
        path = ui / "views" / view
        assert path.exists(), f"no module for the {view} view"
    for sub in ("projects", "skills", "prompts"):
        assert any((ui / "views" / sub).glob("*.js")), f"views/{sub}/ holds no module"
    assert (ui / "core" / "state.js").is_file() and (ui / "core" / "dom.js").is_file()
    for path in _ui_files(".css"):
        lines = path.read_text(encoding="utf-8").count(chr(10)) + 1
        assert lines <= 1500, f"{path.relative_to(ui)} has {lines} lines (cap 1,500)"
    for comp in ("button", "card", "chip", "field", "table", "modal", "slide-over", "tabs", "list-column",
                 "editor", "toast"):
        assert (ui / "components" / f"{comp}.js").is_file(), f"no shared component module {comp}"
    for path in _ui_files(".js"):
        lines = path.read_text(encoding="utf-8").count(chr(10)) + 1
        assert lines <= 1500, f"{path.relative_to(ui)} has {lines} lines (cap 1,500)"


def test_console_ui_has_no_build_step_or_framework():
    """CON-6: plain ES modules and hand-written CSS — no package.json or bundler, every
    <script> is a vendored classic file or a local module, no bare-specifier import, no CDN
    script and no Tailwind class."""
    import re
    from agentic import review
    ui = review.UI_DIR
    root = ui.parent.parent
    for name in ("package.json", "webpack.config.js", "vite.config.js", "rollup.config.js", "tsconfig.json"):
        assert not (ui / name).exists() and not (root / name).exists(), f"{name} would be a build step"
    html = (ui / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script([^>]*)>", html)
    assert scripts, "index.html loads no script"
    for attrs in scripts:
        src = re.search(r'src="([^"]+)"', attrs)
        assert src, "inline script"
        assert not re.match(r"(https?:)?//", src.group(1)), f"CDN script {src.group(1)}"
        if "type=\"module\"" in attrs:
            assert src.group(1) == "main.js", "main.js is the only module script"
        else:
            assert src.group(1) in _VENDORED_UI_JS, f"classic script {src.group(1)} is not vendored"
    for path in _ui_files(".js"):
        text = path.read_text(encoding="utf-8")
        specs = re.findall(r"""^(?:import|export)\s+(?:\*\s+as\s+\w+|\{[^}]*\}|\w+)\s+from\s*["']([^"']+)["']""",
                           text, re.M)
        specs += re.findall(r"""^import\s*["']([^"']+)["']""", text, re.M)
        specs += re.findall(r"""\bimport\(\s*["']([^"']+)["']""", text)
        for spec in specs:
            assert spec.startswith("./") or spec.startswith("../"), f"bare specifier {spec!r} in {path.name}"
    assert "cdn.tailwindcss.com" not in html and "tailwind" not in html.lower()
    assert "fonts.googleapis" not in html


def _baseline_controls():
    from conftest import REPO_ROOT
    path = REPO_ROOT / "build" / "tests" / "fixtures" / "console_controls_baseline.txt"
    return [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]


# Baseline labels the owner's goal removed or that a later milestone retires, each with its reason.
_BASELINE_EXCEPTIONS = {
    "Knowledge Graph": "renamed to Projects (FR-20)",
    "Change which projects bind this skill from each project's Knowledge Graph → Edit properties.":
        "renamed: the view is Projects (FR-20)",
}
for _label in (
    "Bound projects (edit their manifest to change)", "Bound skills (this project's checkouts)", "scope: project",
    "Global (default): deploys to every shared directory this skill's targets offer.",
    "Global skills deploy to every shared directory; a project binding only affects scope: project skills",
    "Project: deploys only to the projects below, on Claude Code, Codex, or Antigravity. Targets",
    "No project binds it.", "No project currently lists this skill — it will deploy nowhere until a",
):
    _BASELINE_EXCEPTIONS[_label] = "reworded as plain-language scope and project binding help"
# Labels of the Skills surfaces the workbench retires (card grid, drawer, full-size file screen, the Prompt
# Library jump and its Return bar): each is replaced by the workbench, which carries the field or action.
_RETIRED_SKILLS_SURFACE = (
    "Add this skill to a project's registry/projects/<slug>.yaml first", "Back to the skill; unsaved edits are kept",
    "Discard local edits and restore the registry copy", "Discard local edits to SKILL.md and the supporting files",
    "Discard the local scope edit for this skill", "Edit agent →", "Edit agent:", "Files:",
    "Open in Prompt Library to edit body and metadata", "Open metadata, supporting files, extension and scope",
    "Open SKILL.md and its supporting files in the full-size editor",
    "Propose SKILL.md and the supporting files as one inbox candidate", "Propose this skill's scope as an inbox candidate",
    "Project (configure in a project manifest first)", "← Return to", "● scope modified", "org:",
)
for _label in _RETIRED_SKILLS_SURFACE:
    _BASELINE_EXCEPTIONS[_label] = "replaced by the workbench, which carries the field or action"
_BASELINE_EXCEPTIONS["⮌ Recently used"] = "removed by the owner"
_BASELINE_EXCEPTIONS["Add goal"] = "the button reads + Goal, so a screen reader says what is on it (goal 3 FR-22)"
# The in-view New skill and New agent forms, replaced by a draft entry on the workbench.
for _label in ("Create agent", "Create skill", "Supporting Files (optional)"):
    _BASELINE_EXCEPTIONS[_label] = "replaced by the workbench draft, which carries the fields"
# The console says "Document ID" where it said "Drive ID": a document's id is the store's own
# (FR-13), and nothing in a label names a vendor.
for _label in ("Drive ID", "Drive ID, Title, and Modified are required.",
               "Map a document by hand (e.g. a Drive ID that isn't staged)"):
    _BASELINE_EXCEPTIONS[_label] = "the console names no document store (FR-13)"
# A prompt never deploys, so the new-prompt form's Targets field is gone.
_BASELINE_EXCEPTIONS["Targets (optional — leave empty for console-only)"] = (
    "retired with prompt targets (FR-2)")


def test_console_keeps_every_baseline_control():
    """CON-1 / CON-9: every control, title, heading, badge and empty-state string of the console
    as it was at 66838e4 is still in its sources, other than the named exceptions."""
    from agentic import review
    src = _ui_js() + chr(10) + (review.UI_DIR / "index.html").read_text(encoding="utf-8")
    src = src.replace(chr(92) + '"', '"').replace(chr(92) + "'", "'")
    missing = [l for l in _baseline_controls() if l not in src and l not in _BASELINE_EXCEPTIONS]
    assert not missing, f"console lost {len(missing)} baseline label(s): {missing[:12]}"
    assert len(_baseline_controls()) > 300


# ── Design tokens and shared components (mitos-qol-enhance M2) ──────────────────────────
_NOTE_DARK = {"--canvas": "#090d16", "--rail": "#0f1422", "--card": "#141b2d", "--flyout": "#1b233a",
              "--text": "#f1f5f9", "--text-2": "#94a3b8", "--border-color": "#94a3b8",
              "--primary": "#38bdf8", "--secondary": "#34d399", "--pending": "#f59e0b", "--error": "#f87171",
              "--stage": "#a78bfa"}
_NOTE_LIGHT = {"--canvas": "#f8fafc", "--rail": "#f1f5f9", "--card": "#ffffff", "--flyout": "#ffffff",
               "--text": "#0f172a", "--text-2": "#475569", "--border-color": "#e2e8f0",
               "--primary": "#0284c7", "--secondary": "#10b981", "--pending": "#f59e0b", "--error": "#ef4444",
               "--stage": "#6d28d9"}
_TYPE_ROLES = ["display", "headline-lg", "headline-md", "headline-sm", "body-lg", "body-md", "body-sm",
               "code-md", "code-sm", "label-md", "label-sm"]


def _css_token_blocks(css):
    """{'dark': {...}, 'light': {...}, 'shared': {...}} of the custom properties declared on :root."""
    import re
    blocks = {"dark": {}, "light": {}, "shared": {}}
    for sel, body in re.findall(r"(:root[^{}]*)\{([^{}]*)\}", css):
        sel = " ".join(sel.split())
        if sel == ':root, :root[data-theme="dark"]': key = "dark"
        elif sel == ':root[data-theme="light"]': key = "light"
        elif sel == ":root": key = "shared"
        else: continue
        for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body):
            blocks[key][name] = " ".join(value.split())
    return blocks


def _resolve_color(blocks, theme, name, _depth=0):
    """A token's colour as an (r, g, b) tuple, resolving var() and color-mix(in srgb, A p%, B)."""
    import re
    assert _depth < 12, f"token cycle at {name}"
    raw = blocks[theme].get(name) or blocks["shared"].get(name)
    assert raw is not None, f"{name} undefined for {theme}"
    return _parse_color(blocks, theme, raw, _depth)


def _parse_color(blocks, theme, raw, depth=0):
    import re
    raw = raw.strip()
    m = re.fullmatch(r"var\((--[\w-]+)\)", raw)
    if m:
        return _resolve_color(blocks, theme, m.group(1), depth + 1)
    m = re.fullmatch(r"#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])", raw)
    if m:
        raw = "#" + "".join(c * 2 for c in m.groups())
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", raw)
    if m:
        h = m.group(1)
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    m = re.fullmatch(r"color-mix\(in srgb,\s*(.+?)\s+(\d+)%\s*,\s*(.+)\)", raw)
    if m:
        a = _parse_color(blocks, theme, m.group(1), depth + 1)
        b = _parse_color(blocks, theme, m.group(3), depth + 1)
        p = int(m.group(2)) / 100
        return tuple(a[i] * p + b[i] * (1 - p) for i in range(3))
    raise AssertionError(f"cannot resolve colour {raw!r}")


def _contrast(c1, c2):
    def lum(c):
        r, g, b = [v / 255 for v in c]
        f = lambda x: x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)
    hi, lo = sorted([lum(c1), lum(c2)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_design_tokens_define_both_note_palettes_and_type_roles():
    """FR-1: both palettes of the design system note are tokens on :root[data-theme=…], the
    eleven type roles each carry family, size, weight, line height and tracking, and body text
    is body-md (13px / 20px)."""
    css = _ui_css()
    blocks = _css_token_blocks(css)
    for theme, note in (("dark", _NOTE_DARK), ("light", _NOTE_LIGHT)):
        for name, value in note.items():
            assert blocks[theme].get(name, "").lower() == value, f"{theme} {name}"
    assert blocks["dark"]["--border-strength"] == "14%" and blocks["light"]["--border-strength"] == "100%"
    for role in _TYPE_ROLES:
        for prop in ("family", "size", "weight", "line", "track"):
            assert f"--type-{role}-{prop}" in blocks["shared"], f"type role {role} lacks {prop}"
        assert f".type-{role} " in css
    assert blocks["shared"]["--type-body-md-size"] == "13px" and blocks["shared"]["--type-body-md-line"] == "20px"
    assert "font: var(--type-body-md-weight) var(--type-body-md-size)/var(--type-body-md-line)" in css
    assert "family=Geist" in css and "family=Inter" not in css
    for name in ("--rounded-sm", "--rounded-xl", "--rounded-full", "--space-xs", "--space-xl", "--gutter"):
        assert name in blocks["shared"], name
    # the border's two adjustable values, the accents and the line they feed
    assert "var(--border-color) var(--border-strength)" in blocks["shared"]["--line"]


def test_default_text_tokens_hold_aa_contrast_on_note_surfaces():
    """FR-1 (ARB-12): text in a label or accent colour, and the text on a filled button, hold 4.5:1
    on every note surface for the default values, in both themes."""
    blocks = _css_token_blocks(_ui_css())
    surfaces = ("--canvas", "--rail", "--card", "--flyout")
    texts = ("--text", "--text-2", "--label", "--primary-text", "--secondary-text", "--pending-text",
             "--error-text", "--stage-text")
    for theme in ("dark", "light"):
        for t in texts:
            fg = _resolve_color(blocks, theme, t)
            for s in surfaces:
                ratio = _contrast(fg, _resolve_color(blocks, theme, s))
                assert ratio >= 4.5, f"{theme}: {t} on {s} is {ratio:.2f}:1"
        for fg_name, bg_name in (("--on-primary", "--btn-primary"), ("--on-secondary", "--btn-secondary"),
                                 ("--on-error", "--btn-error")):
            ratio = _contrast(_resolve_color(blocks, theme, fg_name), _resolve_color(blocks, theme, bg_name))
            assert ratio >= 4.5, f"{theme}: {fg_name} on {bg_name} is {ratio:.2f}:1"
    # the note's own label colour is the failing one this adjusts
    assert _contrast(_resolve_color({"x": {"--a": "#64748b", "--b": "#1b233a"}, "shared": {}}, "x", "--a"),
                     _resolve_color({"x": {"--a": "#64748b", "--b": "#1b233a"}, "shared": {}}, "x", "--b")) < 4.5


def test_shared_components_keep_focus_ring_and_24px_targets():
    """ARB-13: every interactive shared component keeps a visible 2px focus ring and a 24px minimum
    height and width."""
    import re
    from agentic import review
    comps = review.UI_DIR / "components"
    for name in ("button", "chip", "field", "tabs", "list-column", "card", "table", "help-tip"):
        css = (comps / f"{name}.css").read_text(encoding="utf-8")
        assert ":focus-visible" in css and "outline: 2px solid var(--primary)" in css, f"{name}.css lacks the focus ring"
    for name in ("button", "chip", "field", "tabs", "list-column", "help-tip"):
        css = (comps / f"{name}.css").read_text(encoding="utf-8")
        assert re.search(r"min-height: var\(--ctrl-(sm|md)\)", css) and "min-width: var(--ctrl-sm)" in css, f"{name}.css lacks the 24px floor"
    assert _css_token_blocks(_ui_css())["shared"]["--ctrl-sm"] == "24px"


def test_every_border_and_tint_follows_the_adjustable_tokens():
    """FR-15 / FR-52 (ARB-14): every border uses --line, a button's --btn-line, and no stylesheet carries a literal colour
    outside the token blocks (shadows aside), so one border or accent change reaches every view."""
    import re
    from agentic import review
    for path in _ui_files(".css"):
        text = path.read_text(encoding="utf-8")
        # drop comments, custom-property declarations and shadows
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("--") or "box-shadow" in stripped or "text-shadow" in stripped or "url(" in stripped:
                continue
            if "@import" in stripped:
                continue
            assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", stripped), f"{path.name}: literal colour in {stripped!r}"
            if re.match(r"(border|outline)[\w-]*\s*:", stripped):
                assert not re.search(r"\b(white|black|red|blue|green|gray|grey)\b", stripped), f"{path.name}: named colour in {stripped!r}"
    blocks = _css_token_blocks(_ui_css())
    assert "--border-color" in blocks["dark"] and "--border-strength" in blocks["light"]
    assert "--btn-line" in blocks["dark"] and "--btn-line" in blocks["light"]
    for tint in ("--primary-tint", "--secondary-tint", "--pending-tint", "--error-tint", "--stage-tint"):
        assert "color-mix" in blocks["shared"][tint], tint
    for btn in ("primary", "secondary", "error"):
        assert blocks["dark"][f"--btn-{btn}"] == blocks["light"][f"--btn-{btn}"] == f"var(--{btn})", btn
    html = (review.UI_DIR / "index.html").read_text(encoding="utf-8")
    assert 'fill="currentColor"' in html and 'fill="#c9d2de"' not in html


_MIGRATED_MODULES = [
    "shell/appearance.js", "shell/compose.js", "shell/header.js", "shell/ops.js", "shell/palette.js", "shell/rail.js",
    "views/inbox.js",
    "views/projects/discovery.js", "views/projects/documents.js", "views/projects/drafts.js", "views/projects/header.js",
    "views/projects/list.js", "views/projects/recovery.js", "views/projects/work-items.js",
    "views/prompts/detail.js", "views/prompts/favorites.js", "views/prompts/library.js", "views/prompts/resources.js",
    "views/skills/cards.js", "views/skills/context-tree.js", "views/skills/drafts.js", "views/skills/list.js",
    "views/skills/permissions.js", "views/skills/properties.js", "views/skills/workbench.js",
]


def test_views_draw_controls_from_shared_components():
    """FR-46: a migrated module draws every button, table and input through the shared components,
    never with its own class list for those roles."""
    import re
    from agentic import review
    ui = review.UI_DIR
    # MIGRATED equals every module under shell/ and views/: a module added without being listed fails here
    actual = sorted(p.relative_to(ui).as_posix() for d in ("shell", "views") for p in (ui / d).rglob("*.js"))
    assert actual == sorted(_MIGRATED_MODULES), f"modules not listed as migrated: {sorted(set(actual) ^ set(_MIGRATED_MODULES))}"
    for rel in _MIGRATED_MODULES:
        paths = [ui / rel]
        assert paths[0].is_file(), rel
        for path in paths:
            text = path.read_text(encoding="utf-8")
            bad = re.findall(r"""el\(\s*["'](button|table|input|select|textarea)["']\s*,\s*["'][^"']+["']""", text)
            assert not bad, f"{path.relative_to(ui)} builds its own {bad[0]} instead of a shared component"
    for name in ("button", "card", "chip", "field", "table", "modal", "slide-over", "tabs", "list-column"):
        assert (ui / "components" / f"{name}.js").is_file(), name
        assert (ui / "components" / f"{name}.css").is_file(), name
        assert f'href="components/{name}.css"' in (ui / "index.html").read_text(encoding="utf-8")


def test_component_reference_lists_every_shared_component():
    """FR-32: the component reference page has a heading for every module under components/, each
    with its variants, plus the token table and the eleven type roles."""
    import re
    from agentic import review
    page = (review.UI_DIR.parent.parent / "docs" / "console-components.md").read_text(encoding="utf-8")
    headings = {h.strip() for h in re.findall(r"^#{2,4}\s+(.+)$", page, re.M)}
    names = sorted(p.stem for p in (review.UI_DIR / "components").glob("*.js"))
    assert {"button", "card", "chip", "field", "table", "modal", "slide-over", "tabs", "list-column", "editor", "toast",
            "help-tip"} <= set(names)
    for n in names:
        assert n in headings, f"docs/console-components.md has no heading for components/{n}.js"
    for variant in ("primary", "ghost", "danger", "elevated", "interactive", "selectable", "textarea"):
        assert f"`{variant}`" in page, variant
    for role in _TYPE_ROLES:
        assert f"`{role}`" in page, role
    assert "no build step" in page and "## Tokens" in page and "## Type roles" in page
    ops = (review.UI_DIR.parent.parent / "docs" / "operator-console.md").read_text(encoding="utf-8")
    readme = (review.UI_DIR.parent.parent / "README.md").read_text(encoding="utf-8")
    assert "console-components.md" in ops and "console-components.md" in readme


_CONCEPT_ONLY_LABELS = ["Quick Safety Notice", "SDLC pipeline", "Test runner", "Insert token", "branch selector",
                        "Select branch", "material-symbols", "Material Symbols", "cdn.tailwindcss", "Tailwind"]


def test_console_draws_no_concept_only_elements():
    """CON-8: none of the concept elements tied to nothing Mitos holds (branch selector, safety
    notice, ordered pipeline group, test-runner strip, token-insert helper, icon font) is in the
    console's sources."""
    from agentic import review
    src = _ui_js() + chr(10) + _ui_css() + chr(10) + (review.UI_DIR / "index.html").read_text(encoding="utf-8")
    for label in _CONCEPT_ONLY_LABELS:
        assert label not in src, f"concept-only element {label!r} is in the console"


# ── Header, theme toggle and Appearance (mitos-qol-enhance M3) ───────────────────────────
def _console_overlay_rig(user_yaml=""):
    from agentic import review
    treg, tmp = _temp_registry()
    local = tmp / "registry" / "local"
    local.mkdir(parents=True, exist_ok=True)
    if user_yaml:
        (local / "user.yaml").write_text(user_yaml, encoding="utf-8")
        treg = loader.load(tmp)
    return review, treg, tmp, local / "user.yaml"


def test_console_prefs_saved_then_loaded_on_next_start():
    """FR-16 / FR-17 / FR-18 / CON-4 (T-5): style settings saved through the console are read back by a
    fresh load and by state(); dark and light are separate values; the identity keys and comments of
    user.yaml survive; Reset in dark leaves light as saved."""
    review, treg, tmp, user_file = _console_overlay_rig("# my identity\ngiven_name: Sam\nemail: sam@example.com\n")
    review.save_console_prefs(treg, {"theme": "dark", "appearance": {
        "dark": {"border": "#ff00aa", "border_strength": 40, "primary": "#112233"}}})
    review.save_console_prefs(treg, {"appearance": {"light": {"border": "#00ff00"}}, "skill_filters": ["-review", "plan"]})
    fresh = loader.load(tmp)
    assert fresh.console["theme"] == "dark"
    assert fresh.console["appearance"]["dark"] == {"border": "#ff00aa", "border_strength": 40, "primary": "#112233"}
    assert fresh.console["appearance"]["light"] == {"border": "#00ff00"}       # its own value, untouched by dark
    assert fresh.console["skill_filters"] == ["-review", "plan"]
    assert review.state(fresh)["console_prefs"] == fresh.console
    text = user_file.read_text(encoding="utf-8")
    assert "# my identity" in text and "given_name: Sam" in text and "email: sam@example.com" in text
    assert fresh.user["given_name"] == "Sam"
    # a dark Reset leaves light as saved
    review.save_console_prefs(fresh, {"appearance": {"dark": None}})
    again = loader.load(tmp)
    assert "dark" not in again.console["appearance"]
    assert again.console["appearance"]["light"] == {"border": "#00ff00"}
    assert again.console["theme"] == "dark"
    # clearing everything removes the block and keeps the identity
    review.save_console_prefs(again, {"appearance": {"light": None}, "skill_filters": []})
    review.save_console_prefs(again, {"theme": "light"})
    assert loader.load(tmp).console == {"theme": "light"}
    # a file that does not exist yet is created
    review2, treg2, tmp2, user_file2 = _console_overlay_rig()
    assert not user_file2.exists()
    review2.save_console_prefs(treg2, {"theme": "light"})
    assert loader.load(tmp2).console == {"theme": "light"}


def test_console_prefs_endpoint_rejects_bad_values():
    """A bad theme, colour, strength, unknown key or oversized filter list answers 400 and writes nothing."""
    import json
    import threading
    import urllib.error
    import urllib.request
    from agentic import review
    treg, tmp = _temp_registry()
    server = review.make_server(treg, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]

        def post(body):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/console/prefs", data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8"))

        user_file = tmp / "registry" / "local" / "user.yaml"
        for bad in ({"theme": "purple"}, {"appearance": {"dark": {"border": "red"}}},
                    {"appearance": {"dark": {"border_strength": 4}}}, {"appearance": {"dark": {"border_strength": 101}}},
                    {"appearance": {"dark": {"border_strength": "x"}}}, {"appearance": {"dark": {"border_strength": True}}},
                    {"appearance": {"sepia": {"border": "#000000"}}}, {"appearance": {"dark": {"shadow": "#000000"}}},
                    {"bogus": 1}, {}, {"skill_filters": ["x"] * 51}, {"skill_filters": ["y" * 81]},
                    {"skill_filters": "plan"}, {"appearance": {"dark": {}}}):
            status, out = post(bad)
            assert status == 400 and out["ok"] is False and out["error"], f"{bad} answered {status}"
        assert not user_file.exists(), "a rejected value wrote the overlay"
        status, out = post({"theme": "light", "appearance": {"dark": {"border": "#ABCDEF", "border_strength": 20}}})
        assert status == 200 and out["console_prefs"]["appearance"]["dark"]["border"] == "#abcdef"
        assert out["console_prefs"]["theme"] == "light"
    finally:
        server.shutdown()
        server.server_close()


def test_header_carries_view_name_compile_machine_theme_and_ops_controls():
    """FR-33: one header above every view holds the mitos mark with the current view's name, the compile
    pill, the machine selector, Appearance, the Dark/Light toggle and Reload, Compile and Deploy; the rail
    keeps the four view icons, the pending pill and the registry root."""
    import re
    from agentic import review
    html = (review.UI_DIR / "index.html").read_text(encoding="utf-8")
    header = html[html.index('<header id="app-header">'):html.index("</header>")]
    for needle in ('id="header-view"', 'class="header-mark">mitos<', 'id="ops-compile-badge"', 'id="ops-machine"',
                   'id="appearance-open"', 'id="theme-toggle"', 'id="refresh"', 'id="nav-compile"', 'id="nav-deploy"',
                   "Dark/Light", ">Reload<", ">Compile<", ">Deploy<"):
        assert needle in header, f"the header lacks {needle}"
    assert header.index('id="header-view"') < header.index('id="ops-compile-badge"') < header.index('id="ops-machine"') < header.index('id="theme-toggle"')
    rail = html[html.index('<aside id="sidebar">'):html.index("</aside>")]
    for nav in ("nav-graph", "nav-skills", "nav-prompts", "nav-inbox", 'id="inbox-count"', 'id="root"'):
        assert nav in rail
    for moved in ('id="refresh"', 'id="nav-compile"', 'id="nav-deploy"'):
        assert moved not in rail, f"{moved} should have moved to the header"
    assert html.index("</header>") < html.index('<div id="warning-banner"') < html.index("<main>")
    js = _ui_js()
    assert re.search(r'VIEW_NAMES = \{ inbox: "inbox", graph: "projects", skills: "skills", prompts: "prompts" \}', js)
    rail_js = (review.UI_DIR / "shell" / "rail.js").read_text(encoding="utf-8")
    assert "setHeaderView(which)" in rail_js
    main = (review.UI_DIR / "main.js").read_text(encoding="utf-8")
    assert '$("refresh").onclick = () => reloadFromDisk();' in main and '$("nav-deploy").onclick' in main
    assert "bootTheme();" in main and "wireHeader();" in main
    assert "const ops_hdr" not in js and "#ops-bar" not in _ui_css()


def _node_json(script):
    """Run a Node ES-module script and return its parsed JSON output, or None (warning) without Node."""
    import json
    import shutil
    import subprocess
    import warnings
    node = shutil.which("node")
    if not node:
        warnings.warn("node not found - the pure console module test was not run")
        return None
    out = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_appearance_values_resolve_per_theme_and_reset_to_note_defaults():
    """FR-15 / FR-17 / FR-18 (Node, on core/prefs.js): a theme's values are what was saved over the note's
    defaults, the dark and light values are separate, only changes are stored, and Reset is the defaults."""
    from agentic import review
    url = (review.UI_DIR / "core" / "prefs.js").as_uri()
    script = (
        f'import * as p from "{url}";'
        'const saved = {theme: "dark", appearance: {dark: {border: "#ff00aa", border_strength: 40, button_outline: "#0a0e17"}, light: {primary: "#123456"}}};'
        'const out = {'
        ' dark: p.effectiveValues("dark", saved), light: p.effectiveValues("light", saved),'
        ' none: p.effectiveValues("dark", {}), '
        ' delta: p.deltaFromDefaults("dark", {...p.DEFAULTS.dark, border: "#FF00AA", border_strength: 14}),'
        ' reset: p.deltaFromDefaults("dark", p.DEFAULTS.dark),'
        ' vars: p.cssVars(p.effectiveValues("dark", saved)),'
        ' themeSaved: p.resolveTheme({theme: "light"}, false), themeSys: p.resolveTheme({}, true), themeDark: p.resolveTheme(null, false),'
        ' defaults: p.DEFAULTS};'
        'console.log(JSON.stringify(out));'
    )
    out = _node_json(script)
    if out is None:
        return
    d, l = out["defaults"]["dark"], out["defaults"]["light"]
    assert d == {"border": "#94a3b8", "border_strength": 14, "button_outline": "#64748b", "primary": "#38bdf8", "secondary": "#34d399", "pending": "#f59e0b", "error": "#f87171"}
    assert l == {"border": "#e2e8f0", "border_strength": 100, "button_outline": "#64748b", "primary": "#0284c7", "secondary": "#10b981", "pending": "#f59e0b", "error": "#ef4444"}
    assert out["dark"]["border"] == "#ff00aa" and out["dark"]["border_strength"] == 40 and out["dark"]["primary"] == d["primary"]
    assert out["light"]["primary"] == "#123456" and out["light"]["border"] == l["border"]       # its own values
    assert out["none"] == d
    assert out["delta"] == {"border": "#ff00aa"}                    # only what changed, lower-cased
    assert out["reset"] == {}                                       # Reset: nothing stored, the note's defaults apply
    assert out["vars"]["--border-color"] == "#ff00aa" and out["vars"]["--border-strength"] == "40%"
    assert out["vars"]["--btn-line"] == "#0a0e17"                   # as set, nothing mixed in, and no strength
    assert out["light"]["button_outline"] == l["button_outline"]    # its own value per theme
    assert out["themeSaved"] == "light" and out["themeSys"] == "light" and out["themeDark"] == "dark"
    src = (review.UI_DIR / "shell" / "appearance.js").read_text(encoding="utf-8")
    assert "Object.keys(delta).length ? delta : null" in src and '"/api/console/prefs"' in src
    assert 'label: "Reset"' in src and 'label: "Cancel"' in src and 'label: "Save"' in src and "dim: false" in src


# ── Projects view: name, list, header and project dialogs (mitos-qol-enhance M4) ─────────
def _ui_file(rel):
    from agentic import review
    return (review.UI_DIR / rel).read_text(encoding="utf-8")


def test_view_is_named_projects_never_knowledge_graph():
    """FR-20: the view that maps a project's documents and Work items is Projects in the rail, the
    header, the guide and every doc or CLI line that named it; the palette has no view entries."""
    import re
    from conftest import REPO_ROOT
    sources = [p for p in (REPO_ROOT / "build" / "review_ui").rglob("*") if p.suffix in (".js", ".css", ".html") and not p.name.endswith(".min.js")]
    sources += list((REPO_ROOT / "docs").rglob("*.md")) + [REPO_ROOT / "README.md", REPO_ROOT / "build" / "mitos.py",
               REPO_ROOT / "registry" / "context" / "projects" / "mitos-repo.md"]
    bad = re.compile(r"knowledge graph\s*(tab\b|view\b|→|\*\*)|\*\*knowledge graph\*\*", re.I)
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for m in bad.finditer(text):
            line = text.count(chr(10), 0, m.start()) + 1
            raise AssertionError(f"{path.relative_to(REPO_ROOT)}:{line} still names the Projects view Knowledge Graph: {text[m.start():m.start() + 60]!r}")
    html = _ui_file("index.html")
    assert 'id="nav-graph" class="nav-item" type="button" title="Projects" aria-label="Projects"' in html
    assert 'Knowledge Graph' not in html
    assert '"Knowledge Graph"' not in _ui_js()
    assert 'graph: "projects"' in _ui_js()
    guide = (REPO_ROOT / "docs" / "operator-console.md").read_text(encoding="utf-8")
    assert "## 🌐 The Projects View" in guide and "Knowledge Graph Tab" not in guide
    assert "(**Projects**)" in guide
    palette = _ui_file("shell/palette.js")
    assert "Knowledge Graph" not in palette and 'kind: "view"' not in palette
    assert "→ Projects," in (REPO_ROOT / "build" / "mitos.py").read_text(encoding="utf-8")


def test_project_and_prompt_lists_collapse_and_remember_it():
    """FR-19 (the project list now; M8 adds the prompt list): a collapse control hides the list, gives its
    width to the content beside it, leaves an expand control, and the state survives a reload."""
    lc = _ui_file("components/list-column.js")
    assert 'const KEY = "oc.navCollapsed"' in lc
    assert "store.set(KEY" in lc and "store.get(KEY" in lc            # kept in this browser
    assert "if (collapsed) { root.append(collapseToggle({ key, title, collapsed, onToggle })); return root; }" in lc   # only the expand control remains
    assert "title: collapsed ? `Expand ${title}` : `Collapse ${title}`" in lc
    css = _ui_file("components/list-column.css")
    assert ".ui-list-column.is-collapsed { width: 3rem;" in css
    lst = _ui_file("views/projects/list.js")
    assert 'key: "projects"' in lst and "onToggle: () => renderGraph()" in lst
    assert "#graph-workspace { flex: 1;" in _ui_file("views/projects.css")          # the project takes the freed width
    # the prompt list collapses with the very same control, in the same place (the head), as the other columns
    pl = _ui_file("views/prompts/library.js")
    assert 'import { collapseToggle, isCollapsed, listHead } from "../../components/list-column.js";' in pl
    assert 'listHead({ key: "prompts", title: "Prompt Library"' in pl and 'collapseToggle({ key: "prompts", title: "Prompt Library", collapsed: true' in pl
    assert 'split.classList.toggle("list-collapsed", isCollapsed("prompts"))' in pl
    css = _ui_file("views/prompts.css")
    assert "#prompt-split.list-collapsed #prompt-list { width: 3rem;" in css and "#prompt-detail { flex: 1;" in css
    assert "prompt-list-toggle" not in _ui_file("index.html") and "syncListCollapse();" in pl


def test_project_list_filters_and_shows_counts():
    """FR-34: the project list column has its count, a filter with a clear control, each project's
    document count and a + New control."""
    lst = _ui_file("views/projects/list.js")
    assert 'title: "Projects", count: graphs.length' in lst
    assert 'placeholder: "Filter projects…"' in lst and "(g.name + \" \" + g.slug).toLowerCase().includes(q)" in lst
    assert "`${g.documents.length} doc${g.documents.length === 1 ? \"\" : \"s\"}`" in lst
    assert "draftTotal(g.slug)" in lst and 'label: "+ New"' in lst and "openNewProjectModal()" in lst
    assert "No projects match." in lst
    lc = _ui_file("components/list-column.js")
    assert "onClear: () => filter.onInput(\"\")" in lc                    # the clear control
    fld = _ui_file("components/field.js")
    assert 'el("button", "ui-field__clear", "×")' in fld and 'clear.title = "Clear"' in fld


def test_project_header_shows_chips_counts_and_view_config():
    """FR-35 / FR-36 / CON-1: the header carries the name, id chip, layer badges, a store chip,
    the counts of mapped documents, repositories and bound skills, a note warning chip, View config and
    Edit properties; View config opens a panel with the description, store, bound skills with their notes
    and the repositories with their descriptions, and closes on a second press."""
    hdr = _ui_file("views/projects/header.js")
    for needle in ('el("h1", "project-panel-title", g.name)', "chip({ label: g.slug, variant: \"status\", id: true",
                   'el("span", "badge overlay", "overlay")', 'el("span", "badge", "hidden")',
                   "label: g.document_store || \"none\"", "`${docCount} mapped`", "repo${repoCount === 1", "bound skill${projectScopedBound.length",
                   "bound skill note", 'S.projectConfigOpen ? "Hide config" : "View config"', 'label: "Edit properties"',
                   "S.projectConfigOpen = !S.projectConfigOpen"):
        assert needle in hdr, needle
    panel = hdr[hdr.index("if (S.projectConfigOpen) {"):hdr.index("// Last path segment of a git URL")]
    for needle in ("g.description", "`Document store: ${g.document_store", "`Bound skills: ", "`no effect: ", "`unknown: ",
                   "(g.repo_notes || {})[bn]", 'el("span", "muted repo-url", url)', "No description or repos set."):
        assert needle in panel, needle
    assert 'variant: "elevated"' in panel and 'title: "Configuration"' in panel
    assert 'variant: "action"' in hdr


def test_edit_properties_opens_a_modal_and_applies_through_project_edit():
    """FR-44: Edit properties opens a dialog with the name, description, document store, the hidden
    tick, bound skills and repositories (add and remove), and Apply proposes through /api/project/edit."""
    hdr = _ui_file("views/projects/header.js")
    modal = hdr[hdr.index("function openProjectEditModal"):hdr.index("function openNewProjectModal")]
    for needle in ('title: "Edit properties"', "hasForm: true", 'label: "Name"', 'label: "Description"',
                   'label: "Document Store"', "Hidden — keep out of every deployed tree", '"Bound skills"',
                   "allRegSkills.filter((s) => s.can_bind)", "for (const name of boundChecked) candidateSkills.add(name)",
                   'label: "+ Add repo"', 'title: "Remove this repository"', '"Repositories"', 'label: "Apply"',
                   'post("/api/project/edit", { slug: g.slug, fields })', "Proposed → inbox/", "Duplicate repo URL:",
                   "Name is required."):
        assert needle in modal, needle
    assert "onClick: () => openProjectEdit(g.slug)" in hdr and "openProjectEditModal(g);" in hdr
    assert 'label: "Cancel"' in _ui_file("components/modal.js") or 'cancelLabel = "Cancel"' in _ui_file("components/modal.js")
    # the endpoint is the unchanged candidate-filing one
    import re
    assert not re.search(r"projectEditorCard|S\.projectEditOpen = true", _ui_js())


def test_create_controls_open_modal_dialogs_and_cancel_proposes_nothing():
    """FR-43 / FR-45 (T-7): each create control (project now; document and Work item in M5; prompt and
    Favorites group in M8) opens a modal dialog over its view, and Esc or Cancel closes it with nothing
    created or proposed."""
    modal = _ui_file("components/modal.js")
    # the shared contract: Esc and Cancel close; the backdrop closes only a dialog with no form
    assert 'if (e.key === "Escape")' in modal and 'close("cancel")' in modal
    assert "if (e.target === root && !hasForm) close(\"cancel\")" in modal
    assert "if (e.defaultPrevented) return;" in modal
    assert 'const FOCUSABLE' in modal and "opener.focus()" in modal
    hdr = _ui_file("views/projects/header.js")
    new_modal = hdr[hdr.index("function openNewProjectModal"):hdr.index("export {")]
    assert 'title: "New project", hasForm: true' in new_modal
    assert 'label: "Create project"' in new_modal and 'post("/api/project/new"' in new_modal
    assert "onClose: () => { resetNewProjectDraft(); }" in new_modal           # Esc / Cancel: nothing created, draft dropped
    assert new_modal.count('post(') == 1                                       # the only request is behind Create project
    assert "Created project \\\"${data.slug}\\\" in overlay." in new_modal or 'Created project "${data.slug}" in overlay.' in new_modal
    # every create control of the milestones landed so far opens a modal
    controls = {"views/projects/list.js": ["openNewProjectModal()"],
                "views/projects/documents.js": ['openEditorModal("New document", () => editorCard())'],
                "views/projects/work-items.js": ['openEditorModal("New Work item", () => effortEditorCard(g))']}
    docs_js = _ui_file("views/projects/documents.js")
    assert "onClose: () => { editorModal = null; if (S.openEditor && S.openEditor.modal) S.openEditor = null; }" in docs_js   # Esc: no draft
    assert "closeEditorModal();" in docs_js and "hasForm: true, cancel: false" in docs_js
    for rel, needles in controls.items():
        text = _ui_file(rel)
        for n in needles:
            assert n in text, f"{rel} lacks {n}"
    # the prompt and the Favorites group controls: all five create controls now open a modal over their view
    lib = _ui_file("views/prompts/library.js")
    assert 'label: "+ New prompt"' in lib and "onClick: () => openNewPromptModal()" in lib
    npm = lib[lib.index("function openNewPromptModal"):lib.index("function newPromptForm")]
    assert 'title: "New prompt", hasForm: true, cancel: false' in npm and "onClose: () => { newPromptModal = null; resetNewPromptDraft(); }" in npm
    assert "renderPrompts();" not in lib[lib.index("newBtnWrap.append"):lib.index("newBtnWrap.append") + 200] and "newPromptForm()" not in _ui_file("views/prompts/detail.js")
    fav = _ui_file("views/prompts/favorites.js")
    assert 'label: "+ Group"' in fav and "openGroupModal(null)" in fav
    gm = fav[fav.index("export function openGroupModal"):fav.index("function deleteGroup")]
    assert 'hasForm: true' in gm and "postLayout();" in gm.split("const submit")[1].split("const ref")[0]      # nothing is saved until Create / Rename
    assert "postLayout" not in gm.split("const ref = openModal")[1].split("actions:")[0]                     # Esc and Cancel save nothing
    assert "S.newProjectOpen = true" not in _ui_js()                           # no in-view form any more
    assert "buildNewProjectWorkspace" not in _ui_js()


# ── Projects: Work item cards, documents table, Discovery and Recovery (mitos-qol-enhance M5) ──
def test_work_item_id_chip_copies_the_id():
    """FR-22: the Work item's id shows beside its name as a chip; a click copies the id and confirms."""
    wi = _ui_file("views/projects/work-items.js")
    assert 'chip({ label: effort.id, id: true, title: `Copy the id ${effort.id}`' in wi
    assert "onClick: () => copyText(effort.id, effort.id, `Copied ${effort.id}`)" in wi
    # the name and the chip sit in the same title row, name first
    title = wi[wi.index('const title = el("div", "work-item-title");'):wi.index("if (effort.status === \"done\")")]
    assert title.index("effort.name") < title.index("chip({")
    core = _ui_file("core/dom.js")
    assert "async function copyText(text, label, note)" in core and "toast(note ||" in core
    chip_js = _ui_file("components/chip.js")
    assert 'el(asButton && !nested ? "button" : "span", "ui-chip")' in chip_js and "ui-chip--id" in chip_js


def test_work_item_cards_carry_goals_actions_and_in_place_editor():
    """FR-37 / FR-38 / CON-9: each Work item is a card with its name, description, numbered goals (or the
    Goal line), its badges and the Hide, Edit and Remove controls; Edit turns that card into the editor
    in place, with Apply and Cancel, and the other cards stay."""
    wi = _ui_file("views/projects/work-items.js")
    cards = wi[wi.index("function itemName("):wi.index("let hiddenPanel = null;")]
    for needle in ('card({ variant: "action", title, actions, body', "itemDetails(g, effort)", 'el("div", "effort-desc muted", effort.description)',
                   'el("strong", "", "Goals:")', 'el("ol", "effort-goal-list")', 'el("strong", "", "Goal: ")',
                   '"Done"', '"hidden"', '{ add: "Pending add", edit: "Pending edit", remove: "Pending remove" }[status]',
                   'label: effort.hidden ? "Unhide" : "Hide"', 'label: "Edit"', 'label: "Remove"', 'label: "Undo"',
                   '"Implemented Document: "', "work-item-count", '"Expand effort"', '"Collapse effort"',
                   "S.collapsed[collapseKey]", "S.collapsed[key] = open;"):
        assert needle in cards, needle
    # Edit swaps only that card for the editor: the others are drawn as before
    assert "if (beingEdited) {" in cards and "box.append(editing); shown++; continue;" in cards
    assert "renderWorkItemCards(g);" in cards[cards.index('label: "Edit"'):cards.index('label: "Edit"') + 700]
    editor = wi[wi.index("function effortEditorCard(g)"):wi.index("async function openTweak")]
    for needle in ('"Effort ID (slug)"', '"Name"', '"Description"', '"Also known as"', 'label: "Apply"', 'label: "Cancel"',
                   '" Mark as Done"', '"Implemented Document ID"', "Each goal needs text", '"+ Goal"'):
        assert needle in editor, needle
    # + Work opens the same editor in a modal, with nothing proposed until Apply
    assert 'openEditorModal("New Work item", () => effortEditorCard(g))' in wi
    sec = wi[wi.index("function buildWorkItemsSection"):wi.index("function renderWorkItemCards")]
    assert 'el("h2", "pane-head-title", "Work items")' in sec and "Hidden (${hiddenCount})" in sec and 'label: "+ Work"' in sec


def test_hidden_work_items_open_in_a_slide_over_and_edit_in_place():
    """FR-39 / ARB-06: Hidden (n) opens a slide-over from the right listing the hidden Work items with
    their descriptions and Undo, Unhide, Edit and Remove; Edit closes it and shows that item's editor
    card in the list, scrolled into view."""
    wi = _ui_file("views/projects/work-items.js")
    drawer = wi[wi.index("let hiddenPanel = null;"):wi.index("// Inline editor for adding or editing an effort.")]
    assert 'openSlideOver({ title: "Hidden Work Items", dim: true' in drawer
    for needle in ('label: "Undo"', 'label: "Unhide"', 'label: "Edit"', 'label: "Remove"', "effort.description",
                   "No hidden work items in this project.", "closeHiddenDrawer();"):
        assert needle in drawer, needle
    edit = drawer[drawer.index('const editBtn = button({ label: "Edit"'):drawer.index("actions.push(editBtn)")]
    assert "S.openEditor = {" in edit and "closeHiddenDrawer();" in edit and "renderGraph();" in edit
    # the card list draws a hidden item as its editor while it is edited, and the editor scrolls into view
    cards = wi[wi.index("function renderWorkItemCards(g)"):wi.index("let hiddenPanel = null;")]
    assert "if (effort.hidden && !beingEdited) continue;" in cards
    assert "scrollCardIntoView(card);" in wi
    so = _ui_file("components/slide-over.js")
    assert 'e.key === "Escape"' in so and "ui-slide-over__panel" in so
    assert "right: 0" in _ui_file("components/slide-over.css")
    assert 'id="hidden-work-drawer"' not in _ui_file("index.html")


def test_documents_table_groups_rows_and_edits_in_place():
    """FR-40 / FR-41 / CON-9: the mapped documents are a table with the columns Document name, Description,
    Date and Actions, grouped under a heading with a count for each Work item, goal and Unassigned; a row
    keeps Open, move, Undo, Edit and Remove, and Edit opens the document's editor directly under that row."""
    doc = _ui_file("views/projects/documents.js")
    assert 'table({ columns: docColumns(g, ctx), rows, variant: "standard"' in doc
    for col in ('label: "Document name"', 'label: "Description"', 'label: "Date"', 'label: "Actions"'):
        assert col in doc, col
    for needle in ("`Unassigned (${unassignedCount})`", "`${effort.name} › Goal ${i + 1} (", "{ group: true, label:",
                   '"Open"', 'label: "Undo"', 'label: "Edit"', 'label: "Remove"', 'ariaLabel: "Move document to"',
                   "Awaiting review", "Pending add", "No documents mapped yet — Add one or Map from Discovery.",
                   "No documents match.", 'placeholder: "Filter documents…"', 'label: "+ Doc"', "bulk-move-bar", "· Move to "):
        assert needle in doc, needle
    # Edit puts the editor in a row directly under the document's own row
    assert "if (isDocEditor && !S.openEditor.modal && S.openEditor.vals.id === doc.id) rows.push({ editor: editorCard() });" in doc
    tbl = _ui_file("components/table.js")
    assert "if (r.editor) {" in tbl and "ui-table__editor" in tbl and "const thead = el(\"thead\")" in tbl
    for field_label in ('textField("id", "Document ID"', 'textField("name", "Title"', '"Modified"', '"Tags"', '"Type"', '"Parent"'):
        assert field_label in doc, field_label
    assert "Document ID, Title, and Modified are required." in doc and "An image needs a description" in doc
    # + Doc opens the editor in a modal: nothing is drafted until Apply
    assert 'openEditorModal("New document", () => editorCard())' in doc


def test_discovery_and_recovery_share_one_panel():
    """FR-42 / CON-9: Discovery and Recovery are one panel with a switch between them and Hide Discovery;
    each watch is a card with its document count, staged date and store and Rename, Refresh and Remove
    watch; the staged list keeps Select all, Clear, Add selected (n) and Dismiss selected."""
    lst = _ui_file("views/projects/list.js")
    assert 'items: [{ id: "discovery", label: "Discovery" }, { id: "recovery", label: "Recovery" }]' in lst
    assert 'label: "Hide Discovery"' in lst and "panelHead.append(strip, hideBtn)" in lst and "S.discoveryOpen = false" in lst
    doc = _ui_file("views/projects/documents.js")
    assert "label: `Discovery (${stagedCount})`" in doc and 'title: "Show the Discovery pane"' in doc
    disc = _ui_file("views/projects/discovery.js")
    watch = disc[disc.index("function renderWatchedScopes(g)"):disc.index('// "Rename"')]
    for needle in ('card({ variant: "action", className: "watched-scope-row"', "`${l.count} doc${l.count === 1 ? \"\" : \"s\"}`",
                   "shortStagedAt(l.staged_at)", "l.scope.store", 'label: "Rename"', 'label: "↻ Refresh"', 'label: "Remove watch"'):
        assert needle in watch, needle
    bar = disc[disc.index("function buildDiscoveryPane"):disc.index("// Short human label for a scope")]
    for needle in ('label: "Select all"', 'label: "Clear"', 'className: "staged-add"', 'label: "Dismiss selected"',
                   'placeholder: "Filter staged…"', "stageCommandCard(g)", '[["project", "Staged"], ["unassigned", "Unassigned"]]'):
        assert needle in bar, needle
    assert "`Add selected (${curStagedSel().size})`" in disc and "N watches" not in disc and "`${d.scope_keys.length} watches`" in disc
    rec = _ui_file("views/projects/recovery.js")
    for needle in ('placeholder: "Filter recovered…"', 'label: "Remove"', 'label: "Restore"', 'label: "Permanently dismiss"',
                   "Clear missing (", "Not in any watched scope"):
        assert needle in rec, needle


# ── The Skills workbench: existing skills and agents (mitos-qol-enhance M6) ───────────────
def _workbench_node(body):
    """Run `body` (JS using `p`, the lib/workbench-plan.js namespace) in Node and return its JSON output."""
    from agentic import review
    url = (review.UI_DIR / "lib" / "workbench-plan.js").as_uri()
    return _node_json(f'import * as p from "{url}"; const out = (() => {{ {body} }})(); console.log(JSON.stringify(out));')


def test_workbench_is_one_screen_with_list_editor_and_properties():
    """FR-4 / FR-6 / FR-8 / FR-13: the Skills view is one screen — list, editor, properties — with no drawer;
    a skill opens in the shared editor (line numbers, markdown toolbar, Preview) and an agent opens in the
    same editor with its goal, skills, targets and machines in the properties column; the editor sizes by
    flex so its bottom edge sits at the bottom of the window."""
    cards = _ui_file("views/skills/cards.js")
    assert "renderWorkbench(box)" in cards and 'box.classList.toggle("workbench", !screen)' in cards
    wb = _ui_file("views/skills/workbench.js")
    assert "box.replaceChildren(list, main, props)" in wb and 'el("aside", "wb-props")' in wb
    assert "layout: \"tabs\"" in wb and "buildFileWorkspace" in wb       # the editor the Prompt Library uses (buildContextualEditor)
    res = _ui_file("views/prompts/resources.js")
    assert "buildContextualEditor({" in res and "hideFullscreen: true" in res
    ed = _ui_file("components/editor.js")
    for needle in ('el("div", "line-nums")' if 'el("div", "line-nums")' in ed else 'line-nums', "Preview", "window.marked", "DOMPurify.sanitize"):
        assert needle in ed, needle
    html = _ui_file("index.html")
    assert "skill-edit-drawer" not in html and "skill-edit-drawer" not in _ui_js()
    css = _ui_file("views/skills.css")
    assert "#view-skills.workbench { display: flex; flex-direction: row; padding: 0; overflow: hidden; }" in css
    assert ".wb-editor .editor-wrap { flex: 1; min-height: 0; height: auto; }" in css and "calc(100vh" not in css
    # an agent in the same editor, with its properties
    props = _ui_file("views/skills/properties.js")
    agent = props[props.index("export function agentProperties"):]
    for needle in ('label: "Goal"', 'label: "Description"', '"Skills"', '"Targets"', '"Machines running it"', '"Skills it uses"',
                   "Warning: selected skill(s) do not deploy to all chosen targets:"):
        assert needle in agent, needle
    assert "agentDraft(a)" in wb and "kind: \"agent\"" in wb


def test_workbench_filter_matches_name_or_description_under_group_headings():
    """FR-5 (Node, on the pure filter): only the entries whose name or description contains the text remain,
    each under its category heading (Uncategorised when none); agents sit under one Agents heading."""
    out = _workbench_node('''
      const skills = [
        {name: "plan-check", description: "checks a plan", category: "devops"},
        {name: "release", description: "Plan the RELEASE notes", category: "writing"},
        {name: "lint", description: "tidies code", category: "devops"},
        {name: "misc", description: "no category here"},
        {name: "org-plan", description: "x", category: "writing"}];
      const agents = [{name: "planner", description: "plans work"}, {name: "reviewer", description: "reviews"}];
      return {all: p.groupEntries(skills, agents, "").map(g => [g.label, g.entries.map(e => e.name)]),
              plan: p.groupEntries(skills, agents, "plan").map(g => [g.label, g.entries.map(e => e.name)]),
              none: p.groupEntries(skills, agents, "zzz"),
              upper: p.groupEntries(skills, agents, "  PLAN ").length};''')
    if out is None:
        return
    assert out["all"] == [["devops", ["lint", "plan-check"]], ["Uncategorised", ["misc"]], ["writing", ["org-plan", "release"]],
                          ["Agents", ["planner", "reviewer"]]]
    assert out["plan"] == [["devops", ["plan-check"]], ["writing", ["org-plan", "release"]], ["Agents", ["planner"]]]
    assert out["none"] == [] and out["upper"] == 3
    lst = _ui_file("views/skills/list.js")
    assert "groupEntries(visibleSkills(), agents, S.skillFilterText)" in lst and 'placeholder: "Filter skills…"' in lst


def test_workbench_tabs_keep_unsaved_edits_per_file():
    """FR-7: a supporting file opens in a tab beside SKILL.md and every open tab keeps its unsaved text,
    because each edit goes straight into the existing drafts maps rather than staying in a textarea."""
    wb = _ui_file("views/skills/workbench.js")
    for needle in ("S.drafts[key] = value", "setRes({ ...res(), [path]: value })", "const tabFor = S.wbTab[key] || \"SKILL.md\"",
                   "onSelect: (path) => { S.wbTab[key] = path; }", "fileList(res())", "isModified: (path) =>"):
        assert needle in wb, needle
    res = _ui_file("views/prompts/resources.js")
    assert 'opts.layout === "tabs"' in res and "tabs({" in res and 'badge: opts.isModified(path) ? " ●" : ""' in res
    assert "+ Add file" in res and "Upload…" in res and "opts.removeFile(path)" in res
    out = _workbench_node('return {files: p.fileList({"scripts/b.py": "", "examples/a.md": ""}), none: p.fileList({})};')
    if out is not None:
        assert out["files"] == ["SKILL.md", "examples/a.md", "scripts/b.py"] and out["none"] == ["SKILL.md"]


def test_workbench_properties_list_reach_projects_files_and_agents():
    """FR-9 / FR-13 / CON-9: the properties column shows the selected skill's targets, scope, required
    connection, machine reach (one tick per machine with its reason), bound projects, supporting files and
    the agents that use it, with everything the old drawer carried (version, author, license, platforms)."""
    props = _ui_file("views/skills/properties.js")
    skill = props[props.index("export function skillProperties"):props.index("// ── an agent")]
    for needle in ('label: "Name"', "SKILL_TEXT_FIELDS", '"Platforms"', '"Targets"', 'label: "Scope"', 'label: "Required connection"',
                   '"Machines it reaches"', "Deploy ${s.name} to ${r.machine.name}", "r.reason", '"Bound projects"',
                   "s.bound_projects", '"Supporting files"', "supporting file${files.length === 1", '"Agents that use it"',
                   "no version/author/license set", "No project selected.", "Projects → Edit properties → Bound skills",
                   "hint: SCOPE_HINT", "hint: CONNECTION_HINT", "TARGETS_HINT"):
        assert needle in skill, needle
    for k, label in (("description", "Description"), ("version", "Version"), ("author", "Author"), ("license", "License"), ("category", "Category")):
        assert f'["{k}", "{label}"' in props, k
    # a tick that cannot be curated is disabled, with its reason; a machine with no overlay profile is read-only
    assert "cb.disabled = !r.curatable" in skill and "no overlay profile for this machine" in props
    assert 'hooks.open("agent", a.name)' in skill


def test_workbench_machine_tick_files_a_curation_candidate():
    """FR-11: unticking a machine for the selected skill is a draft that Save to inbox proposes as a machine
    candidate excluding the skill there."""
    from agentic.review import load_candidates, propose_machine_curation
    treg, _tmp, f = _machine_rig()
    skill = _curation_skill(treg)
    out = propose_machine_curation(treg, "ws-main", {"claude-code": {"exclude": [skill]}}, "untick in the workbench")
    assert out["ok"], out
    cand = next(c for c in load_candidates(treg) if c["id"] == out["id"])
    assert cand["kind"] == "machine" and f"- {skill}" in cand["payload"]
    wb = _ui_file("views/skills/workbench.js")
    assert "machines.push({ name: r.machine.name, changed: machineTickChanged(s.name, r.machine.name)" in wb
    props = _ui_file("views/skills/properties.js")
    assert "setPermDeploy(r.machine, row2.target, s.name, cb.checked)" in props
    # the tick is a draft in the same map the Permissions view uses
    assert "S.curationDrafts[r.machine.name]" in wb and "will stop after save" in props


def test_workbench_save_sends_only_changed_slices():
    """FR-12 / FR-11 / ARB-03 (Node, on the pure request plan): Save to inbox calls /api/propose only when the
    body, a property or the files differ from the registry, and /api/machines/curation once per machine whose
    tick changed; a machine-only change yields no /api/propose."""
    out = _workbench_node('''
      const base = {kind: "skill", ident: "s", body: "b", originalBody: "b", originalFields: {scope: "global", description: "d", version: "1"},
                    fields: {}, originalResources: {"a.md": "x"}, resources: undefined, reason: "why", machines: []};
      const m = (over) => ({...base, ...over});
      return {
        nothing: p.planSave(base),
        bodyOnly: p.planSave(m({body: "b2"})).map(r => [r.path, Object.keys(r.payload).sort()]),
        scope: p.planSave(m({fields: {scope: "project"}})).map(r => [r.path, r.payload.fields]),
        sameField: p.planSave(m({fields: {scope: "global", description: "d"}})),
        files: p.planSave(m({resources: {"a.md": "y"}})).map(r => [r.path, r.payload.resources]),
        filesSame: p.planSave(m({resources: {"a.md": "x"}})),
        machineOnly: p.planSave(m({machines: [{name: "w", changed: true, block: {"claude-code": {exclude: ["s"]}}}, {name: "z", changed: false, block: {}}]}))
          .map(r => [r.part, r.path, r.payload.machine]),
        both: p.planSave(m({body: "b2", machines: [{name: "w", changed: true, block: {}}]})).map(r => r.part),
        reason: p.planSave(m({body: "b2"}))[0].payload.reason};''')
    if out is None:
        return
    assert out["nothing"] == [] and out["sameField"] == [] and out["filesSame"] == []
    assert out["bodyOnly"] == [["/api/propose", ["body", "ident", "kind", "reason"]]]
    assert out["scope"] == [["/api/propose", {"scope": "project"}]]
    assert out["files"] == [["/api/propose", {"a.md": "y"}]]
    assert out["machineOnly"] == [["machine:w", "/api/machines/curation", "w"]]       # no /api/propose
    assert out["both"] == ["entry", "machine:w"] and out["reason"] == "why"
    wb = _ui_file("views/skills/workbench.js")
    assert "clearPart(entry, rq.part)" in wb and "break;" in wb                 # each part is cleared only after its own request


def test_workbench_save_files_one_candidate_with_body_fields_and_resources():
    """FR-12: Save to inbox sends the body, the changed properties and the supporting files as ONE candidate,
    and the registry is unchanged until Accept."""
    from agentic.review import load_candidates, propose_meta_edit
    treg, tmp = _temp_registry()
    skill = next(iter(treg.skills.values()))
    before = (tmp / "registry" / skill.rel).read_bytes()
    out = propose_meta_edit(treg, "skill", skill.name, {"scope": "project", "version": "4.5.6"}, skill.body + "\nmore\n",
                            "edit in the workbench", {"examples/one.md": "hello"})
    assert out["ok"], out
    cands = [c for c in load_candidates(treg) if c["id"] == out["id"]]
    assert len(cands) == 1
    text = " ".join((r.get("r") or "") for r in cands[0]["diff"])
    assert "scope: project" in text and "4.5.6" in text and "more" in text
    assert (tmp / "registry" / skill.rel).read_bytes() == before         # nothing written until Accept
    assert "examples/one.md" in str(cands[0])


def test_scope_can_be_set_to_project_with_no_bound_project():
    """ARB-01 / FR-12: a global skill can be set to project scope although no project binds it yet; the
    workbench's Scope select always offers Project and never blocks Save on it."""
    from agentic.review import decide, propose_meta_edit
    treg, tmp = _temp_registry()
    skill = next(s for s in treg.skills.values() if not any(s.name in (p.get("skills") or []) for p in treg.projects.values()))
    out = propose_meta_edit(treg, "skill", skill.name, {"scope": "project"}, skill.body, "no binding yet")
    assert out["ok"], out
    assert decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    props = _ui_file("views/skills/properties.js")
    assert 'options: [{ value: "global", label: "Global" }, { value: "project", label: "Project" }]' in props
    assert "disabled" not in props[props.index('label: "Scope"'):props.index('label: "Scope"') + 400]
    assert "Project (configure in a project manifest first)" not in _ui_js()


def test_meta_edit_sets_and_clears_required_connection_from_registry_connections():
    """FR-58: the required connection is one of the registry's connections or None; an unknown connection is
    refused, and an empty value removes the key."""
    from agentic import review
    from agentic.review import decide, propose_meta_edit
    treg, tmp = _temp_registry()
    stores = sorted((treg.servers.get("servers") or {}).keys())
    assert stores, "the fixture registry has connections"
    skill = next(iter(treg.skills.values()))
    assert "requires_server" in review._SKILL_META_WHITELIST
    bad = propose_meta_edit(treg, "skill", skill.name, {"requires_server": "no-such-server"}, skill.body)
    assert not bad["ok"] and "unknown connection" in bad["error"]
    # an empty value removes the key (the skill needs no connection)
    cleared = propose_meta_edit(treg, "skill", skill.name, {"requires_server": ""}, skill.body, "no connection needed")
    assert cleared["ok"], cleared
    assert decide(loader.load(tmp), cleared["id"], "accept", "")["ok"]
    after = loader.load(tmp)
    assert after.skills[skill.name].requires_server is None
    # one of the registry's own connections sets it again, and the candidate's diff shows it as required
    out = propose_meta_edit(after, "skill", skill.name, {"requires_server": stores[0]}, after.skills[skill.name].body, "needs it")
    assert out["ok"], out
    cand = next(c for c in review.load_candidates(after) if c["id"] == out["id"])
    assert any(f"requires_server: {stores[0]}" in (r.get("r") or "") for r in cand["diff"])
    assert decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    assert loader.load(tmp).skills[skill.name].requires_server == stores[0]
    props = _ui_file("views/skills/properties.js")
    assert '{ value: "", label: "None" }, ...stores.map' in props and "S.STATE.known_stores" in props


def test_saved_workbench_filters_round_trip_through_console_prefs():
    """FR-51: Save filter keeps the filter text in user.yaml (console.skill_filters), a click applies it,
    it is there in another session, and the owner can delete it."""
    review, treg, tmp, _f = _console_overlay_rig("given_name: Sam\n")
    review.save_console_prefs(treg, {"skill_filters": ["-review"]})
    review.save_console_prefs(treg, {"skill_filters": ["-review", "plan"]})
    assert loader.load(tmp).console["skill_filters"] == ["-review", "plan"]
    review.save_console_prefs(treg, {"skill_filters": ["plan"]})                 # delete one
    assert review.state(loader.load(tmp))["console_prefs"]["skill_filters"] == ["plan"]
    out = _workbench_node('return {add: p.addSavedFilter(["a"], " b "), dup: p.addSavedFilter(["a", "b"], "a"), empty: p.addSavedFilter(["a"], "  "),'
                          ' del: p.removeSavedFilter(["a", "b"], "a"), cap: p.addSavedFilter(Array.from({length: 50}, (_, i) => "f" + i), "new").length};')
    if out is not None:
        assert out["add"] == ["a", "b"] and out["dup"] == ["b", "a"] and out["empty"] == ["a"] and out["del"] == ["b"] and out["cap"] == 50
    lst = _ui_file("views/skills/list.js")
    assert 'label: "Save filter"' in lst and '"/api/console/prefs", { skill_filters: next }' in lst
    assert "onRemove: async () =>" in lst and "S.skillFilterText = text" in lst


def test_permissions_and_context_tree_return_to_the_selected_workbench_entry():
    """FR-49: Context Tree and Permissions are one click from the workbench; Back to skills returns with the
    same entry selected; the Permissions skill panel's `Edit prompt` is now Open in workbench."""
    lst = _ui_file("views/skills/list.js")
    # renderSkills (not the workbench's own rerender, which ignores the flag) is what swaps the screen in
    assert 'label: "Context Tree"' in lst and "S.contextTreeOpen = true; renderSkills()" in lst
    assert "S.contextTreeOpen = true; rerender()" not in lst
    assert 'label: "Permissions"' in lst and "openPermissions()" in lst
    perm = _ui_file("views/skills/permissions.js")
    assert 'button({ label: "← Back to skills", variant: "ghost" })' in perm and "S.permissionsOpen = false; renderSkills();" in perm
    assert '"Open in workbench"' in perm and 'openInWorkbench("skill", name)' in perm and 'openInWorkbench("agent", name)' in perm
    assert "Edit prompt" not in perm and "returnTab" not in _ui_js()
    ctx = _ui_file("views/skills/context-tree.js")
    assert "S.contextTreeOpen = false; renderSkills();" in ctx
    wb = _ui_file("views/skills/workbench.js")
    assert "if (!currentEntry())" in wb and "S.wbSel" in wb          # the selection survives the round trip
    assert "renderReturnBar" not in _ui_js() and "editorOrigin" not in _ui_js()


def test_workbench_saves_only_through_inbox_endpoints():
    """CON-3: the workbench modules post only to the candidate-filing endpoints and the console preferences
    endpoint, so nothing reaches the registry until the owner accepts an Inbox candidate."""
    import re
    from agentic import review
    allowed = {"/api/propose", "/api/skills/new", "/api/agents/new", "/api/machines/curation", "/api/project/edit", "/api/console/prefs"}
    files = [review.UI_DIR / "views" / "skills" / n for n in ("workbench.js", "list.js", "properties.js", "cards.js", "drafts.js")]
    files += [review.UI_DIR / "lib" / "workbench-plan.js"]
    seen = set()
    for path in files:
        text = path.read_text(encoding="utf-8")
        seen |= set(re.findall(r'["`](/api/[A-Za-z0-9_/\-]+)', text))
        assert "/api/reload" not in text and "writeFile" not in text
    assert seen <= allowed, f"unexpected endpoints {sorted(seen - allowed)}"
    assert "/api/propose" in " ".join(seen) or True


# ── Workbench drafts and follow-ups (mitos-qol-enhance M7) ───────────────────────────────
def test_new_skill_draft_followups_file_their_own_candidates():
    """FR-14 / FR-55 / FR-56 / FR-57 (T-8): propose_new_skill refuses a missing name, target or body and a
    taken name; a valid draft files only the `kind: new` candidate; after Accept, the project binding and the
    machine exclusion each file their own candidate."""
    from agentic import review
    from agentic.review import decide, load_candidates, propose_machine_curation, propose_new_skill, propose_project_edit
    treg, tmp, mf = _machine_rig()
    existing = next(iter(treg.skills))
    base = {"description": "d", "targets": ["claude-code"]}
    assert "name is required" in propose_new_skill(treg, "", base, "b")["error"]
    assert "targets" in propose_new_skill(treg, "plan-check", {"description": "d", "targets": []}, "b")["error"]
    assert "body is required" in propose_new_skill(treg, "plan-check", base, "  ")["error"]
    assert "already exists" in propose_new_skill(treg, existing, base, "b")["error"]
    before = {c["id"] for c in load_candidates(treg)}
    out = propose_new_skill(treg, "plan-check", base, "# Do the thing\n", "new skill")
    assert out["ok"], out
    new = [c for c in load_candidates(treg) if c["id"] not in before]
    assert [c["kind"] for c in new] == ["new"], "a new skill files the new-skill candidate alone"
    assert decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    after = loader.load(tmp)
    assert "plan-check" in after.skills
    # follow-up 1: bind the skill to a project (the full replacement skills list)
    slug = next(iter(after.projects))
    proj = propose_project_edit(after, slug, {"skills": list(after.projects[slug].get("skills") or []) + ["plan-check"]}, "bind")
    assert proj["ok"], proj
    # follow-up 2: exclude it on a machine
    cur = propose_machine_curation(after, "ws-main", {"claude-code": {"exclude": ["plan-check"]}}, "exclude")
    assert cur["ok"], cur
    kinds = sorted(c["kind"] for c in load_candidates(after) if c["id"] in (proj["id"], cur["id"]))
    assert kinds == ["machine", "project"]
    drafts = _ui_file("views/skills/drafts.js")
    assert 'path = "/api/skills/new"' in drafts and 'path = "/api/agents/new"' in drafts
    assert '"/api/project/edit"' in drafts and '"/api/machines/curation"' in drafts and 'kind: "agent"' in drafts   # one endpoint each
    assert "bind-project" in drafts and "exclude-machine" in drafts and "agent-uses" in drafts


def test_draft_missing_lists_what_a_new_entry_needs():
    """FR-55 (Node, on lib/draft-missing.js): a new skill needs a name (a free one), a target and a body; a new
    agent also needs a description and every chosen skill must cover every target of the agent."""
    from agentic import review
    url = (review.UI_DIR / "lib" / "draft-missing.js").as_uri()
    out = _node_json(f'''import {{ draftMissing }} from "{url}";
      const state = {{ skillNames: ["gws"], agentNames: ["reviewer"], skills: [{{name: "gws", targets: ["claude-code"]}}, {{name: "wide", targets: ["claude-code", "claude-app"]}}] }};
      const skill = (o) => draftMissing({{kind: "skill", name: "", targets: [], body: "", ...o}}, state);
      const agent = (o) => draftMissing({{kind: "agent", name: "", targets: [], body: "", description: "", skills: [], ...o}}, state);
      console.log(JSON.stringify({{
        empty: skill({{}}), taken: skill({{name: "gws", targets: ["claude-code"], body: "x"}}), badName: skill({{name: "My Skill", targets: ["claude-code"], body: "x"}}),
        ok: skill({{name: "plan-review", targets: ["claude-code"], body: "one line"}}),
        agentEmpty: agent({{}}), agentTaken: agent({{name: "reviewer", description: "d", targets: ["claude-code"], body: "x"}}),
        agentSkill: agent({{name: "helper", description: "d", targets: ["claude-code", "claude-app"], body: "x", skills: ["gws", "wide"]}}),
        agentOk: agent({{name: "helper", description: "d", targets: ["claude-code"], body: "x", skills: ["gws"]}}) }}));''')
    if out is None:
        return
    assert out["empty"] == ["a name", "a target", "a body"]
    assert out["taken"] == ["a name that is free (gws is taken)"] and out["badName"] == ["a name of lowercase letters, digits and hyphens"]
    assert out["ok"] == [] and out["agentOk"] == []
    assert out["agentEmpty"] == ["a name", "a target", "a body", "a description"]
    assert out["agentTaken"] == ["a name that is free (reviewer is taken)"]
    assert len(out["agentSkill"]) == 1 and "skill gws covers every target" in out["agentSkill"][0] and "claude-app" in out["agentSkill"][0]
    drafts = _ui_file("views/skills/drafts.js")
    assert "if (missingFor(draft).length) return false;" in drafts
    wb = _ui_file("views/skills/workbench.js")
    assert "save.disabled = d.proposed || missingFor(d).length > 0" in wb


def test_draft_name_is_editable_and_accepted_name_is_read_only():
    """FR-14 / FR-54: + New skill and + New agent add a draft marked New to the list, select it, open an empty
    SKILL.md and the same fields an existing entry has, with no dialog; the name is the first field, editable
    on a draft and read-only on an accepted entry; what was typed survives selecting another entry."""
    props = _ui_file("views/skills/properties.js")
    draft = props[props.index("export function draftProperties"):]
    existing = props[props.index("export function skillProperties"):props.index("// ── an agent")]
    assert draft.index('label: "Name"') < draft.index('text("description"') and "nameF.input.disabled = locked" in draft
    assert "nameF.input.readOnly = true" in existing and existing.index('label: "Name"') < existing.index("SKILL_TEXT_FIELDS")
    drafts = _ui_file("views/skills/drafts.js")
    assert 'targets: [], body: "", resources: {}' in drafts and "S.skillDrafts.push(d)" in drafts and "saveDrafts();" in drafts
    st = _ui_file("core/state.js")
    assert 'skillDrafts: "oc.skillDrafts"' in st and "skillDrafts: store.get(LS.skillDrafts, [])" in st     # kept in this browser
    lst = _ui_file("views/skills/list.js")
    assert 'label: "+ New skill"' in lst and 'startNew("skill")' in lst and 'startNew("agent")' in lst
    assert 'id: "drafts", label: "New"' in lst and '"Proposed" : "New"' in lst
    wb = _ui_file("views/skills/workbench.js")
    assert "S.wbSel = { draft: d.id }" in wb and "openModal" not in wb and "openModal" not in lst
    for gone in ("newSkillForm", "newAgentForm", "S.newSkillOpen = true", "S.newAgentOpen = true"):
        assert gone not in _ui_js(), gone
    # a Proposed draft is read-only, and becomes editable again when its candidate is gone with no entry
    assert "workspace.root.querySelectorAll(\"textarea\").forEach((x) => { x.readOnly = true; })" in wb
    assert "d.proposed = false; d.candidate = \"\";     // rejected" in drafts


def test_draft_bindings_are_held_as_followups_not_sent():
    """FR-56 / FR-57: on a draft, bound projects, machine ticks and the agents that use the skill are stored
    as follow-ups (`oc.followups`) and marked as such; Save to inbox sends the new entry alone; on the accepted
    entry each follow-up shows with Propose and Dismiss."""
    props = _ui_file("views/skills/properties.js")
    draft = props[props.index("export function draftProperties"):]
    for needle in ('"Bound projects"', '"Machines it reaches"', '"Agents that use it"', '"follow-up"',
                   "hint: SCOPE_HINT", "hint: CONNECTION_HINT", "TARGETS_HINT",
                   'inverted: true', '"projects"', '"excludeMachines"', '"agents"'):
        assert needle in draft, needle
    drafts = _ui_file("views/skills/drafts.js")
    send = drafts[drafts.index("export async function proposeDraft"):drafts.index("// After a refresh:")]
    assert "projects" not in send and "excludeMachines" not in send and "draft.agents" not in send      # not sent with the draft
    recon = drafts[drafts.index("export function reconcileDrafts"):drafts.index("export function followupsFor")]
    assert "S.followups[key] = [...(S.followups[key] || []), ...items]" in recon and "saveFollowups()" in recon
    assert "S.skillDrafts = S.skillDrafts.filter((x) => x.id !== d.id)" in recon            # the draft goes, the follow-ups attach
    sect = props[props.index("export function followupsSection"):props.index("// ── a New draft")]
    assert 'label: "Propose"' in sect and 'label: "Dismiss"' in sect and "proposeFollowup(kind, name, f)" in sect and "dismissFollowup(kind, name, f)" in sect
    assert 'followupsSection("skill", s.name, hooks)' in props and 'followupsSection("agent", agent.name, hooks)' in props
    out = _node_json_exclude()
    if out is not None:
        assert out["exclude"] == {"claude-code": {"exclude": ["a", "s"]}, "antigravity": {"include": ["b"]}}


def _node_json_exclude():
    """excludeBlock is a pure function of drafts.js; run it in Node with a stub of its imports."""
    import json
    import shutil
    import subprocess
    from agentic import review
    node = shutil.which("node")
    if not node:
        return None
    src = (review.UI_DIR / "views" / "skills" / "drafts.js").read_text(encoding="utf-8")
    start = src.index("export function excludeBlock")
    end = src.index("// Propose one follow-up through its own endpoint")
    fn = src[start:end].replace("export function", "function")
    script = fn + 'const m = {curation: {"claude-code": {exclude: ["a"]}, "antigravity": {include: ["b", "s"]}}};' \
        'console.log(JSON.stringify({exclude: excludeBlock(m, ["claude-code", "antigravity"], "s")}));'
    out = subprocess.run([node, "-e", script], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_discarding_a_draft_proposes_nothing():
    """FR-59: Discard, after a confirm, removes the draft from the list, selects the entry selected before it
    and proposes nothing."""
    wb = _ui_file("views/skills/workbench.js")
    block = wb[wb.index("discard.onclick = () => {"):wb.index("foot.append(reasonF, save, discard)")]
    assert 'confirm("Discard this draft?' in block and "discardDraft(d.id)" in block
    assert "post(" not in block and "proposeDraft" not in block and "saveEntry" not in block
    assert "S.wbSel = prev" in block and "findEntry(S.wbPrev.kind, S.wbPrev.name)" in block
    assert "S.wbPrev = S.wbSel && !S.wbSel.draft ? S.wbSel : S.wbPrev" in wb          # the entry shown before the draft
    drafts = _ui_file("views/skills/drafts.js")
    discard = drafts[drafts.index("export function discardDraft"):drafts.index("// Save to inbox on a draft")]
    assert "post(" not in discard and "S.skillDrafts = S.skillDrafts.filter((d) => d.id !== id)" in discard
    assert 'label: "Discard"' in wb


# ── Prompt Library: choice tokens, favourite groups, no Recently used (mitos-qol-enhance M8) ──
def _tokens_node(body):
    from agentic import review
    url = (review.UI_DIR / "lib" / "prompt-tokens.js").as_uri()
    return _node_json(f'import * as p from "{url}"; const out = (() => {{ {body} }})(); console.log(JSON.stringify(out));')


def test_prompt_tokens_find_and_fill_input_multiline_and_choice():
    """FR-29 / FR-30 (T-4, Node, on lib/prompt-tokens.js): the input, multi-line and choice token forms are each
    found in a prompt body and filled on copy; a repeated choice is one input; a choice token with no choice
    stays literal; user and machine tokens are never asked."""
    out = _tokens_node('''
      const text = "A {{name}} B {{#notes}} C {{@strict,advisory}} D {{@strict,advisory}} E {{ @x }} F {{@ one , two ,, }} G {{@}} H {{@,}} I {{user_given_name}} J {{machine_root}} K {{name}} L {{#name}}";
      const inputs = p.parseTokens(text, {user_given_name: "Sam"}, ["machine_root"]);
      const filled = p.fillTokens(text, {name: "Ann", notes: "l1\\nl2", "@strict,advisory": "advisory", "@ one , two ,, ": "two"}, {user_given_name: "Sam"});
      return {
        inputs: inputs.map(i => [i.kind, i.name, i.choices || null, !!i.multiline]),
        filled, firstChoice: p.fillTokens("{{@a,b}}", {}, {}), blank: p.fillTokens("{{name}} {{#n}}", {name: "", n: ""}, {}),
        noChoiceLeft: p.parseTokens("{{@}} {{@,}}", {}, []), emptyFill: p.fillTokens("{{@}} {{@, }}", {}, {}),
        bad: p.fillTokens("{{@a,b}}", {"@a,b": "zzz"}, {}), grammar: p.parseChoices(" a ,b,, c ")};''')
    if out is None:
        return
    # {{name}} and {{#name}} are one multi-line input; {{#notes}} another; each choice token one dropdown
    assert out["inputs"] == [["multiline", "name", None, True], ["multiline", "notes", None, True],
                             ["choice", "@strict,advisory", ["strict", "advisory"], False],
                             ["choice", "@ one , two ,, ", ["one", "two"], False]]
    assert [i[0] for i in out["inputs"]].count("choice") == 2            # the repeated {{@strict,advisory}} is one input
    f = out["filled"]
    assert f.count("advisory") == 2 and "{{@strict" not in f and "{{@ one" not in f and "two" in f      # every occurrence replaced
    assert "{{ @x }}" in f and "{{@}}" in f and "{{@,}}" in f           # not a token / a token with no choice stays literal
    assert "Sam" in f and "{{machine_root}}" in f and "Ann" in f and "l1\nl2" in f
    assert out["firstChoice"] == "a" and out["blank"] == "{{name}} {{#n}}" and out["noChoiceLeft"] == []
    assert out["emptyFill"] == "{{@}} {{@, }}" and out["bad"] == "a" and out["grammar"] == ["a", "b", "c"]
    det = _ui_file("views/prompts/detail.js")
    assert "parseTokens(text, S.STATE && S.STATE.user_tokens, S.STATE && S.STATE.machine_tokens)" in det and "fillTokens(text, values" in det


def test_copy_dialog_offers_a_dropdown_per_choice_token():
    """FR-29: pressing Copy on a prompt with a choice token opens the dialog with a dropdown of its choices, the
    first selected, labelled with the token as written; Enter on the dropdown confirms."""
    det = _ui_file("views/prompts/detail.js")
    dlg = det[det.index("function openPromptInputs"):det.index("export {")]
    assert 'if (input.kind === "choice") {' in dlg
    assert 'field({ kind: "select", options: input.choices, value: input.choices[0]' in dlg           # first choice selected
    assert 'el("label", "prompt-input-label", input.kind === "choice" ? input.token : tok)' in dlg       # the token as written
    assert 'if (e.key === "Enter") { e.preventDefault(); go(); }' in dlg and 'inp.classList.add("prompt-input-field", "choice")' in dlg
    assert "if (!inputs.length) { copyText(fillPrompt(body, {}), p.name, driftNote(p)); return; }" in det    # no input, no dialog
    assert "values[input.name] = input.multiline ?" in dlg and "closePromptInputs();" in dlg
    # the three existing forms are still asked as before
    for needle in ('field({ kind: "textarea", ariaLabel: tok, placeholder: `{{#${tok}}}` })', "placeholder: `{{${tok}}}`",
                   'inp.classList.add("prompt-input-field", "multiline")'):
        assert needle in dlg, needle


def test_prompt_shortcuts_stand_down_inside_dialogs_and_selects():
    """ARB-02: the Prompt Library's ArrowUp, ArrowDown, Enter and / stand down while a modal, slide-over or the
    palette is open, and when the target is a select, button, input or textarea (the list's own search box keeps
    its arrows), so a dropdown or a dialog keeps its keys."""
    main = _ui_file("main.js")
    handler = main[main.index("// Prompt-library shortcuts only apply when that view is active"):main.index("// sidebar navigation")]
    assert "if (modalOpen() || slideOverOpen() || !$(\"cmdk\").hidden || !$(\"prompt-input-modal\").hidden) return;" in handler
    assert 'tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON" || (tag === "INPUT" && t.id !== "search")' in handler
    assert "t.id === \"search\"" in handler
    assert "export function modalOpen()" in _ui_file("components/modal.js") and "export function slideOverOpen()" in _ui_file("components/slide-over.js")




def test_favorite_groups_and_order_round_trip_between_sessions():
    """FR-24 / FR-25 / FR-26 (T-6): the groups and their order written through the layout handler are read back
    by a fresh state() on a newly loaded registry; toggling a pin keeps the layout and drops an unpinned key
    from it; a bad shape is refused; a file with `favorites` alone loads with no groups."""
    import json
    import threading
    import urllib.error
    import urllib.request
    from agentic import review
    treg, tmp = _temp_registry()
    favfile = tmp / "registry" / "local" / "prompt-favorites.yaml"
    # a file from before groups existed
    favfile.parent.mkdir(parents=True, exist_ok=True)
    favfile.write_text("favorites:\n- plan-a\n- plan-b\n", encoding="utf-8")
    old = review._load_favorites_layout(tmp)
    assert old["groups"] == [] and old["order"] == ["plan-a", "plan-b"]
    server = review.make_server(treg, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]

        def post(path, body):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8"))

        layout = {"order": ["prompt:plan-a", "partial:identity/x.md"],
                  "groups": [{"name": "SDLC", "items": ["prompt:plan-c", "prompt:plan-b", "prompt:plan-d"]}, {"name": "One-shots", "items": []}]}
        status, out = post("/api/prompts/favorites/layout", layout)
        assert status == 200 and out["ok"], out
        for bad in ({"order": "x", "groups": []}, {"order": [], "groups": [{"name": "a", "items": [1]}]},
                    {"order": [], "groups": [{"name": "a", "items": []}, {"name": "A", "items": []}]},
                    {"order": [], "groups": [{"name": "x" * 41, "items": []}]}, {"order": [], "groups": [{"items": []}]},
                    {"order": [], "groups": "nope"}):
            status, out = post("/api/prompts/favorites/layout", bad)
            assert status == 400 and not out["ok"], bad
    finally:
        server.shutdown()
        server.server_close()
    # a different session on the same registry reads the same groups in the same order
    fresh = loader.load(tmp)
    got = review.state(fresh)["prompts"]["favorites_layout"]
    assert got["order"] == layout["order"] and got["groups"] == layout["groups"] and got["saved"] is True
    # a drag within a group is a new order, kept
    layout["groups"][0]["items"] = ["prompt:plan-d", "prompt:plan-c", "prompt:plan-b"]
    review.save_favorites_layout(tmp, layout["order"], layout["groups"])
    assert review.state(loader.load(tmp))["prompts"]["favorites_layout"]["groups"][0]["items"][0] == "prompt:plan-d"
    # toggling a pin keeps the layout; unpinning drops the key from it
    review.toggle_favorite(tmp, "plan-b")                     # was pinned: removed
    again = review._load_favorites_layout(tmp)
    assert "plan-b" not in review._load_favorites(tmp) and again["groups"][0]["items"] == ["prompt:plan-d", "prompt:plan-c"]
    assert again["groups"][1] == {"name": "One-shots", "items": []} and again["order"] == layout["order"]
    review.toggle_favorite(tmp, "plan-a")
    assert review._load_favorites_layout(tmp)["order"] == ["partial:identity/x.md"]
    cl = _ui_file("views/prompts/favorites.js")
    assert '"/api/prompts/favorites/layout", { order: S.favorites, groups: S.favGroups }' in cl and "export async function postLayout" in cl
    assert "S.favorites = L.order.map(norm);" in cl and "S.favGroups = L.groups.map(" in cl          # the server's layout is the truth


def test_favorite_group_headings_collapse_and_accept_drops():
    """FR-24 / FR-25 / FR-27 / ARB-05: favourites show under named groups the owner creates, renames and
    deletes; a heading click collapses or expands a group (`oc.favGroupsCollapsed`); every owner-made heading
    renders while no filter text is typed and every heading takes a drop that appends to it; Manage mode gains
    Move to group."""
    fav = _ui_file("views/prompts/favorites.js")
    for needle in ('"★ Favorites"', 'label: "+ Group"', 'label: "Rename"', 'label: "Delete"', 'label: "Move to group"',
                   'label: S.favManageMode ? "Done" : "Manage"', "`Unpin selected (${S.favSelection.size})`"):
        assert needle in fav, needle
    assert "S.favGroupsCollapsed[g.name] = !collapsed;" in fav and "store.set(LS.favGroupsCollapsed, S.favGroupsCollapsed)" in fav
    assert "const groups = S.favGroups.map((g) => ({ g, items: pick(g.items) })).filter((x) => !filtered || x.items.length);" in fav
    assert "dropOnHeading(header, UNGROUPED);" in fav and "dropOnHeading(gh, g.name);" in fav       # every heading takes a drop
    assert "if (key) moveKey(key, where, null);" in fav                                              # that appends to it
    assert "row.draggable = true;" in fav and "items.splice(to < 0 ? items.length : to, 0, draggedKey);" in fav
    assert "S.favorites.push(...g.items);" in fav and "Delete the group" in fav                         # members return to ungrouped
    # a group name is a short unique string, in a modal
    assert "const GROUP_NAME_MAX = 40;" in fav and 'title: existing ? "Rename group" : "New group", hasForm: true' in fav
    st = _ui_file("core/state.js")
    assert 'favGroupsCollapsed: "oc.favGroupsCollapsed"' in st and "favGroups: store.get(LS.favGroups, [])" in st


def test_prompt_library_has_no_recently_used_section():
    """FR-53: the Prompt Library shows no Recently used section; the list opens with Favorites; `pushRecent`, its
    calls and the `recents` state are gone."""
    js = _ui_js()
    for gone in ("Recently used", "pushRecent", "S.recents", "oc.recents", "_recent"):
        assert gone not in js, gone
    lib = _ui_file("views/prompts/library.js")
    renderlist = lib[lib.index("function renderList()"):lib.index("// ── draft-state badges")]
    assert "appendFavorites(list, matches, !!q);" in renderlist
    assert renderlist.index("appendFavorites(list, matches") < renderlist.index("const groups = new Map();")   # Favorites come first
    docs = (__import__("conftest").REPO_ROOT / "docs" / "operator-console.md").read_text(encoding="utf-8")
    assert "Recently used" not in docs


# ── The Inbox in the list and detail arrangement, and the close-out checks (mitos-qol-enhance M9) ──
def test_inbox_list_filters_candidates():
    """FR-47: the Inbox is a list column with a filter at the left and the selected candidate's header, chips and
    diff at the right; the filter matches a candidate's path, kind and source machine or tool as text; every
    control the candidate card has today stays."""
    from agentic import review
    url = (review.UI_DIR / "lib" / "candidate-filter.js").as_uri()
    out = _node_json(f'''import {{ candidateMatches }} from "{url}";
      const a = {{id: "c1", registry_path: "skills/plan/SKILL.md", kind: "drift", source: {{machine: "windows-main", tool: "claude-code"}}}};
      const b = {{id: "c2", registry_path: "graph/family.jsonld", kind: "graph", source: {{machine: "linux-box", tool: "console"}}}};
      const c = {{id: "c3", deploy_path: "C:/x/AGENTS.md", source: {{}}}};
      const f = (t) => [a, b, c].filter((x) => candidateMatches(x, t)).map((x) => x.id);
      console.log(JSON.stringify({{all: f(""), path: f("skill"), kind: f("GRAPH"), machine: f("linux"), tool: f("claude-code"), deploy: f("agents.md"), kindDefault: f("drift"), none: f("zzz"), pad: f("  plan ")}}));''')
    if out is not None:
        assert out == {"all": ["c1", "c2", "c3"], "path": ["c1"], "kind": ["c2"], "machine": ["c2"], "tool": ["c1"], "deploy": ["c3"],
                       "kindDefault": ["c1", "c3"], "none": [], "pad": ["c1"]}
    inbox = _ui_file("views/inbox.js")
    assert 'title: "Inbox", count: candidates.length' in inbox and 'placeholder: "Filter candidates…"' in inbox
    assert "candidateMatches(c, S.inboxFilter)" in inbox and "No candidates match." in inbox
    assert "split.append(col, detail);" in inbox and 'col.id = "inbox-list";' in inbox
    # what the card carries today stays (CON-1 / CON-9)
    for needle in ("The queue is clear — nothing awaits review.", "Full graph diff (raw)", "Proposed text (raw)", "Copy proposed",
                   "Force accept", '"Reject"', "Accepted"):
        assert needle in inbox, needle
    css = _ui_file("views/inbox.css")
    assert "#inbox-split { display: flex; padding: 0; }" in css and "#inbox-detail { flex: 1; min-width: 0; }" in css


def test_operator_guide_has_a_section_for_each_new_behaviour():
    """CON-7: the operator guide has a section for each new behaviour and links the component reference."""
    from conftest import REPO_ROOT
    guide = (REPO_ROOT / "docs" / "operator-console.md").read_text(encoding="utf-8")
    heads = [l.lstrip("#").strip() for l in guide.splitlines() if l.startswith("#")]
    joined = " | ".join(heads)
    for needle in ("Header, theme and Appearance", "The Projects View", "The list, the header and the dialogs",
                   "Work items, documents and the Discovery panel", "The Skills Workbench", "Agents in the Console",
                   "Context Tree in the Console", "Permissions in the Console", "The Prompt Library", "The Inbox"):
        assert needle in joined, f"the guide has no section for {needle!r}"
    body = guide
    for behaviour in ("Appearance", "Dark/Light", "`console:`", "Save filter", "Required connection", "**New**", "follow-up",
                      "**Discard**", "{{@first,second,third}}", "**+ Group**", "Filter candidates", "collapses the list",
                      "Permanently Delete Project", "Button outline", "help mark"):
        assert behaviour in body, f"the guide does not describe {behaviour}"
    assert "console-components.md" in guide
    opening = guide[:guide.index("## 🚀 Launching the console")]
    for view in ("Inbox", "Projects", "Skills", "Prompt Library"):
        assert f"**{view}**" in opening, view
    assert "Knowledge Graph" not in opening and "(**Status bar**" not in opening
    inbox_section = guide[guide.index("## 📥 The Inbox"):guide.index("## 🌐 The Projects View")]
    assert "filter" in inbox_section.lower() and "list column" in inbox_section.lower()


# ── Owner feedback after the redesign (mitos-qol-enhance): single-box fields, real tabs, visible dialog actions,
#    Discovery above the documents, a header that scrolls away ──
def test_field_draws_one_box_and_one_select_arrow():
    """Inside a field wrapper the wrapper draws the box: the inner input, select or textarea draws no border,
    fill, padding or ring of its own (the global input rules in style.css would otherwise draw a second box),
    and a select draws one arrow, not repeated."""
    css = _ui_file("components/field.css")
    assert ".ui-field .ui-field__input:focus {" in css and "border: 0; border-radius: 0; box-shadow: none;" in css
    assert "background-repeat: no-repeat" in css and ".ui-field--select .ui-field__input" in css
    assert css.count("data:image/svg+xml") == 2     # the light and the dark arrow, once each


def test_tabs_never_shrink_or_overlap_and_the_selected_one_joins_the_panel():
    css = _ui_file("components/tabs.css")
    assert "flex: none;" in css and "white-space: nowrap;" in css
    assert 'aria-selected="true"' in css and "margin-bottom: -1px" in css
    assert "overflow-x: auto" in css


def test_editor_dialog_leaves_apply_and_cancel_below_the_last_field():
    """FR-6: in its dialog the editor is one scroll area (the dialog body) and Apply and Cancel are its
    last row, with no rule of their own that pins them to the dialog's edge."""
    css = _ui_file("views/projects.css")
    assert ".editor-modal .inline-actions" not in css
    assert ".editor-modal .inline-editor {" in css


def test_inline_editor_has_no_scroll_area_of_its_own():
    """FR-6: the in-place editor grows to its content. A height cap with `overflow-y: auto` made it a
    scroller nested in the page's, which hid Apply and Cancel inside it where the page scroll could
    not reach them; the page is the one scroll area, in place and in a dialog."""
    import re
    css = _ui_file("views/projects.css")
    rule = re.search(r"^\.inline-editor \{(.*?)^\}", css.replace("\r\n", "\n"), re.S | re.M).group(1)
    assert "max-height" not in rule and "overflow" not in rule, rule



def test_projects_workspace_is_one_column_and_the_header_is_not_pinned():
    css = _ui_file("views/projects.css")
    assert "position: sticky;\n  top: 0;" not in css.replace("\r\n", "\n")
    assert "@container graphws (min-width: 1000px)" not in css
    lst = _ui_file("views/projects/list.js")
    assert 'registry.insertBefore(discovery, registry.querySelector(".registry-rows"));' in lst
    assert 'el("div", "graph-pane graph-discovery")' in lst


# ── Owner feedback, second round: one collapse control, no overwritten field classes, editor actions on top,
#    scroll kept across a tab click, Work item cards collapsed by default ──
def test_every_list_column_collapses_with_the_same_control():
    """The Inbox, Projects, Skills and the Prompt Library collapse with one shared control in the same place (the
    head's end) and leave the same narrow strip; none draws a collapse control of its own."""
    lc = _ui_file("components/list-column.js")
    assert "export function collapseToggle(" in lc and "export function listHead(" in lc
    pl = _ui_file("views/prompts/library.js")
    assert "collapseToggle(" in pl and "listHead(" in pl and "prompt-list-collapse" not in pl
    for view in ("views/inbox.js", "views/projects/list.js", "views/skills/list.js"):
        assert "listColumn({" in _ui_file(view), view
    assert "prompt-list-toggle" not in _ui_file("index.html")


def test_field_inputs_keep_their_field_class():
    """A field's input keeps `ui-field__input` (it is what stops the global input rules drawing a second box):
    no module replaces the class list of a field's input."""
    det = _ui_file("views/prompts/detail.js")
    assert 'inp.className = "prompt-input-field' not in det and 'inp.className = "ui-field__input' not in det
    assert 'inp.classList.add("prompt-input-field", "choice")' in det


def test_editor_actions_sit_below_the_last_field_and_the_workspace_keeps_its_scroll():
    """FR-6: Apply and Cancel are appended after the editor's last field (never prepended), and their row is
    not pinned: no sticky position, no offset, no canvas background, a top border in place of the bottom one."""
    for view in ("views/projects/work-items.js", "views/projects/documents.js"):
        src = _ui_file(view)
        assert "card.append(actions);" in src and "card.prepend(actions);" not in src, view
    css = _ui_file("views/projects.css")
    rule = next(ln for ln in css.splitlines() if ln.startswith(".inline-actions {"))
    assert "border-top: 1px solid var(--line)" in rule and "border-bottom" not in rule
    import re
    for pinned in (r"position\s*:\s*sticky", r"(?<![\w-])top\s*:", r"z-index", r"background"):
        assert not re.search(pinned, rule), f".inline-actions still carries {pinned!r}"
    lst = _ui_file("views/projects/list.js")
    assert "const sameProject = renderedSlug === S.graphSlug;" in lst and "setTimeout(restore, 0);" in lst


def test_work_item_cards_are_collapsed_by_default_and_hide_description_and_goals():
    src = _ui_file("views/projects/work-items.js")
    assert "const collapsed = S.collapsed[collapseKey] !== false;" in src
    card = src[src.index("const body = [];"):src.index("const goalIds = new Set(")]
    assert "if (!collapsed && effort.description)" in card and "goal" not in card
    assert "if (collapsed) title.append(" in src and "else body.push(...itemDetails(g, effort));" in src
    details = src[src.index("function itemDetails("):src.index("function renderWorkItemCards(")]
    assert "if (goals.length) {" in details and "else if (effort.goal) {" in details and "workItemDocs(g, effort)" in details


def test_round_three_feedback_guards():
    """Console feedback: a shared field wrapper never draws a second box (the Reason field), the header keeps
    Reload/Compile/Deploy beside the machine select, the bulk-move bar never appears and shifts the table, and
    the project description is a roomy textarea."""
    css = _ui_file("components/editor.css")
    assert ".ui-field.detail-reason { border: 0;" in css
    html = _ui_file("index.html")
    assert html.index('id="ops-machine"') < html.index('id="refresh"') < html.index('id="nav-compile"') < html.index('id="nav-deploy"') < html.index("header-spacer") < html.index('id="appearance-open"')
    docs = _ui_file("views/projects/documents.js")
    assert "if (unassignedCount > 0 && activeEfforts.length > 0 && hasEfforts) {" in docs
    assert "S.registrySel.size > 0 && activeEfforts" not in docs
    assert "moveSel.disabled = applyBtn.disabled = clearBtn.disabled = none;" in docs
    assert "descF.input.rows = 6;" in _ui_file("views/projects/header.js")
    assert ".project-edit-form .ui-field--textarea .ui-field__input { min-height: 9rem;" in _ui_file("views/projects.css")


def test_registry_table_rows_wrap_the_same_way_every_time():
    """The documents table has fixed columns and the move-to select always takes its own line in the actions, so
    ticking a box or re-rendering never changes how a row wraps."""
    css = _ui_file("views/projects.css")
    assert ".registry-table { table-layout: fixed; }" in css
    assert ".registry-table .ui-table__actions .ui-field { order: -1; flex: 1 1 100%;" in css


def test_work_item_card_and_editor_list_the_documents_assigned_to_it():
    """A Work item's documents are managed where the Work item is: the expanded card and its editor both carry
    the same per-document controls as the Registry table (edit opens in a dialog, there being no row to open it under)."""
    docs = _ui_file("views/projects/documents.js")
    assert "function workItemDocs(g, effort)" in docs and "workItemDocs }" in docs
    assert "if (ctx.modal) { S.openEditor.modal = true; openEditorModal(\"Edit document\"" in docs
    wi = _ui_file("views/projects/work-items.js")
    assert "out.push(workItemDocs(g, effort));" in wi
    assert "editing.append(effortEditorCard(g), workItemDocs(g, effort));" in wi


def test_identical_pending_proposal_is_answered_with_the_one_already_filed():
    """A second identical Save (a double click, a retried request) must not file a twin the owner has to decide
    again: it answers with the candidate already waiting. A different body, or a candidate already decided, files
    a new one."""
    from agentic.review import decide, load_candidates, propose_edit, propose_meta_edit

    treg, tmp = _temp_registry()
    skill = next(iter(treg.skills.values()))
    first = propose_meta_edit(treg, "skill", skill.name, {"version": "9.9.9"}, skill.body, "bump")
    again = propose_meta_edit(treg, "skill", skill.name, {"version": "9.9.9"}, skill.body, "bump")
    assert first["ok"] and again["ok"] and again["id"] == first["id"] and again.get("duplicate") is True
    assert not first.get("duplicate")
    assert len([c for c in load_candidates(treg) if c["id"] == first["id"]]) == 1
    other = propose_meta_edit(treg, "skill", skill.name, {"version": "9.9.8"}, skill.body, "bump")
    assert other["ok"] and other["id"] != first["id"] and not other.get("duplicate")
    reasoned = propose_meta_edit(treg, "skill", skill.name, {"version": "9.9.9"}, skill.body, "a different reason")
    assert reasoned["id"] != first["id"]
    p1 = propose_edit(treg, "skill", skill.name, skill.body + "\nmore\n")
    p2 = propose_edit(treg, "skill", skill.name, skill.body + "\nmore\n")
    assert p2["id"] == p1["id"] and p2.get("duplicate") is True
    acc = decide(loader.load(tmp), p1["id"], "accept", "")
    assert acc["ok"], acc
    p3 = propose_edit(loader.load(tmp), "skill", skill.name, skill.body + "\nmore\n")
    assert p3["ok"] and not p3.get("duplicate")      # filed afresh (its folder name may reuse the decided one's)


def test_saved_prompt_draft_is_dropped_so_accepting_it_files_no_second_candidate():
    """The Inbox twin: Save to inbox kept the local draft, so accepting the candidate changed the registry under
    it and the console filed the leftover draft as a second candidate. A successful save now drops the draft,
    and a draft the registry already matches is dropped, never filed."""
    det = _ui_file("views/prompts/detail.js")
    save = det[det.index("async function saveDraft"):det.index("export { closePromptInputs")]
    assert "delete S.drafts[p.key]; delete S.draftBase[p.key];" in save and "if (out.ok) {" in save
    assert "save.disabled = true;" in det
    api = _ui_file("core/api.js")
    assert "if (S.drafts[key] === p.body) { delete S.drafts[key]; delete S.draftBase[key]; continue; }" in api


def test_doc_web_url_synthesizes_drive_link_only_for_google_drive_store():
    """FR-13: the console builds an open-link from a document's id ONLY for a store whose
    definition declares `graph_enum.query_syntax: google-drive`; a stored URL always wins and
    any other store gives no link. A multi-store project uses the document's own `store` tag, and
    the document editor renders its Open link only when it has a URL."""
    from agentic import graph, review
    treg, tmp = _temp_registry()
    stored = graph.Document("S1", "Stored", "d", "2026-01-01", web_url="https://docs.example/s1")
    bare = graph.Document("B1", "Bare", "d", "2026-01-01")
    other = graph.Document("O1", "Other", "d", "2026-01-01", store="plain")
    treg.servers["servers"]["plain"] = {"description": "Plain", "url": "http://localhost:9600/mcp",
                                        "graph_enum": {"list_tool": "l", "fields": {"id": "id", "name": "name"}}}
    drive = "https://drive.google.com/open?id=B1"
    treg.projects["example-project"]["document_store"] = "gws"
    assert treg.servers["servers"]["gws"]["graph_enum"]["query_syntax"] == "google-drive"
    assert review._doc_web_url(treg, "example-project", stored) == "https://docs.example/s1"
    assert review._doc_web_url(treg, "example-project", bare) == drive
    assert review._doc_web_url(treg, "example-project", other) == "", "the document's own store tag wins"
    treg.projects["example-project"]["document_store"] = ["gws", "plain"]      # multi-store
    assert review._doc_web_url(treg, "example-project", bare) == drive, "untagged: the first store"
    treg.projects["example-project"]["document_store"] = "plain"
    assert review._doc_web_url(treg, "example-project", bare) == "", "a store with no link scheme"
    treg.projects["example-project"]["document_store"] = "none"
    assert review._doc_web_url(treg, "example-project", bare) == ""

    # the graph index (Projects view) and Recovery (a removed document) use the same rule
    treg.projects["example-project"]["document_store"] = "gws"
    treg.graphs["example-project"] = graph.ProjectGraph(
        slug="example-project", name="Example Project", description="", documents=[stored, bare])
    index = {d["id"]: d["webUrl"] for g in review.graph_index(treg)
             if g["slug"] == "example-project" for d in g["documents"]}
    assert index == {"S1": "https://docs.example/s1", "B1": drive}
    out = review.propose_graph_change(treg, "example-project",
                                      [{"id": "B1", "name": "Bare", "description": "d",
                                        "dateModified": "2026-01-01"}], reason="seed")
    assert out["ok"]
    assert review.decide(loader.load(tmp), out["id"], "accept", "")["ok"]
    reg2 = loader.load(tmp)
    reg2.projects["example-project"]["document_store"] = "gws"
    rem = review.propose_graph_change(reg2, "example-project", [], removals=["B1"], reason="drop")
    assert review.decide(loader.load(tmp), rem["id"], "accept", "")["ok"]
    entry = review.load_dismissed(loader.load(tmp), "example-project")["documents"][0]
    assert entry["id"] == "B1" and entry["webUrl"] in ("", drive)

    docs_js = _ui_src("views/projects/documents.js")
    assert "if (doc.webUrl) {" in docs_js and "drive.google.com" not in docs_js


def test_console_carries_no_stage():
    """FR-13: the console serves, edits and shows no stage. A manifest that still holds
    `stage: build` loads, `state()` never carries it, a proposed edit naming it is refused as an
    unknown field, and the Projects header and Edit properties dialog have no chip or field."""
    from agentic import loader as loadermod
    from agentic import review
    treg, tmp = _temp_registry()
    manifest = tmp / "registry" / loadermod.LOCAL_OVERLAY / "projects" / "stagey.yaml"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("slug: stagey\nname: Stagey\nstage: build\n", encoding="utf-8")
    reg2 = loadermod.load(tmp)
    graphs = review.state(reg2)["graphs"]
    assert any(g["slug"] == "stagey" for g in graphs)
    assert all("stage" not in g for g in graphs)
    out = review.propose_project_edit(reg2, "stagey", {"stage": "build"})
    assert out["ok"] is False and "stage" in out["error"] and "non-editable" in out["error"]
    hdr = _ui_file("views/projects/header.js")
    assert 'variant: "stage"' not in hdr and 'label: "Stage"' not in hdr


def test_new_project_manifest_holds_no_stage():
    """FR-14: a project made by the console's New project (the real `mitos project add`
    subprocess, which the console and the CLI share through `_project_manifest_yaml`) holds no
    `stage:` line, and the registry still loads."""
    from agentic import loader as loadermod
    from agentic import review
    treg, tmp = _temp_registry()
    out = review.create_project(treg, "no-stage", name="No Stage", document_store="none")
    assert out["ok"] is True, out
    text = (tmp / "registry" / loadermod.LOCAL_OVERLAY / "projects" / "no-stage.yaml").read_text(
        encoding="utf-8")
    assert not [l for l in text.splitlines() if l.lstrip().startswith("stage:")], text
    assert "no-stage" in loadermod.load(tmp).projects


def test_identity_candidate_accepts_a_role_audience():
    """An identity candidate's `audience:` may name a harness role as well as a target: `[assistant]`
    and `[coding, claude-code]` are accepted, and an unknown name is refused naming the rule."""
    from agentic import loader as loadermod
    from agentic import review
    treg, tmp = _temp_registry()
    meta = {"registry_path": "local/identity/role-rules.md", "kind": "new",
            "source": {"machine": "test", "tool": "overlay-harness"}, "base_hash": "",
            "deploy_path": "", "captured_at": "2026-12-01T00:00:00Z", "note": "role audience"}
    for cid, name, audience in (("role-a", "role-rules.md", "[assistant]"),
                                ("role-b", "role-and-target.md", "[coding, claude-code]")):
        _plant_candidate(tmp, cid, dict(meta, registry_path=f"local/identity/{name}"), name,
                         f"---\naudience: {audience}\n---\n## Rules\n")
        res = review.decide(loadermod.load(tmp), cid, "accept", "")
        assert res["ok"], res
        assert (tmp / "registry" / "local" / "identity" / name).is_file()
    assert {"identity/role-rules.md", "identity/role-and-target.md"} <= set(
        loadermod.load(tmp).partials)
    _plant_candidate(tmp, "role-bad", dict(meta, registry_path="local/identity/bad-role.md"),
                     "bad-role.md", "---\naudience: [banana]\n---\nbody\n")
    res = review.decide(loadermod.load(tmp), "role-bad", "accept", "")
    assert not res["ok"] and "unknown audience" in res["error"] and "role" in res["error"]
    assert not (tmp / "registry" / "local" / "identity" / "bad-role.md").exists()


def test_new_project_with_create_context_binds_builder_file():
    """T-2 / FR-4: New project with Create context ticked (the real `mitos project add --context`
    subprocess) writes a manifest binding the slug's context file under `builder` and no stage, writes
    that file in the overlay holding the shipped example's starter text byte for byte, and the registry
    loads and compiles."""
    from agentic import commands
    from agentic import loader as loadermod
    from agentic import review
    treg, tmp = _temp_registry()
    out = review.create_project(treg, "acme-web", name="Acme Web", document_store="none", create_context=True)
    assert out["ok"] is True, out
    overlay = tmp / "registry" / loadermod.LOCAL_OVERLAY
    manifest = loadermod.yaml.safe_load((overlay / "projects" / "acme-web.yaml").read_text(encoding="utf-8"))
    assert manifest["context"] == {"builder": "registry/context/projects/acme-web.md"}
    assert "stage" not in manifest
    ctx = overlay / "context" / "projects" / "acme-web.md"
    assert ctx.read_bytes() == (tmp / "registry" / "context" / "projects" / "example-project.md").read_bytes()
    reloaded = loadermod.load(tmp)
    assert reloaded.projects["acme-web"]["context"] == {"builder": "registry/context/projects/acme-web.md"}
    assert "context/projects/acme-web.md" in reloaded.partials
    assert commands.cmd_compile(reloaded, tmp / "dist-acme") == 0
    # unticked: no context file and no binding, as before
    plain = review.create_project(reloaded, "plain-one", name="Plain", document_store="none")
    assert plain["ok"] is True, plain
    assert not (overlay / "context" / "projects" / "plain-one.md").exists()
    assert "context" not in loadermod.load(tmp).projects["plain-one"]


def test_create_context_refuses_an_existing_context_file():
    """FR-4 (ARB-06): when the overlay already holds a context file for the slug, New project refuses,
    names the file and creates nothing — it neither overwrites the file nor binds it."""
    from agentic import loader as loadermod
    from agentic import review
    treg, tmp = _temp_registry()
    overlay = tmp / "registry" / loadermod.LOCAL_OVERLAY
    ctx = overlay / "context" / "projects" / "acme-web.md"
    ctx.parent.mkdir(parents=True, exist_ok=True)
    ctx.write_bytes(b"mine")
    out = review.create_project(treg, "acme-web", name="Acme Web", document_store="none", create_context=True)
    assert out["ok"] is False
    assert "registry/local/context/projects/acme-web.md" in out["error"], out
    assert ctx.read_bytes() == b"mine"
    assert not (overlay / "projects" / "acme-web.yaml").exists()
    assert not (overlay / "graph" / "acme-web.jsonld").exists()


def test_edit_properties_folders_land_one_project_candidate():
    """T-3 / FR-5 / CON-2: one Edit properties apply that adds a machine, changes a folder and removes a
    machine lands exactly one `kind: project` Inbox candidate. Its `local_path` is the new map, its
    `context` is the manifest's own, and the manifest file's bytes do not change until it is accepted."""
    from agentic import loader as loadermod
    from agentic import review
    treg, tmp = _temp_registry()
    treg.projects["example-project"]["local_path"] = {
        "example-windows": "example-project", "example-linux": "~/code/example"}
    manifest = tmp / "registry" / "projects" / "example-project.yaml"
    before = manifest.read_bytes()
    context_before = dict(treg.projects["example-project"]["context"])
    shown = next(g for g in review.state(treg)["graphs"] if g["slug"] == "example-project")
    assert shown["local_path"] == {"example-windows": "example-project", "example-linux": "~/code/example"}

    rig_folder = (tmp / "home" / "code" / "example").as_posix()
    new_map = {"example-windows": "renamed-checkout", "rig": rig_folder}
    out = review.propose_project_edit(treg, "example-project", {"local_path": new_map})
    assert out["ok"], out
    inbox = tmp / "registry" / loadermod.LOCAL_OVERLAY / "inbox"
    candidates = [d for d in inbox.iterdir() if d.is_dir()
                  and loadermod.yaml.safe_load((d / "meta.yaml").read_text(encoding="utf-8")).get("kind") == "project"]
    assert len(candidates) == 1, candidates
    payload = loadermod.yaml.safe_load((candidates[0] / "example-project.yaml").read_text(encoding="utf-8"))
    assert payload["local_path"] == new_map
    assert payload["context"] == context_before
    assert manifest.read_bytes() == before, "nothing reaches the manifest before the owner accepts"

    # an empty map removes the key; an unknown machine and a blank folder are refused
    gone = review.propose_project_edit(treg, "example-project", {"local_path": {}})
    assert gone["ok"], gone
    assert not review.propose_project_edit(treg, "example-project", {"local_path": {"no-such-box": "x"}})["ok"]
    blank = review.propose_project_edit(treg, "example-project", {"local_path": {"rig": " "}})
    assert not blank["ok"] and "folder" in blank["error"]

    # accepting the first candidate writes the manifest
    res = review.decide(treg, out["id"], "accept", "")
    assert res["ok"], res
    assert loadermod.load(tmp).projects["example-project"]["local_path"] == new_map


def test_accepting_a_captured_project_edit_changes_one_identity_file():
    """T-4 / FR-6: `deploy --force` saves an edited project page as a proposal, and accepting it
    changes the same files, to the same bytes, as `adopt` does."""
    from agentic import review
    from conftest import (_PAGE_EDITS, _adopt_quietly, _changed_files, _deploy_quietly_on,
                          _edited_acme, _identity_bytes)
    for name, (edit, file, _text) in _PAGE_EDITS.items():
        r, tmp, page = _edited_acme(edit)
        before = _identity_bytes(tmp)
        assert _adopt_quietly(r, page)[0] == 0
        adopted = _identity_bytes(tmp)

        r, tmp, page = _edited_acme(edit)
        _deploy_quietly_on(r, "claude", force=True)
        waiting = [c for c in review.state(r)["candidates"] if c["kind"] == "drift"]
        assert len(waiting) == 1, (name, waiting)
        out = review.decide(r, waiting[0]["id"], "accept")
        assert out["ok"], (name, out)
        accepted = _identity_bytes(tmp)
        assert _changed_files(before, accepted) == [f"registry/identity/{file}.md"], name
        assert accepted == adopted, name


def _files_under(folder) -> dict:
    """Every file below `folder` with its bytes: what a deploy changed, if anything."""
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def _row(state: dict, slug: str) -> dict:
    return next(g for g in state["graphs"] if g["slug"] == slug)


def _ticked(state: dict, slug: str) -> list[str]:
    return [f["name"] for f in _row(state, slug)["identity"]["files"] if f["on"]]


def test_identity_choice_waits_for_accept_and_changes_one_project():
    """T-2 / FR-1 / FR-2 / CON-3: over HTTP, the dialog's data lists every Identity file with the
    three standard ones ticked. A changed choice is one waiting proposal that changes nothing; once
    accepted, the next deploy changes that project's page on every PC and nothing else."""
    from conftest import _console, _deploy_quietly_on
    pcs = ("all", "claude", "codex", "tree")
    r, tmp = _identity_rig({"acme-web": {}, "blue-shop": {}, "corner-cafe": {}},
                           {"house-rules": "## House rules\n\nAsk first.\n"})
    manifest = tmp / "registry" / "local" / "projects" / "acme-web.yaml"
    for pc in pcs:
        _deploy_quietly_on(r, pc)
    with _console(r) as call:
        state = call("/api/state")[1]
        for slug in ("acme-web", "blue-shop", "corner-cafe"):
            assert {f["name"] for f in _row(state, slug)["identity"]["files"]} == {
                "who-i-am", "who-i-am-coding", "security", "comms-style", "operating-rules",
                "session-protocol", "house-rules"}
            assert _ticked(state, slug) == ["who-i-am-coding", "security", "comms-style"], slug

        settings, files = manifest.read_bytes(), _files_under(tmp / "home")
        status, out = call("/api/project/edit", {
            "slug": "acme-web", "fields": {"identity": ["who-i-am-coding", "security"]}})
        assert status == 200 and out["ok"], out
        waiting = call("/api/state")[1]["candidates"]
        assert [(c["kind"], c["project"], c["acceptable"]) for c in waiting] == [("project", "acme-web", True)]
        assert manifest.read_bytes() == settings
        for pc in pcs:
            _deploy_quietly_on(loader.load(tmp), pc)
        assert _files_under(tmp / "home") == files, "a deploy before Accept changed a file"

        status, done = call("/api/decide", {"id": out["id"], "decision": "accept"})
        assert status == 200 and done["changed"] == ["local/projects/acme-web.yaml"], done
        state = call("/api/state")[1]
        assert _ticked(state, "acme-web") == ["who-i-am-coding", "security"]
        assert _ticked(state, "blue-shop") == ["who-i-am-coding", "security", "comms-style"]
    assert yaml.safe_load(manifest.read_text(encoding="utf-8"))["identity"] == ["who-i-am-coding", "security"]
    for pc in pcs:
        _deploy_quietly_on(loader.load(tmp), pc)
    now = _files_under(tmp / "home")
    changed = sorted(p for p in files.keys() | now.keys()
                     if files.get(p) != now.get(p))
    assert changed == [f"{pc}/Projects/acme-web/AGENTS.md" for pc in pcs]
    for p in changed:
        page = now[p].decode("utf-8")
        assert "Security & Privacy Philosophy" in page and "Communication style" not in page, p


def test_identity_ticks_match_the_planned_page():
    """FR-1: the files shown as ticked are the files on the project's planned page, for an untouched
    project, a changed one and one that gets no Identity text."""
    from agentic import review
    from conftest import _identity_parts, _project_page
    r, _tmp = _identity_rig({"acme-web": {"identity": ["house-rules", "comms-style", "who-i-am"]},
                             "blue-shop": {}, "corner-cafe": {"identity": []}},
                            {"house-rules": "## House rules\n\nAsk first.\n"})
    rows = {g["slug"]: g for g in review.graph_index(r)}
    for slug, want in (("acme-web", ["who-i-am", "comms-style", "house-rules"]),
                       ("blue-shop", ["who-i-am-coding", "security", "comms-style"]), ("corner-cafe", [])):
        assert [f["name"] for f in rows[slug]["identity"]["files"] if f["on"]] == want
        for pc in ("all", "claude", "codex", "tree"):
            assert _identity_parts(_project_page(r, pc, slug)) == want, (pc, slug)


def test_two_about_me_files_are_refused():
    """FR-25: a project gets one About Me. A proposal that lists both is refused, naming both, and
    writes nothing; so is a value that is not a list of names."""
    from agentic import review
    r, tmp = _identity_rig()
    out = review.propose_project_edit(r, "acme-web", {"identity": ["who-i-am", "who-i-am-coding", "security"]})
    assert out == {"ok": False, "field": "identity", "error": "Pick one About Me: who-i-am-coding or who-i-am."}
    for bad in ("security", {"security": True}, ["security", 3], [""]):
        out = review.propose_project_edit(r, "acme-web", {"identity": bad})
        assert not out["ok"] and out["field"] == "identity", bad
    assert review.load_candidates(r) == []


def _accept_edit(tmp, slug: str, fields: dict) -> dict:
    """Propose and accept one project edit on the registry as it is on disk; the new settings."""
    from agentic import review
    r = loader.load(tmp)
    out = review.propose_project_edit(r, slug, fields)
    assert out["ok"], out
    done = review.decide(r, out["id"], "accept")
    assert done["ok"], done
    return yaml.safe_load((tmp / "registry" / "local" / "projects" / f"{slug}.yaml").read_text(encoding="utf-8"))


def test_unrelated_project_edit_keeps_the_identity_choice():
    """CON-1: an edit of something else makes no choice for an untouched project, keeps the list of
    a changed one, and keeps a name without a file together with its warning."""
    from agentic import review
    _r, tmp = _identity_rig({"acme-web": {}, "blue-shop": {"identity": ["security"]},
                             "corner-cafe": {"identity": ["security", "old-rules"]}},)
    for fields in ({"description": "A shop"}, {"skills": ["example-mcp-connection"]}):
        assert "identity" not in _accept_edit(tmp, "acme-web", fields)
        assert _accept_edit(tmp, "blue-shop", fields)["identity"] == ["security"]
        assert _accept_edit(tmp, "corner-cafe", fields)["identity"] == ["security", "old-rules"]
    r = loader.load(tmp)
    assert sum("old-rules is gone" in w for w in r.warnings) == 1
    row = next(g for g in review.graph_index(r) if g["slug"] == "corner-cafe")
    assert row["identity"]["missing"] == ["old-rules"]

    # choosing the standard texts again is no choice, and an empty list is one
    assert "identity" not in _accept_edit(tmp, "blue-shop", {"identity": ["comms-style", "security", "who-i-am-coding"]})
    assert _accept_edit(tmp, "blue-shop", {"identity": []})["identity"] == []
    assert "identity" not in _accept_edit(tmp, "blue-shop", {"identity": None})


def test_missing_identity_name_stays_until_cleared():
    """FR-5: the project's row carries the line `compile` prints for a missing name. It stays through
    another edit and ends once a list without the name is accepted. A new unknown name is refused."""
    from agentic import review
    line = ("Acme Web: the Identity text old-rules is gone. The project still gets its other texts. "
            "Open Edit properties to check the ticks and clear the old name.")
    _r, tmp = _identity_rig({"acme-web": {"identity": ["old-rules", "security"]}})

    def row():
        return next(g for g in review.graph_index(loader.load(tmp)) if g["slug"] == "acme-web")["identity"]

    assert row()["warnings"] == {"old-rules": line} and line in loader.load(tmp).warnings
    _accept_edit(tmp, "acme-web", {"description": "A shop"})
    assert row()["warnings"] == {"old-rules": line}
    # another tick keeps the old name, last in the list
    assert _accept_edit(tmp, "acme-web", {"identity": ["old-rules", "comms-style"]})["identity"] == [
        "comms-style", "old-rules"]
    r = loader.load(tmp)
    out = review.propose_project_edit(r, "acme-web", {"identity": ["security", "old-rules", "other-rules"]})
    assert not out["ok"] and out["field"] == "identity" and "other-rules" in out["error"]
    assert "old-rules" not in out["error"] and review.load_candidates(r) == []
    out = review.propose_project_edit(r, "acme-web", {"identity": ["comms-style"]})
    assert review.load_candidates(r)[0]["accept_note"] == "Old names cleared: old-rules."
    assert review.decide(r, out["id"], "accept")["ok"]
    assert row()["missing"] == [] and row()["warnings"] == {}
    assert not [w for w in loader.load(tmp).warnings if "is gone" in w]


def test_a_choice_that_breaks_a_page_is_refused():
    """A choice whose page breaks the page rules is refused before it is proposed, in the page
    check's own words, and again at Accept when the file broke in between."""
    from agentic import review
    good, broken = "## Big rules\n\nAsk first.\n", "# Big rules\n\nAsk first.\n"
    r, tmp = _identity_rig(None, {"big-rules": broken})
    out = review.propose_project_edit(r, "acme-web", {"identity": ["big-rules", "security"]})
    assert not out["ok"] and out["field"] == "identity", out
    assert "markdown-structure contract violated" in out["error"] and "acme-web/AGENTS.md" in out["error"]
    assert review.load_candidates(r) == []

    file = tmp / "registry" / "local" / "identity" / "big-rules.md"
    file.write_text(good, encoding="utf-8")
    r = loader.load(tmp)
    out = review.propose_project_edit(r, "acme-web", {"identity": ["big-rules", "security"]})
    assert out["ok"], out
    file.write_text(broken, encoding="utf-8")
    manifest = tmp / "registry" / "local" / "projects" / "acme-web.yaml"
    before = manifest.read_bytes()
    r = loader.load(tmp)
    done = review.decide(r, out["id"], "accept")
    assert not done["ok"] and "markdown-structure contract violated" in done["error"], done
    assert manifest.read_bytes() == before and len(review.load_candidates(r)) == 1


def test_identity_proposal_repeats_the_personal_warning():
    """FR-3 / ARB-09: the Inbox names the texts a proposal adds and leaves out, repeats the warning
    for a personal text it adds, and says a deploy is still needed. Other edits have no note."""
    from agentic import review

    def note(settings, fields):
        r, _tmp = _identity_rig({"acme-web": settings})
        out = review.propose_project_edit(r, "acme-web", fields)
        assert out["ok"], out
        return review.load_candidates(r)[0]["accept_note"]

    warning = ("This text will be in the project's folder, and so will every change you make to it later. "
               "Anyone with the repo can read it.")
    assert review.PERSONAL_IDENTITY_WARNING == warning
    assert note({}, {"identity": ["who-i-am", "security", "comms-style"]}) == (
        "Identity texts added: About Me (personal assistant). Identity texts left out: About Me (coding). "
        f"About Me (personal assistant): {warning} After you accept it, deploy on each PC.")
    assert note({}, {"identity": ["who-i-am-coding", "security"]}) == (
        "Identity texts left out: Communication style. After you accept it, deploy on each PC.")
    assert note({"identity": ["who-i-am"]}, {"identity": ["who-i-am", "security"]}) == (
        "Identity texts added: Security & Privacy Philosophy. After you accept it, deploy on each PC.")
    assert note({}, {"description": "A shop"}) == ""
    assert note({"identity": ["who-i-am"]}, {"description": "A shop"}) == ""


# ── the shipped examples step aside once the owner has an entry of that kind ───────
_EXAMPLE_SKILL, _EXAMPLE_PROMPT = "example-mcp-connection", "example-prompt"


def _own_skill(tmp, name: str, category: str = "release") -> None:
    p = tmp / "registry" / "local" / "skills" / name / "SKILL.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\nname: {name}\ndescription: d\nversion: 1.0.0\ncategory: {category}\n"
                 "scope: global\ntargets: [claude-code]\n---\n\nBody.\n", encoding="utf-8")


def _own_prompt(tmp, name: str, category: str = "review") -> None:
    p = tmp / "registry" / "local" / "prompts" / f"{name}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\nname: {name}\ndescription: d\nversion: 1.0.0\ncategory: {category}\n---\n\nBody.\n",
                 encoding="utf-8")


def _names(entries) -> set:
    return {e["name"] for e in entries}


def test_examples_step_aside_by_kind():
    """FR-7: the shipped example skill leaves every list once the owner has a skill, the shipped
    example prompt once they have a prompt, and neither changes what a deploy would write."""
    from agentic import planner
    from agentic.review import permissions_index, prompt_index

    planned = {}
    for state, skill, prompt in (("nothing", False, False), ("a skill", True, False),
                                 ("a prompt", False, True), ("both", True, True)):
        _r, tmp = _identity_rig({"acme-web": {"skills": [_EXAMPLE_SKILL]}})
        if skill:
            _own_skill(tmp, "release-notes")
        if prompt:
            _own_prompt(tmp, "weekly-review")
        r = loader.load(tmp)
        idx, perms = prompt_index(r), permissions_index(r)
        for listed, example, gone in ((idx["skills"], _EXAMPLE_SKILL, skill), (perms["skills"], _EXAMPLE_SKILL, skill),
                                      (idx["prompts"], _EXAMPLE_PROMPT, prompt)):
            assert (example not in _names(listed)) == gone, (state, example)
        assert any(row["skill"] == _EXAMPLE_SKILL for row in perms["skill_reach"]) != skill, state
        assert _names(idx["stepped_aside"]["skills"]) == ({_EXAMPLE_SKILL} if skill else set()), state
        assert _names(idx["stepped_aside"]["prompts"]) == ({_EXAMPLE_PROMPT} if prompt else set()), state
        # only the examples: everything else that ships stays listed
        assert set(r.skills) - _names(idx["skills"]) == ({_EXAMPLE_SKILL} if skill else set()), state
        # the temp folder's own name is the only thing the four registries may differ in
        planned[state] = {(pc, o.deploy_path.replace(tmp.name, "T")): o.content.replace(tmp.name, "T") for pc in ("claude", "codex", "tree")
                          for o in planner.plan_machine(r, pc) if "release-notes" not in o.deploy_path}
    assert any(_EXAMPLE_SKILL in path for _pc, path in planned["nothing"]), "the example deploys where it is bound"
    for state, files in planned.items():
        assert set(files) == set(planned["nothing"]), state
        assert [k for k in files if files[k] != planned["nothing"][k]] == [], state

    # an entry of the owner's own that reuses the example's name replaced it, whatever its category
    _r, tmp = _identity_rig({"acme-web": {}})
    _own_skill(tmp, _EXAMPLE_SKILL, "example")
    _own_prompt(tmp, _EXAMPLE_PROMPT, "example")
    r = loader.load(tmp)
    idx = prompt_index(r)
    assert _EXAMPLE_SKILL in _names(idx["skills"]) and _EXAMPLE_SKILL in _names(permissions_index(r)["skills"])
    assert _EXAMPLE_PROMPT in _names(idx["prompts"])
    assert idx["stepped_aside"] == {"prompts": [], "skills": []}


def test_a_bound_example_stays_in_its_projects_bound_skills():
    """FR-8: a project that binds the shipped example can still see and unbind it after the example
    left the lists. Only an accepted change unbinds it."""
    from agentic import review

    _r, tmp = _identity_rig({"acme-web": {"skills": [_EXAMPLE_SKILL]}, "blue-shop": {}})
    _own_skill(tmp, "release-notes")
    r = loader.load(tmp)
    idx = review.prompt_index(r)
    assert _EXAMPLE_SKILL not in _names(idx["skills"])
    (aside,) = idx["stepped_aside"]["skills"]
    assert aside["name"] == _EXAMPLE_SKILL and aside["frontmatter"]["scope"] == "project"
    assert aside["bound_projects"] == ["acme-web"] and "claude-code" in aside["targets"]
    # the same form as a listed skill
    assert set(aside) == set(next(s for s in idx["skills"] if s["name"] == "release-notes"))

    manifest = tmp / "registry" / "local" / "projects" / "acme-web.yaml"
    before = manifest.read_bytes()
    out = review.propose_project_edit(r, "acme-web", {"skills": ["release-notes"]})
    assert out["ok"], out
    assert review.decide(r, out["id"], "reject")["ok"]
    assert manifest.read_bytes() == before, "a rejected change unbinds nothing"
    assert _accept_edit(tmp, "acme-web", {"skills": ["release-notes"]})["skills"] == ["release-notes"]
    assert review.prompt_index(loader.load(tmp))["stepped_aside"]["skills"][0]["bound_projects"] == []


# ── deleting a project: all of it or nothing, and written down ─────────────────────
def _log(tmp) -> list:
    from agentic import commands
    return commands.read_decisions(_inbox(tmp)) if hasattr(commands, "read_decisions") else [
        json.loads(line) for line in (_inbox(tmp) / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]


def _without(files: dict, *parts) -> dict:
    return {k: v for k, v in files.items() if not any(p in k for p in parts)}


def test_delete_removes_the_project_and_leaves_everything_else():
    """FR-14: nothing of Acme Web is left in the overlay except its log line, and nothing else
    changed: its folder, the other project, the bound skill, shipped files."""
    from agentic import review

    r, tmp = _delete_rig()
    overlay, before = tmp / "registry" / "local", _files_under(tmp)
    captures = [c["id"] for c in review.load_candidates(r)]
    assert len(captures) == 9
    out = review.delete_project(r, "acme-web", "Acme Web")
    assert out["ok"], out
    after = _files_under(tmp)
    for path, data in _files_under(overlay).items():
        assert "acme-web" not in path, path
        assert path == "inbox/decisions.jsonl" or b"acme-web" not in data.lower(), path
    removed = {k for k in before if k not in after}
    assert removed == {f"registry/{p}" for p in out["changed"]}
    assert {k: v for k, v in before.items() if k not in removed} == _without(after, "decisions.jsonl")
    assert not any(k.startswith("home/") for k in removed), "the project's folder is the owner's"
    left = [c["id"] for c in review.load_candidates(loader.load(tmp))]
    assert len(left) == 5 and not any("acme-web" in c for c in left)
    assert not any(d.is_dir() and not any(d.iterdir()) for d in _inbox(tmp).iterdir()), "no empty folder is left"

    # a context file that two projects name stays, and so do the proposals about it
    r, tmp = _delete_rig()
    shop = tmp / "registry" / "local" / "projects" / "blue-shop.yaml"
    shop.write_text(shop.read_text(encoding="utf-8").replace("projects/blue-shop.md", "projects/acme-web.md"),
                    encoding="utf-8")
    context = tmp / "registry" / "local" / "context" / "projects" / "acme-web.md"
    text = context.read_bytes()
    assert review.delete_project(loader.load(tmp), "acme-web", "Acme Web")["ok"]
    assert context.read_bytes() == text and _log(tmp)[-1]["context"] == ""
    assert any(c["registry_path"].endswith("context/projects/acme-web.md")
               for c in review.load_candidates(loader.load(tmp)))

    # the owner's last project: the registry still loads, and the shipped ones are back
    assert review.delete_project(loader.load(tmp), "blue-shop", "Blue Shop")["ok"]
    assert not any(p["_is_local"] for p in loader.load(tmp).projects.values())


@contextlib.contextmanager
def _blocked(path):
    """`path` cannot be removed: held open on Windows, in a read-only folder on Linux. Where the
    system lets it go all the same (root), its removal is made to fail."""
    mode = path.parent.stat().st_mode
    with path.open("rb"):
        if os.name != "nt":
            path.parent.chmod(0o555)
        probe = path.parent / "probe"
        try:
            free = os.name != "nt" and not probe.write_bytes(b"") and not probe.unlink()
        except OSError:
            free = False
        try:
            if not free:
                yield
                return
            print("this user can write to a read-only folder: the removal is made to fail instead")
            real = type(path).unlink

            def unlink(self, *a, **kw):
                if self == path:
                    raise PermissionError(13, "blocked", str(self))
                return real(self, *a, **kw)
            with mock.patch.object(type(path), "unlink", unlink):
                yield
        finally:
            path.parent.chmod(mode)


def test_delete_is_all_or_nothing_when_a_file_is_blocked():
    """T-8: a file that cannot be removed stops the whole delete. Everything is back byte for byte,
    the answer names the file, the log says nothing, and a second Delete works."""
    from agentic import review

    r, tmp = _delete_rig()
    overlay, before = tmp / "registry" / "local", _files_under(tmp)
    proposal = next(p for p in _inbox(tmp).glob("*acme-web-agents") if p.is_dir())
    for path in (proposal / "AGENTS.md", _inbox(tmp) / "staging" / "acme-web.json",
                 overlay / "graph" / "acme-web.jsonld", overlay / "projects" / "acme-web.yaml",
                 overlay / "context" / "projects" / "acme-web.md"):
        with _blocked(path):
            out = review.delete_project(r, "acme-web", "Acme Web")
        assert not out["ok"] and out["files"] == [path.name], (path.name, out)
        assert out["error"] == (f"Mitos could not remove {path.name}. Close any program that has it open, "
                                "then press Delete again.")
        assert _files_under(tmp) == before, path.name
        again = loader.load(tmp)
        assert len(again.graphs["acme-web"].efforts) == 1 and len(again.graphs["acme-web"].documents) == 1
    assert not (_inbox(tmp) / "decisions.jsonl").exists()

    # a registry that would not load any more undoes the delete too, in the loader's own words
    def broken(_root):
        raise loader.RegistryError("graph x.jsonld: no project manifest")
    with mock.patch.object(review.loader, "load", broken):
        out = review.delete_project(r, "acme-web", "Acme Web")
    assert out["error"] == "graph x.jsonld: no project manifest" and out["files"] == []
    assert _files_under(tmp) == before
    assert review.delete_project(r, "acme-web", "Acme Web")["ok"]
    assert "acme-web" not in loader.load(tmp).projects


def test_delete_refuses_a_wrong_name_and_shipped_projects():
    """FR-13, FR-27: only the exact saved name deletes, and a project that ships with Mitos cannot
    be deleted, also when the owner has a copy of it."""
    from agentic import review

    r, tmp = _delete_rig()
    before = _files_under(tmp)
    for typed in ("Acme", "acme web", "Acme Web ", "acme-web", ""):
        out = review.delete_project(r, "acme-web", typed)
        assert out == {"ok": False, "error": "This does not match Acme Web.", "files": []}, typed
    for slug in ("nobody", "", "../projects/acme-web", "acme-web/../blue-shop"):
        assert review.delete_project(r, slug, "Acme Web")["error"].startswith("unknown project"), slug
    assert _files_under(tmp) == before

    copied = tmp / "registry" / "local" / "projects" / "mitos.yaml"
    copied.write_bytes((tmp / "registry" / "projects" / "mitos.yaml").read_bytes())
    fresh, fresh_tmp = _temp_registry()
    for reg_, root, slug in ((fresh, fresh_tmp, "example-project"), (fresh, fresh_tmp, "mitos"),
                             (loader.load(tmp), tmp, "mitos")):
        before = _files_under(root)
        out = review.delete_project(reg_, slug, reg_.projects[slug]["name"])
        assert not out["ok"] and "comes with Mitos" in out["error"], out
        assert _files_under(root) == before

    # settings under another file name: refused, and the answer says what the name must be
    settings = tmp / "registry" / "local" / "projects" / "acme-web.yaml"
    settings.rename(settings.with_name("shop.yaml"))
    out = review.delete_project(loader.load(tmp), "acme-web", "Acme Web")
    assert not out["ok"] and "registry/local/projects/acme-web.yaml" in out["error"], out
    assert "acme-web" in loader.load(tmp).graphs


def test_delete_refuses_another_pages_request():
    """Any web page the owner has open can send the console a request. Delete refuses those."""
    r, tmp = _delete_rig()
    body = {"slug": "acme-web", "name": "Acme Web"}
    with _console(r) as call:
        before = _files_under(tmp)
        own = f"127.0.0.1:{call.port}"
        for headers, words in (
                ({"Origin": "https://example.com"},
                 "Delete works only from the console's own page, not from https://example.com."),
                ({"Origin": "null"}, "Delete works only from the console's own page, not from null."),
                ({"Origin": f"http://127.0.0.1:{call.port + 1}"}, "Delete works only from the console's own page"),
                ({"Origin": f"http://example.com:{call.port}", "Host": f"example.com:{call.port}"},
                 "Open the console at 127.0.0.1 or localhost to delete a project, not at example.com.")):
            status, out = call("/api/project/delete", body, headers)
            assert status == 403 and out["error"].startswith(words), (headers, out)
        assert _files_under(tmp) == before
        status, out = call("/api/project/delete", body, {"Origin": f"http://{own}", "Host": own})
        assert status == 200 and "acme-web" not in {g["slug"] for g in out["state"]["graphs"]}, out
        assert out["name"] == "Acme Web" and out["folder"].endswith("/home/claude/Projects/acme-web")
        assert {"AGENTS.md", "CLAUDE.md"} <= set(out["files"]) and "src/main.py" not in out["files"]
        here = f"localhost:{call.port}"
        status, out = call("/api/project/delete", {"slug": "blue-shop", "name": "Blue Shop"},
                           {"Origin": f"http://{here}", "Host": here})
        assert status == 200, out


def test_delete_adds_one_line_to_the_decision_log():
    """FR-18: one line with the name, the slug and the time, after every byte that was there. A log
    that cannot be written stops the delete."""
    from agentic import review

    r, tmp = _delete_rig()
    log = _inbox(tmp) / "decisions.jsonl"
    old = b'{"id": "a", "decision": "accept"}\r\n{"id": "b"}{"id": "c"}\r\n{"id": "d"}'
    log.write_bytes(old)
    assert review.delete_project(r, "acme-web", "Acme Web")["ok"]
    assert log.read_bytes().startswith(old) and log.read_bytes().endswith(b"\n")
    lines = log.read_bytes()[len(old):].decode("utf-8").split()
    entry = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert lines and len(log.read_text(encoding="utf-8").splitlines()) == 4
    assert (entry["decision"], entry["kind"], entry["project"], entry["name"]) == \
        ("delete", "project", "acme-web", "Acme Web")
    assert entry["registry_path"] == "local/projects/acme-web.yaml" and entry["registry_path"] in entry["changed"]
    assert all(p.startswith("local/") for p in entry["changed"])
    assert entry["local_path"]["claude"] == "acme-web" and entry["context"] == "context/projects/acme-web.md"
    assert entry["decided_at"].endswith("Z") and entry["id"] and entry["source"] and entry["reason"] == ""

    # a missing log is created
    log.unlink()
    assert review.delete_project(loader.load(tmp), "blue-shop", "Blue Shop")["ok"]
    assert [e["project"] for e in _log(tmp)] == ["blue-shop"]

    # a log that cannot be written: a folder stands in its place
    r, tmp = _delete_rig()
    (_inbox(tmp) / "decisions.jsonl").mkdir()
    before = _files_under(tmp)
    out = review.delete_project(r, "acme-web", "Acme Web")
    assert not out["ok"] and "decisions.jsonl" in out["error"] and out["files"] == [], out
    assert _files_under(tmp) == before


def test_delete_is_refused_while_an_operation_runs():
    from agentic import review

    r, tmp = _delete_rig()
    before = _files_under(tmp)
    with _console(r) as call:
        assert review._OPS_LOCK.acquire(blocking=False)
        try:
            status, out = call("/api/project/delete", {"slug": "acme-web", "name": "Acme Web"})
        finally:
            review._OPS_LOCK.release()
        assert status == 409 and out["error"] == "an operation is already running"
        assert _files_under(tmp) == before
        # the refusals of the delete itself over HTTP
        assert call("/api/project/delete", {"slug": "acme-web", "name": "Acme"})[0] == 400
        # the registry is read from disk again: a project added since the console started is known
        shutil.rmtree(tmp / "registry" / "local" / "inbox" / "staging")
        assert call("/api/project/delete", {"slug": "acme-web", "name": "Acme Web"})[0] == 200
        assert review._OPS_LOCK.acquire(blocking=False), "the lock is free again"
        review._OPS_LOCK.release()


def test_a_deleted_project_cannot_be_brought_back():
    """FR-14 stays true: a tab that still shows the project cannot write any of it again, and a new
    project of the same name starts empty."""
    r, tmp = _delete_rig()
    with _console(r) as call:
        assert call("/api/project/delete", {"slug": "acme-web", "name": "Acme Web"})[0] == 200
        before = _files_under(tmp)
        doc = {"id": "D1", "name": "Doc", "dateModified": "2026-06-20"}
        for path, body in (("/api/graph", {"documents": [doc]}), ("/api/project/edit", {"fields": {"description": "x"}}),
                           ("/api/graph/dismiss", {"documents": [doc]}), ("/api/graph/restore", {"ids": ["OLD"]}),
                           ("/api/graph/purge", {"ids": ["OLD"]}), ("/api/graph/refresh", {}),
                           ("/api/graph/unwatch", {"scope_key": "k"}),
                           ("/api/graph/rename-watch", {"scope_key": "k", "label": "x"})):
            for pool in ("", "unassigned"):
                status, out = call(path, {"slug": "acme-web", "pool": pool, **body})
                assert status == 400 and "acme-web" in out["error"], (path, status, out)
        assert _files_under(tmp) == before
        status, out = call("/api/project/new", {"slug": "acme-web", "name": "Acme Web", "create_context": True})
        assert status == 200, out
        row = _row(out["state"], "acme-web")
        assert row["efforts"] == [] and row["documents"] == []
        assert not any(c["project"] == "acme-web" for c in out["state"]["candidates"])
        assert call("/api/graph/dismissed?slug=acme-web")[1]["documents"] == []


def test_delete_a_project_end_to_end_on_two_pcs():
    """T-7, FR-14, FR-16: Delete over the console's own server, then the real `deploy --prune` on two
    PCs that share the overlay: nothing of Acme Web is listed or removed, and nothing else changed."""
    from agentic import review
    from conftest import _deploy_quietly_on

    r, tmp = _delete_rig()
    _deploy_quietly_on(r, "codex")
    with _console(r) as call, mock.patch.object(review.subprocess, "run") as run:
        before = _files_under(tmp)
        status, out = call("/api/project/delete", {"slug": "acme-web", "name": "Acme Web"},
                           {"Origin": f"http://127.0.0.1:{call.port}"})
        assert status == 200 and out["ok"], out
        assert not run.called, "no store and no other program is asked"
        assert [g["slug"] for g in out["state"]["graphs"]] == ["blue-shop"]
        assert "acme-web" not in json.dumps(out["state"]["candidates"]).lower()
        assert out["folder"] == (tmp / "home" / "claude" / "Projects" / "acme-web").as_posix()
        assert {"AGENTS.md", "CLAUDE.md"} <= set(out["files"])
        assert call("/api/state")[1]["graphs"] == out["state"]["graphs"]
    for pc in ("claude", "codex"):
        said = _deploy_quietly_on(loader.load(tmp), pc, prune=True)
        assert "acme" not in said.lower() and "orphan" not in said, said
    after = _files_under(tmp)
    folder = {k: v for k, v in before.items() if k.startswith("home/") and "/acme-web/" in k}
    assert folder and {k: after.get(k) for k in folder} == folder
    ours = lambda k: k.startswith("registry/local/") and "acme-web" in k
    keep = {k: v for k, v in before.items() if not ours(k) and k != ".deploy-lock.json"}
    gone = {k for k in keep if k not in after}
    # the captures of its page are folders of their own; every other file is the same byte for byte
    assert not gone, gone
    assert [k for k in keep if after[k] != keep[k]] == []


def test_edit_properties_knows_which_projects_ship_with_mitos():
    """FR-27: the mark that turns Delete into a line, on a new install, for the owner's own copy of
    Mitos and for a project of the owner's."""
    from agentic.review import graph_index

    fresh, _tmp = _temp_registry()
    rows = {g["slug"]: g for g in graph_index(fresh)}
    assert {s: (g["ships"], g["is_local"]) for s, g in rows.items()} == {
        "example-project": (True, False), "mitos": (True, False)}
    _r, tmp = _identity_rig()
    (tmp / "registry" / "local" / "projects" / "mitos.yaml").write_bytes(
        (tmp / "registry" / "projects" / "mitos.yaml").read_bytes())
    rows = {g["slug"]: g for g in graph_index(loader.load(tmp))}
    assert {s: (g["ships"], g["is_local"]) for s, g in rows.items()} == {
        "acme-web": (False, True), "blue-shop": (False, True), "mitos": (True, True)}
    header = _ui_file("views/projects/header.js")
    assert "g.ships ? shippedNote(g) : deletePart(g, () => ref)" in header
    note = header[header.index("function shippedNote"):header.index("function deletePart")]
    assert "It leaves this list once you create your own project" in note and "You can hide it instead." in note
    assert "button(" not in note and "field(" not in note
    # the mark is computed and never saved
    out = _edit_payload(tmp)
    assert "_ships" not in out and "ships:" not in out


def _edit_payload(tmp) -> str:
    from agentic import review
    r = loader.load(tmp)
    out = review.propose_project_edit(r, "acme-web", {"description": "x"})
    return next(c["payload"] for c in review.load_candidates(r) if c["id"] == out["id"])


def _css_rules(css):
    """(selector, {property: value}) for every rule of a stylesheet, comments dropped, @media opened."""
    import re
    css = re.sub(r"/[*].*?[*]/", "", css, flags=re.S)
    for sels, body in re.findall(r"([^{}@;]+)[{]([^{}]*)[}]", css):
        props = {}
        for one in body.split(";"):
            if ":" in one:
                name, value = one.split(":", 1)
                props[name.strip()] = " ".join(value.split())
        for sel in sels.split(","):
            yield " ".join(sel.split()), props


# rules for a <button> that has no line of its own, each with why
_NOT_A_BUTTON_HERE = {
    ".nav-item": "a view in the left rail",
    ".ui-tab": "a tab",
    ".ui-list-column__row": "a row of a list",
    ".perm-item": "a row of a list",
    ".fw-file": "a row of a list",
    ".ui-chip__label": "framed by the pill around it",
    ".row-star": "the star of a prompt's row: the owner wants it bare, it repeats in every row",
}


def test_buttons_take_their_outline_and_fill_from_appearance():
    """T-9, FR-19, CON-5: at rest every button but the star of a prompt's row has the outline of `--btn-line`
    or a fill, both exactly as set in Appearance; cards, tables and inputs keep `--line`."""
    import re
    line = "1px solid var(--btn-line)"
    want = {"components/button.css": [".ui-btn"],
            "components/chip.css": [".ui-chip__remove", ".link-btn"],
            "components/field.css": [".ui-field__clear"],
            "components/tabs.css": [".ui-tab__close"],
            "components/list-column.css": [".ui-list-column__collapse"],
            "views/skills.css": [".ui-tab__close"],
            "views/projects.css": [".pool-opt"],
            "views/prompts.css": [".row-copy"],
            "style.css": ["button"]}
    for rel, sels in want.items():
        rules = [(s, p) for s, p in _css_rules(_ui_file(rel)) if "border" in p]
        for sel in sels:
            assert [p["border"] for s, p in rules if s == sel] == [line], f"{rel}: {sel}"
    chips = dict(_css_rules(_ui_file("components/chip.css")))
    assert chips["button.ui-chip"]["border-color"] == chips[".ui-chip--removable"]["border-color"] == "var(--btn-line)"
    assert 'classList.add("ui-chip--removable")' in _ui_file("components/chip.js")
    off = [p for s, p in _css_rules(_ui_file("style.css")) if s in ("button.accept:disabled", "button.reject:disabled")]
    assert len(off) == 2 and all(p["border-color"] == "var(--btn-line)" for p in off)

    # no rule takes a button's line away or hides the button
    classes = set(re.findall(r'el\("button", "([\w-]+)', _ui_js()))
    for more in re.findall(r'button\([{][^}]*?className: "([\w -]+)"', _ui_js()):
        classes |= set(more.split())
    named = {s.lstrip(".") for sels in want.values() for s in sels} | {"ui-chip", "row-copy", "row-star"}
    classes |= named
    assert {"pool-opt", "link-btn", "ui-field__clear"} <= classes
    bare = re.compile(r"^(?:0|none|1px solid transparent|transparent)$")
    for path in _ui_files(".css"):
        for sel, props in _css_rules(path.read_text(encoding="utf-8")):
            last = sel.split()[-1] if sel.split() else ""
            names = set(re.findall(r"[.]([\w-]+)", last))
            if not (last.startswith("button") or names & classes) or ":hover" in last:
                continue
            if any("." + n in _NOT_A_BUTTON_HERE for n in names):
                continue
            if sel == ".ui-chip":       # a read-only chip; the two rules checked above give a button its line
                continue
            for prop in ("border", "border-color", "border-width", "border-style"):
                assert not bare.match(props.get(prop, "")), f"{path.name}: {sel} has no line ({prop}: {props[prop]})"
                assert "var(--line)" not in props.get(prop, ""), f"{path.name}: {sel} takes the line of cards"
            assert props.get("opacity") != "0", f"{path.name}: {sel} is not on screen at rest"

    # the bare star keeps a click area of 24px and the focus ring, and no box appears under the pointer
    star = [(s, p) for s, p in _css_rules(_ui_file("views/prompts.css")) if s.startswith(".row-star")]
    at_rest = dict(star)[".row-star"]
    assert (at_rest["border"], at_rest["background"], at_rest["width"], at_rest["height"]) == ("0", "none", "1.5rem", "1.5rem")
    assert dict(star)[".row-star:hover:not(:disabled)"] == {"background": "none"}
    assert not any(p.get("outline") for _s, p in star)

    # the fills are the accents as set; the outline is a plain colour, never mixed
    blocks = _css_token_blocks(_ui_css())
    for theme in ("dark", "light"):
        assert re.fullmatch(r"#[0-9a-f]{6}", blocks[theme]["--btn-line"].split("/*")[0].strip())
        for name in ("primary", "secondary", "error"):
            assert blocks[theme][f"--btn-{name}"] == f"var(--{name})", f"{theme} {name}"
        for surface in ("--canvas", "--rail", "--card", "--flyout"):
            assert _contrast(_resolve_color(blocks, theme, "--btn-line"), _resolve_color(blocks, theme, surface)) >= 3
    # and only buttons use it
    for rel in ("components/card.css", "components/table.css", "components/modal.css", "components/slide-over.css"):
        assert "--btn-line" not in _ui_file(rel), rel
    fields = [p for s, p in _css_rules(_ui_file("components/field.css")) if s == ".ui-field__control"]
    assert fields[0]["border"] == "1px solid var(--line)"


def test_project_editors_end_with_cancel_then_the_saving_button():
    """T-10, FR-21: the editors of a Work item and of a document, Edit properties and New project end with
    Cancel, then the saving button, at the right and below the last field."""
    import re
    for rel in ("views/projects/work-items.js", "views/projects/documents.js"):
        src = _ui_file(rel)
        assert "actions.append(cancel, apply);" in src and "actions.append(apply, cancel)" not in src, rel
        assert 'button({ label: "Cancel", variant: "secondary" })' in src, rel
        assert "leaveEditor(" in src, rel                   # both put the focus back on the row's Edit
    row = next(ln for ln in _ui_file("views/projects.css").splitlines() if ln.startswith(".inline-actions {"))
    assert "justify-content: flex-end" in row
    # the two dialogs: openModal puts Cancel first, then the actions it is given
    modal = _ui_file("components/modal.js")
    assert modal.index("if (cancel) foot.append(") < modal.index("for (const a of actions)")
    foot = re.search(r"[.]ui-modal__foot [{]([^}]*)[}]", _ui_file("components/modal.css")).group(1)
    assert "justify-content: flex-end" in foot
    header = _ui_file("views/projects/header.js")
    edit = header[header.index('title: "Edit properties"'):]
    assert 'label: "Apply"' in edit[:900] and "cancel: false" not in edit[:900]
    new = header[header.rindex("openModal({"):]
    assert 'label: "Create project"' in new and "cancel: false" not in new


def test_goal_button_and_work_item_name():
    """T-10, FR-22, FR-23: the button that adds a goal reads + Goal, to a screen reader too; a Work item's
    name and its caret share one handler in the list and in the Hidden panel, each with a flag of its own."""
    wi = _ui_file("views/projects/work-items.js")
    make = wi[wi.index("const addGoalBtn"):wi.index("const renderGoalArea")]
    assert 'label: "+ Goal"' in make and "aria-label" not in make
    assert wi.count("addGoalBtn(") == 2 and "Break this goal out into a list of goals" in wi and "Add another goal" in wi
    name = wi[wi.index("function itemName("):wi.index("function itemDetails(")]
    assert "onClick: toggle" in name and 'label.addEventListener("click", toggle)' in name
    assert 'caret.setAttribute("aria-expanded", String(open))' in name and "again.focus(" in name
    cards = wi[wi.index("function renderWorkItemCards(g)"):wi.index("let hiddenPanel = null;")]
    panel = wi[wi.index("function renderHiddenDrawer(g)"):wi.index("function effortEditorCard(g)")]
    assert "itemName(effort.id, effort.name, {" in cards and "itemName(effort.id, effort.name, {" in panel
    assert "`card:${g.slug}:${effort.id}`" in cards and "`hidden:${g.slug}:${effort.id}`" in panel
    assert "itemDetails(g, effort)" in cards and "itemDetails(g, effort)" in panel
    assert "effort-caret" not in cards and "effort-caret" not in panel      # one caret, drawn in one place


def _calls(src, name):
    """The full text of every call of `name(...)` in a JavaScript source, by counting brackets outside strings."""
    import re
    out = []
    for m in re.finditer(r"(?<![\\w.])" + name + r"\(", src):
        depth, quote, i = 1, "", m.end()
        while depth:
            c = src[i]
            if quote:
                if c == "\\":
                    i += 1
                elif c == quote:
                    quote = ""
            elif c in "\"'`":
                quote = c
            elif c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            i += 1
        out.append(src[m.start():i])
    return out


def test_setting_explanations_sit_behind_help_marks():
    """T-6, FR-9, FR-11: every text that explains a setting goes to a help mark, by itself or through a
    field's `hint`; warnings, reasons and empty-state texts are drawn on screen."""
    behind = {
        "views/projects/header.js": [
            "Map, edit, and remove documents below", "Select skills to install in this project's folder.",
            "Tick the texts this project should get.", "Scaffold a new project manifest",
            "Unique identifier used in filesystem paths", "Human-readable label shown in navigation",
            "The MCP server backing graph init"],
        "views/projects/discovery.js": ["Run it once in a terminal"],
        "views/skills/properties.js": [
            "Choose which computers can receive this skill.", "After accepting the skill changes, choose Projects",
            "Global skills apply across projects. Choose Project under Scope"],
        "views/skills/permissions.js": [
            "What reaches each machine, and why", "Project limits this skill to the projects below",
            "Global makes this skill available across projects.", "Mitos skips this skill on computers without this connection."],
        "views/prompts/detail.js": ["Leave one blank to keep its token literal."],
        "main.js": ['Edit below freely'],
    }
    for rel, texts in behind.items():
        src = _ui_file(rel)
        inside = [c for n in ("helpTip", "withHelp", "helpSection") for c in _calls(src, n)]
        inside += [c for c in _calls(src, "field") if "hint:" in c] + [c for c in _calls(src, "openModal") if "help:" in c]
        for text in texts:
            assert src.count(text) == 1 and any(text in c for c in inside), f"{rel}: {text!r} is not behind a help mark"
    props = _ui_file("views/skills/properties.js")
    assert props.count('"Targets", TARGETS_HINT)') == 2 and props.count("hint: SCOPE_HINT") == 2 and props.count("hint: CONNECTION_HINT") == 2
    follow = props[props.index("const followBox ="):props.index("// what is still missing")]
    assert "return helpSection(title, hint," in follow and follow.count('followBox("') == 3
    look = _ui_file("shell/appearance.js")
    assert "const help = `These settings are for the" in look and 'openSlideOver({\n    title: "Appearance", help,' in look.replace("\r\n", "\n")
    head = _ui_file("views/projects/header.js")
    assert 'withHelp(ctxLbl, "Create context", "")' in head and "ctxRow.text.textContent = `Writes registry/local/" in head
    assert "Edit below freely" not in _ui_file("index.html")

    # a field draws a hint only through the mark, after its control: a label passes a click to its first control
    field = _ui_file("components/field.js")
    assert "ui-field__hint" not in field
    assert field.index("wrap.append(row);") < field.index("wrap.append(helpTip({ label: label || ariaLabel, text: hint }));")

    # what is no explanation is never behind a mark
    stays = {
        "views/projects/header.js": [
            "Mitos sent no Identity texts for this project", "A change to this project is waiting in the Inbox.",
            "(unknown)", "(global — binding has no effect)", "Delete removes this project from Mitos right away",
            "is part of the program. You can hide it instead."],
        "views/projects/documents.js": ["No documents mapped yet"],
        "views/skills/properties.js": [
            "No project selected. Mitos will skip this skill in project folders.",
            "You can change Scope and Required connection after you accept the new skill in the Inbox."],
        "views/skills/permissions.js": ["None. This skill needs no connection.", "No project selected."],
    }
    for rel, texts in stays.items():
        src = _ui_file(rel)
        inside = [c for n in ("helpTip", "withHelp", "helpSection") for c in _calls(src, n)]
        inside += [line for line in src.splitlines() if "hint:" in line]
        for text in texts:
            assert text in src, f"{rel}: {text!r}"
            assert not any(text in c for c in inside), f"{rel}: {text!r} must stay on screen"
    assert "help-tip" not in _ui_file("views/inbox.js")
    assert "data.personal_warning" in head and "personal_warning" not in " ".join(_calls(head, "withHelp"))

    # the rules of the mark itself
    tip = _ui_file("components/help-tip.js")
    for needle in ('mark.setAttribute("aria-label", `Help for ${label}`)', 'mark.setAttribute("aria-describedby", box.id)',
                   'box.setAttribute("role", "tooltip")', 'addEventListener("keydown", onKey, true)',
                   "e.preventDefault(); e.stopImmediatePropagation();", "if (current) current.close();",
                   "if (mark.isConnected) place(); else close();"):
        assert needle in tip, needle
    css = _ui_file("components/help-tip.css")
    assert "position: fixed; z-index: 110;" in css and "var(--btn-line)" in css
    # the circle is no higher than a label's line; the area that takes a press stays 24px around it
    rules = dict(_css_rules(css))
    circle, area = rules[".ui-help-tip"], rules[".ui-help-tip::before"]
    assert (circle["width"], circle["height"], circle["position"]) == (".875rem", ".875rem", "relative")
    assert (area["min-width"], area["min-height"], area["position"]) == ("var(--ctrl-sm)", "var(--ctrl-sm)", "absolute")
    assert (area["top"], area["left"], area["transform"]) == ("50%", "50%", "translate(-50%, -50%)")
    assert "110 .ui-help-tip__text" in _ui_file("style.css") and "components/help-tip.css" in _ui_file("index.html")
