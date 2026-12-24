# Codex target

The `codex` target deploys project context, skills, custom agents, and MCP servers for local Codex clients.

## Set up a machine

Select **Codex** in `./mitos init`, or append `codex` to `targets:` in your existing
`registry/local/machines/<name>.yaml`. The [example profile](../../machines/example-codex.yaml)
shows the supported paths. Use `paths.codex_home` to match your `CODEX_HOME` if you run a
custom Codex profile. `paths.codex_skills` defaults to `~/.agents/skills`, which Codex
discovers independently of `CODEX_HOME`. An override should point to the skills directory
your client discovers. Set `projects_root` if your project manifests use relative checkout paths.

After updating Mitos, install its dependencies into the project virtualenv using the
[Quick start](../../README.md#quick-start) command for your OS. Preview and deploy
the target from the Mitos checkout:

```bash
./mitos compile --target codex
./mitos deploy --machine my-machine --target codex --dry-run
./mitos deploy --machine my-machine --target codex
```

Add `--root <sandbox-dir>` to rehearse a deploy into an isolated directory. The Operator
Console also includes Codex when you preview or deploy an enabled machine.

## Project context (AGENTS.md)

The target writes a protected `AGENTS.md` in each project's `local_path` on this machine.
It contains the project's Identity texts (the coding persona, security and communication style, or the
files it lists under [`identity:`](../../registry/README.md#which-identity-files-a-project-gets)), its
builder prose, its generated Navigation, and its document map. Codex and Claude Code share one copy when both targets are enabled.
The Mitos checkout uses its tracked `AGENTS.md`, and each folder served by the context tree
uses that tree's page. Claude Code's `context_file` block supplies the optional `CLAUDE.md` pointer.

## Skills

Create `registry/local/skills/release-notes/SKILL.md` with:

```markdown
---
name: release-notes
description: Draft release notes from the git log.
targets: [codex]
scope: project
---

Summarize the user-facing commits since the latest release tag.
```

Add `release-notes` to `skills:` in the project manifest, and set its `local_path` for
this machine. Mitos deploys the skill to `<checkout>/.agents/skills/release-notes/SKILL.md`.
Open that checkout in Codex and invoke `$release-notes`. Use `scope: global` or omit `scope:`
to deploy to your personal skills directory. Mitos deploys the skill's supported resource
folders alongside `SKILL.md`. Edit the deployed skill and run `./mitos harvest --machine my-machine`
to see the change, or review captured changes in the Operator Console after redeploying.
See the [skill authoring guide](../authoring-capabilities.md#skill-scope-global-vs-project).

Codex and Antigravity both discover `<checkout>/.agents/skills/`. A skill both targets
select is deployed once. Either client may discover a skill in the shared directory even
if only one target selected it. Mitos keeps the file eligible for deployment while either
target still selects it and reports retired files for explicit pruning.

## Custom agents

Author `registry/local/agents/release-reviewer.md` with `name: release-reviewer`, a
`description`, and `targets: [codex]` in its frontmatter. Mitos writes
`<codex_home>/agents/release-reviewer.toml`. The optional `goal` and Markdown body become
`developer_instructions`. Start a new Codex session and ask it to use `release-reviewer`.
Codex agents use skills available to the session. The registry's agent `skills:` list does
not preload skills into a Codex agent. Make durable changes in the registry Markdown source.
See [Codex custom agents](https://learn.chatgpt.com/docs/agent-configuration/subagents).

## MCP servers

Define servers in `registry/local/connections/servers.yaml` and select them using the
machine's `document_store:`. Mitos maps `command`, `args`, and `env` to stdio servers and
`url` and `headers` to Streamable HTTP servers. It honors per-machine `urls:` and uses the
server's `alias` or key. Legacy HTTP+SSE entries are reported and skipped. Use `codex mcp list`
after deployment, or `/mcp` in Codex. For a server that supports OAuth, use `codex mcp login <alias>`.

```bash
./mitos deploy --machine my-machine --target codex --lane connections
```

Mitos owns the selected `[mcp_servers.<alias>]` tables in `<codex_home>/config.toml`
and preserves settings outside those tables. If a server you configured by hand uses
the same alias, choose another `alias` in Mitos. `${NAME}` values come from the configured
local secret file at deploy time. Treat the deployed Codex config as sensitive when it contains
resolved credentials. Removing a server from `document_store:` reports its managed entry as
an orphan. Use the same connection deploy command with `--prune` to remove that entry.
Configure private CA trust through Codex's process environment when a server uses `ca_cert`.

See the [custom server setup guide](../connectors/custom-servers.md) and
[Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli).
