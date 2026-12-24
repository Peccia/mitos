import { button } from "../../components/button.js";
import { card } from "../../components/card.js";
import { chip } from "../../components/chip.js";
import { field } from "../../components/field.js";
import { helpTip, withHelp } from "../../components/help-tip.js";
import { openModal } from "../../components/modal.js";
import { toast } from "../../components/toast.js";
import { post, refresh } from "../../core/api.js";
import { el } from "../../core/dom.js";
import { S, skillsToLookUp } from "../../core/state.js";
import { showTab } from "../../shell/rail.js";
import { draftClear } from "./drafts.js";
import { renderGraph, selectProject } from "./list.js";

function resetNewProjectDraft() {
  S.newProjectDraft = { slug: "", name: "", document_store: "none" };
}

// Open a project's Edit-properties dialog from anywhere (the header's own button, a project
// chip in the Permissions view): switch to the Projects view, select the project, and open
// the dialog seeded from its current manifest.
function openProjectEdit(slug) {
  const g = (S.STATE.graphs || []).find((x) => x.slug === slug);
  if (!g) { toast(`Project ${slug} not found.`, 3000); return; }
  showTab("graph");
  selectProject(slug);
  openProjectEditModal(g);
}

// ── Project header: identity (name, id, layer badges, store), the counts of mapped
// documents, repositories and bound skills, and the View config and Edit properties controls.
// Edits propose a `kind: project` inbox candidate (POST /api/project/edit) — reviewed and
// Accepted in the Inbox like everything else; nothing here writes the registry directly.
//
// Resting state is the header and one line of counts (F1 of the console usability audit): the
// repo roster and description used to render in full on every visit, costing 340–560px of
// vertical space. View config discloses that read-only detail in a panel under the header.
function buildProjectPanel(container, g) {
  const repoCount = (g.repo || []).length;
  const docCount = (g.documents || []).length;

  const regSkillMap = new Map(skillsToLookUp().map((s) => [s.name, s]));
  const boundSkills = g.skills || [];
  const projectScopedBound = [];
  const globalBound = [];
  const unknownBound = [];
  for (const sname of boundSkills) {
    const s = regSkillMap.get(sname);
    if (!s) {
      unknownBound.push(sname);
    } else if ((s.frontmatter && s.frontmatter.scope) === "project") {
      projectScopedBound.push(sname);
    } else {
      globalBound.push(sname);
    }
  }
  const noteCount = globalBound.length + unknownBound.length;

  const title = el("div", "project-title-row");
  title.append(el("h1", "project-panel-title", g.name),
    chip({ label: g.slug, variant: "status", id: true, title: "Project id" }));
  if (g.is_local) title.append(el("span", "badge overlay", "overlay"));
  if (g.hidden) {
    const badge = el("span", "badge", "hidden");
    badge.title = "Kept out of every deployed tree — the manifest and graph still load and query fine.";
    title.append(badge);
  }
  title.append(chip({ label: g.document_store || "none", variant: "status", title: "Document store" }),
    helpTip({ label: "Projects", text: "Map, edit, and remove documents below — changes collect in the dock and submit as one "
      + "kind:graph candidate to Accept in the Inbox. These changes never write the registry directly." }));

  const configBtn = button({ label: S.projectConfigOpen ? "Hide config" : "View config", variant: "secondary",
    onClick: () => { S.projectConfigOpen = !S.projectConfigOpen; renderGraph(); } });
  configBtn.setAttribute("aria-expanded", String(S.projectConfigOpen));
  const editBtn = button({ label: "Edit properties", variant: "secondary", onClick: () => openProjectEdit(g.slug) });

  const counts = el("div", "project-counts");
  counts.append(el("span", "muted", `${docCount} mapped`));
  if (repoCount) counts.append(el("span", "muted", `${repoCount} repo${repoCount === 1 ? "" : "s"}`));
  if (projectScopedBound.length) {
    counts.append(el("span", "muted", `${projectScopedBound.length} bound skill${projectScopedBound.length === 1 ? "" : "s"}`));
  }
  if (noteCount) {
    counts.append(chip({ label: `${noteCount} bound skill note${noteCount === 1 ? "" : "s"}`, tone: "pending",
      title: "A bound skill has no effect or is unknown — open View config",
      onClick: () => { S.projectConfigOpen = true; renderGraph(); } }));
  }

  const head = card({ variant: "action", title, actions: [configBtn, editBtn], body: [counts], className: "project-panel" });
  container.append(head);

  if (S.projectConfigOpen) {
    const detail = [];
    if (g.description) detail.push(el("p", "card-note muted", g.description));
    detail.push(el("p", "card-note muted", `Document store: ${g.document_store || "none"}`));
    if (projectScopedBound.length) {
      detail.push(el("p", "card-note muted", `Bound skills: ${projectScopedBound.join(", ")}`));
    }
    if (globalBound.length) {
      detail.push(el("p", "card-note muted", `no effect: ${globalBound.join(", ")}`));
    }
    if (unknownBound.length) {
      detail.push(el("p", "card-note muted", `unknown: ${unknownBound.join(", ")}`));
    }
    if (repoCount) {
      const list = el("div", "card-note project-repo-list");
      for (const url of g.repo) {
        const bn = repoBasename(url);
        const desc = (g.repo_notes || {})[bn] || "";
        const row = el("div", "project-repo-view-row");
        row.append(el("code", "", bn + "/"));
        if (desc) row.append(el("span", "muted", desc));
        row.append(el("span", "muted repo-url", url));
        list.append(row);
      }
      detail.push(list);
    }
    if (!g.description && !repoCount && !boundSkills.length) detail.push(el("p", "card-note muted", "No description or repos set."));
    container.append(card({ variant: "elevated", title: "Configuration", body: detail, className: "project-config-detail" }));
  }
}

// Last path segment of a git URL, minus a trailing .git — mirrors loader._repo_basename
// client-side (the server is the source of truth; this is purely for display grouping,
// matching repo URLs in g.repo to their g.repo_notes description).
function repoBasename(url) {
  let s = (url || "").trim().replace(/\/+$/, "");
  if (s.endsWith(".git")) s = s.slice(0, -4);
  const parts = s.replace(/:/g, "/").split("/");
  return parts[parts.length - 1] || "repo";
}

// ── The Identity field of Edit properties: one tick per Identity file, drawn from what the server
// answers (graph_index → identity). `value()` is null until the owner changes a tick or clears an old
// name, so an Apply about something else never makes a choice.
let identitySeq = 0;
function identityField(g) {
  const wrap = el("div", "graph-field identity-field");
  const id = `identity-field-${++identitySeq}`;
  const head = el("div", "field-label", "Identity");
  head.id = id;
  wrap.setAttribute("role", "group");
  wrap.setAttribute("aria-labelledby", id);
  const data = g.identity;
  wrap.append(data ? withHelp(head, "Identity",
    "Tick the texts this project should get. Press Apply, accept the change in the Inbox, then deploy.") : head);
  if (!data) {
    wrap.append(el("div", "ui-field__hint", "Mitos sent no Identity texts for this project, so they can't be changed here. Press Reload."));
    return { node: wrap, value: () => null, refuse: () => false };
  }
  const label = (f) => f.title + (f.reader ? ` (${f.reader})` : "");
  if ((S.STATE.candidates || []).some((c) => c.kind === "project" && c.project === g.slug)) {
    wrap.append(el("div", "ops-callout ops-callout--warn",
      "A change to this project is waiting in the Inbox. The ticks show what counts now."));
  }
  const live = el("div", "ui-field__hint");
  live.setAttribute("role", "status");
  live.setAttribute("aria-live", "polite");
  const error = el("div", "ops-callout ops-callout--error");
  error.setAttribute("role", "alert");
  error.hidden = true;

  const kept = new Set(data.missing);
  for (const name of data.missing) {
    const box = el("div", "ops-callout ops-callout--warn identity-missing");
    box.append(el("span", "", data.warnings[name]), button({ label: "Clear", title: `Clear the old name ${name}`, onClick: () => {
      kept.delete(name);
      box.remove();
      live.textContent = `${name} is cleared once you press Apply and accept the change.`;
      rows[0].input.focus();
    } }));
    wrap.append(box);
  }

  const rows = data.files.slice()
    .sort((a, b) => (a.assistant - b.assistant) || a.title.localeCompare(b.title))
    .map((f, i) => {
      const input = el("input"); input.type = "checkbox"; input.checked = f.on;
      const lbl = el("label", "target-check identity-row");
      lbl.append(input, el("span", "identity-title", label(f)), el("span", "identity-file", `${f.name}.md`));
      const warn = el("div", "ops-callout ops-callout--warn", data.personal_warning);
      warn.id = `${id}-warning-${i}`;
      return { f, input, lbl, warn };
    });
  const sync = (r) => {
    r.warn.hidden = !(r.f.assistant && r.input.checked);
    if (r.warn.hidden) r.input.removeAttribute("aria-describedby");
    else r.input.setAttribute("aria-describedby", r.warn.id);
  };
  for (const r of rows) {
    r.input.addEventListener("change", () => {
      live.textContent = "";
      error.hidden = true;
      // one text per title: a project reads that it is one thing, not two
      for (const other of rows) {
        if (!r.input.checked || other === r || !other.input.checked || other.f.title !== r.f.title) continue;
        other.input.checked = false;
        sync(other);
        live.textContent = `${label(other.f)} is now unticked: a project gets one ${r.f.title}.`;
      }
      sync(r);
    });
    sync(r);
    wrap.append(r.lbl, r.warn);
  }
  wrap.append(live, error);
  return {
    node: wrap,
    value: () => (rows.some((r) => r.input.checked !== r.f.on) || kept.size !== data.missing.length
      ? [...rows.filter((r) => r.input.checked).map((r) => r.f.name), ...kept] : null),
    refuse: (text) => { error.textContent = text; error.hidden = false; rows[0].input.focus(); },
  };
}

// ── Edit properties: a modal with the whole form (name, description, document store, the hidden
// tick, bound skills, Identity texts, repositories and folders, each with add and remove) and Cancel and Apply.
function openProjectEditModal(g) {
  const vals = {
    name: g.name || "", description: g.description || "",
    document_store: g.document_store || "none",
    hidden: !!g.hidden,
    skills: (g.skills || []).slice(),
    repos: (g.repo || []).map((url) => ({ url, description: (g.repo_notes || {})[repoBasename(url)] || "" })),
  };
  const form = el("div", "project-edit-form");
  const nameF = field({ label: "Name", value: vals.name, placeholder: "Project name" });
  const descF = field({ kind: "textarea", label: "Description", value: vals.description,
    placeholder: "one-line summary shown on the generated Project Roster" });
  descF.input.rows = 6;
  const storeF = field({ kind: "select", label: "Document Store", value: vals.document_store || "none",
    options: [{ value: "none", label: "none (no document store)" }, ...(S.STATE.known_stores || []).map((s) => ({ value: s, label: s }))] });
  form.append(nameF, descF, storeF);

  // Hidden — keeps a finished/parked project out of every deployed tree (no tree node, no
  // roster entry, no clone, no per-project AGENTS.md/CLAUDE.md) without touching the
  // manifest or graph, which still load and query fine.
  const hiddenBox = el("input"); hiddenBox.type = "checkbox"; hiddenBox.checked = !!vals.hidden;
  const hiddenLbl = el("label", "target-check");
  hiddenLbl.append(hiddenBox, document.createTextNode(" Hidden — keep out of every deployed tree"));
  form.append(hiddenLbl);

  // Bound skills (this project's checkouts)
  const skillsWrap = el("div", "graph-field");
  skillsWrap.append(withHelp(el("label", "", "Bound skills"), "Bound skills",
    "Select skills to install in this project's folder. Missing a skill? In Skills, set Scope to Project, choose a tool that supports it, then save and accept the change."));
  const skillsGroup = el("div", "target-checks");
  const boundChecked = new Set(vals.skills || []);
  const skillBoxes = {};
  const allRegSkills = (S.STATE.prompts && S.STATE.prompts.skills) || [];
  const regSkillMap = new Map(skillsToLookUp().map((s) => [s.name, s]));
  const candidateSkills = new Set(allRegSkills.filter((s) => s.can_bind).map((s) => s.name));
  for (const name of boundChecked) candidateSkills.add(name);
  for (const name of Array.from(candidateSkills).sort()) {
    const lbl = el("label", "target-check");
    const box = el("input"); box.type = "checkbox"; box.checked = boundChecked.has(name);
    skillBoxes[name] = box;
    lbl.append(box, document.createTextNode(" " + name));
    const s = regSkillMap.get(name);
    if (!s) {
      lbl.append(el("span", "muted", " (unknown)"));
    } else if ((s.frontmatter && s.frontmatter.scope) !== "project") {
      const warn = el("span", "muted", " (global — binding has no effect)");
      warn.title = "Global skills are already available across projects. Set Scope to Project to limit this skill.";
      lbl.append(warn);
    }
    skillsGroup.append(lbl);
  }
  skillsWrap.append(skillsGroup);
  form.append(skillsWrap);

  const identity = identityField(g);
  form.append(identity.node);

  // Repos — url + one-line description per row (repo_notes, keyed by checkout basename
  // server-side); add/remove rows freely, order doesn't matter to the manifest.
  const reposWrap = el("div", "graph-field");
  reposWrap.append(el("label", "", "Repositories"));
  const rows = el("div", "project-repo-rows");
  const rowInputs = [];
  const addRow = (url, description) => {
    const row = el("div", "project-repo-row");
    const urlF = field({ value: url || "", placeholder: "git@github.com:owner/name.git", ariaLabel: "Repository URL" });
    const descF2 = field({ value: description || "", placeholder: "description (optional)", ariaLabel: "Repository description" });
    const entry = { urlInp: urlF.input, descInp: descF2.input };
    const rm = button({ label: "×", variant: "danger", title: "Remove this repository",
      onClick: () => { row.remove(); const i = rowInputs.indexOf(entry); if (i >= 0) rowInputs.splice(i, 1); } });
    row.append(urlF, descF2, rm);
    rows.append(row);
    rowInputs.push(entry);
  };
  for (const r of vals.repos || []) addRow(r.url, r.description);
  reposWrap.append(rows, button({ label: "+ Add repo", variant: "ghost", onClick: () => addRow("", "") }));
  form.append(reposWrap);

  // Folders — one row per machine the manifest holds a folder for (`local_path`: machine → folder);
  // add, change and remove freely. The machine select offers the registry's machines plus any the
  // manifest already names. Apply files the whole map as one Inbox candidate; a relative folder
  // resolves under that machine's projects_root, an absolute one is taken as it stands.
  const foldersWrap = el("div", "graph-field");
  foldersWrap.append(el("label", "", "Folders"));
  const folderRows = el("div", "project-repo-rows");
  const folderInputs = [];
  const machineNames = [...new Set([...(S.STATE.machines || []), ...Object.keys(g.local_path || {})])];
  const addFolder = (machine, folder) => {
    const row = el("div", "project-folder-row");
    const used = new Set(folderInputs.map((f) => f.machineInp.value));
    const first = machine || machineNames.find((m) => !used.has(m)) || machineNames[0] || "";
    const machineF = field({ kind: "select", value: first, options: machineNames, ariaLabel: "Machine" });
    const folderF = field({ value: folder || "", placeholder: "folder, e.g. acme-web or D:/Projects/acme-web", ariaLabel: "Folder" });
    folderF.input.classList.add("mono");
    const entry = { machineInp: machineF.input, folderInp: folderF.input };
    const rm = button({ label: "×", variant: "danger", title: "Remove this folder",
      onClick: () => { row.remove(); const i = folderInputs.indexOf(entry); if (i >= 0) folderInputs.splice(i, 1); } });
    row.append(machineF, folderF, rm);
    folderRows.append(row);
    folderInputs.push(entry);
  };
  for (const [machine, folder] of Object.entries(g.local_path || {})) addFolder(machine, folder);
  foldersWrap.append(folderRows, button({ label: "+ Add folder", variant: "ghost", onClick: () => addFolder("", "") }));
  form.append(foldersWrap, g.ships ? shippedNote(g) : deletePart(g, () => ref));

  const ref = openModal({
    title: "Edit properties", hasForm: true, className: "project-edit-modal", body: [form],
    actions: [{ label: "Apply", variant: "primary", onClick: async (close, applyBtn) => {
      const name = nameF.input.value.trim();
      if (!name) { toast("Name is required."); return; }
      const repos = rowInputs
        .map((r) => ({ url: r.urlInp.value.trim(), description: r.descInp.value.trim() }))
        .filter((r) => r.url);
      const seen = new Set();
      for (const r of repos) {
        if (seen.has(r.url)) { toast(`Duplicate repo URL: ${r.url}`); return; }
        seen.add(r.url);
      }
      const repoNotes = {};
      for (const r of repos) if (r.description) repoNotes[repoBasename(r.url)] = r.description;
      const localPath = {};
      for (const f of folderInputs) {
        const machine = f.machineInp.value.trim();
        const folder = f.folderInp.value.trim();
        if (!machine) { toast("Pick a machine for each folder."); return; }
        if (!folder) { toast(`Folder is required for ${machine}.`); return; }
        if (machine in localPath) { toast(`Duplicate machine: ${machine}`); return; }
        localPath[machine] = folder;
      }
      const fields = {
        name, description: descF.input.value.trim(),
        document_store: storeF.input.value,
        hidden: hiddenBox.checked,
        skills: Object.keys(skillBoxes).filter((n) => skillBoxes[n] && skillBoxes[n].checked),
        repo: repos.map((r) => r.url), repo_notes: repoNotes,
        local_path: localPath,
      };
      const texts = identity.value();
      if (texts) fields.identity = texts;
      applyBtn.disabled = true;
      applyBtn.textContent = "Applying…";
      const out = await post("/api/project/edit", { slug: g.slug, fields });
      if (!out || !out.ok) {
        applyBtn.disabled = false;
        applyBtn.textContent = "Apply";
        if (!out) toast("Mitos did not answer. Look in the Inbox before you press Apply again.", 8000);
        else if (out.field === "identity") identity.refuse(out.error);
        else toast(`Error: ${out.error}`, 6000);
        return;
      }
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      close("applied");
      await refresh();
    } }],
  });
}

// ── The last part of Edit properties: Permanently Delete Project, or why there is none.
// Everything here uses the saved name and id, never what is typed in the Name field above.
function shippedNote(g) {
  const part = el("div", "project-delete");
  part.append(el("p", "project-delete__text", g.is_local
    ? `${g.name} is part of the program. You can hide it instead.`
    : "This project comes with Mitos. It leaves this list once you create your own project."));
  return part;
}

function deletePart(g, dialog) {
  const part = el("section", "project-delete");
  const head = el("h4", "project-delete__title", "Permanently Delete Project");
  head.id = "project-delete-title";
  part.setAttribute("aria-labelledby", head.id);
  const confirmF = field({ label: `Type ${g.name} to confirm` });
  confirmF.classList.add("project-delete__confirm");
  const input = confirmF.input;
  input.autocomplete = "off"; input.spellcheck = false;
  const mismatch = el("span", "project-delete__mismatch");
  mismatch.id = "project-delete-mismatch";
  mismatch.setAttribute("role", "status");
  input.setAttribute("aria-describedby", mismatch.id);
  const matches = () => input.value === g.name;
  const error = el("div", "ops-callout ops-callout--error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  const del = button({ label: "Delete", variant: "danger", disabled: true });
  let unclear = false;                                  // no answer came: a second press could mislead
  input.addEventListener("input", () => {
    mismatch.textContent = input.value && !matches() ? `This does not match ${g.name}.` : "";
    del.disabled = unclear || !matches();
  });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); });
  const say = (text) => {
    error.textContent = text;
    error.hidden = false;
    if (!part.isConnected) toast(text, 10000);          // the dialog was closed while Delete ran
    else error.scrollIntoView({ block: "nearest" });
  };
  del.addEventListener("click", async () => {
    if (!matches()) return;
    const apply = [...dialog().panel.querySelectorAll("button")].find((b) => b.textContent === "Apply");
    error.hidden = true;
    input.disabled = del.disabled = apply.disabled = true;
    del.textContent = `Deleting ${g.name}…`;
    const out = await post("/api/project/delete", { slug: g.slug, name: input.value });
    if (out && out.ok) { await projectDeleted(g, out, dialog()); return; }
    del.textContent = "Delete";
    input.disabled = apply.disabled = false;
    unclear = !out;
    del.disabled = unclear;
    say(out ? `Nothing was deleted. ${out.error}`
      : `Mitos did not answer, so it is not clear whether ${g.name} was deleted. Reload this page to find out.`);
    if (!unclear) del.focus();
  });
  const row = el("div", "project-delete__actions");
  row.append(error, del);
  part.append(head, el("p", "project-delete__id", `${g.name} (${g.slug})`),
    el("p", "project-delete__text", "Delete removes this project from Mitos right away: its settings, Work items, goals, "
      + "document list, context file, Inbox proposals and unsent changes. It does not touch your project folder, repos, "
      + "documents or skills, or the files Mitos put in the folder. You can't undo this in Mitos."),
    confirmF, mismatch, row);
  return part;
}

// The project is gone on the server. Its unsent changes go first and the open project is changed before
// anything is drawn, so no row of the deleted one stays on screen.
async function projectDeleted(g, out, dialog) {
  draftClear(g.slug);
  S.STATE = out.state;
  dialog.close("deleted");
  const next = (out.state.graphs || [])[0];
  if (next) selectProject(next.slug);
  await refresh(out.state);
  const pages = ["AGENTS.md", "CLAUDE.md"].filter((f) => out.files.includes(f));
  const kept = out.files.length
    ? `The files Mitos put in ${out.folder}${pages.length ? `, such as ${pages.join(" and ")},` : ""} are still there too.`
    : "Any files Mitos put in the project's folder on your PCs are still there too.";
  openModal({
    title: "Project deleted", cancelLabel: "Close",
    body: [el("p", "project-deleted", `${g.name} is deleted from Mitos. Your documents are still there. ${kept} `
      + "Mitos now ignores them: it won't list them or remove them.")],
    onClose: () => {
      const target = document.querySelector(".graph-proj-row.active")
        || [...document.querySelectorAll("#view-graph button")].find((b) => /^\+ New/.test(b.textContent));
      if (target) target.focus();
    },
  });
}

// ── New project: a modal over the current view (slug, display name, document store); Create
// project posts /api/project/new, which scaffolds the manifest in the overlay. Esc and Cancel
// close it with nothing created and the open project still showing.
function openNewProjectModal() {
  const draft = S.newProjectDraft;
  const body = [];

  const slugF = field({ label: "Slug (identifier) *", value: draft.slug || "", placeholder: "e.g. acme-web",
    hint: "Unique identifier used in filesystem paths and CLI arguments.", onInput: (v) => { draft.slug = v; } });
  slugF.input.classList.add("mono");
  const nameF = field({ label: "Display name", value: draft.name || "", placeholder: "e.g. Acme Web (defaults to slug)",
    hint: "Human-readable label shown in navigation and reports.", onInput: (v) => { draft.name = v; } });
  const stores = (S.STATE && S.STATE.known_stores) ? S.STATE.known_stores : [];
  const storeF = field({ kind: "select", label: "Document store", value: draft.document_store || "none",
    hint: "The MCP server backing graph init (mitos connect), or 'none' if unmapped.",
    options: [{ value: "none", label: "none (unmapped / local-file fallback)" }, ...stores.map((s) => ({ value: s, label: s }))],
    onChange: (v) => { draft.document_store = v; } });
  body.push(slugF, nameF, storeF);

  // Create context — ticked as the dialog opens: writes the project's context file from the
  // starter and binds it under `builder`. A one-time choice; the file is edited by hand after.
  const ctxBox = el("input"); ctxBox.type = "checkbox"; ctxBox.checked = true;
  const ctxLbl = el("label", "target-check");
  ctxLbl.append(ctxBox, document.createTextNode(" Create context"));
  const ctxRow = withHelp(ctxLbl, "Create context", "");
  const syncCtxHint = () => {
    ctxRow.text.textContent = `Writes registry/local/context/projects/${slugF.input.value.trim() || "<slug>"}.md `
      + "from the starter and binds it as the project's builder context.";
  };
  slugF.input.addEventListener("input", syncCtxHint);
  syncCtxHint();
  body.push(ctxRow);

  const ref = openModal({
    title: "New project", hasForm: true,
    help: "Scaffold a new project manifest in your private overlay (registry/local/projects/<slug>.yaml) "
      + "via the CLI (Stage 1 of the graph pipeline).",
    className: "new-project-modal", body,
    onClose: () => { resetNewProjectDraft(); },
    actions: [{ label: "Create project", variant: "primary", onClick: async (close, btn) => {
      const rawSlug = slugF.input.value.trim();
      if (!rawSlug) { toast("Project slug is required."); slugF.input.focus(); return; }
      if (!/^[A-Za-z0-9_-]+$/.test(rawSlug)) {
        toast("Invalid slug — use letters, digits, '-' or '_'.");
        slugF.input.focus();
        return;
      }
      btn.disabled = true;
      btn.textContent = "Creating…";
      const data = await post("/api/project/new", {
        slug: rawSlug, name: nameF.input.value.trim(), document_store: storeF.input.value,
        create_context: ctxBox.checked,
      });
      if (!data || !data.ok) {
        toast(data ? (data.error || "Failed to create project.") : "Request failed: server unreachable.");
        btn.disabled = false;
        btn.textContent = "Create project";
        return;
      }
      draftClear(data.slug);          // an earlier project of this name leaves nothing behind
      if (data.state) S.STATE = data.state;
      close("created");
      toast(`Created project "${data.slug}" in overlay.`);
      selectProject(data.slug);
    } }],
  });
  // Enter in slug moves to name; Enter in name creates
  slugF.input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); nameF.input.focus(); } });
  nameF.input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); const b = [...ref.panel.querySelectorAll("button")].find((x) => x.textContent === "Create project"); if (b) b.click(); }
  });
  slugF.input.focus();
  return ref;
}

export { buildProjectPanel, openNewProjectModal, openProjectEdit, openProjectEditModal, resetNewProjectDraft };
