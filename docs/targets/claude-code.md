# Target: Claude Code

Claude Code is a **`coding`** harness (`role: coding` in `targets/claude-code.yaml`): identity partials
addressed to the `coding` role reach it. Every file it writes lands in a project folder, so it receives the
personal persona only in a project that lists it under
[`identity:`](../../registry/README.md#which-identity-files-a-project-gets).

## What it officially supports

| Surface | Support | Mechanism |
|---|---|---|
| Context | ✅ | `AGENTS.md` (the project's Identity texts, by default the coding persona, security and communication style, then its `context.builder` prose, the generated navigation roster and document map) plus a `CLAUDE.md` whose only line is `@AGENTS.md`, in every project folder |
| Skills | ✅ | `.claude/skills/<name>/SKILL.md` (project) or `~/.claude/skills/<name>/SKILL.md` (personal/global) — see [Skill scope](#skill-scope-global-vs-project) below |
| Agents | ✅ | `~/.claude/agents/<name>.md` (personal/global) — see [Agents](#agents--claudeagents) below |
| Prompts (slash-commands) | Not deployed | Claude Code supports `.claude/commands/<name>.md`, but Mitos prompts are used from the console's Prompts view only — see [Prompts](#prompts--not-deployed) below |
| MCP config | ✅ | `~/.claude.json` (user scope) — every server a machine names in `document_store:`, wired once per machine; see [MCP servers](#mcp-servers--claudejson) below |

## Skill scope: global vs. project

Claude Code reads skills from the same two levels it reads slash-commands from
([confirmed](https://code.claude.com/docs/en/skills)):
- **Personal (global):** `~/.claude/skills/<name>/SKILL.md` — available in every project
- **Project:** `<project-root>/.claude/skills/<name>/SKILL.md` — available only there

A skill's `scope:` frontmatter key picks which one Mitos deploys to (mirrors the identical
`antigravity` target surface — `~/.gemini/config/skills/` global vs. `<project>/.agents/skills/`):

- **`scope: global`** (default, or omitted): deploys once to the machine's
  `claude_code_skills` path (`~/.claude/skills/`) — every project on that machine sees it,
  no manifest binding needed.
- **`scope: project`**: deploys ONLY to the projects that name this skill in their manifest's
  `skills:` list (`registry/local/projects/<slug>.yaml`), at `<project-root>/.claude/skills/`. Never
  appears in the personal directory.

`claude-app` has no project-scoped skill surface at all — it ignores `scope`
entirely and always stages globally.

Set/edit `scope` via the Operator Console's Skills view (select the skill, then the **Scope** select in the properties column) or directly in the skill's `SKILL.md` frontmatter. Which *projects* bind a
`scope: project` skill is controlled by each project's manifest `skills:` list — edited directly in `registry/local/projects/<slug>.yaml` or from the console's Project panel (**Edit properties → Bound skills**).


## MCP servers — `~/.claude.json`

Every server a machine names in its `document_store:` (and defines in
`registry/local/connections/servers.yaml`) is wired into Claude Code **once for the whole machine**, so every
project opened there lists it and no checkout gains an `.mcp.json`. Mitos merges the entries into
Claude Code's user-scope config, `~/.claude.json`, owning only `mcpServers.<entry>` for each wired
server (the entry name is the server's `alias`, else its key); Claude Code's own state in that file
and any server you added by hand are kept. Set the machine path `claude_code_config` to put the file
somewhere else.

```json
{
  "mcpServers": {
    "example-server": { "type": "http", "url": "http://localhost:9100/mcp" },
    "local-tool": { "type": "stdio", "command": "my-server", "args": ["--flag"] }
  }
}
```

- A server reached by URL is `type: http` (`sse` for an SSE server) and carries `headers` only when
  its definition names them; a server that starts from a `command` is `type: stdio` with its `args`
  and `env`.
- A header that carries a secret is written with the machine's local value: the server's
  definition names it as `${NAME}` and `.local/<server>.env` holds `NAME=value`. If the value is
  missing the deploy names the server and the secret and leaves that server unwired.
- An OAuth server is wired with no secret at all, so Claude Code asks you to sign in the first time
  you use it.
- Mitos pre-approves no tool: Claude Code asks the first time each tool is used.
- Claude Code keeps `~/.claude.json` open in running sessions. **Restart open Claude Code sessions
  after a connections deploy** so they read the merged file.
- Run `./mitos deploy --lane connections` to touch only this wiring. A server that leaves the machine's
  `document_store:` stays in the file until you prune it (see `docs/managing-state.md`).

If a wired HTTPS server sets `ca_cert`, the connections lane merges `env.NODE_EXTRA_CA_CERTS`
into `~/.claude/settings.json`. This trust setting applies process-wide. Give servers on the
same machine one shared PEM bundle if they use multiple CAs. Restart Claude Code after changing
the setting. When the last server using it is unwired, `./mitos deploy --machine <name> --prune`
removes the managed key.

## Prompts — not deployed

Mitos never deploys a prompt to Claude Code: a prompt has no targets and is used from the
console's Prompts view only (copy it, fill its placeholders, paste it into a session). Claude
Code's own `.claude/commands/<name>.md` slash commands are yours to write by hand; Mitos neither
writes nor reads them. Content Claude Code should load by itself belongs in a skill (above). A
leftover `targets:` key on a prompt or a `prompts:` list in a project manifest is retired —
`compile` reports it and ignores it. A machine that deployed slash commands before keeps those files
until `./mitos deploy --prune`.

---

## Agents — `~/.claude/agents/`

Claude Code supports custom user agents (subagents) deployed to `~/.claude/agents/<name>.md`.
Configured via the machine profile path `claude_code_agents`:

```yaml
paths:
  claude_code_agents: "~/.claude/agents"
```

When deployed, Mitos writes each active agent targeting `claude-code` with its frontmatter (`name`, `description`, and any `claude-code:` specific block options such as `tools` and `model`), with `goal` folded into the body text.

