# Mitos Operator Console Guide

The Mitos **Operator Console** is a local web app for reviewing proposals, mapping documents into your knowledge graph, and editing skills, agents and prompts. It has four views: **Inbox**, **Projects**, **Skills** and **Prompt Library**, under one header. Content, manifest and machine edits go through the Inbox before they reach the registry, while **New project** scaffolds a manifest into your overlay, **Permanently Delete Project** removes a project from it, and **Pull** and **Commit** sync the overlay with its hub.

Run the console to:
1. Review and accept self-improvement proposals or drift from your tools (**Inbox**).
2. Curate and map workspace files into your projects' knowledge graphs (**Projects**).
3. Browse, create, and edit skills, including their supporting files (**Skills**).
4. Search, compose, and copy-paste registry prompts for one-shot chat sessions (**Prompt Library**).
5. Compile the registry and deploy to a machine directly, with a plan preview before you
   confirm and a live log of what ran (the **header**, above every view).

The shared components, design tokens and type roles the console draws from are listed in [console-components.md](console-components.md).

---

## 🚀 Launching the console

The console runs locally on your loopback interface (`127.0.0.1`) and does not listen on the public network. Launch it from the root of your Mitos repository:

```bash
./mitos review
```

For other ways to run Mitos (virtualenv interpreter paths or putting `mitos` on your `PATH`), see [Running Mitos](../README.md#running-mitos).

### Options:
- `--port <number>`: Change the local port (default is `8765`). Useful if another application is binding to the default port.
- `--no-open`: Start the server without automatically launching your default web browser.

---

## ⚙️ Header, theme and Appearance

One header sits above every view. At the left it names the console and the current view
(`mitos / skills`); then the **Compile** badge (green "Compiled" when `dist/` matches the current
registry, orange "Compile needed" otherwise) and the machine selector for the **Deploy** button; at the
right **Reload**, **Compile**, **Deploy**, **Pull** and **Commit**, then **Appearance** and the **Dark/Light** toggle. The sidebar
keeps the four view icons, the pending count and the registry root.

Explanations sit behind a round **?**, the help mark, beside the setting they belong to. For example, beside
**Scope** in a skill's properties: point at the mark, tab to it or tap it, and its text shows for as long as you
stay. **Esc** closes the text and nothing else; a second **Esc** closes the dialog, as usual. Warnings, errors,
reasons and "nothing here yet" texts are always on screen.

- **Dark/Light** switches every view between the two palettes of the design system and saves the choice in
  your overlay `registry/local/user.yaml`, so a restart or a different browser opens the same theme. Until
  you press it the console follows the system setting.
- **Appearance** opens a panel from the right (it does not dim the view): the border's
  colour and strength, the **Button outline**, and the four accents (primary, secondary, pending, error), for
  the theme you are in. **Button outline** is the line around every button without a fill, except the star in
  the Prompt Library; the border settings are for cards, tables and inputs and change no button. Mitos uses
  each colour exactly as you set it, so a faint one gives faint buttons. Every change shows at once; **Save** keeps it, **Cancel** returns to what was saved, **Reset** loads the design
  system's defaults (Save then stores nothing for that theme). The dark and the light theme keep separate
  values.
- Both are stored in a `console:` block of the overlay `user.yaml`:

  ```yaml
  console:
    theme: dark                 # dark | light; absent = follow the system setting
    appearance:
      dark: {border: "#94a3b8", border_strength: 20, button_outline: "#7c8ba1"}   # only what you changed
      light: {border: "#e2e8f0"}
    skill_filters: ["-review"]  # saved Skills filters
  ```

  The block is read leniently: a malformed part is a load warning and is dropped, so a style setting can
  never stop the registry loading, compiling or deploying. It is never a `{{user_*}}` token and never
  appears in a deployed file.

- **Compile** runs the registry render into `dist/` and opens the log drawer with
  the result — the same work `./mitos compile` does from the CLI.
- **Deploy** first shows a **plan preview**: every output's classification
  (`create`/`unchanged`/`drift`/`conflict`/…), orphans (never the files of a project you deleted), skill warnings, and repo clones for
  the selected machine — exactly what `./mitos deploy --dry-run` would print. Protected drift is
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
- **Retired graph predicates**: Alerts if any project graph contains retired predicates (`peccia:deliverable`, `peccia:requirementsCoverage`, `peccia:orgDomain`), prompting you to run `./mitos graph strip-retired --all`.
- **Unknown targets**: Alerts if a machine profile lists an unknown or missing target adapter, which safely skips deployment for that target on that machine.
- **Retired prompt `targets:`**: Warns for each prompt whose frontmatter still has a `targets:` key (empty or not). Prompts are used from the Prompt Library only and never deploy; the key is ignored. Delete it.
- **Retired manifest `prompts:`**: Warns for each project manifest that still lists `prompts:`. The list is ignored (prompts never deploy); delete it.

---

## 🔄 Pull and Commit

**Pull** and **Commit**, beside **Deploy** in the header, keep the overlay (`registry/local`, your private
git repo) in step with its hub. They run `./mitos sync` for you, on the machine the overlay itself records
(`git config mitos.machine` inside `registry/local`), **not** the machine in the Deploy selector.
Neither deploys: after a Pull, press **Deploy** when you want the harness files rewritten.

- **Pull** brings the overlay up to date and reloads the console, so a prompt another machine pushed shows
  in the Prompt Library at once, with no restart. If the overlay holds uncommitted changes it pulls nothing
  and names the changed files; commit them first.
- **Commit** opens a dialog that lists every changed file, a **Message** field, **Cancel** and **Commit**.
  It commits all of them under your message, rebases the commit onto the hub's and pushes it. An empty
  message asks for one and commits nothing. When the hub holds commits this machine lacks, the dialog says so
  first ("The hub holds 1 commit this machine lacks — they are pulled in first, then your commit is
  pushed"). With no changes it says **Nothing to commit**, and it says when this machine holds commits the hub
  lacks (`./mitos sync` publishes them).
- **A conflict** (the hub's commits and yours change the same lines) stops, names the conflicting files and
  pushes nothing. The console undoes the stopped rebase, so the overlay is exactly as it was before the
  press; a commit you just made stays on this machine, unpushed. Resolve it with `./mitos sync` in a
  terminal. The console never forces a pull or a push.
- While a Compile or Deploy runs, Pull and Commit answer "an operation is already running" and do nothing.

The overlay is the only thing they touch: the Mitos checkout and your project repos are never pulled or
committed from the console.

## 📥 The Inbox View: Drift & Candidate Review

When a self-improving tool refines its own copy of a skill, or when you edit a deployed file, the changes are captured in your overlay inbox (`registry/local/inbox/`) as **candidates**.

The Inbox is a **list column** at the left and the selected candidate at the right, like the other views: the column's title carries the pending count, a **Filter candidates…** box (with a clear control) narrows the rows by a candidate's path, kind and source machine or tool as text, and **‹** collapses the column (this browser remembers it). The selected candidate's header, chips and diff fill the rest.


### 🔍 Diffs & Review
- The Inbox lists all pending candidates with their capture timestamps, target tools, and logical paths.
- Selecting a candidate shows a live **Diff View** comparing the proposed changes with the version currently in your registry.
- A **Routing System** determines if the change can be applied automatically:
  - **Acceptable**: Plain Markdown prose edits (e.g. edits to a skill body or identity partial) can be accepted directly. Accepting updates your registry overlay (`registry/local/`) and marks the candidate as resolved.
  - **Unacceptable**: Generated MCP configurations (like `mcp_config.json` or `config.json` permissions) can't be accepted — make the change in `registry/local/connections/servers.yaml` instead. The console says where the manual change must land. Project and machine candidates (`kind: project`, `kind: machine`) are accepted like any other.
  - **A captured project page**: Accepting an edit made in a deployed `AGENTS.md` changes only the file it was made in, for example the shared Security & Privacy text, whichever Identity texts that project gets. An edit that runs across two texts has to be made in the files by hand.

- **Supporting files**: A skill candidate that carries a replacement file set lists each added, changed or removed file with its own diff, beneath the `SKILL.md` diff.
- **Project candidates**: When a project edit changes its Identity texts, the candidate says which texts it adds
  and leaves out, repeats the warning for a personal one, and reminds you to deploy on each PC after you accept it.
- **Machine candidates**: A `kind: machine` candidate (from the Permissions view) diffs the whole profile; accepting rewrites only its `skills:` block.

### 📜 Staleness & Decisions
- **Stale Detection**: If you edit your registry directly while the console is open, it automatically flags inbox candidates as `stale` if they were captured against an older base hash. For a candidate's supporting files that means the files **on disk** at that moment — a script you edited by hand after proposing flags the candidate rather than being overwritten on Accept.
- **Procedural Memory**: When you Accept or Reject a candidate, the decision (including an optional text explanation) is appended to `registry/local/inbox/decisions.jsonl`. This log serves as historical procedural metadata for future agent iterations. A deleted project gets a line there too, with its name, its id, the time and the files that went.

---

## 🌐 The Projects View: Document Curation

The **Projects** view is Stage 3 of mapping your workspace documents into schema.org JSON-LD indexes.

### 🧭 The list, the header and the dialogs

- **The project list** is a column at the left: the title **Projects** with the project count, a filter
  box with a clear control (**×**), each project's document count (and draft count), and **+ New**. The
  **‹** control collapses the list and gives its width to the project; **›** brings it back, and the choice
  is remembered in this browser (`localStorage`).
- **The project header** names the project, its id chip (the slug), the `overlay` and
  `hidden` badges and a chip for its document store, then one line of counts: documents mapped,
  repositories and bound skills. A **bound skill note** chip appears when a bound skill has no effect (a
  global skill) or is unknown, and opens View config. **View config** and **Edit properties** sit at the right.
- **View config** opens a panel under the header with the project's description, its document store, its
  bound skills (with the *no effect* and *unknown* notes) and its linked repositories with each repository's
  description; press it again to close the panel.
- **Edit properties** opens a dialog with the project's name, description, document store, the
  hidden tick, its bound skills, its **Identity** texts, its repositories and its **Folders** (add and
  remove), with **Cancel** and **Apply**. A folder row is a machine and the folder the project lives in on it (a relative folder resolves
  under that machine's `projects_root`, an absolute one is taken as it stands); **+ Add folder** adds a row and
  **×** removes one. Apply proposes a `kind: project` candidate to the Inbox, exactly as before, and the
  manifest changes only when you accept it. A project's context file is not shown or edited here: after it is
  created you edit it, and the manifest's `context:` entry, by hand and then press **Reload**.
- **Identity** in **Edit properties** lets you choose which of your Identity texts go into this project's
  `AGENTS.md`. For example, to leave Communication style out of Acme Web: open its **Edit properties**, untick
  **Communication style**, press **Apply**, accept the change in the Inbox, deploy on each PC, and look at
  Acme Web's `AGENTS.md`. Every other project keeps it.
  - A project you never changed has the three standard texts ticked: About Me (coding), Communication style and
    Security & Privacy.
  - A ticked text goes along whole, and so does every later change to it. Untick them all and the project gets
    no Identity text.
  - There are two About Me texts, and a project gets one: **About Me (coding)** has no personal details, and
    **About Me (personal assistant)** holds your email and location. Ticking one unticks the other.
  - A text marked **(personal assistant)** shows a warning as long as it is ticked: anyone with the repo can
    read it in the project's folder. Unticking it later does not take it back out of a repo's history.
  - When a ticked text's file is renamed or removed, the dialog and `compile` name it and the other texts still
    go out. The old name stays until you press **Clear** beside it, then **Apply**, and accept that.
  - The project pages inside a context tree carry no Identity text, whatever is ticked.
- **Bound skills** in **Edit properties** lets you choose which skills Mitos installs in this
  project's folder. See [Choose where a skill is available](#choose-where-a-skill-is-available)
  if a skill is missing or you want to assign it to more than one project. A project that already has the
  shipped example skill keeps showing it here, ticked, so you can still untick it.
- **Permanently Delete Project** is the last part of **Edit properties**. To keep a finished project, tick
  **Hidden** instead: it leaves every deploy, and you can bring it back.
  - To delete Acme Web, type its name exactly as it is saved, capitals and spaces included, and press
    **Delete**. It happens right away, without the Inbox, and Mitos can't undo it.
  - What goes: its settings, Work items, goals, document list, context file, waiting Inbox proposals and
    unsent changes. All of it goes or nothing does: when another program has one of the files open, the
    dialog names that file and everything is still there.
  - What stays: the project's folder with everything in it, its repos, documents and skills, and the files
    Mitos put in the folder. Mitos ignores those files from then on, on every PC
    ([more](managing-state.md)).
  - A line with the project's name and the time stays in `registry/local/inbox/decisions.jsonl`. Press
    **Commit** afterwards so your other PCs learn about it.
  - Mitos itself and the example project come with the program and have no Delete.
- **+ New** (in the list column, or in the empty state) opens a **New project** dialog over the view with the
  open project still visible behind it: slug, display name, document store and **Create context**.
  **Create context** is ticked when the dialog opens: it writes the project's context file,
  `registry/local/context/projects/<slug>.md`, from the shipped starter and binds it as the project's builder
  context, so the project's page in the context tree has prose from the start. If that file already exists
  the dialog refuses, naming it, and creates nothing (remove the file, or untick the box).
  **Create project** scaffolds the manifest in your overlay. **Esc** or **Cancel** closes any dialog and leaves the view behind it as it
  was (with a help text open, the first **Esc** closes only that text); a click on the backdrop closes only a dialog that holds no form.

### 🧱 Work items, documents and the Discovery panel

- **Work item cards.** Under the project header, the **Work items** heading carries **Hidden (n)** and
  **+ Work**, and each Work item is a card: its name, its **id chip**, its description, its numbered goals
  (or the single *Goal* line), the *Done*, `hidden` and pending badges, its document count, the
  *Implemented Document* once it is done, and **Hide** (or **Unhide**), **Edit** and **Remove** at the right
  (plus **Undo** while a change is drafted). A card is collapsed when you first see it, showing only its title, id, badges, actions and document count; ▸ or a click on the name opens it: the
  description, the goals and the documents. A long name wraps and the buttons stay side by side.
- **Copy a Work item's id.** Click the id chip beside the name: the id (for example `mitos-qol-enhance`) is
  copied to the clipboard and a message says so.
- **Edit in place.** **Edit** turns that card into the Work item's editor (id, name, description, aliases,
  goal or goals, hidden, Mark as Done, Implemented Document ID) with **Cancel** and **Apply** at the bottom
  right, below its last field; the other cards stay where they were. The two are the editor's last row, not
  pinned to a window edge: on a tall editor you scroll to its bottom to reach them (the page scrolls when the
  editor's bottom is below the window). **+ Goal** adds an empty goal below the others. **+ Work** and **+ Doc** open the same editors in a dialog over the view; **Esc**
  closes them and nothing is drafted.
- **Hidden (n)** opens a slide-over from the right listing the hidden Work items with their descriptions and
  **Undo**, **Unhide**, **Edit** and **Remove**. ▸ or a click on the name opens an item's goals and documents
  there, without unhiding it. **Edit** closes it and shows that Work item's editor card in
  the list, scrolled into view (a hidden Work item has a card only while it is being edited).
- **The documents table.** Below the cards, **Registry** lists the mapped documents in a table with the
  columns *Document name*, *Description*, *Date* and *Actions*, grouped under a heading with its count for
  each Work item, each goal (`Work item › Goal n`) and *Unassigned*. Each row keeps **Open**, the move
  selector, **Undo**, **Edit** and **Remove**; **Edit** opens the document's editor (Document ID, title,
  modified date, description, tags, type, parent) directly under that row, with **Cancel** and **Apply**
  below its last field, and the other rows stay in view. Ticked unassigned documents can be moved in bulk with **Move to** and
  **Apply**.
- **Discovery and Recovery** are one panel: a switch between them, **Hide Discovery** (when it is hidden,
  **Discovery (n)** above the table brings it back), a card for each watch with its document count, staged
  date and store and **Rename**, **↻ Refresh** and **Remove watch**, the staged-document filter, **Select
  all**, **Clear**, **Add selected (n)** and **Dismiss selected**.

### 📋 Using the Curation Checklist
1. First, stage your document list using the connector CLI (see [Connectors & Document Stores Guide](connectors/README.md)):
   ```bash
   ./mitos connect --project <project-slug> --stage
   ```
2. Open the **Projects** view and select your project from the list. (The shipped
   `example: true` sample projects appear here only on a fresh clone — as soon as your
   overlay defines its own projects they step aside, the same convention the compiler
   and the Prompt Library apply.)
3. The console lists all staged files (either from the project-scoped staging file or the unassigned staging pool `unassigned.json`). Files that are already mapped are automatically filtered out.
4. Select the checkboxes for the authoritative documents you want to provide to your agents (e.g. project specifications, designs, or logs).
5. Click **Add selected (n)**. The documents join the draft in the dock at the foot of the view; **Propose all to inbox** there writes a `kind: graph` candidate into your Inbox (**Propose & accept now** also accepts it).
6. Navigate to the **Inbox** view, review the candidate's canonical JSON-LD diff, and click **Accept**. This writes or updates `registry/local/graph/<project-slug>.jsonld`, which renders into the project's `AGENTS.md` and `AGENTS_DETAILS.md` on your next deploy.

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

The panel sits in the Registry, under its header and above the documents table, with a switch between **Discovery** (staged files not yet mapped — the checklist above) and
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

The effort editor's **Goal** box has a **+ Goal** button. It breaks the goal out into a numbered list, each goal
just its text; **+ Goal** below the list adds one, `×` removes one, and with a single goal left the editor
returns to the one box. A document can be filed under a goal: the document editor's Parent
dropdown, a row's move select and the bulk **Move to** bar list `Work › Goal n`. Removing a goal
returns its documents to the Work item, and the Projects view shows them there as soon as the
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
proposal carries both the mapping and the Done change. From the CLI,
`./mitos graph --project <slug> --complete-effort <id> [--evaluation-doc <doc-id>]` proposes the same
change without writing the graph.

---

## 🧩 The Skills Workbench

The **Skills** view is one screen for the skills and agents in your registry: a **list** at the left, the
**editor** of the selected entry in the middle and its **properties** at the right. Nothing opens in a
drawer and nothing jumps to the Prompt Library; the editor is the same one the Prompt Library uses (line
numbers, the markdown toolbar, **Preview**) and fills the height of the window under the header.

### Choose where a skill is available

Open **Skills** and select a skill. If you can't find it, choose **All** to see skills
that your computers currently skip. For a new skill, choose at least one **Target**,
write the instructions, select **Save to inbox**, then **Accept** the new skill in
the **Inbox**. Reopen it to change **Scope** or **Required connection**.

| Setting | How to use it |
|---|---|
| **Targets** | Select the AI tools the instructions work with. A new skill starts with no tools selected. |
| **Machines it reaches** | By default, computers with a matching tool can receive the skill. Clear a checkbox to exclude a computer. Read the reason beside a disabled checkbox. |
| **Scope** | The help mark beside it explains the two choices. Leave **Global** selected to share the skill across projects. Choose **Project** to install it only in the project folders you select. Claude Code, Codex and Antigravity support this. Tools without project support ignore this choice. |
| **Bound projects** | Shows which projects have selected this skill. A **Project** skill starts with no projects and goes into no project folders until you add one. This list has no effect on a **Global** skill. |
| **Required connection** | Leave **None** selected if the skill works on its own. If it depends on an external service, select that connection. Mitos skips the skill wherever it can't set up the connection. |

#### Example — Give the shop project an order lookup skill

Suppose the skill runs in Codex and needs your orders service. You want to use it
in the shop project and keep it out of your other projects.

1. In **Skills**, select the order lookup skill. Under **Targets**, select **Codex**.
   Set **Scope** to **Project** and **Required connection** to your orders service.
2. Choose **Save to inbox**. Open **Inbox** and **Accept** the skill change. If you also
   changed any computer checkboxes, review and accept those changes separately.
3. Open **Projects**, select the shop project and choose **Edit properties**. Under
   **Bound skills**, check the order lookup skill. Under **Folders**, check that the
   project has a folder on the computer you intend to use.
4. Choose **Apply**, then **Accept** the project change in **Inbox**. This assigns
   (binds) the skill to the shop. Repeat for any other project that needs it.
5. Choose **Compile**, select the computer and choose **Deploy**. Review the preview
   before confirming. On a computer with the connection, look for the skill under
   `.agents/skills/` in the shop folder. A computer without the connection skips it
   even if you checked its box.

**Only seeing None?** The list shows connections you have defined. [Set up the service](authoring-capabilities.md#connection-bound-skills-requires_server)
and add it to the computer's profile. Selecting a connection on the skill does not
create it or test whether the service is online. A missing credential can also prevent deployment.

**Removing a binding?** Clear the skill under **Bound skills**, choose **Apply** and
accept the change. Mitos stops installing it there. Previously installed copies can
remain, including a global copy if you switched to **Project**. Review the files
Mitos reports as *orphans* before [removing them](managing-state.md).

### Working with the editor

- **The list** groups the skills under their `category` (*Uncategorised* when none) and puts the agents
  under one **Agents** heading. The filter matches a name or a description (case-insensitive) and keeps the
  matches under their headings. **Save filter** keeps the filter text so one click applies it again (the
  saved filters sit under the box as chips, **×** deletes one; they are kept in your overlay `user.yaml`,
  `console.skill_filters`, so a different browser shows the same ones). A draft shows its **E** or **M**
  badge; hover a row for its description, targets and scope. The list collapses with **‹**.
- **Scoped to your machines.** The list opens with only the skills a machine in your registry would
  actually deploy — the question `deploy` answers, so a skill's `targets:` *and* its `requires_server:`
  connection both count. **All** shows the rest too; the target chips beside it come from the targets
  your machines *declare*. A fresh clone with no machine profile shows everything.
- **The shipped examples leave when yours arrive.** Your first skill hides the shipped example skill, and your
  first prompt hides the shipped example prompt: in the lists, **Permissions**, the Prompt Library and its
  favourites, and Ctrl/⌘K, with **All** on or off. A draft or a project of your own hides nothing. Hiding is
  only that: no file, binding or deploy changes, a pin or an unsent change on the example is kept, and the
  example comes back when your last entry of that kind goes.
- **The editor** opens `SKILL.md` and gives every supporting file (`examples/`, `scripts/`, …, deployed
  alongside it and bundled into claude.ai zips) its own **tab**; each tab keeps its unsaved edits. **+ Add
  file** takes a path under one of those folders; **Upload…** reads UTF-8 text files and routes each to
  `scripts/` (`.py`/`.js`/`.sh`/`.ps1`) or `examples/`; binary files are refused. At the foot, **Save to
  inbox** (with an optional reason) proposes the entry's body, its changed properties and the full
  replacement set of supporting files as **one** Inbox candidate, only when one of them changed; **Revert**
  discards the local edits. The registry is untouched until you Accept the candidate.
- **The properties column** shows the selected skill's name (read-only), description, version, author,
  license, platforms, category, [where the skill is available](#choose-where-a-skill-is-available),
  **supporting files** and **the agents that use it** (each opens that agent).
  An agent shows its description, goal, skills (with the *do not deploy to all chosen targets* warning),
  targets and the machines that run it.
- **Machine reach** has one tick per machine with the reason it reaches the skill or not. Changing a tick is
  a draft; Save to inbox proposes a `kind: machine` candidate for each machine whose tick changed (and files
  no skill candidate if only a tick changed). A machine with no overlay profile, and a row no curation
  applies to, show their tick disabled with the reason.
- **Context Tree** and **Permissions** sit beside the filter, one click away; **Back to skills** returns
  with the same entry selected. In the Permissions skill panel **Open in workbench** (and **Edit targets**,
  **Edit scope**, **Edit agent**) opens the entry here.
- **New skills and agents start as drafts.** **+ New skill** or **+ New agent** adds a draft entry marked
  **New** under a **New** heading of the list and opens it on the same screen (no dialog): an empty
  `SKILL.md` (or the agent's file), and the same properties an existing entry has, with the **Name** as the
  first field — editable on a draft, read-only once the entry is accepted. A draft is kept in this browser
  (`localStorage`), so what you typed is still there after you select another entry and come back.
- **What a draft still needs.** The properties column lists each missing item — a name (a name already taken
  is shown as taken), a target and a body; for an agent also a description and each chosen skill that does
  not cover every target of the agent — and **Save to inbox** stays unavailable until the list is empty.
  Saving proposes the new entry alone (`kind: new`; a skill always lands in your private overlay,
  `registry/local/skills/<name>/SKILL.md`) and marks the draft **Proposed** and read-only; if the candidate is
  rejected the draft becomes editable again, and once the entry exists in the registry the draft goes away.
- **Follow-ups.** Nothing can name a skill the registry does not have yet, so on a draft the **bound
  projects**, the **machines** (an unticked machine) and the **agents that use the skill** are choices held
  as follow-ups (marked as such, not sent with the draft). After you accept the entry, selecting it shows each
  follow-up (*bind to project X*, *exclude on machine Y*, *used by agent Z*) with **Propose**, which files that
  one candidate and removes the follow-up, and **Dismiss**. Follow-ups live in the browser that held the draft.
- **Discard** (after a confirm) removes a draft, selects the entry that was selected before it, and proposes
  nothing.

Where the old Skills surfaces went: the card (description, target chips, scope) is the list row's tooltip
and the properties column; the drawer's version, author, license, platforms, supporting-files count, scope and
bound projects are the properties column and the file tabs; the full-size file screen (file list, Edited
marks, + Add file, Upload, Delete, reason, Save to inbox, Revert) is the file tabs and the footer; the agents
grid and the Edit agent form are the agent's entry, its properties and the footer; and the Permissions
panel's *Edit prompt →* is **Open in workbench**.

### 🌲 Context Tree in the Console

In the Skills workbench, the **Context Tree** button opens a visual browser for machines that deploy `context-tree`:
- **Machine Selector**: Switch between machines configured with `context-tree` to see their planned directory trees.
- **Tree Explorer**: Inspect the deployed context tree with the folder common to every file collapsed, normally the project roster `AGENTS.md` and one folder per project, each file's full deploy path in its path chip. View rendered file contents and verify navigation hierarchies before deploying.

### 🔑 Permissions in the Console

The **Permissions** button (beside **Context Tree**) shows what reaches each machine, and why. The
left list switches between **Machines**, **Targets**, **Agents** and **Skills** (with counts, one
filter); the right panel describes the selection. Reach and reason come from the same gate a deploy
uses (`planner.skill_gate`), so the view cannot say something a deploy does not do — after a hand
edit to `registry/local/`, use **Reload from disk**.

- **Machine**: per target, every skill in your lists that targets it, with ✓/✗ and the reason (*excluded by this
  machine's `skills:` exclude list*, *needs a connection this machine lacks…*), plus the machine's agents.
- **Target / Agent / Skill**: who runs it, who targets it, and its scope, bound projects and required
  connection — each with a link to the editor that owns it (**Edit agent**, **Edit targets**,
  **Edit scope**, a project chip → its properties).
- **Curating a machine**: on a machine with a profile under `registry/local/machines/`, each skill
  row has a deploy checkbox. Changes are a draft — marked with a dot, kept when you leave the view,
  discarded with **Revert** — and **Save to inbox** proposes a `kind: machine` candidate that
  rewrites only the profile's `skills:` block. `claude-app` (you choose at upload time), skills gated
  on a missing connection, and example machines have no checkbox.

### 🤖 Agents in the Console

Agents are listed under the **Agents** heading of the workbench list (the same filter applies to their name,
description and goal) and open in the same editor, with their properties at the right:

- **Agent entry**: the agent's definition file in the editor; **Description**, **Goal** (intended outcome),
  **Targets**, **Skills** and the machines where it is active in the properties column.
- **Skill Compatibility Warning**: the skills picker checks whether selected skills deploy to all targeted harnesses and shows an inline warning if a chosen skill is missing from any target.
- **Draft Preservation**: an agent's edits are kept in memory until saved or reverted, across re-renders and tab switches.
- **+ New agent**: a draft entry on the workbench (name, description, goal, targets, skills, body), proposing a `kind: new` candidate.
- **Inbox Proposal Flow**: Save to inbox writes a `kind: drift` candidate (or `kind: new` for a draft) to `registry/local/inbox/`. Review the diff in the **Inbox** and **Accept** to write or update `registry/local/agents/<name>.md`.

---

## 📚 The Prompt Library View: One-Shot Composition

The **Prompt Library** acts as a scratchpad and library for one-shot chat sessions in tools that Mitos does not deploy directly to (like standard web/desktop chat interfaces).

- **Browse & Filter**: Access the Skills, first-class Prompts, and Partials (identity/context) of your registry. Like the Skills view, the Library opens **scoped to your machines** — a coding-harness box isn't handed context-tree partials (`projects-index.md`, `operating-rules.md`) if it doesn't deploy them; the **All** chip reveals them. The scope pair only appears when something is actually being withheld. Kind/category chips reflect what the active scope contains, so a chip never yields an empty list. A prompt never deploys, so it always shows. The list-scoped filter box narrows what's visible in the current tab. The **‹** control at the end of the list's head collapses it, like every other list column: a narrow strip keeps **›**, the prompt beside it takes the width, and this browser remembers it. Example-project context partials are listed only on a fresh clone — once your overlay defines its own projects they step aside, like everywhere else in Mitos, and the shipped example skill and prompt [leave once you have your own](#-the-skills-workbench).
- **Find anything (Ctrl/⌘K)**: Opens a command palette that searches every skill, prompt, and partial at once, from any tab — pick a result to jump straight to it in the Prompt Library.
- **Favorites** open the list (no section of recently copied prompts sits above them). Toggle the star icon to pin a skill or prompt. Pins show under **★ Favorites** in your dragged order and under **named groups** you create: **+ Group** opens a dialog for the name, a group's **Rename** and **Delete** sit on its heading (deleting returns its favourites to the ungrouped list), and a click on a heading collapses or expands the group (this browser remembers). Drag a favourite within its group, into another group, or onto the **★ Favorites** heading; every heading takes a drop, and an empty group shows while no filter text is typed. **Manage** gives checkboxes with **Unpin selected** and **Move to group**. The groups and their order are saved in `registry/local/prompt-favorites.yaml` (`order` and `groups`), so every browser on the same registry shows the same ones.
- **Fillable inputs on copy**: A prompt body may carry `{{tokens}}`. Mitos-owned tokens are handled for you — the personalization tokens (`{{user_given_name}}`, `{{user_email}}`, …) are substituted from `user.yaml` exactly as a deploy would expand them, and the machine-scoped ones (`{{project_root}}`, `{{skills_root}}`, `{{returns_root}}`, `{{returns_container}}`, `{{connection}}`) are left literal, since a copied prompt goes to a chat app rather than a machine. **Every other `{{token}}` is treated as a fillable input**: copying opens a small modal asking for each one, then puts the filled text on your clipboard. Leave a field blank to keep its `{{token}}` literal, so an incomplete prompt is visibly incomplete rather than silently missing a word. A prompt with no custom tokens copies immediately, with no modal. Write **`{{#name}}`** instead of `{{name}}` for a **multi-line** field (Enter types a newline; copy with the button): both forms share one field and fill every occurrence. `{{#name}}` is console-only — a deploy never matches it, so a deployed skill or partial keeps it as written. Write **`{{@first,second,third}}`** for a **choice**: copying shows a **dropdown** of the choices with the first one selected, and every occurrence of that token is replaced by the choice you pick (Enter on the dropdown confirms). Choices are separated by commas and trimmed; a token with no choice left stays literal. It is console-only too: a deploy leaves `{{@…}}` as written.
- **Contextual Editor**: Select an item to edit it — a line-numbered textarea with a markdown toolbar (Bold/Italic/Code/Link/Heading/List) and a sanitized live preview toggle.
- **+ New prompt**: Click the button above the prompt list to open a dialog that scaffolds a brand-new prompt (**Esc** or **Cancel** closes it with nothing proposed). Fill in its name, description, version, category and body — a prompt has no targets, because it is never deployed. Creating it proposes a `kind: new` candidate; nothing is written until you Accept it in the Inbox, and it always lands in your private overlay (`registry/local/prompts/<name>.md`). This is for *brand-new* prompts, whereas **Save to inbox** edits an *existing* one.
- **Unsaved drafts**: An edit you have not saved stays in your browser, along with the registry text it started from. When that registry text changes (a prompt updated on disk, a deploy, **Reload from disk**), the next load or refresh files the draft to the Inbox as a candidate, shown beside the current text, and removes it from the browser. **Copy** then puts the current registry text on your clipboard and says your older draft is waiting in the Inbox, for as long as that Inbox item is open. Accept or reject the item there.
- **Save to inbox**: If you refine an existing prompt and want to save it as a permanent registry asset, type a short reasoning note and click **Save to inbox**. It will land in the **Inbox** tab as a new candidate for review.
