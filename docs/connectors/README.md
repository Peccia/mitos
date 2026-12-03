# Connectors & document stores

A **document store** is the system that holds a project's real documents (a local directory,
a hosted workspace suite, a notes app, etc.). Mitos never copies those documents — it keeps a lean
knowledge-graph *index* of where each one lives. A **connector** is what reads a store to build
that index.

Three built-in connector backends feed the same human-gated valve, all **beside** the compiler
with lazy, optional deps (the deterministic verbs never import them):
- **`local`** — local filesystem (`os.walk`, `file://` URLs; no credentials or server needed). Pass
  `--backend local` when no `document_store` is set.
- **`mcp`** — any MCP server that declares a `graph_enum:` block in `registry/local/connections/servers.yaml`;
  Mitos reuses the server you already run, no second OAuth.
- **`mock`** — in-process demo for tests and dry runs (`--backend mock`).

## What the graph holds

Mitos keeps a **lean [schema.org](https://schema.org/) index** of where each project's
authoritative documents live — `Project`, `DigitalDocument` (and `ImageObject` for a picture),
keyed by document ID, storing references and short descriptions, never document bodies. It routes
an agent to the *correct, current* document instead of letting it guess. Each document may carry
an optional `additionalType` — a friendly kind (`spreadsheet`, `document`, `pdf`, …) captured from
the store's MIME type at enumeration — rendered beside the modified date in the deployed doc lines
so the agent picks the right tool (sheets vs docs) before touching the store. Absent on older
graphs, and everything still renders — the field is omit-when-absent like `url` and `keywords`.
PNG/JPEG/GIF/WebP files collapse to the kind `image` and serialize as a `schema:ImageObject` node
(no `additionalType`) — a reference and a description, never the image bytes; the deployed doc
lines then tell the harness to open such an entry as an image.

A Work item (`CreativeWork`) carries one `peccia:goal`, or two or more numbered goal nodes
(`creativework/<id>/goal/<k>`); a document may belong to a goal, and removing a goal returns its
documents to the Work item. A proposal that sends `goal` to a multi-goal Work item is refused:
send `goals: []` with it to collapse to one goal.

## Binding a store (optional for local-file users)

> **First, know your servers.** A "document store" is one of the MCP servers you define in
> `registry/local/connections/servers.yaml` (core ships none;
> [`../../connections/servers.example.yaml`](../../connections/servers.example.yaml) shows every setting).
> Its **name is the top-level key under `servers:`** in that file. That exact name is what you
> put in a project's `document_store:`. (Note: `./mitos connectors` lists connector *backends*
> like `mcp`, not store names — the store names live in `registry/local/connections/servers.yaml`.)

If your documents live on a local disk, you don't need to configure a store — pass
`--backend local` to `./mitos connect` (for example
`./mitos connect --project <slug> --backend local --folder-id <dir>`).

To use an MCP-backed store, copy the `example-server` entry from
`connections/servers.example.yaml` into `registry/local/connections/servers.yaml`, rename the key
(here `my-server`), and fill in its `url` and, for `connect`, its `graph_enum`. Then bind the
shipped sample project by copying its manifest into your overlay and naming the store:

```bash
cp registry/projects/example-project.yaml registry/local/projects/example-project.yaml
```

```yaml
# registry/local/projects/<slug>.yaml
document_store: my-server   # ← the server name from your registry/local/connections/servers.yaml
```

For a new project, `./mitos project add <slug> --document-store my-server [--context]` writes
`registry/local/projects/<slug>.yaml` with that line (omit `--document-store` and the prompt
explains the choice; `--context` also writes the project's context file,
`registry/local/context/projects/<slug>.md`, from the shipped starter and binds it under
`builder`). Already have a project without a store? **Just edit that one line** in
`registry/local/projects/<slug>.yaml` (change `none` → a server name). That's the whole binding.

Without this line (or with `document_store: none`), pass `--backend local` to `./mitos connect`
to use the local-file connector.

## More than one store per project

`document_store:` also accepts a list when a project's graph should draw from more than one server
(e.g. `[my-server, other-server]`); a plain string stays valid forever, no migration. Each
document is tagged with the store that enumerated it (omitted for pre-existing documents — they're
treated as "the project's sole store"), so accepting one store's candidate never touches another's
documents. The generated `AGENTS.md`/`AGENTS_DETAILS.md` render one `## <Name> (\`key\`)`
connection section per store. This is *multiple connections*, not multiple accounts of the same
server type — the server key stays identity everywhere (env files, `urls:`, connection labels).

## The three stages (each separate, each optional)

1. **Create the project and bind the store** — `./mitos project add <slug> --document-store <server>`
   (or add the `document_store:` line to an existing manifest). Offline, no network.
2. **Set up the document MCP server** — separately, on its own. Deliberately **not** part of
   `init`: you may already run a server, and it may be authless. Per-store guides live in this
   folder (see [`custom-servers.md`](custom-servers.md) for defining your own).
3. **Map the documents** — `./mitos connect --project <slug>` (or omit `--project` with `--stage`;
   see *Staging without assigning to a project* below). The connector is resolved from the
   project's `document_store` — or pass `--backend local` when `document_store` is unset or `none`
   (e.g. `./mitos connect --project <slug> --backend local --folder-id /path/to/docs`). It
   enumerates a scoped folder (interactive picker in a terminal, or pass `--folder-id`) and
   proposes a `kind: graph` candidate you accept in the operator console (`./mitos review`). Bound
   to more than one store? `connect` loops all of them — one enumeration, one candidate per store,
   each reviewable independently (`--stage` loops the same way, one staged listing per store). Pass
   `--store <name>` to run against just one.

## How a store is enumerated

**Local-file connector (`local`):** Mitos walks a local directory with `os.walk`, emitting
one graph record per file: a SHA-1 id (URL-safe, satisfies the IRI invariant), the filename,
mtime as ISO date, a `file://` URL, and the file extension as the document `type`.
`--recursive` includes nested subdirectories.

**MCP connector:** For a store with a `graph_enum:` block in `registry/local/connections/servers.yaml`, Mitos
calls the server's `list_tool` and maps the returned fields onto the lean graph shape
(`id`, `name`, `dateModified`, `webUrl`, plus the optional `type` — the store's MIME/kind
field, normalized to a friendly form like `spreadsheet` and stored as
`schema:additionalType`). The scope is passed verbatim through `query_arg`; a store whose
guide describes a `query_syntax` builds its own query from it. The output's `webUrl` is stored as-is in the graph
as a `schema:url` field — no URL is synthesized from an id. (`--backend mock` swaps in an
in-process demo connector for tests and dry runs.)

### Recursive folder scope

By default `--folder-id <id>` maps only that folder's **immediate children**. Add `--recursive`
to include every nested subfolder transitively:

```sh
./mitos connect --project <slug> --folder-id <id> --recursive          # propose the whole subtree
./mitos connect --project <slug> --folder-id <id> --recursive --stage  # stage it for curation
```

Mitos resolves the folder's full subtree, queries it in batches, and dedupes files that live
under more than one folder. Any folder you exclude (see below) is removed from the subtree —
exclusion wins over the recursive scope. `--recursive` has no effect without `--folder-id`.

## Watching more than one folder or query

`--stage` doesn't have to point at just one scope. A project's staging file
(`inbox/staging/<slug>.json`) holds a **list of watched listings**, one per distinct
`(store, folder_id, query, recursive)` combination:

```sh
./mitos connect --project <slug> --stage --folder-id <A>            # watch A
./mitos connect --project <slug> --stage --query "campaign"         # watch B, alongside A
```

Re-staging the **same** scope replaces just that listing (so re-running the first command above
refreshes watch A without touching watch B). A genuinely different scope is appended, not
clobbered — every prior watch stays intact. The operator console's Projects → Discovery
pane shows a **watched-scopes strip**, one row per listing, each with its own **↻ Refresh**
(replays that listing's enumeration in place) and **Remove watch** (drops it — the documents
already mapped into the graph are unaffected). Discovery itself shows the union of every watched
listing's documents, deduped by id; a document reachable through more than one watch is tagged
with a small "N watches" chip rather than appearing twice.

Watching two scopes that happen to overlap is not an error — `--stage` prints a note
(`N document(s) also appear in watch ...`) and stages both anyway. A document present in *any*
current listing is never treated as "missing" from Recovery, even if it briefly drops out of one
particular watch — see the `review` row in
[managing-state.md](../managing-state.md#the-reconciliation-toolbox) for the absence rule
(`in_scope`) this powers.

A project bound to **more than one store** (`document_store:` is a list) loops `--stage` once per
store, same as the non-staging path — pass `--store <name>` to stage just one.

## Staging without assigning to a project

You can sync a store *before* deciding which documents belong to which project:

```sh
./mitos connect --stage                  # no --project (uses a configured store)
./mitos connect --stage --backend local  # no store configured: stage local files
./mitos connect --stage --backend mock   # use a specific connector
```

Documents land in `inbox/staging/unassigned.json` — a shared pool. Open the operator console
(`./mitos review`) and navigate to **Projects** for any project: if no
project-specific staging file exists, the console shows the unassigned pool instead (under the
**Unassigned** switch in Discovery). Select the documents you want, click **Add selected (n)**,
and then click **Propose all to inbox** — the normal acceptance flow then routes them into that
project's graph.

Already-mapped documents (ones already in the project's graph) are filtered out of the checklist
automatically, so you cannot accidentally re-propose them.

## Excluding folders from staging

Some folders should never appear in the document picker or staging results — archives, drafts,
personal notes, or anything outside the project's scope. You can exclude them at two levels:

### At the server level (applies to all projects using that store)

Add `exclude_folders:` to the server entry in `registry/local/connections/servers.yaml`:

```yaml
servers:
  my-server:
    exclude_folders:
      - Archive
      - Personal
```

Each entry is a folder **name** or **ID**. Where the store has folders, entire subtrees are
excluded — if `Archive` has sub-folders, their contents are also skipped.

### At the project level (applies only to that project)

Add `exclude_folders:` directly to the project manifest:

```yaml
# registry/local/projects/<slug>.yaml
document_store: my-server
exclude_folders:
  - Drafts
  - 1BxyzFolderID   # store IDs also accepted
```

Both lists are **merged** at connect time (project entries are appended to server entries, with
deduplication). The folder picker shown when you run `./mitos connect` also omits excluded folders
so they cannot be accidentally chosen as the staging scope.

## Guides

| Store / Connection | Guide |
|---|---|
| Local filesystem (`--backend local`) | [local-file.md](local-file.md) |
| Other document suites | one guide per store in this folder (`docs/connectors/`) |
| Custom MCP Servers | [custom-servers.md](custom-servers.md) |
