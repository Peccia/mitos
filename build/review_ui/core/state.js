// Console state. Every former top-level `let` of the single-script console lives on `S`,
// so modules can read and assign it (an imported binding cannot be reassigned).
// `LS` names the localStorage keys; `store` is the private-mode-safe wrapper.

// ── client-persisted state (localStorage; private-mode safe) ──────────────────
const LS = {
  favorites: "oc.favorites", favGroups: "oc.favGroups", favGroupsCollapsed: "oc.favGroupsCollapsed", drafts: "oc.drafts",
  draftBase: "oc.draftBase", collapsed: "oc.collapsed", compose: "oc.compose",
  graphDrafts: "oc.graphDrafts", skillDrafts: "oc.skillDrafts", followups: "oc.followups",
  opsMachine: "oc.opsMachine", driftFiled: "oc.driftFiled",
};
const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem(key); return v == null ? fallback : JSON.parse(v); }
    catch (e) { return fallback; }
  },
  set(key, val) { try { localStorage.setItem(key, JSON.stringify(val)); } catch (e) { /* ignore */ } },
};

export const S = {
  STATE: null,
  favorites: store.get(LS.favorites, []),   // the ungrouped favourites' prompt keys, in dragged order
  favGroups: store.get(LS.favGroups, []),            // [{name, items: [key]}] — the named favourite groups
  favGroupsCollapsed: store.get(LS.favGroupsCollapsed, {}),   // group name -> true when collapsed (this browser)
  drafts: store.get(LS.drafts, {}),         // key -> in-progress edited body
  // key -> the registry body the draft was FIRST made against (recorded once, at the
  // no-draft → draft transition). A draft has no server-tracked base (console edits set
  // base_hash: "" — see review.py), so this is the only way the client can tell "the
  // registry moved under this unsaved draft" from "the user is still just editing" —
  // compared directly against p.body since p.body is refetched live on every reload.
  draftBase: store.get(LS.draftBase, {}),
  // key -> the Inbox candidate id a drifted draft was filed under (see fileDriftedDrafts).
  // Kept so Copy can say where the draft went after the draft itself is gone.
  driftFiled: store.get(LS.driftFiled, {}),
  filingDrift: false,     // in-flight guard: overlapping refreshes must not file a draft twice
  // metaDrafts[key] -> { description?, version?, category?, targets? } — in-progress
  // structured frontmatter edits from the metadata panel. Deliberately NOT persisted to
  // localStorage (unlike body drafts): a stale metadata draft surviving a refresh could
  // silently reapply an outdated targets list on the next Save — the failure mode the
  // raw-YAML editing approach was rejected over. Cleared on Revert or on tab reload.
  metaDrafts: {},
  // resourceDrafts[key] -> the FULL desired {relpath: text} set for a skill's supporting
  // files (examples/*, scripts/*), or undefined when untouched. Same non-persistence
  // rationale as metaDrafts: a stale resource draft surviving a refresh could silently
  // delete files the operator meant to keep (the absent-vs-empty distinction the server
  // enforces — see review.py's R4 design note). Cleared on Revert or on tab reload.
  resourceDrafts: {},
  collapsed: store.get(LS.collapsed, {}),   // list group id -> true when collapsed
  compose: store.get(LS.compose, { items: [], text: null }), // items: keys; text: edited merge
  selectedKey: null,                        // the prompt shown in the detail pane
  filterChip: "all",                        // active list filter chip
  promptShowAll: false,                     // see skillShowAll — same default, same escape hatch
  PROMPTS: [],                              // flat prompt list (rebuilt each render)
  PMAP: new Map(),                          // key -> prompt
  graphSlug: null,                          // selected project in the Projects view
  graphProjFilter: "",                       // sidebar project-search text
  stagedData: null,   // { ok, slug, documents, staged_at } from /api/graph/staged
  // Selection is per-pool — a checked doc in "Staged" must not vanish (or bleed into the
  // count/add-list of) "Unassigned" when the operator toggles between them mid-review.
  stagedSel: { project: new Set(), unassigned: new Set() },
  stagedFilter: "",     // client-side search text for the staged list
  registryFilter: "",   // client-side search text for the registry list
  registrySel: new Set(), // selected unassigned doc IDs for bulk move
  discoveryOpen: null,  // null = auto; boolean = explicit session toggle
  hiddenDrawerOpen: false, // whether the "Hidden (N)" work-items drawer is open in Registry pane
  stagedPool: "project", // "project" | "unassigned" — which staged pool the toggle shows
  leftTab: "discovery", // "discovery" | "recovery" — which pane the left column shows
  dismissedData: null, // { ok, slug, documents, is_unassigned } from /api/graph/dismissed
  recoverFilter: "",    // client-side search text for the recovery list
  openEditor: null,     // { where:"registry"|"staged", vals:{id,name,description,dateModified,keywords}, lockId }
  projectEditOpen: false,   // is the Project panel's identity/repo editor open, for graphSlug
  projectEditVals: null,    // { name, description, repos:[{url,description}] } while editing
  projectConfigOpen: false, // is the Project panel's read-only "View config" detail expanded
  newProjectOpen: false,       // is the new project creation form open in Projects view
  newProjectDraft: { slug: "", name: "", document_store: "none" },
  inboxFilter: "",             // the Inbox list's filter text
  selectedCandidateId: null,  // which inbox candidate is shown in the detail pane
  // graphDrafts[slug] = {
  //   add:{id:doc}, edit:{id:doc}, remove:{id:{id,name}},
  //   effortAdd:{id:effort}, effortEdit:{id:effort}, effortRemove:{id:{id,name}}
  // } — local, persisted.
  graphDrafts: store.get(LS.graphDrafts, {}),
  // ── Skills tab state ──────────────────────────────────────────────────────────
  expandedSkillName: null,   // slug of the currently expanded skill row, or null
  skillFilterText: "",       // client-side search text
  skillFilterTarget: "",     // filter by target slug, "" = all
  skillFilterTargetMode: "show", // "show" (match target) | "hide" (hide target(s))
  skillHiddenTargets: [],    // targets to hide when in hide mode
  skillFilterOrg: false,     // filter to only org-domain skills
  // Default view = only what this registry's machines would actually deploy (the server's
  // per-item `deploys_here`). A workstation therefore opens on its own skills instead
  // of unselected core ones it can never receive; the "All" chip reveals the rest, minus the
  // shipped example once the owner has a skill of their own (`prompts.stepped_aside`).
  // Not persisted — a fresh session starts scoped.
  skillShowAll: false,
  orgSkillViewMode: {},      // skill name -> "role" | "agentsmd" per-skill
  // ── Ops (compile/deploy from the console) state ─────────────────────────────
  opsMachine: store.get(LS.opsMachine, null),  // last-selected deploy target, persisted
  opsPollTimer: null,                          // setInterval id while an op is running
  // ── New prompt form ───────────────────────────────────────────────────────────
  newPromptOpen: false,
  newPromptDraftBody: "",
  newPromptFieldDraft: { name: "", description: "", version: "", category: "" },
  favManageMode: false,      // Favorites section: "Manage" mode (checkboxes, no drag)
  favSelection: new Set(),   // keys checked while in manage mode
  // ── Contextual Return Bar: lets a "jump to edit" flow (e.g. Skills card → Edit Base
  // Prompt) return to where it came from. Persisted so a refresh doesn't lose it;
  // re-verified against live STATE at render time so it never restores against a
  // deleted/renamed origin (accept/deploy/sync can remove the thing we'd return to) —
  // no hashing or timestamps needed, an existence recheck is enough.
  // the Skills workbench: the selected entry {kind: "skill"|"agent", name}, the open file tab of each skill,
  // the Save to inbox reason, and a guard while the permissions index loads
  wbSel: null,                 // {kind, name} of an entry, or {draft: <id>} of a New draft
  wbPrev: null,                // the entry that was selected before a draft was started (Discard returns to it)
  skillDrafts: store.get(LS.skillDrafts, []),       // New skill / New agent drafts, kept in this browser
  followups: store.get(LS.followups, {}),           // "<kind>:<name>" -> follow-ups waiting for the accepted entry
  wbTab: {},
  wbReason: "",
  wbPermLoading: false,
  agentsData: null,
  newAgentOpen: false,
  editingAgentName: null,
  permissionsOpen: false,      // the Permissions sub-view (like Context Tree, replaces the grid)
  skillFilesOpen: null,        // skill name whose full-size file workspace is showing
  skillFilesSelected: "SKILL.md",   // survives a refresh() re-render; resets per skill
  newAgentFieldDraft: { name: "", description: "", targets: [], goal: "", skills: [] },
  newAgentDraftBody: "# Instructions\n\n",
  agentEditDraft: {},
  // ── New skill form ────────────────────────────────────────────────────────────
  // Feeds POST /api/skills/new. Nothing writes registry/ directly (invariant #3);
  // this lands a `kind: new` inbox candidate like every other console write.
  newSkillOpen: false,
  newSkillDraftBody: "# Instructions\n\n",
  newSkillPrefillName: "",         // set by the Org tab's "Edit playbook" before jumping here
  // Everything the operator types survives a re-render while the form is open (e.g. an
  // unrelated refresh() firing elsewhere, or loadOrgTree()'s renderSkills() call landing
  // mid-edit) — without this, any such render rebuilds the form from scratch: prefills
  // were already consumed-and-cleared (see newSkillPrefill* above, correctly, they can't
  // leak), but live typed input had nowhere to survive to and was silently dropped.
  // `targets: null` means "not yet touched by the operator" — applyParentTargets() may
  // still auto-populate it; once the operator toggles a checkbox it becomes an explicit
  // array and further auto-population is skipped.
  newSkillFieldDraft: { name: "", description: "", category: "", targets: null },
  newSkillResources: {},
  orgData: null,          // /api/org response, fetched once and cached
  orgTreeCache: {},       // machine -> /api/org/tree response, cached per machine
  orgMachine: null,       // selected machine for the Context Tree folder view
  contextTreeOpen: false, // Context Tree standalone view toggle
  // ── Permissions: what reaches each machine, and why ──────────────────────────────
  // A read-mostly index fed by ONE endpoint (GET /api/permissions) whose reach and reason come
  // from the same gate the deploy uses (planner.skill_gate), so this view cannot disagree with
  // what a deploy does. Every relationship links to the editor that already owns it; the one
  // thing written here is a machine's per-target skill curation, and it is a draft like every
  // other edit in the console: held in `curationDrafts` (it survives leaving the view), marked
  // with a dot, discardable with Revert, and only ever PROPOSED (POST /api/machines/curation
  // → a kind: machine Inbox candidate). Nothing writes registry/ but the Inbox's Accept.
  permissionsData: null,          // the last GET /api/permissions, or null while loading
  permSeg: "machines",            // machines | targets | agents | skills
  permSel: {},                    // segment -> selected name (survives a segment switch)
  permFilter: "",
  // machine -> { <target>: {include?: [..], exclude?: [..]} }: the operator's pending blocks,
  // one per target they touched. Module-level on purpose (like drafts/agentEditDraft): leaving
  // the view, following an edit link or switching tabs loses nothing.
  curationDrafts: {},
  // ── command palette: Ctrl/Cmd+K, find anything across skills/prompts/partials ──
  paletteResults: [],
  paletteIdx: 0,
};

// The listed skills plus the shipped example that stepped aside: for looking a chosen name up (a project's
// bound skills, an agent's skills, a name already taken), never for listing.
export function skillsToLookUp() {
  const p = (S.STATE && S.STATE.prompts) || {};
  return [...(p.skills || []), ...((p.stepped_aside || {}).skills || [])];
}

export { LS, store };
