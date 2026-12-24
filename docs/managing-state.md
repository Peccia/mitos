# Managing state & drift — deploy, drift & reconciliation

This is the core of Mitos. Your **registry** (the shipped `registry/` core + your `registry/local/` overlay) is the
single source of truth for everything an agent reads. **Deploy** materializes that truth into each
tool's native files on a machine. Between deploys, those deployed files can change — a tool edits
its own copy, you tweak something by hand, or a machine already had files before Mitos arrived.
This page explains exactly how Mitos tracks that, every state it can report, and how you reconcile
each one.

> **One rule underpins all of it:** the registry wins. Tools and hand-edits *propose*; nothing is
> adopted into the registry except by you. Deploy never silently throws away a change — anything it
> is about to overwrite is captured first.

## Contents
- [The mental model](#the-mental-model)
- [The lockfile: how drift is detected](#the-lockfile-how-drift-is-detected)
- [Reading a deploy plan: every state](#reading-a-deploy-plan-every-state)
- [Drift policies: protect, harvest, generated](#drift-policies-protect-harvest-generated)
- [Worked example: a first deploy onto a populated machine](#worked-example-a-first-deploy-onto-a-populated-machine)
- [The scenarios you'll actually hit](#the-scenarios-youll-actually-hit)
- [The reconciliation toolbox](#the-reconciliation-toolbox)
- [Safety rails](#safety-rails)
- [State across machines](#state-across-machines)
- [Automating an update](#automating-an-update)

---

## The mental model

```
registry/ (core) + registry/local/ (overlay) ← single source of truth
        │  compile
        ▼
   dist/<machine>/                   ← rendered artifacts (disposable)
        │  deploy --machine <name>
        ▼
   live files on the machine         ← what tools actually read
        ▲
        │  the lockfile records what was deployed + its hashes
   .deploy-lock.json                 ← per-machine, gitignored "ETag"
```

- **`compile`** validates the registry and renders every machine's targets into `dist/`. It writes
  nothing outside `dist/`. Schema validation is your first test — it fails loudly on a missing
  partial or bad field.
- **`deploy`** compares three things for every output and acts on the difference. It is the only
  verb that writes to live paths, and it records what it did in the lockfile.

## The lockfile: how drift is detected

`.deploy-lock.json` lives at the repo root (or your `--root` sandbox), is **per-machine**, and is
**gitignored** — it is local bookkeeping, not shared content. For every file it deployed it stores:

| field | meaning |
|---|---|
| `source_hash` | hash of what the registry rendered at deploy time |
| `deployed_hash` | hash of the bytes written to disk (identical to `source_hash` at deploy) |
| `drift_policy` | `protect` \| `harvest` \| `generated` (see below) |
| `sources` | the registry partial(s) the file was built from |
| `sections` | for multi-source documents, the per-section base (so an edit can be routed back to the right partial with no markers in the file). Every line of the edited file belongs to one section, text added above the first heading or at the end of a section included |

Drift detection is a **three-way comparison** — like an optimistic-concurrency ETag:

- **fresh render vs `source_hash`** → if different, *the registry changed* since deploy → **pending**.
- **live file vs `deployed_hash`** → if different, *the file was edited in place* → **drift**.
- both different → **conflict**. Neither → **unchanged**.

If there's **no lock entry** for a file but a file is already on disk, it's an **untracked existing
file**: Mitos compares the live bytes to what it would write — equal means `unchanged` (it just
records it), different means `conflict`.

## Reading a deploy plan: every state

Each line of a `deploy`/`diff` plan is `[state]  <path> — <detail>  <flag>`. The states:

| `[state]` | What it means | What deploy does |
|---|---|---|
| `create` | No file there yet. | Writes it; records it in the lock. |
| `unchanged` | Live bytes already equal the render (tracked, or an untracked file that happens to match). | Nothing to write; ensures the lock matches. |
| `pending` | Registry changed since deploy; the file wasn't touched. | Overwrites with the new render (registry wins). |
| `drift` | File was edited in place; registry unchanged. | Depends on **policy** (below): capture+overwrite, or block. |
| `conflict` | Either edited-in-place **and** registry-changed, **or** an untracked existing file that differs. | Depends on **policy**: capture+overwrite, or block. |
| `resolved` | Live already matches the registry but the lock was stale (e.g. right after `adopt`). | Re-locks; **never** needs `--force`. |
| `merge` | A TOML, JSON, or YAML config owned in part by Mitos. | Splices only the owned keys into the live file. |
| `orphan` | A file or owned config entry missing from the current plan. Retired entries appear as `<file> → <key>`. What a deleted project left never counts. | `--prune` deletes retired whole files and removes retired config keys from merged files. |
| `clone` | A project repo to check out beside its project node. | Clones if absent; fast-forwards an existing clean checkout on its manifest branch; never resets, stashes, re-checks-out, or deletes one (a dirty/detached/diverged checkout is skipped and reported). |

The two flags you'll see on `drift`/`conflict` lines:

- `<-- protected, blocked` — a `protect`-policy file drifted; deploy will **refuse** (see below).
- `<-- will capture to inbox/, then overwrite` — the in-place edit will be snapshotted into
  `inbox/` as a review candidate **before** it's overwritten, so the proposal survives.

## Drift policies: protect, harvest, generated

Every emitted file carries a **drift policy** (set in its target spec) that decides what happens
when its deployed copy drifts:

- **`protect`** — the safe default for authored prose (`AGENTS.md`, `CLAUDE.md`,
  staged skill zips). If it drifts, **deploy refuses the whole run** (exit 1) and tells you to
  resolve it. Nothing is overwritten until you decide. Override for one run with `--force` (which
  still captures the drift to `inbox/` first, unless the file is exempt — see below).
- **`harvest`** — for files a self-improving tool is *expected* to edit (e.g. a skill a tool tunes).
  On drift, deploy **captures the edit to `inbox/` and then overwrites** (registry wins), so the
  proposal is preserved for you to accept later, and the machine still converges on the registry.
- **`generated`** — knowledge-graph-derived files with no human prose: each context-tree
  project's `AGENTS_DETAILS.md`. Regenerated from the project's knowledge graph on every deploy; in-place edits are
  **overwritten silently** and are **non-adoptable** (there's no registry partial to route an edit
  back to — edit `registry/local/graph/<slug>.jsonld` instead). A picture lives there as a
  `schema:ImageObject` node beside the `DigitalDocument`s — same identifier/`isPartOf`
  rules and the same accept/removal path, a reference only (never image bytes).

  A project's **`AGENTS.md`** is a special case: it is the project's prose (a registry partial,
  **`protect`**) followed by a generated document block. The roster `Projects/AGENTS.md` is the
  same shape: `projects-index.md` prose followed by the generated project list. The two are split in the lockfile, not by
  any in-file marker (invariant #5): only the **prose** is protected and adoptable, Identity texts
  included, while the
  generated block regenerates every deploy — a hand-edit of the block never blocks a deploy and is
  silently overwritten, exactly as a `generated` file would be. So one file carries both policies,
  section by section.

**Capture exemptions:** `env` files (the intake queue must never hold secrets — their canonical
source is your `.local/` overlay), staged `.zip` skills (binary build artifacts), `generated` files
(no partial to route to), every output on the connections lane, and every merged TOML, JSON,
or YAML file are excluded from inbox capture during deploy and prune.

**Skill supporting files.** A skill's `examples/`, `scripts/`, `references/`, `templates/` and
`resources/` files deploy alongside
`SKILL.md` as their own separately-tracked outputs, each carrying the skill's own drift
policy (`harvest` on claude-code) — an edited script drifts, captures, and
adopts/harvests **back to its own file**, never to `SKILL.md`. Deploy also sets the executable
bit on files under `scripts/` when the target machine isn't Windows.

## Worked example: a first deploy onto a populated machine

This is a plan from a first real deploy where the machine already had Antigravity/Claude files:

```
deploy plan for windows-laptop (apply):
  [merge    ] ~/.claude.json — exists
  [merge    ] ~/.gemini/config/mcp_config.json — exists
  [merge    ] ~/.gemini/config/config.json — exists
  [unchanged] ~/.gemini/config/skills/example-skill/SKILL.md — untracked existing file
  [conflict ] ~/.gemini/config/skills/changelog/SKILL.md — untracked existing file  <-- will capture to inbox/, then overwrite
  [conflict ] ~/ClaudeSkills/example-skill.zip — untracked existing file  <-- protected, blocked
  [conflict ] C:/Projects/ContextTree/Projects/Example Project/AGENTS.md — untracked existing file  <-- protected, blocked
  [create   ] C:/Projects/ContextTree/Projects/AGENTS.md
  ...
  [clone    ] C:/Projects/ContextTree/Projects/Mitos/mitos — absent -> will clone

refusing to deploy: 2 protected file(s) drifted. Resolve with `adopt` / `harvest`, or pass --force.
```

Line by line:

- **`.claude.json`, `mcp_config.json`, `config.json` — merge.** Tool-owned; Mitos will splice only
  its own MCP entries in (`mcpServers.<entry>`, and the `mcp(<entry>/…)` tool grants) and leave the
  rest of each config, and any server you added under another key, alone.
- **`example-skill/SKILL.md` — unchanged (untracked).** Those files already match what Mitos would
  deploy, so there's nothing to do; they'll just be recorded in the lock.
- **`changelog/SKILL.md` — conflict, will capture+overwrite.** Differs, but its policy is `harvest`,
  so on a real run it would be snapshotted to `inbox/` and then overwritten — *not* a blocker.
- **`example-skill.zip` and `Example Project/AGENTS.md` — conflict, protected, blocked.** A file is
  already there, differs from what Mitos would write, and its policy is `protect`. These two are why
  the whole run is **refused** — nothing was written. (Note: zips are exempt from capture, so
  `--force` would overwrite the zip without an `inbox/` snapshot.)
- **`create` / `clone` lines** — new files and a project checkout; harmless.

**Why this is the expected first-deploy experience.** Mitos found pre-existing files it never wrote.
For the two `protect` ones it stops and asks you, rather than clobbering work it didn't author. You
now choose, per file, who is right — see the next two sections. This one-time **baseline** is the
intended cutover ritual; after it, the lock tracks everything and deploys are quiet.

## The scenarios you'll actually hit

**1. Baseline / cutover (the example above).** Pre-existing `protect` files block the first deploy.
For each blocked file decide:
- *The file on disk is the version you want* → `./mitos adopt <path>` to pull it into the registry, then
  re-deploy (it becomes `resolved` → relocked, no force).
- *The registry is the version you want* → `./mitos deploy --force` once (captures non-exempt drift to
  `inbox/`, then overwrites). After that, deploys are clean.
- *Neither is fully right* → reconcile by hand in the registry, then deploy.

**2. Routine update (`pending`).** You edited the registry and recompiled. Deploy shows `pending`
and overwrites the deployed copies. Nothing to think about — registry wins.

**3. A tool improved its own copy (`drift`, `harvest`).** A self-improving tool edited a
`harvest`-policy file. `diff` shows it; deploy captures it to `inbox/` and re-converges. Review the
candidate in the console and `adopt` it to keep the improvement, or just let the registry win.

**4. You edited a deployed file by hand (`drift`).** Same machinery. If it's a `protect` file the
deploy blocks until you `adopt` it (keep your edit) or `--force` (discard it). `adopt` routes the
edit back to the exact partial it came from — and if that partial is overridden by your overlay, the
write lands in `registry/local/` (your private overlay), not the public core.

For example, you fix a typo in the Security & Privacy text of Acme Web's deployed `AGENTS.md`:

```bash
./mitos adopt "<path-to-AGENTS.md>"
```

The fix lands in the shared `identity/security.md` and in no other file, whichever Identity texts the
project gets. Look at the change there: every project that gets that file receives it with its next
deploy. A paragraph or a section you add comes back too, with the text it stands under (a line above the
first heading goes with the first text). An edit that runs across two texts can't be told apart: `adopt`
changes nothing and names the files, and you make that edit in them by hand.

**5. Both sides changed (`conflict`).** You edited the file *and* the registry moved. Treat it like
#4: `adopt` to take the disk version, `--force` to take the registry version, or merge by hand.

**6. Retiring something (`orphan` → `--prune`).** Untick a skill for a project and its
deployed files become orphans — **kept** on every deploy (and reported) until you run
`./mitos deploy --prune`, which deletes them (capturing any drifted ones to `inbox/` first). `--prune` then
removes each folder those deletions left empty, up to the nearest configured machine path or project
folder, and prints `pruned dir <path>/`. A folder that still holds files Mitos did not deploy (for
example a repo checkout) is kept and reported as `kept dir <path>/ (holds files Mitos did not deploy)`;
a folder holding anything else is never removed. Deletion is never a silent side effect.

**A project you deleted in the console is different.** Its files stay where they are, on every PC: no
deploy lists them and `--prune` does not remove them. Delete them by hand if you don't want them. The
other PCs know about it once they pull the overlay. Deleting a project does not take back a text the
folder already shared, for example an Identity text in a repo's `AGENTS.md`. A hidden project is not a
deleted one: its files become orphans as usual.

**7. Configs shared with another tool (`merge`).** MCP wiring owns `mcpServers.<entry>` in
JSON or `mcp_servers.<entry>` in Codex TOML. A custom `config_files` merge owns the dotted
leaf paths in its `values` mapping. A `ca_config` merge owns its declared `key` and requires
each existing parent setting to be an object or table. Antigravity owns only its `mcp(<entry>/…)` grants in
the allow list. Mitos preserves settings outside these paths. A TOML merge refuses an
existing unowned key at the same path and reports unreadable files without printing their contents.
Mitos builds the merge in memory and writes it atomically when it changes. Edit MCP settings
in `connections/servers.yaml` and structured target settings in the target spec or the
machine profile. See [custom targets](targets/custom-targets.md#structured-configuration-files).

**8. Merge entries are tracked by key, so a removed one is reported.** Every merge path gets a
lock record of the entries it owns. The record carries `kind`, `drift_policy`, `owned_keys`,
`owned_prefixes`, `sources`, `target`, `lane`, and `shared_targets` for consumers of a shared output.
When a server leaves `document_store`, a CA setting is retired, or a setting leaves a `config_files` block,
the deploy lists the retired keys as
`[orphan   ] <file> → <key>` (a grant prefix as `<prefix>*`) and **leaves it in place**, in the
file and in the lock. `./mitos deploy --prune` then deletes exactly those dict keys and only the list
elements with a stale prefix — never the file, never the allow list itself, and nothing is captured
to `inbox/`. A server whose secret is missing is left unwired but its earlier entries are neither
orphans nor dropped from the record. Retired files remain tracked in configured and default
target roots and in registered project directories while those roots are known to the machine.

A lock written by a release before entry tracking holds a whole-file entry (no keys) for a path
such as `mcp_config.json`. While the path is still planned it is replaced by a key record on the next
deploy. If the path is no longer planned it is reported as a whole-file orphan, and `--prune` drops
its lock entry, leaves the file on disk and prints `kept <path>: MCP config written before entry
tracking — remove its entries by hand`. The first deploy after upgrading prints one
`replacing <key> in <file>: not written by Mitos` line for each MCP entry already wired, since no
record of it existed; the entry is replaced by the registry's definition.

## The reconciliation toolbox

| Command | Use it to… |
|---|---|
| `./mitos compile [--target T]` | Validate + render. Always safe; writes only `dist/`. |
| `./mitos deploy --machine M --dry-run` | **Preview** the plan and write nothing. Do this first, always. |
| `./mitos diff --machine M [--lane L] [--target T]` | A three-way drift report without deploying — see what's `pending`/`drift`/`conflict`. |
| `./mitos deploy --machine M` | Apply. Blocks on `protect` drift; captures `harvest` drift; converges everything else. |
| `./mitos adopt <path>` | Pull an in-place edit on a live file **back into the registry** (overlay-aware routing). The "keep the disk version" verb. |
| `./mitos harvest --machine M [--adopt-all]` | List `harvest`-policy drift across a machine; `--adopt-all` pulls every one into the registry. |
| `./mitos review` | The operator console (localhost): accept/reject every `inbox/` candidate against a live diff, edit the knowledge graph, browse prompts. A skill candidate's file tabs in the Skills workbench propose the **full replacement set** for its supporting-file folders (`examples/`, `scripts/`, `references/`, `templates/`, `resources/`) — omitted (untouched candidate) leaves existing files alone, an explicit empty set deletes them all on accept. Edits the working tree; its header's Pull and Commit sync the overlay with its hub, and nothing else commits. The Projects view's Discovery panel, above the documents table, switches between **Discovery** (staged docs not yet mapped — the union of every *watched listing* a project has staged; `inbox/staging/<slug>.json` can hold more than one, see [connectors/README.md](connectors/README.md#watching-more-than-one-folder-or-query)) / **Recovery** (docs dismissed from Discovery, or auto-dismissed when an accepted removal drops them from the graph — otherwise they'd resurface in Discovery from the untouched staging snapshot). Dismissed/removed docs live in `inbox/staging/<slug>.dismissed.json` (or `unassigned.dismissed.json`, mirroring the staging pool fallback); Restore in Recovery deletes the entry so the doc reappears in Discovery. Each Recovery row is annotated `in_scope`: `True` if still reachable through any current watch, `False` if provably gone (a full/unscoped listing, or that doc's own recorded watch, no longer lists it — offered a **Remove**/bulk **Clear missing** action), `None` if no listing can speak for it yet. A **scoped** listing's silence about a document outside its own scope never counts as proof — only a full enumeration, or the specific watch that once produced the doc, can. **Permanently dismiss** hides a row for good (undo means hand-editing the sidecar); nothing here ever deletes from the actual document store. |
| `./mitos deploy --machine M --force` | Let the registry win over `protect` drift (captures non-exempt drift first). |
| `./mitos deploy --machine M --prune` | Delete orphans, for example the files of an unticked skill (capturing drifted ones first), then the empty folders they leave. |

`adopt` only works on **text** files. It refuses, with the right instruction, on: `env` files (edit
`.local/` or the env template), staged `.zip` skills (edit the skill and recompile),
`generated` graph-tree files (edit `registry/local/graph/<slug>.jsonld`), and JSON/YAML configs (edit
`registry/local/connections/servers.yaml`).

## Safety rails

- **Dry-run by default in your head.** `--dry-run` prints the full plan and writes nothing. The plan
  is the contract — read it before applying.
- **OS guard.** Deploy refuses when the machine profile's `os:` doesn't match the host (it won't
  write a Linux machine's paths onto Windows). Rehearse cross-machine with `--root <dir>`.
- **`--root <dir>` sandbox.** Redirects every write — files, the lockfile, and `inbox/` captures
  (to `<root>/registry/local/inbox/`) — into a throwaway tree. The way to rehearse any deploy
  safely.
- **Example-machine guard.** The shipped `machines/example-*.yaml` are templates (`example: true`).
  A real deploy of one is refused; copy it into `registry/local/machines/`, rename it, drop
  `example: true`, and deploy that. Once you have a real machine, `compile` skips the examples.
- **Example-project guard.** The shipped `registry/projects/example-project.yaml` is a sample
  (`example: true`). It renders on a fresh clone (so the quick-start shows a worked example), but
  steps aside automatically as soon as you add your own projects under `registry/local/projects/`
  — so a configured fleet's roster and context tree never list the sample. Same spirit as the
  machine guard, but keyed off "you have overlay projects" rather than a per-deploy refusal.
- **Lanes.** `--lane content` covers registry prose and target settings. `--lane connections`
  covers MCP wiring and env files. The default `all` covers both.
- **`--target T`.** Restrict deploy or diff to the given target and its shared outputs.
  Prune first computes orphans from the full machine plan, then applies the lane and target
  filters to the lock record. Older records without scope fields retain their previous behavior.

## State across machines

The lockfile is **local and gitignored** — each machine keeps its own; it is never shared. What
*does* travel is your registry overlay (`registry/local/`) — which now includes `inbox/` inside
it, so drift candidates and staged document listings move to your review PC via a single
`./mitos sync push` / `./mitos sync pull`. See [`lan-sync.md`](lan-sync.md) for the sync setup.

> Capture → review → accept → commit → sync → deploy elsewhere. That loop — drift surfaced on any
> machine, gated by you, folded back into the one source of truth — *is* the project.

---

## Automating an update

`./mitos update --machine M --json` is the unattended form of `./mitos sync pull`, for a caller that
reads data instead of prose (such as a harness updater or scheduled runner). It runs **core pull → overlay pull →
deploy**, stops at the first failure, and prints exactly one `schema: 1` JSON object on stdout

(all deploy prose goes to stderr). The exit code is 0 only when the outcome's `ok` is true; 2
means an unknown machine.

It never passes `--force` or `--prune`, never pushes, and never adopts:

- **Core pull** is `git pull --ff-only`. With tracked edits in the core checkout it skips the
  pull (`core.skipped_reason: "dirty"`) and still deploys. A `--scheduled` run with a dirty core
  does nothing (`skipped: "core dirty (scheduled)"`). When the pull moves `HEAD`, the rest runs
  in a fresh interpreter so the new compiler code does the deploy. If `build/requirements.txt`
  changed, it stops before deploying: reinstall the venv, then re-run.
- **Overlay pull** is the same `pull --rebase` as `./mitos sync`. A dirty overlay (for example an
  uncommitted `inbox/` capture) skips the pull and deploys the working tree
  (`overlay.skipped_reason: "dirty"`). A leftover rebase or a pull conflict stops the run for
  you to resolve by hand.
- **Deploy** refuses on protected drift exactly as `deploy` does, and reports the paths under
  `deploy.blocked`. One protected drift freezes every later update for that machine until you
  `adopt` or `harvest` it.

Deploys are serialized per repo by `.deploy-lock.json.lock`, since every machine's section
shares one `.deploy-lock.json`. A second deploy waits up to 10 s, then fails with
`deploy in progress (pid …)`. A lock older than 15 minutes is treated as stale and broken.
Previews (`--dry-run`) never take the lock.
