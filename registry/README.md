# The Mitos overlay (`registry/local/`)

`registry/` holds the **public core** Mitos ships (neutral defaults, examples, and templates), which
you don't edit. Everything personal lives in **`registry/local/`** — the gitignored *overlay* loaded
on top of the core by last-layer-wins. When you sync across machines (see
[`lan-sync.md`](../docs/lan-sync.md)), that directory becomes its **own git repository** — the one you host
as `mitos-local.git`. This document maps what `registry/local/` holds; paths below are relative to
`registry/local/` unless prefixed otherwise.

> **The repo root *is* the overlay directory.** `git init` runs *inside* `registry/local/`, so the
> `.git/` folder lives there and the tracked files sit at the top level — `identity/`, `skills/`,
> and friends. There is **no extra `local/` wrapper** on the hub; when another machine clones it,
> the files land directly in *its* `registry/local/`.

## Layout

The overlay mirrors the public core's layout (`registry/<same subdirs>`) on purpose: a file at
`identity/who-i-am.md` in your overlay **replaces** the core file at the same path. Same name →
replace; new name → add; untouched core file → remains.

```
registry/local/              ← repo root  (.git lives HERE, not at the project root)
├── .git/
│   └── hooks/post-merge     ← auto-deploys THIS machine after a pull brings new content
├── README.md                ← "private overlay" marker — NOT content (the loader skips it)
├── user.yaml                ← given_name/full_name/email/location — expands the
│                               {{user_*}} placeholders every deployed context file uses
│
├── identity/                ← who you are; overrides core personas by filename
│   └── who-i-am.md          ← from `./mitos init` (your name + how to be addressed)
├── context/                 ← your domain / project prose (background the agents read)
│   └── projects/<slug>.md
├── skills/                  ← your private or overriding skills
│   └── <name>/SKILL.md
├── agents/                  ← your subagents (deployed to harnesses that support them)
│   └── <name>.md
├── prompts/                 ← reusable prompts, used from the console (never deployed)
│   └── <name>.md
├── projects/                ← project manifests (repo, document_store)
│   └── <slug>.yaml
├── graph/                   ← knowledge-graph document maps (schema.org JSON-LD)
│   └── <slug>.jsonld
├── machines/                ← per-host profiles — incl. each host's `sync:` block
│   ├── windows-main.yaml
│   └── linux-box.yaml
├── targets/                 ← your own target adapters, beside the core targets/*.yaml
│   └── <name>.yaml
├── inbox/                   ← the review queue: proposed changes, staged listings, decisions.jsonl
└── connections/             ← your MCP server definitions (core ships none), incl. per-host URLs
    └── servers.yaml
```

## What each folder is for

| Folder | Holds | Overrides the core by… |
|---|---|---|
| `user.yaml` | Field-level merged over the core's neutral defaults: identity (`given_name`/`full_name`/`email`/`location`), plus the console's own `console:` preferences block | field key |
| `identity/` | Personas and your "about me" — name, form of address. A partial's `audience:` may name targets or the harness roles `assistant` and `coding`. A project can list the files it gets under `identity:` | filename (e.g. `who-i-am.md`) |
| `context/` | Domain and project background prose the agents read | partial path |
| `skills/<name>/SKILL.md` | Your own skills, or overrides of a core skill | skill name |
| `agents/<name>.md` | Your subagents: `name`, `description`, `targets`, optional `goal` and `skills`, harness blocks, then the prompt body | agent name |
| `prompts/<name>.md` | Reusable prompts with `name`, `description`, `version` and `category` and no targets: used from the console's Prompt Library, never deployed | prompt name |
| `prompt-favorites.yaml` | Prompt Library pins, written by the console | — |
| `targets/<name>.yaml` | Your own [declarative targets](../docs/targets/custom-targets.md) | — (add-only: reusing a core target's name is refused) |
| `inbox/` | Proposed changes waiting for review, staged document listings, and `decisions.jsonl` (what you accepted, rejected and deleted; keep it, it tells your other PCs which projects are gone) | — |
| `projects/<slug>.yaml` | Project manifests — repo, document_store, Identity files, bound skills | project slug |
| `graph/<slug>.jsonld` | Per-project document maps (where each authoritative doc lives) | project slug |
| `machines/<name>.yaml` | Per-host profiles: targets, path keys, and the `sync:` block | machine `name` |
| `connections/servers.yaml` | Your MCP server definitions (core ships none), incl. per-host values such as a LAN URL | server key |

`README.md` at the root is a marker, not content — `./mitos init` writes it so the directory
announces itself as private, and the loader deliberately ignores it.

## Config-file reference

Most overlay files are **config + prose** — a skill, an agent, an identity persona, a context
partial: a little YAML frontmatter on top of a Markdown body. Those are self-explanatory once you
see one. The files below are different: they are **pure structured config** with several fields
that drive real behaviour (where projects check out, which tools deploy where, how a server is
reached). This section is the field-by-field map for those three. Every rule here is enforced by
the loader at compile time — an unknown machine name or a dangling skill reference is a
hard error, not a warning, so a malformed overlay never deploys silently.

### Personalization — `user.yaml`

A flat mapping of identity keys:

```yaml
# IDENTITY — the personalization placeholders
given_name: Example
full_name: Example User
email: example@domain.com
location: Your City, State
```

Every key is optional; an unset key falls back to the core `registry/user.yaml`
default (`given_name: User`, `full_name: Mitos User`, `email: user@example.com`,
`location: Your City, State`). Any other key
is a hard error at compile time — the schema is intentionally
closed (`loader.KNOWN_USER_KEYS`) — with one exception: a `console:` block, which the
operator console writes to your overlay file (theme, per-theme appearance, saved Skills
filters). It is read leniently (`loader.clean_console`: a malformed part is a load warning
and is dropped, never an error), is never a `{{user_*}}` token and never reaches a deployed
file. See [the operator console guide](../docs/operator-console.md).

> [!WARNING]
> **Retired keys:** `default_deliverables` is retired — if present, the loader warns and names the line to delete. A leftover line for the retired planning-harness flag is now an unknown key and **stops the load** — the error names it; delete the line. The planning harness lives in a separate repository and consumes Mitos context exports.

The four identity keys are **strings**.

These values are the ONLY source of truth for five placeholders any core (or your own)
context partial may use — `{{user_given_name}}`, `{{users_given_name}}` (possessive: `Example's`,
or `Chris'` when the name ends in *s*), `{{user_full_name}}`, `{{user_email}}`,
`{{user_location}}`. They expand at deploy time (`render.expand_placeholders`, applied to
every text/skill-zip output — never to a tool's own merged config or an env template) and
fold back on `adopt`/review-accept (`render.reverse_expand_placeholders`) so an in-place edit
you make to a deployed file routes back to the registry with placeholders intact, not your
name baked in. An unrecognized `{{...}}` token is left as literal text, never silently eaten.

Five additional tokens are machine-scoped rather than user-scoped. Three resolve from the
deploying machine's `paths:` in `machines/<name>.yaml`; `{{connection}}` and
`{{returns_container}}` resolve from its `document_store:` instead:

- `{{project_root}}` — the context-tree root, the folder that holds `Projects/`
  (`context_root`), else `projects_root`. Lets always-on prose name the concrete directory
  to navigate to (e.g. `~/ContextTree`, whose roster is `~/ContextTree/Projects/AGENTS.md`)
  instead of an abstract key name.
- `{{skills_root}}` — where deployed skills live: `<context_root>/skills`. Lets prose
  explain the skill mechanism with a real path (a skill is an instruction file to read,
  not a callable tool — models otherwise look for a tool named after the skill and
  declare it unavailable).
- `{{returns_root}}` — where a coding harness writes its return records. Mitos uses
  `paths.returns_root` first, then `<context_root>/.local-memory/returns`, then
  `<projects_root>/.mitos-returns`.
- `{{returns_container}}` — the store folder return records are published into: the
  `returns_container` of the machine's document store in `connections/servers.yaml`.
- `{{connection}}` — the machine's wired document store, named as the stable section label
  `<Name> (`key`)` that `render.connection_label` mints, so a skill naming the store and a
  tree node heading it can never drift apart. A multi-store machine expands to every label,
  comma-joined. Resolved from `document_store:`, **not** from `paths:` — a connection is not
  a filesystem fact.

On a machine that defines no matching path — or, for `{{connection}}`, no document store —
a machine token stays literal. Reversal on
`adopt`/review-accept matches any machine's value, scoped as above to partials that
actually carry the token.

### Project manifest — `projects/<slug>.yaml`

One file per project. It is the spine that ties a project's prose, repo, document store, per-machine
checkout, and bound capabilities together. The example below shows the main fields;
[`registry/projects/example-project.yaml`](../registry/projects/example-project.yaml) shows every
field at once.

```yaml
name: Acme Redesign           # display name (shown in rosters / the operator console)
slug: acme-redesign           # unique key — keep it == the filename stem
repo: "git@github.com:you/acme.git"   # optional; a single URL or a list of URLs — each cloned
# into its own <basename>/ dir (clone-if-absent). List example:
# repo:
#   - "git@github.com:you/frontend.git"
#   - "git@github.com:you/backend.git"
# Basenames within a project must be unique — two repos with the same name fail compile.
document_store: example-server   # optional; an MCP server from your servers.yaml, or `none`
local_path:
  windows-main: acme          # per-machine checkout dir (relative → under that machine's projects_root)
  linux-box: ~/code/acme      # absolute (~, /, or D:/…) passes through unchanged
exclude_folders:              # optional; folder names or IDs to skip during `mitos connect` staging
  - Archive
skills: [plan]                # optional; each skill must target claude-code, codex, or antigravity
context:                      # `builder` is the only label → a registry-relative partial
  builder: registry/context/projects/acme-redesign.md
```

| Field | Required | What it does / how it's validated |
|---|---|---|
| `slug` | **yes** | Unique identity of the project; keys the manifest, the knowledge graph (`graph/<slug>.jsonld`), and `local_path`. Duplicate slugs are refused. |
| `name` | recommended | Human-readable label used in rosters and the console. |
| `example` | no | Set `true` on shipped sample projects (e.g. `example-project.yaml`). Example projects step aside automatically once you add your own overlay projects. Must be a boolean if set. |
| `stage` | no | Retired. A leftover `stage:` line is ignored — the loader never validates it and no deployed file or console view shows it. |
| `hidden` | no | Set `true` to keep a finished or parked project out of every deployed tree — no tree node, no roster entry, no clone, no per-project `AGENTS.md`/`CLAUDE.md`, on any machine. Its manifest and `graph/<slug>.jsonld` still load and query fine (`./mitos graph`, the console); only planning is blind to it. Deployed files a prior deploy left behind become ordinary orphans (invariant #9 — `./mitos deploy --prune` removes them). To remove a project for good, delete it in the console; its deployed files then stay and are ignored. Must be a boolean if set. |
| `identity` | no | The Identity files this project's `AGENTS.md` carries: a list of file names, each the path under `registry/identity/` without `.md`. See [below](#which-identity-files-a-project-gets). |
| `description` | no | One line shown beside the project on the generated roster (`Projects/AGENTS.md`). A non-empty string if set. |
| `aliases` | no | List of other names the project goes by, shown on roster lines. Strings only; no `]` or `_`. |
| `repo` | no | Git URL, or a list of them. On a **context-tree machine with `context_root`**, each is cloned if absent into `<context_root>/Projects/<Name>/<basename>` and fast-forwarded on later deploys — never reset or deleted. **Workstation checkouts** (`local_path`) are yours: never cloned or pulled. |
| `repo_branches` | no | Map of checkout basename → branch to clone and fast-forward. Absent = the repo's default branch. |
| `repo_ssh_keys` | no | Map of checkout basename → private key for clone/pull. A bare filename means `~/.ssh/<name>`. |
| `repo_notes` | no | Map of checkout basename → one-line description, rendered in the node's generated `## Navigation` repo list. |
| `document_store` | no | Binds the project to the MCP server that backs knowledge-graph init (`./mitos connect`). Must name a server in `connections/servers.yaml`, the literal `none`, or a **list** of server names (one connection section and one `connect` candidate per store). An unknown name is refused. |
| `local_path` | no | Map of **machine name → checkout directory**. Each key must be a machine the loader knows. A *relative* value resolves under that machine's `projects_root`; a value starting `~`, `/`, or a drive letter (`D:/…`) is taken as-is. This is how one manifest stays correct on a C:\ box and a D:\ box at once. |
| `exclude_folders` | no | List of folder **names or IDs** to skip during `./mitos connect` staging. Merged with any `exclude_folders` defined on the server in `connections/servers.yaml` (server entries first, then project entries, deduped). |
| `skills` | no | Skills bound to this project's checkout. Each must exist and list a compatible target with `project_surface: true`. Targets choose the directory with `skills.project_subdir`. |
| `prompts` | retired | A manifest's `prompts:` list is retired: prompts never deploy. `compile` reports the list and ignores it (a list naming an unknown prompt compiles too); delete it. |
| `context` | no | Map with the single label `builder` → a partial path (under `registry/…`). Any other label aborts compile, naming the project and the label. The path is the logical `registry/context/projects/<slug>.md`, even for a file in your overlay (`registry/local/context/projects/<slug>.md`), and must resolve to a real partial; a dangling reference aborts compile. The partial must be readable by the `context-tree` audience: its `audience:` lists `context-tree`, or it has none. This prose is what agents read for the project. |
| `context_tree` | no | One subdirectory name. Mounts the whole project tree at `<local_path>/<subdir>/Projects/` inside this project's checkout, on machines without a `context_root`. Must not collide with a repo checkout basename. |

#### Which Identity files a project gets

Without an `identity:` key, a project's `AGENTS.md` carries the standard files: `who-i-am-coding`,
`security` and `comms-style`. With the key, the list is the whole choice. Each listed file goes out whole
and follows every later change to it; no other Identity text does.

```yaml
# registry/local/projects/acme-web.yaml — Acme Web without Communication style
identity: [who-i-am-coding, security]
```

- An empty list (`identity: []`) means no Identity text at all.
- A file written for the personal assistant, such as `who-i-am`, can be listed too. Its text, your email
  and location included, is then in the project's folder, where anyone with the repo can read it.
- When a listed file is renamed or removed, `compile` names the project and the missing file, and the
  rest of the list still goes out.
- The choice covers the `AGENTS.md` in the project's own folder. The project pages inside a context tree
  carry no Identity text, because the assistant that reads them already has yours.

> **Overriding a core project.** Drop a file with the same `slug` into `registry/local/projects/` and
> it replaces the core manifest wholesale (last-layer-wins) — useful for pointing a public example
> project at your own repo without editing tracked files.

### Machine profile — `machines/<name>.yaml`

One file per host. It answers three questions: *what is this box* (`os`), *what gets deployed here*
(`targets`), and *where do things live* (`paths`) — plus an optional `sync` block describing how the
overlay reaches its hub. `machines/` is **shared** across peers (everyone holds everyone's profile),
but each box deploys only its own with `./mitos deploy --machine <name>`.

```yaml
name: windows-main            # unique; this is the `deploy --machine` target
os: windows                   # windows | linux | macos — deploy REFUSES on a host whose OS differs
targets: [claude-code, antigravity, claude-app, context-tree]   # which adapters emit here
document_store: example-server   # optional — the connection(s) THIS box has; gates all MCP wiring
paths:
  projects_root: "C:/Projects"          # base for relative project local_paths
  context_root: "C:/Mitos"              # where the context tree (Projects/ roster + project nodes) lands
  antigravity_config: "~/.gemini/config"
  antigravity_skills: "~/.gemini/config/skills"
  claude_skills_staging: "~/ClaudeSkills"   # where skill .zip bundles are staged for manual upload
  claude_code_skills: "~/.claude/skills"
  claude_code_agents: "~/.claude/agents"
  example-server_env: ".local/example-server.env"   # <server>_env → where a merged MCP env file is written
sync:                                   # optional — consumed only by `mitos sync`, never the compiler
  backend: git                          # git is the only backend (may be omitted)
  git:
    hub: "git@github.com:you/mitos-local.git"   # required when sync is set: the overlay repo's remote
    remote: origin                      # optional (default origin)
    branch: main                        # optional (default main)
    ssh_key: "~/.ssh/mitos"             # optional: a specific private key for an ssh hub
```

| Field | Required | What it does / how it's validated |
|---|---|---|
| `name` | **yes** | Unique host identity and the `./mitos deploy --machine` selector. Two files claiming one name are refused (no silent shadowing). |
| `os` | **yes (in practice)** | `windows` \| `linux` \| `macos` (matched against `sys.platform` — a Mac reports `macos`, not `darwin`). A real `deploy` **refuses** when the host OS doesn't match — rehearse a cross-machine deploy with `--root <dir>` instead. |
| `targets` | **yes** | Which tool adapters emit on this box. Built-in targets are `claude-code`, `codex`, `antigravity`, `claude-app`, and `context-tree`. An unknown target causes Mitos to warn and skip this machine. |
| `paths` | **yes** | Map of named locations the targets write to (see the key list below). Values use **forward slashes** even on Windows — an unescaped `\` shows up as a control character and is rejected with a pointed error. |
| `document_store` | no | The MCP connection(s) this box actually has — a server key from `connections/servers.yaml`, the literal `none`, or a list (same field and validation as a project's). It is the single switch every connection-bound output hangs off: with it unset (the default, and what all shipped templates do) the box gets **no** MCP server merged into any harness config, no generated connection section, and no skill declaring `requires_server:` — so a brand-new machine never receives instructions for tools nobody wired. `deploy` reports each skill it withheld and names this field as the fix. Add it once the server is really running (see [`docs/connectors/`](../docs/connectors/)). |
| `example` | no | `true` marks a shipped *template* profile (skipped by compile once a real machine exists, refused by a real deploy). Must be a bool if present. Your own profiles omit it. |
| `skills` | no | Per-target curation: `skills: {<target>: {include: [...]}}` or `{exclude: [...]}`. Every name must be a known skill, and none may sit in both lists. Refused for `claude-app` (you choose at upload time). The console's **Skills → Permissions** view edits this block. |
| `agents` | no | Which agents land here: `agents: {include: [...]}` or `{exclude: [...]}` — one list for the machine, not per target. |
| `sync` | no | How `./mitos sync` reaches the overlay hub. Git-only: `sync.git.hub` is required whenever the block exists; `remote`, `branch`, `ssh_key` are optional. The compiler validates only its *shape* — it never imports the sync code (the deterministic verbs stay offline). |

**Common `paths` keys** (only the ones a machine's `targets` need have to be present):

Target blocks can declare a `fallback_key` such as `projects_root` and a literal `default`.
Mitos uses them in that order when the primary machine path is unset. See [custom targets](../docs/targets/custom-targets.md).

| Path key | Used by | Points at |
|---|---|---|
| `projects_root` | all | Base directory that relative project `local_path` entries resolve under. |
| `context_root` | context-tree | Root of the context tree (`Projects/AGENTS.md` and `Projects/<Name>/` nodes). A target with `project_agents`, including Codex or Claude Code, can deploy instructions directly to each project's `local_path`. |
| `antigravity_config` | antigravity | Antigravity config dir (`mcp_config.json` + `config.json`). |
| `antigravity_skills` | antigravity | Antigravity's **global** skills dir (`~/.gemini/config/skills/`, per the official Antigravity 2.0 docs). Skills deploy as Agent Skills standard folders (`<name>/SKILL.md` + supporting files). `scope: global` (default) skills targeting `antigravity` deploy here; `scope: project` skills deploy to `<project>/.agents/skills/` (Antigravity's workspace-level location) instead — see [skill scope](../docs/authoring-capabilities.md#skill-scope-global-vs-project). |
| `claude_code_skills` | claude-code | Claude Code's personal/user-level skill dir (`~/.claude/skills/`, [confirmed](https://code.claude.com/docs/en/skills)). `scope: global` (default) skills targeting `claude-code` deploy here; `scope: project` skills deploy only to the projects that bind them instead. |
| `claude_code_agents` | claude-code | Claude Code's personal/user-level agents dir (`~/.claude/agents/`). Subagents authored in `registry/local/agents/<name>.md` deploy here. |
| `codex_home` | codex | Directory containing Codex's `config.toml` and `agents/` directory. Defaults to `~/.codex`. Set this to match a custom `CODEX_HOME`. |
| `codex_skills` | codex | Global skills directory, defaulting to `~/.agents/skills`. Project-bound skills deploy under `<checkout>/.agents/skills`. [Codex setup](../docs/targets/codex.md). |
| `claude_skills_staging` | claude-app | Where skill `.zip` bundles are staged for **manual** upload to claude.ai (Customize > Skills; syncs to web + Desktop). claude-app has no project-scoped surface — it ignores a skill's `scope` and always stages every skill it targets. |
| `claude_desktop_config` | claude-app | Full path to `claude_desktop_config.json`. Set it to wire the MCP servers the machine names in `document_store:` into Desktop — every server, not one (the https-only Connectors UI can't add a LAN/HTTP server). A URL server gets an `npx mcp-remote` bridge — **requires Node.js/npx**; a command server is written as its command. Only `mcpServers.<entry>` is Mitos's; a server you added by hand is kept. Use the `~` form; MSIX installs live under `~/AppData/Local/Packages/<family>/LocalCache/...`. |
| `claude_code_config` | claude-code | Where Claude Code's user-scope config lives. Optional: the default is `~/.claude.json`. Mitos merges every server the machine names in `document_store:` into its `mcpServers` once per machine (so every project opened there lists them, and no checkout gains an `.mcp.json`), owning only `mcpServers.<entry>`. Restart open Claude Code sessions after a connections deploy. |
| `<server>_env` | deploy (connections lane) | Destination for a merged MCP env file, e.g. `example-server_env: ".local/example-server.env"`. Secrets are merged in here at deploy time, never committed. |

#### Workstation vs Context-tree: two claude-code deploy modes

The `claude-code` target behaves differently depending on whether `context-tree` is also in the machine's `targets`:

| Machine type | `targets` includes | Project AGENTS.md lands at | Repo clones into |
|---|---|---|---|
| **Workstation** | `claude-code` (no `context-tree`) | `<local_path>/AGENTS.md` — the project's Identity texts, the builder prose and the full document map inline, no companion details file | Nowhere — your checkout at `local_path` is never cloned or pulled |
| **Context-tree** | `claude-code` + `context-tree`, with `context_root` set | `<context_root>/Projects/<Name>/AGENTS.md` — lightweight title index, full details in `AGENTS_DETAILS.md` | `<context_root>/Projects/<Name>/<repo_basename>/` |

On a **workstation machine**, deploy writes two files into every project's folder (each project with a `local_path` on that machine, with or without a knowledge graph `registry/local/graph/<slug>.jsonld`):

- **`<local_path>/AGENTS.md`** — three parts in order. First the Identity texts: `who-i-am-coding.md`, then security and communication style, or exactly the files the project lists under [`identity:`](#which-identity-files-a-project-gets). The personal persona and the operating rules are `assistant`-role and land here only when the project lists them. Then the project's context prose (from `context.builder` in the manifest, resolved under the `context-tree` audience). Then the generated document index, headed by the bound store's stable label `<Name> (`key`)` — `<Name>` is the part of the server's `description` in `connections/servers.yaml` before ` — ` (falls back to "<project name> — Documents" when no store is set) — with one concise line per document (title, document ID, modified date, plus description and tags when present), grouped by effort, or "No documents mapped yet" when the project has no graph. No URLs — the document store resolves by ID. Each part is `protect`-policy where it is authored (hand-edits drift-capture to inbox and adopt back to their own partial); the generated blocks are silently regenerated every deploy.
- **`<local_path>/CLAUDE.md`** — a thin `@AGENTS.md` pointer so Claude Code auto-loads the file above. It is written in every project folder, including the Mitos checkout, whose own tracked `AGENTS.md` (compiled from `mitos-repo.md`) the pointer names — the deploy writes no `AGENTS.md` there. Where this machine's `context-tree` target already plans a folder's `AGENTS.md`, claude-code adds only the pointer.

A workstation machine does **not** need `context_root`. The `local_path` in the project manifest is what activates this for each project.

The context partial's `audience` does **not** need to include `claude-code` — the workstation deploy reads the partial under the `context-tree` audience (the same one the context tree uses), so a partial with `audience: [context-tree]` is visible in both places without any frontmatter change.

### MCP server definitions — `connections/servers.yaml`

Servers are external **tools**, not registry content, so they live in `connections/` on their own
deploy lane. **Core ships none**: you define yours in `registry/local/connections/servers.yaml` (the
overlay, which is why this file appears in the overlay map above), starting from
[`connections/servers.example.yaml`](../connections/servers.example.yaml), which shows every setting.
The canonical contract for each server's env/credentials/transport is its **upstream repo** (the
`repo:` field) — consult that upstream README before adding keys; don't invent them.

```yaml
servers:
  example-server:                        # the server key — referenced by a project's document_store
    description: Example server — a document store.
    repo: https://example.test/org/example-mcp-server   # upstream config contract
    setup_docs: docs/connectors/custom-servers.md
    transport: streamable-http
    url: http://localhost:9100/mcp       # default endpoint
    urls:                                # optional per-machine overrides (e.g. reach it over the LAN)
      linux-box: http://192.168.1.20:9100/mcp
    hosted_on: [linux-box]               # machines that actually run this server (must exist)
    env_template: connections/env/example-server.env.example   # optional tracked template
    env_local: .local/example-server.env # the secrets file (gitignored)
    graph_enum:                          # optional: lets the generic `mcp` connector enumerate docs
      list_tool: list_documents          # required when graph_enum is present
      query_arg: query                   # the tool arg that carries a folder/name scope
      fields:                            # map the tool's fields → the lean graph shape
        id: id                           # `id` and `name` are required
        name: name
        dateModified: modifiedTime
        webUrl: url
    tools:                               # categorized inventory of the server's MCP tools
      documents: [list_documents, read_document, …]
```

| Field | Required | What it does / how it's validated |
|---|---|---|
| *(server key)* | **yes** | The map key (e.g. `example-server`) is the server's name — what a project's `document_store` points at. |
| `repo` | recommended | Upstream project that **defines the config contract**. The source of truth for which env vars and credential files exist. |
| `setup_docs` | recommended | Path to the connector's setup guide under `docs/connectors/`. |
| `transport`, `url` | recommended | How the server speaks and its default endpoint. A server is reached by `url` **or** started from a `command` — exactly one of the two is required. |
| `command`, `args` | no | A local MCP server's executable and argument list. Claude Code, Codex, Claude Desktop, and Antigravity use this command to start the server. |
| `alias` | no | The server's entry name in the harness config. Defaults to the server key. Use letters, digits, hyphens and underscores. Each alias must be unique among the servers listed in a machine's `document_store:`. A harness target's whole-file `mcp.json` uses the server key. |
| `urls` | no | Per-machine URL overrides — keys must be known machines. Lets one host reach a server running on another (e.g. over the LAN). |
| `hosted_on` | no | Machines that run the server — must be known machines. |
| `env_template` / `env_local` | no | The tracked `*.env.example` and the gitignored values file. Only the template is committed (invariant #6). `env_local` (default `.local/<server key>.env`) is the file of `KEY=VALUE` secrets that `headers` and `env` reference by `${NAME}`. |
| `headers` | no | A URL server's request headers, a mapping of strings. A value may reference a secret as `${NAME}` (`Authorization: "Bearer ${EXAMPLE_API_TOKEN}"`): a deploy replaces it with the `NAME` value from the server's `env_local` file in Claude Code's and Antigravity's `headers`, and in Claude Desktop through the bridge's environment (the `--header` argument names a variable; the value sits in the entry's `env`). **Omit it for a server that signs in through OAuth** — it is wired with no secret and the harness runs the sign-in. Two header names that sanitize to one variable (`X-Api` and `X_Api`) are refused. |
| `env` | no | A command server's environment, a mapping of strings, with the same `${NAME}` references. A deploy gives each harness the resolved values. `${NAME}` is expanded only inside `headers` and `env` values — never in `url`, `command` or `args`. |
| `graph_enum` | no | Teaches the backend-agnostic `mcp` connector how to enumerate this store for knowledge-graph init. When present, `list_tool` is required and `fields` **must** map both `id` and `name`. A store *without* `graph_enum` stops `./mitos connect` with an error, unless it names a built-in backend (`local`, `mock`). When the server defines secret `headers`, `connect` sends them from `.local/<server>.env`. |
| `tools` | no | Categorized inventory of the server's MCP tools — documentation/reference for what the server exposes. |

## Everything here is optional

You commit **only what you personalize.** `./mitos init` pre-creates the `identity/`, `context/`,
`projects/`, `graph/`, and `skills/` trees, but they can sit empty until you fill them. A perfectly
valid minimal overlay is just:

```
registry/local/
├── identity/who-i-am.md         ← your name + form of address
└── machines/<this-host>.yaml    ← this box's profile + sync block
```

Anything you don't override falls through to the public core defaults.

## What is *not* in this repo

The overlay repo is intentionally narrow — two things stay out of it:

- **The public core.** `registry/identity/`, `registry/skills/`, … (the neutral defaults and the
  compiler) live in the **main Mitos repo**, which you update with a plain `git pull`. The overlay
  repo carries *only* `registry/local/`.
- **Secrets.** Real credentials and env values live in `.local/` (gitignored, per-machine) —
  for an MCP server, `.local/<server key>.env` holds the `NAME=value` pairs its `headers` and `env`
  reference as `${NAME}`. They are merged in at deploy time (and read by `./mitos connect`) —
  **never** committed, never synced, never present at compile (invariant #6). If a server needs a
  secret the machine's `.local/` file lacks, the deploy names the server and the secret and leaves
  that server unwired; nothing is written for it. Only `*.env.example` *templates* are tracked.

Proposals captured by your tools land in `registry/local/inbox/` (inside the overlay), which travels directly with your overlay repository so you can review them on any machine.

So the worst case if this repo leaked is your overlay prose and machine layout — no keys, no tokens.

## Getting your overlay onto a machine

`./mitos init` sets up `registry/local/` and offers three paths — and **none of them
ever overwrite a file you already have**, so it's safe to run over existing data:

| You have… | Pick | What happens |
|---|---|---|
| Nothing yet | **[1] Scaffold a fresh one** | Seeds a starter overlay from your name. If some files already exist, only the *missing* pieces are added. |
| An overlay on a **hub** (another machine's `mitos-local`) | **[2] Pull from a git hub** | Clones your real files into `registry/local/` (wraps `./mitos sync clone`), installs the auto-deploy hook, and captures this machine's sync config. **Your existing files come down as-is — nothing is generated.** |
| Custom files **already in `registry/local/`** | **[3] Use them as-is** | Finishes the install around your files untouched, and optionally publishes them to a hub (wraps `./mitos sync init`). |

So a returning machine pulls your established overlay rather than starting from a blank skeleton,
and a machine where you've hand-placed files keeps every one of them.

## Changing your overlay after init

The overlay is a plain, git-tracked folder of files, so changing it means one of a few things
depending on *what* you're changing. Most changes are just edits to the files mapped in
[Config-file reference](#config-file-reference) above, schema-validated on the next `compile`.
To remove a project, use **Permanently Delete Project** in the console instead of deleting its files by hand:
a graph without its manifest stops every load.
To pull the latest core and overlay and deploy in one unattended step, use
`./mitos update --machine <name>` (see the table below).

**Re-run `./mitos init` — it's safe and idempotent.** Running it again over an existing overlay
**never overwrites a file you already have**; it only fills in *missing* pieces. Use it to pick up a
scaffold tree you skipped the first time, or to configure a machine target you didn't add. It is the one
"update" path that's a guided prompt rather than a file edit.

**Dedicated verbs for the structured additions:**

| Want to… | Command |
|---|---|
| Add a new project manifest (Stage 1 of graph init) | `./mitos project add <slug> [--name … --document-store … --context]` (`--context` also writes `registry/local/context/projects/<slug>.md` from the shipped starter and binds it under `builder`; it refuses, writing nothing, when that file exists) |
| Bind a document store / build the knowledge graph | `./mitos connect --project <slug>` |
| Pull, push or commit the overlay across machines | `./mitos sync --machine <name> [all \| pull [--no-deploy] \| push \| commit --message <msg> \| refresh \| status [--json]] [--root <dir>]` (default `all`: pull → deploy → push; `pull --no-deploy` and `commit` are what the console's Pull and Commit run); set up with `init`/`clone --hub <url>` |
| Pull core + overlay and deploy, unattended (never forces, prunes or pushes) | `./mitos update --machine <name> [--dry-run] [--json]` |
| List the available workspace connectors | `./mitos connectors` |

**Everything else is a direct file edit.** There is intentionally no CLI for editing an identity
persona, adding a skill or agent, tweaking a machine profile, or overriding a core project — you
edit the file under `registry/local/` and recompile. To **override** a core file, place a file with
the same logical name (same partial path / skill name / agent name / project slug / machine name);
last-layer-wins replaces the core entry. To **add** something new, use a new name. Then:

```bash
./mitos compile                          # schema-validates your edits (fails loudly)
./mitos deploy --machine <name> --dry-run  # read the plan before deploying for real
```

**The `review` console is the other update surface.** `./mitos review` accepts
inbox candidates into the registry and edits the knowledge graph through a localhost UI — it writes
to the working tree, so your overlay edits land as ordinary file changes. Its header's **Pull** and
**Commit** sync the overlay with its hub for you (`./mitos sync pull --no-deploy`, `./mitos sync commit`),
or you commit and run `./mitos sync` yourself.

## How a machine carries it across hosts

`machines/` is **shared** — every peer holds every machine's profile — but a given box deploys only
its own (`./mitos deploy --machine <its-name>`). The one file a peer genuinely *owns* is its own
`machines/<name>.yaml`; everything else is common. That is why conflicts are rare: peers edit
different files.

Setup, day-to-day sync, and the auto-deploy hook are all covered in
[`lan-sync.md`](../docs/lan-sync.md). In short: `./mitos sync --machine <host> init --hub <url>` turns
`registry/local/` into this repo on your first machine, and `… clone --hub <url>` onboards the
rest.
