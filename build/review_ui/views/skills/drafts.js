// New skills and agents start as draft entries on the workbench, not in a dialog. A draft is kept in
// localStorage (`oc.skillDrafts`), so what was typed is still there after selecting another entry and
// coming back. A draft's bound projects, machine reach and "used by agents" cannot be filed with it (a
// project, a machine profile or an agent can name only a skill the registry already has), so they are kept
// as follow-ups (`oc.followups`) that attach to the accepted entry, each filed with one click.
import { toast } from "../../components/toast.js";
import { post, refresh } from "../../core/api.js";
import { S, LS, skillsToLookUp, store } from "../../core/state.js";
import { draftMissing } from "../../lib/draft-missing.js";

let counter = 0;
const newId = () => `draft-${Date.now().toString(36)}-${(counter++).toString(36)}`;

export function saveDrafts() { store.set(LS.skillDrafts, S.skillDrafts); }
export function saveFollowups() { store.set(LS.followups, S.followups); }

export function findDraft(id) { return (S.skillDrafts || []).find((d) => d.id === id) || null; }

// + New skill / + New agent: add a draft marked New to the list and select it.
export function startDraft(kind) {
  const d = {
    id: newId(), kind, name: "", description: "", category: "", version: "", author: "", license: "", platforms: [],
    targets: [], body: "", resources: {}, goal: "", skills: [],
    projects: [], excludeMachines: [], agents: [],        // follow-ups, not sent with the draft
    proposed: false, candidate: "",
  };
  S.skillDrafts.push(d);
  saveDrafts();
  return d;
}

// What the draft still lacks, against the registry as it is now.
export function missingFor(draft) {
  const skills = skillsToLookUp().map((s) => ({ name: s.name, targets: s.targets || [] }));
  return draftMissing(draft, {
    skillNames: skills.map((s) => s.name),
    agentNames: ((S.agentsData && S.agentsData.agents) || []).map((a) => a.name),
    skills,
  });
}

// Discard removes the draft with nothing proposed; the caller selects the entry shown before it.
export function discardDraft(id) {
  S.skillDrafts = S.skillDrafts.filter((d) => d.id !== id);
  saveDrafts();
}

// Save to inbox on a draft: /api/skills/new or /api/agents/new ALONE; the draft is then Proposed (read-only).
export async function proposeDraft(draft, reason) {
  if (missingFor(draft).length) return false;
  const name = draft.name.trim();
  let path, payload;
  if (draft.kind === "agent") {
    path = "/api/agents/new";
    payload = { name, frontmatter: { description: draft.description.trim(), targets: draft.targets, goal: draft.goal.trim(), skills: draft.skills },
      body: draft.body, reason: reason || "" };
  } else {
    path = "/api/skills/new";
    const fm = { description: draft.description.trim(), category: draft.category.trim(), targets: draft.targets };
    for (const k of ["version", "author", "license"]) if (String(draft[k] || "").trim()) fm[k] = draft[k].trim();
    if ((draft.platforms || []).length) fm.platforms = draft.platforms;
    payload = { name, frontmatter: fm, body: draft.body, reason: reason || "",
      resources: Object.keys(draft.resources || {}).length ? draft.resources : undefined };
  }
  const out = await post(path, payload);
  if (out && out.ok) {
    draft.proposed = true; draft.candidate = out.id;
    saveDrafts();
    toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
    await refresh();
    return true;
  }
  toast(`Error: ${out ? out.error : "server unreachable"}`, 5000);
  return false;
}

// After a refresh: a Proposed draft whose entry now exists in the registry goes away and its follow-ups
// attach to the entry; one whose candidate is gone without an entry (rejected) becomes editable again.
// Returns true when something changed (the workbench redraws).
export function reconcileDrafts() {
  if (!S.STATE || !S.skillDrafts.length) return false;
  let changed = false;
  const skills = new Set((S.STATE.prompts.skills || []).map((s) => s.name));
  const agents = new Set(((S.agentsData && S.agentsData.agents) || []).map((a) => a.name));
  const candidates = S.STATE.candidates || [];
  for (const d of [...S.skillDrafts]) {
    if (!d.proposed) continue;
    const exists = d.kind === "agent" ? agents.has(d.name.trim()) : skills.has(d.name.trim());
    const pending = candidates.some((c) => c.id === d.candidate);
    if (exists) {
      const key = `${d.kind}:${d.name.trim()}`;
      const items = [];
      for (const p of d.projects || []) items.push({ type: "bind-project", project: p });
      for (const m of d.excludeMachines || []) items.push({ type: "exclude-machine", machine: m });
      for (const a of d.agents || []) items.push({ type: "agent-uses", agent: a });
      if (items.length) { S.followups[key] = [...(S.followups[key] || []), ...items]; saveFollowups(); }
      S.skillDrafts = S.skillDrafts.filter((x) => x.id !== d.id);
      if (S.wbSel && S.wbSel.draft === d.id) S.wbSel = { kind: d.kind, name: d.name.trim() };
      changed = true;
    } else if (!pending && S.agentsData !== null) {
      d.proposed = false; d.candidate = "";     // rejected: nothing in the Inbox and nothing in the registry
      changed = true;
    }
  }
  if (changed) saveDrafts();
  return changed;
}

export function followupsFor(kind, name) { return (S.followups[`${kind}:${name}`] || []).slice(); }

export function followupLabel(f) {
  if (f.type === "bind-project") return `bind to project ${f.project}`;
  if (f.type === "exclude-machine") return `exclude on machine ${f.machine}`;
  return `used by agent ${f.agent}`;
}

function removeFollowup(kind, name, f) {
  const key = `${kind}:${name}`;
  S.followups[key] = (S.followups[key] || []).filter((x) => JSON.stringify(x) !== JSON.stringify(f));
  if (!S.followups[key].length) delete S.followups[key];
  saveFollowups();
}

export function dismissFollowup(kind, name, f) { removeFollowup(kind, name, f); }

// The curation block that excludes a skill on one machine: for each target the machine shares with the skill,
// drop it from `include` (or add it to `exclude` when there is no include list).
export function excludeBlock(machine, targets, skill) {
  const block = { ...(machine.curation || {}) };
  for (const t of targets) {
    const cur = block[t] || {};
    const next = {};
    if (cur.include) next.include = cur.include.filter((n) => n !== skill);
    else next.exclude = [...new Set([...(cur.exclude || []), skill])];
    block[t] = next;
  }
  return block;
}

// Propose one follow-up through its own endpoint, then remove it.
export async function proposeFollowup(kind, name, f) {
  let out;
  if (f.type === "bind-project") {
    const g = (S.STATE.graphs || []).find((x) => x.slug === f.project);
    if (!g) { toast(`Project ${f.project} not found.`); return false; }
    const notes = g.repo_notes || {};
    const fields = { name: g.name, description: g.description || "", stage: g.stage || "", document_store: g.document_store || "none",
      hidden: !!g.hidden, skills: [...new Set([...(g.skills || []), name])], repo: g.repo || [], repo_notes: notes };
    out = await post("/api/project/edit", { slug: g.slug, fields });
  } else if (f.type === "exclude-machine") {
    const d = S.permissionsData;
    const m = d && d.machines.find((x) => x.name === f.machine);
    if (!m) { toast("Permissions are still loading — try again in a moment."); return false; }
    const targets = d.skill_reach.filter((r) => r.skill === name && r.machine === f.machine && r.curatable).map((r) => r.target);
    out = await post("/api/machines/curation", { machine: f.machine, skills: excludeBlock(m, targets, name), reason: `exclude ${name}` });
  } else {
    const a = ((S.agentsData && S.agentsData.agents) || []).find((x) => x.name === f.agent);
    if (!a) { toast(`Agent ${f.agent} not found.`); return false; }
    out = await post("/api/propose", { kind: "agent", ident: a.name, body: a.body || "", reason: `use ${name}`,
      fields: { description: a.description || "", targets: a.targets || [], goal: a.goal || "", skills: [...new Set([...(a.skills || []), name])] } });
  }
  if (out && out.ok) {
    removeFollowup(kind, name, f);
    toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
    S.agentsData = null;
    await refresh();
    return true;
  }
  toast(`Error: ${out ? out.error : "server unreachable"}`, 6000);
  return false;
}
