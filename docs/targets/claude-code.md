# Target: Claude Code

## What it officially supports

| Surface | Support | Mechanism |
|---|---|---|
| Context | ✅ | `CLAUDE.md` per project or at repo root |
| Skills | ✅ | `.claude/skills/<name>/SKILL.md` (project) or `~/.claude/skills/<name>/SKILL.md` (personal/global) — see [Skill scope](#skill-scope-global-vs-project) below |
| Agents | ✅ | `~/.claude/agents/<name>.md` (personal/global) — see [Agents](#agents--claudeagents) below |
| Prompts (slash-commands) | Not deployed | Claude Code supports `.claude/commands/<name>.md`, but Mitos prompts are used from the console's Prompts view only — see [Prompts](#prompts--not-deployed) below |
| MCP config | project `.mcp.json` | Not currently wired in Mitos (no project opts in) |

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
  `skills:` list (`registry/projects/<slug>.yaml`), at `<project-root>/.claude/skills/`. Never
  appears in the personal directory.

`claude-app` has no project-scoped skill surface at all — it ignores `scope`
entirely and always stages globally.

Set/edit `scope` via the Operator Console's Skills view (select the skill, then the **Scope** select in the properties column) or directly in the skill's `SKILL.md` frontmatter. Which *projects* bind a
`scope: project` skill is controlled by each project's manifest `skills:` list — edited directly in `registry/projects/<slug>.yaml` or from the console's Project panel (**Edit properties → Bound skills**).


## Prompts — not deployed

Mitos never deploys a prompt to Claude Code: a prompt has no targets and is used from the
console's Prompts view only (copy it, fill its placeholders, paste it into a session). Claude
Code's own `.claude/commands/<name>.md` slash commands are yours to write by hand; Mitos neither
writes nor reads them. Content Claude Code should load by itself belongs in a skill (above). A
leftover `targets:` key on a prompt or a `prompts:` list in a project manifest is retired —
`compile` reports it and ignores it. A machine that deployed slash commands before keeps those files
until `deploy --prune`.

---

## Agents — `~/.claude/agents/`

Claude Code supports custom user agents (subagents) deployed to `~/.claude/agents/<name>.md`.
Configured via the machine profile path `claude_code_agents`:

```yaml
paths:
  claude_code_agents: "~/.claude/agents"
```

When deployed, Mitos writes each active agent targeting `claude-code` with its frontmatter (`name`, `description`, and any `claude-code:` specific block options such as `tools` and `model`), with `goal` folded into the body text.

