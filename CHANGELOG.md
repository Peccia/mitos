# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.0] - 2026-12-24

Your projects keep the Identity text they have today. Before you tick a text marked **(personal assistant)** for a
project, look at who can read its repo: the text goes into the project's folder. Update Mitos on every PC before
you use the Identity choice or delete a project: an older Mitos ignores the choice, still lists a deleted
project's files, and its `--prune` removes them.

### Fixed

- `adopt` and the Inbox bring back text added at the end of a part of a deployed page, or above its first heading. Before, Mitos took such a page for unchanged and the next deploy overwrote the text.
- `deploy --force` no longer copies a connection file it overwrites, such as a tool's `mcp.json`, to the Inbox. A key typed into that file by hand could reach the Inbox that way, and your other PCs with it.
- A skill that needs a connection is no longer deployed while that connection's secret is missing on the PC.
- **Edit properties** offers every project skill whose tool supports project skills. Before, a skill for Codex alone, or for a custom tool, could not be assigned to a project there.

### Added

- A project can list the Identity files its `AGENTS.md` carries, with `identity:` in its settings. Without the list nothing changes. `compile` names a listed file that no longer exists.
- **Edit properties** has an **Identity** field: tick the texts a project gets, press Apply, accept the change in the Inbox, then deploy. A text written for the personal assistant shows a warning, and a project gets one About Me.
- The shipped example skill leaves the console's lists once you have a skill of your own, and the example prompt once you have a prompt of your own. No file, binding or deploy changes, and a project that has the example can still untick it.
- **Permanently Delete Project**, at the end of **Edit properties**, removes a project from Mitos: its settings, Work items, goals, document list, context file, Inbox proposals and unsent changes. You type the project's name to confirm. All of it goes or nothing does, a line stays in the decision log, and the project's folder, repos, documents and skills are not touched. Projects that come with Mitos cannot be deleted.
- **Appearance** has a **Button outline** colour per theme.
- A deploy ignores the files a deleted project left, on every PC: it does not list them and `--prune` does not remove them.
- HTTPS connections can declare a private-overlay CA bundle. Claude Code and custom targets can merge its path into a JSON or TOML setting through `ca_config`. The Claude Desktop bridge receives the path through its environment, and custom harnesses can read it from `mcp.json`.

### Changed

- The README and the console explain in plain words where a skill is installed: **Targets**, **Machines it reaches**, **Scope**, **Bound projects** and **Required connection**.
- Every button in the console has an outline or a fill at rest, except the star in the **Prompt Library**; before, many were a bare word or mark until you pointed at them. Border colour and Border strength no longer change buttons.
- **Projects**: a click on a Work item's name opens it, in the list and in the **Hidden** panel, where it shows the goals and documents without unhiding the item. A long name wraps and the buttons stay side by side.
- The editors of a Work item and of a document end with **Cancel**, then **Apply**, at the bottom right, like the console's dialogs. Afterwards the focus is on the row's **Edit**. The button that adds a goal reads **+ Goal**.
- A button that removes something has the same outline as its neighbours; only its word is red.
- Explanations of a setting sit behind a round **?** beside it: point at it, tab to it or tap it; Escape closes it. Warnings, errors, reasons and empty-state texts stay on screen.
- **Projects** has a folder as its icon at the left edge, in place of the connected dots.
- **Prompt Library**: the star sits closer to the prompt's name and level with it, and has no box around it, also when you point at it.
- In the light theme, filled buttons (Apply, Accept, Deploy) take exactly the colour set in Appearance, with black text. They look lighter than before.

## [0.6.0] - 2026-12-16

### Added
- Codex deploys a protected `AGENTS.md` to each bound project and shares identical files with Claude Code. To reconcile a locally edited checkout page, preview deployment and use `./mitos adopt <path>` or `./mitos deploy --machine <name> --force` as appropriate.
- Targets can use machine-path fallbacks and deploy TOML, JSON, or YAML settings as whole files or merges.

### Changed
- Shipped and custom targets use the same declarative deployment blocks. Project-scoped skills follow each machine's curation and connection requirements.
- The deploy lock records target, lane, and shared ownership. Prune can retire individual keys from merged TOML, JSON, and YAML settings.
- The README documents the supported `main` update workflow (`git pull --ff-only origin main` and refreshing `build/.venv` when `build/requirements.txt` changes), and `CONTRIBUTING.md` and `build/tests/test_compiler.py` clarify running optional `pytest` through the virtualenv interpreter.

## [0.5.1] - 2026-12-09

### Changed
- The shipped `mitos` project's context page gains a `## Workflows` note: release Mitos only after CI passes on a pull request into `main`, because CI runs on Linux, where the registry loads in a different order than on Windows.

### Fixed
- Internal: two console tests in `test_review.py` no longer depend on which skill the registry loads first. That order differs between Windows and Linux, so 0.5.0 failed CI although the suite passed on Windows.

## [0.5.0] - 2026-12-09

### Added
- The opt-in `codex` target deploys global and project skills, custom agents, and stdio or Streamable HTTP MCP servers. Codex and Antigravity share project skill files. MCP deployment preserves existing Codex settings and tracks ownership per server entry.

### Changed
- `./mitos init` lists Codex among the coding harnesses, so a blank answer or `all` now selects it too. Machine profiles you already have are unchanged: Codex deploys only where `targets:` names it.
- Codex and Antigravity both read project skills from `<checkout>/.agents/skills/`. A skill both select is planned and deployed once; Antigravity's own output is unchanged.
- Mitos now requires `tomlkit` (`>=0.13`) to edit Codex's `config.toml`. After updating, run the dependency install from the README's Quick start again.

## [0.4.1] - 2026-12-02

### Changed
- The builder context, the repo's own `AGENTS.md` (compiled from `registry/context/projects/mitos-repo.md`), now agrees with the code and the docs: which paths are the shipped core and which are yours under `registry/local/`, the inbox candidate kinds (`drift`, `new`, `graph`, `project`, `machine`), Claude Desktop's `claude_desktop_config.json`, where `--root` puts deployed files, the lockfile and inbox captures, the `{{returns_container}}` and `{{connection}}` tokens reading `document_store:`, the `claude_code_agents` path subagents need, and a row for `./mitos update`.
- The README says the shipped `mitos` project stays on every machine with a context tree (copy it to `registry/local/projects/mitos.yaml` and add `hidden: true` to leave it out) and that core `connections/` ships no env templates. `registry/README.md` says your overlay `connections/servers.yaml` defines your servers and an overlay target may only add a new name. `docs/managing-state.md` names all five skill resource folders, and `docs/targets/antigravity.md` notes that neither `claude-code` nor `context-tree` writes an `AGENTS.md` into the Mitos checkout.

### Fixed
- A machine with the `context-tree` target whose `mitos` project folder is the Mitos checkout no longer plans an `AGENTS.md` there. Deploy refused on a protect conflict with the checkout's tracked `AGENTS.md`; the checkout now gets at most the pointer `CLAUDE.md`, from `claude-code`.
- The shipped `mitos` project clones over HTTPS, so a context-tree machine needs no GitHub SSH key to clone it, and its `local_path` example is `Mitos/mitos`, as in CONTRIBUTING.
- `--help` and the next steps the CLI prints say `./mitos <verb>` rather than `python build/...`, and the closing hint of `./mitos init` no longer joins two commands with `&&`, which Windows PowerShell 5.1 rejects.

## [0.4.0] - 2026-12-02

### Added
- **Pull and Commit in the console.** The header gains **Pull** and **Commit**, beside **Deploy**, for the overlay (`registry/local`) and its hub. Pull brings the overlay up to date and reloads the console, so a prompt another machine pushed shows without a restart, and deploys nothing; it pulls nothing, naming the changed files, when the overlay holds uncommitted changes. Commit opens a dialog listing every changed file with a Message field, commits them all under your message, rebases the commit onto the hub's and pushes it; an empty message commits nothing, and the dialog warns when the hub holds commits this machine lacks. A conflict names the conflicting files, pushes nothing and is undone (`git rebase --abort`), so the overlay is as it was before the press and a commit you just made stays local. Neither runs git's hooks or deploys, and neither forces. Both act for the machine the overlay records, not the Deploy selector.
- **Create context in New project, and Folders in Edit properties.** The New project dialog has a **Create context** box, ticked when it opens: it writes `registry/local/context/projects/<slug>.md` from the shipped starter and binds it under `builder` (`mitos project add --context` does the same from a terminal), and refuses, naming the file, when one exists. Edit properties lists the project's **Folders**, one machine and folder per row, to add, change and remove; Apply files one Inbox candidate and the manifest changes only when you accept it. The project's `context:` entry is not shown or edited in the console: edit the manifest by hand and press Reload.
- `mitos sync` gains `commit --message`, `pull --no-deploy`, `status --json` (exactly one JSON object on stdout; notices go to stderr) and `--root DIR`. The default flow and `mitos update` are unchanged.

### Changed
- **Apply and Cancel sit below the last field** of the Doc and Work item editors, in the Edit-in-place card and in the + Doc / + Work dialogs, instead of pinned to the top edge. They are the editor's last row with a thin top border, reached by scrolling to the editor's bottom; they are not kept in view when that bottom is below the window, so scroll the page to reach them.
- **Breaking:** every project folder on a Claude Code machine gets an `AGENTS.md` and a `CLAUDE.md` whose only line, `@AGENTS.md`, points to it. The `AGENTS.md` opens with the coding persona (`who-i-am-coding.md`, security and communication style, from the new `project_agents:` block in `targets/claude-code.yaml`), then the project's `context.builder` prose, then the generated navigation roster and document map (an empty map when the project has no knowledge graph). The Mitos checkout itself, whose tracked `AGENTS.md` compiles from `mitos-repo.md`, gets the pointer alone, and where the `context-tree` target already writes a folder's `AGENTS.md` claude-code adds only the pointer. `stub_import` and the inlined `context.repo` CLAUDE.md are retired, and the pointer CLAUDE.md no longer makes the context tree drop its own identity sections. The next deploy therefore adds the persona sections to each existing project `AGENTS.md` and writes an `AGENTS.md` into project folders that had only a `CLAUDE.md`.
- **Breaking:** persona by harness role. A target declares `role: assistant | coding` (claude-code and antigravity are `coding`; context-tree and claude-app are `assistant`), and an identity partial's `audience:` may name a role as well as a target. The core identity partials now name roles: `who-i-am.md` and `operating-rules.md` are `[assistant]`, `who-i-am-coding.md` is `[coding]`, `security.md` and `comms-style.md` are `[assistant, coding]`. Any file a target writes into a project's folder resolves identity under `coding`, so the personal persona (your email and location) no longer reaches a project checkout through the context tree's per-project `AGENTS.md`. An overlay target whose `sources:` list `identity/` partials must declare `role:` (compile names the target otherwise), and a target cannot be named `assistant` or `coding`. An overlay identity partial that names targets keeps working. The `mitos-agent` overlay target gains `role: assistant`, which lets its `SOUL.md` carry the personal persona, the operating rules, security and communication style ahead of the session protocol.
- **Breaking:** `builder` is the only context label in a project manifest's `context:`. Compile refuses any other label (`project <slug>: context label '<label>' is not supported — builder is the only context label`). The context tree now reads `context.builder`, the workstation's per-project `AGENTS.md` reads it too, and `project_context_key` in `targets/context-tree.yaml` is `builder`. To migrate, rename `assistant:` to `builder:`; fold a `repo:` partial's prose into the `builder` partial (its `audience:` must include `context-tree`) and delete the `repo:` entry; and drop `stage:` if you like. A project whose folder lies inside a context-tree machine's tree root gets its page from the tree alone. The shipped `registry/context/projects/example-project-repo.md` is deleted.
- A project manifest's `stage:` is retired. The loader no longer validates it, so a leftover line of any value loads and is ignored; the console no longer shows it (no chip in the project header, no Stage field in Edit properties) and no longer proposes it; and `mitos project add`, which New project runs, no longer writes it. Delete the line when convenient. The `--stage` colour tokens stay, because the `departments` category badge uses them.
- **The README is rewritten for a first-time reader.** It opens with "Mitos in 60 seconds", then a five-step Quick start for Linux/macOS and Windows PowerShell, a worked "Your first loop" (author a skill, bind it to a project, deploy it, edit the deployed copy, fold the edit back) and "Choosing your setup", which says what each target deploys. Your own files live in `registry/local/`, never in `registry/`, and the examples say so. The project roster and the graph detail moved into `docs/`.
- Every command in the README and the docs is written `./mitos <verb>` (PowerShell resolves it to `mitos.cmd`), and the README gains a **Running Mitos** section for the other ways to invoke it: the virtualenv interpreter directly, or a bare `mitos` on your `PATH`.
- The logo lockup and emblem are redrawn with smoother edges.
- Internal: the self-doc tests now fail on a broken link or anchor in the README and `docs/`, and on a retired phrase left in a page.

### Removed
- `docs/targets/gemini-cli.md`, the superseded Gemini CLI page. The `antigravity` target covers Antigravity IDE and CLI; see [docs/targets/antigravity.md](docs/targets/antigravity.md).

### Upgrading
Three entries above are breaking. Once per overlay:
1. In each project manifest, rename the `context:` label `assistant:` to `builder:`; compile stops on any other label. Fold a `repo:` partial's prose into the `builder` partial (its `audience:` must include `context-tree`) and delete the `repo:` entry. A leftover `stage:` line is ignored, so delete it when convenient.
2. If an overlay target lists `identity/` partials in its `sources:`, add `role: assistant` or `role: coding` to it; compile names the target otherwise.
3. Run `./mitos deploy --machine <name>`. Each existing project `AGENTS.md` gains the persona sections, and a project folder that had only a `CLAUDE.md` gains an `AGENTS.md`.

## [0.3.0] - 2026-11-28

### Added
- Every MCP server a machine names in `document_store:` is wired into Claude Code, Claude Desktop and Antigravity, not only a server named `gws`. Each lands under its entry name — the server's new optional `alias:`, else its key — as a URL entry or, for a server that starts from a local `command` (with `args`), as that command. Claude Code is wired once per machine into its user-scope `~/.claude.json` (set `claude_code_config` to move the file), so every project opened there lists the servers and no checkout gains an `.mcp.json`. Mitos pre-approves no tool in Claude Code; restart open Claude Code sessions after a connections deploy.
- `servers.yaml` validation: a server is reached by `url` or started from a `command` (exactly one), `args` is a list of strings, and the entry name (`alias`, else the key) is letters, digits, hyphens and underscores, unique among one machine's servers.

### Changed
- `mitos connect` authenticates with the server's secret header: the `headers` of a document-store server (with `${NAME}` secrets from `.local/<server>.env`) are sent on every request, a missing secret stops the command naming the server and the secret, and a response of HTTP 400 or more is reported with its status instead of as a decoding error. The secret is never written to the inbox candidate or the staging file.
- Secret MCP headers and env values. A server's `headers` (a URL server) and `env` (a command server) may reference a secret as `${NAME}`; a deploy resolves it from the machine's `.local/<server key>.env` (the server's `env_local`) into Claude Code's and Antigravity's `headers`, into Claude Desktop through the bridge's `--header Name:${MCP_HEADER_<NAME>}` argument with the value in the entry's `env`, and into a command server's `env` in all three. Compile, the console, diff and harvest keep the placeholders, so `dist/`, the lockfile and the inbox never hold a value. A server missing a secret is named (`server '<s>' needs secret '<NAME>', missing from <file> — left unwired`) and left unwired; an OAuth server names no header and is wired with none, so the harness runs the sign-in.
- Deploy tracks MCP merges by entry. A server removed from a machine's `document_store:` reports each of its entries in `~/.claude.json`, Claude Desktop's config, Antigravity's `mcp_config.json` and its `mcp(<entry>/…)` tool grants as an orphan (`<file> → <key>`) and leaves them in place; `deploy --prune` removes exactly those entries, never the file, and captures nothing to the inbox (`--prune` also no longer captures an `env` file or a connection file). A lock written by an earlier release records an MCP config whole, so `--prune` drops that lock entry, leaves the file and prints `kept …`. The first deploy after upgrading prints one `replacing <key> in <file>: not written by Mitos` line for each MCP entry already wired, since no record of it existed.
- The MCP merges are entry-level. Claude Desktop's `claude_desktop_config.json` and Antigravity's `mcp_config.json` no longer have the whole `mcpServers` key (or the whole file) replaced: Mitos owns only `mcpServers.<entry>` for each wired server, so a server you added by hand survives a deploy. The merge is written through a temp file, skipped when nothing changes, and a config file that is not valid JSON is reported and left untouched.
- A server's `alias` replaces the `server_alias:` field of the `claude-app` and `antigravity` targets, which is removed. A server that carried the old fixed alias keeps its entry name by setting `alias:` on the server (for example, the `gws` entry in [docs/connectors/google-workspace.md](docs/connectors/google-workspace.md) sets `alias: gws-mcp-local`).
- Prompts are console-only. A prompt has no targets and no deployment: it is used from the console's Prompt Library, and no deploy writes a prompt into any harness. The `claude-code` target's `prompts:` lane and the `.claude/commands/` slash commands it wrote are gone; `registry/prompts/example-prompt.md` and [docs/authoring-capabilities.md](docs/authoring-capabilities.md) describe a prompt without targets. The console's prompt forms (**+ New prompt** and the metadata panel) no longer show a Targets field; a skill still does.
- A prompt that still declares `targets:` and a project manifest that still lists `prompts:` compile with a notice (`'targets' is retired…`, `'prompts:' is retired and ignored…`) and are otherwise ignored. Delete them; run `deploy --machine <name> --prune` to remove slash commands an earlier deploy wrote.

### Removed
- The core ships no default MCP server and names no document store. `connections/servers.yaml` is empty and `connections/env/gws.env.example`, the `gws` skill and the `graph-bootstrap` skill are gone. Two files replace them: `connections/servers.example.yaml` (a generic `example-server` entry that shows every setting Mitos reads, never loaded) and `registry/skills/example-mcp-connection/SKILL.md` (a project-scoped example that never deploys unless a project binds it, and walks from defining a server to seeing it wired in all three harnesses). `mitos init` offers no named server, the console says "Document ID" and opens a document only when it has a stored link (or its store declares `query_syntax: google-drive`), the example project's document ids and the README walkthrough use `example-project`, and the docs and shipped examples name Google Workspace only in its own connector guide, which now holds the full `gws` definition.
- The install-notes line for a direct Google OAuth connector, which no longer exists.

### Upgrading
Run these before the first compile of this release, once per overlay that used the removed pieces:
1. If your machines use the `gws` server, copy the `gws` entry from the Google Workspace connector guide into `registry/local/connections/servers.yaml` (keep your own `urls`, `hosted_on`, `returns_container` and `exclude_folders`). Compile stops with "document_store 'gws' is not a known MCP server" until the entry exists.
2. Drop references to the removed skills (`gws`, `graph-bootstrap`) from machine curation and agents, or copy them into `registry/local/skills/` to keep them.
3. Delete a prompt's `targets:` key and a project manifest's `prompts:` list (compile reports both as retired).
4. Run `python build/compile.py deploy --machine <name> --prune` to remove the old skill and slash-command copies a machine still holds; the MCP entries themselves are re-written in place.
5. Expect one `replacing <key> in <file>: not written by Mitos` line per MCP entry already wired on the first deploy, because no record of it existed.

## [0.2.1] - 2026-11-11

### Added
- Console: a redesigned interface. One header sits above every view (`mitos / <view>`, the compile state, the machine selector, **Reload**, **Compile**, **Deploy**), and every view draws its buttons, cards, chips, fields, tables and dialogs from one set of shared components, listed in [docs/console-components.md](docs/console-components.md).
- Console: a **Dark/Light** toggle and an **Appearance** panel (border colour, border strength and the four accent colours, kept separately for each theme, with **Reset**). Both are saved in a `console:` block of your overlay `registry/local/user.yaml`, so a restart or another browser shows the same look. The block is read leniently and never reaches a deployed file.
- Console: the **Skills workbench**. Skills and agents share one screen: a grouped, filterable list, the Prompt Library's editor with a tab for each supporting file, and a properties column (targets, scope, required connection, machine reach, bound projects, the agents that use a skill). **+ New skill** and **+ New agent** start a draft on the same screen, which lists what it still needs before **Save to inbox** is available; project, machine and agent choices made on a draft become one-click follow-ups after you accept it. Filters can be saved.
- Console: in the Projects view, Work items are cards with an id chip that copies the id on click, editors open in place, **View config** shows a project's settings under its header, and new projects, documents, Work items, prompts and Favorites groups are created in a dialog over the view.
- Console: Favorites can be sorted into named groups that collapse, reorder by drag and are saved in `registry/local/prompt-favorites.yaml` (`order`, `groups`), so every browser on the registry shows the same ones.
- Console: a prompt body may carry a choice token, `{{@first,second,third}}`. **Copy** shows a dropdown with the first choice selected and replaces every occurrence with your pick. A deploy leaves the token as written.
- Console: the project list, the prompt list, the Skills list and the Inbox list each collapse to give their width to the content beside them.

### Changed
- The console's **Knowledge Graph** view is now named **Projects**, in the console and throughout the docs.
- The console UI is split into ES modules under `build/review_ui/` (`core/`, `components/`, `shell/`, `views/`); the single `app.js` is gone. It is still plain ES modules and hand-written CSS, with no build step.
- The skill cards, the properties drawer, the full-size file screen and the agents grid are replaced by the Skills workbench. Everything they showed is on the workbench; [docs/operator-console.md](docs/operator-console.md) says where each piece went.

### Removed
- The Prompt Library's **Recently used** section. The list opens with Favorites.
- The `agentic_context_root` path key and the generated reference tree it deployed (a root `AGENTS.md` plus `Projects/<slug>/`, the layout 0.2.0 retired everywhere else). A machine profile that still sets the key now stops the load and names `context_root` as the replacement: switch the key, keep `context-tree` in `targets:`, then run `deploy --machine <name> --prune` to remove the old files. Repo checkouts are kept where they are; new clones land in `Projects/<Name>/`. `machines/example-windows.yaml` now uses `context_root`.
- The Google client libraries from `pyproject.toml`'s `connectors` extra. No connector imports them; Google Workspace is reached through its MCP server (`requests`).

### Fixed
- Copy in the Prompt Library could hand out an older draft of a prompt after the prompt had changed on disk, so a chat session could start from text the registry had already corrected. A draft that started from an older text now moves to the Inbox on load, refresh or **Reload from disk**, shown beside the current text, and Copy gives the current text and says where the draft went. The `plan-review-milestone` prompt is the case that showed it. The same fix makes the milestones skills save only `clew/plans/<work>-milestones.md`, the implementation prompts accept a milestones path as their input, the technical-project-manager skill decline to write milestones, and mitos-sdlc join a milestones file only under that name.
- `mitos init` → **[1] Scaffold a fresh one** crashed with `NameError: name 'use_case' is not defined` after the last question. It now writes your machine profile. Its menu and closing text no longer mention org templates or deliverable skills core doesn't ship.
- The roster prose deployed as `Projects/AGENTS.md` (`registry/context/projects-index.md`) told the agent to load `org-*` skills, which were retired in 0.1.9. That step is gone; redeploy to pick it up. If your overlay has its own `projects-index.md`, remove the same steps there.
- `identity/operating-rules.md` now sends the agent to `Projects/AGENTS.md` under the project root, not to the root `AGENTS.md` that 0.2.0 removed.
- `connect --store` help said `--stage` can't loop several stores; it can.
- Documentation now matches the code: Antigravity takes its `AGENTS.md` from `claude-code` or `context-tree` and deploys none itself; a context-tree machine mount writes no identity files; skill curation lives on machine profiles (`targets/*.yaml` refuses it); `{{returns_root}}` is `<context_root>/.local-memory/returns` when `context_root` is set; a leftover retired-flag line in `user.yaml` stops the load rather than warning; `mitos update` exists; the overlay reference covers `agents/`, `targets/`, `inbox/`, machine `skills:`/`agents:` curation and every project-manifest field. Removed descriptions of features that no longer exist (skill extensions, `SOUL.md`, the console's Disable and Import-from-zip buttons).

## [0.2.0] - 2026-10-15

### Migration Guide: the context tree layout

The context tree now deploys as `Projects/AGENTS.md` (the project roster) plus one `Projects/<Name>/` node per project. The root `AGENTS.md`, `Assistant/` and dynamic branches are gone.

- A machine already on the previous layout keeps every `Projects/` file and every checkout where it is. Run `deploy --machine <name> --prune`: it deletes the old root `AGENTS.md` and `Assistant/AGENTS.md`, then the folders that leaves empty.
- A project with `context_tree:` now mounts at `<local_path>/<subdir>/Projects/`. Run `deploy --prune` on that workstation to clear the old `<subdir>/AGENTS.md` and `<subdir>/Assistant/`.
- A `Mitos Agent` build that needs a root `AGENTS.md` must be updated first: the current one finds a tree by `Projects/AGENTS.md`.
- `deploy --prune` now also removes the empty folders its deletions leave, and reports a folder it keeps because it still holds your files (`kept dir …`).

### Added
- Work items can hold several goals. The effort editor's **Goal** box has a `+` that breaks the goal into a numbered list, and a document can be filed under a goal. A multi-goal Work item renders `**Goals:**` with each goal's documents beneath it, and an Inbox card shows `goals n → m` changes.
- A logo lockup and emblem: the README header and the console sidebar carry them.
- Console: a full-size file editor for a skill's `SKILL.md` and supporting files (Skills → Properties → **Edit files →**), and for an agent's definition. Inbox cards show each supporting file's diff, and a candidate is flagged stale if a supporting file changed on disk after you proposed it.
- Console: a **Permissions** view on the Skills tab showing, per machine, which skills and agents reach it and why. On a machine with a profile under `registry/local/machines/` you can curate its `skills:` per target; saving proposes a `kind: machine` candidate that rewrites only that block.
- Console: `{{#name}}` in a prompt asks for a multi-line field when you copy it. A deploy leaves it as written.

### Changed
- The skill drawer's Supporting Files panel moved into **Edit files →**; the agent form now hosts the same full-size editor and gains **Revert**.
- The context tree deploys only the project tree: `Projects/AGENTS.md` (the project roster) plus one `Projects/<Name>/` node per project, with repo checkouts beside each node, at a machine's `context_root` or under a project's `context_tree` mount. `deploy --prune` now also removes the empty folders it leaves, and reports a legacy folder it keeps because it still holds your files. Checkouts already in `Projects/<Name>/<repo>` stay where they are.

### Removed
- Removed the `Assistant/` branch, the root `AGENTS.md` (`agentic-root.md`) and dynamic branches (`registry/context/<branch>/`) from the context tree. `deploy --prune` deletes the files they deployed.
- Removed the `new-session` skill. Its steps were a copy of the Session Protocol that a planning harness supplies itself. The context-tree operating rules no longer tell the agent to run a skill at a topic shift. A coding-harness machine with no `document_store:` now deploys no core skills.
- Removed the retired-key warning for `mitos_agent` in `user.yaml`. A leftover `mitos_agent:` line now stops the load with an "unknown key" error; delete the line.
- Removed the `mitos_agent_mcp_config` renderer alias. A target naming it falls back to `mcp_servers_json`, so output is unchanged.

## [0.1.9] - 2026-09-29

### Migration Guide: Mitos & Mitos Agent Separation

Mitos Agent now lives in its own standalone repository outside Mitos and consumes the context, skills, and agents Mitos exports. Public Mitos is now a completely harness-neutral context compiler and registry.

#### Renamed Keys
- Machine profile path `assistant_root` is now **`context_root`**.
- Target `agents-md` is now **`context-tree`**.
- Project manifest key `agentic_tree` is now **`context_tree`**.
*(Old key spellings will fail at load time with an informative message pointing to the new key).*

#### Retired `user.yaml` Keys
- `mitos_agent` and `default_deliverables` in `registry/user.yaml` (or `registry/local/user.yaml`) are retired.
- The loader will issue a warning naming the line. Simply delete the line from your configuration.

#### Knowledge Graph Migration
- Retired predicates (`peccia:deliverable`, `peccia:requirementsCoverage`, and `peccia:orgDomain`) are no longer part of Mitos graphs.
- Run `python build/mitos.py graph strip-retired --all` to propose clean graph candidates stripping these triples, then review and accept them in the Inbox.

#### Unknown Target Handling
- Machine profiles targeting an unknown or unavailable target adapter now load with a warning and the **whole machine is skipped** until the target is defined (for example by accepting a harness's target seed in the inbox). `compile` skips it, `deploy --machine` exits non-zero and writes and deletes nothing, and `mitos update --json` carries the warning in `deploy.error`. Other machines are unaffected.

### Added
- **Dynamic Overlay Targets & Data-Driven Generic Planner.** Targets can now be defined as user overlays in `registry/local/targets/*.yaml` alongside core targets. Hardcoded target enumerations replaced with dynamic discovery (`reg.target_names`). The generic target planner `_plan_generic` handles context files, skills, agents, and MCP configs for any target adapter.
- **Multi-Harness Custom Agents as a Core Lane.** Agents are now a core lane across supported harnesses (such as Claude Code at `~/.claude/agents`), supporting harness-specific target blocks, folding agent goals into the prompt body when unsupported natively, and removing the 20-agent limit. The operator console features live target and skill filtering for agents.
- **Skill Scripts Pass-Through.** `render_skill` passes skill `scripts:` frontmatter through as authored for harnesses supporting executable script abilities.
- **Knowledge Graph Strip CLI Tool.** Added `mitos graph strip-retired` CLI verb to automate proposing clean graph candidates stripping retired predicates (`peccia:deliverable`, `peccia:requirementsCoverage`, `peccia:orgDomain`).
- **Candidate Path Confinement & Schema Validation.** Inbox candidate acceptance for targets and identity partials now enforces strict path traversal confinement and schema validation, preserving verbatim content without corruption.
- **Harness-Neutral Core Boundary Enforcement.** Added automated tests (`test_boundary.py`) to enforce harness neutrality and ensure zero direct runtime dependencies or naming of external harness implementations in core.

### Changed
- **Context Tree Target.** Renamed `targets/agents-md.yaml` to `targets/context-tree.yaml`, rekeying `assistant_root` to `context_root` and `agentic_tree` to `context_tree`. Updated partial audiences and removed machine-role exclusivity, allowing context tree targets to cleanly coexist on multi-target machines.
- **Strict Target Validation & Machine Failure Isolation.** If a machine profile specifies an unknown target, the loader warns and the entire machine is safely skipped during compile and deploy rather than producing broken or partial file trees.
- **Preserve Unknown Skill Frontmatter.** Generic targets preserve unknown skill frontmatter byte-for-byte under `frontmatter: full`.
- **Example Machine Agent Validation.** Agent-skill connection checks now skip example template machines (`example: true`), allowing templates to validate without external connection overlays.

### Removed
- **Retired Mitos Agent Artifacts & Org Lane.** Removed direct `targets/mitos-agent.yaml` from core (moved to overlay fixtures). Stripped the retired org lane (including `org-design`, `org-marketing`, `org-software`, templates, and return-record skills).
- **Retired Knowledge Graph Predicates & User Configuration.** Dropped `peccia:deliverable`, `peccia:requirementsCoverage`, and `peccia:orgDomain` predicates, retired ADRs 004 and 005, and deprecated `mitos_agent` and `default_deliverables` keys in `user.yaml`.

### Fixed
- **Flaky Staleness Detection Test.** Resolved intermittent CI failure on Linux runners caused by non-deterministic filesystem glob ordering in `test_compile_status`.

## [0.1.8] - 2026-09-27

### Added
- **Custom Agents management and deployment.** Custom agent definitions are now first-class registry entities in `registry/agents/*.md` and the user's overlay `registry/local/agents/*.md`. Loaded with canonical frontmatter (`name`, `description`, `goal`, `skills`), validated against required skills and targets, and emitted to `assistant_root/agents/<name>.md` for the `mitos-agent` target. Enforces a per-machine active agent limit (maximum 20) with machine-side curation via `agents: {include: [...] | exclude: [...]}`.
- **Operator Console Custom Agents UI & APIs.** New `/api/agents` and `/api/agents/new` endpoints in `review.py`. Added Agents toolbar chip, grid, card, and detail inspector views, as well as create and edit proposal forms with candidate drafting and local storage persistence in `app.js`.
- **Pictures are first-class entries in the knowledge graph.** A PNG, JPEG, GIF or WebP file is now typed `image` and stored as a `schema:ImageObject` — a reference and a description, never the picture itself. Its line in the generated `AGENTS.md`/`AGENTS_DETAILS.md` reads `(<date> · image)`, and a project that holds one gets a single extra line telling the harness to open such entries as images, not text. Projects without pictures compile byte-for-byte as before. SVG, HEIC and TIFF keep their own type, because a vision model cannot view them.
- **The console's document editor has a Type dropdown** over the supported kinds (`document`, `spreadsheet`, `presentation`, `form`, `pdf`, `markdown`, `image`). A document added with **+ Doc** starts on `document`; an existing one keeps its kind. An image cannot be applied with an empty description — for a picture, the description is the only text a harness can match it on.
- **Effort Done state with Implemented Document reference.** Efforts in the Knowledge Graph now support an explicit `Done` state paired with an `Implemented Document` reference, recording completed SDLC work and linking back to the implemented document.
- **Lineage spine & reading-aware requirements receipts.** `requirements-receipt` v1.2.0: Added support for `reading:` lines reporting the plan's working interpretation copied verbatim from the milestones matrix. Multiple evidence pointers are preserved and validated.
- **Knowledge Graph UI enhancements.** Added collapsible Discovery pane and effort sections, graph filtering, aliases, and moves. Added hidden work items toggle menu in the operator console.

### Changed
- **Generated document lines label only non-`document` kinds.** `(2026-07-10 · document)` now reads `(2026-07-10)`; a sheet, pdf, markdown file or picture keeps its `· <type>` label. A plain document is the default, so the label only spent tokens. Redeploy to regenerate `AGENTS.md`/`AGENTS_DETAILS.md`.
- **The `gws` skill (2.2.0) teaches harnesses how to look at a picture:** fetch a download URL (never the base64 content), rewrite only a loopback host to your configured server, save to a temp folder outside any checkout, view, delete, and never paste the URL anywhere — it is a one-hour bearer link. Redeploy to pick it up.

### Fixed
- Editing a document in the console no longer erases its stored link. The editor never sent `webUrl`, so every edit wiped it; an omitted link is now kept.
- A `context.builder` project node (Mitos self-hosting) on a machine that deploys `mitos-agent` now lists its cloned repos as the generated `## Navigation` roster, like every other project node. Before, the agent host had the checkouts on disk but its node named none, so Mitos Agent grounded every session on zero code. Recompile and redeploy the agent host to pick it up; nothing else changes.
- Fixed prompt modal dismiss behavior and skills filter focus handling in the operator console.

## [0.1.7] - 2026-09-18

### Added
- Feature: `mitos update` CLI verb with cross-process concurrency locking. `agentic/update.py` coordinates pulling core (fast-forward only), pulling the local overlay repository, and running deployment in a single command. Uses `lockfile.deploy_lock` with an `O_EXCL` lockfile (`.deploy-lock.json`) and a 15-minute stale timeout to serialize applies across machines. Dirty checkouts skip pulling safely; moved HEAD re-executes; `requirements.txt` changes stop execution. Exposes `--json` for single-line JSON machine reporting. Both repo-root shims (`mitos` and `mitos.cmd`) route the verb.
- Feature: Knowledge Graph project creation in Operator Console. A new `+ New` button in the Knowledge Graph sidebar opens an accessible creation panel with validation, auto-scaffolding, and dark theme design token styling. Backed by `POST /api/project/new` in `review.py` and `mitos project add --root` CLI support.
- Feature: Project work item visibility toggle. Added `peccia:hidden` predicate and `hidden` property to the `CreativeWork` graph dataclass. When hidden, efforts are excluded from compiled markdown context, allowing work items to be drafted or suppressed without deletion. Managed in the console with a row toggle, status badge, and effort editor checkbox.
- Feature: No-store graph scaffolding & document store updating. Projects created without an external document store (`document_store: none`) auto-scaffold a minimal JSON-LD knowledge graph. The console's Project panel allows updating `document_store` via `propose_project_edit`.
- Feature: Skills target filtering with Hide mode. Added a Show/Hide mode toggle on target filter chips in the Skills tab to easily find skills matching or excluding specific targets. Excluded `agents-md` from target chips and added warning badge styling for multi-target exclusions.
- Feature: `mitos_agent` in `registry/user.yaml` (default `false`, overridable in `registry/local/user.yaml`) decides whether the Mitos Agent planning harness is visible. Off, the operator console shows only the coding-harness surface — no org-domain skills under either scope, no `mitos-agent` target chip, no `+ New org` button or `Orgs only` filter, no `Org domain` field in the effort editor, and the nav reads **Skills** rather than **Skills & Orgs** — and `mitos init` stops advertising the agent use case on a fresh setup. The harness is an incubating work in progress and a product that presents it as finished teaches a new user the wrong thing. Nothing is retired: `targets/mitos-agent.yaml`, `machines/example-linux.yaml` and the `org-*` skills all stay in core, `mitos init` still honours a typed `2`, and turning the flag on restores every affordance unchanged.

  **This is a display gate and nothing else.** The compiler never reads it — `deploys_org_content`, `hosts_assistant_tree` and `deploys_assistant_skills` stay keyed to a machine's declared `targets:` — so a fleet that includes a mitos-agent machine compiles and deploys byte-for-byte identically whatever the flag says. No migration, no redeploy required. The value is type-checked strictly at load: `"true"` and `1` raise `RegistryError` rather than reading as truthy, because a typo that silently revealed the harness would be worse than one that failed. It is also deliberately absent from the placeholder token list — `{{user_mitos_agent}}` is not a thing.

  To work on the harness, add `mitos_agent: true` to `registry/local/user.yaml` and press **Reload from disk** in the console. Rationale and the rejected alternatives: `docs/decisions/004-presentation-facade-mitos-agent-flag.md`.

### Changed
- Refactored Org skills as domain expertise: rewritten `org-software`, `org-design`, and `org-marketing` around functional elicitation (identifying FR/NFR/CON, measurable criteria, and closing graph coverage dimensions) instead of simulated corporate hierarchy (CEO/VP/Assistant).
- Replaced agent-only skill execution with owner delegation: `project-update` (v3.0.0) and `graph-bootstrap` now direct the repository owner to execute update/sync CLI commands rather than issuing shell steps directly. Added a static AST guard in `test_targets.py` enforcing this rule.
- Public documentation now describes Mitos as what it is today: a context registry and compiler that keeps one canonical body of context — a knowledge graph, your personal details, and an MCP connection — in front of every third-party coding harness. `README.md` is rewritten around that loop; `docs/targets/mitos-agent.md` and `docs/org-templates.md` are removed, and the remaining reference-level mentions are scrubbed. The planning harness returns as documented product when it ships. Pages that document a genuine cross-repo contract (`docs/implemented-document-identity.md`) keep their mentions and now say up front that they describe a contract, not a feature you configure.
- Adopted Example User persona across all documentation, sample templates, and test suites.
- Console UI polish: canonical base styles for inputs, textareas, and selects using design tokens, custom theme-adaptive SVG select chevrons, framed panel cards for drawer sections, and borderless icon close buttons.

### Removed
- Retired the simulated C-suite department extension mechanism (`extends_skill`, `extends_role`, `compose_skill_body`, console role hierarchy tree, and "+ Extend department") along with associated tests.
- Internal: the dead Org-tab leftovers in `build/review_ui/app.js` (`renderOrg`, `loadOrgData`, and the `orgDomain`/`orgViewMode` module state). All three wrote to a `#view-org` element `index.html` lost when the Org tab merged into Skills in 0.1.2.

### Fixed
- Fixed effort editor in Operator Console unconditionally dereferencing the `Org domain` select; now preserves stored `orgDomain` when the field is hidden so editing an effort with the harness off cannot propose its org tag away.
- Fixed documentation drift, broken internal links, and CLI command reference gaps.
- Preserved effort keywords during graph edits in `review.py`.

## [0.1.6] - 2026-09-02

### Added
- Feature: The seven `delivers:` skills now publish their finished record to the project's shared connection, not just the local `{{returns_root}}` file. The publish step reads the machine's `{{connection}}` token so the harness names a real store instead of hunting for a connection heading in always-on context (a coding-only machine has a live `mcp.json` with nothing naming it, which is why the feature's first cut correctly refused to guess and published nothing). It publishes the FULL record — the `---` header included, since a body-only copy carries no `work:`/`run:` fields and reads to the operator as "nothing published" — and reads the copy back to report a store that reformats it. Each record's `## Identity` block now carries `schema`, `work`, `format` and `produced_by` alongside `run`/`deliverable`: a document imported into a store loses its `---` fence to a horizontal rule, so the block is the one carrier that survives that round trip; a work item key with no `__` still keeps the block, dropping only the `isPartOf` mapping rather than the whole thing. A new `return-record` identity variant (`docs/implemented-document-identity.md`) adds `http://peccia.net/deliverable` under the same bare schema.org context an effort's forward contract uses, so an effort declaring `tests` and a record answering `tests` share one vocabulary in both directions; `IDENTITY_TYPES` narrows to `implemented-requirements` — a run's records are Mitos-Agent's raw input for the one Implemented Document it produces, not project documents Mitos itself claims.
- Feature: Repo-root `mitos` (POSIX sh) and `mitos.cmd` shims resolve `build/.venv`'s interpreter and route interactive verbs (`init`, `project`, `connect`, `connectors`, `sync`) to `build/mitos.py`, everything else to `build/compile.py` — a new deterministic verb needs no shim edit. `test_cli_shim_verbs_match_mitos_py` guards against an interactive verb silently falling through to the compiler's `invalid choice` error.
- Feature: The console's "Tweak & map" flow prefills the effort selector from Mitos-Agent's identity fragment. A new `mitos.py peek` verb prints one staged document's raw content via its resolved connector (console-only, a subprocess like `connect`); the console scans the result for the JSON-LD identity block and degrades silently — no suggestion, never an error — on an unreachable store, unparseable JSON, wrong type, or an effort id the project's graph doesn't know. The editor opens immediately regardless of the network, and prefills the Parent selector only if a suggestion arrives before the operator has picked one themselves.
- Feature: `hidden: true` on a project manifest keeps a project's context out of every deployed tree — deliberately independent of `stage:`, since a `maintain`-staged project still needs its context deployed. Filters both `reg.projects` and `reg.graphs` (the agentic-graph reference tree reads `.graphs` directly, so filtering only one leaves a hidden project half-visible); `loader.load()` itself doesn't filter, so the manifest and graph still load and query fine outside planning. Editable from the console's Project panel (Hidden checkbox + summary badge).
- Feature: `keywords` on a `CreativeWork` effort (`schema:keywords`, JSON-LD) renders an `_Also known as: …_` line in generated markdown; project manifests gain an optional `aliases` field, validated for format/characters and rendered onto roster lines.
- Added a static AST-based guard (`test_boundary.py`) walking every module under `build/` and failing if any real import names `mitos_agent` — distinguishing actual imports from harmless string/identifier references (e.g. `mitos_agent_mcp_config`) — enforcing the "Mitos never depends on Mitos-Agent" architectural invariant in code rather than contributor discipline.
- Feature: `repo_ssh_keys:` in a project manifest — a mapping of checkout basename to private key (bare filename or path), same shape and validation as `repo_branches:`/`repo_notes:`. Fixes auto-clone/pull against per-repo GitHub deploy keys: without it, `deploy` authenticated every repo with whatever identity was ambient on the box, which fails outright for any repo scoped to its own deploy key — the failure surfaced as git's generic SSH "Permission denied (publickey)" text, truncated by mitos's own error-tail logic down to a single trailing fragment ("...and the repository exists.") that read as a non-sequitur. A bare filename resolves to `~/.ssh/<name>` (`agentic.sshkey`, shared with the overlay-hub `sync.git.ssh_key`), so one manifest entry authenticates on every machine that carries a matching-named key — no per-machine config needed. `_git_clone` pins `core.sshCommand` on the clone itself and persists it on the checkout; `_git_pull` reconciles it (including clearing it if the entry is removed) before every fetch. A key file missing on the deploying machine now fails fast naming its resolved path, instead of after a real network round-trip.

### Changed
- `claude-app` (a `mode: zip` manual target — the only kind, since claude.ai exposes no filesystem or upload API) no longer honors machine `include:`/`exclude:` curation: staging isn't deploying, and excluding a skill from a staged zip only cost the operator a registry edit and redeploy to get back a choice upload time already makes. Scope-leak warnings (`SCOPE_IGNORING_SKILL_TARGETS`) narrow to `mitos-agent` alone, since a staged zip is inert and has leaked nowhere — on windows-main this retires all 7 standing skill warnings with no deployment loss. `requires_server:` still gates a manual target; a curation block on one is now refused at load rather than silently ignored.
- Migrated skill frontmatter's legacy `hermes:` tag key to `mitos_agent:` across all 17 registry skills and dropped the `fm.get("hermes")` render fallback, along with the remaining Hermes references in loader/planner/render/review comments, `targets/mitos-agent.yaml`, `AGENTS.md`, docs, and six test modules — the legacy target retired in 0.1.5 but its name lived on in dozens of places.
- Internal: trimmed and deduplicated this repo's own builder context (split the Mitos project node from its `AGENTS.md` self-doc artifact, -29% on the largest reference table), refreshed onboarding docs (README primer, Quick Start, command reference), and closed a requirements-coverage documentation gap.
- A skill declaring `delivers:` now deploys **only where some effort in the registry declares that deliverable** — the fourth non-curatable gate in `planner._selected_skills`, and the exact inverse of the `deploy --dry-run` warning that reports a declared deliverable no skill can produce. Before this, the seven return-lane skills carried `targets: [claude-code, antigravity, claude-app, mitos-agent]` and therefore landed on every machine, including a laptop running one coding harness and nothing that reads a return record: seven procedures for a lane that setup had not opted into, paid for in the skill roster of every session. The gate reads the **registry**, not the machine, and that distinction is load-bearing — a coding-only box whose records a Mitos Agent elsewhere harvests still receives them (`{{returns_root}}`'s `.mitos-returns/` fallback exists for exactly that box), which a gate on `mitos-agent` being a target *here* would have deleted. Example graphs step aside once real projects exist, the same rule the graph roster applies, so a shipped sample cannot switch the lane on for a fleet that never asked for it. Deliberately **silent**: unlike curation and `requires_server:`, no declared deliverables is the DEFAULT state, so a warning would fire on every deploy of a correct configuration with no way to silence it but to declare work you do not do. A fresh clone now receives none of the seven; to turn the lane on, declare the deliverable on an effort and redeploy. **Run `deploy --machine <name> --prune`** to remove copies a machine already has.
- `requirements-receipt` (1.1.0): the skill now reads the export's **header fields** instead of scraping its title. A Mitos Agent export opens with a `---` block carrying `work`, `requirements` and `digest`, so the key the whole return lane joins on is a field rather than something lifted out of `# Requirements: <key>` — string interpretation at the one point the lane's parsing-not-interpretation claim is load-bearing. The harness is also told to copy `digest` into its record's `export_digest`, which is how an owner is told their requirements moved on after the document was handed over, and to **omit it rather than guess**: a wrong digest reports requirements as stale when they are not, and a warning that cries wolf is one nobody reads. The title fallback is documented and kept, because skills deploy per machine and a receipt written between the agent shipping and a machine being redeployed must still parse. **Redeploy each machine** for harnesses to pick this up.

### Fixed
- Return records were landing in a project's watched folder and being ingested as project context — four runs rendered a finished implementation's claims into that project's generated `AGENTS.md` as always-on fact, while the evaluation folder meant to hold them stayed empty. The publish step named a store and no destination, so the harness picked the nearest folder it knew about. Added `returns_container` to a connection in `servers.yaml` — the folder id return records publish into and mitos-agent reads back, named once so writer and reader can't disagree — and the seven skills now refuse to guess a destination, least of all a project folder in the same store, when the token stays literal.
- An effort with no documents mapped rendered nothing — no goal, no expected deliverables, no requirements coverage — even though those are declared in the graph rather than derived from documents, and the deliverables line is documented as ungated in every generated view. `_doc_block` returned early on `not pg.documents` and `_grouped`'s `has_efforts` only asked whether an effort HELD a document; now only "no documents AND no efforts" short-circuits, and an empty-but-declared effort renders with an explicit "no documents in this effort" note.
- `mitos init`'s org-routing prompt told a new user the right org "activates per-project via each project's `org:` field" — no such field exists; `loader._validate` rejects `org:` on a manifest, and an org domain is tagged per EFFORT (`orgDomain`) in the knowledge graph, routed per task rather than per project. Setting up a Mitos Agent machine is exactly when a new user meets this prompt, so the wizard was teaching the one thing guaranteed to fail.
- Nested markdown lists in the operator console's preview rendered as stray text or a `<pre class="poetry">` block — snarkdown's indented-block rule matched ahead of its list rule, and nested lists are out of scope upstream. Replaced with `marked` 12.0.2 (still sanitized through `DOMPurify.sanitize()`, which does the work `marked` deliberately doesn't); the preview also gained GFM tables/task-list styling and list/heading/blockquote/pre/hr rules it previously had none of.
- Console: the effort editor never opened. `+ Work` and an effort row's `Edit` set the editor state and re-rendered, but the card itself threw while being built and vanished with the throw, so both buttons appeared to do nothing. `bindEnterToApply` walked every field the card had registered and called `addEventListener` on it — and a checkbox GROUP (expected deliverables, requirements coverage) registers itself as a plain `{name: checkbox}` map, which has no such method. Present since expected deliverables introduced the first checkbox group. It now binds only real elements.

### Added
- Feature: Console — per-project default deliverables, editable through the existing `kind: project` valve. All three states are authorable: inherit (key absent), an explicit set, or an explicit *empty* set meaning "inherit nothing". The registry-wide value is shown read-only beside it — it lives in `registry/user.yaml` and is edited there, and a candidate lane for one rarely-changed key would be more machinery than the edit is worth.
- Feature: Console — the effort editor marks each deliverable with which skill produces it, or `(no skill)` when nothing declares `delivers:` for it. Registry-wide on purpose: `deploy --dry-run` already reports the exact per-machine gap, and a badge that changed meaning with the machine selector would be read as that check without being it.
- Feature: Six deliverable skills — `documentation`, `tests`, `changelog`, `deploy-book`, `runbook`, `migration-notes`. One per term, each declaring `delivers:`, deployed to every harness. Every declared deliverable in the registry now has a procedure that produces it, and `deploy --dry-run` reports zero undelivered warnings on every machine (it reported four per machine before these landed — which is exactly the state that warning exists to surface). Each carries a real procedure rather than a template: `documentation` fixes what the change made FALSE before writing anything new, because stale documentation is worse than missing documentation; `tests` requires that a test would fail with the change reverted, or it is coverage theatre; `changelog` writes for the reader rather than the author and says no entry beats a vague one; `deploy-book` gives every step a way to tell whether it worked and writes the rollback before it is needed; `runbook` is written for 3am, organised by symptom, and names the actions that look right and make things worse; `migration-notes` leads with whether the reader must act and by when.
- Feature: `{{returns_root}}` machine token — where a coding harness writes what it produced. On a machine hosting Mitos Agent this is its state directory's `returns/`, the exact folder `mitos-agent returns` reads; on a coding-only box it falls back to a machine-wide `.mitos-returns/` beside the checkouts. Deliberately NOT reusing `{{project_root}}`, which falls back to `projects_root` there and would have put records inside a path the harness's resolver never looks at while looking like it had worked — a silently wrong path is worse than an obviously separate one, and the fallback is read with `mitos-agent returns --from`.
- Feature: The `requirements-receipt` skill — the return lane's close-out, deployed to every harness (`claude-code`, `antigravity`, `claude-app`, `mitos-agent`). After an implementation it writes a structured record of what happened to each requirement, keyed by the ids the export minted, into `{{returns_root}}/<run>/requirements-receipt.md`. Not a summary: a summary is prose nobody can check, and this is a parseable answer to a document that named its requirements by id. It instructs the harness to separate `evidence:` (a pointer someone can follow) from `claim:` (an assertion), to use `contested` when it believes a requirement itself is wrong — the one way a harness can push back without being able to withdraw anything — and to write nothing rather than something close, because a malformed record is refused and a missing one is a visible "no return filed", while a half-parsing one is neither.
- Feature: `delivers:` skill frontmatter — binds a skill to the `KNOWN_DELIVERABLES` term it satisfies, so the forward contract an effort declares and the procedure that answers it are a checkable pair. One skill per deliverable, never one skill for all of them: the set is meant to grow, so adding a deliverable is an addition (a new file) rather than a modification to a file that keeps getting longer. An unknown value fails the compile — a typo here is worse than a missing skill, because the skill deploys, looks correct, and satisfies nothing. Editable from the console's skill metadata panel.
- Feature: `deploy --dry-run` warns when an effort declares a deliverable no skill on that machine knows how to produce. Without it an effort can declare `deploy-book`, every harness can read the compiled line asking for one, and no skill anywhere describes how to write one — a gap discovered months later by the deploy book's absence. Reported once per term with the efforts that want it, so adding one skill retires exactly one line. Warn-only: an effort may legitimately be ahead of its skills.
- Feature: Default deliverable sets — a new effort starts with the deliverables its project declares in `registry/projects/<slug>.yaml`, falling back to `default_deliverables` in `registry/user.yaml` (shipping as `[documentation, tests]`, the two every kind of work owes regardless of shape). An effort that declares its own set never consults either. `default_deliverables: []` inherits nothing and is deliberately distinct from omitting the key. Both levels validate against the same closed vocabulary a declared deliverable does, because a default is copied onto real efforts and a typo would otherwise mint invalid ones from a file nobody looks at twice. The console resolves the chain server-side and prefills the `+ Work` editor, so the client never reimplements it. `registry/user.yaml` now holds two groups — identity and defaults — and only identity keys become template tokens.
- Feature: Console warns when an effort declares requirements coverage but no `requirements-receipt` — the gathering half of the loop would otherwise close quietly, with work happening and nothing reporting which requirements it met. Declared coverage is the checkable proxy Mitos has for "this effort gathers requirements"; settled requirements live in the agent's dossier, across the boundary. A warning, never a block.
- Feature: Three deliverable terms for the return lane — `runbook`, `migration-notes`, and `requirements-receipt` join `KNOWN_DELIVERABLES`. Appended, never inserted: `_ordered` walks the vocabulary in order and filters, so a term added at the end leaves every existing effort's serialized bytes untouched, while inserting one mid-tuple would reorder every effort declaring a later term and produce a graph diff on projects nobody edited. The boundary between the three adjacent terms is written down at the vocabulary rather than left to be guessed: `deploy-book` is how to ship one change, `runbook` is how to operate the result afterward, `migration-notes` is what changed for existing data and consumers. `requirements-receipt` carries per-requirement outcomes keyed by the ids an export minted — a deliverable, not a "summary", because it has a defined shape a reader can check.
- Feature: Requirements coverage (the interview contract) on graph efforts — a repeated `peccia:requirementsCoverage` predicate on a `CreativeWork` node, authored via the console effort editor's checkbox group over a closed vocabulary (`performance`, `security`, `failure-recovery`, `data-retention`, `access-control`, `scale`). Where expected deliverables name what an implementation must produce, this names the dimensions a requirements-gathering session must not leave unasked. Validated at load and at propose time; compiles to an ungated `_Requirements coverage: …._` line under the effort's heading in every generated view, after the deliverables line.
- Feature: Expected deliverables (the forward contract) on graph efforts — a repeated `peccia:deliverable` predicate on a `CreativeWork` node, authored via the console effort editor's checkbox group over a closed vocabulary (`documentation`, `tests`, `changelog`, `deploy-book`). Validated at load and at propose time; compiles to an ungated `_Expected deliverables: …._` line under the effort's heading in every generated view, which the Mitos Agent planning harness reads to seed a plan's `## Expected Deliverables` checklist.

## [0.1.5] - 2026-08-23

### Major Architectural Shift — Introduction of Mitos Agent
- **Mitos Agent Planning Target (`mitos-agent`)**: Introduced `targets/mitos-agent.yaml` as the first-class target for the Mitos-native planning harness, retiring the legacy Hermes target. Deploys the dedicated planning operating tree under `assistant_root` (`~/MitosAgent/`) with structural node navigation, operating rules, and session protocol.
- **Agentic Repo Clone & Pull Lane**: Added auto-cloning and fast-forward pull lanes for multi-repo project checkouts in agentic operating trees (`~/MitosAgent/Projects/<name>/<basename>/`) and reference mounts, supporting branch tracking (`repo_branches`) without manual workspace management.
- **Coding Harness Decoupling**: Completely decoupled standalone coding harness targets (`claude-code`, `antigravity`) from assistant-level baggage. A clean coding workstation receives only relevant project context and skills, without inheriting unused assistant trees or workspace document stores.

### Added
- Feature: `requires_server:` skill frontmatter — a skill that is nothing but instructions for one MCP server's tools deploys only to machines declaring that server in `document_store:`. Applied to the shipped `gws` and `graph-bootstrap` skills.
- Feature: Scoped console Prompt Library and Skills & Orgs views to active machine configurations.

### Fixed
- Fix: A brand-new coding-harness-only machine (`mitos init` use cases 1 and 2) no longer receives assistant/workspace content it never asked for. `gws` SKILL.md was deployed to every claude-code/antigravity/claude-app surface, and the gws MCP server was spliced into Antigravity/Claude Desktop configs, regardless of whether the user had Google Workspace at all — all of it is now gated on the machine's `document_store:`, which no shipped `machines/example-*.yaml` use-case template declares.
- Fix: `registry/identity/operating-rules.md` claimed `audience: [mitos-agent, claude-code, antigravity, agents-md]` while consisting entirely of agentic-tree rules — every coding-harness `CLAUDE.md` was told to run the assistant-only `new-session` skill and to navigate an `AGENTS.md` tree that does not exist there. Retagged to `[mitos-agent, agents-md]`.
- Fix: Core identity prose named the maintainer literally ("Paul's documents…", "a project of Paul's") and hardcoded Google Workspace; it now uses the `{{users_given_name}}` placeholder and describes the store generically, and no longer points at a `plan` skill that does not ship in core.
- Fix: `planner.skill_deploy_warnings` no longer misattributes a connection-gated skill to machine curation — it names the missing connection and `document_store:` as the fix.
- Fix: Neutralize stdin in the stdlib test runner to avoid hanging on non-interactive test suites.

## [0.1.4] - 2026-07-26

### Added
- Feature: Generate repo roster inside `## Navigation` section of project nodes with manifest `repo_notes:` field.
- Feature: End-to-end editable project properties (`propose_project_edit` + `kind:project` inbox candidates and console Project panel).
- Feature: Multi-region carve and rejoin support in `split_live_sections` for ordered partial sections.

### Changed
- UI: Unified design system tokens, CSS container queries, WCAG 2.5.8 control sizing, ARIA roles, and collapsible project identity header in operator console.

### Fixed
- Fix: Gate org content on `hermes` target rather than `agents-md` to avoid leaking org lines to non-Hermes setups.
- Fix: Stdlib test runner now handles pytest fixture parameters (`monkeypatch`, `tmp_path`) via a test runner shim (`conftest.py`).
- Fix: Operator console layout issues, dock z-index positioning, and invisible stage badges.

## [0.1.3] - 2026-07-18

### Added
- Feature: Added New Prompt creation flow to the operator console.
- Feature: Operators can now rename watched folders and queries.
- Feature: Added multi-scope staging for document enumeration.
- Feature: Added user-defined Goal property to work efforts.

### Changed
- Refactored: Clone project repositories fully rather than using shallow clones.
- UI: Miscellaneous console UX fixes.

## [0.1.2] - 2026-07-11

### Added
- Feature: Multi-store `document_store` support — a project or machine can draw its knowledge graph from more than one document store at once, with per-store document tagging and one generated section per store in `AGENTS.md`/`AGENTS_DETAILS.md`.
- Feature: Diff-aware graph candidate review — the Inbox shows an added/changed/removed summary for knowledge-graph candidates instead of only a raw line diff, and de-emphasizes (never hides) Accept for true no-ops.
- UI: Hover-revealed row-level Copy button on every Prompt Library row, and Ctrl/Cmd+Enter in the command palette to copy without closing it.
- UI: Compact E/M draft-state badges (replacing the old "edited"/"base moved" text tags), shared between the Prompt Library and Skills & Orgs tabs, plus a fullscreen toggle on the contextual editor.

### Changed
- Refactored: Retired the Claude Code subagents lane (`registry/agents/`, the `agents:` manifest field, `Agent`/`render_agent`) — skills already cover the reusable-behavior story, and Claude Code ships a built-in code-reviewer agent.
- UI: Console visual-craft cleanup — softened the light-mode panel color, fixed a z-index collision between the deploy-confirm modal and the command palette, and split the expanded skill card into a two-column layout.
- UI: Unified filter-chip padding/font-size across the Prompt Library and Skills & Orgs tabs so the same control looks identical in both places.

### Fixed
- Fix: A CSS specificity bug that squashed the Favorites "Manage"/"Unpin selected" buttons to crushed padding.
- Fix: The New Skill form being clipped by an inherited max-height, and guarded the Project scope option against selection when a skill has no bound projects.

### Breaking Changes
- Any project manifest with an `agents:` field now fails validation at compile time — remove the field; skills cover the same reusable-behavior story.

## [0.1.1] - 2026-07-09

### Added
- Feature: Compile and deploy directly from the operator console.
- Feature: Machine role exclusivity and `agentic_tree` project mounts.
- Feature: Antigravity IDE support and project-scoped skill curation/scoping.
- Feature: Add Discovery/Recovery dismissal to the Knowledge Graph tab in the operator console.

### Changed
- Refactored: Renamed `gemini` target to `antigravity`.
- Refactored: Moved skill curation to machine profiles.
- Refactored: Brought Antigravity skills into the Agent Skills standard and retired the prompt lane.
- Refactored: Deduplicated session/plan rules, fixed tool names, and restored `project_root` token.
- Refactored: Lead operating root with the boot action in context rendering.
- UI: Hidden example machines from the operator console selector.

### Fixed
- Fix: Eliminated inbox candidate folder race causing "Failed to fetch" errors.

## [0.1.0] - 2026-07-09

### Added
- Core Compiler, Local Connectors, and Multi-Repo Personas.
