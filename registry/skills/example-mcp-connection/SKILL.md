---
name: example-mcp-connection
description: "Example: walk from defining an MCP server in Mitos to seeing it wired into Claude Code, Claude Desktop and Antigravity. Never deploys unless a project binds it."
version: 1.0.0
category: example
scope: project
targets: [claude-code]
---

# Connect your own MCP server

This is an **example skill**. It walks you through defining an MCP server in Mitos and checking that
it reaches every harness, and it shows the shape of a skill that documents one connection.

It is **project-scoped** (`scope: project`) and no shipped project manifest binds it, so it deploys
nowhere until you list it under `skills:` in a project manifest of your own. Copy it to
`registry/local/skills/<your-name>/SKILL.md` and adapt it for the server you use.

## Instructions

Work from the Mitos repo root. Replace `my-server` with your server's name throughout.

1. **Copy the definition.** Copy the `example-server` entry from `connections/servers.example.yaml`
   into `registry/local/connections/servers.yaml` (create the file with a top-level `servers:` key if
   it is absent) and rename the key to `my-server`. That file is your private overlay and is never
   committed to the public repo.
2. **Start with the smallest working server.** Set `url:` to where your server listens and
   `transport:` to `streamable-http` (`http` and `sse` also work). Leave every optional line empty or
   commented. A server that signs in through OAuth needs nothing else: Mitos wires it with no secret
   and the harness runs the sign-in.
3. **Add what you need, one thing at a time.**
   - `alias:` names the entry the harnesses list (letters, digits, `-`, `_`); it defaults to the key.
   - A server that needs a token: add `headers:` with `Authorization: "Bearer ${MY_TOKEN}"` and put
     `MY_TOKEN=<value>` in `.local/my-server.env`. The value stays on your machine: it is read at
     deploy time, never at compile, and never written to git or the inbox.
   - A server you start yourself: use `command:` and `args:` (and `env:` for its environment) instead
     of `url:`.
   - `tools:` lists the tools by group; `graph_enum:` lets `mitos connect` enumerate its documents
     (see the example file).
4. **Name it on the machine.** In your machine profile (`registry/local/machines/<name>.yaml`) set
   `document_store: my-server`. Several servers go in a list. A machine wires only the servers it
   names.
5. **Compile.** `python build/compile.py compile` must pass. It refuses an entry name with other
   characters, a server with both or neither of `url` and `command`, and two servers on one machine
   with the same entry name.
6. **Rehearse the deploy.** `python build/compile.py deploy --machine <name> --dry-run`, and read the
   three MCP outputs: `~/.claude.json` (Claude Code, once for the whole machine), Claude Desktop's
   `claude_desktop_config.json` and Antigravity's `mcp_config.json` with its `config.json` tool
   grants. A server whose secret is missing is named here and left out.
7. **Deploy the wiring.** `python build/compile.py deploy --machine <name> --lane connections`
   touches only MCP wiring. Restart Claude Code, Claude Desktop and Antigravity, then check that each
   lists `my-server`. Claude Code asks you to approve each tool the first time it is used; Mitos
   pre-approves none there.
8. **Optional: map its documents.** With `graph_enum` set and the server bound to a project through
   the project's `document_store:`, `python build/mitos.py connect --project <slug>` proposes its
   documents as a graph candidate in the Inbox.
9. **Removing a server.** Take it out of `document_store:` and deploy. Its entries in the three
   harness configs are reported as orphans and stay until `deploy --prune` removes exactly those
   entries (never the files).

## What Mitos refuses to do

- It never writes a secret value into `servers.yaml`, `dist/` or the inbox.
- It pre-approves no tool in Claude Code.
- It deletes nothing as a side effect of a deploy: only `deploy --prune` removes anything.
