"""The repo's own AGENTS.md is a build artifact no machine's `deploy` regenerates.

`cmd_compile` rewrites it and CI proves it with `git diff --exit-code`, so this is the
early-warning copy: a test run alone (without a compile) still says so.
"""
from __future__ import annotations

import posixpath
import re
import subprocess
import sys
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
        "AGENTS.md is stale — run `./mitos compile` and commit it.")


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


def test_custom_target_doc_examples_compile():
    import json
    import tomllib

    import yaml
    from conftest import TEST_CA_PEM, _temp_registry
    from agentic import commands, loader

    pages = (REPO_ROOT / "docs/targets/custom-targets.md", REPO_ROOT / "docs/context-tree.md")
    samples = [yaml.safe_load(block) for page in pages
               for block in re.findall(r"```yaml\n(.*?)```", page.read_text(encoding="utf-8"), re.S)]
    targets = [target for target in samples if "target" in target or "project_roster" in target]
    assert len(targets) >= 2
    for spec in targets:
        _, root = _temp_registry()
        target = spec.setdefault("target", "doc-target")
        overlay = root / "registry/local/targets"
        overlay.mkdir(parents=True, exist_ok=True)
        (overlay / f"{target}.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
        machine = {"name": "doc-machine", "os": "windows", "targets": [target],
                   "paths": {"projects_root": "D:/Projects"}}
        ca_config = spec.get("ca_config")
        if ca_config:
            connection = next(sample for sample in samples if "servers" in sample)
            name, = connection["servers"]
            cert = root / connection["servers"][name]["ca_cert"]
            cert.parent.mkdir(parents=True, exist_ok=True)
            cert.write_text(TEST_CA_PEM, encoding="ascii")
            (root / "registry/local/connections/servers.yaml").write_text(
                yaml.safe_dump(connection), encoding="utf-8")
            machine["document_store"] = name
        (root / "machines/doc-machine.yaml").write_text(
            yaml.safe_dump(machine), encoding="utf-8")
        projects = root / "registry/local/projects"
        projects.mkdir(parents=True, exist_ok=True)
        (projects / "doc-project.yaml").write_text(
            "slug: doc-project\nname: Doc Project\nlocal_path: {doc-machine: doc-project}\n",
            encoding="utf-8")
        dist = root / "dist"
        assert commands.cmd_compile(loader.load(root), dist, only_target=target) == 0
        files = json.loads((dist / "doc-machine/manifest.json").read_text(encoding="utf-8"))["files"]
        if "project_roster" in spec:
            assert any(item["deploy_path"] == "D:/Projects/AGENTS.md" for item in files)
        if ca_config:
            key = ca_config["key"]
            output, = (item for item in files if item["owned_keys"] == [key])
            assert output["deploy_path"] == ca_config["default"] and output["kind"] == "toml_merge"
            value = tomllib.loads((dist / "doc-machine" / output["dist_rel"]).read_text(encoding="utf-8"))
            for part in key.split("."):
                value = value[part]
            assert value == cert.resolve().as_posix()
        for entry in spec.get("config_files", []):
            output = next(item for item in files if item["deploy_path"].endswith("/" + entry["filename"]))
            assert output["kind"] == "toml_merge"
            assert set(output["owned_keys"]) == {"root", "returns_root"}


def test_codex_doc_describes_project_agents_md():
    guide = (REPO_ROOT / "docs/targets/codex.md").read_text(encoding="utf-8")
    assert "## Project context (AGENTS.md)" in guide
    assert "writes a protected `AGENTS.md` in each project's `local_path`" in guide
    for path in ("README.md", "docs/README.md"):
        assert "targets/custom-targets.md" in (REPO_ROOT / path).read_text(encoding="utf-8")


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
    add("an All chip that shows everything", re.findall(
        r"\*\*All\*\*(?: chip)? shows the (?:full|whole) registry", text))
    # a deploy lists a deleted project's files no more
    add("a removed project's files listed until --prune", re.findall(
        r"(?i)(?:retired project|remove a project)[^.]*?orphans?\b", text))
    # Appearance has seven values since the button outline
    add("an Appearance of six values", re.findall(
        r"(?i)\bsix\s+(?:adjustable|appearance|style)\s+(?:values|settings)", text))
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
    # personal facts in a project folder are the owner's choice since a project lists its Identity files
    add("personal facts that never reach a project folder", re.findall(
        r"(?i)personal (?:facts|details|persona)[^.|]{0,80}\bnever\s+(?:reach|land)[^.|]{0,40}"
        r"\b(?:project|repo|checkout|here)\b|\bnever\s+receives\s+the\s+personal\s+persona", text))
    return found


def test_docs_describe_no_retired_behaviour():
    """T-10 / CON-6 / FR-15: no page of the README, CONTRIBUTING, the registry README, docs/ or the repo's
    AGENTS.md describes a retired behaviour: the assistant or repo context labels, a manifest's stage, a
    stage chip or field, a console that never commits, Apply and Cancel at the top of an editor, the
    inlined repo CLAUDE.md (`stub_import`), the Inbox-only claim, personal facts that can never reach a
    project's folder, an **All** chip that hides nothing, a deleted project's files listed until `--prune`, or an Appearance of six values. CHANGELOG.md is outside the search (it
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
        "It reads identity as coding, so your personal details never land in a repo you commit.",
        "The **All** chip shows the full registry.",
        "Deselect a skill or remove a project and its\ndeployed files become orphans.",
        "The six adjustable values are the border colour, the border strength and the four accents.",
    ])
    assert set(_retired_findings(stale)) == {
        "a context.assistant or context.repo reference", "stub_import", "the retired persona test",
        "an Inbox-only claim", "a stage chip or Stage field", "an assistant or repo context binding",
        "a stage line in a manifest example", "a console that never commits",
        "Apply and Cancel at the top of an editor",
        "personal facts that never reach a project folder", "an All chip that shows everything",
        "a removed project's files listed until --prune", "an Appearance of six values"}


_DIR = object()
_FENCE_RE = re.compile(r"^[ \t]*(?:>[ \t]*)?(`{3,}|~{3,})(.*)$")
_HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.*)$")
_MD_LINK_RE = re.compile(r"\[(?:[^\[\]]|\[[^\]]*\])*\]\(([^)\n]+)\)")
_HTML_REF_RE = re.compile(r"""\b(?:src|href)\s*=\s*["']([^"']+)["']""", re.I)
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_INLINE_CODE_RE = re.compile(r"``(?:[^`]|`(?!`))*``|`[^`]*`")


def _covered_pages() -> list[Path]:
    return [
        REPO_ROOT / "README.md",
        REPO_ROOT / "CONTRIBUTING.md",
        REPO_ROOT / "registry" / "README.md",
        *sorted((REPO_ROOT / "docs").rglob("*.md")),
    ]


def _non_fenced_lines(text: str):
    in_fence: tuple[str, int] | None = None
    for lineno, line in enumerate(text.splitlines(), 1):
        m = _FENCE_RE.match(line)
        if m:
            marker, rest = m.group(1), m.group(2)
            ch, length = marker[0], len(marker)
            if in_fence is None:
                in_fence = (ch, length)
                continue
            if ch == in_fence[0] and length >= in_fence[1] and not rest.strip():
                in_fence = None
                continue
        if in_fence is None:
            yield lineno, line


def _heading_slugs(text: str) -> set[str]:
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    for _lineno, line in _non_fenced_lines(text):
        m = _HEADING_RE.match(line)
        if not m:
            continue
        raw = re.sub(r"[ \t]+#+$", "", m.group(1)).strip()
        s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", raw)
        parts = re.split(r"(`[^`]*`)", s)
        s = "".join(
            p[1:-1] if len(p) >= 2 and p.startswith("`") and p.endswith("`")
            else re.sub(r"<[^>]+>", "", p)
            for p in parts
        )
        s = s.replace("*", "").lower()
        s = re.sub(r"[^\w -]", "", s)
        s = s.replace(" ", "-")
        n = counts.get(s, 0)
        slug = s if n == 0 else f"{s}-{n}"
        counts[s] = n + 1
        slugs.add(slug)
    return slugs


def _link_findings(page: Path, text: str, read) -> list[str]:
    findings: list[str] = []
    own_slugs: set[str] | None = None
    slug_cache: dict[Path, set[str]] = {}

    def slugs_for(target_path: Path, body: str) -> set[str]:
        if target_path not in slug_cache:
            slug_cache[target_path] = _heading_slugs(body)
        return slug_cache[target_path]

    for lineno, line in _non_fenced_lines(text):
        cleaned = _INLINE_CODE_RE.sub("CODE", line)
        targets: list[str] = []
        for m in _MD_LINK_RE.finditer(cleaned):
            raw = m.group(1).strip()
            if raw.startswith("<") and ">" in raw:
                targets.append(raw[1:raw.index(">")])
            elif raw:
                targets.append(raw.split()[0])
        for m in _HTML_REF_RE.finditer(cleaned):
            raw = m.group(1).strip()
            if raw:
                targets.append(raw)

        for target in targets:
            if _SCHEME_RE.match(target):
                continue
            path_part, has_anchor, anchor = target.partition("#")
            path_part = path_part.split("?", 1)[0]
            if not path_part:
                if has_anchor:
                    if own_slugs is None:
                        own_slugs = _heading_slugs(text)
                    if anchor not in own_slugs:
                        findings.append(
                            f"{page.as_posix()}:{lineno}: missing same-page anchor #{anchor}")
                continue

            norm = posixpath.normpath(posixpath.join(page.parent.as_posix(), path_part))
            target_path = Path(norm)
            loaded = read(target_path)
            if loaded is None:
                findings.append(f"{page.as_posix()}:{lineno}: missing target {target}")
            elif loaded is _DIR:
                if has_anchor:
                    readme_path = target_path / "README.md"
                    readme = read(readme_path)
                    if not isinstance(readme, str):
                        findings.append(
                            f"{page.as_posix()}:{lineno}: anchored directory link has no README.md: {target}")
                    elif anchor not in slugs_for(readme_path, readme):
                        findings.append(
                            f"{page.as_posix()}:{lineno}: missing anchor #{anchor} in {readme_path.as_posix()}")
            elif has_anchor:
                if anchor not in slugs_for(target_path, loaded):
                    findings.append(
                        f"{page.as_posix()}:{lineno}: missing anchor #{anchor} in {target_path.as_posix()}")
    return findings


def test_docs_links_and_anchors_resolve():
    """T-3 / FR-8: every relative link and heading anchor in the covered docs resolves."""
    repo_resolved = REPO_ROOT.resolve()

    def read_repo(path: Path):
        if path.is_absolute():
            return None
        full = (REPO_ROOT / path).resolve()
        if not full.is_relative_to(repo_resolved):
            return None
        if full.is_dir():
            return _DIR
        if full.is_file():
            try:
                return full.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                return ""
        return None

    offenders: list[str] = []
    for page in _covered_pages():
        rel = page.relative_to(REPO_ROOT)
        offenders.extend(_link_findings(rel, page.read_text(encoding="utf-8"), read_repo))
    assert not offenders, "broken doc links/anchors:\n" + "\n".join(offenders)

    # the rules bite: synthetic pages must catch every bad link shape and accept every valid one
    synth_files: dict[str, object] = {
        "index.md": "\n".join([
            "# Top",
            "## 💡 1. Authoring Skills",
            "## Repeat",
            "## Repeat",
            "Good emoji: [ok](#-1-authoring-skills)",
            "Good repeat: [ok](#repeat-1)",
            "Good dir: [dir](sub/)",
            "Good anchored dir: [dir-head](sub/#sub-heading)",
            "Bad file: [missing](nope.md)",
            "Bad same anchor: [bad](#no-such-heading)",
            "Bad cross anchor: [bad](other.md#no-such-heading)",
            'Bad HTML src: <img src="missing.png">',
            "Bad repeat-2: [bad](#repeat-2)",
        ]),
        "other.md": "# Other\n",
        "sub": _DIR,
        "sub/README.md": "# Sub\n## Sub Heading\n",
    }

    def read_synth(path: Path):
        return synth_files.get(path.as_posix())

    synth_findings = _link_findings(Path("index.md"), str(synth_files["index.md"]), read_synth)
    assert len(synth_findings) == 5, f"expected 5 findings, got {synth_findings}"
    joined = "\n".join(synth_findings)
    assert "nope.md" in joined
    assert "#no-such-heading" in joined
    assert "other.md" in joined
    assert "missing.png" in joined
    assert "#repeat-2" in joined
    assert "-1-authoring-skills" not in joined
    assert "#repeat-1" not in joined
    assert "sub/" not in joined
    assert "#sub-heading" not in joined


_HELP_FLAGS_CACHE: dict[str, set[str]] = {}
_H2_RE = re.compile(r"^[ \t]{0,3}##[ \t]+(.+?)[ \t]*$")
_INLINE_SPAN_RE = re.compile(r"``((?:[^`]|`(?!`))+)``|`([^`]+)`")
_FLAG_RE = re.compile(r"(?<![a-z0-9-])--[a-z0-9-]+(?![a-z0-9-])")
_SHIM_CMD_RE = re.compile(
    r"(?:^|(?<=[\s(/,;]))(?:\./|\.\\)mitos\s+([^\s;|&,)]+)(.*?)(?=(?:\s*(?:&&|\|\||;)|\s+(?:\./|\.\\)mitos\b|$))"
)
_SUB_ACTIONS = {
    "project": {"add"},
    "graph": {"strip-retired"},
    "sync": {"all", "pull", "push", "commit", "refresh", "init", "clone", "status"},
}


def _cli_verbs() -> dict[str, str]:
    compile_src = (REPO_ROOT / "build" / "compile.py").read_text(encoding="utf-8")
    compile_verbs = sorted(set(re.findall(r'sub\.add_parser\(\s*"([a-z-]+)"', compile_src)))
    verbs = {v: "compile.py" for v in compile_verbs}
    for v in _interactive_verbs("mitos"):
        verbs[v] = "mitos.py"
    return verbs


def _help_flags(verb: str) -> set[str]:
    if verb not in _HELP_FLAGS_CACHE:
        script = _cli_verbs()[verb]
        proc = subprocess.run(
            [sys.executable, f"build/{script}", verb, "--help"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
        )
        assert proc.returncode == 0, f"{script} {verb} --help failed: {proc.stderr}"
        _HELP_FLAGS_CACHE[verb] = set(_FLAG_RE.findall(proc.stdout))
    return _HELP_FLAGS_CACHE[verb]


def _is_verb_arg(verb: str, tok: str) -> bool:
    if tok.startswith(("-", "<", "[", "/", "~", ".", "…")):
        return True
    return tok in _SUB_ACTIONS.get(verb, ())


def _command_findings(rel: str, text: str, verbs: dict[str, str], flags_of) -> list[str]:
    findings: list[str] = []
    verbs_alt = "|".join(re.escape(v) for v in sorted(verbs))
    py_script_re = re.compile(r"\bpython3?\s+build[/\\](?:compile|mitos)\.py\b")
    venv_script_re = re.compile(
        r"\.venv[/\\](?:bin|Scripts)[/\\]python(?:\.exe)?\s+build[/\\](?:compile|mitos)\.py\b")
    bare_script_re = re.compile(rf"\b(?:compile|mitos)\.py\s+(?:{verbs_alt})\b")
    bare_mitos_re = re.compile(rf"(?<![./\\\w-])mitos\s+(?:{verbs_alt})\b")

    def check_item(lineno: int, s: str, in_running_mitos: bool) -> None:
        if not s:
            return
        if not in_running_mitos:
            if py_script_re.search(s):
                findings.append(f"{rel}:{lineno}: python script form: {s}")
            elif venv_script_re.search(s):
                findings.append(f"{rel}:{lineno}: venv script form: {s}")
            elif bare_script_re.search(s):
                findings.append(f"{rel}:{lineno}: bare script form: {s}")
            elif bare_mitos_re.search(s):
                findings.append(f"{rel}:{lineno}: bare mitos form: {s}")
            else:
                tokens = s.split()
                if len(tokens) >= 2 and tokens[0] in verbs and _is_verb_arg(tokens[0], tokens[1]):
                    findings.append(f"{rel}:{lineno}: unprefixed verb command: {s}")

        for m in _SHIM_CMD_RE.finditer(s):
            verb = m.group(1)
            rest = m.group(2)
            if verb.startswith("<") and verb.endswith(">"):
                continue
            if verb not in verbs:
                findings.append(f"{rel}:{lineno}: unknown CLI verb {verb!r} in: {s}")
                continue
            allowed = flags_of(verb)
            for flag in _FLAG_RE.findall(rest):
                if flag not in allowed:
                    findings.append(f"{rel}:{lineno}: unknown flag {flag} for {verb!r} in: {s}")

    in_fence: tuple[str, int] | None = None
    in_running_mitos = False
    has_running_mitos = False
    running_mitos_lines: list[str] = []
    chunk: list[tuple[int, str]] = []
    chunk_rm = False

    def flush_chunk() -> None:
        if not chunk:
            return
        start_line = chunk[0][0]
        joined_chunk = "\n".join(ln for _, ln in chunk)
        for m in _INLINE_SPAN_RE.finditer(joined_chunk):
            raw_span = m.group(1) if m.group(1) is not None else m.group(2)
            norm_span = " ".join(raw_span.split())
            lineno = start_line + joined_chunk.count("\n", 0, m.start())
            check_item(lineno, norm_span, chunk_rm)
        chunk.clear()

    for lineno, line in enumerate(text.splitlines(), 1):
        if in_fence is None:
            fm = _FENCE_RE.match(line)
            if fm:
                flush_chunk()
                marker = fm.group(1)
                in_fence = (marker[0], len(marker))
                if in_running_mitos:
                    running_mitos_lines.append(line)
                continue
            if rel == "README.md":
                hm = _H2_RE.match(line)
                if hm:
                    flush_chunk()
                    in_running_mitos = hm.group(1).strip() == "Running Mitos"
                    if in_running_mitos:
                        has_running_mitos = True
            if in_running_mitos:
                running_mitos_lines.append(line)
            if not chunk:
                chunk_rm = in_running_mitos
            chunk.append((lineno, line))
        else:
            if in_running_mitos:
                running_mitos_lines.append(line)
            fm = _FENCE_RE.match(line)
            if fm and fm.group(1)[0] == in_fence[0] and len(fm.group(1)) >= in_fence[1] and not fm.group(2).strip():
                in_fence = None
                continue
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                cleaned = re.sub(r"\s+#.*$", "", stripped).strip()
                check_item(lineno, cleaned, in_running_mitos)
            elif stripped.startswith("#"):
                # Still catch commented-out python/venv script commands like `# or: python build/compile.py ...`
                if not in_running_mitos and (py_script_re.search(stripped) or venv_script_re.search(stripped)):
                    findings.append(f"{rel}:{lineno}: script form in comment: {stripped}")
    flush_chunk()

    if rel == "README.md":
        if not has_running_mitos:
            findings.append("README.md: missing `## Running Mitos` section")
        else:
            rm_text = "\n".join(running_mitos_lines)
            for required in (
                "./mitos",
                r".\mitos",
                "build/.venv/bin/python build/compile.py",
                "build/.venv/bin/python build/mitos.py",
                r"build\.venv\Scripts\python.exe build\compile.py",
                r"build\.venv\Scripts\python.exe build\mitos.py",
                "PATH",
                "Set-Alias mitos",
            ):
                if required not in rm_text:
                    findings.append(f"README.md: `## Running Mitos` missing {required!r}")

    return findings


def test_docs_commands_use_the_shim_and_flags_the_cli_has():
    """T-2 / FR-5, FR-6, FR-7: covered docs write Mitos verbs via the shim, every flag exists in
    that verb's --help, and README's Running Mitos lists every way to run Mitos."""
    verbs = _cli_verbs()
    offenders: list[str] = []
    for page in _covered_pages():
        rel = page.relative_to(REPO_ROOT).as_posix()
        offenders.extend(_command_findings(rel, page.read_text(encoding="utf-8"), verbs, _help_flags))
    assert not offenders, f"doc command findings ({len(offenders)}):\n" + "\n".join(offenders)

    # the rules bite: synthetic pages must trip every rule and accept every clean form
    bad = "\n".join([
        "Run `python build/compile.py compile`.",
        "Run `python3 build/mitos.py init`.",
        r"Run `build\.venv\Scripts\python.exe build\mitos.py sync`.",
        "Run `mitos sync --machine m`.",
        "Run `adopt <path>`.",
        "Run `deploy --force`.",
        "```bash",
        "deploy --machine m",
        "```",
        "Wrapped `python build/compile.py",
        "graph --project acme`.",
        "Run `./mitos frobnicate`.",
        "Run `./mitos deploy --nope`.",
        "Run `./mitos compile --prune`.",
        "Run `./mitos deploy --dry`.",
    ])
    bad_findings = _command_findings("synth.md", bad, verbs, _help_flags)
    assert len(bad_findings) == 12, f"expected 12 findings, got {len(bad_findings)}:\n" + "\n".join(bad_findings)

    clean = "\n".join([
        "Run `./mitos deploy --machine m --dry-run`.",
        r"Run `.\mitos init`.",
        "```",
        "│  deploy --machine <name>",
        "```",
        "Open `review` to inspect candidates.",
    ])
    clean_findings = _command_findings("synth.md", clean, verbs, _help_flags)
    assert not clean_findings, f"clean synthetic page produced findings: {clean_findings}"
    assert _command_findings("README.md", "# Mitos\n", verbs, _help_flags)
    assert _command_findings("README.md", "## Running Mitos\n./mitos\n", verbs, _help_flags)
