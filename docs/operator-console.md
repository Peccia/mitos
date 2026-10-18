# Mitos Operator Console Guide

The Mitos **Operator Console** is a local web app for reviewing proposals, mapping documents into your knowledge graph, and editing skills, agents and prompts. Nothing it does reaches the registry until you accept it in the Inbox.

Run the console to:
1. Review and accept self-improvement proposals or drift from your tools (**Inbox**).
2. Curate and map workspace files into your projects' knowledge graphs (**Knowledge Graph**).
3. Browse, create, and edit skills, including their supporting files (**Skills**).
4. Search, compose, and copy-paste registry prompts for one-shot chat sessions (**Prompt Library**).
5. Compile the registry and deploy to a machine directly, with a plan preview before you
   confirm and a live log of what ran (**Status bar**, above every tab).

---

## 🚀 Launching the console

The console runs locally on your loopback interface (`127.0.0.1`) and does not listen on the public network. Launch it from the root of your Mitos repository using the virtual environment's Python interpreter:

```bash
# Linux / macOS
build/.venv/bin/python build/compile.py review

# Windows (PowerShell)
build/.venv/Scripts/python.exe build/compile.py review
```

### Options:
- `--port <number>`: Change the local port (default is `8765`). Useful if another application is binding to the default port.
- `--no-open`: Start the server without automatically launching your default web browser.

---

## ⚙️ The Status Bar: Compile & Deploy

A slim bar sits above every tab: a **Compile** badge (green "Compiled" when `dist/` matches
the current registry, orange "Compile needed" otherwise) and a machine selector for the
**Deploy** button. Both actions also live as icon buttons in the sidebar footer, next to
Reload.

- **Compile** (⚙ icon) runs the registry render into `dist/` and opens the log drawer with
  the result — the same work `compile.py compile` does from the CLI.
- **Deploy** (↓ icon) first shows a **plan preview**: every output's classification
  (`create`/`unchanged`/`drift`/`conflict`/…), orphans, skill warnings, and repo clones for
  the selected machine — exactly what `deploy --dry-run` would print. Protected drift is
  flagged but never silently bypassed: the console never sends `--force`, so a blocked file
  still blocks the deploy (resolve it with `adopt`/`harvest` first). Click **Confirm &
  Deploy** to run it for real; a log drawer tracks progress and the final result.
- `--force`, `--prune`, and scoped `--lane`/`--target` deploys stay CLI-only — those bypass
  safety checks or narrow the deploy in ways that deserve a typed, deliberate command rather
  than a button.
- Only one compile or deploy runs at a time; starting a second while one is in flight is
  refused, not queued.

### ⚠️ Registry Load Warnings Banner

If the registry loader encounters non-fatal configuration anomalies, a prominent **Registry Warning(s)**
callout banner appears across the top of the console:
- **Retired `user.yaml` keys**: Warnings if retired keys such as `default_deliverables` are found, naming the exact line to remove.
- **Retired graph predicates**: Alerts if any project graph contains retired predicates (`peccia:deliverable`, `peccia:requirementsCoverage`, `peccia:orgDomain`), prompting you to run `./mitos graph strip-retired --all` (or `python build/compile.py graph strip-retired --all`).
- **Unknown targets**: Alerts if a machine profile lists an unknown or missing target adapter, which safely skips deployment for that target on that machine.

---

## 📥 The Inbox Tab: Drift & Candidate Review

When a self-improving tool refines its own copy of a skill, or when you edit a deployed file, the changes are captured in your overlay inbox (`registry/local/inbox/`) as **candidates**.


### 🔍 Diffs & Review
- The Inbox lists all pending candidates with their capture timestamps, target tools, and logical paths.
- Selecting a candidate shows a live **Diff View** comparing the proposed changes with the version currently in your registry.
- A **Routing System** determines if the change can be applied automatically:
  - **Acceptable**: Plain Markdown prose edits (e.g. edits to a skill body or identity partial) can be accepted directly. Accepting updates your registry overlay (`registry/local/`) and marks the candidate as resolved.
  - **Unacceptable**: Generated MCP configurations (like `mcp_config.json` or `config.json` permissions) can't be accepted — make the change in `connections/servers.yaml` instead. The console says where the manual change must land. Project and machine candidates (`kind: project`, `kind: machine`) are accepted like any other.

- **Supporting files**: A skill candidate that carries a replacement file set lists each added, changed or removed file with its own diff, beneath the `SKILL.md` diff.
- **Machine candidates**: A `kind: machine` candidate (from the Permissions view) diffs the whole profile; accepting rewrites only its `skills:` block.

### 📜 Staleness & Decisions
- **Stale Detection**: If you edit your registry directly while the console is open, it automatically flags inbox candidates as `stale` if they were captured against an older base hash. For a candidate's supporting files that means the files **on disk** at that moment — a script you edited by hand after proposing flags the candidate rather than being overwritten on Accept.
- **Procedural Memory**: When you Accept or Reject a candidate, the decision (including an optional text explanation) is appended to `registry/local/inbox/decisions.jsonl`. This log serves as historical procedural metadata for future agent iterations.

---

## 🌐 The Knowledge Graph Tab: Document Curation

The **Knowledge Graph** tab is Stage 3 of mapping your workspace documents into schema.org JSON-LD indexes.

### 📋 Using the Curation Checklist
1. First, stage your document list using the connector CLI (see [Connectors & Document Stores Guide](connectors/README.md)):
   ```bash
   python build/mitos.py connect --project <project-slug> --stage
   ```
2. Open the **Knowledge Graph** tab and select your project from the list. (The shipped
   `example: true` sample projects appear here only on a fresh clone — as soon as your
   overlay defines its own projects they step aside, the same convention the compiler
   and the Prompt Library apply.)
3. The console lists all staged files (either from the project-scoped staging file or the unassigned staging pool `unassigned.json`). Files that are already mapped are automatically filtered out.
4. Select the checkboxes for the authoritative documents you want to provide to your agents (e.g. project specifications, designs, or logs).
5. Click **Propose selected**. This writes a `kind: graph` candidate into your Inbox.
6. Navigate to the **Inbox** tab, review the candidate's canonical JSON-LD diff, and click **Accept**. This writes or updates `registry/local/graph/<project-slug>.jsonld`, which renders into the project's `AGENTS.md` and `AGENTS_DETAILS.md` on your next deploy.

### 🖼️ Document type and images
The document editor carries a **Type** dropdown over the supported kinds (`document`,
`spreadsheet`, `presentation`, `form`, `pdf`, `markdown`, `image` — `graph.KNOWN_DOC_TYPES`).
A document added by hand with **+ Doc** starts on `document`; an existing or staged one keeps
the kind its store reported (an untyped one shows `(unset)` rather than being typed silently
on edit, and a store kind outside the list stays selectable). Only non-`document` kinds are
labeled in the generated `AGENTS.md`/`AGENTS_DETAILS.md` lines. A PNG/JPEG/GIF/WebP kind
arriving from a store or the API (`png`, `image/png`, …) is normalized server-side to `image`
and stored as a `schema:ImageObject`. **Apply refuses an image with an empty Description** — for a picture,
the description is the only text a harness can match it on. Images are edited, removed, and
recovered exactly like any other document; editing never strips a stored link (`webUrl` is
preserved when the editor omits it).

### 🗂️ Discovery and Recovery

The left column is tabbed: **Discovery** (staged files not yet mapped — the checklist above) and
**Recovery** (files dismissed from Discovery, or auto-dismissed when an accepted removal drops
them from the graph). A staged file's own **Dismiss** action (per-row, or **Dismiss selected**
for a batch) moves it to Recovery instead of proposing it — useful for staged noise (screenshots,
scratch files) you never intend to map. Because staging snapshots are never pruned, a document
you remove from the graph would otherwise resurface in Discovery the moment it's unmapped again;
accepting a removal auto-dismisses it into Recovery instead, tagged **Removed** (a manual dismissal
is tagged **Dismissed**). **Restore** in Recovery clears the dismissal so the file reappears in
Discovery and can be mapped again. Dismissals live in `inbox/staging/<slug>.dismissed.json` (or
`unassigned.dismissed.json`), mirroring the same project/unassigned pool fallback as staging
itself.

**Permanently dismiss** (Recovery, per row) hides a document for good: the sidecar record stays
(so Discovery keeps filtering the id out) but the row leaves the Recovery list, and there is no
in-console undo — reversing it means editing the `.dismissed.json` sidecar by hand. Nothing is
ever deleted from the document store; the console is not a filesystem actor.

**Watching more than one folder or query.** A project isn't limited to one staged scope —
`inbox/staging/<slug>.json` holds a *list* of watched listings, each its own
`(store, folder_id, query, recursive)`. Discovery shows a **watched-scopes strip** above the
staged rows, one entry per listing (its scope, staged-at timestamp, doc count), each with its own
**Rename**, **↻ Refresh** and **Remove watch**. Refresh replays that ONE listing's enumeration — it runs
`build/mitos.py` as a *subprocess*, so the connector never enters the console's own import graph
(invariant #11). Remove watch drops the listing from the file; anything already mapped into the
graph is unaffected, only what Discovery *offers* changes. The first stage of a scope still
happens in a terminal (it may need an interactive OAuth consent); until at least one watch
exists, Discovery shows the copyable command instead. A document reachable through more than one
watch appears once in Discovery, tagged with a small "N watches" chip (hover it to see which
watches by name) — watching two overlapping scopes is never an error, `--stage` just notes the
overlap and stages both.

**Naming a watch.** A raw `folder 1u7GX8M9UZDJlMn7m-2-arxO_QQRPYV8n` says nothing about what's in
it, and several of them side by side say even less. **Rename** gives a listing a human name
(`label` on the listing, ≤60 chars), which then leads its row with the scope demoted to the meta
line beneath — the identifier the system acts on is never hidden, just no longer the headline. The
label is **cosmetic**: identity stays the derived `scope_key` (`store`/`folder_id`/`query`/
`recursive` — `staging.scope_key`), so renaming can't change which documents a watch holds, can't
disturb a sibling watch, and a later Refresh replays the same scope and keeps the name
(`bootstrap.stage_listing` carries the label across a re-stage). Names are free text and not
unique-checked. Submitting an empty name clears the label and the row falls back to its derived
scope — that's the undo. Like Remove watch, it's console-only (`POST /api/graph/rename-watch` →
`review.rename_watch`) — a pure file edit with no connector involved, so a CLI verb would just be
a second way to write the same line.

**Documents that left the store.** Recovery cross-checks its rows against every CURRENT watched
listing and badges any doc absent from all of them as **Not in any watched scope**, offering
**Remove** (per row) and **Clear missing** (bulk) to stop tracking them. This is deliberately
*not* automatic: deletion stays an explicit click (invariant #9), and the check only speaks when
it can prove something. Absence is provable two ways — a FULL (unscoped) listing exists and
doesn't contain the doc (its silence is conclusive, it enumerates everything), or a SCOPED
listing exists that is itself the one this doc's own recorded provenance says produced it, and it
no longer contains the doc (that specific watch lost it). A doc still reachable through *any*
other current listing is never flagged, even if it just dropped out of the watch that first
surfaced it — presence anywhere always wins over absence from one scope. The server re-verifies
this before clearing anything, so a stale browser tab can never purge a document that's still
live in some watch.

### Goals on a Work item

The effort editor's **Goal** box has a `+`. It breaks the goal out into a numbered list, each goal
just its text; `+` below the list adds one, `×` removes one, and with a single goal left the editor
returns to the one box. A document can be filed under a goal: the document editor's Parent
dropdown, a row's move select and the bulk **Move to** bar list `Work › Goal n`. Removing a goal
returns its documents to the Work item, and the Knowledge Graph tab shows them there as soon as the
removal is in the draft. A goal edit is a `kind: graph` candidate like any other; its Inbox card
shows `Effort <id>: goals n → m` and `k document(s) return to the Work item`.

### ✔️ Done state on efforts

The effort editor has a **Mark as Done** checkbox and an **Implemented Document ID** field. Done
is the effort's completion state (`schema:creativeWorkStatus`). The only allowed value is
`done`; an effort with no status is active. The Implemented Document ID must be a document
mapped in the same project, and it only works with Done ticked. The server rejects an unknown
status, an Implemented Document ID without Done, and an ID that matches no document. Like every
other edit, marking an effort Done creates a `kind: graph` candidate in the Inbox. Once
accepted, the effort's registry row shows a **Done** badge and an `Implemented Document: <id>`
line. Before that, the Inbox card shows the change as `Effort <id>: active → done`.

Other edits won't clear Done. If an effort edit leaves out `status` or `evaluation`, the stored
values stay; sending an empty value clears them. An accept merges only the efforts that
candidate touched, so accepting an older candidate later won't undo Done.

In **Tweak & map**, the identity peek may find an Implemented Document fragment for an effort in
this project. If it does, the card also shows **Mark effort as Done with this Implemented
Document**. The checkbox starts unticked, because mapping a document doesn't change an
effort's status by itself. If you tick it, the effort edit goes into the same draft, so one
proposal carries both the mapping and the Done change. From the CLI, `python build/compile.py
graph --project <slug> --complete-effort <id> [--evaluation-doc <doc-id>]` proposes the same
change without writing the graph.

---

## 🧩 The Skills Tab: Skill Cards

The **Skills** tab is a card grid over every skill in your registry — one card per skill, with
its description and target chips (which tools it deploys to).

The grid opens **scoped to your machines**: only skills a machine in your registry would
actually deploy. That is the same question `deploy` answers, so both gates apply — a skill's
`targets:` *and* its `requires_server:` connection. Switch the **All** chip to browse the whole registry.

The per-target chips beside it come from the targets your machines *declare*, not every adapter
Mitos supports: a filter that can only ever empty the list isn't a filter. A fresh clone with
no machine profile yet shows everything. The card face carries only what *distinguishes* one skill from another;
every skill's uniform detail lives in one reusable **properties drawer** that slides in from the
right (**Properties**, or Esc to close). Version/author/license/platforms are rarely-consulted
provenance, so they sit there as a single compact line rather than a grid of cards.

- **Edit prompt →** (card or drawer): Opens the skill's body and its authoring metadata —
  description, version, category, and target checkboxes — in the Contextual Editor (Prompt
  Library). Saving proposes a `kind: drift` candidate into the Inbox. A skill's *structural*
  placement — its supporting files — is edited in the full-size editor (below), not here.
- **Edit files →** (drawer): Opens the **full-size file editor** — a file list beside one editor,
  listing `SKILL.md` (its body) and every supporting file (`examples/`, `scripts/`, … deployed
  alongside `SKILL.md` and bundled into claude.ai zips). Switching files keeps what you typed.
  **+ Add file** takes a path under one of those folders; **Upload…** reads UTF-8 text files and
  auto-routes each to `scripts/` (`.py`/`.js`/`.sh`/`.ps1`) or `examples/` (everything else);
  binary files are rejected with a warning. **Save to inbox** proposes `SKILL.md` and the **full
  replacement set** of supporting files as one candidate — leave the files untouched to propose
  no change to them; delete every one to remove them all on accept. **Revert** discards the
  edits; **Close** goes back to the skill and keeps them.
- **+ New skill**: A one-screen form — name (slug), description, category, target checkboxes,
  and a Supporting Files editor — feeding into the
  Contextual Editor for the body. Creating proposes a `kind: new` candidate; nothing is written to
  `registry/` until you Accept it in the Inbox, and it always lands in your private overlay
  (`registry/local/skills/<name>/SKILL.md`), never core.

### 🌲 Context Tree in the Console

On the Skills tab, the **Context Tree** button toggles a visual browser for machines that deploy `context-tree`:
- **Machine Selector**: Switch between machines configured with `context-tree` to see their planned directory trees.
- **Tree Explorer**: Inspect the deployed context tree with the folder common to every file collapsed, normally the project roster `AGENTS.md` and one folder per project, each file's full deploy path in its path chip. View rendered file contents and verify navigation hierarchies before deploying.

### 🔑 Permissions in the Console

The **Permissions** button (beside **Context Tree**) shows what reaches each machine, and why. The
left list switches between **Machines**, **Targets**, **Agents** and **Skills** (with counts, one
filter); the right panel describes the selection. Reach and reason come from the same gate a deploy
uses (`planner.skill_gate`), so the view cannot say something a deploy does not do — after a hand
edit to `registry/local/`, use **Reload from disk**.

- **Machine**: per target, every skill that targets it, with ✓/✗ and the reason (*excluded by this
  machine's `skills:` exclude list*, *needs the `gws` connection…*), plus the machine's agents.
- **Target / Agent / Skill**: who runs it, who targets it, and its scope, bound projects and required
  connection — each with a link to the editor that owns it (**Edit agent**, **Edit targets**,
  **Edit scope**, a project chip → its properties).
- **Curating a machine**: on a machine with a profile under `registry/local/machines/`, each skill
  row has a deploy checkbox. Changes are a draft — marked with a dot, kept when you leave the view,
  discarded with **Revert** — and **Save to inbox** proposes a `kind: machine` candidate that
  rewrites only the profile's `skills:` block. `claude-app` (you choose at upload time), skills gated
  on a missing connection, and example machines have no checkbox.

### 🤖 Agents in the Console

The Skills toolbar includes an **Agents** view toggle to manage subagent personas across supported harnesses:

- **Agents View & Grid**: Clicking **Agents** swaps the grid from skills to agent cards, sharing the search input to filter agents by name, description, or goal.
- **Agent Cards**: Each card displays the agent's name, description, **Goal** (intended outcome), assigned skills (each clickable to view that skill's card and drawer), and the machines where the agent is active.
- **+ New agent / Edit agent**: Forms providing inputs for portable fields (`name`, `description`, `goal`, `skills`) and named harness blocks (e.g. `claude-code: {tools: [...], model: ...}`). **Edit agent** hosts the same full-size editor as a skill's files, listing the agent's one `<name>.md`; **Save agent**, **Revert** (restores the registry copy) and **Cancel** (keeps your draft).
- **Skill Compatibility Warning**: The skills picker checks whether selected skills deploy to all targeted harnesses and displays inline warnings if a chosen skill is missing from any target.
- **Draft Preservation**: Like skill forms, agent forms maintain in-memory drafts that survive re-renders and tab switches until saved or cancelled.
- **Inbox Proposal Flow**: Submitting writes a `kind: new` or `kind: drift` candidate to `registry/local/inbox/`. Once proposed, review the candidate's diff in the **Inbox** tab and click **Accept** to write or update `registry/local/agents/<name>.md`.

---

## 📚 The Prompt Library Tab: One-Shot Composition

The **Prompt Library** acts as a scratchpad and library for one-shot chat sessions in tools that Mitos does not deploy directly to (like standard web/desktop chat interfaces).

- **Browse & Filter**: Access all authored Skills, first-class Prompts, and Partials (identity/context) from your registry. Like the Skills tab, the Library opens **scoped to your machines** — a coding-harness box isn't handed context-tree partials (`projects-index.md`, `operating-rules.md`) if it doesn't deploy them; the **All** chip reveals them. The scope pair only appears when something is actually being withheld. Kind/category chips reflect what the active scope contains, so a chip never yields an empty list. A prompt with no `targets:` is console-only by design and always shows. The list-scoped filter box narrows what's visible in the current tab. Example-project context partials are listed only on a fresh clone — once your overlay defines its own projects they step aside, like everywhere else in Mitos.
- **Find anything (Ctrl/⌘K)**: Opens a command palette that searches every skill, prompt, and partial at once, from any tab — pick a result to jump straight to it in the Prompt Library.
- **Favorites**: Toggle the star icon to pin a skill or prompt to your favorites list (drag to reorder, or use **Manage** for batch-unpin). Pins persist to `registry/local/prompt-favorites.yaml` and sync across sessions/devices.
- **Fillable inputs on copy**: A prompt body may carry `{{tokens}}`. Mitos-owned tokens are handled for you — the personalization tokens (`{{user_given_name}}`, `{{user_email}}`, …) are substituted from `user.yaml` exactly as a deploy would expand them, and the machine-scoped ones (`{{project_root}}`, `{{skills_root}}`, `{{returns_root}}`, `{{returns_container}}`, `{{connection}}`) are left literal, since a copied prompt goes to a chat app rather than a machine. **Every other `{{token}}` is treated as a fillable input**: copying opens a small modal asking for each one, then puts the filled text on your clipboard. Leave a field blank to keep its `{{token}}` literal, so an incomplete prompt is visibly incomplete rather than silently missing a word. A prompt with no custom tokens copies immediately, with no modal. Write **`{{#name}}`** instead of `{{name}}` for a **multi-line** field (Enter types a newline; copy with the button): both forms share one field and fill every occurrence. `{{#name}}` is console-only — a deploy never matches it, so a deployed prompt keeps it as written.
- **Contextual Editor**: Select an item to edit it — a line-numbered textarea with a markdown toolbar (Bold/Italic/Code/Link/Heading/List) and a sanitized live preview toggle.
- **+ New prompt**: Click the button above the prompt list to scaffold a brand-new prompt. Fill in its name, description, version, category, target checkboxes, and body. Creating it proposes a `kind: new` candidate; nothing is written to `registry/` until you Accept it in the Inbox, and it always lands in your private overlay (`registry/local/prompts/<name>.md`). This is for *brand-new* prompts, whereas **Save to inbox** edits an *existing* one.
- **Unsaved drafts**: An edit you have not saved stays in your browser, along with the registry text it started from. When that registry text changes (a prompt updated on disk, a deploy, **Reload from disk**), the next load or refresh files the draft to the Inbox as a candidate, shown beside the current text, and removes it from the browser. **Copy** then puts the current registry text on your clipboard and says your older draft is waiting in the Inbox, for as long as that Inbox item is open. Accept or reject the item there.
- **Save to inbox**: If you refine an existing prompt and want to save it as a permanent registry asset, type a short reasoning note and click **Save to inbox**. It will land in the **Inbox** tab as a new candidate for review.
