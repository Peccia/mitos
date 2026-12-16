# Mitos Documentation Hub

Mitos keeps one canonical body of context — your projects and their documents, your personal details, your skills and prompts — and compiles it into the native formats of supported harnesses. Write a skill once and choose where it deploys, including Claude Code, Codex, Antigravity, and the Claude app.

Use this Documentation Map to navigate the guides and references:

---

## 🧵 Core concepts and configuration

Understand how Mitos models your registry, handles tool configurations, and manages deployment states:

- **[Overlay configuration reference](../registry/README.md)** — Detailed field-by-field reference for project manifests (`registry/local/projects/<slug>.yaml`), machine profiles (`registry/local/machines/<name>.yaml`), and server definitions (`registry/local/connections/servers.yaml`).
- **[Personal context tree](context-tree.md)** — One context, every harness: deploying personal knowledge trees across workstations and harnesses.
- **[Managing state & drift](managing-state.md)** — How `deploy`, `adopt`, and `harvest` work under the hood, and how to resolve drift and conflicts.
- **[The tree-node header taxonomy](context-tree-structure.md)** — The reserved-section contract (`## Navigation`, `## Tools`, `## Skills`, connection sections) every deployed `AGENTS.md` follows, and the plan-time lint that enforces it.
- **[Syncing across machines](lan-sync.md)** — Setting up `./mitos sync` to carry your private context overlay across your fleet using git.

---

## 🛠️ Tool and target setup

Guides for configuring Mitos to deploy custom context and skills into specific AI tools:

- **[Custom targets](targets/custom-targets.md)** — Declare the files, project context, skills, and connections an overlay target deploys.
- **[Claude Code target](targets/claude-code.md)** — Integrating per-project `CLAUDE.md`, skills, and the machine's MCP servers (`~/.claude.json`).
- **[Codex target](targets/codex.md)** — Global and project skills, custom agents, and MCP servers in the user's `config.toml`.
- **[Antigravity target](targets/antigravity.md)** — MCP server access, tool permissions, native `AGENTS.md` context, and global/project-scoped skill delivery (`antigravity` target — covers Antigravity IDE + CLI).
- **[Claude app target](targets/claude-app.md)** — The claude.ai account surface (web + Desktop): staging skill zips for manual upload, and an `npx mcp-remote` bridge for each LAN/HTTP MCP server on Desktop.

---

## 🔌 Workspace connectors and document stores

How to index your workspace documents into the Mitos knowledge graph so your agents can find the source of truth:

- **[Connectors and document stores overview](connectors/README.md)** — Core connector stages, recursive scopes, and the unassigned staging pool.
- **[Custom MCP servers](connectors/custom-servers.md)** — How to write custom `graph_enum` specifications to index arbitrary document stores.

---

## 💻 Operations and customization

Take control of your registry and author your own skills and prompts:

- **[Operator console](operator-console.md)** — Running the local `review` console to reconcile proposals, curate knowledge graphs, author skills, and use the Prompt Library.
- **[Authoring custom capabilities](authoring-capabilities.md)** — A guide to writing and binding custom Skills, Agents, and Prompts in Mitos.
- **[The Implemented Document's identity fragment](implemented-document-identity.md)** — The shared JSON-LD contract that lets a planning tool stamp a finished piece of work, and how the console's map-to-effort flow reads that stamp as a hint.

---


## ⚡ Essential daily commands

| Task | Command |
|---|---|
| **Validate Registry** | `./mitos compile` |
| **Preview Deployment** | `./mitos deploy --machine <name> --dry-run` |
| **Deploy to Tools** | `./mitos deploy --machine <name>` |
| **Inspect Changes / Drift** | `./mitos diff --machine <name>` |
| **Adopt In-Place Edit** | `./mitos adopt <path-to-file>` |
| **Launch Web Console** | `./mitos review` |
