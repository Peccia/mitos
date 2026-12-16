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
listing identity partials. `project_surface: true` enables project-scoped skills in
checkouts. Each declared file can set a `drift_policy` of `protect`, `harvest`, or
`generated`. See [managing state](../managing-state.md) for the effects of each policy.

| Block | What it writes |
|---|---|
| `context_file` | A `filename` assembled from ordered `sources` at the resolved directory. With `scope: project`, `pointer` names the file to import with a one-line `@` reference in each bound checkout. |
| `trees` | A mapping of tree names to specs. Each tree uses `root_key` as its machine path key, writes its `files` mapping of file names to ordered partials under `Projects/`, and can use `project_context_key: builder` to render a node for each project. |
| `project_agents` | A per-checkout `filename` (default `AGENTS.md`) with ordered identity `sources`, builder context, and generated documentation. `documents: index` selects the context tree's titles index and its separate detail file. |
| `project_roster` | A single file with `filename` (default `AGENTS.md`) and `title` (default `Projects`) listing real project folders and slugs. Its default drift policy is `generated`. |
| `skills` | Copies skill folders (`mode: copy`) or stages archives (`mode: zip`). `subdir` can use `{name}` and `{category}`. `frontmatter` selects `full`, `minimal`, or a named metadata format. `include_target` selects compatible skills and defaults to this target. A `project_surface` with skills requires a `project_subdir` relative to the checkout, such as `.agents/skills/{name}`. |
| `agents` | Writes subagents under the resolved destination and optional `subdir`. Choose `format: markdown` (default) or `toml`. For Markdown, `supports_skills` and `has_goal` control the emitted skills and goal. |
| `mcp_config` | Surgically merges a server table into a tool-owned JSON or TOML file (`format: json` or `toml`). Set `render` to the builder name. If set, `filename` is appended to the resolved directory. Otherwise the destination is the file path. |
| `permissions` | Surgically merges permission lists from `render` into `filename`. `owned` identifies the dotted list path and `owned_prefix` identifies entries Mitos manages, with `{entry}` filled by the server alias. |
| `mcp` | Writes a whole JSON file at `filename` using `render` (`mcp_servers_json` by default). Use this block for files Mitos owns. |

When two targets produce the same project file with the same contents and provenance,
Mitos plans one copy for both targets. Different contents at the same path cause a
compile error. A context tree page takes precedence at its own location.
