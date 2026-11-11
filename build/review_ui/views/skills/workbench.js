// The Skills workbench: one screen holding the list of skills and agents, the editor of the selected
// entry (SKILL.md plus a tab for each supporting file) and its properties. Nothing is written to the
// registry from here: Save to inbox files Inbox candidates the owner accepts (invariant 3), through
// /api/propose, /api/machines/curation and (for the saved filters) /api/console/prefs only.
//
// Where the old Skills surfaces went (the same map is in docs/operator-console.md):
//   Card: description, target chips, scope ........ list row tooltip and the properties column
//   Drawer: version, author, license, platforms, supporting files count, Edit files, Scope with bound
//           projects, Save scope to inbox, Revert scope ... properties column, file tabs and the footer
//   File workspace: file list, Edited marks, + Add file, Upload, Delete, reason, Save to inbox, Revert,
//           Close ......................................... file tabs and the footer (Close = select another entry)
//   Agents grid and agent form: goal, skills, machines, Edit agent, targets, skills, compatibility warning,
//           Save agent, Revert, Cancel .................... the agent's entry, its properties and the footer
//   "Edit prompt →" in the Permissions skill panel ........ "Open in workbench"
import { button } from "../../components/button.js";
import { chip } from "../../components/chip.js";
import { field } from "../../components/field.js";
import { toast } from "../../components/toast.js";
import { post, refresh } from "../../core/api.js";
import { $, el } from "../../core/dom.js";
import { S, LS, store } from "../../core/state.js";
import { fileList, planSave } from "../../lib/workbench-plan.js";
import { showTab } from "../../shell/rail.js";
import { draftStateBadges } from "../prompts/library.js";
import { buildFileWorkspace } from "../prompts/resources.js";
import { buildSkillList, currentGroups } from "./list.js";
import { discardDraft, findDraft, missingFor, proposeDraft, reconcileDrafts, saveDrafts, startDraft } from "./drafts.js";
import { agentDraft, agentProperties, draftProperties, machineReach, machineTickChanged, skillProperties } from "./properties.js";
import { loadPermissions, permBlock, permDeploys, setPermDeploy } from "./permissions.js";

const SKILL_FIELD_KEYS = ["description", "version", "author", "license", "platforms", "targets", "category", "scope", "requires_server"];

export function findEntry(kind, name) {
  if (kind === "agent") return ((S.agentsData && S.agentsData.agents) || []).find((a) => a.name === name) || null;
  return ((S.STATE && S.STATE.prompts && S.STATE.prompts.skills) || []).find((s) => s.name === name) || null;
}

export function currentEntry() {
  if (!S.wbSel) return null;
  if (S.wbSel.draft) {
    const d = findDraft(S.wbSel.draft);
    return d ? { kind: d.kind, name: d.name, draft: d, obj: d } : null;
  }
  const obj = findEntry(S.wbSel.kind, S.wbSel.name);
  return obj ? { kind: S.wbSel.kind, name: S.wbSel.name, obj } : null;
}

// Select an entry from anywhere (Permissions, the Context Tree, a properties link) and show the workbench.
export function openInWorkbench(kind, name) {
  S.wbSel = { kind, name };
  S.permissionsOpen = false; S.contextTreeOpen = false;
  showTab("skills");
  renderWorkbench($("view-skills"));
}

function originalFields(s) {
  const fm = s.frontmatter || {};
  const out = {};
  for (const k of SKILL_FIELD_KEYS) out[k] = k === "scope" ? (fm.scope || "global") : (fm[k] === undefined ? (k === "platforms" || k === "targets" ? [] : "") : fm[k]);
  return out;
}

// Everything Save to inbox would send for the selected entry (and what Revert would drop).
export function planFor(entry, reason) {
  if (entry.kind === "agent") {
    const a = entry.obj, d = agentDraft(a);
    return planSave({ kind: "agent", ident: a.name, body: d.body, originalBody: a.body || "",
      originalFields: { description: a.description || "", targets: a.targets || [], goal: a.goal || "", skills: a.skills || [] },
      fields: { description: d.description, targets: d.targets, goal: d.goal, skills: d.skills }, reason, machines: [] });
  }
  const s = entry.obj, key = `skill:${s.name}`;
  const machines = [];
  for (const r of machineReach(s.name) || []) {
    machines.push({ name: r.machine.name, changed: machineTickChanged(s.name, r.machine.name),
      block: { ...(r.machine.curation || {}), ...(S.curationDrafts[r.machine.name] || {}) } });
  }
  return planSave({ kind: "skill", ident: s.name, body: S.drafts[key] != null ? S.drafts[key] : s.body, originalBody: s.body,
    originalFields: originalFields(s), fields: S.metaDrafts[key] || {}, originalResources: s.resources || {},
    resources: S.resourceDrafts[key], reason, machines });
}

function clearPart(entry, part) {
  if (part === "entry") {
    if (entry.kind === "agent") { delete S.agentEditDraft[entry.name]; S.agentsData = null; return; }
    const key = `skill:${entry.name}`;
    delete S.drafts[key]; delete S.draftBase[key]; delete S.metaDrafts[key]; delete S.resourceDrafts[key];
    store.set(LS.drafts, S.drafts); store.set(LS.draftBase, S.draftBase);
  } else if (part.startsWith("machine:")) {
    delete S.curationDrafts[part.slice("machine:".length)];
  }
}

// One request per part, in order; each part is cleared only after its own request succeeded.
export async function saveEntry(entry, reason) {
  const requests = planFor(entry, reason);
  if (!requests.length) return;
  for (const rq of requests) {
    const out = await post(rq.path, rq.payload);
    if (out && out.ok) {
      clearPart(entry, rq.part);
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
    } else {
      toast(`Error: ${out ? out.error : "server unreachable"}`, 6000);
      break;
    }
  }
  await refresh();
}

function revertEntry(entry) {
  if (entry.kind === "agent") { delete S.agentEditDraft[entry.name]; return; }
  const key = `skill:${entry.name}`;
  delete S.drafts[key]; delete S.draftBase[key]; delete S.metaDrafts[key]; delete S.resourceDrafts[key];
  store.set(LS.drafts, S.drafts); store.set(LS.draftBase, S.draftBase);
  for (const r of machineReach(entry.name) || []) {
    for (const row of r.rows) {
      if (row.curatable) setPermDeploy(r.machine, row.target, entry.name, permDeploys((r.machine.curation || {})[row.target] || {}, entry.name));
    }
  }
}

// ── a New draft's editor: SKILL.md (or the agent's file) and its supporting files as tabs, all kept in the
// draft; Save to inbox is unavailable while anything is missing, and Discard removes the draft.
function buildDraftEditor(entry, hooks) {
  const d = entry.draft;
  const wrap = el("section", "wb-main");
  const head = el("div", "wb-head");
  head.append(el("h2", "wb-title", d.name || (d.kind === "agent" ? "New agent" : "New skill")),
    chip({ label: d.proposed ? "Proposed" : "New", variant: "status", tone: d.proposed ? "ok" : "pending" }));
  wrap.append(head);
  const tabFile = d.kind === "agent" ? `${d.name || "agent"}.md` : "SKILL.md";
  const workspace = buildFileWorkspace({
    layout: "tabs",
    files: () => d.kind === "agent" ? [tabFile] : fileList(d.resources),
    selected: (S.wbTab[d.id] && (S.wbTab[d.id] === "SKILL.md" || (d.resources || {})[S.wbTab[d.id]] !== undefined)) ? S.wbTab[d.id] : "SKILL.md",
    onSelect: (path) => { S.wbTab[d.id] = path; },
    getText: (path) => (path === "SKILL.md" || d.kind === "agent") ? d.body : ((d.resources || {})[path] ?? ""),
    setText: (path, value) => {
      if (path === "SKILL.md" || d.kind === "agent") d.body = value; else d.resources = { ...d.resources, [path]: value };
      saveDrafts();
    },
    isModified: () => false,
    statusText: (path, value) => `${value.length.toLocaleString()} chars · new ${d.kind} · ${d.name || "unnamed"}/${path}`,
    onChange: () => hooks.onChange(),
    canAddRemove: d.kind === "skill" && !d.proposed, fixed: "SKILL.md",
    addFile: (path, text) => { d.resources = { ...d.resources, [path]: text }; saveDrafts(); },
    removeFile: (path) => { const next = { ...d.resources }; delete next[path]; d.resources = next; saveDrafts(); },
  });
  workspace.root.classList.add("wb-editor");
  if (d.proposed) workspace.root.querySelectorAll("textarea").forEach((x) => { x.readOnly = true; });
  wrap.append(workspace.root);

  const foot = el("div", "wb-foot");
  const reasonF = field({ value: S.wbReason, placeholder: "Reason (optional — logged on accept)", ariaLabel: "Reason", onInput: (v) => { S.wbReason = v; } });
  reasonF.classList.add("detail-reason");
  const save = button({ label: "Save to inbox", variant: "primary", title: "Propose this new entry as an Inbox candidate (its follow-ups are filed after it is accepted)" });
  const discard = button({ label: "Discard", variant: "danger", title: "Remove this draft; nothing is proposed" });
  save.onclick = async () => {
    save.disabled = true;
    const ok = await proposeDraft(d, S.wbReason);
    if (ok) S.wbReason = "";
    hooks.rerender();
  };
  discard.onclick = () => {
    if (!confirm("Discard this draft? Nothing has been proposed, and what you typed is lost.")) return;
    discardDraft(d.id);
    const prev = S.wbPrev && findEntry(S.wbPrev.kind, S.wbPrev.name) ? S.wbPrev : null;
    S.wbSel = prev;
    S.wbReason = "";
    hooks.rerender();
  };
  foot.append(reasonF, save, discard);
  wrap.append(foot);
  wrap.refreshFoot = () => { save.disabled = d.proposed || missingFor(d).length > 0; };
  wrap.refreshFoot();
  return wrap;
}

// ── the editor column ─────────────────────────────────────────────────────────────
function buildEditor(entry, hooks) {
  if (entry.draft) return buildDraftEditor(entry, hooks);
  const wrap = el("section", "wb-main");
  const head = el("div", "wb-head");
  head.append(el("h2", "wb-title", entry.name), chip({ label: entry.kind === "agent" ? "agent" : (entry.obj.category || "general"), variant: "status" }));
  if (entry.kind === "skill") for (const b of draftStateBadges(`skill:${entry.name}`, entry.obj.body)) head.append(b);
  wrap.append(head);

  let workspace;
  if (entry.kind === "skill") {
    const s = entry.obj, key = `skill:${s.name}`;
    const original = s.resources || {};
    const res = () => S.resourceDrafts[key] !== undefined ? S.resourceDrafts[key] : original;
    const setRes = (next) => {
      const same = Object.keys(next).length === Object.keys(original).length && Object.keys(next).every((k) => original[k] === next[k]);
      if (same) delete S.resourceDrafts[key]; else S.resourceDrafts[key] = next;
    };
    const bodyNow = () => S.drafts[key] != null ? S.drafts[key] : s.body;
    const tabFor = S.wbTab[key] || "SKILL.md";
    workspace = buildFileWorkspace({
      layout: "tabs",
      files: () => fileList(res()),
      selected: tabFor,
      onSelect: (path) => { S.wbTab[key] = path; },
      getText: (path) => path === "SKILL.md" ? bodyNow() : (res()[path] ?? ""),
      setText: (path, value) => {
        if (path === "SKILL.md") {
          // same bookkeeping as the Prompt Library editor, so the E/M badges agree
          if (value === s.body) { delete S.drafts[key]; delete S.draftBase[key]; }
          else { if (S.drafts[key] == null) S.draftBase[key] = s.body; S.drafts[key] = value; }
          store.set(LS.drafts, S.drafts); store.set(LS.draftBase, S.draftBase);
        } else {
          setRes({ ...res(), [path]: value });
        }
      },
      isModified: (path) => path === "SKILL.md" ? S.drafts[key] != null : S.resourceDrafts[key] !== undefined && original[path] !== res()[path],
      statusText: (path, value) => `${value.length.toLocaleString()} chars · ${s.name}/${path}`,
      onChange: () => hooks.onChange(),
      canAddRemove: true, fixed: "SKILL.md",
      addFile: (path, text) => setRes({ ...res(), [path]: text }),
      removeFile: (path) => { const next = { ...res() }; delete next[path]; setRes(next); },
    });
  } else {
    const a = entry.obj, d = agentDraft(a);
    const agentFile = String(a.source || "").split(/[\/]/).pop() || `${a.name}.md`;
    workspace = buildFileWorkspace({
      layout: "tabs", files: () => [agentFile], selected: agentFile,
      getText: () => d.body, setText: (_p, v) => { d.body = v; },
      isModified: () => d.body !== (a.body || ""),
      statusText: (_p, v) => `${v.length.toLocaleString()} chars · agent · ${a.name}`,
      onChange: () => hooks.onChange(), canAddRemove: false,
    });
  }
  workspace.root.classList.add("wb-editor");
  wrap.append(workspace.root);

  // footer: reason, Save to inbox, Revert
  const foot = el("div", "wb-foot");
  const reasonF = field({ value: S.wbReason, placeholder: "Reason (optional — logged on accept)", ariaLabel: "Reason", onInput: (v) => { S.wbReason = v; } });
  reasonF.classList.add("detail-reason");
  const save = button({ label: "Save to inbox", variant: "primary", title: "Propose the entry's body, properties and supporting files as an Inbox candidate" });
  const revert = button({ label: "Revert", variant: "danger", title: "Discard local edits (body, properties, supporting files, machine ticks) and restore the registry copy" });
  save.onclick = async () => { save.disabled = true; await saveEntry(entry, S.wbReason); S.wbReason = ""; };
  revert.onclick = () => { revertEntry(entry); S.wbReason = ""; hooks.rerender(); };
  foot.append(reasonF, save, revert);
  wrap.append(foot);
  const refreshFoot = () => { const dirty = planFor(entry, "").length > 0; save.disabled = !dirty; revert.disabled = !dirty; };
  refreshFoot();
  wrap.refreshFoot = refreshFoot;
  return wrap;
}

// ── the screen ────────────────────────────────────────────────────────────────────
export function renderWorkbench(box) {
  box.classList.add("workbench");
  // the permissions index (machine reach) loads on entering the view and on refresh
  if (!S.permissionsData && !S.wbPermLoading) {
    S.wbPermLoading = true;
    loadPermissions().then(() => { S.wbPermLoading = false; if (!S.permissionsOpen && !S.newSkillOpen && !S.newAgentOpen && !S.contextTreeOpen) renderWorkbench($("view-skills")); });
  }
  reconcileDrafts();
  const groups = currentGroups();
  if (!currentEntry()) {
    const first = groups.length ? groups[0].entries[0] : null;
    S.wbSel = first ? (first.draft ? { draft: first.draft.id } : { kind: first.kind, name: first.name }) : null;
  }
  const entry = currentEntry();
  const rerender = () => renderWorkbench($("view-skills"));
  const pick = (kind, name) => {
    S.wbSel = kind === "draft" ? { draft: name } : { kind, name };
    S.wbReason = ""; rerender();
  };
  const startNew = (kind) => {
    S.wbPrev = S.wbSel && !S.wbSel.draft ? S.wbSel : S.wbPrev;
    const d = startDraft(kind);
    S.wbSel = { draft: d.id };
    S.wbReason = "";
    rerender();
  };

  const list = buildSkillList(pick, rerender, startNew);
  const main = el("div", "wb-center");
  const props = el("aside", "wb-props");
  props.setAttribute("aria-label", "Properties");
  props.append(el("h3", "wb-props-title", "Properties"));
  if (!entry) {
    main.append(el("div", "empty-state", "Select a skill or an agent, or add one with + New skill."));
    box.replaceChildren(list, main, props);
    return;
  }
  let propsBody = null;
  const hooks = { rerender, open: pick, refresh: () => paintProps(),
    onChange: () => { if (editor.refreshFoot) editor.refreshFoot(); if (propsBody && propsBody.update) propsBody.update(); } };
  const editor = buildEditor(entry, hooks);
  main.append(editor);
  const paintProps = () => {
    const keep = props.querySelector(".wb-props-title");
    props.replaceChildren(keep || el("h3", "wb-props-title", "Properties"));
    propsBody = entry.draft ? draftProperties(entry.draft, hooks)
      : entry.kind === "agent" ? agentProperties(entry.obj, hooks) : skillProperties(entry.obj, hooks);
    props.append(propsBody);
    if (editor.refreshFoot) editor.refreshFoot();
  };
  paintProps();
  box.replaceChildren(list, main, props);
}

export { SKILL_FIELD_KEYS };
