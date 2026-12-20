"""Rendering: clean documents, per-target skill frontmatter, MCP configs.

Deployed artifacts are RAW context — no banner, no provenance markers. The model reads
pure prose and pays no token tax for scaffolding. Provenance for `adopt` lives in the
lockfile (a per-section record captured at deploy), reconstructed by `split_live_sections`
below — not embedded in the file the model reads on every request.
"""
from __future__ import annotations

import difflib
import re

import yaml

from . import codex
from .io import parse_env
from .loader import Agent, Registry, RegistryError, Skill, SkillResource, document_stores

# how many lines plain_document inserts between sections ("\n\n" -> one blank line)
_SEP_LINES = 1

# The source label for a generated region inside an otherwise user-owned document
# (e.g. the knowledge-graph document block appended after a project's prose). It is NOT a
# registry partial — it routes to no file. Recording it as a `section_bodies` source lets
# adopt/drift treat that region as machine-owned (skip it) while protecting the prose
# sections around it, all WITHOUT any marker in the deployed file (invariant #5).
#
# A document may carry MORE THAN ONE generated region, in any position — notably a project
# node, whose generated repo roster sits inside `## Navigation` (near the top, so the
# reserved-section order holds) while its generated document map trails the prose. Each
# region kind gets its own `<generated:…>` label so the regions stay distinguishable;
# `is_generated_source` matches the whole family.
GENERATED_SECTION = "<generated>"
GENERATED_NAV = "<generated:navigation>"


def is_generated_source(src: str) -> bool:
    """True for any machine-owned region label (`<generated>`, `<generated:navigation>`, …)
    — never a registry partial path, which can't start with `<`."""
    return src == GENERATED_SECTION or src.startswith("<generated:")


def prose_sections(sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The user-owned sections of a (possibly mixed) document — everything that is NOT a
    generated block. Drift/adopt compare and route only these."""
    return [(s, b) for s, b in sections if not is_generated_source(s)]


def join_prose(sections: list[tuple[str, str]]) -> str:
    """The prose-only projection of a section list, joined exactly as plain_document joins,
    so two section lists compare equal iff their prose is identical."""
    return "\n\n".join(b for s, b in sections if not is_generated_source(s))


# ── Documents ────────────────────────────────────────────────────────────────
def plain_document(sections: list[tuple[str, str]]) -> str:
    """The deployed artifact: partial bodies concatenated, nothing else.

    `sections` is a list of (source_rel, body). No banner, no markers — provenance is
    kept out of band (lockfile), so the moat carries only context. Ends in a newline.
    """
    return "\n\n".join(body for _, body in sections).strip("\n") + "\n"


def stub_document(import_line: str) -> str:
    """A thin generated file that just imports another (e.g. CLAUDE.md -> @AGENTS.md)."""
    return import_line.strip("\n") + "\n"


def split_live_sections(
    base_sections: list[tuple[str, str]], live: str
) -> list[tuple[str, str]] | None:
    """Carve an edited multi-section file back into per-region text.

    `base_sections` is the (source, body) breakdown recorded at deploy time. We align
    the live file against the document we deployed and map each section's content back
    out, so `adopt` can route an edit to its registry partial with no in-file markers.
    Returns [(source, live_text), …] IN DOCUMENT ORDER, or None if an edit straddles a
    section boundary (can't be cleanly attributed — the caller then resolves by hand).

    Ordered pairs, not a {source: text} mapping: one partial may contribute SEVERAL
    regions to a document when a generated region is interleaved between them (a project
    node's prose is split around its generated `## Navigation` repo roster). Keying by
    source would silently collapse those regions to whichever came last. Callers that
    write back to a partial rejoin its regions in this order — see
    `commands.route_into_registry`.
    """
    base_lines = plain_document(base_sections).rstrip("\n").split("\n")
    live_lines = live.rstrip("\n").split("\n")

    starts, cur = [], 0
    for _, body in base_sections:
        starts.append(cur)
        cur += len(body.split("\n")) + _SEP_LINES   # section lines + the blank after

    opcodes = difflib.SequenceMatcher(a=base_lines, b=live_lines,
                                      autojunk=False).get_opcodes()

    def to_live(bi: int) -> int | None:
        if bi >= len(base_lines):
            return len(live_lines)
        for tag, i1, i2, j1, j2 in opcodes:
            if i1 <= bi < i2:
                if tag == "equal":
                    return j1 + (bi - i1)
                return j1 if bi == i1 else None      # boundary inside an edit
        return len(live_lines)

    out: list[tuple[str, str]] = []
    for k, (src, body) in enumerate(base_sections):
        a = to_live(starts[k])
        b = to_live(starts[k] + len(body.split("\n")))   # first line past this section
        if a is None or b is None or b < a:
            return None
        out.append((src, "\n".join(live_lines[a:b]).strip("\n")))
    return out


def rejoin_regions(carved: list[tuple[str, str]], src: str) -> str:
    """Every region `src` contributed to a carved document, rejoined in document order
    exactly as `plain_document` joined them — so a partial split around a generated
    region round-trips to the same body it was deployed from."""
    return "\n\n".join(text for s, text in carved if s == src)



# ── User placeholders ────────────────────────────────────────────────────────
# Fixed, closed set. An unrecognized `{{...}}` token (or a known one with no configured
# value) is left as literal text by expand_placeholders — never silently dropped, since
# it might be markdown the author meant literally rather than a typo to eat.
_PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")


_MACHINE_TOKENS = ("project_root", "skills_root", "returns_root", "connection",
                   "returns_container")


def _servers(reg) -> dict:
    """The `servers.yaml` server map off a Registry, tolerating a stand-in that has none.
    Matches `reverse_expand_placeholders`'s existing `getattr(reg, "machines", {})` posture:
    only `{{connection}}` reads this, so a caller passing a reg without it gets that one
    token left literal rather than an AttributeError on every placeholder in the document."""
    return (getattr(reg, "servers", None) or {}).get("servers") or {}


def _machine_value(paths: dict | None, key: str, machine: dict | None = None,
                   servers: dict | None = None) -> str | None:
    """The expansion for one machine-scoped placeholder on one machine, or None.

    - `project_root`: the root the machine's agent works from — `context_root` (the folder
      that holds the context tree's `Projects/`) over `projects_root` (plain workstation
      checkouts). Prose that means the roster names `Projects/AGENTS.md` beneath it.
    - `skills_root`: where deployed skills live — `<context_root>/skills`.
    - `returns_root`: where a coding harness writes what it produced, for the return lane.
      On a machine hosting a planning harness this is its state directory's `returns/` — the folder
      returns reads. On a coding-only box there is no such harness and therefore no state directory,
      so it falls back to a machine-wide `.mitos-returns/` beside the checkouts.

      That fallback is a real seam and is documented as one: records written there are
      correct and complete, but nothing on that box reads them, so the owner points
      the returns collector at the folder (or syncs it). Deliberately NOT reusing
      `project_root`: it resolves to `projects_root` on a coding box, which would put the
      records inside a path the harness's own resolver never looks at while LOOKING like it
      had worked — a silently wrong path is worse than an obviously separate one.
    - `returns_container`: the store folder an implementation's return records are published
      into — the store-side twin of `returns_root`, and the same id a harness reads back.
      Read off the CONNECTION (`servers.yaml`), not the machine: the folder belongs to the
      store, so every machine wired to it publishes into the same one and no two machines can
      drift. `None` (token stays literal) when the store has no folder configured, which the
      publish step reads exactly as it reads an unwired store — say so, print it for the owner,
      and never guess a folder.
    - `connection`: the wired document store, named as the STABLE section label
      `<Name> (`key`)` that `connection_label` mints — the same string a project node
      renders as a heading, so a skill naming the store and a tree node heading it can
      never drift apart.

      This exists because a store being WIRED and a store being NAMED are different facts,
      and only the second reaches a skill. a project node renders it only on a
      context-tree machine, so a coding-only machine (no `agents-md` target) has a live `mcp.json`
      and nothing in its always-on context that says so — and every return-lane skill's
      publish step, which looks for that heading, correctly refuses to guess and writes
      nothing. Expanding the label into the skill itself carries the name to exactly the
      machines that were missing it, without inventing a tree they never asked for.

      Multi-store machines expand to every label, comma-joined, in `document_stores` order:
      the skill then names each store it could publish to rather than silently picking one.
      `None` (token stays literal) when the machine wires no store — which is the honest
      signal a publish step keys its "say so, print it for the owner" branch on.
    """
    if key == "connection":
        # Reads `machine`/`servers`, never `paths` — deliberately the only token that does,
        # since a connection is not a filesystem fact.
        labels = []
        for ds in document_stores((machine or {}).get("document_store")):
            label = connection_label(servers or {}, ds)
            if label:
                labels.append(label[0])
        return ", ".join(labels) if labels else None
    if key == "returns_container":
        # The store-side twin of `returns_root`: where the return records GO, as opposed to
        # where they are written locally first. Read off the connection rather than the machine,
        # because the folder belongs to the store — every machine wired to that store publishes
        # into the same one, and duplicating the id per machine is how two of them drift.
        #
        # Multi-store machines expand to `<label>: <id>` per store that HAS one, in
        # `document_stores` order, so a skill names the folder for the store it is publishing
        # to instead of silently taking the first. A store with no folder configured contributes
        # nothing: the token stays literal, and the publish step's "say so, print it for the
        # owner" branch is the honest outcome — exactly as it is for an unwired store.
        stores = document_stores((machine or {}).get("document_store"))
        parts = []
        for ds in stores:
            container = ((servers or {}).get(ds) or {}).get("returns_container")
            container = str(container or "").strip()
            if not container:
                continue
            if len(stores) == 1:
                return container
            label = connection_label(servers or {}, ds)
            parts.append(f"{label[0] if label else ds}: {container}")
        return ", ".join(parts) if parts else None
    if not paths:
        return None
    if key == "project_root":
        if "project_root" in paths:
            return str(paths["project_root"]).rstrip("/")
        for k in ("context_root", "assistant_root", "projects_root"):
            val = paths.get(k)
            if val:
                return str(val).rstrip("/")
    if key == "skills_root":
        if paths.get("skills_root"):
            return str(paths["skills_root"]).rstrip("/")
        home = paths.get("context_root") or paths.get("assistant_root")
        return f"{str(home).rstrip('/')}/skills" if home else None
    if key == "returns_root":
        if paths.get("returns_root"):
            return str(paths["returns_root"]).rstrip("/")
        home = paths.get("context_root")
        if home:
            return f"{str(home).rstrip('/')}/.local-memory/returns"
        projects = paths.get("projects_root")
        return f"{str(projects).rstrip('/')}/.mitos-returns" if projects else None
    if key in paths:
        val = paths.get(key)
        return str(val).rstrip("/") if val is not None else None
    return None


def _user_value(user: dict, key: str) -> str | None:
    """The expansion for one placeholder key, or None if `key` isn't one of the five
    fixed user tokens (or the configured value is empty)."""
    if key == "user_given_name":
        return user.get("given_name") or None
    if key == "users_given_name":
        gn = user.get("given_name")
        if not gn:
            return None
        return gn + ("'" if gn[-1].lower() == "s" else "'s")
    if key == "user_full_name":
        return user.get("full_name") or None
    if key == "user_email":
        return user.get("email") or None
    if key == "user_location":
        return user.get("location") or None
    return None


_USER_TOKENS = ("user_given_name", "users_given_name", "user_full_name",
                "user_email", "user_location")


def user_token_map(reg: Registry) -> dict[str, str]:
    """The reserved personalization tokens that resolve to a value, as {token: value}.

    The console's one-shot prompt copy reads this to auto-substitute Mitos-owned tokens
    (so the operator is never asked to type their own name) and to tell the remaining
    `{{tokens}}` apart as fillable inputs. Tokens with no configured value are omitted —
    they stay literal on copy, exactly as `expand_placeholders` leaves them at deploy."""
    return {tok: val for tok in _USER_TOKENS
            if (val := _user_value(reg.user, tok)) is not None}


def machine_token_names() -> list[str]:
    """The machine-scoped token names (`_MACHINE_TOKENS`), for callers outside this module.

    The console treats these as reserved-but-unresolvable: a copied prompt is destined for
    a chat app, not a machine deploy, so there is no machine whose paths could fill them.
    They are neither auto-substituted nor prompted for — they stay literal."""
    return list(_MACHINE_TOKENS)


def expand_placeholders(reg: Registry, text: str, machine_paths: dict | None = None,
                        machine: dict | None = None) -> str:
    """Substitute the fixed personalization tokens with `reg.user` values, plus the
    machine-scoped tokens resolved from the deploying machine's paths (`_machine_value`).
    Without `machine_paths` (or on a machine that defines no matching path) a token stays
    literal, like any other unconfigured one.

    `machine` is the whole machine profile, needed by `{{connection}}` alone — it resolves
    from `document_store:` and `connections/servers.yaml`, not from `paths:`. Omitting it
    leaves that one token literal and changes nothing else, so every existing caller keeps
    its exact behaviour."""
    def _sub(m: re.Match) -> str:
        key = m.group(1)
        val = _user_value(reg.user, key)
        if val is not None:
            return val
        val = _machine_value(machine_paths, key, machine, _servers(reg))
        if val is not None:
            return val
        return m.group(0)
    return _PLACEHOLDER_RE.sub(_sub, text)


def reverse_expand_placeholders(reg: Registry, original_text: str, live_text: str) -> str:
    """Fold expanded personalization values in `live_text` back into the placeholder
    tokens present in `original_text` (the registry partial as authored, BEFORE
    expansion) — scoped to that partial's own tokens so a coincidental match (e.g. the
    default `given_name` "User" appearing as an ordinary English word elsewhere) can
    never corrupt a partial that never used the placeholder in the first place.

    Longest expanded VALUE first: "Example User" (user_full_name) must reverse before
    "Example" (user_given_name) — otherwise replacing "Example" first would strand " User"
    instead of restoring the full-name token.

    Machine-scoped tokens reverse against every machine's value
    (the adopt/review caller doesn't always know which machine the live text was
    expanded for), still scoped to partials that actually carry the token.
    """
    tokens = sorted(set(_PLACEHOLDER_RE.findall(original_text)))
    pairs = []
    servers = _servers(reg)
    machines = list(getattr(reg, "machines", {}).values())
    for tok in tokens:
        val = _user_value(reg.user, tok)
        if val:
            pairs.append((val, f"{{{{{tok}}}}}"))
        for m in machines:
            m_paths = (m or {}).get("paths")
            m_val = _machine_value(m_paths, tok, m, servers)
            if m_val:
                pairs.append((m_val, f"{{{{{tok}}}}}"))
    unique_pairs = list(dict.fromkeys(pairs))
    unique_pairs.sort(key=lambda p: len(p[0]), reverse=True)
    out = live_text
    for val, tok in unique_pairs:
        out = out.replace(val, tok)
    return out



_H2_HEADING = re.compile(r"^## ", re.MULTILINE)


def compose_skill_resources(reg: Registry, skill: Skill) -> dict[str, SkillResource]:
    """A skill's supporting files. Kept as a function rather than inlined at the call sites
    because it is the ONE place that answers "which resources deploy with this skill" — the
    seam a future merge would reattach to."""
    return dict(skill.resources)


def navigation_block(repos: list[tuple[str, str]], *, emit_heading: bool = True) -> str:
    """The `<generated:navigation>` repo roster for a project node: one line per cloned
    checkout, `dirname/` plus its `repo_notes:` description. The SINGLE source for a
    project's repo list — a project's prose never hand-lists the same checkouts, which is
    what used to drift out of sync with the manifest.

    Deliberately NO clone URL: `## Navigation` is about local paths the agent opens with
    file/terminal tools, and the remote is deploy-time machinery the agent can read from
    the checkout's own `.git/config` on the rare occasion it needs it — not context worth
    paying for on every request.

    `emit_heading=False` when the project's prose already opened `## Navigation` (the
    roster then attaches beneath that authored routing prose) — the same
    prose-opened-the-section convention `planner._connection_emit` uses for the document
    map. Empty string when the project has no repos, so the section never renders bare.
    """
    if not repos:
        return ""
    lines = ["## Navigation", ""] if emit_heading else []
    for dirname, description in repos:
        lines.append(f"- `{dirname}/` — {description}" if description else f"- `{dirname}/`")
    return "\n".join(lines) + "\n"


def context_tree_note_block(subdir: str) -> str:
    """The `<generated>` cross-reference appended to a project's own root AGENTS.md when
    that project ALSO has a context_tree: mount — the "project within a project" note:
    two AGENTS.md-shaped files legitimately coexist (this one is the project's own
    document/repo index; the mount is the project roster tree), so name the split
    explicitly rather than leaving a reader to wonder which one is authoritative."""
    subdir = subdir.rstrip("/")
    tree = f"{subdir}/Projects"
    return (
        f"## Operating Tree\n\n"
        f"This project also has a context tree mounted at `{tree}/`. Its project roster "
        f"is [`{tree}/AGENTS.md`]({tree}/AGENTS.md); this file is "
        f"this project's own document/repo index, generated separately.\n"
    )


agentic_tree_note_block = context_tree_note_block


def connection_label(servers: dict, ds: str | None) -> tuple[str, str] | None:
    """The `(heading, detail)` for a connection: `heading` is the STABLE section title
    `<Name> (`key`)` that SOUL and skills reference by name (never the raw description
    sentence, which would rename the section on every servers.yaml edit); `detail` is the
    human blurb — the part of the server `description` after ` — `, or "". None when the
    store is unset/"none" or unknown, so a node never names a connection it doesn't have."""
    ds = (ds or "").strip()
    if not ds or ds == "none":
        return None
    server = (servers or {}).get(ds)
    if not server:
        return None
    desc = (server.get("description") or "").strip()
    if " — " in desc:
        name, detail = desc.split(" — ", 1)
    else:
        name, detail = (desc or ds), ""
    return f"{name} (`{ds}`)", detail.strip()


def project_roster_block(projects: list, paths: dict | None = None) -> str:
    """The `<generated>` "## Project Roster" section for the tree's root AGENTS.md: one
    bullet per project folder beside that file, sourced from each manifest's `name`,
    `slug`, optional `aliases`, and optional `description` — the single place that text
    lives.

    `paths` (slug → folder text) is for the `project_roster:` target block, whose roster
    names real checkout folders instead of this tree's generated `<name>/` nodes."""
    if not projects:
        return ""
    lines = ["## Project Roster", ""]
    for proj in projects:
        name = proj.get("name") or proj.get("slug")
        desc = (proj.get("description") or "").strip()
        aliases = proj.get("aliases")
        alias_part = ""
        if aliases:
            alias_str = ", ".join(aliases) if isinstance(aliases, list) else str(aliases)
            alias_part = f" [aliases: {alias_str}]"
        folder = name if paths is None else paths[proj.get("slug")]
        entry = f"- `{folder}/` ({proj.get('slug')}){alias_part}"
        lines.append(entry + (f" — {desc}" if desc else ""))
    return "\n".join(lines) + "\n"


def strip_frontmatter(content: str) -> str:
    """Return a skill/markdown body with any leading YAML frontmatter removed."""
    m = re.match(r"^---\n.*?\n---\n?(.*)$", content, re.DOTALL)
    return (m.group(1) if m else content)


# ── Skills ───────────────────────────────────────────────────────────────────
_SKILL_BANNER = (
    "# Generated by mitos from registry/skills/{name}/. Do not edit here."
)


def render_skill(skill: Skill, target: str = "", body: str | None = None,
                 frontmatter: str | None = None) -> str:
    """Render a skill's SKILL.md in the frontmatter flavor a target expects.

    `body` overrides skill.body when given, for a caller that renders something other than
    the registry's own text. `frontmatter` optionally selects the style ('full', 'minimal',
    or a harness style)."""
    fm = skill.frontmatter
    b = body if body is not None else skill.body
    style = frontmatter
    if style is None:
        if target in ("claude-code", "claude-app", "antigravity"):
            style = "minimal"
        elif target:
            style = target
        else:
            style = "full"

    if style == "minimal":
        # Agent Skills standard frontmatter: name + description. Antigravity follows
        # the same open standard — one shared branch, deliberately not a fourth flavor.
        meta = {"name": fm.get("name", skill.name),
                "description": fm.get("description", "")}
        return _frontmatter_doc(meta, b)
    elif style == "full":
        # Pass-through: unknown skill frontmatter survives a frontmatter: full copy byte-for-byte,
        # excluding only internal compiler keys.
        _EXCLUDE = {"targets"}
        meta = {k: v for k, v in fm.items() if k not in _EXCLUDE}
        return _frontmatter_doc(meta, b)
    elif style:
        # Harness-specific frontmatter: look for style metadata under style_key
        # (e.g. style 'my-harness' maps to style_key 'my_harness').
        style_key = style.replace("-", "_")
        meta = {
            "name": fm["name"],
            "description": fm.get("description", ""),
            "version": fm.get("version", "1.0.0"),
            "author": fm.get("author", "Mitos"),
            "license": fm.get("license", "MIT"),
            "platforms": fm.get("platforms", ["linux", "macos", "windows"]),
        }
        tag_meta = fm.get(style_key)
        if tag_meta:
            meta["metadata"] = {style_key: tag_meta}
        if fm.get("scripts"):
            meta["scripts"] = fm["scripts"]
        return _frontmatter_doc(meta, b)

    raise ValueError(f"skill rendering not defined for target {target!r}")


def _frontmatter_doc(meta: dict, body: str) -> str:
    fm = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).rstrip("\n")
    return f"---\n{fm}\n---\n\n{body.rstrip(chr(10))}\n"


# ── Agents ───────────────────────────────────────────────────────────────────
def render_agent(agent: Agent, target: str = "", supports_skills: bool = True,
                 has_goal: bool | None = None) -> str:
    """Render an agent Markdown file with YAML frontmatter.
    If target is omitted/empty (authoring / console save / registry candidate):
        Writes canonical frontmatter: name, description, targets, goal, skills,
        plus all harness_blocks preserved byte-for-byte. Body is agent.body.
    If target is provided (deployment):
        Writes target-specific frontmatter:
        - name, description
        - splices in harness_blocks[target] if present
        - skills: list(agent.skills) if supports_skills and agent.skills
        - goal: agent.goal if has_goal is True (default for targets other than claude-code)
        If has_goal is False, folds goal into body: ## Goal\n\n{agent.goal}\n\n{agent.body}
    """
    if not target:
        meta: dict[str, Any] = {
            "name": agent.name,
            "description": agent.description,
            "targets": list(agent.targets),
        }
        if agent.goal:
            meta["goal"] = agent.goal
        if agent.skills:
            meta["skills"] = list(agent.skills)
        if agent.harness_blocks:
            for k, v in agent.harness_blocks.items():
                meta[k] = v
        return _frontmatter_doc(meta, agent.body)

    if has_goal is None:
        has_goal = (target != "claude-code")

    meta = {
        "name": agent.name,
        "description": agent.description,
    }
    if agent.harness_blocks and target in agent.harness_blocks:
        block = agent.harness_blocks[target]
        if isinstance(block, dict):
            for k, v in block.items():
                meta[k] = v

    if has_goal:
        if agent.goal:
            meta["goal"] = agent.goal
        body = agent.body
    else:
        # Fold goal into body for harnesses with no goal field
        if agent.goal:
            if agent.body.strip():
                body = f"## Goal\n\n{agent.goal}\n\n{agent.body.lstrip()}"
            else:
                body = f"## Goal\n\n{agent.goal}\n"
        else:
            body = agent.body

    if supports_skills and agent.skills:
        meta["skills"] = list(agent.skills)

    return _frontmatter_doc(meta, body)


# ── MCP ──────────────────────────────────────────────────────────────────────
# The stdio<->HTTP bridge package + a PINNED version. `npx` launches whatever this
# resolves to as a child process of Claude, so a floating tag ("mcp-remote" / "@latest")
# would let a compromised or typosquatted publish run silently on every launch. Pinning
# an exact version makes every upgrade a deliberate, reviewable change to this one line.
# MAINTAINER: verify the version exists on npm (`npm view mcp-remote versions`) and bump
# here intentionally — never widen this to a range or a floating tag.
MCP_REMOTE_PKG = "mcp-remote"
MCP_REMOTE_VERSION = "0.1.29"
MCP_REMOTE_SPEC = f"{MCP_REMOTE_PKG}@{MCP_REMOTE_VERSION}"


def flat_tools(server: dict) -> list[str]:
    """Flatten servers.yaml tools (domain -> [tool]) into an ordered list."""
    tools: list[str] = []
    for group in (server.get("tools") or {}).values():
        tools.extend(group)
    return tools


_SECRET_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def secret_names(server: dict) -> list[str]:
    """The secret names a server's `headers` and `env` values reference as `${NAME}`, in order.
    Only those two mappings carry secrets — never `url`, `command` or `args`."""
    names: list[str] = []
    for mapping in (server.get("headers"), server.get("env")):
        for value in (mapping or {}).values():
            for name in _SECRET_REF.findall(str(value)):
                if name not in names:
                    names.append(name)
    return names


def resolve_server_secrets(server: dict, values: dict[str, str]) -> tuple[dict, list[str]]:
    """A copy of `server` with every `${NAME}` in its `headers` and `env` values replaced from
    `values`, and the names `values` lacks (those references stay as written in the copy).
    `url`, `command` and `args` are never touched."""
    missing: list[str] = []

    def fill(mapping):
        out = {}
        for key, value in mapping.items():
            def sub(m):
                if m.group(1) in values:
                    return values[m.group(1)]
                if m.group(1) not in missing:
                    missing.append(m.group(1))
                return m.group(0)
            out[key] = _SECRET_REF.sub(sub, str(value))
        return out

    resolved = dict(server)
    for field_name in ("headers", "env"):
        if server.get(field_name):
            resolved[field_name] = fill(server[field_name])
    return resolved, missing


def bridge_env_name(header: str) -> str:
    """The environment variable that carries one header's value into the Claude Desktop bridge:
    `MCP_HEADER_` plus the header name upper-cased with every character other than A-Z0-9
    turned into `_` (`X-Api-Key` -> `MCP_HEADER_X_API_KEY`)."""
    return "MCP_HEADER_" + re.sub(r"[^A-Z0-9]", "_", header.upper())


def _is_command_server(server: dict) -> bool:
    """A server Mitos wires as a local process (`command:`), not by URL."""
    return bool(server.get("command"))


def mcp_servers_json(servers: dict, os_name: str = "") -> dict:
    """The whole mcp.json format: one entry per wired store, keyed by SERVER KEY (never the
    harness entry name — a harness that reads this file finds a server by its name), each carrying its address (a
    `url`, or a `command`/`args`), its transport, the flat tool list and the optional `ca_cert`
    path. `headers` and `env` stay out of this whole-file output. See planner.wired_servers for
    the server map this consumes."""
    out: dict = {}
    for key, server in servers.items():
        if _is_command_server(server):
            entry = {"command": server["command"]}
            if server.get("args"):
                entry["args"] = list(server["args"])
            entry["transport"] = server.get("transport") or "stdio"
        else:
            entry = {"url": server["url"],
                     "transport": server.get("transport", "streamable-http")}
            if "ca_cert" in server:
                entry["ca_cert"] = server["ca_cert"]
        entry["tools"] = flat_tools(server)
        out[key] = entry
    return {"mcpServers": out}


def claude_code_mcp_config(servers: dict, os_name: str = "") -> dict:
    """Claude Code's user-scope `mcpServers` shape (what `claude mcp add-json --scope user`
    writes into ~/.claude.json), one entry per wired server under its harness entry name
    (`server["entry"]`). A URL server is `type: http` (`sse` for an SSE server) with its
    `url` and, when it names any, `headers`; a command server is `type: stdio` with its
    `command`, `args` and `env`. A server with no `headers` carries no secret at all, so
    an OAuth server signs in through Claude Code itself."""
    out: dict = {}
    for server in servers.values():
        if _is_command_server(server):
            entry = {"type": "stdio", "command": server["command"]}
            if server.get("args"):
                entry["args"] = list(server["args"])
            if server.get("env"):
                entry["env"] = dict(server["env"])
        else:
            entry = {"type": "sse" if server.get("transport") == "sse" else "http",
                     "url": server["url"]}
            if server.get("headers"):
                entry["headers"] = dict(server["headers"])
        out[server["entry"]] = entry
    return {"mcpServers": out}


def antigravity_mcp_config(servers: dict, os_name: str = "") -> dict:
    """Antigravity's mcp_config.json: one entry per wired server under its harness entry
    name — `url` and `serverUrl` (both, as the file has always carried) plus `headers` for a
    URL server, `command`/`args`/`env` for a command server."""
    out: dict = {}
    for server in servers.values():
        if _is_command_server(server):
            entry = {"command": server["command"]}
            if server.get("args"):
                entry["args"] = list(server["args"])
            if server.get("env"):
                entry["env"] = dict(server["env"])
        else:
            entry = {"url": server["url"], "serverUrl": server["url"]}
            if server.get("headers"):
                entry["headers"] = dict(server["headers"])
        out[server["entry"]] = entry
    return {"mcpServers": out}


def claude_code_ca_env(servers: dict, os_name: str = "") -> dict:
    """Claude Code exposes one process-wide CA file through its user settings."""
    paths = {server["ca_cert"]: key for key, server in servers.items() if "ca_cert" in server}
    if len(paths) > 1:
        names = ", ".join(repr(key) for key in sorted(paths.values()))
        raise RegistryError(f"Claude Code: servers {names} configure different ca_cert files. "
                            "Use one shared CA bundle.")
    return {"env": {"NODE_EXTRA_CA_CERTS": next(iter(paths))} if paths else {}}


def claude_desktop_mcp_config(servers: dict, os_name: str = "") -> dict:
    """Claude Desktop's claude_desktop_config.json only launches **stdio** child
    processes — it does not consume a remote `url`/`type` entry, and Anthropic's
    Connectors UI rejects non-https URLs, so a LAN server can't be added there either.

    For an HTTP/SSE server we therefore bridge stdio<->HTTP with `npx mcp-remote`,
    which runs locally and connects out to the server's url. Two flags mcp-remote
    requires for this case (confirmed against its README):
      • `--transport http-only` for a streamable-http server (else mcp-remote's default
        `http-first` makes a spurious SSE fallback attempt); `sse-only` for an SSE server.
      • `--allow-http` when the url is plain `http://` — mcp-remote REFUSES a non-https
        URL without it. Not added for https urls (not needed there).
    On Windows `npx` is a `.cmd` shim that Electron's spawn can't resolve directly, so
    the command is wrapped in `cmd /c`. A server that starts from a local `command` is
    passed through with its `args` and `env`.

    One entry per wired server under its harness entry name (`server["entry"]`). The bridge
    package is pinned to an exact version (MCP_REMOTE_SPEC) so a floating tag can't
    silently pull a compromised publish on launch — see that constant.
    """
    out: dict = {}
    for server in servers.values():
        if _is_command_server(server):
            entry = {"command": server["command"]}
            if server.get("args"):
                entry["args"] = list(server["args"])
            if server.get("env"):
                entry["env"] = dict(server["env"])
        else:
            url = server["url"]
            mode = "sse-only" if server.get("transport") == "sse" else "http-only"
            bridge = [MCP_REMOTE_SPEC, url, "--transport", mode]
            if url.startswith("http://"):           # plain http needs explicit opt-in
                bridge.append("--allow-http")
            # a header rides the bridge as `--header Name:${MCP_HEADER_<N>}` and its VALUE sits
            # in the entry's env (mcp-remote's documented form for Claude Desktop on Windows:
            # a literal `Bearer <token>` argument is split at its space under `cmd /c`). No
            # value ever enters `args`, so the argument list is safe to show and to log.
            env: dict[str, str] = {}
            for header, value in (server.get("headers") or {}).items():
                var = bridge_env_name(header)
                bridge += ["--header", f"{header}:${{{var}}}"]
                env[var] = value
            if "ca_cert" in server:
                env["NODE_EXTRA_CA_CERTS"] = server["ca_cert"]
            npx_args = ["-y", *bridge]
            if os_name == "windows":
                entry = {"command": "cmd", "args": ["/c", "npx", *npx_args]}
            else:
                entry = {"command": "npx", "args": npx_args}
            if env:
                entry["env"] = env
        out[server["entry"]] = entry
    return {"mcpServers": out}


def codex_mcp_config(servers: dict, os_name: str = "") -> dict:
    return {"mcp_servers": codex.mcp_servers(servers)}


def antigravity_permission_grants(servers: dict, os_name: str = "") -> dict:
    """One `allow` list of `mcp(<entry>/<tool>)` grants across every wired server, in server
    order. Only these entries are Mitos's: the merge owns them by prefix and keeps any other
    grant the user holds."""
    allow = [f"mcp({server['entry']}/{tool})"
             for server in servers.values() for tool in flat_tools(server)]
    return {"sidecars": {}, "userSettings": {"globalPermissionGrants": {"allow": allow}}}


# ── Env overlay ──────────────────────────────────────────────────────────────
def merge_env(template_text: str, overlay_text: str | None) -> str:
    """Merge a .local overlay over an env template (overlay KEY=VALUE wins).

    Comments and key order from the template are preserved; overlay-only keys are
    appended.
    """
    overlay = parse_env(overlay_text) if overlay_text else {}
    used: set[str] = set()
    lines_out: list[str] = []
    for line in template_text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in overlay:
                lines_out.append(f"{key}={overlay[key]}")
                used.add(key)
                continue
        lines_out.append(line)
    extra = [k for k in overlay if k not in used]
    if extra:
        lines_out.append("")
        lines_out.append("# ── from .local overlay ──")
        lines_out.extend(f"{k}={overlay[k]}" for k in extra)
    return "\n".join(lines_out).rstrip("\n") + "\n"
