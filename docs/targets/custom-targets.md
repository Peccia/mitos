# Custom targets

Add a target in `registry/local/targets/<name>.yaml`. Use a new name. Enable it in the
`targets` list of a machine profile under `registry/local/machines/`, then run
`./mitos compile` and `./mitos deploy --machine <name> --dry-run`.

This target writes a roster beside the machine's project folders. Give the machine a
`paths.projects_root` value. You can also set `paths.roster_root` on machines that keep
the roster elsewhere.

```yaml
target: project-index
project_roster:
  deploy_to_key: roster_root
  fallback_key: projects_root
  filename: AGENTS.md
```

Destination blocks take the first available value from `paths[deploy_to_key]`,
`paths[fallback_key]`, and `default`. Quote literal paths such as `"~/workspace"`.
A roster requires a destination on every machine that enables it. A block that writes
into each project uses its `local_path` for that machine.

## Blocks

`role` selects the identity audience (`assistant` or `coding`) and is required when
listing identity partials. A project that lists its own
[`identity:`](../../registry/README.md#which-identity-files-a-project-gets) files gets exactly those in
place of the identity partials under `project_agents`. `project_surface: true` enables project-scoped skills in
checkouts. Each declared file can set a `drift_policy` of `protect`, `harvest`, or
`generated`. See [managing state](../managing-state.md) for the effects of each policy.

| Block | What it writes |
|---|---|
| `context_file` | A `filename` assembled from ordered `sources` at the resolved directory. With `scope: project`, `pointer` names the file to import with a one-line `@` reference in each bound checkout. |
| `trees` | A mapping of tree names to specs. Each tree uses `root_key` as its machine path key, writes its `files` mapping of file names to ordered partials under `Projects/`, and can use `project_context_key: builder` to render a node for each project. |
| `project_agents` | A per-checkout `filename` (default `AGENTS.md`) with ordered identity `sources` (the standard choice for a project without an `identity:` list), builder context, and generated documentation. `documents: index` selects the context tree's titles index and its separate detail file. |
| `project_roster` | A single file with `filename` (default `AGENTS.md`) and `title` (default `Projects`) listing real project folders and slugs. Its default drift policy is `generated`. |
| `skills` | Copies skill folders (`mode: copy`) or stages archives (`mode: zip`). `subdir` can use `{name}` and `{category}`. `frontmatter` selects `full`, `minimal`, or a named metadata format. `include_target` selects compatible skills and defaults to this target. A `project_surface` with skills requires a `project_subdir` relative to the checkout, such as `.agents/skills/{name}`. |
| `agents` | Writes subagents under the resolved destination and optional `subdir`. Choose `format: markdown` (default) or `toml`. For Markdown, `supports_skills` and `has_goal` control the emitted skills and goal. |
| `mcp_config` | Surgically merges a server table into a tool-owned JSON or TOML file (`format: json` or `toml`). Set `render` to the builder name. If set, `filename` is appended to the resolved directory. Otherwise the destination is the file path. |
| `ca_config` | Merges the resolved CA bundle path into a single settings `key` on the connections lane. Supports JSON (default) and TOML. |
| `permissions` | Surgically merges permission lists from `render` into `filename`. `owned` identifies the dotted list path and `owned_prefix` identifies entries Mitos manages, with `{entry}` filled by the server alias. |
| `mcp` | Writes a whole JSON file at `filename` using `render` (`mcp_servers_json` by default). A harness `mcp.json` carries each connection's resolved `ca_cert` path when set. Use this block for files Mitos owns. |
| `config_files` | Writes one or more structured settings files from machine values. See the example below. |

When two targets produce the same project file with the same contents and provenance,
Mitos plans one copy for both targets. Different contents at the same path cause a
compile error. A context tree page takes precedence at its own location.

## CA trust for a custom client

Use `ca_config` when your client reads a CA bundle path from a JSON or TOML setting. For a
client that reads `tls.ca_file` from TOML, save this as `registry/local/targets/my-client.yaml`.

```yaml
target: my-client
ca_config:
  default: "~/.my-client/settings.toml"
  deploy_to_key: my_client_settings
  format: toml
  key: tls.ca_file
```

In `registry/local/connections/servers.yaml`, add the HTTPS connection and give it a PEM
certificate bundle under `registry/local/`.

```yaml
servers:
  team-search:
    url: https://search.example.test/mcp
    transport: streamable-http
    ca_cert: registry/local/connections/team-ca.pem
```

Add `my-client` to the machine profile's `targets` and include `team-search` in its
`document_store`. `paths.my_client_settings` can override the full settings file path.
To specify a directory instead, set `filename` in `ca_config`. Use a dotted `key` for
nested settings or a single name for a top-level setting.

Preview with `./mitos deploy --machine <name> --lane connections --dry-run`. After deploy,
the client's `tls.ca_file` points to the resolved PEM bundle. Mitos manages that setting
and preserves sibling keys. If no wired connection supplies a CA, deploy omits the merge.
For a client-wide setting, point all wired connections that declare a CA at the same PEM
bundle. When the setting is retired, use `./mitos deploy --machine <name> --prune` to remove
the managed key. A custom harness that accepts trust per connection can read each resolved
path from `mcp.json`.

## Structured configuration files

Each `config_files` entry declares `filename`, `format` (`toml`, `json`, or `yaml`),
and a nonempty `values` mapping. It uses the same `deploy_to_key`, `fallback_key`, and
`default` destination rule as a roster. String values expand machine tokens such as
`{{projects_root}}`. A token naming another block, such as `{{project_roster}}`, refers
to that block's resolved destination. Undefined tokens fail compilation and name the
affected file and setting.

By default, `merge: true` owns only the declared leaf paths. For example, `paths.root`
can change while `paths.cache` and a top-level `port` are preserved. Merges default to
`drift_policy: protect` and are excluded from the inbox. Use `merge: false` for a file
Mitos owns in full. Whole files default to `drift_policy: generated`.

```yaml
target: indexed-tool
project_roster:
  deploy_to_key: roster_root
  fallback_key: projects_root
config_files:
  - filename: config.toml
    format: toml
    default: "~/.indexed-tool"
    values:
      root: "{{project_roster}}"
      returns_root: "{{returns_root}}"
```

Set `paths.projects_root` on the machine. A dedicated `paths.roster_root` overrides
where the roster lands. The generated `root` setting follows that same location.

Deploy reports retired merged keys until you use `--prune`. User keys and the merged file
itself stay in place. See [merge ownership and pruning](../managing-state.md#the-scenarios-youll-actually-hit).
