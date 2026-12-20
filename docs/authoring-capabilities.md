# Authoring Custom Capabilities Guide

Mitos lets you extend the context your harnesses share by authoring three kinds of reusable text assets: **Skills**, **Agents**, and **Prompts**. You write these assets once in your private overlay (`registry/local/`). Mitos compiles and deploys skills and agents to your active AI tools; prompts are never deployed — you use them from the console's Prompts view.

---

## 💡 1. Authoring Skills

A **Skill** is an on-demand playbook or capability that teaches your agents how to perform specific tasks (e.g. running migrations, drafting changelogs, or auditing security).

### Folder Structure
Each skill lives in its own subdirectory:
```
registry/local/skills/<name>/
├── SKILL.md                 ← Required: metadata + markdown instructions
├── scripts/                 ← Optional: helper scripts (Python, Bash, etc.)
├── examples/                ← Optional: reference inputs/outputs
├── references/              ← Optional: additional documentation
├── templates/               ← Optional: fill-in templates
└── resources/               ← Optional: other supporting assets (Antigravity convention)
```

All five supporting subdirectories are deployed alongside `SKILL.md` (and bundled into
claude-app zips); anything outside them is ignored. UTF-8 text only — a binary file
fails the load loudly.

### `SKILL.md` Schema
The `SKILL.md` file must start with a YAML frontmatter block containing metadata:

```yaml
---
name: changelog              # Unique logical name of the skill
description: "Drafts a release changelog from git logs" # Shown in rosters/commands
targets:                     # List of compatible tools
  - claude-code
  - antigravity
category: development        # Optional: organizational category (default: general)
scope: global                # Optional: global (default) | project — see below
requires_server: my-server  # Optional: only deploy where this connection exists — see below
---

# Instructions
To draft a changelog, follow these steps...
```

### Skill scope: global vs. project

`claude-code`, `codex`, `antigravity` and [custom targets](targets/custom-targets.md) with
`project_surface: true` offer two deploy surfaces per skill — a shared/personal
directory available everywhere, and a per-project directory bound through the project
manifest. The `scope:` frontmatter key picks which one:

- **`scope: global`** (default, or omitted): deploys to every shared directory the skill's
  `targets:` declare — `claude-app`'s account-wide zip staging, antigravity's `antigravity_skills`
  (`~/.gemini/config/skills/`), Claude Code's `claude_code_skills` (`~/.claude/skills/`), and
  Codex's `codex_skills` (`~/.agents/skills/`).
  No project binding needed.
- **`scope: project`**: deploys ONLY to the projects that list this skill under their
  manifest's `skills:` key, never the shared directory. Targets without a project-scoped surface
  ignore `scope` and stay global regardless.

**`claude-app` is the exception worth understanding**, because it is the one target that
*deploys nothing*. `deploy` writes a zip to the machine's `claude_skills_staging` path and
stops; a human uploads it in Customize > Skills. So a `scope: project` skill staged there has
not leaked anywhere — it is a file on disk until someone chooses it. That has two consequences:

- **Manual targets take no curation.** `skills: {claude-app: {include:/exclude:}}` on a machine
  profile is refused at load. The staged set is a *menu*, and the choice already happens at
  upload time; filtering the menu only removes options you would then need a registry edit and
  a redeploy to reach. Automated targets (`claude-code`, `codex`, `antigravity`) still curate normally.
- **`requires_server:` still applies.** Which MCP connections a machine has is a fact about the
  machine, not a preference — a skill that is nothing but instructions for a server you never
  wired is a dangling instruction whether a human uploaded it or the compiler wrote it.

### Connection-bound skills: `requires_server:`

Some skills are nothing but instructions for one MCP server's tools — a skill you write
as a page of workflows for your `my-server` document store. On a machine where
that server was never set up, deploying it is worse than useless: the agent is told to
route every document request through tools it cannot call.

Declare the dependency and the skill self-limits:

```yaml
requires_server: my-server  # a server key from your registry/local/connections/servers.yaml
```

It then deploys **only** to machines that declare that server in their profile's
`document_store:` — the same field that decides which connection sections a node may
name. Deploy withholds the guide when a missing secret leaves its server unwired.
A machine that omits `document_store:` (as every shipped
`machines/example-*.yaml` use-case template does) receives no connection-bound skill at
all, and `deploy` says so:

```
[warn] skill 'my-skill' targets 'claude-code' but requires the 'my-server' connection,
       which machines/dev-box.yaml does not declare (document_store:) — not deployed
```

The gate is **not** a preference: unlike the machine-side `skills: {<target>: {include:}}`
curation, a machine cannot `include:` its way past a connection it doesn't have. Wire the
server first (see `docs/connectors/`), then add `document_store: <name>` to the machine
profile. The same signal gates MCP wiring — a machine with no declared connection gets no
server spliced into its harness config either.

### Binding to projects
Bind a `scope: project` skill to each checkout that should receive it:
1. List the skill under the `skills` key in your project manifest (`registry/local/projects/<project-slug>.yaml`):
   ```yaml
   skills:
     - changelog
   ```
   This deploys to `<project-root>/.claude/skills/changelog/SKILL.md` (if the skill targets
   `claude-code`) and/or `<project-root>/.agents/skills/changelog/SKILL.md` (if it targets
   `codex` or `antigravity`). Those two targets share one copy when both select the skill.
2. The skill's `SKILL.md` must list a compatible target with `project_surface: true` in its `targets:`.

---

## 💬 2. Authoring Prompts

A **Prompt** is a reusable text template with no targets and no deployment. It is used from the Operator Console's **Prompts** view only: you open it, fill its `{{tokens}}`, copy it and paste it into a chat or a harness. Mitos never writes a prompt into any harness. Anything a harness should load by itself belongs in a [skill](#-1-authoring-skills).

### File Location
Prompts live at the top level of the prompts folder:
```
registry/local/prompts/<name>.md
```

### Frontmatter Schema
Specify the prompt metadata in the YAML frontmatter — a description, a version and a category:

```yaml
---
name: bug-report
description: "Drafts a quick bug report from terminal errors"
version: 1.0.0
category: utility
---

Draft a bug report from the following details.

Context: {{details}}
```

### Placeholder Syntax
Every `{{token}}` in a prompt body that is not one of Mitos's own personalization tokens becomes a field the Prompts view asks you to fill when you copy the prompt (`{{#name}}` asks for a multi-line field, `{{@a,b,c}}` for a dropdown). The fill happens in the browser; nothing is deployed.

---

## 🤖 3. Authoring Agents

An **Agent** is a customized persona or subagent that can be deployed across supporting AI harnesses such as Claude Code, Codex, and custom overlay targets. It bundles a description, an optional goal, and specific instructions. Some targets also support a list of required skills.

### File Location
Agents are authored as individual Markdown files in your private overlay (core ships none):
- `registry/local/agents/<name>.md`

### Agent File Schema
The file begins with YAML frontmatter containing `name`, `description`, and `targets`, with optional `goal`, `skills`, and harness-specific configuration blocks:

```markdown
---
name: researcher
description: "Researches questions across code, documentation, and web"
targets: [claude-code]
goal: "Provide thorough, factual research summaries with citations"
skills: [changelog]
claude-code:
  tools: [view_file, run_command]
  model: sonnet
---

# Instructions
You are an expert researcher. Given a question or topic, analyze available
sources, synthesize key findings, and provide structured references...
```

### Portable and Harness-Specific Options
- **Portable fields**: `name` (required slug matching filename stem), `description` (required), `targets` (required non-empty list of known targets), `goal` (optional intent statement), and `skills` (optional list of required skill names).
  - For harnesses without a native goal field (e.g. Claude Code), the `goal:` is automatically folded into the rendered body text.
- **Named harness blocks**: Specific harnesses can be configured via a top-level block named after the target (e.g. `claude-code:`). These options are passed directly to that harness and ignored by other harnesses.
- **Codex**: The description and instructions deploy as native TOML. Codex uses the session's skill discovery and settings. See [Codex custom agents](targets/codex.md#custom-agents) for the fields Mitos exports.

### Validation Rules
- **Name**: Must be a valid slug (`[a-z0-9-]+`) and exactly match the filename stem (e.g. `researcher.md` must declare `name: researcher`).
- **Fields**: `description` must be a non-empty string, and `targets` must be a non-empty list of known targets.
- **Skill Compatibility**: Each skill in `skills:` must exist in the registry and deploy to the target harness. If a target declares `supports_skills: false`, a plan-time warning is issued.
- **Machine Deployment**: Each required skill must actually be deployed to the machine running the agent (not excluded by machine-level skill curation).

### Machine Curation
You can curate which agents deploy to a machine using `agents:` in your machine profile (`registry/local/machines/<name>.yaml`):

```yaml
agents:
  include: [researcher, tech-lead]       # Deploy ONLY these agents
  # exclude: [unwanted-agent]            # Deploy all EXCEPT these
```

### Removing Agents
When an agent is removed or deselected, its deployed file on the host machine becomes an orphan. To clean up deselected or deleted agents from the target host, run deploy with `--prune`:

```bash
./mitos deploy --machine <machine-name> --prune
```


---

## Retired prompt fields

Earlier releases deployed prompts to Claude Code as slash commands. That is gone: a `targets:` key in a prompt's frontmatter and a `prompts:` list in a project manifest are retired. `compile` still passes — it reports each one as retired and ignores it. Delete them, and run `./mitos deploy --machine <name> --prune` to remove slash commands an earlier deploy wrote.

---

## 🔄 The Authoring daily loop

1. **Write the asset**: Create the skill folder or prompt file in `registry/local/`.
2. **Bind to a project** (project-scoped skills only): Edit the target project's manifest under `registry/local/projects/<slug>.yaml`.
3. **Validate**: Run `./mitos compile` to run schema checks.
4. **Use or deploy**: A prompt is ready as soon as it compiles — open it in the Prompts view (`./mitos review`). A skill or agent is materialized into your project checkouts or global config directories with `./mitos deploy --machine <name>`.
