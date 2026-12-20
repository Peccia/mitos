# Connecting Custom MCP Servers & Document Stores

This guide describes how to connect arbitrary **Model Context Protocol (MCP)** servers to Mitos, wire their connections and permissions automatically, and configure them as **Document Stores** to feed your projects' knowledge graphs.

Mitos ships **no** default server. You define yours in your private overlay at `registry/local/connections/servers.yaml`; [`connections/servers.example.yaml`](../../connections/servers.example.yaml) shows every setting Mitos reads, and the example skill `registry/skills/example-mcp-connection/SKILL.md` walks the whole path from definition to a wired harness. A server is reached by `url` (`transport:` `streamable-http`, `http` or `sse`) **or** started from a `command` with `args`; give it an `alias` to choose the entry name the harnesses list it under (default: its key); put secrets in `headers`/`env` as `${NAME}` and their values in `.local/<server>.env`.

---

## 🛠️ Registering a custom MCP server

To register a new server, add it to your local connection overrides file (`registry/local/connections/servers.yaml`):

```yaml
servers:
  notion-mcp:
    description: Notion workspace document reader.
    repo: https://github.com/example/notion_mcp
    transport: sse
    url: http://localhost:9000/mcp            # Default endpoint
    urls: {}                                  # Optional per-machine URL override, e.g. {linux-box: http://192.168.1.10:9000/mcp}
    hosted_on: []                             # Machines running this server (must be defined machines)
    # env_template: connections/env/notion.env.example # Optional tracked template
    env_local: .local/notion.env              # Merged real credentials (gitignored)
    tools:                                    # Inventory of exposed tools
      database: [list_databases, query_database]
      pages: [get_page_content, update_page]
```

### Key Fields:

- `ca_cert` points to a PEM certificate bundle under `registry/local/`, relative to the Mitos checkout. Use it with HTTPS in `url` and every per-machine `urls` override. Keep the CA's private key on the server. Custom targets can merge the resolved path with [`ca_config`](../targets/custom-targets.md#ca-trust-for-a-custom-client).
- `transport`: `streamable-http` (default), `http`, or `sse` for a `url:` server. For a local subprocess server, set `command:` (plus optional `args:` and `env:`) instead of `url:`.
- `url` / `urls`: The default endpoint, plus a map of per-machine overrides (e.g. if one host reaches the server over your LAN).
- `env_template` / `env_local`: The tracked variable template and the gitignored file holding real secrets (merged at deploy time — secrets never enter git).
- `hosted_on`: An allowlist of machine names that host this server.

---

## 🔌 Configuring Stage 3 Document Enumeration (`graph_enum`)

If your MCP server is a document store and you want to use it with the `./mitos connect` CLI to populate your project knowledge graphs, you must teach Mitos how to list its documents by adding a **`graph_enum`** block.

The generic `mcp` connector uses this configuration to call the server's listing tool over its `url` and maps the results into the unified graph schema. If the server's definition names `headers` with a secret (`Authorization: "Bearer ${EXAMPLE_API_TOKEN}"`), `./mitos connect` sends them, resolved from the machine's `.local/<server>.env`; a missing secret stops the command with an error that names the server and the secret, and a server answering HTTP 400 or more stops it with the status. The secret is never printed and never written to the inbox candidate or the staging file. A server that holds its own credentials (or none) needs no `headers`.

### JSON-Based Mapping Example
If your server's listing tool returns structured JSON objects:

```yaml
    graph_enum:
      list_tool: query_database
      query_arg: database_id                  # The argument carrying the search/folder scope
      default_query: "db_12345"               # The default scope if none is passed
      fields:
        id: page_id                           # Maps Mitos standard 'id' to Notion 'page_id'
        name: properties.title.title[0].plain_text # Maps standard 'name' (supports nested paths)
        dateModified: last_edited_time        # Maps standard 'dateModified'
        webUrl: url                           # Maps standard 'webUrl'
        type: object_type                     # OPTIONAL: the store's document kind / MIME type —
                                              # normalized to a friendly form ("spreadsheet",
                                              # "pdf") and stored as schema:additionalType
```

### Text-Based Mapping Example
Some MCP servers return file listings as plain text lists or formatted Markdown strings instead of structured JSON arrays. In this case, use **`text_fields`** to supply a Python regular expression (containing exactly one capture group) to extract each field from a line:

```yaml
    graph_enum:
      list_tool: list_documents
      query_arg: query
      fields:
        id: id
        name: name
        dateModified: modifiedTime
        webUrl: webViewLink
        type: mimeType
      # Regex patterns to parse text output line by line:
      text_fields:
        id: 'ID: ([^\s,)]+)'
        name: 'Name: "([^"]+)"'
        modifiedTime: 'Modified: ([^,)]+)'
        webViewLink: 'Link: (\S+)'
        mimeType: 'Type: ([^\s,)]+)'
```

---

## 📄 Configuring Pagination

If your document store contains hundreds of files, you should configure pagination inside the `graph_enum` block so the Mitos connector can iterate pages without hitting timeouts or capping results:

```yaml
    graph_enum:
      ...
      page_size_arg: page_size                 # Tool argument for page limit
      page_size: 100                           # Maximum items per page request
      page_token_arg: start_cursor             # Tool argument for the continuation token
      text_next_token: 'nextCursor: (\S+)'    # (Text only) Regex to extract next token
```

---

## 🔄 Applying and Deploying

Once your custom server is registered in `registry/local/connections/servers.yaml`:
1. Run `./mitos compile` to validate your YAML schema.
2. **Wire it into your harnesses** by naming it in the machine profile's `document_store:` (`registry/local/machines/<machine-name>.yaml`):
   ```yaml
   document_store: notion-mcp      # or a list: [notion-mcp, other-server]
   ```
   Then deploy the connections lane:
   ```bash
   ./mitos deploy --machine <machine-name> --lane connections
   ```
   This merges the server into the enabled harnesses. Codex receives stdio and Streamable HTTP entries in its user `config.toml`. Claude Code uses `~/.claude.json`, Claude Desktop uses `claude_desktop_config.json`, and Antigravity uses `mcp_config.json` plus its `config.json` tool grants. Restart open sessions afterwards. [Codex MCP setup](../targets/codex.md#mcp-servers).
3. **Separately, to map its documents**, bind the server to a project manifest (`registry/local/projects/<slug>.yaml`) — that is what `./mitos connect` reads:
   ```yaml
   document_store: notion-mcp
   ```
