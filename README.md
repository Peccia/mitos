<p align="center"><img src="docs/assets/mitos_logo.png" alt="Mitos — Human Agentic Harness" width="360"></p>

# Mitos

> **Mitos** *(MEE-tohs)* — a human-agentic harness. Named after the Greek word **μίτος**, the thread Ariadne gave Theseus to find his way back out of the labyrinth. Your agents work the maze; Mitos is the thread that keeps them anchored to *your* knowledge, your tools, and your judgment.

### ⚡ Mitos in 60 seconds

You use more than one coding harness, and each one wants its context in its own format. So you
write the same project background into a `CLAUDE.md`, an `AGENTS.md` and a chat window, and
three days later they disagree.

Mitos keeps one copy and compiles it into all of them.

* **Write it once.** Your skills, prompt playbooks, project background and personal details live
  as plain Markdown and YAML under `registry/local/`, your private overlay; Mitos's own defaults
  stay in `registry/`.
* **Every harness gets it.** One `deploy` writes the native format each tool expects — Claude
  Code, Antigravity (IDE & CLI), and the Claude app (web + Desktop) — on every machine you own.
* **Edits find their way home.** When you or a tool improves a deployed file in place, Mitos
  notices, captures the change into a review queue (`registry/local/inbox/`), and folds it back into the
  registry once you accept it. Nothing is silently overwritten and nothing is silently kept.
* **Your documents, indexed.** Point Mitos at a project's folder in your document store (any MCP
  server — the standard way a tool reaches an outside service) and it builds a map of
  what is in there, which every harness then reads as ordinary context.

The registry is your **single source of truth**: the accumulated, compounding asset of *your* agent capabilities. Execution engines are rented — when a better tool ships, you write one adapter, not a migration.

```mermaid
flowchart TB
    subgraph MOAT["🧵 Your knowledge — single source of truth (registry/local/ over registry/ core)"]
        direction LR
        SKILLS["Skills"]
        PROMPTS["Personas / Prompts"]
        GRAPH["RDF knowledge graph<br/>(schema.org index of your docs)"]
    end

    MOAT --> COMPILE{{"build/compile.py<br/>the compiler"}}

    COMPILE --> CC["Claude Code"]
    COMPILE --> AG["Antigravity"]
    COMPILE --> CA2["Claude app"]

    CC --> HARNESS["Every harness you use<br/>same context, native format"]
    AG --> HARNESS
    CA2 --> HARNESS

    subgraph WS["Your workspace (via connectors)"]
        direction LR
        GM["Gmail"]
        DR["Documents"]
        CA["Calendar"]
        TK["Tasks"]
    end
    GRAPH -. "indexes the live docs" .-> WS
    HARNESS -. "reads / acts on" .-> WS
```

## What stays public, what stays yours

Mitos ships a **generic public core** — the engine, a neutral default identity, and example projects and skills. Everything personal lives in a **gitignored overlay** at `registry/local/`, loaded *on top of* the core with a documented **last-layer-wins** rule. The same repo is safe to fork in the open without leaking a single private detail.

```mermaid
flowchart LR
    CORE["registry/ — public core, git-tracked<br/>generic defaults + templates"] --> LOAD["Loader"]
    LOCAL["registry/local/ — gitignored<br/>your identity, projects, graph, machines, secrets"] --> LOAD
    LOAD -->|"last-layer-wins:<br/>local replaces, adds, core remains"| MERGED["Merged registry"] --> COMPILE["Compiler"]
```

A local file with the same logical name as a core file **replaces** it; new local files are **added**; untouched core files **remain**. Run `./mitos init` to set up your overlay — it offers three paths and **never overwrites files you already have**:

1. **Scaffold a fresh one** — your name, which harnesses this box runs, and (optionally) a
   document store to connect.
2. **Pull one you already keep on a git hub** — onboard a second machine from your
   `mitos-local` repo (clones your real files instead of generating new ones).
3. **Use files already in `registry/local/`** — finish the install around custom data you
   brought yourself, and optionally publish it to a hub.

Keep your private machine profiles, identity, and projects under `registry/local/`, never in the public tree. To move that overlay across *your own* machines, `./mitos sync` keeps it in a git repo synced to a hub you choose — a server you host or a private GitHub repo — see [`docs/lan-sync.md`](docs/lan-sync.md).

## Quick start

Get started in 5 steps. Mitos requires **Python 3.11+** and **Git**. 

Steps 1-2 run the project's virtualenv interpreter directly to avoid system conflicts. From
step 3 on, the repo-root `mitos` shim does that for you: it finds `build/.venv`'s interpreter
and routes the verb to the right script, so nothing needs activating and there is one command
to remember.

### Linux / macOS

On Debian/Ubuntu, ensure `python3-venv` is installed: `sudo apt update && sudo apt install -y python3 python3-venv git`.

```bash
# Step 1: Clone the repository and navigate into it
git clone https://github.com/Peccia/mitos.git && cd mitos

# Step 2: Create a virtual environment and install requirements
python3 -m venv build/.venv
build/.venv/bin/python -m pip install -r build/requirements.txt

# Step 3: Initialize your private overlay and machine profile (e.g. named 'my-machine')
./mitos init

# Step 4: Compile and preview your first dry-run deployment (writes nothing)
./mitos compile
./mitos deploy --machine my-machine --dry-run

# Step 5: Launch the Operator Console to review and manage your registry
./mitos review
```

### Windows (PowerShell)

If PowerShell script execution is restricted, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

```powershell
# Step 1: Clone the repository and navigate into it
git clone https://github.com/Peccia/mitos.git; cd mitos

# Step 2: Create a virtual environment and install requirements
python -m venv build/.venv
build/.venv/Scripts/python.exe -m pip install -r build/requirements.txt

# Step 3: Initialize your private overlay and machine profile (e.g. named 'my-machine')
.\mitos init

# Step 4: Compile and preview your first dry-run deployment (writes nothing)
.\mitos compile
.\mitos deploy --machine my-machine --dry-run

# Step 5: Launch the Operator Console to review and manage your registry
.\mitos review
```

> [!NOTE]
> The compiler validates machine profiles against your host OS before writing files. Rehearse any cross-machine deployments safely using the `--root <dir>` flag to write into a sandbox directory.
>
> For every other way to run Mitos — invoking the virtualenv interpreter directly or putting `mitos` on your `PATH` — see [Running Mitos](#running-mitos).

> [!TIP]
> **Staying up to date.** When you run `./mitos init` or `./mitos sync`, Mitos checks whether
> your compiler (`build/`) is behind the official repo and prints a notice if so. Update with
> `git pull origin main`. Your private overlay (`registry/local/`) is gitignored, so pulling never
> touches your own data. To silence the check for `./mitos sync` on a machine, set
> `compiler_sync: false` in that machine profile's `sync:` block.

For indexing documents and setting up external document stores (any MCP server), see the **[Knowledge Graph & Connectors Guide](docs/connectors/README.md)**.


## Choosing your setup

`./mitos init` asks which harnesses this box runs and writes
`registry/local/machines/<name>.yaml` for you — the file that actually decides what `deploy`
materializes.

| `targets:` | What deploys |
|---|---|
| `claude-code` | Per-project `CLAUDE.md` + `AGENTS.md`, skills in `.claude/skills/`, and the machine's MCP servers in `~/.claude.json`. |
| `antigravity` | MCP wiring and global or project-scoped skills. Covers Antigravity IDE and CLI. Antigravity reads the `AGENTS.md` that `claude-code` or `context-tree` deploys; this target writes none. |
| `claude-app` | Skill `.zip`s staged for upload to your claude.ai account, plus an `npx mcp-remote` bridge for each MCP server on Claude Desktop. |
| `context-tree` | A project tree: `Projects/AGENTS.md` (the roster) plus one folder per project with its documents and repos, readable by any harness. |

The harness question is a multi-select: each target has its own deploy paths, so any non-empty
subset is a legal machine (Antigravity alone, Claude Desktop alone, all three). The `paths:`
block is derived from whatever you pick. Two combinations ship as copyable templates — copy one
into `registry/local/machines/` and rename it:
[`example-workstation.yaml`](machines/example-workstation.yaml) (`[claude-code]`) and
[`example-windows-secondary.yaml`](machines/example-windows-secondary.yaml) (all three).

**Connections are asked for, never assumed.** Core ships no MCP server. Init lists the
servers you have defined in `registry/local/connections/servers.yaml` (none on a fresh clone,
so **None** is the only choice, and the default), and writes `document_store:` only if you
name one. That field is the single signal every connection-bound output is gated on: without
it a machine gets no MCP server wired into its harness configs and no connection-bound skill
(a skill that declares `requires_server:` stays off any box that never wired that server).
`deploy` names what it withheld and why. Define your server first
([`docs/connectors/`](docs/connectors/), starting from
[`connections/servers.example.yaml`](connections/servers.example.yaml)), then add
`document_store: <server>` to your machine profile; the wiring appears in Claude Code, Claude
Desktop and Antigravity on the next deploy. See
[connection-bound skills](docs/authoring-capabilities.md#connection-bound-skills-requires_server).

**Skills are authored once and deployed to the harnesses you choose.** Core ships one example
skill (`example-mcp-connection`, project-scoped and bound by no manifest, so it deploys
nowhere until you bind it); the skills lane is for *your* content: author one at
`registry/local/skills/<name>/SKILL.md` in your gitignored overlay, or from the console's
**Skills** tab (`./mitos review` → **+ New skill**), which lands it
in the same place through the inbox. Set its `targets:` to the harnesses you picked, and
`scope:` to `global` (every project on the machine) or `project` (only the projects naming
it). See [How skills reach a tool](#how-skills-reach-a-tool) and
[`docs/authoring-capabilities.md`](docs/authoring-capabilities.md).


## Make it yours

`./mitos init` automatically creates your overlay identity and your personal machine profile at
`registry/local/machines/<name>.yaml`.

To customize your machine paths or add new machines to your fleet:

1. Open `registry/local/machines/<name>.yaml` and point `paths:` at your real workspace directories.
2. If you sync across multiple machines, add a `sync:` block (see [`docs/lan-sync.md`](docs/lan-sync.md)). For field-by-field explanations of machine profiles, project manifests, and server definitions, see the **[overlay configuration reference](registry/README.md)**.
3. Compile and deploy your machine:

   ```bash
   ./mitos compile
   ./mitos deploy --machine <name>
   ```

Once your overlay defines a real machine profile, `compile` automatically **skips the `example-*`
templates** (and a real `deploy` of an example template is refused) — so you only ever build and deploy
your own configured machines.

Your console's look is part of your overlay too: the **Appearance** panel and the **Dark/Light** toggle
in the console header save a `console:` block in `registry/local/user.yaml` (`theme`, a per-theme
`appearance` of border colour, border strength and the four accent colours, and your saved Skills
filters). It sits beside your identity keys, is read leniently (a bad value is a warning, never a failed
load) and is presentation only: it is never a template token and never reaches a deployed file.

Similarly, the shipped `example-project` is a sample project manifest (`example: true`). It renders on a fresh clone for the Quick Start, but automatically **steps aside** as soon as you define your own local overlay projects under `registry/local/projects/`. This prevents sample projects from polluting your fleet's rosters, graphs, and context trees.


## Core concepts

| Term | What it is |
|---|---|
| **registry/** | The public core Mitos ships — generic defaults, examples, and templates. You don't edit it; put your own files in `registry/local/`. |
| **Prompt** | A reusable text asset in `registry/local/prompts/<name>.md` with no targets and no deployment. It exists to be used from the **Prompt Library** tab of the console (copy it, fill its placeholders, paste it into a chat or harness). A skill is the deployable counterpart. |
| **Skill resources** | A skill's supporting files — `registry/local/skills/<name>/examples/` (expected-output samples) and `.../scripts/` (executables Claude can run) — auto-discovered, deployed alongside `SKILL.md`, and bundled into claude.ai zips. Each file adopts/harvests back to its own path, never `SKILL.md`. |
| **registry/local/** | Your gitignored overlay — the place for your own identity, context, skills, agents, prompts, projects, graph, machines, and server definitions, loaded on top of the public core. Field-by-field reference: [`registry/README.md`](registry/README.md). |
| **connections/** | Core ships the example (`connections/servers.example.yaml`) and env templates; your own server definitions live in `registry/local/connections/servers.yaml`. Wiring, not content — it deploys on its own `--lane connections`. |
| **target** | An adapter: how one tool consumes the registry — what to emit and where. Core ships adapters under `targets/`, and your own live at `registry/local/targets/<name>.yaml`. |
| **machine** | A host profile: which targets land there, and the path keys telling each target where to write. `machines/` holds the shipped `example-*` templates; yours live at `registry/local/machines/<name>.yaml`. One machine can carry any mix of the coding harnesses. |
| **drift policy** | Per-file rule for edits to deployed copies: `protect` (deploy blocks to prevent overwriting), `harvest` (captured into `inbox/` as a review proposal), or `generated` (regenerated each deploy from the graph). Full mechanics: [managing-state.md](docs/managing-state.md). |
| **registry/local/inbox/** *(written `inbox/` in these docs)* | The human review queue. Proposals from self-improving tools land here as candidates; **only you** approve and merge them via the operator console. |
| **Project tree** | The `context-tree` target's output, mounted at a machine's `context_root` or inside one project by its `context_tree:` — the roster `Projects/AGENTS.md` and one `Projects/<Name>/` node per project. Prose is `drift_policy: protect`, so edits you make in place reconcile back via `adopt`; the generated parts (roster, repo list, document index, `AGENTS_DETAILS.md`) are rebuilt from the project's knowledge graph on every deploy. |
| **context_tree** | *(project mount, project-wide)* An optional field on a project manifest — `context_tree: <subdir>` — that mounts the project tree (`Projects/AGENTS.md`, the project roster, and one `<Name>/AGENTS.md` per project) at `<local_path>/<subdir>/Projects/` inside that one project's checkout. It lets a coding harness like Antigravity work against a single project with an editable context tree rather than a flat `AGENTS.md`. |
| **context_root** | *(machine-wide)* A path key in your machine profile (`registry/local/machines/<name>.yaml`) where the `context-tree` target deploys the project tree at `<context_root>/Projects/` — the roster `AGENTS.md` plus one `<Name>/AGENTS.md` and `AGENTS_DETAILS.md` per project — and where project repos are cloned beside each node. |
| **project checkouts** | Deployed files at each project's `local_path` directory. Every project folder on a **Claude Code** machine gets an `AGENTS.md` and a `CLAUDE.md` whose only line, `@AGENTS.md`, points to it. The `AGENTS.md` opens with the coding persona, then the project's `context.builder` prose, then the generated `## Navigation` roster and the document map from the knowledge graph (an empty map when it has none). The Mitos checkout itself holds its own tracked `AGENTS.md`, so it gets the pointer alone, and where the `context-tree` target already writes a folder's `AGENTS.md` it adds the pointer only. |

**Harness roles.** Every target feeds one kind of agent, declared as `role:` in its spec: `assistant`
for a personal-assistant harness (the context tree, claude.ai) and `coding` for a coding harness (Claude
Code, Antigravity). An identity partial's `audience:` names roles as well as targets. `who-i-am.md`
(`[assistant]`, with your email and location) and `operating-rules.md` reach an assistant harness only,
while `who-i-am-coding.md` (`[coding]`, no personal facts) is the persona a coding harness reads, and
`security.md` and `comms-style.md` serve both. The folder decides: a file written into a project's
`local_path` always reads identity as `coding`, so your personal details never land in a repo you
commit. A target of your own that lists `identity/` partials in its `sources:` must declare `role:`.

### Project manifest

A project is one YAML file, `registry/local/projects/<slug>.yaml`. The slug is the file's name.
`./mitos project add <slug>` scaffolds one, and the shipped
[`registry/projects/example-project.yaml`](registry/projects/example-project.yaml) shows every field.
This is the smallest manifest that compiles, bound to its context file:

```yaml
# registry/local/projects/acme-web.yaml
name: Acme Web
slug: acme-web
description: one-line summary shown on the generated Project Roster
document_store: none
local_path:
  my-pc: acme-web
context:
  builder: registry/context/projects/acme-web.md
```

| Field | What it holds |
|---|---|
| `slug` | Required. The project's unique key; keep it equal to the file name. |
| `name` | The display name used in rosters and the console. |
| `description` | One line shown beside the project on the generated roster. |
| `aliases` | Other names the project goes by, shown on roster lines. |
| `example` | `true` marks a shipped sample that steps aside once you add your own projects. |
| `hidden` | `true` keeps a finished or parked project out of every deployed tree. |
| `repo` | A git URL, or a list of them. A machine with a context tree clones each one beside the project's page. |
| `repo_notes` | One line per repo, keyed by the repo's folder name, shown in the project's page. |
| `repo_branches` | The branch to clone and fast-forward per repo, keyed by folder name. |
| `repo_ssh_keys` | The SSH key to clone and pull each repo with, keyed by folder name. |
| `document_store` | The MCP server that holds the project's documents (a server key from your `registry/local/connections/servers.yaml`, a list of names, or `none`). |
| `exclude_folders` | Folder names or ids that `./mitos connect` skips. |
| `local_path` | One folder per machine, keyed by machine name. A relative folder resolves under that machine's `projects_root`. |
| `context` | The project's context file, under the one label `builder`. Any other label is refused. |
| `skills` | Skills bound to this project's checkout. |
| `context_tree` | A folder name that mounts the project tree inside the project's checkout. |

Two rules for the context file. In the manifest it keeps its logical path,
`registry/context/projects/<slug>.md`, even when the file lives in your overlay at
`registry/local/context/projects/<slug>.md`. And its frontmatter `audience:` must list
`context-tree` (or be absent), or the project's page deploys empty. Validation rules for every
field are in the [overlay configuration reference](registry/README.md#project-manifest--projectsslugyaml).

## How skills reach a tool

A skill reaching a given tool is governed by **two independent axes** — keeping them separate is
the thing most worth understanding up front:

| Axis | Question it answers | Where you set it |
|---|---|---|
| **Compatibility** | *Can* this skill run on tool X? | the skill's own `targets:` frontmatter |
| **Scope** | Does it deploy everywhere, or only to specific projects? | the skill's own `scope: global \| project` frontmatter (default `global`) |

**Why only Claude Code and Antigravity need the second axis:** claude.ai has one *global* skills
location only — a skill targeting it is simply available everywhere on your account, with no
scoping possible, so one axis (compatibility) is enough there and `scope` is ignored. Claude
Code and Antigravity each offer **two** surfaces — a personal/global directory
(`~/.claude/skills/`, `~/.gemini/config/skills/`) and a per-project one
(`<checkout>/.claude/skills/`, `<checkout>/.agents/skills/`) — so a skill's `scope` picks which one
it lands in on those two tools.

`scope: project` skills reach a project's checkout via that project manifest's `skills:` list —
**the skill must also list `claude-code` or `antigravity`** (whichever has the project-scoped
surface you want) in its own `targets:`. The manifest decides *which projects*; the skill decides
*which tools*. A skill that targets neither of those two has no project-scoped surface to land on,
so it never appears in a project manifest — binding it there is a category error the compiler
rejects. Full mechanics: [authoring-capabilities.md](docs/authoring-capabilities.md#skill-scope-global-vs-project).

**claude.ai is a menu, not a deploy target.** `deploy` stages one zip per compatible skill and a
human uploads the ones they want, so it takes no `include:`/`exclude:` curation (a curation block
for it on a machine profile is refused) and never reports a `scope: project` skill as leaking —
a staged zip is inert until someone chooses it. Its `requires_server:` gate still applies.

Optionally, a machine can *curate* the compatible set it receives with
`skills: {<target>: {include: [...]}}` (or `exclude:`) in its `registry/local/machines/<name>.yaml` — never in a
target file, which the loader refuses. The console's **Skills → Permissions** view edits
it for you. Full field details: the `skills` row in the
[overlay configuration reference](registry/README.md#machine-profile--machinesnameyaml).

## Personal context tree

A personal context tree (`targets/context-tree.yaml`) compiles your identity, project rosters, and knowledge graph into a unified directory tree on your machine (specified by `paths.context_root`).

- **Unified navigation:** Harnesses like Claude Code or Antigravity can read a single roster `AGENTS.md` (`Projects/AGENTS.md`) that maps all active projects.
- **Project nodes:** Each project gets a clean, generated `Projects/<Name>/AGENTS.md` containing its knowledge graph documents and repo roster.
- **Decoupled from harnesses:** The tree is standard Markdown files on disk, readable by any CLI, IDE, or agent harness. See [`docs/context-tree.md`](docs/context-tree.md).

## Project roster target block

A target (typically one in your overlay) can carry a `project_roster:` block. It deploys one generated file that names the real folder of every project that has a `local_path` on that machine: the same projects the `claude-code` target writes a project `AGENTS.md` into. A downstream tool can then find every checkout from that one file.

```yaml
project_roster:
  deploy_to_key: sdlc_root      # the machine `paths:` key the file lands in (required)
  filename: AGENTS.md           # default
  title: Projects               # the H1; default "Projects"
  drift_policy: generated       # protect | harvest | generated; default generated
```

Each line reads `` - `<folder>/` (<slug>) — <description> ``. A folder under the `deploy_to_key` root is written relative to it (a folder name with a space is kept as is); a folder elsewhere is written absolute. A machine deploying the target must set `paths.<deploy_to_key>`. The context tree's own roster names each project folder beside its root file (`` - `<Name>/` ``).

## Agents

Mitos lets you author custom subagents in `registry/local/agents/<name>.md` (core ships none) and deploy them natively to harnesses that support custom agents (such as Claude Code at `~/.claude/agents/<name>.md`).

Each agent file declares:
- `name:` and `description:` describing the agent's role.
- `targets:` listing which harnesses receive the agent (e.g. `[claude-code]`).
- `skills:` the list of skills available to that agent (must deploy to the same target).
- Harness-specific configuration blocks (e.g. `claude-code: { model: sonnet }`).
- A prompt body defining the agent's persona and instructions.

## Your first loop

The daily rhythm Mitos is built around: **author once → deploy → a tool refines its copy →
harvest the change back**. Here it is end to end, assuming you've defined a real machine `my-pc`
with the `claude-code` target (see [Make it yours](#make-it-yours)).

**1. Author a capability.** Add a skill to your overlay — a folder holding a `SKILL.md` whose
frontmatter names the tools it's for:

```yaml
# registry/local/skills/release-notes/SKILL.md
---
name: release-notes
description: "Draft release notes from the git log"
targets: [claude-code, antigravity]
scope: project               # only the projects that bind it (global is the default)
---
# ...your instructions...
```

**2. Bind it to a project.** Add the skill to that project's `skills:` list so its Claude Code
checkout receives it (compatibility + binding — see
[How skills reach a tool](#how-skills-reach-a-tool)):

```yaml
# registry/local/projects/acme.yaml
skills: [release-notes]
```

**3. Compile and preview.** Schema validation is the first test; `--dry-run` prints the plan
without writing a byte:

```bash
./mitos compile
./mitos deploy --machine my-pc --dry-run
```

**4. Deploy for real.** The skill lands at `<acme-checkout>/.claude/skills/release-notes/SKILL.md`,
and Claude Code can use it:

```bash
./mitos deploy --machine my-pc
```

**5. A tool refines its own copy.** While working, you or the agent improve that deployed
`SKILL.md` in place. See the divergence any time with the three-way report:

```bash
./mitos diff --machine my-pc
```

Because the skill's drift policy is `harvest`, the next `deploy` **captures** that edit into
`inbox/` as a proposal instead of overwriting it.

**6. Fold it back into your single source of truth.** Accept the proposal in the console (or pull one file straight
back with `adopt`):

```bash
./mitos review     # accept the candidate in the Inbox tab
# or: ./mitos adopt <path-to-the-edited-file>
```

The edit flows back into `registry/local/skills/release-notes/SKILL.md` — your authored source now
reflects what the tool learned, and the next deploy carries it to **every** machine. Nothing was
committed without you; the registry stayed the single source of truth. Every drift, conflict, and
orphan case is mapped in [Managing state & drift](docs/managing-state.md).

## The knowledge graph + connectors

Mitos keeps a **lean [schema.org](https://schema.org/) index** of where each project's
authoritative documents live — `Project`, `DigitalDocument` (and `ImageObject` for a picture), keyed by document ID,
storing references and short descriptions, never document bodies. It routes an agent to the
*correct, current* document instead of letting it guess. Each document may carry an optional
`additionalType` — a friendly kind (`spreadsheet`, `document`, `pdf`, …) captured from the
store's MIME type at enumeration — rendered beside the modified date in the deployed doc
lines so the agent picks the right tool (sheets vs docs) before touching the store. Absent
on older graphs, and everything still renders — the field is omit-when-absent like `url`
and `keywords`. PNG/JPEG/GIF/WebP files collapse to the kind `image` and serialize as a
`schema:ImageObject` node (no `additionalType`) — a reference and a description, never the
image bytes; the deployed doc lines then tell the harness to open such an entry as an image.

A Work item (`CreativeWork`) carries one `peccia:goal`, or two or more numbered goal nodes
(`creativework/<id>/goal/<k>`); a document may belong to a goal, and removing a goal returns its
documents to the Work item. A proposal that sends `goal` to a multi-goal Work item is refused:
send `goals: []` with it to collapse to one goal.

You map documents into the graph through **one human-gated valve** — a `kind: graph` candidate
in `inbox/` that you accept in the console. Building it is **three independent stages**, so the
document store is set up once and reused, never coupled to scaffolding.

> **First, know your servers.** A "document store" is one of the MCP servers you define in
> `registry/local/connections/servers.yaml` (core ships none;
> [`connections/servers.example.yaml`](connections/servers.example.yaml) shows every setting).
> Its **name is the top-level key under `servers:`** in that file. That exact name is what you
> put in a project's `document_store:`. (Note: `./mitos connectors` lists connector *backends*
> like `mcp`, not store names — the store names live in `servers.yaml`.)

**Stage 1 — define the server and bind the project's store.** Copy the `example-server` entry
from `connections/servers.example.yaml` into `registry/local/connections/servers.yaml`, rename
the key (here `my-server`) and fill in its `url` and, for `connect`, its `graph_enum`. Then bind
the shipped sample project by copying its manifest into your overlay and naming the store:

```bash
cp registry/projects/example-project.yaml registry/local/projects/example-project.yaml
```

```yaml
document_store: my-server   # the server from your servers.yaml that holds this project's docs
```

For a new project, `./mitos project add <slug> --document-store my-server [--context]` writes
`registry/local/projects/<slug>.yaml` with that line (omit `--document-store` and the prompt
explains the choice; `--context` also writes the project's context file, `registry/local/context/projects/<slug>.md`,
from the shipped starter and binds it under `builder`). Already have a project without a store? **Just edit that one line** in
`registry/local/projects/<slug>.yaml` (change `none` → a server name). That's the whole binding.

**Multiple stores per project** — `document_store:` also accepts a list when a project's
graph should draw from more than one server (e.g. `[my-server, other-server]`); a plain string stays
valid forever, no migration. Each document is tagged with the store that enumerated it
(omitted for pre-existing documents — they're treated as "the project's sole store"), so
accepting one store's candidate never touches another's documents. The generated
`AGENTS.md`/`AGENTS_DETAILS.md` render one `## <Name> (\`key\`)` connection section per
store. This is *multiple connections*, not multiple accounts of the same server type — the
server key stays identity everywhere (env files, `urls:`, connection labels).

**Stage 2 — set up the document MCP server, separately.** Deliberately **not** part of `init`:
you may already run a server, and it may be authless. See [`docs/connectors/`](docs/connectors/)
for the guides.

**Stage 3 — map the documents.** Now `connect` knows the store from the manifest:

```bash
./mitos connect --project example-project
```

It enumerates a scoped folder (interactive picker in a terminal, or pass `--folder-id`),
proposes the documents as a `kind: graph` candidate, and you accept it in the console.
If the project has no `document_store` set (or `document_store: none`), pass `--backend local`
to use the **local-file connector** — no credentials required; point it at any local directory
with `./mitos connect --project <slug> --backend local --folder-id /path/to/docs`.
Bound to more than one store? `connect` loops all of them — one enumeration, one candidate
per store, each reviewable independently (`--stage` loops the same way, one staged listing
per store). Pass `--store <name>` to run against just one.

Three connector backends feed the same valve, all **beside** the compiler with lazy, optional
deps (the deterministic verbs never import them):

- **Local-file (`local`)** — walks a local directory with `os.walk`; produces `file://` URLs.
  Pass `--backend local` when no `document_store` is set — no credentials, no server needed.
- **MCP-backed (`mcp`)** — talks to a document MCP server you already run (per its `graph_enum`
  mapping in your `registry/local/connections/servers.yaml`), so there's no second OAuth.
- **Mock (`mock`)** — in-process demo for tests and dry runs (`--backend mock`).

Nothing writes the graph directly. Inspect any project with
`./mitos graph --project <slug>`. To mark an effort Done, run
`./mitos graph --project <slug> --complete-effort <id> [--evaluation-doc <doc-id>]`.
This creates an Inbox candidate; the graph doesn't change until you accept it.

## Operator console

`./mitos review` opens a localhost web console with four tabs: **Inbox**
(review/accept/reject every candidate against a live diff — a `kind: graph` candidate shows
a concise added/changed/removed document summary first, full line diff behind a toggle, so
re-running `connect` on a whole store doesn't bury what's new under unchanged lines),
**Projects** (propose
document mappings, and describe each effort's goal and status), **Skills**
(one workbench for skills and agents: a filterable list, an editor with a tab for each supporting
file, and a properties column, plus a **Permissions** view of what reaches each machine), and **Prompt Library** (browse, copy, and
compose your registry prose for one-shot use in any chat app — plus a Ctrl/⌘K command
palette that searches all of it). It edits the working tree — `git status` shows you exactly what
changed. A header above every view can also trigger **Compile** and **Deploy** (and **Reload**), **Pull**
and **Commit** the overlay (`registry/local`) against its hub, switch the **Dark/Light** theme and open
**Appearance**, with a pre-deploy plan preview and a live log
drawer — `--force`/`--prune`/scoped `--lane`/`--target` deploys remain CLI-only. Full
guide: [docs/operator-console.md](docs/operator-console.md).

**Skills and the Prompt Library open scoped to your machines.** Both default to
showing only what a machine in your registry would actually deploy — asked of the same
logic `deploy` uses, so a skill's `targets:` *and* its `requires_server:` connection gate
both count. On a coding-harness box with no `document_store:` that means you see your own
skills and nothing else: a skill that needs a server stays out until you wire it. Nothing is deleted —
the **All** chip shows the full registry. A fresh clone with no machine profile yet shows
everything, so the quick-start browse still works.

## Running Mitos

Mitos runs directly from two Python scripts (`build/compile.py` and `build/mitos.py`) inside its
project virtualenv (`build/.venv/`). The repo-root shims pick that virtualenv interpreter and route
each verb to the right script — no activation needed:

- **Repo-root shim (recommended):** run `./mitos <verb>` from the repo root on Linux, macOS, and
  Windows PowerShell (PowerShell resolves `./mitos` to `mitos.cmd`, and `.\mitos <verb>` works too).
- **Virtualenv interpreter directly:** call either script with the virtualenv Python:

  | Platform | Compiler (`compile`, `deploy`, `diff`, `adopt`, `harvest`, `review`, `graph`) | Interactive / sync (`init`, `project`, `connect`, `connectors`, `peek`, `sync`, `update`) |
  |---|---|---|
  | Linux / macOS | `build/.venv/bin/python build/compile.py <verb>` | `build/.venv/bin/python build/mitos.py <verb>` |
  | Windows (PowerShell) | `build\.venv\Scripts\python.exe build\compile.py <verb>` | `build\.venv\Scripts\python.exe build\mitos.py <verb>` |

  `build/mitos.py` owns `init`, `project`, `connect`, `connectors`, `peek`, `sync`, and `update`;
  `build/compile.py` takes the rest.
- **Bare `mitos` from anywhere:** add the repo root to your `PATH` (Linux/macOS/Windows), or on
  Windows add `Set-Alias mitos <repo>\mitos.cmd` to your PowerShell `$PROFILE`, after which a bare
  `mitos <verb>` works from any folder.

## Commands

Deploy, drift detection, and how you reconcile every state are the heart of Mitos — the full,
scenario-by-scenario guide is **[Managing State & Drift](docs/managing-state.md)**. The quick
reference:

| Command | What it does |
|---|---|
| `./mitos compile [--target T]` | Validate the registry and render every machine's targets into `dist/`. |
| `./mitos deploy --machine M [--dry-run] [--force] [--root DIR] [--lane L] [--prune] [--target T]` | Materialize a machine's files; capture drift to `inbox/`; report orphans. |
| `./mitos diff --machine M [--root DIR] [--lane L] [--target T]` | Three-way drift report: registry vs. lockfile vs. disk. |
| `./mitos adopt <path>` | Pull an in-place edit on a deployed file back into the registry. |
| `./mitos harvest [--machine M] [--adopt-all]` | Digest of `harvest`-policy drift — proposals from self-improving tools. |
| `./mitos review [--port N] [--no-open]` | The operator console (localhost; default port 8765). |
| `./mitos graph [--project <slug>] [--query Q]` | Inspect/query a project's knowledge graph; omit `--project` to list every graph. Add `--complete-effort <id> [--evaluation-doc <doc-id>]` to propose marking an effort Done (creates an Inbox candidate only). `./mitos graph strip-retired --project <slug>` (or `--all`) proposes graphs without the predicates v0.1.9 retired. |
| `./mitos init` / `./mitos project add <slug> [--context]` / `./mitos connect` / `./mitos connectors` | Scaffold the overlay / create a project (Stage 1) / map its docs into the graph (Stage 3) / list the available connectors — the separate, optional entrypoint. |
| `./mitos sync --machine M [all\|pull [--no-deploy]\|push\|commit --message MSG\|refresh\|status [--json]\|init\|clone --hub URL] [--root DIR]` | Set up (`init`/`clone`) or run git-only overlay sync across your machines: pull → deploy → push (default). `pull --no-deploy` and `commit` are what the console's Pull and Commit run. |
| `./mitos update --machine M [--dry-run] [--json]` | Unattended core pull → overlay pull → deploy; never force, prune, or push. `--json` prints one `schema: 1` outcome (see [managing state](docs/managing-state.md#automating-an-update)). |

## Documentation index

Explore our comprehensive guides to mastering Mitos:
- 🧵 **[Documentation Map](docs/README.md)** — The central hub for all deep-dive guides.
- 🔄 **[Managing State & Drift](docs/managing-state.md)** — Understanding deploy, adopt, harvest, and conflict resolution.
- 💻 **[Operator Console](docs/operator-console.md)** — How to use the local `review` web UI to manage your registry.
- 🧩 **[Console Components](docs/console-components.md)** — The shared components, design tokens and type roles behind the console's UI.
- 🛠️ **[Target Setup Guides](docs/README.md)** — Detailed configuration and support for Claude Code, Claude Desktop, and Antigravity.
- 🔌 **[Workspace Connectors](docs/connectors/README.md)** — Connecting your own MCP servers and indexing their documents.
- 🤝 **[Overlay Synchronization](docs/lan-sync.md)** — How `./mitos sync` keeps your fleet in step using Git.

## Project layout

```
registry/        # public core Mitos ships (defaults, examples, templates — don't edit); yours go in registry/local/ (gitignored)
connections/     # example MCP server definition + env templates (yours go in registry/local/connections/servers.yaml)
targets/         # one adapter per tool (claude-code, antigravity, claude-app, context-tree)
machines/        # per-host profiles (example-* templates; copy to registry/local/machines/)
build/           # the compiler, loader, planner, connectors, and tests
docs/            # guides — managing-state.md (deploy/drift), lan-sync.md (sync), connectors/
```

## Contributing

Contributions that keep the public core **neutral** and the overlay contract **clean** are
especially welcome — new skills, target adapters, connector backends, and bug fixes. Keep
personal identity, projects, and machine details in your own `registry/local/` overlay, never
in a PR. See [`CONTRIBUTING.md`](CONTRIBUTING.md), and read the generated
[`AGENTS.md`](AGENTS.md) for the builder context and invariants.

```bash
./mitos compile                                       # schema validation is the first test
build/.venv/bin/python build/tests/test_compiler.py   # the compiler suite (Linux / macOS)
# Windows (PowerShell): build\.venv\Scripts\python.exe build\tests\test_compiler.py
```

## License

[MIT](LICENSE) © Paul Peccia ([peccia.net](https://peccia.net))
