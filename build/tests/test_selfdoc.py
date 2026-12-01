"""The repo's own AGENTS.md is a build artifact no machine's `deploy` regenerates.

`cmd_compile` rewrites it and CI proves it with `git diff --exit-code`, so this is the
early-warning copy: a test run alone (without a compile) still says so.
"""
from __future__ import annotations

import re
from pathlib import Path

from agentic import selfdoc

REPO_ROOT = Path(__file__).resolve().parents[2]
# Verbs build/mitos.py owns. The shims route everything else to build/compile.py, so this
# is the ONE list that has to stay in sync; a new interactive verb must be added to both.
_VERB_LINE = {
    "mitos": re.compile(r'^MITOS_INTERACTIVE_VERBS="([^"]*)"', re.M),
    "mitos.cmd": re.compile(r'^set "MITOS_INTERACTIVE_VERBS=([^"]*)"', re.M),
}


def test_repo_agents_md_matches_registry_source():
    assert selfdoc.is_current(), (
        "AGENTS.md is stale — run `python build/compile.py compile` and commit it.")


def test_rewrite_refuses_a_registry_that_isnt_this_repo():
    """The suite compiles throwaway registry copies; none of them may ever rewrite the
    real artifact from a temp fixture's mitos.md."""
    assert selfdoc.rewrite(Path(__file__).parent) is False


def _interactive_verbs(shim: str) -> list[str]:
    text = (REPO_ROOT / shim).read_text(encoding="utf-8")
    match = _VERB_LINE[shim].search(text)
    assert match, f"{shim}: MITOS_INTERACTIVE_VERBS line not found"
    return sorted(match.group(1).split())


def test_cli_shim_verbs_match_mitos_py():
    """A verb added to build/mitos.py but not the shims would silently route to
    build/compile.py, which answers `invalid choice` instead of running it."""
    source = (REPO_ROOT / "build" / "mitos.py").read_text(encoding="utf-8")
    registered = sorted(set(re.findall(r'sub\.add_parser\(\s*"([a-z-]+)"', source)))
    assert registered, "no subparsers found in build/mitos.py"
    for shim in _VERB_LINE:
        assert _interactive_verbs(shim) == registered, (
            f"{shim} routes {_interactive_verbs(shim)} to build/mitos.py, "
            f"but it registers {registered}")


def test_cli_shims_agree_with_each_other():
    assert _interactive_verbs("mitos") == _interactive_verbs("mitos.cmd")


def test_readme_project_manifest_example_compiles():
    """FR-15: a reader who follows only the README's Project manifest subsection writes a
    manifest that binds its context under `builder`, lists its folders by machine, holds no
    stage, and compiles. The test takes the subsection's YAML example, writes it and a context
    file at the bound path into a temp registry copy (with a profile for each machine it names),
    and loads it."""
    import yaml
    from conftest import _temp_registry
    from agentic import commands, loader

    text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    start = text.index("### Project manifest")
    section = text[start:text.index("\n## ", start)]
    block = re.search(r"```yaml\n(.*?)```", section, re.S)
    assert block, "the Project manifest subsection holds no YAML example"
    manifest = yaml.safe_load(block.group(1))
    assert set(manifest["context"]) == {"builder"}, manifest["context"]
    assert "stage" not in manifest
    assert manifest["local_path"], "the example lists no folder"
    for field in ("slug", "name", "aliases", "exclude_folders", "repo_branches", "repo_ssh_keys",
                  "repo_notes", "context_tree", "document_store", "local_path", "context"):
        assert f"`{field}`" in section, f"the subsection does not describe `{field}`"
    assert "audience" in section and "registry/local/context/projects/" in section

    _treg, tmp = _temp_registry()
    for machine in manifest["local_path"]:
        (tmp / "machines" / f"{machine}.yaml").write_text(
            f"name: {machine}\nos: windows\ntargets: [claude-code]\n"
            "paths:\n  projects_root: \"C:/Projects\"\n", encoding="utf-8")
    overlay = tmp / "registry" / loader.LOCAL_OVERLAY
    (overlay / "projects").mkdir(parents=True, exist_ok=True)
    (overlay / "projects" / f"{manifest['slug']}.yaml").write_text(block.group(1), encoding="utf-8")
    ctx_rel = manifest["context"]["builder"].split("registry/", 1)[-1]
    ctx_file = overlay / ctx_rel
    ctx_file.parent.mkdir(parents=True, exist_ok=True)
    ctx_file.write_text("---\naudience: [context-tree]\n---\n# Acme Web\n\nwhat it is\n", encoding="utf-8")

    reg2 = loader.load(tmp)
    proj = reg2.projects[manifest["slug"]]
    assert set(proj["context"]) == {"builder"} and "stage" not in proj
    assert set(proj["local_path"]) <= set(reg2.machines)
    assert commands.cmd_compile(reg2, tmp / "dist-readme") == 0


# The behaviours goal 1 of mitos-ui-enhnacements retired, each as a rule over a page's text. A rule reads
# one page and returns what it found (an empty list when the page is clean).
def _retired_findings(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}

    def add(rule: str, hits) -> None:
        hits = [h for h in hits if h]
        if hits:
            found.setdefault(rule, []).extend(hits)

    lines = text.splitlines()
    add("a context.assistant or context.repo reference", re.findall(r"context\.(?:assistant|repo)\b", text))
    add("stub_import", re.findall(r"stub_import", text))
    add("the retired persona test", re.findall(r"test_coding_harness_context_carries_no_assistant_persona", text))
    add("an Inbox-only claim", re.findall(
        r"Nothing it does reaches the registry until you accept it in the Inbox", text))
    add("a stage chip or Stage field", re.findall(r"(?i)\bstage chip\b|\bStage field\b|\bstage select\b", text))
    # an `assistant:` or `repo:` binding under a `context:` key (live or commented) in an example
    add("an assistant or repo context binding", [
        m.group(0).strip() for m in re.finditer(
            r"^[ \t]*#?[ \t]*context:[ \t]*\n(?:[ \t]*#?[ \t]+[\w./-]+:[^\n]*\n)*?[ \t]*#?[ \t]+(?:assistant|repo):[^\n]*",
            text, re.M)])
    # a `stage:` line inside a fenced example that is a project manifest (it holds a `slug:` line)
    for block in re.findall(r"```[a-z]*\n(.*?)```", text, re.S):
        if re.search(r"^\s*slug:", block, re.M):
            add("a stage line in a manifest example", re.findall(r"^\s*stage:[^\n]*", block, re.M))
    # "never commits" said of the console or `review`
    add("a console that never commits", [
        ln.strip() for ln in lines
        if re.search(r"never commits?\b", ln) and re.search(r"\b(?:console|review)\b", ln, re.I)])
    for m in re.finditer(r"never commits?\b", text):                 # a sentence broken across lines
        window = text[max(0, m.start() - 160):m.start()]
        if re.search(r"\b(?:console|review)\b[^.]*$", window, re.I | re.S) and "never commit" in text:
            add("a console that never commits", [window.strip().splitlines()[-1] + " … " + m.group(0)])
    add("Apply and Cancel at the top of an editor", re.findall(
        r"(?i)Apply and Cancel[^.\n]{0,80}\bat the top\b|\bat the top of (?:an|the) editor\b", text))
    return found


def test_docs_describe_no_retired_behaviour():
    """T-10 / CON-6 / FR-15: no page of the README, CONTRIBUTING, the registry README, docs/ or the repo's
    AGENTS.md describes a retired behaviour: the assistant or repo context labels, a manifest's stage, a
    stage chip or field, a console that never commits, Apply and Cancel at the top of an editor, the
    inlined repo CLAUDE.md (`stub_import`) or the Inbox-only claim. CHANGELOG.md is outside the search (it
    records what was retired), and the `--stage` colour tokens are not a stage chip."""
    pages = [REPO_ROOT / "README.md", REPO_ROOT / "CONTRIBUTING.md", REPO_ROOT / "registry" / "README.md",
             REPO_ROOT / "AGENTS.md", *sorted((REPO_ROOT / "docs").rglob("*.md"))]
    offenders = {}
    for page in pages:
        found = _retired_findings(page.read_text(encoding="utf-8"))
        if found:
            offenders[page.relative_to(REPO_ROOT).as_posix()] = found
    assert not offenders, f"pages describe a retired behaviour: {offenders}"

    # the rules bite: a page that still said each of these is reported for each rule
    stale = "\n".join([
        "The compiler reads `context.assistant` and `context.repo`.",
        "```yaml", "slug: acme", "stage: build", "context:", "  assistant: registry/context/projects/acme.md",
        "```", "The project header shows a stage chip and Edit properties a Stage field.",
        "`stub_import` inlines it; see test_coding_harness_context_carries_no_assistant_persona.",
        "Nothing it does reaches the registry until you accept it in the Inbox.",
        "The console edits the working tree and never commits.",
        "Apply and Cancel sit at the top of the editor.",
    ])
    assert set(_retired_findings(stale)) == {
        "a context.assistant or context.repo reference", "stub_import", "the retired persona test",
        "an Inbox-only claim", "a stage chip or Stage field", "an assistant or repo context binding",
        "a stage line in a manifest example", "a console that never commits",
        "Apply and Cancel at the top of an editor"}
