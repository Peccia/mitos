import { button } from "../../components/button.js";
import { buildContextualEditor } from "../../components/editor.js";
import { chip } from "../../components/chip.js";
import { field } from "../../components/field.js";
import { collapseToggle, isCollapsed, listHead } from "../../components/list-column.js";
import { openModal } from "../../components/modal.js";
import { toast } from "../../components/toast.js";
import { post, refresh } from "../../core/api.js";
import { $, el } from "../../core/dom.js";
import { S, LS, store } from "../../core/state.js";
import { renderCompose } from "../../shell/compose.js";
import { renderDetail } from "./detail.js";
import { appendFavorites, appendSection, pruneLayout, seedLayout } from "./favorites.js";

function resetNewPromptDraft() {
  S.newPromptOpen = false;
  S.newPromptDraftBody = "";
  S.newPromptFieldDraft = { name: "", description: "", version: "", category: "" };
}

// + New prompt: the form opens in a modal over the library (Escape inside its fullscreen editor leaves
// fullscreen only; Esc or Cancel closes it with nothing proposed and the draft dropped).
let newPromptModal = null;
function openNewPromptModal() {
  if (newPromptModal) return newPromptModal;
  S.newPromptOpen = true;
  newPromptModal = openModal({
    title: "New prompt", hasForm: true, cancel: false, className: "new-prompt-modal",
    body: [newPromptForm(() => newPromptModal && newPromptModal.close("done"))],
    onClose: () => { newPromptModal = null; resetNewPromptDraft(); },
  });
  return newPromptModal;
}

function newPromptForm(done) {
  const wrap = el("div", "new-skill-form");

  const inputs = {};
  const textField = (key, label, ph) => {
    const f = field({ label, placeholder: ph || "", ariaLabel: label });
    wrap.append(f);
    inputs[key] = f.input;
    return f.input;
  };
  const nameInput = textField("name", "Name (slug)", "my-new-prompt");
  nameInput.value = S.newPromptFieldDraft.name;
  nameInput.addEventListener("input", () => { S.newPromptFieldDraft.name = nameInput.value; });
  const descInput = textField("description", "Description", "One-line summary");
  descInput.value = S.newPromptFieldDraft.description;
  descInput.addEventListener("input", () => { S.newPromptFieldDraft.description = descInput.value; });
  const verInput = textField("version", "Version", "1.0.0");
  verInput.value = S.newPromptFieldDraft.version;
  verInput.addEventListener("input", () => { S.newPromptFieldDraft.version = verInput.value; });
  const catInput = textField("category", "Category", "general");
  catInput.value = S.newPromptFieldDraft.category;
  catInput.addEventListener("input", () => { S.newPromptFieldDraft.category = catInput.value; });

  const focusNext = (next) => (e) => { if (e.key === "Enter") { e.preventDefault(); next.focus(); } };
  nameInput.addEventListener("keydown", focusNext(descInput));
  descInput.addEventListener("keydown", focusNext(verInput));
  verInput.addEventListener("keydown", focusNext(catInput));

  const editor = buildContextualEditor({
    value: S.newPromptDraftBody,
    onInput(value) { S.newPromptDraftBody = value; },
    statusText(value) { return `${value.length.toLocaleString()} chars · new prompt body`; },
  });
  wrap.append(editor.root);

  const actions = el("div", "detail-actions");
  const reason = field({ placeholder: "Reason (optional — logged on accept)", ariaLabel: "Reason" });
  const create = button({ label: "Create prompt", variant: "primary" });
  create.onclick = async () => {
    const fm = { description: descInput.value.trim(), version: verInput.value.trim(), category: catInput.value.trim() };
    create.disabled = true;
    const out = await post("/api/prompts/new", {
      name: nameInput.value.trim(), frontmatter: fm, body: editor.textarea.value, reason: reason.input.value,
    });
    if (out && out.ok) {
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      if (done) done();
      await refresh();
    } else {
      create.disabled = false;
      toast(`Error: ${out ? out.error : "server unreachable"}`, 5000);
    }
  };
  const cancel = button({ label: "Cancel", variant: "ghost", onClick: () => { if (done) done(); } });
  actions.append(reason, create, cancel);
  wrap.append(actions);
  return wrap;
}

// ── prompt library: a two-pane master–detail workspace ───────────────────────
// One flat, uniform prompt model feeds the left list, the detail editor, and the
// composer. Built fresh each render so it tracks /api/state. Skills and partials are
// normalized to the same shape; `key` ("skill:name" | "partial:rel") is the identity.
function buildPrompts() {
  const out = [];
  // `name` stays the full identifier (used by the detail pane, composer, toasts);
  // `label` is the short list display — for skills they're the same, for partials
  // `label` drops the group prefix + .md the group header already implies.
  const catLabels = { departments: "Departments", devops: "DevOps", productivity: "Productivity" };
  for (const s of S.STATE.prompts.skills) {
    out.push({
      key: `skill:${s.name}`, kind: "skill", ident: s.name, name: s.name, label: s.name,
      desc: s.description || "", catName: s.category,
      meta: s.description || "", targets: s.targets || [], body: s.body,
      fm: s.frontmatter || {}, resources: s.resources || {},
      group: `skill:${s.category}`,
      groupLabel: catLabels[s.category] || s.category.replace(/^./, (c) => c.toUpperCase()),
      search: `${s.name} ${s.description || ""} ${s.body}`.toLowerCase(),
      favorited: !!s.favorited,
      deploysHere: s.deploys_here !== false,
    });
  }
  for (const p of S.STATE.prompts.prompts) {
    out.push({
      key: `prompt:${p.name}`, kind: "prompt", ident: p.name, name: p.name, label: p.name,
      desc: p.description || "", catName: p.category,
      meta: p.description || "", body: p.body,
      fm: p.frontmatter || {},
      group: `prompt:${p.category}`,
      groupLabel: catLabels[p.category] || p.category.replace(/^./, (c) => c.toUpperCase()),
      search: `${p.name} ${p.description || ""} ${p.body}`.toLowerCase(),
      favorited: !!p.favorited,
      deploysHere: p.deploys_here !== false,
    });
  }
  const labels = { identity: "Identity", context: "Context", projects: "Projects" };
  for (const p of S.STATE.prompts.partials) {
    out.push({
      key: `partial:${p.rel}`, kind: "partial", ident: p.rel, name: p.rel,
      label: p.rel.split("/").pop().replace(/\.md$/, ""),
      desc: "", catName: p.group,
      meta: p.audience ? `audience: ${p.audience.join(", ")}` : "all targets",
      targets: null, body: p.body,
      group: `partial:${p.group}`, groupLabel: labels[p.group] || p.group,
      search: `${p.rel} ${p.body}`.toLowerCase(),
      deploysHere: p.deploys_here !== false,
    });
  }
  return out;
}

// skill groups first (departments before the rest), then prompts, then
// identity/context/projects partials — the same ordering the old flat list used,
// with first-class prompts slotted in between skills and partials.
function groupOrder(gid) {
  if (gid.startsWith("skill:")) {
    const cat = gid.slice(6);
    return [0, cat === "departments" ? 0 : 1, cat];
  }
  if (gid.startsWith("prompt:")) return [1, 0, gid.slice(7)];
  const rank = { identity: 1, context: 2, projects: 3 }[gid.slice(8)] ?? 9;
  return [2, rank, gid];
}
function cmpTuple(a, b) {
  for (let i = 0; i < a.length; i++) {
    if (a[i] < b[i]) return -1;
    if (a[i] > b[i]) return 1;
  }
  return 0;
}

// The prompt list collapses like every other list column: the head's control (the same one the Inbox, Projects
// and Skills use) hides the list and leaves a narrow strip with the expand control; the state is this
// browser's (`oc.navCollapsed.prompts`).
function syncListCollapse() {
  const split = $("prompt-split");
  if (split) split.classList.toggle("list-collapsed", isCollapsed("prompts"));
}

function renderPrompts() {
  S.PROMPTS = buildPrompts();
  S.PMAP = new Map(S.PROMPTS.map((p) => [p.key, p]));
  const aside = asideKeys();
  seedLayout(S.PMAP, aside);   // the favourites' groups and order from the overlay (the same in every browser)
  const left = aside.has(S.selectedKey) ? S.selectedKey : null;
  const before = left ? rowKeys() : [];
  pruneKeys(aside);            // drop keys for prompts that no longer exist
  renderChips();
  renderList();
  if (left) {                  // the open entry stepped aside: open the next one still listed
    const now = rowKeys(), at = before.indexOf(left);
    S.selectedKey = [...before.slice(at + 1), ...before.slice(0, Math.max(at, 0)).reverse(), ...now].find((k) => now.includes(k)) || null;
    setActiveRow();
  }
  renderDetail();
  renderCompose();
}

// The shipped examples that stepped aside (`prompts.stepped_aside`): in no list, so nothing here shows or
// copies them, but their pins and unsent changes stay stored and return with them.
function asideKeys() {
  const a = S.STATE.prompts.stepped_aside || {};
  return new Set([...(a.skills || []).map((s) => `skill:${s.name}`), ...(a.prompts || []).map((p) => `prompt:${p.name}`)]);
}

const rowKeys = () => [...$("prompt-list").querySelectorAll(".list-row")].map((r) => r.dataset.key);

function pruneKeys(aside) {
  pruneLayout(S.PMAP, aside);
  S.compose.items = S.compose.items.filter((k) => S.PMAP.has(k));
  for (const k of Object.keys(S.drafts)) if (!S.PMAP.has(k) && !aside.has(k)) delete S.drafts[k];
  for (const k of Object.keys(S.draftBase)) if (!S.PMAP.has(k) && !aside.has(k)) delete S.draftBase[k];
  for (const k of [...S.favSelection]) if (!S.PMAP.has(k)) S.favSelection.delete(k);
  if (S.selectedKey && !S.PMAP.has(S.selectedKey)) S.selectedKey = null;
}

// ── left pane: filterable, collapsible, with Favorites pinned on top ──
// Chips reflect the categories actually present in PROMPTS, not an invented tab list —
// skills and prompts stay coarse ("Skills" / "Prompts"), partials keep their existing
// per-group chips (identity/context/projects) since that grouping is more useful there.
const _partialLabels = { identity: "Identity", context: "Context", projects: "Projects" };

function renderChips() {
  const box = $("filter-chips");
  box.replaceChildren();

  // Scope toggle, mirroring the Skills tab (skillShowAll): the Library defaults to what
  // this registry's machines actually deploy, so a coding-harness box is not handed the
  // skill bodies and context-tree partials it can never use. Rendered only when
  // something is actually being withheld — otherwise it is a control with no effect.
  const scoped = S.PROMPTS.filter(inScope);
  if (S.PROMPTS.some((p) => !p.deploysHere)) {
    for (const [label, all, title] of [
      ["My machines", false, "Only prose a machine in your registry would actually receive"],
      ["All", true, "Everything in the registry, including prose no machine of yours receives. The shipped example is left out once you have a prompt of your own."],
    ]) {
      const active = S.promptShowAll === all;
      const c = chip({ label, variant: "action", active, title, onClick: () => { S.promptShowAll = all; S.filterChip = "all"; renderChips(); renderList(); } });
      c.setAttribute("aria-pressed", String(active));
      box.append(c);
    }
    box.append(el("span", "chip-sep"));
  }

  // Kind/category chips reflect what the ACTIVE scope contains, not the whole registry —
  // a chip that can only ever yield an empty list is worse than no chip.
  const chips = [["all", "All"]];
  if (scoped.some((p) => p.kind === "skill")) chips.push(["skill", "Skills"]);
  if (scoped.some((p) => p.kind === "prompt")) chips.push(["prompt", "Prompts"]);
  const partialCats = [...new Set(scoped.filter((p) => p.kind === "partial").map((p) => p.catName))];
  for (const cat of partialCats) chips.push([cat, _partialLabels[cat] || cat]);
  if (!chips.some(([id]) => id === S.filterChip)) S.filterChip = "all";
  for (const [id, label] of chips) {
    box.append(chip({ label, variant: "action", active: S.filterChip === id, onClick: () => { S.filterChip = id; renderChips(); renderList(); } }));
  }
}

function inScope(p) {
  return S.promptShowAll || p.deploysHere;
}

function chipAllows(p) {
  if (!inScope(p)) return false;
  if (S.filterChip === "all") return true;
  if (S.filterChip === "skill") return p.kind === "skill";
  if (S.filterChip === "prompt") return p.kind === "prompt";
  return p.kind === "partial" && p.catName === S.filterChip;
}

function renderList() {
  const list = $("prompt-list");
  const q = $("search").value.trim().toLowerCase();
  const matches = (p) => (!q || p.search.includes(q)) && chipAllows(p);
  list.replaceChildren();
  syncListCollapse();
  if (isCollapsed("prompts")) {
    list.append(collapseToggle({ key: "prompts", title: "Prompt Library", collapsed: true, onToggle: () => renderList() }));
    return;
  }
  list.append(listHead({ key: "prompts", title: "Prompt Library", count: S.PROMPTS.filter(matches).length, onToggle: () => renderList() }));

  const newBtnWrap = el("div", "list-actions-wrap");
  newBtnWrap.append(button({ label: "+ New prompt", variant: "primary", className: "new-skill-btn", onClick: () => openNewPromptModal() }));
  list.append(newBtnWrap);

  appendFavorites(list, matches, !!q);

  const groups = new Map();
  for (const p of S.PROMPTS) {
    if (!matches(p)) continue;
    if (!groups.has(p.group)) groups.set(p.group, { label: p.groupLabel, items: [] });
    groups.get(p.group).items.push(p);
  }
  for (const [gid, g] of [...groups.entries()]
      .sort((a, b) => cmpTuple(groupOrder(a[0]), groupOrder(b[0])))) {
    appendSection(list, gid, g.label, g.items);
  }
  if (!list.children.length) list.append(el("div", "empty-state", "No prompts match."));
}

// ── draft-state badges: compact E/M letters replacing the old "edited"/"base moved"
// text tags. E = pending draft; M = the draft's base has since changed in the registry
// (Save to Inbox would diff against stale text — the more urgent of the two, so it's
// always second and colored as a warning rather than a sibling state). Keyed the same
// way as `drafts`/`draftBase` (prompt key, e.g. "skill:plan"), so the Prompt Library
// list and a skill's card in Skills & Orgs read the exact same state and can never
// disagree. `body` is the CALLER's current registry body for that key (p.body for a
// prompt-library row, s.body for a skill card) — needed to detect staleness.
function draftStateBadges(key, body) {
  if (S.drafts[key] == null) return [];
  const edited = el("span", "state-badge edited", "E");
  edited.title = "Unsaved draft — edited since the registry copy";
  edited.setAttribute("aria-label", "Edited");
  const out = [edited];
  if (S.draftBase[key] != null && S.draftBase[key] !== body) {
    const stale = el("span", "state-badge stale", "M");
    stale.title = "The registry file changed since this draft was started — review "
      + "before saving, the old base is no longer what Save to Inbox would diff against.";
    stale.setAttribute("aria-label", "Base moved");
    out.push(stale);
  }
  return out;
}

function setActiveRow() {
  for (const row of $("prompt-list").querySelectorAll(".list-row"))
    row.classList.toggle("active", row.dataset.key === S.selectedKey);
}

// ── right pane: the editable detail / proposal editor ─────────────────────────
function selectPrompt(key) {
  S.selectedKey = key;
  setActiveRow();      // cheap highlight, preserves list scroll
  renderDetail();
}


// Keyboard-first finding: ↑/↓ move the selection, Enter copies it, "/" jumps to the
// search box — the whole library is reachable without the mouse. Editors and the
// reason box are never hijacked; ArrowDown from the search box steps into the list.
function moveSelection(delta) {
  const rows = [...$("prompt-list").querySelectorAll(".list-row")];
  if (!rows.length) return;
  let idx = rows.findIndex((r) => r.dataset.key === S.selectedKey);
  idx = idx < 0 ? (delta > 0 ? 0 : rows.length - 1) : idx + delta;
  idx = Math.max(0, Math.min(rows.length - 1, idx));
  selectPrompt(rows[idx].dataset.key);
  rows[idx].scrollIntoView({ block: "nearest" });
}

export { draftStateBadges, moveSelection, openNewPromptModal, renderChips, renderList, renderPrompts, resetNewPromptDraft, selectPrompt };
