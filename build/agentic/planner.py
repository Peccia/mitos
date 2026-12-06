"""Turn the registry + a machine profile into a concrete list of Output files.

An Output is one file the compiler will materialize: rendered content, where it deploys
(POSIX path, possibly ~-rooted), its drift policy, and the registry sources that fed it
(so `adopt` can route edits back). yaml_merge outputs carry the owned-keys block to
splice into a tool's own config file at deploy time.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace

import yaml

from . import codex, render
from .io import safe_rel
from .loader import (Registry, RegistryError, is_manual_skill_target, resolve_local_path,
                     _repo_basename, document_stores, selected_agents)

# The folder a context-tree mount deploys into: <mount>/Projects/ holds the project
# roster (AGENTS.md), one folder per project and the repo clones beside each node.
TREE_DIR = "Projects"

def hosts_context_tree(machine) -> bool:
    """Does this machine deploy the context-tree target?"""
    return "context-tree" in machine.get("targets", [])


def hosts_root_tree(machine) -> bool:
    """Does this machine deploy the context tree at its own `context_root`?"""
    return hosts_context_tree(machine) and bool((machine.get("paths") or {}).get("context_root"))


@dataclass
class Output:
    target: str
    kind: str                       # text, rendered artifacts, or a tool-owned config merge
    deploy_path: str                # POSIX; may begin with ~
    dist_rel: str                   # path under dist/<machine>/
    content: str                    # rendered text (yaml_merge: owned block; env: TEMPLATE only)
    drift_policy: str               # "protect" | "harvest"
    sources: list[str] = field(default_factory=list)
    owned_keys: list[str] = field(default_factory=list)   # merge kinds: owned key paths
    target_file: str = ""           # yaml_merge/json_merge: live file to splice into
    env_local: str = ""             # env: repo-relative overlay path, merged at deploy time
    owned_prefixes: list[str] = field(default_factory=list)
                                    # json_merge: within an owned LIST, own only entries
                                    # starting with one of these prefixes (others are
                                    # user-owned, preserved)
    lane: str = "content"           # "content" (registry prose) | "connections" (MCP
                                    # wiring + env) — deploy/diff filter on --lane
    zip_member: str = ""            # zip: archive member path (e.g. "<name>/SKILL.md");
                                    # content holds the member TEXT, bytes are derived
    zip_members: dict[str, str] = field(default_factory=dict)  # zip: when set, a
                                    # multi-member archive (member path -> text) — a
                                    # skill bundling examples/scripts alongside SKILL.md.
                                    # Takes precedence over zip_member/content in _payload.
    executable: bool = False        # text outputs deployed under a skill's scripts/:
                                    # deploy sets the executable bit on POSIX machines
    shared_targets: tuple[str, ...] = ()  # other targets consuming the same physical skill file
    section_bodies: list = field(default_factory=list)  # multi-source text outputs:
                                    # (source, body) breakdown recorded in the lockfile
                                    # so adopt can route edits back without in-file markers

    def includes_target(self, target: str | None) -> bool:
        return target is None or target == self.target or target in self.shared_targets


def _visible_projects(reg: Registry) -> Registry:
    """A shallow copy of `reg` with `hidden: true` projects dropped from BOTH `.projects` and
    `.graphs` — the single choke point `plan_machine` and `plan_clones` route every
    project-planning loop through, so a hidden project contributes NO planned output on any
    machine: no tree node, no roster entry, no clone, no per-project AGENTS.md/CLAUDE.md.
    Both collections are filtered: the lanes iterate `reg.projects` and look each graph up
    in `reg.graphs`, so dropping only one would leave the project half-hidden to any caller
    that reads the other. `loader.load()` itself never filters, so the
    manifest and graph still load and query fine outside planning (`mitos graph`, the
    console) — this copy exists only for the duration of one plan call. A no-op copy when
    nothing is hidden, so the common case costs nothing."""
    if not any(p.get("hidden") for p in reg.projects.values()):
        return reg
    hidden = {s for s, p in reg.projects.items() if p.get("hidden")}
    return replace(reg,
                   projects={s: p for s, p in reg.projects.items() if s not in hidden},
                   graphs={s: g for s, g in reg.graphs.items() if s not in hidden})


def plan_machine(reg: Registry, machine_name: str, secrets: dict | None = None) -> list[Output]:
    if machine_name in getattr(reg, "skipped_machines", {}):
        bad_targets = reg.skipped_machines[machine_name]
        t = bad_targets[0] if bad_targets else "unknown"
        raise RegistryError(f"machine {machine_name}: target '{t}' is not defined — machine skipped")
    reg = _visible_projects(reg)
    machine = reg.machines.get(machine_name)
    if machine is None:
        raise KeyError(f"unknown machine: {machine_name}")
    paths = machine.get("paths", {})
    # the MCP servers this machine wires, resolved once and shared by every harness planner
    servers, _gaps = wired_servers(reg, machine_name, secrets)
    outputs: list[Output] = []
    for target in machine.get("targets", []):
        spec = reg.targets[target]
        if target == "context-tree":
            outputs += _plan_context_tree(reg, machine_name, spec, paths)
        elif target == "claude-code":
            outputs += _plan_claude_code(reg, machine_name, spec, paths, servers)
        elif target == "antigravity":
            outputs += _plan_antigravity(reg, machine_name, spec, paths, servers)
        elif target == "claude-app":
            outputs += _plan_claude_app(reg, machine_name, spec, paths, servers)
        elif target == "codex":
            outputs += _plan_codex(reg, machine_name, spec, paths, servers)
        else:
            outputs += _plan_generic(reg, machine_name, spec, paths, servers)
    outputs += _plan_agents_project_skills(reg, machine_name, paths)
    outputs += _plan_env(reg, machine_name, paths)
    outputs += _plan_context_tree_mounts(reg, machine_name)

    # Validate output path collisions (prevent two targets/rules from deploying to the
    # same file). YAML and JSON merges are exempt from the single-owner
    # rule — several merge blocks legitimately splice into the same tool-owned file
    # (e.g. antigravity's config.json carries both a json output and a json_merge) — but their
    # owned_keys must not overlap (exactly, or as a dotted prefix of one another), or two
    # blocks would fight over the same leaf.
    def _dotted_overlap(a: str, b: str) -> bool:
        return a == b or a.startswith(b + ".") or b.startswith(a + ".")

    seen: dict[str, Output] = {}
    seen_merge_keys: dict[str, list[tuple[str, str]]] = {}  # path -> [(owner, dotted_key)]
    seen_toml_paths: set[str] = set()
    is_win = machine.get("os") == "windows"
    _MERGE_KINDS = ("yaml_merge", "json_merge", "toml_merge")
    for o in outputs:
        p = o.deploy_path.lower() if is_win else o.deploy_path
        if ((o.kind == "toml_merge" or p in seen_toml_paths)
                and (p in seen or p in seen_merge_keys)):
            raise RegistryError(f"machine {machine_name}: Codex config path collision on '{o.deploy_path}'")
        if o.kind in _MERGE_KINDS:
            if o.kind == "toml_merge":
                seen_toml_paths.add(p)
            owner = f"{o.target}:{o.kind}"
            prior = seen_merge_keys.setdefault(p, [])
            for other_owner, other_key in prior:
                for key in o.owned_keys:
                    if _dotted_overlap(key, other_key):
                        raise RegistryError(
                            f"machine {machine_name}: owned-key collision on '{o.deploy_path}' — "
                            f"'{other_key}' is claimed by both {other_owner} and {owner}.")
            prior.extend((owner, k) for k in o.owned_keys)
            continue
        if p in seen:
            other = seen[p]
            raise RegistryError(
                f"machine {machine_name}: output path collision on '{o.deploy_path}'. "
                f"Target '{o.target}' ({o.kind}) and target '{other.target}' ({other.kind}) "
                f"both plan to write to the same path. Check your machine profile and target configurations.")
        seen[p] = o

    # Validate the markdown-structure contract on every tree-node file (the header
    # taxonomy skills/SOUL reference by name). Runs pre-expansion — placeholders live in
    # bodies, never in headings — so it sees the true heading grammar.
    md_problems: list[str] = []
    for o in outputs:
        for prob in lint_node_markdown(o):
            md_problems.append(f"  {o.deploy_path}: {prob}")
    if md_problems:
        raise RegistryError(
            f"machine {machine_name}: markdown-structure contract violated "
            f"({len(md_problems)} problem(s)):\n" + "\n".join(md_problems))

    return [_expand_output(reg, o, paths, machine) for o in outputs]


# The reserved H2 sections, in the canonical order every tree-node file follows. SOUL and
# skills reference these names, so an author/generator may not rename, re-level, or reorder
# them. File-specific sections (e.g. a project's `## Invariants`, the connection section, a
# generated roster) are unconstrained and may appear between them.
RESERVED_SECTIONS = ["Navigation", "Workflows", "Tools", "Skills"]


def lint_node_markdown(o: "Output") -> list[str]:
    """Structure-contract problems for a tree-node file (`AGENTS.md` / `AGENTS_DETAILS.md`),
    or [] when it conforms (and for every non-node output, which is skipped). Enforces: one
    H1 (node identity); no heading-level skips; and the reserved sections — when present —
    at H2 and in canonical order. Effort/prose collisions are prevented structurally (the
    document map renders efforts at H3, one level under the connection section)."""
    if o.kind != "text":
        return []
    base = o.deploy_path.replace("\\", "/").rsplit("/", 1)[-1]
    if base not in ("AGENTS.md", "AGENTS_DETAILS.md"):
        return []

    headings: list[tuple[int, str]] = []
    in_fence = False
    for line in o.content.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^(#{1,6}) +(\S.*?)\s*$", line)
        if m:
            headings.append((len(m.group(1)), m.group(2).strip()))

    problems: list[str] = []
    h1s = [t for lvl, t in headings if lvl == 1]
    if len(h1s) != 1:
        problems.append(f"expected exactly one H1 (node identity), found {len(h1s)}: {h1s}")
    prev = 0
    for lvl, t in headings:
        if prev and lvl > prev + 1:
            problems.append(f"heading level skips H{prev}→H{lvl} at '{t}'")
        prev = lvl
    seen_idx = -1
    for lvl, t in headings:
        if t in RESERVED_SECTIONS:
            if lvl != 2:
                problems.append(f"reserved section '{t}' must be H2, found H{lvl}")
            idx = RESERVED_SECTIONS.index(t)
            if idx < seen_idx:
                problems.append(
                    f"reserved section '{t}' is out of order — canonical order is "
                    f"{RESERVED_SECTIONS}")
            seen_idx = max(seen_idx, idx)
    return problems


def _expand_output(reg: Registry, o: Output, machine_paths: dict | None = None,
                   machine: dict | None = None) -> Output:
    """Personalization pass (the dynamic-context-enhancements design): substitute the
    fixed `{{user_*}}` placeholders — plus the machine-scoped `{{project_root}}` —
    in every markdown/text output and skill-zip member.
    Tool-owned merge configs and env templates are excluded —
    they are machine wiring, not prose the model reads, and the .local/ env overlay
    must never flow through this pass (see io/secrets invariant).

    `machine` is threaded through for `{{connection}}`, which resolves from the profile's
    `document_store:` rather than its `paths:`."""
    def _x(text: str) -> str:
        return render.expand_placeholders(reg, text, machine_paths, machine)
    if o.kind == "text":
        return replace(
            o, content=_x(o.content),
            section_bodies=[(s, _x(b)) for s, b in o.section_bodies])
    if o.kind == "zip":
        if o.zip_members:
            return replace(o, zip_members={k: _x(v) for k, v in o.zip_members.items()})
        return replace(o, content=_x(o.content))
    return o


# ── claude-app (claude.ai account surface — web + Desktop) ───────────────────────
def _plan_claude_app(reg, machine_name, spec, paths, servers=None) -> list[Output]:
    """The Claude consumer app — one account surface shared by claude.ai web and the
    Desktop app. Skills and connectors set on the account appear in both. This target
    emits two independent, opt-in-by-path-key kinds:

      • SKILLS (content lane): claude.ai exposes no filesystem the compiler can reach,
        so deploy STAGES ready-to-upload skill zips (<name>/SKILL.md inside) at
        `claude_skills_staging`. Upload is MANUAL (Customize > Skills); a `pending` zip
        after a registry edit is the re-upload reminder. Synced to web + Desktop.

      • MCP (connections lane): the account Connectors UI accepts remote servers by
        URL but only over https, so a LAN/HTTP server can't be added there. As a
        Desktop-only workaround we splice an `npx mcp-remote` stdio bridge into
        `claude_desktop_config.json` (when `claude_desktop_config` is set), one entry per
        server the machine wires, owning just `mcpServers.<entry>` for each — Desktop's own
        preferences and any server the user added by hand survive.

    Each half is independent: a web-only machine sets `claude_skills_staging` only; a
    Desktop machine sets both keys.
    """
    outputs: list[Output] = []
    # — skills —
    sk = spec.get("skills") or {}
    staging = paths.get(sk.get("deploy_to_key", "claude_skills_staging"))
    if sk and staging:
        for skill in _selected_skills(reg, sk, reg.machines[machine_name]):
            resources = render.compose_skill_resources(reg, skill)
            body = skill.body
            content = render.render_skill(skill, "claude-app", body=body)
            deploy_path = f"{staging.rstrip('/')}/{skill.name}.zip"
            # zip_members stays empty for the common case (no resources) so _payload
            # falls back to the plain zip_member+content path — content alone remains
            # the single source of truth there, exactly as before this feature.
            zip_members = {}
            if resources:
                zip_members = {f"{skill.name}/SKILL.md": content}
                zip_members.update({f"{skill.name}/{relpath}": res.text
                                    for relpath, res in resources.items()})
            outputs.append(Output(
                target="claude-app", kind="zip", deploy_path=deploy_path,
                dist_rel=f"claude-app/{safe_rel(deploy_path)}",
                content=content,
                drift_policy=sk.get("drift_policy", "protect"),
                sources=[skill.rel] + [res.rel for res in resources.values()],
                zip_member=f"{skill.name}/SKILL.md", zip_members=zip_members,
            ))
    # — Desktop MCP config (LAN/HTTP workaround) —
    mc = spec.get("mcp_config") or {}
    dest = paths.get(mc.get("deploy_to_key", "claude_desktop_config"))
    if servers and mc and dest:
        outputs.append(Output(
            target="claude-app", kind="json_merge", deploy_path=dest,
            dist_rel=f"claude-app/{safe_rel(dest)}",
            content=_json(render.claude_desktop_mcp_config(
                servers, os_name=reg.machines[machine_name].get("os", ""))),
            owned_keys=_entry_keys(servers), target_file=dest,
            drift_policy=mc.get("drift_policy", "protect"), lane="connections",
            sources=["connections/servers.yaml"],
        ))
    return outputs


# ── env overlays ─────────────────────────────────────────────────────────────
def _plan_env(reg: Registry, machine_name: str, paths: dict) -> list[Output]:
    """One output per MCP server with an env template and a `<server>_env` path key on
    this machine. The Output carries the TEMPLATE only — deploy merges the `.local/`
    overlay just-in-time, so secrets never flow through dist/ or compile.
    """
    outputs: list[Output] = []
    for name, server in (reg.servers.get("servers") or {}).items():
        tmpl_rel = server.get("env_template")
        dest = paths.get(f"{name}_env")
        if not tmpl_rel or not dest or machine_name not in (server.get("hosted_on") or []):
            continue
        tmpl_path = reg.root / tmpl_rel
        if not tmpl_path.is_file():
            raise RegistryError(f"servers.{name}: env_template not found: {tmpl_rel}")
        outputs.append(Output(
            target="env", kind="env", deploy_path=dest,
            dist_rel=f"env/{safe_rel(dest)}",
            content=tmpl_path.read_text(encoding="utf-8"),
            drift_policy="protect", lane="connections", sources=[tmpl_rel],
            env_local=server.get("env_local", ""),
        ))
    return outputs


# ── repo auto-clone (the deployed project-tree design) ───────────────────────────
@dataclass
class CloneSpec:
    slug: str
    repo: str          # git URL from the manifest
    dest: str          # POSIX checkout dir — under <context_root>/Projects/<name>
    branch: str = ""   # branch to check out / fast-forward (repo_branches:); "" = default
    ssh_key: str = ""  # private key to auth with (repo_ssh_keys:); "" = ambient default identity


def _project_repos(proj: dict) -> list[str]:
    """Normalized list of git URLs from a project manifest's `repo:` field.
    Accepts either a single string or a list of strings; always returns a list."""
    raw = proj.get("repo")
    if not raw:
        return []
    if isinstance(raw, str):
        url = raw.strip()
        return [url] if url else []
    return [u.strip() for u in raw if isinstance(u, str) and u.strip()]


def _project_repo_entries(proj: dict) -> list[tuple[str, str, str]]:
    """(url, checkout basename, description) for each of a project's repos — the
    description comes from `repo_notes:`, keyed by basename (loader-validated to match),
    empty string when the repo has no note. Feeds `graph.project_full_markdown`'s
    generated `## Workspace Layout` section — the one place repo descriptions render."""
    notes = proj.get("repo_notes") or {}
    return [(url, _repo_basename(url), str(notes.get(_repo_basename(url), "")).strip())
            for url in _project_repos(proj)]


def _repo_branch(proj: dict, basename: str) -> str:
    """The branch to check out for a repo, keyed by checkout basename (`repo_branches:`).
    Empty string means the repo's default branch."""
    return str((proj.get("repo_branches") or {}).get(basename, "")).strip()


def _repo_ssh_key(proj: dict, basename: str) -> str:
    """The private key to authenticate with for a repo, keyed by checkout basename
    (`repo_ssh_keys:`). Empty string means the ambient default git/ssh identity."""
    return str((proj.get("repo_ssh_keys") or {}).get(basename, "")).strip()


def _reg_root_norm(reg: Registry) -> str:
    """Normalised, slash-terminated registry root for guard comparisons."""
    return str(reg.root).replace("\\", "/").rstrip("/")


def plan_clones(reg: Registry, machine_name: str) -> list[CloneSpec]:
    """Repos to clone (and keep current) on machines that host a project tree, absent-only
    for the clone / fast-forward-only for the pull — never destructive.

    One lane: a context-tree machine with a `context_root` clones into
    <context_root>/Projects/<name>/<basename> — a SIBLING of the tree's project node
    (_emit_tree uses the project NAME for that folder), so the harness resolves a checkout
    structurally from the node's own directory. Workstation checkouts (`local_path`) are
    developer-managed and never cloned or pulled.

    The deploy executor clones each only when its checkout is ABSENT, and fast-forwards an
    existing checkout (never resetting or deleting one — design rule #8). Machines that host
    no project tree get nothing.
    """
    reg = _visible_projects(reg)
    machine = reg.machines.get(machine_name) or {}
    paths = machine.get("paths") or {}
    suppressed = _suppressed_examples(reg)

    def _repo_specs(slug: str, proj: dict, parent: str) -> list[CloneSpec]:
        specs: list[CloneSpec] = []
        for repo in _project_repos(proj):
            bn = _repo_basename(repo)
            specs.append(CloneSpec(slug=slug, repo=repo, dest=f"{parent}/{bn}",
                                   branch=_repo_branch(proj, bn),
                                   ssh_key=_repo_ssh_key(proj, bn)))
        return specs

    out: list[CloneSpec] = []

    # context_root lane (context tree — clones beside the project node, which _emit_tree
    # names with the project NAME). Suppressed examples step aside, exactly as the tree
    # itself does when real overlay projects exist.
    if hosts_context_tree(machine) and "context_root" in paths:
        aroot = paths.get("context_root")
        if aroot:
            aroot = str(aroot).rstrip("/")
            for slug, proj in sorted(reg.projects.items()):
                if slug in suppressed:
                    continue
                name = proj.get("name", slug)
                out += _repo_specs(slug, proj, f"{aroot}/{TREE_DIR}/{name}")

    return out


# ── helpers ──────────────────────────────────────────────────────────────────
def _suppressed_examples(reg: Registry) -> set[str]:
    """Slugs of `example: true` sample projects to hide once the user supplies their own.

    Mirrors the machine guard in cmd_compile: shipped examples step aside as soon as real
    (overlay) content exists, so they never pollute a configured fleet. A fresh clone with no
    overlay projects renders them for the quick-start. Driven off `_is_local` (any overlay
    project present), not off graphs — so an overlay project without a graph still suppresses.
    """
    if not any(p.get("_is_local") for p in reg.projects.values()):
        return set()
    return {slug for slug, p in reg.projects.items() if p.get("example")}


def _sections(reg: Registry, source_rels: list[str], target: str,
              role: str | None = None) -> list[tuple[str, str]]:
    """Resolve registry-relative partial paths to (source, body) sections, honoring
    each partial's audience for this target and the harness `role` it is written for."""
    out: list[tuple[str, str]] = []
    for rel in source_rels:
        p = reg.partial(rel)
        if p.visible_to(target, role):
            out.append((rel, p.body))
    return out


def _strip_reg(path: str) -> str:
    return path.split("registry/", 1)[-1]


def _multi(sections: list[tuple[str, str]]) -> list:
    """Per-section breakdown to record in the lockfile, only when a document is fed by
    more than one partial (single-source files route trivially in adopt)."""
    return list(sections) if len(sections) > 1 else []


def _mixed_doc_output(target: str, deploy_path: str, regions: list[tuple[str, str]],
                      prose_src: str, drift_policy: str) -> "Output":
    """One AGENTS.md interleaving user prose with machine-generated regions.

    `regions` is the ordered (source, body) list — prose regions carry the partial's rel,
    generated ones a `render.GENERATED_*` label — so adopt routes only the prose back to
    its partial and drift detection protects only the prose, while every generated region
    regenerates on each deploy. No marker is written into the file (invariant #5); the
    split lives in the lockfile. The file is `protect` (its prose is the user's), but its
    generated regions are never captured as drift (see commands.classify_output).

    A partial may appear in MORE THAN ONE region — a project node's prose is split around
    the generated `## Navigation` repo roster, which has to sit near the top to satisfy the
    reserved-section order. `render.split_live_sections` returns ordered pairs (not a
    source-keyed map) precisely so those regions survive the round trip; `route_into_registry`
    rejoins them before writing back."""
    regions = [(src, body.rstrip("\n")) for src, body in regions if body.strip()]
    return Output(
        target=target, kind="text", deploy_path=deploy_path,
        dist_rel=f"{target}/{safe_rel(deploy_path)}",
        content=render.plain_document(regions), drift_policy=drift_policy,
        sources=[prose_src], section_bodies=regions)


def _split_prose_for_nav(prose: str) -> tuple[str, str, bool]:
    """Split a project's prose at the insertion point for its generated repo roster:
    `(head, tail, prose_opened_navigation)`.

    - Prose HAS a `## Navigation` section -> head ends with that section's authored
      routing text, tail is everything from the next `##` on. The roster attaches beneath
      the author's own prose (heading suppressed), mirroring how a curated connection
      section receives the document map.
    - Prose has NO `## Navigation` -> head is everything before the first `##` (the H1 and
      its description), tail is the rest, and the roster emits its own `## Navigation`
      heading there — first among the reserved sections, as the taxonomy requires.
    - Prose has no `##` at all -> the whole body is head and the roster follows it.
    """
    lines = prose.split("\n")
    nav_at = next((i for i, ln in enumerate(lines)
                   if re.match(r"^##\s+Navigation\s*$", ln)), None)
    if nav_at is not None:
        end = next((i for i in range(nav_at + 1, len(lines))
                    if lines[i].startswith("## ")), len(lines))
        return "\n".join(lines[:end]), "\n".join(lines[end:]), True
    first_h2 = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), len(lines))
    return "\n".join(lines[:first_h2]), "\n".join(lines[first_h2:]), False


def _project_node_regions(proj: dict, prose_src: str | None, prose: str,
                          gen_body: str) -> list[tuple[str, str]]:
    """The ordered region list for a project node: prose head, the generated `## Navigation`
    repo roster, prose tail, then the generated document block. Any empty region is dropped
    by `_mixed_doc_output`, so a project with no repos (or no prose) degrades to exactly the
    shape it had before the roster existed."""
    repos = [(dirname, description)
             for _url, dirname, description in _project_repo_entries(proj)]
    if not prose_src:
        # wholly generated node: the roster still leads, above the document block
        nav = render.navigation_block(repos)
        return [(render.GENERATED_NAV, nav), (render.GENERATED_SECTION, gen_body)]
    head, tail, prose_opened_nav = _split_prose_for_nav(prose)
    nav = render.navigation_block(repos, emit_heading=not prose_opened_nav)
    return [(prose_src, head), (render.GENERATED_NAV, nav), (prose_src, tail),
            (render.GENERATED_SECTION, gen_body)]


def _doc_store_heading(reg: Registry, proj: dict) -> str | None:
    """The connection-section title for a project's generated document block: the bound
    store's STABLE label `<Name> (`key`)` (render.connection_label) — the same heading the
    operating root's connection block uses, so SOUL/skills reference one name. None (→
    "<name> — Documents" fallback) when the project has no store, an unknown one, or more
    than one (a multi-store project's per-store headings come from `_project_doc_block`
    instead — this single label only makes sense for exactly one store)."""
    stores = document_stores(proj.get("document_store"))
    if len(stores) != 1:
        return None
    label = render.connection_label(reg.servers.get("servers") or {}, stores[0])
    return label[0] if label else None


def _connection_emit(proj: dict, prose_text: str) -> bool:
    """Whether the generated document block emits its own `## <Name> (`key`)` heading. True
    unless the project's prose already opened that connection section — detected by the
    `` (`<store>`) `` marker an author writes when curating store-folder paths — in which
    case the document map attaches beneath the curated section instead of duplicating it.
    Always True for a multi-store project — curated-prose attach is a single-store nicety;
    `_project_doc_block` always emits its own heading per store."""
    stores = document_stores(proj.get("document_store"))
    if len(stores) != 1 or stores[0] == "none":
        return True
    return f"(`{stores[0]}`)" not in (prose_text or "")


def _project_doc_block(reg: Registry, proj: dict, pg, render_fn, **kwargs) -> str:
    """Render a project's document connection block via one of graph.py's per-project
    renderers (project_index_markdown / project_details_markdown / project_full_markdown),
    looping once per store for a multi-store project — each store gets its own
    `## <Name> (`key`)` section (the render primitive already produces one section per
    call; multi-store just calls it once per store, filtered to that store's documents,
    and concatenates the blocks). A project with 0 or 1 store renders exactly as before:
    one call, the full unfiltered document set, the caller's own `heading`/`emit_heading`
    (curated-prose attach only applies to the single-store case).

    Legacy documents with no store tag are never dropped: when multiple real stores exist,
    any keyless leftover (predating the second store) renders as its own trailing section
    with heading=None (graph.py's "<project name> — Documents" fallback).

    Header taxonomy (invariant #12 — exactly one H1 per file): the caller's `level` is
    honored ONLY for the first store's section; every later section is forced to at least
    level 2. When the caller's level is 1 (this block IS the file's own identity, e.g.
    project_details_markdown's standalone AGENTS_DETAILS.md), the first store's heading
    stays the file's H1 and later stores nest as sibling H2 sections — never two H1s in
    one file. When the caller's level is already 2 (nested under an existing prose H1),
    every store's section renders at that same level, as normal sibling sections."""
    stores = document_stores(proj.get("document_store"))
    if len(stores) <= 1:
        return render_fn(pg, heading=_doc_store_heading(reg, proj), **kwargs)
    from dataclasses import replace as _dc_replace
    servers = reg.servers.get("servers") or {}
    base_level = kwargs.pop("level", 2)
    if "emit_heading" in kwargs:
        kwargs["emit_heading"] = True
    blocks: list[str] = []
    seen: set[str] = set()
    for i, s in enumerate(stores):
        docs = [d for d in pg.documents if d.store == s]
        seen.update(d.drive_id for d in docs)
        label = render.connection_label(servers, s)
        level = base_level if i == 0 else max(base_level, 2)
        blocks.append(render_fn(_dc_replace(pg, documents=docs),
                                heading=(label[0] if label else s),
                                level=level, **kwargs))
    leftover = [d for d in pg.documents if d.drive_id not in seen]
    if leftover:
        level = max(base_level, 2) if stores else base_level
        blocks.append(render_fn(_dc_replace(pg, documents=leftover),
                                heading=None, level=level, **kwargs))
    return "\n\n".join(b.rstrip("\n") for b in blocks) + "\n"


def _project_prose(reg: Registry, proj: dict, audience: str) -> tuple[str | None, str]:
    """A project's human-authored context prose for a target audience: (source_rel, body),
    or (None, "") if the manifest declares no context partial visible to this audience.
    `builder` is the only context label (the loader refuses any other)."""
    ctx = proj.get("context") or {}
    if "builder" in ctx:
        src_rel = _strip_reg(ctx["builder"])
        sections = _sections(reg, [src_rel], audience)
        if sections:
            return src_rel, render.plain_document(sections).rstrip("\n")
    return None, ""


def _selected_skills(reg: Registry, sk_spec: dict, machine: dict | None = None) -> list:
    """Skills a target receives, for ONE machine. Two layers compose:
    - push: the skill's `targets:` frontmatter declares which tools it is FOR;
    - pull: the machine profile's optional `skills: {<target>: {include:/exclude:}}`
      curates that set in one place (names validated against the registry at load
      time). Curation is a personal, per-box choice, so it lives on the (overlayable)
      machine profile — never on the target spec, which is core and shared by everyone.

    On top of those two, a third, non-curatable gate: a skill declaring
    `requires_server:` is dropped unless this machine declares that server in its
    `document_store:`. A skill that is nothing but instructions for one MCP server's
    tools is noise — or worse, a dangling instruction — on a box where that server was
    never wired, and a brand-new coding-harness user should not have to hand-write an
    `exclude:` list to keep the maintainer's workspace skills off their machine.

    **A MANUAL target takes no curation** (`is_manual_skill_target`): staging a zip is not
    deploying it, so the pile is a menu and the operator picks from it at upload time. Curating
    the menu buys nothing and costs the choice — a skill filtered out here is one they cannot
    upload later without a registry edit and a redeploy. The `requires_server:` gate still
    applies: which MCP connections a box has is a fact about the box, not a preference, and a
    skill that is nothing but instructions for a server this machine never wired is a dangling
    instruction whether a human uploaded it or the compiler wrote it. Rejected at load time
    (loader) so a curation list here cannot quietly do nothing.
    """
    tgt = sk_spec["include_target"]
    manual = is_manual_skill_target({"skills": sk_spec})
    curation = {} if manual else (((machine or {}).get("skills") or {}).get(tgt) or {})
    stores = skill_stores(reg, machine or {}, tgt)
    return [s for s in reg.skills.values()
            if skill_gate(s, tgt, manual, curation, stores) is None]


def skill_stores(reg: Registry, machine: dict, target: str) -> set[str]:
    stores = set(document_stores(machine.get("document_store")))
    if target == "codex":
        definitions = reg.servers.get("servers") or {}
        return {key for key in stores if codex.supports_server(definitions.get(key, {}))}
    return stores


def skill_gate(skill, target: str, manual: bool, curation: dict, stores: set) -> str | None:
    """Whether ONE skill reaches ONE target on ONE machine: None when it does, otherwise the
    reason it does not. This is the single gate `_selected_skills` filters on (deploy) and the
    console's Permissions view prints (`review.permissions_index`), so the view can never say
    something the deploy does not do. The checks run in the order the docstring above lists
    them: targeted, then the non-curatable connection gate, then the machine's curation.
    `curation` is the machine's `skills: {<target>: {...}}` block, already `{}` for a manual
    target (`manual` is accepted so a caller states it; it is never consulted twice)."""
    if target not in skill.targets:
        return f"does not target {target}"
    if skill.requires_server is not None and skill.requires_server not in stores:
        return (f"needs the {skill.requires_server} connection, which this machine's "
                f"document_store: does not wire")
    include = None if manual else (curation or {}).get("include")
    exclude = set() if manual else set((curation or {}).get("exclude") or [])
    if include is not None and skill.name not in include:
        return "not in this machine's skills: include list"
    if skill.name in exclude:
        return "excluded by this machine's skills: exclude list"
    return None


def skill_deploy_warnings(reg: Registry, machine_name: str) -> list[str]:
    """Loud diagnostics for skills that are compatible with a target (their own
    `targets:` frontmatter says so) but don't end up deployed there for this machine —
    filtered out by this machine's curation, dropped because their `requires_server:`
    connection isn't wired here, or landing on a target with no project-scoped surface
    while marked `scope: project`. Warn-only: nothing
    here changes what deploys, it only surfaces filters that were previously silent.

    A MANUAL target (`is_manual_skill_target`) reaches only the `requires_server:` line: it
    takes no curation, and it deploys nothing to leak. Every diagnostic here has to leave the
    operator a configuration that is both correct and quiet — one that fires whatever they do
    is not a diagnostic, it is a standing alarm, and it trains them to stop reading the rest."""
    machine = reg.machines.get(machine_name) or {}
    machine_targets = set(machine.get("targets", []))
    stores = set(document_stores(machine.get("document_store")))
    warnings: list[str] = []
    for tname, tspec in reg.targets.items():
        if tname not in machine_targets:
            continue
        sk_spec = tspec.get("skills")
        if not sk_spec:
            continue
        candidates = {s.name for s in reg.skills.values() if tname in s.targets}
        selected = _selected_skills(reg, sk_spec, machine)
        selected_names = {s.name for s in selected}
        target_stores = skill_stores(reg, machine, tname)
        for name in sorted(candidates - selected_names):
            sk = reg.skills[name]
            req = sk.requires_server
            if tname == "codex" and req in stores and req not in target_stores:
                warnings.append(f"skill '{name}' requires the '{req}' connection, which uses "
                                "a transport Codex does not support — not deployed")
            elif req and req not in stores:
                warnings.append(
                    f"skill '{name}' targets '{tname}' but requires the '{req}' "
                    f"connection, which machines/{machine_name}.yaml does not declare "
                    f"(document_store:) — not deployed")
            else:
                warnings.append(
                    f"skill '{name}' targets '{tname}' but is excluded by this machine's "
                    f"curation (skills.{tname} in machines/{machine_name}.yaml)")
        if not tspec.get("project_surface") and not is_manual_skill_target(tspec):
            for skill in selected:
                if skill.scope == "project":
                    warnings.append(
                        f"skill '{skill.name}' is scope: project but targets "
                        f"'{tname}', which ignores scope and deploys it globally "
                        f"(account-wide/machine-wide, not confined to bound projects)")
    return warnings


def _skill_resource_outputs(skill, resources: dict, target: str, base_dir: str,
                            drift_policy: str) -> list["Output"]:
    """One Output per skill resource file (examples/*, scripts/*), deployed alongside
    SKILL.md at base_dir. `sources` names the resource's OWN registry-relative path (not
    SKILL.md) so adopt/harvest routes an edited example/script back to the file that
    authored it, never to SKILL.md."""
    outs: list[Output] = []
    for relpath, res in sorted(resources.items()):
        deploy_path = f"{base_dir.rstrip('/')}/{relpath}"
        outs.append(Output(
            target=target, kind="text", deploy_path=deploy_path,
            dist_rel=f"{target}/{safe_rel(deploy_path)}",
            content=res.text, drift_policy=drift_policy, sources=[res.rel],
            executable=relpath.startswith("scripts/"),
        ))
    return outs


def _local(reg: Registry, machine_name: str, proj: dict) -> str | None:
    """A project's resolved local path on this machine, or None if not present here.
    Relative manifest entries resolve against the machine's `projects_root`."""
    raw = (proj.get("local_path") or {}).get(machine_name)
    if not raw:
        return None
    return resolve_local_path(machine_name, reg.machines[machine_name], raw)


def wired_servers(reg: Registry, machine_name: str,
                  secrets: dict | None = None) -> tuple[dict[str, dict], list]:
    """Every MCP server this machine wires, keyed by server key: each non-`none` name in the
    machine's `document_store:` that `connections/servers.yaml` defines, as a copy of its
    definition with `url` resolved for this machine (`urls:` — a host reaches a server
    running elsewhere over the LAN) and `entry` set to the name its harness entries use (the
    server's `alias`, else its key). One list serves Claude Code, Claude Desktop, Antigravity
    and a harness target's mcp.json, so a machine claims exactly the connections it declares — a
    machine with none gets no MCP wiring in any harness.

    `secrets` maps a server key to its local secret values (`io.read_server_secrets`).
    `None` — compile, the console, diff, harvest — keeps every `${NAME}` placeholder, so no
    value can reach `dist/`. Given values (a deploy), a server whose references are all present
    is resolved on a COPY before any rendering; a server missing any is left out entirely and
    each missing name comes back in `gaps` as `{server, entry, missing, file}`.

    Returns `(servers, gaps)`."""
    machine = reg.machines[machine_name]
    definitions = reg.servers.get("servers") or {}
    servers: dict[str, dict] = {}
    gaps: list[dict] = []
    for key in document_stores(machine.get("document_store")):
        if key == "none":
            continue
        source = definitions.get(key)
        if not source:
            continue
        server = dict(source)
        if server.get("url"):
            server["url"] = (server.get("urls") or {}).get(machine_name, server["url"])
        server["entry"] = server.get("alias") or key
        if secrets is not None:
            server, missing = render.resolve_server_secrets(server, secrets.get(key) or {})
            if missing:
                gaps.extend({"server": key, "entry": server["entry"], "missing": name,
                             "file": source.get("env_local") or f".local/{key}.env"}
                            for name in missing)
                continue
        servers[key] = server
    return servers, gaps


def _entry_keys(servers: dict[str, dict]) -> list[str]:
    """The dotted `mcpServers.<entry>` keys a merge owns for these servers."""
    return [f"mcpServers.{server['entry']}" for server in servers.values()]


def codex_connection_warnings(reg: Registry, machine_name: str) -> list[str]:
    if "codex" not in reg.machines[machine_name].get("targets", []):
        return []
    return [f"Codex: server '{key}' uses an unsupported transport; expected stdio or Streamable HTTP"
            for key, server in wired_servers(reg, machine_name)[0].items()
            if not codex.supports_server(server)]


# ── agents-md ────────────────────────────────────────────────────────────────
def _plan_context_tree_mounts(reg: Registry, machine_name: str) -> list[Output]:
    """Project-mounted operating trees (context_tree: on a project manifest) — the
    workstation-side counterpart to a machine's context_root mount. Called
    unconditionally from plan_machine, deliberately independent
    of whether THIS machine lists context-tree as a target: context-tree is a context format a
    project opts into, not a harness a machine opts into, so one project's mount must not
    require a machine-wide target-list edit.

    No-op on a machine that already hosts this tree at its machine root;
    a project mount there would be a redundant second reconciliation surface over
    the exact same content."""
    machine = reg.machines[machine_name]
    if bool((machine.get("paths") or {}).get("context_root")):
        return []
    spec = reg.targets.get("context-tree") or {}
    outputs: list[Output] = []
    for tree in (spec.get("trees") or {}).values():
        if not tree.get("project_mountable"):
            continue
        for slug, proj in sorted(reg.projects.items()):
            subdir = proj.get("context_tree")
            if not subdir:
                continue
            local = _local(reg, machine_name, proj)
            if not local:
                continue
            mount_root = f"{local.rstrip('/')}/{subdir}/{TREE_DIR}"
            outputs += _emit_tree(reg, machine_name, tree, mount_root, role="coding")
    return outputs


_plan_agentic_tree_mounts = _plan_context_tree_mounts


def _emit_tree(reg, machine_name, tree, root, role: str | None = None) -> list[Output]:
    """Render one project tree at `root` — `<mount>/Projects`, where the mount is a
    machine's tree-root path key or a project's `context_tree` folder inside its own
    checkout. Mount-point-agnostic: the output (the project roster `AGENTS.md` and one
    node per project) is identical either way, only the deploy root differs. Identity
    partials resolve under `role`: the context-tree spec's own, unless a caller says the
    files land in a project's folder (a project mount), which always reads as `coding`.
    """
    machine = reg.machines[machine_name]
    if role is None:
        role = (reg.targets.get("context-tree") or {}).get("role")
    outputs: list[Output] = []
    policy = tree.get("drift_policy", "protect")

    # Roster for the generated Project Roster block on the root AGENTS.md: exactly
    # the projects that get a <name>/ folder in this tree — those declaring
    # context.<project_context_key>. Shipped examples suppressed, same as the folders.
    roster_key = tree.get("project_context_key")
    roster: list[dict] = []
    if roster_key:
        _sup = _suppressed_examples(reg)
        for slug, proj in sorted(reg.projects.items()):
            if slug in _sup:
                continue
            if roster_key in (proj.get("context") or {}):
                roster.append(proj)

    for rel_file, srcs in tree["files"].items():
        sections = _sections(reg, srcs, "context-tree", role)
        deploy_path = f"{root.rstrip('/')}/{rel_file}"
        # For the root AGENTS.md, append the generated Project Roster as ONE <generated>
        # section — always reflects the active registry.
        if rel_file == "AGENTS.md":
            roster_block = render.project_roster_block(roster)
            if roster_block:
                combined_sections = list(sections) + [
                    (render.GENERATED_SECTION, roster_block.rstrip("\n"))]
                outputs.append(Output(
                    target="context-tree", kind="text", deploy_path=deploy_path,
                    dist_rel=f"context-tree/{safe_rel(deploy_path)}",
                    content=render.plain_document(combined_sections),
                    drift_policy=policy,
                    sources=srcs,
                    section_bodies=combined_sections,
                ))
                continue
        outputs.append(Output(
            target="context-tree", kind="text", deploy_path=deploy_path,
            dist_rel=f"context-tree/{safe_rel(deploy_path)}",
            content=render.plain_document(sections), drift_policy=policy,
            sources=srcs, section_bodies=_multi(sections),
        ))

    # Per-project entries: generate "<name>/AGENTS.md" for each
    # project whose manifest declares context.<project_context_key>.
    # When the project also has a knowledge graph, append the titles-index and
    # emit a companion AGENTS_DETAILS.md (non-adoptable, drift_policy generated).
    ctx_key = tree.get("project_context_key")
    if ctx_key:
        from . import graph as graphmod
        suppressed = _suppressed_examples(reg)
        # On a context-tree machine, plan_clones drops each repo checkout beside this
        # project node (<context_root>/Projects/<name>/<basename>), so the generated
        # `## Navigation` repo roster is real here — the harness resolves a checkout from the
        # node's own directory.
        clone_siblings = hosts_context_tree(machine)
        for slug, proj in sorted(reg.projects.items()):
            if slug in suppressed:
                continue
            ctx = proj.get("context") or {}
            if ctx_key not in ctx:
                continue
            src_rel = _strip_reg(ctx[ctx_key])
            name = proj.get("name", slug)
            rel_file = f"{name}/AGENTS.md"
            sections = _sections(reg, [src_rel], "context-tree", role)
            if not sections:
                continue
            deploy_path = f"{root.rstrip('/')}/{rel_file}"
            pg = reg.graphs.get(slug)
            prose_body = render.plain_document(sections).rstrip("\n")
            # Lightweight titles index (generated); full per-document detail lives in the
            # companion AGENTS_DETAILS.md. Empty when the project has no graph.
            gen_body = _project_doc_block(
                reg, proj, pg, graphmod.project_index_markdown, level=2,
                emit_heading=_connection_emit(proj, prose_body)) if pg else ""
            if clone_siblings and _project_repo_entries(proj):
                # prose interleaved with the generated nav roster + doc index
                regions = _project_node_regions(proj, src_rel, prose_body, gen_body)
                outputs.append(_mixed_doc_output(
                    "context-tree", deploy_path, regions, src_rel, policy))
            elif pg:
                outputs.append(_mixed_doc_output(
                    "context-tree", deploy_path,
                    [(src_rel, prose_body), (render.GENERATED_SECTION, gen_body)],
                    src_rel, policy))
            else:
                outputs.append(Output(
                    target="context-tree", kind="text", deploy_path=deploy_path,
                    dist_rel=f"context-tree/{safe_rel(deploy_path)}",
                    content=render.plain_document(sections),
                    drift_policy=policy,
                    sources=[src_rel], section_bodies=_multi(sections),
                ))
            if pg:
                details_path = (f"{root.rstrip('/')}/{name}/"
                                f"{graphmod.DETAILS_FILENAME}")
                outputs.append(Output(
                    target="context-tree", kind="text", deploy_path=details_path,
                    dist_rel=f"context-tree/{safe_rel(details_path)}",
                    content=_project_doc_block(
                        reg, proj, pg, graphmod.project_details_markdown, level=1),
                    drift_policy="generated", sources=[],
                ))
    return outputs


def _other_context_file_in_root(reg: Registry, machine_name: str, slug: str, root_norm: str) -> bool:
    """Check if another target on this machine writes a context_file into the same root directory
    (a `deploy_to_key` root, such as a planning harness's install folder). When true, identity
    partials are dropped from context_tree project_agents at that root so persona is not
    duplicated in multiple context files. A project folder's pointer CLAUDE.md carries no
    persona, so it never counts.
    """
    machine = reg.machines.get(machine_name) or {}
    paths = machine.get("paths") or {}
    for tname in machine.get("targets", []):
        if tname == "context-tree":
            continue
        tspec = reg.targets.get(tname) or {}
        cf = tspec.get("context_file")
        if not cf:
            continue
        deploy_to_key = cf.get("deploy_to_key")
        if deploy_to_key:
            target_root = paths.get(deploy_to_key)
            if target_root:
                target_root_norm = str(target_root).replace("\\", "/").rstrip("/")
                if target_root_norm == root_norm or root_norm.startswith(target_root_norm + "/"):
                    return True
    return False


def _plan_context_tree(reg, machine_name, spec, paths) -> list[Output]:
    outputs: list[Output] = []
    machine = reg.machines[machine_name]
    for tree_name, tree in (spec.get("trees") or {}).items():
        root_key = tree["root_key"]
        if root_key in paths:
            outputs += _emit_tree(reg, machine_name, tree,
                                  f"{str(paths[root_key]).rstrip('/')}/{TREE_DIR}")

    # per-project root AGENTS.md (builder context)
    pa = spec.get("project_agents")
    if pa:
        reg_root = _reg_root_norm(reg)
        tree_roots = [f"{str(paths[t['root_key']]).rstrip('/')}/{TREE_DIR}"
                      for t in (spec.get("trees") or {}).values() if t["root_key"] in paths]
        for slug, proj in reg.projects.items():
            local = _local(reg, machine_name, proj)
            ctx = proj.get("context") or {}
            if not local or "builder" not in ctx:
                continue
            local = local.rstrip("/")
            local_norm = local.replace("\\", "/").rstrip("/")
            # The Mitos checkout keeps its own tracked AGENTS.md (compiled from mitos-repo.md),
            # so the tree never plans one there — the same rule as _plan_claude_code.
            if local_norm == reg_root:
                continue
            # A folder inside this machine's tree root gets its page from the tree (the tree
            # node is keyed on `builder` too), so planning one here would collide with it.
            if any(_roster_folder(local, r) != local_norm for r in tree_roots):
                continue

            pa_sources = list(pa["sources"])
            if _other_context_file_in_root(reg, machine_name, slug, local_norm):
                pa_sources = [s for s in pa_sources if not str(s).startswith("identity/")]

            srcs = [(_strip_reg(ctx["builder"]) if s == "{project.context.builder}"
                     else s) for s in pa_sources]
            sections = _sections(reg, srcs, "context-tree", "coding")
            deploy_path = f"{local}/{pa.get('filename', 'AGENTS.md')}"
            policy = pa.get("drift_policy", "protect")
            pg = reg.graphs.get(slug)
            at_subdir = proj.get("context_tree")
            if pg:
                from . import graph as graphmod
                prose_body = render.plain_document(sections).rstrip("\n")
                gen_body = _project_doc_block(
                    reg, proj, pg, graphmod.project_index_markdown, level=2,
                    emit_heading=_connection_emit(proj, prose_body))
                if at_subdir:
                    gen_body = gen_body.rstrip("\n") + "\n\n" + render.context_tree_note_block(at_subdir)
                combined_sections = list(sections) + [
                    (render.GENERATED_SECTION, gen_body.rstrip("\n"))]
                if (hosts_root_tree(machine) and _project_repo_entries(proj)
                        and sections):
                    b_src, b_body = sections[-1]
                    regions = list(sections[:-1]) + _project_node_regions(
                        proj, b_src, b_body.rstrip("\n"), gen_body)
                    regions = [(s, b.rstrip("\n")) for s, b in regions if b.strip()]
                    combined_sections = regions
                outputs.append(Output(
                    target="context-tree", kind="text", deploy_path=deploy_path,
                    dist_rel=f"context-tree/{safe_rel(deploy_path)}",
                    content=render.plain_document(combined_sections),
                    drift_policy=policy, sources=srcs,
                    section_bodies=combined_sections,
                ))
                details_path = f"{local}/{graphmod.DETAILS_FILENAME}"
                outputs.append(Output(
                    target="context-tree", kind="text", deploy_path=details_path,
                    dist_rel=f"context-tree/{safe_rel(details_path)}",
                    content=_project_doc_block(
                        reg, proj, pg, graphmod.project_details_markdown, level=1),
                    drift_policy="generated", sources=[],
                ))
                continue
            if at_subdir:
                note = render.context_tree_note_block(at_subdir)
                combined_sections = list(sections) + [(render.GENERATED_SECTION, note.rstrip("\n"))]
                outputs.append(Output(
                    target="context-tree", kind="text", deploy_path=deploy_path,
                    dist_rel=f"context-tree/{safe_rel(deploy_path)}",
                    content=render.plain_document(combined_sections),
                    drift_policy=policy, sources=srcs,
                    section_bodies=combined_sections,
                ))
                continue
            outputs.append(Output(
                target="context-tree", kind="text", deploy_path=deploy_path,
                dist_rel=f"context-tree/{safe_rel(deploy_path)}",
                content=render.plain_document(sections),
                drift_policy=policy, sources=srcs,
                section_bodies=_multi(sections),
            ))
    return outputs


_plan_agents_md = _plan_context_tree


# ── generic target planner ──────────────────────────────────────────────────
def _roster_folder(local: str, root: str) -> str:
    """A project folder as the `project_roster:` block names it: relative to `root` when it
    lies under it, otherwise absolute; forward slashes throughout. A drive-lettered path
    is matched case-insensitively (`d:/projects/Mitos` under `D:/Projects`), because a
    Windows drive path has no case."""
    folder = local.replace("\\", "/").rstrip("/")
    base = root.replace("\\", "/").rstrip("/")
    drive = len(base) >= 2 and base[1] == ":"
    f_cmp, b_cmp = (folder.casefold(), base.casefold()) if drive else (folder, base)
    if f_cmp.startswith(b_cmp + "/"):
        return folder[len(base) + 1:]
    return folder


def _plan_generic(reg: Registry, machine_name: str, spec: dict, paths: dict,
                  servers: dict | None = None) -> list[Output]:
    """Generic target planner covering context_file, skills (with subdir pattern
    and frontmatter full|minimal), agents, and mcp (mcp_servers_json).
    Used by overlay targets and any target without a dedicated planner function.
    """
    outputs: list[Output] = []
    tname = spec.get("target", "generic")
    machine = reg.machines.get(machine_name, {})

    # 1. context_file
    cf = spec.get("context_file")
    if cf:
        deploy_to_key = cf.get("deploy_to_key")
        root_dir = paths.get(deploy_to_key) if deploy_to_key else None
        if root_dir:
            filename = cf.get("filename") or cf.get("name", "CONTEXT.md")
            sources = cf.get("sources") or []
            sections = _sections(reg, sources, tname, spec.get("role")) if sources else []
            content = render.plain_document(sections) if sections else ""
            deploy_path = f"{root_dir.rstrip('/')}/{filename}"
            outputs.append(Output(
                target=tname, kind="text", deploy_path=deploy_path,
                dist_rel=f"{tname}/{safe_rel(deploy_path)}",
                content=content,
                drift_policy=cf.get("drift_policy", "protect"), sources=sources,
                section_bodies=_multi(sections) if sections else {},
            ))

    # 1b. project_roster — a generated roster naming the real folders of every project
    # that has a folder on this machine (the same filter _plan_claude_code deploys
    # AGENTS.md by), so a downstream tool finds each project from one deployed file.
    pr = spec.get("project_roster")
    if pr:
        root_dir = paths.get(pr.get("deploy_to_key"))
        if root_dir:
            folders: dict[str, str] = {}
            for slug, proj in reg.projects.items():
                local = _local(reg, machine_name, proj)
                if local:
                    folders[slug] = _roster_folder(local, root_dir)
            ordered = [reg.projects[s] for s in sorted(folders, key=lambda s: folders[s])]
            if ordered:
                body = render.project_roster_block(ordered, folders)
                content = "# " + pr.get("title", "Projects") + "\n\n" + body
                deploy_path = f"{root_dir.rstrip('/')}/{pr.get('filename', 'AGENTS.md')}"
                outputs.append(Output(
                    target=tname, kind="text", deploy_path=deploy_path,
                    dist_rel=f"{tname}/{safe_rel(deploy_path)}",
                    content=content, drift_policy=pr.get("drift_policy", "generated"),
                    sources=[]))

    # 2. skills
    sk = spec.get("skills")
    if sk:
        deploy_to_key = sk.get("deploy_to_key")
        root_dir = paths.get(deploy_to_key) if deploy_to_key else None
        if root_dir:
            sk_spec = dict(sk)
            if "include_target" not in sk_spec:
                sk_spec["include_target"] = tname
            fm_style = sk.get("frontmatter", "full")
            policy = sk.get("drift_policy", "harvest")
            for skill in _selected_skills(reg, sk_spec, machine):
                sub = sk["subdir"].format(category=skill.category, name=skill.name)
                base_dir = f"{root_dir.rstrip('/')}/{sub}"
                body = skill.body
                resources = render.compose_skill_resources(reg, skill)
                deploy_path = f"{base_dir}/SKILL.md"
                outputs.append(Output(
                    target=tname, kind="text", deploy_path=deploy_path,
                    dist_rel=f"{tname}/{safe_rel(deploy_path)}",
                    content=render.render_skill(skill, tname, body=body, frontmatter=fm_style),
                    drift_policy=policy, sources=[skill.rel],
                ))
                outputs += _skill_resource_outputs(skill, resources, tname, base_dir, policy)

    # 3. agents
    ag = spec.get("agents")
    if ag:
        deploy_to_key = ag.get("deploy_to_key")
        root_dir = paths.get(deploy_to_key) if deploy_to_key else None
        if root_dir:
            subdir = ag.get("subdir")
            agent_dir = f"{root_dir.rstrip('/')}/{subdir}" if subdir else root_dir.rstrip('/')
            policy = ag.get("drift_policy", "harvest")
            supports_skills = ag.get("supports_skills", True)
            has_goal = ag.get("has_goal", False if tname == "claude-code" else True)
            for agent_name in selected_agents(reg, machine, target=tname):
                agent = reg.agents[agent_name]
                deploy_path = f"{agent_dir}/{agent.name}.md"
                try:
                    agent_rel = agent.source.relative_to(reg.root).as_posix()
                except (ValueError, AttributeError):
                    agent_rel = str(agent.source)
                outputs.append(Output(
                    target=tname, kind="text", deploy_path=deploy_path,
                    dist_rel=f"{tname}/{safe_rel(deploy_path)}",
                    content=render.render_agent(agent, target=tname,
                                                supports_skills=supports_skills, has_goal=has_goal),
                    drift_policy=policy, sources=[agent_rel],
                ))

    # 4. mcp
    mcp = spec.get("mcp")
    if mcp:
        deploy_to_key = mcp.get("deploy_to_key")
        root_dir = paths.get(deploy_to_key) if deploy_to_key else None
        if root_dir and servers:
            deploy_path = f"{root_dir.rstrip('/')}/{mcp['filename']}"
            render_fn_name = mcp.get("render", "mcp_servers_json")
            render_fn = getattr(render, render_fn_name, render.mcp_servers_json)
            outputs.append(Output(
                target=tname, kind="json", deploy_path=deploy_path,
                dist_rel=f"{tname}/{safe_rel(deploy_path)}",
                content=_json(render_fn(servers)),
                drift_policy=mcp.get("drift_policy", "protect"), lane="connections",
                sources=["connections/servers.yaml"],
            ))

    return outputs


# ── claude-code ──────────────────────────────────────────────────────────────
def _claude_code_agents_md(reg, proj: dict, spec: dict, agents_path: str) -> "Output":
    """A project folder's AGENTS.md on a Claude Code machine: the identity partials the
    target's `project_agents.sources` lists (resolved under the `coding` role, so no personal
    facts), then the project's builder prose (resolved under the `context-tree` audience, so
    shared context partials need no claude-code audience), then the generated navigation roster
    and the document map of the project's graph — an empty graph when it has none. Recorded
    per section, so each identity partial and the prose adopt back to their own file."""
    from . import graph as graphmod
    pa = spec.get("project_agents") or {}
    identity = _sections(reg, list(pa.get("sources") or []), "claude-code", "coding")
    prose_src, prose = _project_prose(reg, proj, "context-tree")
    pg = reg.graphs.get(proj["slug"]) or graphmod.ProjectGraph(
        slug=proj["slug"], name=proj.get("name") or proj["slug"], description="",
        documents=[], efforts=[], path=None)
    gen_body = _project_doc_block(
        reg, proj, pg, graphmod.project_full_markdown,
        level=2 if prose_src else 1, emit_heading=_connection_emit(proj, prose))
    # A project may ALSO have a context_tree mount — two AGENTS.md-shaped files then
    # legitimately coexist (this one: the doc/repo index; the mount: a full operating tree).
    # Name the split rather than leave a reader to guess.
    at_subdir = proj.get("context_tree")
    if at_subdir:
        gen_body = gen_body.rstrip("\n") + "\n\n" + render.context_tree_note_block(at_subdir)
    regions = [(rel, body.rstrip("\n")) for rel, body in identity]
    regions += [(src, body.rstrip("\n"))
                for src, body in _project_node_regions(proj, prose_src, prose, gen_body)
                if body.strip()]
    sources = [rel for rel, _ in identity] + ([prose_src] if prose_src else [])
    return Output(
        target="claude-code", kind="text", deploy_path=agents_path,
        dist_rel=f"claude-code/{safe_rel(agents_path)}",
        content=render.plain_document(regions),
        drift_policy=pa.get("drift_policy", "protect"),
        sources=sources, section_bodies=regions)


def _plan_claude_code(reg, machine_name, spec, paths, servers=None) -> list[Output]:
    outputs: list[Output] = []
    machine = reg.machines[machine_name]
    cf = spec["context_file"]
    reg_root = _reg_root_norm(reg)
    suppressed = _suppressed_examples(reg)
    is_win = machine.get("os") == "windows"

    def _norm(path: str) -> str:
        path = path.replace("\\", "/")
        return path.casefold() if is_win else path

    # AGENTS.md paths this machine's context tree already plans: claude-code writes only the
    # pointer beside such a file, so one folder never gets two AGENTS.md outputs.
    tree_agents: set[str] = set()
    if "context-tree" in machine.get("targets", []):
        tree_agents = {_norm(o.deploy_path) for o in _plan_context_tree(
            reg, machine_name, reg.targets["context-tree"], paths)}

    # Every project folder on this machine gets an AGENTS.md (the coding persona, the project's
    # builder prose and the generated navigation and document map) and a CLAUDE.md whose only
    # line points to it. The Mitos checkout itself holds its own tracked AGENTS.md, so it gets
    # the pointer alone.
    for slug, proj in reg.projects.items():
        local = _local(reg, machine_name, proj)
        if not local or slug in suppressed:
            continue
        local = local.rstrip("/")
        local_norm = local.replace("\\", "/").rstrip("/")
        agents_path = f"{local}/AGENTS.md"
        if local_norm != reg_root and _norm(agents_path) not in tree_agents:
            outputs.append(_claude_code_agents_md(reg, proj, spec, agents_path))
        claude_path = f"{local}/{cf['filename']}"
        outputs.append(Output(
            target="claude-code", kind="text",
            deploy_path=claude_path,
            dist_rel=f"claude-code/{safe_rel(claude_path)}",
            content=render.stub_document("@AGENTS.md"),
            drift_policy=cf.get("drift_policy", "protect"), sources=[],
        ))
    # scope: global (default) skills targeting claude-code deploy once to the personal
    # skills directory (claude_code_skills, ~/.claude/skills/) — available in every
    # project on this machine, no per-project binding needed. Mirrors antigravity's
    # antigravity_skills global surface (_plan_antigravity).
    sk = spec.get("skills") or {}
    global_skills_dir = paths.get(sk.get("deploy_to_key", "claude_code_skills"))
    if global_skills_dir and sk:
        for skill in _selected_skills(reg, sk, reg.machines[machine_name]):
            if skill.scope == "project":
                continue
            base_dir = f"{global_skills_dir.rstrip('/')}/{skill.name}"
            policy = sk.get("drift_policy", "harvest")
            body = skill.body
            resources = render.compose_skill_resources(reg, skill)
            deploy_path = f"{base_dir}/SKILL.md"
            outputs.append(Output(
                target="claude-code", kind="text", deploy_path=deploy_path,
                dist_rel=f"claude-code/{safe_rel(deploy_path)}",
                content=render.render_skill(skill, "claude-code", body=body),
                drift_policy=policy, sources=[skill.rel],
            ))
            outputs += _skill_resource_outputs(skill, resources, "claude-code",
                                               base_dir, policy)
    # per-project skills (the per-project binding design): each project's manifest names
    # the skills it uses; they deploy to that project's checkout. A skill is reused across
    # projects by naming it in each manifest, never copied. Only scope: project skills are
    # read here — a scope: global skill already deploys everywhere above, so a stray
    # manifest listing for it is simply inert. Prompts never deploy: they are used from the
    # console's Prompts view only.
    sk_subdir = sk.get("subdir", ".claude/skills/{name}")
    for slug, proj in reg.projects.items():
        local = _local(reg, machine_name, proj)
        if not local:
            continue
        local = local.rstrip("/")
        bound_skills = set(proj.get("skills") or [])
        for skill in reg.skills.values():
            if ("claude-code" not in skill.targets or skill.name not in bound_skills
                    or skill.scope != "project"):
                continue
            base_dir = f"{local}/{sk_subdir.format(name=skill.name)}"
            policy = sk.get("drift_policy", "harvest")
            body = skill.body
            resources = render.compose_skill_resources(reg, skill)
            deploy_path = f"{base_dir}/SKILL.md"
            outputs.append(Output(
                target="claude-code", kind="text", deploy_path=deploy_path,
                dist_rel=f"claude-code/{safe_rel(deploy_path)}",
                content=render.render_skill(skill, "claude-code", body=body),
                drift_policy=policy, sources=[skill.rel],
            ))
            outputs += _skill_resource_outputs(skill, resources, "claude-code",
                                               base_dir, policy)
    # MCP servers — wired ONCE for the whole machine into Claude Code's user-scope config
    # (~/.claude.json, `mcpServers`), so every project opened on this machine lists them and
    # no checkout gains an .mcp.json. A merge owning only `mcpServers.<entry>` per server:
    # the file also holds Claude Code's own state and any server the user added by hand.
    # No tool pre-approval — Claude Code asks the first time each tool is used.
    mc = spec.get("mcp_config") or {}
    if servers and mc:
        dest = paths.get(mc.get("deploy_to_key", "claude_code_config")) or mc.get("default")
        if dest:
            outputs.append(Output(
                target="claude-code", kind="json_merge", deploy_path=dest,
                dist_rel=f"claude-code/{safe_rel(dest)}",
                content=_json(render.claude_code_mcp_config(servers)),
                owned_keys=_entry_keys(servers), target_file=dest,
                drift_policy=mc.get("drift_policy", "protect"), lane="connections",
                sources=["connections/servers.yaml"],
            ))
    # agents — global scope only: ~/.claude/agents/<name>.md
    ag = spec.get("agents")
    global_agents_dir = paths.get(ag.get("deploy_to_key", "claude_code_agents")) if ag else None
    if global_agents_dir and ag:
        policy = ag.get("drift_policy", "harvest")
        supports_skills = ag.get("supports_skills", True)
        for agent_name in selected_agents(reg, machine, target="claude-code"):
            agent = reg.agents[agent_name]
            deploy_path = f"{global_agents_dir.rstrip('/')}/{agent.name}.md"
            try:
                agent_rel = agent.source.relative_to(reg.root).as_posix()
            except (ValueError, AttributeError):
                agent_rel = str(agent.source)
            outputs.append(Output(
                target="claude-code", kind="text", deploy_path=deploy_path,
                dist_rel=f"claude-code/{safe_rel(deploy_path)}",
                content=render.render_agent(agent, target="claude-code",
                                            supports_skills=supports_skills, has_goal=False),
                drift_policy=policy, sources=[agent_rel],
            ))
    return outputs


# ── antigravity ────────────────────────────────────────────────────────────────
def _plan_antigravity(reg, machine_name, spec, paths, servers=None) -> list[Output]:
    outputs: list[Output] = []
    cfg_dir = paths.get("antigravity_config")
    if cfg_dir and servers:
        # mcp_config.json and config.json are the TOOL's files — surgical merges (invariant
        # #7), not whole-file writes: Mitos owns only `mcpServers.<entry>` per wired server
        # and, inside the allow list, only the `mcp(<entry>/…)` grants; a server or a
        # `command(...)` grant the user added by hand is never touched.
        mc = spec["mcp_config"]
        deploy_path = f"{cfg_dir.rstrip('/')}/{mc['filename']}"
        outputs.append(Output(
            target="antigravity", kind="json_merge", deploy_path=deploy_path,
            dist_rel=f"antigravity/{safe_rel(deploy_path)}",
            content=_json(render.antigravity_mcp_config(servers)),
            drift_policy=mc.get("drift_policy", "protect"), lane="connections",
            sources=["connections/servers.yaml"],
            owned_keys=_entry_keys(servers), target_file=deploy_path,
        ))
        perm = spec["permissions"]
        deploy_path = f"{cfg_dir.rstrip('/')}/{perm['filename']}"
        outputs.append(Output(
            target="antigravity", kind="json_merge", deploy_path=deploy_path,
            dist_rel=f"antigravity/{safe_rel(deploy_path)}",
            content=_json(render.antigravity_permission_grants(servers)),
            drift_policy=perm.get("drift_policy", "protect"), lane="connections",
            sources=["connections/servers.yaml"],
            owned_keys=["userSettings.globalPermissionGrants.allow"],
            owned_prefixes=[f"mcp({s['entry']}/" for s in servers.values()],
            target_file=deploy_path,
        ))
    # Skills — Antigravity follows the directory-based Agent Skills standard, so this
    # mirrors _plan_claude_code exactly: <dir>/<name>/SKILL.md with the skill's own
    # body plus supporting-file outputs. Project scope is planned with Codex below
    # because both clients discover the same workspace skill files.
    sk = spec.get("skills") or {}
    skills_dir = paths.get(sk.get("deploy_to_key", "antigravity_skills"))
    if skills_dir and sk:
        policy = sk.get("drift_policy", "harvest")
        for skill in _selected_skills(reg, sk, reg.machines[machine_name]):
            if skill.scope == "project":
                continue
            base_dir = f"{skills_dir.rstrip('/')}/{sk['subdir'].format(name=skill.name)}"
            body = skill.body
            resources = render.compose_skill_resources(reg, skill)
            deploy_path = f"{base_dir}/SKILL.md"
            outputs.append(Output(
                target="antigravity", kind="text", deploy_path=deploy_path,
                dist_rel=f"antigravity/{safe_rel(deploy_path)}",
                content=render.render_skill(skill, "antigravity", body=body),
                drift_policy=policy, sources=[skill.rel],
            ))
            outputs += _skill_resource_outputs(skill, resources, "antigravity",
                                               base_dir, policy)
    return outputs


def _agents_skill_outputs(reg, skill, target: str, base_dir: str,
                          policy: str, shared_targets: tuple[str, ...] = ()) -> list[Output]:
    deploy_path = f"{base_dir}/SKILL.md"
    files = [Output(target=target, kind="text", deploy_path=deploy_path,
                    dist_rel=f"{target}/{safe_rel(deploy_path)}",
                    content=render.render_skill(skill, frontmatter="minimal"),
                    drift_policy=policy, sources=[skill.rel])]
    files += _skill_resource_outputs(skill, render.compose_skill_resources(reg, skill),
                                     target, base_dir, policy)
    for output in files:
        output.shared_targets = shared_targets
    return files


def _plan_agents_project_skills(reg, machine_name: str, paths: dict) -> list[Output]:
    """Codex and Antigravity discover the same workspace directory. Plan one copy."""
    machine = reg.machines[machine_name]
    targets = machine.get("targets", [])
    codex_sk = reg.targets["codex"]["skills"] if "codex" in targets else {}
    antigravity_sk = reg.targets["antigravity"].get("skills", {}) if "antigravity" in targets else {}
    if not paths.get(antigravity_sk.get("deploy_to_key", "antigravity_skills")):
        antigravity_sk = {}
    if not codex_sk and not antigravity_sk:
        return []
    codex_names = ({skill.name for skill in _selected_skills(reg, codex_sk, machine)}
                   if codex_sk else set())
    outputs = []
    for project in reg.projects.values():
        local = _local(reg, machine_name, project)
        if not local:
            continue
        for name in dict.fromkeys(project.get("skills") or []):
            skill = reg.skills[name]
            if skill.scope != "project":
                continue
            # Preserve Antigravity's existing project binding behavior.
            antigravity_selected = bool(antigravity_sk and "antigravity" in skill.targets)
            codex_selected = name in codex_names
            if not codex_selected and not antigravity_selected:
                continue
            target = "codex" if codex_selected else "antigravity"
            spec = codex_sk if codex_selected else antigravity_sk
            shared = ("antigravity",) if codex_selected and antigravity_selected else ()
            base_dir = f"{local.rstrip('/')}/.agents/skills/{spec['subdir'].format(name=name)}"
            outputs += _agents_skill_outputs(reg, skill, target, base_dir,
                                             spec.get("drift_policy", "harvest"), shared)
    return outputs


def codex_roots(spec: dict, paths: dict) -> tuple[str, str]:
    sk = spec["skills"]
    home = paths.get("codex_home") or spec["default_home"]
    skills = paths.get(sk["deploy_to_key"]) or sk["default"]
    return home.replace("\\", "/").rstrip("/"), skills.replace("\\", "/").rstrip("/")


def _plan_codex(reg, machine_name: str, spec: dict, paths: dict, servers: dict) -> list[Output]:
    machine = reg.machines[machine_name]
    home, skills_dir = codex_roots(spec, paths)
    sk = spec["skills"]
    outputs = []
    for skill in _selected_skills(reg, sk, machine):
        if skill.scope == "global":
            base_dir = f"{skills_dir}/{sk['subdir'].format(name=skill.name)}"
            outputs += _agents_skill_outputs(reg, skill, "codex", base_dir, sk["drift_policy"])

    ag = spec["agents"]
    for name in selected_agents(reg, machine, target="codex"):
        agent = reg.agents[name]
        path = f"{home}/{ag['subdir']}/{name}.toml"
        instructions = f"## Goal\n\n{agent.goal}\n\n{agent.body}" if agent.goal else agent.body
        description = render.expand_placeholders(reg, agent.description, paths, machine)
        instructions = render.expand_placeholders(reg, instructions, paths, machine)
        outputs.append(Output(target="codex", kind="codex_agent", deploy_path=path,
                              dist_rel=f"codex/{safe_rel(path)}", sources=[agent.rel],
                              content=codex.agent_toml(name, description, instructions),
                              drift_policy=ag["drift_policy"]))

    entries = codex.mcp_servers(servers)
    if entries:
        config = spec["mcp_config"]
        path = f"{home}/{config['filename']}"
        outputs.append(Output(target="codex", kind="toml_merge", deploy_path=path,
                              dist_rel=f"codex/{safe_rel(path)}", target_file=path,
                              content=codex.mcp_toml(entries),
                              owned_keys=[f"mcp_servers.{alias}" for alias in entries],
                              drift_policy=config["drift_policy"], lane="connections",
                              sources=["connections/servers.yaml"]))
    return outputs


def _json(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
