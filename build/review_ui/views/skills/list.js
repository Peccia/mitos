// The Skills workbench list column: filter with Save filter and the saved filters, the machine scope and
// target chips, + New skill / + New agent, Context Tree and Permissions, and the entries grouped under
// each skill category and one Agents heading. Selecting an entry opens no drawer.
import { button } from "../../components/button.js";
import { chip } from "../../components/chip.js";
import { listColumn } from "../../components/list-column.js";
import { toast } from "../../components/toast.js";
import { post } from "../../core/api.js";
import { el, makeRowFocusable, truncate } from "../../core/dom.js";
import { S } from "../../core/state.js";
import { addSavedFilter, groupEntries, removeSavedFilter } from "../../lib/workbench-plan.js";
import { draftStateBadges } from "../prompts/library.js";
import { isTargetVisible, renderSkills } from "./cards.js";
import { openPermissions } from "./permissions.js";

function savedFilters() {
  return ((S.STATE && S.STATE.console_prefs && S.STATE.console_prefs.skill_filters) || []).slice();
}

async function storeFilters(next) {
  const out = await post("/api/console/prefs", { skill_filters: next });
  if (out && out.ok) { if (S.STATE) S.STATE.console_prefs = out.console_prefs; return true; }
  toast(`Could not save the filter: ${(out && out.error) || "server unreachable"}`, 5000);
  return false;
}

// The skills that pass the scope and target filters (not the text filter, which the grouping applies).
export function visibleSkills() {
  const skills = (S.STATE.prompts.skills || []);
  return skills.filter((s) => {
    if (!S.skillShowAll && s.deploys_here === false) return false;
    if (S.skillFilterTargetMode === "show") {
      if (S.skillFilterTarget && !(s.targets || []).includes(S.skillFilterTarget)) return false;
    } else if (S.skillFilterTargetMode === "hide") {
      if (S.skillHiddenTargets.length && (s.targets || []).some((t) => S.skillHiddenTargets.includes(t))) return false;
    }
    return true;
  });
}

export function currentGroups() {
  const agents = (S.agentsData && S.agentsData.agents) || [];
  const groups = groupEntries(visibleSkills(), agents, S.skillFilterText);
  // New drafts lead the list whatever the filter says
  const drafts = (S.skillDrafts || []).map((d) => ({ kind: d.kind, name: d.name || (d.kind === "agent" ? "(new agent)" : "(new skill)"), draft: d, entry: d }));
  if (drafts.length) groups.unshift({ id: "drafts", label: "New", entries: drafts });
  return groups;
}

// The scope and target chips of the old toolbar, unchanged in meaning.
function filterChips(rerender) {
  const row = el("div", "skill-filter-chips");
  const anyWithheld = (S.STATE.prompts.skills || []).some((s) => s.deploys_here === false);
  if (anyWithheld) {
    for (const [label, all, title] of [
      ["My machines", false, "Only skills a machine in your registry would actually deploy"],
      ["All", true, "Every skill in the registry, including ones no machine of yours receives. The shipped example is left out once you have a skill of your own."],
    ]) {
      const active = S.skillShowAll === all;
      const c = chip({ label, variant: "action", active, title, onClick: () => { S.skillShowAll = all; rerender(); } });
      c.setAttribute("aria-pressed", String(active));
      row.append(c);
    }
  } else {
    S.skillShowAll = false;
  }
  const targetOpts = (S.skillShowAll ? (S.STATE.known_targets || []) : (S.STATE.machine_targets || [])).filter(isTargetVisible);
  if (S.skillFilterTarget && !targetOpts.includes(S.skillFilterTarget)) S.skillFilterTarget = "";
  S.skillHiddenTargets = S.skillHiddenTargets.filter((t) => targetOpts.includes(t));
  if (targetOpts.length > 1) {
    for (const [id, label, title] of [["show", "Show", "Show skills matching a specific target"], ["hide", "Hide", "Hide all skills associated with selected target(s)"]]) {
      const active = S.skillFilterTargetMode === id;
      const c = chip({ label, variant: "action", active, title, onClick: () => { S.skillFilterTargetMode = id; rerender(); } });
      c.setAttribute("aria-pressed", String(active));
      row.append(c);
    }
    if (S.skillFilterTargetMode === "show") {
      for (const t of ["any", ...targetOpts]) {
        const active = (t === "any" ? "" : t) === S.skillFilterTarget;
        row.append(chip({ label: t === "any" ? "Any target" : t, variant: "action", active,
          onClick: () => { S.skillFilterTarget = (S.skillFilterTarget === t || t === "any") ? "" : t; rerender(); } }));
      }
    } else {
      const noneActive = S.skillHiddenTargets.length === 0;
      row.append(chip({ label: "Hide none", variant: "action", active: noneActive, onClick: () => { S.skillHiddenTargets = []; rerender(); } }));
      for (const t of targetOpts) {
        const isHidden = S.skillHiddenTargets.includes(t);
        row.append(chip({ label: (isHidden ? "✕ " : "") + t, variant: "action", active: isHidden,
          title: isHidden ? `Click to unhide ${t}` : `Hide skills associated with ${t}`,
          onClick: () => {
            if (isHidden) S.skillHiddenTargets = S.skillHiddenTargets.filter((x) => x !== t); else S.skillHiddenTargets.push(t);
            rerender();
          } }));
      }
    }
  }
  return row;
}

// The saved filters: a click applies one, × deletes it (both kept in user.yaml `console.skill_filters`).
function savedChips(rerender) {
  const row = el("div", "wb-saved-filters");
  for (const text of savedFilters()) {
    row.append(chip({ label: text, variant: "input", title: `Apply the saved filter ${text}`,
      onClick: () => { S.skillFilterText = text; rerender(); },
      onRemove: async () => { if (await storeFilters(removeSavedFilter(savedFilters(), text))) rerender(); } }));
  }
  return row;
}

export function entryTitle(entry) {
  if (entry.kind === "agent") return `${entry.entry.description || ""}${entry.entry.goal ? `\nGoal: ${entry.entry.goal}` : ""}`.trim();
  const s = entry.entry;
  const scope = ((S.metaDrafts[`skill:${s.name}`] || {}).scope) || (s.frontmatter && s.frontmatter.scope) || "global";
  return `${truncate(s.description || "", 150)}\n${(s.targets || []).join(", ")} · scope: ${scope}`.trim();
}

// onPick(kind, name) selects an entry; rerender() redraws the whole workbench.
export function buildSkillList(onPick, rerender, startNew) {
  const groupsFor = () => currentGroups();
  const total = visibleSkills().length + ((S.agentsData && S.agentsData.agents) || []).length;

  const newSkill = button({ label: "+ New skill", variant: "primary", title: "Start a new skill as a draft on this screen", onClick: () => startNew("skill") });
  const newAgent = button({ label: "+ New agent", variant: "secondary", title: "Start a new agent as a draft on this screen", onClick: () => startNew("agent") });
  const col = listColumn({
    key: "skills", title: "Skills", count: total, actions: [],
    filter: { value: S.skillFilterText, placeholder: "Filter skills…",
      onInput: (v) => { S.skillFilterText = v; paintRows(); } },
    onToggle: () => rerender(),
  });
  col.id = "wb-list";
  if (!col.bodyEl) return col;                    // collapsed: only the expand control

  const tools = el("div", "wb-list-tools");
  const saveBtn = button({ label: "Save filter", variant: "ghost", title: "Keep this filter text so one click applies it again",
    onClick: async () => {
      const text = S.skillFilterText.trim();
      if (!text) { toast("Type something in the filter first."); return; }
      if (await storeFilters(addSavedFilter(savedFilters(), text))) rerender();
    } });
  const treeBtn = button({ label: "Context Tree", variant: "secondary", title: "View planned Context Tree", onClick: () => { S.contextTreeOpen = true; renderSkills(); } });
  const permBtn = button({ label: "Permissions", variant: "secondary", title: "What reaches each machine, and why", onClick: () => openPermissions() });
  const create = el("div", "wb-list-buttons");
  create.append(newSkill, newAgent);
  const row = el("div", "wb-list-buttons");
  row.append(saveBtn, treeBtn, permBtn);
  tools.append(create, row, savedChips(rerender), filterChips(rerender));
  col.insertBefore(tools, col.bodyEl);

  function paintRows() {
    const body = col.bodyEl;
    body.replaceChildren();
    const groups = groupsFor();
    if (!groups.length) {
      const skills = S.STATE.prompts.skills || [];
      const hiddenByScope = !S.skillShowAll && skills.some((s) => s.deploys_here === false);
      body.append(el("div", "empty-state",
        !skills.length ? "No skills yet — create one to get started."
        : hiddenByScope && !S.skillFilterText ? "No skills deploy to your machines yet — create one, or pick All to browse the ones that ship with Mitos."
        : "No skills match the current filter."));
      return;
    }
    for (const g of groups) {
      const head = el("div", "ui-list-column__group", g.label);
      if (g.id === "drafts") head.title = "Drafts of new skills and agents";
      if (g.id === "agents") head.title = "View and manage agents";
      body.append(head);
      for (const e of g.entries) {
        const r = el("div", "ui-list-column__row wb-row");
        makeRowFocusable(r);
        r.title = e.draft ? "A new entry that is not in the registry yet" : entryTitle(e);
        const isCurrent = e.draft ? (S.wbSel && S.wbSel.draft === e.draft.id) : (S.wbSel && S.wbSel.kind === e.kind && S.wbSel.name === e.name);
        if (isCurrent) r.setAttribute("aria-current", "true");
        r.append(el("span", "wb-row-name", e.name));
        if (e.draft) {
          r.append(el("span", "badge " + (e.draft.proposed ? "badge-done" : "draft"), e.draft.proposed ? "Proposed" : "New"));
        } else if (e.kind === "skill") {
          for (const b of draftStateBadges(`skill:${e.name}`, e.entry.body)) r.append(b);
          if (S.metaDrafts[`skill:${e.name}`] && !S.drafts[`skill:${e.name}`]) r.append(el("span", "badge draft", "edited"));
        } else if (S.agentEditDraft[e.name] && S.agentEditDraft[e.name].body !== (e.entry.body || "")) {
          r.append(el("span", "badge draft", "edited"));
        }
        r.onclick = () => (e.draft ? onPick("draft", e.draft.id) : onPick(e.kind, e.name));
        body.append(r);
      }
    }
    const allAgents = (S.agentsData && S.agentsData.agents) || [];
    if (!allAgents.length && !S.skillFilterText) {
      body.append(el("div", "muted wb-note", "No agents defined yet — create one to get started."));
    } else if (allAgents.length && S.skillFilterText && !groups.some((g) => g.id === "agents")) {
      body.append(el("div", "muted wb-note", "No agents match the current filter."));
    }
  }
  paintRows();
  col.repaintRows = paintRows;
  return col;
}
