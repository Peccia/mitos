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
  Code, Codex, Antigravity (IDE & CLI), and the Claude app (web + Desktop) — on every machine you own.
* **Edits find their way home.** When you or a tool improves a deployed file in place, Mitos
  notices, captures the change into a review queue (`registry/local/inbox/`), and folds it back into the
  registry once you accept it. Nothing is silently overwritten and nothing is silently kept.
* **Your documents, indexed.** Point Mitos at a project's folder in your document store (any MCP
  server — the standard way a tool reaches an outside service) and it builds a map of
  what is in there, which every harness then reads as ordinary context.

The registry is your **single source of truth**: the accumulated, compounding asset of *your* agent capabilities. Execution engines are rented — when a better tool ships, you write one adapter, not a migration.

```mermaid
flowchart TB
    subgraph OVERLAY["Your knowledge — single source of truth"]
        SKILLS["Skills"]
        PROMPTS["Personas / Prompts"]
        GRAPH["RDF knowledge graph<br/>(schema.org index of your docs)"]
    end

    SKILLS --> COMPILE{{"build/compile.py<br/>the compiler"}}
    PROMPTS --> COMPILE
    GRAPH --> COMPILE

    COMPILE --> CC["Claude Code"]
    COMPILE --> CX["Codex"]
    COMPILE --> AG["Antigravity"]
    COMPILE --> CA2["Bring your own"]

    CC --> HARNESS["Every harness you use<br/>same context, native format"]
    CX --> HARNESS
    AG --> HARNESS
    CA2 --> HARNESS

    WS["Your workspace (via connectors)<br/>Source Code · MCP Server(s) · Local files"]
    GRAPH -.-> WS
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

# Step 3: Initialize your private overlay and machine profile
# Answer init's questions, keep the suggested machine name `my-machine`,
# and select Claude Code, Codex, or Antigravity for the example below
./mitos init

# Step 4: Compile and preview your first dry-run deployment (writes nothing)
./mitos compile
./mitos deploy --machine my-machine --dry-run

# Step 5: Launch the Operator Console to review and manage your registry (Ctrl+C stops it)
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

# Step 3: Initialize your private overlay and machine profile
# Answer init's questions, keep the suggested machine name `my-machine`,
# and select Claude Code, Codex, or Antigravity for the example below
.\mitos init

# Step 4: Compile and preview your first dry-run deployment (writes nothing)
.\mitos compile
.\mitos deploy --machine my-machine --dry-run

# Step 5: Launch the Operator Console to review and manage your registry (Ctrl+C stops it)
.\mitos review
```

> [!NOTE]
> The compiler validates machine profiles against your host OS before writing files. Rehearse any cross-machine deployments safely using the `--root <dir>` flag to write into a sandbox directory.
>
> For every other way to run Mitos — invoking the virtualenv interpreter directly or putting `mitos` on your `PATH` — see [Running Mitos](#running-mitos).

> [!TIP]
> **Staying up to date.** When you run `./mitos init` or `./mitos sync`, Mitos checks whether
> your compiler (`build/`) is behind the official repo and prints a notice if so. On `main`,
> update with `git pull --ff-only origin main`. If `build/requirements.txt` changed, refresh the
> virtualenv with `build/.venv/bin/python -m pip install -r build/requirements.txt` on Linux/macOS
> or `build/.venv/Scripts/python.exe -m pip install -r build/requirements.txt` on Windows.
> Run the updated code from the checkout using `./mitos`. Your private overlay lives in the
> gitignored `registry/local/` directory. To silence the check for `./mitos sync` on a machine,
> set `compiler_sync: false` in that machine profile's `sync:` block.

For indexing documents and setting up external document stores (any MCP server), see the **[Knowledge Graph & Connectors Guide](docs/connectors/README.md)**.

## Your first loop

The daily rhythm Mitos is built around: **author once → deploy → a tool refines its copy →
harvest the change back**. Here it is end to end using the `my-machine` profile you just created
in Quick start. Windows PowerShell runs `./mitos` as written (resolving it to `mitos.cmd`), so
each command below works in both shells.

**1. Author.** Create a skill folder in your overlay:

```bash
mkdir registry/local/skills/release-notes
```

Then create `registry/local/skills/release-notes/SKILL.md` with its frontmatter:

```yaml
---
name: release-notes
description: "Draft release notes from the git log"
targets: [claude-code, codex, antigravity]
scope: project               # install only in the projects you select
---
# Release notes
Draft release notes from the git log.
```

**2. Assign the skill to a project.** Create the Acme project without a document store.

```bash
./mitos project add acme --name Acme --document-store none
```

Then append two entries to `registry/local/projects/acme.yaml` — a `local_path` folder (resolved
under `projects_root` in `registry/local/machines/my-machine.yaml`) and the skill binding (see
[How skills reach a tool](#how-skills-reach-a-tool)):

```yaml
local_path:
  my-machine: acme
skills: [release-notes]
```

**3. Compile and preview.** Schema validation is the first test; `--dry-run` prints the plan
without writing a byte:

```bash
./mitos compile
./mitos deploy --machine my-machine --dry-run
```

The plan lists `…/acme/.claude/skills/release-notes/SKILL.md` for Claude Code or
`…/acme/.agents/skills/release-notes/SKILL.md` for Codex and Antigravity, depending on what you enabled.

**4. Deploy.** Materialize the plan for real:

```bash
./mitos deploy --machine my-machine
```

The skill lands under the configured `projects_root`, such as `C:/Projects/acme` on Windows
or `~/Projects/acme` on Linux and macOS.

**5. A tool refines its copy.** Edit that deployed `SKILL.md` in place. See the divergence any
time with the three-way report:

```bash
./mitos diff --machine my-machine
```

The output shows `[drift]` and `(harvest)` on that file.

**6. Fold it back**, either way:

- Pull the edit straight back into your overlay with `./mitos adopt`:

  ```bash
  # Windows (PowerShell)
  ./mitos adopt C:/Projects/acme/.claude/skills/release-notes/SKILL.md

  # Linux / macOS
  ./mitos adopt ~/Projects/acme/.claude/skills/release-notes/SKILL.md
  ```

- Or run `./mitos deploy --machine my-machine`: because the skill's drift policy is `harvest`,
  deploy captures your edit into `registry/local/inbox/` as a proposal and restores the registry's
  copy. Accept the candidate in the Inbox (`./mitos review`).

The edit flows back into `registry/local/skills/release-notes/SKILL.md` — your authored source now
reflects what the tool learned, and the next deploy carries it to **every** machine. Nothing was
committed without you; the registry stayed the single source of truth. Every drift, conflict, and
orphan case is mapped in [Managing state & drift](docs/managing-state.md).

## Choosing your setup

`./mitos init` asks which harnesses this box runs and writes
`registry/local/machines/<name>.yaml` for you — the file that actually decides what `deploy`
materializes.

| `targets:` | What deploys |
|---|---|
| `claude-code` | Per-project `CLAUDE.md` + `AGENTS.md`, skills in `.claude/skills/`, and the machine's MCP servers in `~/.claude.json`. |
| `codex` | Per-project `AGENTS.md`, global and project skills, custom agents, and MCP servers in `~/.codex/config.toml`. See the [Codex target guide](docs/targets/codex.md). |
| `antigravity` | MCP wiring and global or project-scoped skills for Antigravity IDE and CLI. Pair it with a target that declares `project_agents` to deploy `AGENTS.md` into each bound checkout. |
| `claude-app` | Skill `.zip`s staged for upload to your claude.ai account, plus an `npx mcp-remote` bridge for each MCP server on Claude Desktop. |
| `context-tree` | A project tree: `Projects/AGENTS.md` (the roster) plus one folder per project with its documents and repos, readable by any harness. |

The harness question is a multi-select: each target has its own deploy paths, so any non-empty
subset is a legal machine. The `paths:` block is derived from whatever you pick. You can also
copy a machine template into `registry/local/machines/` and rename it. Start with
[`example-workstation.yaml`](machines/example-workstation.yaml) for Claude Code or
[`example-codex.yaml`](machines/example-codex.yaml) for Codex.

**Connections are asked for, never assumed.** Core ships no MCP server. Init lists the
servers you have defined in `registry/local/connections/servers.yaml` (none on a fresh clone,
so **None** is the only choice, and the default), and writes `document_store:` only if you
name one. If you choose **None**, Mitos skips MCP setup on that computer and skips any
skill that needs a connection. You can still use skills that work without one.
`deploy` names what it withheld and why. Define your server first
([`docs/connectors/`](docs/connectors/), starting from
[`connections/servers.example.yaml`](connections/servers.example.yaml)), then add
`document_store: <server>` to your machine profile. The next deploy wires it into the enabled
targets that support the server's transport. See
[connection-bound skills](docs/authoring-capabilities.md#connection-bound-skills-requires_server).

**Write a skill once and choose where to use it.** Mitos includes one example skill,
`example-mcp-connection`. It stays out of your project folders until you assign it to
a project, and it leaves the console's lists once you have a skill of your own. To create your own, open `./mitos review` → **Skills** → **+ New skill**,
save it to the Inbox and accept it. You can also write the file directly at
`registry/local/skills/<name>/SKILL.md`. See [How skills reach a tool](#how-skills-reach-a-tool)
and [Authoring capabilities](docs/authoring-capabilities.md).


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
`appearance` of border colour, border strength, button outline and the four accent colours, and your saved Skills
filters). It sits beside your identity keys, is read leniently (a bad value is a warning, never a failed
load) and is presentation only: it is never a template token and never reaches a deployed file.

Similarly, the shipped `example-project` is a sample project manifest (`example: true`). It renders on a fresh clone for the Quick Start, but automatically **steps aside** as soon as you define your own local overlay projects under `registry/local/projects/`. This prevents sample projects from polluting your fleet's rosters, graphs, and context trees. It comes with Mitos, so the console offers no Delete for it.

The shipped `mitos` project (`registry/projects/mitos.yaml`) is Mitos itself and does not step aside: a machine with a context tree gets a `Projects/Mitos/` page and a clone of this repo beside it. To leave it out, copy that file to `registry/local/projects/mitos.yaml` and add `hidden: true`. It is part of the program, so you can hide it but not delete it. Your own projects you can delete, under **Edit properties** in the console.


## Core concepts

| Term | What it is |
|---|---|
| **registry/** | The public core Mitos ships — generic defaults, examples, and templates. You don't edit it; put your own files in `registry/local/`. |
| **Prompt** | A reusable text asset in `registry/local/prompts/<name>.md` with no targets and no deployment. It exists to be used from the **Prompt Library** tab of the console (copy it, fill its placeholders, paste it into a chat or harness). A skill is the deployable counterpart. |
| **Skill resources** | A skill's supporting files — `registry/local/skills/<name>/examples/` (expected-output samples) and `.../scripts/` (executables Claude can run) — auto-discovered, deployed alongside `SKILL.md`, and bundled into claude.ai zips. Each file adopts/harvests back to its own path, never `SKILL.md`. |
| **registry/local/** | Your gitignored overlay — the place for your own identity, context, skills, agents, prompts, projects, graph, machines, and server definitions, loaded on top of the public core. Field-by-field reference: [`registry/README.md`](registry/README.md). |
| **connections/** | Core ships no server, only the example (`connections/servers.example.yaml`) that shows every setting; your own server definitions live in `registry/local/connections/servers.yaml`. Wiring, not content — it deploys on its own `--lane connections`. |
| **target** | A declaration of the files a tool receives and where they deploy. Core declarations live under `targets/`. Add your own under `registry/local/targets/<name>.yaml`. [Custom targets](docs/targets/custom-targets.md). |
| **machine** | A host profile: which targets land there, and the path keys telling each target where to write. `machines/` holds the shipped `example-*` templates; yours live at `registry/local/machines/<name>.yaml`. One machine can carry any mix of the coding harnesses. |
| **drift policy** | Per-file rule for edits to deployed copies: `protect` (deploy blocks to prevent overwriting), `harvest` (captured into `inbox/` as a review proposal), or `generated` (regenerated each deploy from the graph). Full mechanics: [managing-state.md](docs/managing-state.md). |
| **registry/local/inbox/** *(written `inbox/` in these docs)* | The human review queue. Proposals from self-improving tools land here as candidates; **only you** approve and merge them via the operator console. |
| **Project tree** | The `context-tree` target's output, mounted at a machine's `context_root` or inside one project by its `context_tree:` — the roster `Projects/AGENTS.md` and one `Projects/<Name>/` node per project. Prose is `drift_policy: protect`, so edits you make in place reconcile back via `adopt`; the generated parts (roster, repo list, document index, `AGENTS_DETAILS.md`) are rebuilt from the project's knowledge graph on every deploy. |
| **context_tree** | *(project mount, project-wide)* An optional field on a project manifest — `context_tree: <subdir>` — that mounts the project tree (`Projects/AGENTS.md`, the project roster, and one `<Name>/AGENTS.md` per project) at `<local_path>/<subdir>/Projects/` inside that one project's checkout. It lets a coding harness like Antigravity work against a single project with an editable context tree rather than a flat `AGENTS.md`. |
| **context_root** | *(machine-wide)* A path key in your machine profile (`registry/local/machines/<name>.yaml`) where the `context-tree` target deploys the project tree at `<context_root>/Projects/` — the roster `AGENTS.md` plus one `<Name>/AGENTS.md` and `AGENTS_DETAILS.md` per project — and where project repos are cloned beside each node. |
| **project checkouts** | Targets that declare `project_agents`, including Codex and Claude Code, write `AGENTS.md` at each project's `local_path`. A full page contains the project's Identity texts (its `identity:` list, or the coding ones when it has none), `context.builder` prose, generated Navigation, and the document map. The Mitos checkout keeps its tracked page and folders served by the context tree use their existing tree page. Claude Code adds the `CLAUDE.md` pointer. |

**Harness roles.** Every target feeds one kind of agent, declared as `role:` in its spec: `assistant`
for a personal-assistant harness (the context tree, claude.ai) and `coding` for a coding harness (Claude
Code, Antigravity). An identity partial's `audience:` names roles as well as targets. `who-i-am.md`
(`[assistant]`, with your email and location) and `operating-rules.md` are written for an assistant
harness, while `who-i-am-coding.md` (`[coding]`, no personal facts) is the persona a coding harness reads,
and `security.md` and `comms-style.md` serve both. A file written into a project's `local_path` reads
identity as `coding`, so your personal details reach a project's folder only where you list a personal
file in that project's `identity:`. Anyone who can read that repo can then read them. A target of your own that lists `identity/` partials in its `sources:` must declare `role:`.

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
| `identity` | The Identity files this project's `AGENTS.md` carries, by file name: `[who-i-am-coding, security]`. Leave it out for the standard three; `[]` means none. See [the list's rules](registry/README.md#which-identity-files-a-project-gets). |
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

You might want a proofreading skill in every project, but a skill that looks up orders
only in your shop project. In **Skills**, use these settings to choose where Mitos
installs each skill when you deploy.

| Setting | What you choose |
|---|---|
| **Targets** | Which AI tools can use the skill, such as Codex or Claude Code. |
| **Machines it reaches** | Which computers can receive the skill. |
| **Scope** | **Global** (the default) shares it across projects. **Project** limits it to selected projects in tools that support this setting. |
| **Bound projects** | Which projects get a **Project** skill. Assigning a skill to a project is called *binding*. |
| **Required connection** | Which service the skill needs. Leave this at **None** (the default) if it works on its own. |

For the order lookup skill, choose **Codex**, set **Scope** to **Project**, and select
your orders service under **Required connection**. Then bind the skill to the shop
project. If both computers have Codex and the shop folder but only your desktop has
the connection, Mitos installs the skill in the desktop's shop folder and skips the laptop.
Choosing a connection here does not set it up.

Claude Code, Codex, Antigravity and [custom tools](docs/targets/custom-targets.md) with
`project_surface: true` support project skills. Codex and Antigravity share the same
`.agents/skills` folder. Tools without project support ignore **Project** scope.
For **claude.ai**, Mitos prepares ZIP files for manual upload. Required connections
still apply, and you choose which files to upload instead of using machine filters.

Follow the [console walkthrough](docs/operator-console.md#choose-where-a-skill-is-available)
or see the [skill settings](docs/authoring-capabilities.md#skill-scope-global-vs-project)
and [machine filters](registry/README.md#machine-profile--machinesnameyaml) for YAML examples.

## Personal context tree

A personal context tree (`targets/context-tree.yaml`) compiles your identity, project rosters, and knowledge graph into a unified directory tree on your machine (specified by `paths.context_root`).

Use [custom targets](docs/targets/custom-targets.md) to share selected context in other layouts.

- **Unified navigation:** Harnesses like Claude Code or Antigravity can read a single roster `AGENTS.md` (`Projects/AGENTS.md`) that maps all active projects.
- **Project nodes:** Each project gets a clean, generated `Projects/<Name>/AGENTS.md` containing its knowledge graph documents and repo roster.
- **Decoupled from harnesses:** The tree is standard Markdown files on disk, readable by any CLI, IDE, or agent harness. See [`docs/context-tree.md`](docs/context-tree.md) (including custom targets with a [project roster target block](docs/context-tree.md#project-roster-target-block)).

## Agents

Author custom subagents in `registry/local/agents/<name>.md` and deploy them natively to Claude Code or Codex. Codex agents deploy as TOML to `~/.codex/agents/` by default. [Codex custom agent setup](docs/targets/codex.md#custom-agents).

Each agent file declares:
- `name:` and `description:` describing the agent's role.
- `targets:` listing which harnesses receive the agent (e.g. `[claude-code]`).
- `skills:` the list of skills available to that agent (must deploy to the same target).
- Harness-specific configuration blocks (e.g. `claude-code: { model: sonnet }`).
- A prompt body defining the agent's persona and instructions.

## The knowledge graph + connectors

Mitos keeps a **lean [schema.org](https://schema.org/) index** of where each project's
authoritative documents live — storing references and short descriptions, never document bodies,
so every harness routes to the *correct, current* document instead of guessing. You map documents
into the graph through **one human-gated valve** — a `kind: graph` candidate in `inbox/` that you
accept in the console.

Building a project's graph is **three independent stages**:

1. **Bind the project's store:** `./mitos project add <slug> --document-store <server>` (or set
   `document_store:` in `registry/local/projects/<slug>.yaml`).
2. **Set up the document MCP server:** separately, on its own — see
   [`docs/connectors/`](docs/connectors/).
3. **Map the documents:** `./mitos connect --project <slug>` proposes the documents as a
   `kind: graph` candidate for you to accept in the console.

Inspect any project's graph with `./mitos graph --project <slug>`. To mark an effort Done, run
`./mitos graph --project <slug> --complete-effort <id> [--evaluation-doc <doc-id>]` (creates an
Inbox candidate; the graph doesn't change until you accept it).

For schema details, multi-store projects, connector backends, and staging options, see
[What the graph holds](docs/connectors/README.md#what-the-graph-holds).

## Operator console

`./mitos review` opens a localhost web console with four tabs: **Inbox**
(review/accept/reject every candidate against a live diff — a `kind: graph` candidate shows
a concise added/changed/removed document summary first, full line diff behind a toggle, so
re-running `connect` on a whole store doesn't bury what's new under unchanged lines),
**Projects** (propose
document mappings, describe each effort's goal and status, and
[choose which Identity texts a project gets](docs/operator-console.md#-the-list-the-header-and-the-dialogs)), **Skills**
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
the **All** chip shows the rest. A fresh clone with no machine profile yet shows
everything, so the quick-start browse still works. Your first skill hides the shipped example
skill, and your first prompt hides the shipped example prompt
([how that works](docs/operator-console.md#-the-skills-workbench)).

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
| `./mitos deploy --machine M [--dry-run] [--force] [--root DIR] [--lane L] [--prune] [--target T]` | Materialize a machine's files; capture drift to `inbox/`; report orphans, which `--prune` deletes. The files of a project you deleted in the console are left alone. |
| `./mitos diff --machine M [--root DIR] [--lane L] [--target T]` | Three-way drift report: registry vs. lockfile vs. disk. |
| `./mitos adopt <path>` | Pull an in-place edit on a deployed file back into the registry, each part of a page into the file it came from. |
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
- **[Custom targets](docs/targets/custom-targets.md)** — Declare the files to deploy for your tools and choose their destinations.
- 💻 **[Operator Console](docs/operator-console.md)** — How to use the local `review` web UI to manage your registry.
- 🧩 **[Console Components](docs/console-components.md)** — The shared components, design tokens and type roles behind the console's UI.
- 🛠️ **[Target Setup Guides](docs/README.md)** — Detailed configuration for Claude Code, Codex, Claude Desktop, and Antigravity.
- 🔌 **[Workspace Connectors](docs/connectors/README.md)** — Connecting your own MCP servers and indexing their documents.
- 🤝 **[Overlay Synchronization](docs/lan-sync.md)** — How `./mitos sync` keeps your fleet in step using Git.

## Project layout

```
registry/        # public core Mitos ships (defaults, examples, templates — don't edit); yours go in registry/local/ (gitignored)
connections/     # example MCP server definition (yours go in registry/local/connections/servers.yaml)
targets/         # one adapter per tool (claude-code, codex, antigravity, claude-app, context-tree)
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
