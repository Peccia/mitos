// Favorites in the Prompt Library: the owner's pinned prompts in named groups they create, rename and delete.
// The layout — the ungrouped list `S.favorites` in its dragged order, then each group `S.favGroups` — is kept
// in the overlay `registry/local/prompt-favorites.yaml` (`order` and `groups`, POST /api/prompts/favorites/layout),
// so every browser on the same registry shows the same groups in the same order; the browser copy is only the
// first paint. A group's collapsed state is this browser's (`oc.favGroupsCollapsed`).
import { button } from "../../components/button.js";
import { field } from "../../components/field.js";
import { openModal } from "../../components/modal.js";
import { toast } from "../../components/toast.js";
import { post } from "../../core/api.js";
import { el } from "../../core/dom.js";
import { S, LS, store } from "../../core/state.js";
import { copyPrompt, renderDetail } from "./detail.js";
import { draftStateBadges, renderList, selectPrompt } from "./library.js";

const UNGROUPED = "_fav";
const GROUP_NAME_MAX = 40;

// ── the layout ────────────────────────────────────────────────────────────────────
export function isPinned(key) {
  return S.favorites.includes(key) || S.favGroups.some((g) => g.items.includes(key));
}

function removeEverywhere(key) {
  S.favorites = S.favorites.filter((k) => k !== key);
  for (const g of S.favGroups) g.items = g.items.filter((k) => k !== key);
}

// `where` is UNGROUPED or a group's name; `index` null appends.
function itemsOf(where) {
  return where === UNGROUPED ? S.favorites : ((S.favGroups.find((g) => g.name === where) || {}).items);
}

function saveLocal() {
  store.set(LS.favorites, S.favorites);
  store.set(LS.favGroups, S.favGroups);
}

// Every change posts the layout (best effort: the browser copy is already applied).
export async function postLayout() {
  saveLocal();
  const out = await post("/api/prompts/favorites/layout", { order: S.favorites, groups: S.favGroups });
  if (out && !out.ok) toast(`Could not save the favourites layout: ${out.error}`, 5000);
}

export function moveKey(key, where, index) {
  removeEverywhere(key);
  const items = itemsOf(where);
  if (!items) return;
  if (index === null || index === undefined || index > items.length) items.push(key); else items.splice(index, 0, key);
  postLayout();
  renderList();
}

// Take the server's layout when it has one; the first time there is none, seed it once from this browser's pins.
// `aside` holds the keys of the shipped examples that stepped aside: their pins are kept, and not shown.
export function seedLayout(PMAP, aside) {
  const has = (k) => PMAP.has(k) || aside.has(k);
  const L = S.STATE && S.STATE.prompts && S.STATE.prompts.favorites_layout;
  const norm = (k) => (has(k) ? k : has(`skill:${k}`) ? `skill:${k}` : has(`prompt:${k}`) ? `prompt:${k}` : k);
  if (L && L.saved) {
    S.favorites = L.order.map(norm);
    S.favGroups = L.groups.map((g) => ({ name: g.name, items: g.items.map(norm) }));
    saveLocal();
    return;
  }
  // no saved layout: keep the browser's pins, add the ones the server knows from `favorited`, and save once
  let changed = false;
  const pinned = S.PROMPTS.filter((p) => p.favorited).map((p) => p.key);
  const away = S.STATE.prompts.stepped_aside || {};
  for (const kind of ["skill", "prompt"]) for (const p of away[`${kind}s`] || []) if (p.favorited) pinned.push(`${kind}:${p.name}`);
  for (const key of pinned) if (!isPinned(key)) { S.favorites.push(key); changed = true; }
  if (changed) saveLocal();
  if (S.favorites.length || S.favGroups.length) postLayout();
}

export function pruneLayout(PMAP, aside) {
  const keep = (k) => PMAP.has(k) || aside.has(k);
  S.favorites = S.favorites.filter(keep);
  for (const g of S.favGroups) g.items = g.items.filter(keep);
}

// ── group dialogs ──────────────────────────────────────────────────────────────────
function groupNameProblem(name, except) {
  const n = name.trim();
  if (!n) return "Give the group a name.";
  if (n.length > GROUP_NAME_MAX) return `A group name is at most ${GROUP_NAME_MAX} characters.`;
  if (S.favGroups.some((g) => g.name.toLowerCase() === n.toLowerCase() && g.name !== except)) return `There is already a group named ${n}.`;
  return "";
}

// + Group and Rename share one modal: the name, Cancel and Create (or Rename).
export function openGroupModal(existing) {
  const nameF = field({ label: "Group name", value: existing || "", placeholder: "e.g. SDLC", ariaLabel: "Group name" });
  const submit = (close) => {
    const bad = groupNameProblem(nameF.input.value, existing);
    if (bad) { toast(bad); return; }
    const name = nameF.input.value.trim();
    if (existing) { const g = S.favGroups.find((x) => x.name === existing); if (g) g.name = name; }
    else S.favGroups.push({ name, items: [] });
    postLayout();
    close("done");
    renderList();
  };
  const ref = openModal({ title: existing ? "Rename group" : "New group", hasForm: true, body: [nameF],
    actions: [{ label: existing ? "Rename" : "Create group", variant: "primary", onClick: (close) => submit(close) }] });
  nameF.input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); submit(ref.close); } });
  return ref;
}

function deleteGroup(name) {
  const g = S.favGroups.find((x) => x.name === name);
  if (!g) return;
  const shown = g.items.filter((k) => S.PMAP.has(k)).length;
  if (!confirm(`Delete the group "${name}"? Its ${shown} favourite${shown === 1 ? "" : "s"} return to the ungrouped list.`)) return;
  S.favorites.push(...g.items);
  S.favGroups = S.favGroups.filter((x) => x.name !== name);
  delete S.favGroupsCollapsed[name];
  store.set(LS.favGroupsCollapsed, S.favGroupsCollapsed);
  postLayout();
  renderList();
}

// ── drag and drop (native HTML5) ───────────────────────────────────────────────────
function dropOnHeading(node, where) {
  node.ondragover = (e) => { e.preventDefault(); node.classList.add("drag-over"); };
  node.ondragleave = () => node.classList.remove("drag-over");
  node.ondrop = (e) => {
    e.preventDefault(); node.classList.remove("drag-over");
    const key = e.dataTransfer.getData("text/plain");
    if (key) moveKey(key, where, null);
  };
}

// ── sections ───────────────────────────────────────────────────────────────────────
// Non-favourite sections (the grouped list below Favorites): a heading that collapses, and the rows.
function appendSection(list, gid, label, items) {
  const isCollapsed = !!S.collapsed[gid];
  const header = el("div", "list-group");
  header.append(el("span", "caret", isCollapsed ? "▸" : "▾"),
                el("span", "list-group-label", label),
                el("span", "list-count", String(items.length)));
  header.onclick = () => {
    S.collapsed[gid] = !isCollapsed;
    store.set(LS.collapsed, S.collapsed);
    renderList();
  };
  list.append(header);
  if (isCollapsed) return;
  for (const p of items) list.append(listRow(p, null));
}

// ★ Favorites: the ungrouped favourites first, then each group under its heading. Every owner-made group
// heading renders while no filter text is typed (an empty group needs a drop target), and every heading
// takes a drop that appends to it.
function appendFavorites(list, matches, filtered) {
  const pick = (keys) => keys.map((k) => S.PMAP.get(k)).filter(Boolean).filter(matches);
  const loose = pick(S.favorites);
  const groups = S.favGroups.map((g) => ({ g, items: pick(g.items) })).filter((x) => !filtered || x.items.length);
  const total = loose.length + groups.reduce((n, x) => n + x.items.length, 0);
  if (!loose.length && !groups.length) return;

  const header = el("div", "list-group fav-heading");
  header.append(el("span", "list-group-label", "★ Favorites"), el("span", "list-count", String(total)));
  const bar = el("span", "fav-heading-actions");
  bar.append(button({ label: "+ Group", variant: "ghost", title: "Create a favourites group", onClick: (e) => { e.stopPropagation(); openGroupModal(null); } }));
  if (total) {
    bar.append(button({ label: S.favManageMode ? "Done" : "Manage", variant: "ghost", className: "fav-manage-btn",
      onClick: (e) => { e.stopPropagation(); S.favManageMode = !S.favManageMode; if (!S.favManageMode) S.favSelection.clear(); renderList(); } }));
  }
  header.append(bar);
  dropOnHeading(header, UNGROUPED);
  list.append(header);

  if (S.favManageMode && total) list.append(manageBar());
  for (const p of loose) list.append(listRow(p, UNGROUPED));

  for (const { g, items } of groups) {
    const collapsed = !!S.favGroupsCollapsed[g.name];
    const gh = el("div", "list-group fav-group-heading");
    gh.append(el("span", "caret", collapsed ? "▸" : "▾"), el("span", "list-group-label", g.name), el("span", "list-count", String(items.length)));
    const actions = el("span", "fav-heading-actions");
    actions.append(
      button({ label: "Rename", variant: "ghost", title: `Rename the group ${g.name}`, onClick: (e) => { e.stopPropagation(); openGroupModal(g.name); } }),
      button({ label: "Delete", variant: "danger", title: `Delete the group ${g.name}; its favourites return to the ungrouped list`, onClick: (e) => { e.stopPropagation(); deleteGroup(g.name); } }));
    gh.append(actions);
    gh.onclick = () => {
      S.favGroupsCollapsed[g.name] = !collapsed;
      store.set(LS.favGroupsCollapsed, S.favGroupsCollapsed);
      renderList();
    };
    dropOnHeading(gh, g.name);
    list.append(gh);
    if (collapsed) continue;
    for (const p of items) list.append(listRow(p, g.name));
  }
}

// Manage mode: tick favourites to unpin them or move them to a group.
function manageBar() {
  const bar = el("div", "fav-manage-bar");
  const unpin = button({ label: `Unpin selected (${S.favSelection.size})`, variant: "secondary", disabled: S.favSelection.size === 0,
    onClick: () => { for (const key of [...S.favSelection]) toggleFavorite(key); S.favSelection.clear(); renderList(); } });
  const where = field({ kind: "select", ariaLabel: "Move to group",
    options: [{ value: UNGROUPED, label: "Favorites (ungrouped)" }, ...S.favGroups.map((g) => ({ value: g.name, label: g.name }))] });
  const move = button({ label: "Move to group", variant: "secondary", disabled: S.favSelection.size === 0,
    onClick: () => {
      for (const key of [...S.favSelection]) { removeEverywhere(key); const items = itemsOf(where.input.value); if (items) items.push(key); }
      S.favSelection.clear();
      postLayout();
      renderList();
    } });
  bar.append(unpin, where, move);
  return bar;
}

function listRow(p, where) {
  const isFavSection = where !== null;
  const row = el("div", "list-row" + (p.key === S.selectedKey ? " active" : ""));
  row.dataset.key = p.key;
  const pinned = isPinned(p.key);
  const manageActive = isFavSection && S.favManageMode;

  if (manageActive) {
    const cb = el("input");
    cb.type = "checkbox";
    cb.className = "fav-select-cb";
    cb.checked = S.favSelection.has(p.key);
    cb.onclick = (e) => e.stopPropagation();
    cb.onchange = () => {
      if (cb.checked) S.favSelection.add(p.key); else S.favSelection.delete(p.key);
      renderList();
    };
    row.append(cb);
  } else {
    const star = button({ variant: "icon", icon: pinned ? "★" : "☆", className: "row-star" + (pinned ? " on" : ""),
      title: pinned ? "Unpin from Favorites" : "Pin to Favorites" });
    star.onclick = (e) => { e.stopPropagation(); toggleFavorite(p.key); };
    row.append(star);
  }

  // line 1 is the name — it owns the row width and is never out-competed; state tags
  // ride along on the right. The description, when present, drops to a muted line 2
  // clamped to one line, with the full text in the tooltip and the detail pane.
  const col = el("div", "row-col");
  const line1 = el("div", "row-line1");
  const name = el("span", "row-name", p.label);
  name.title = p.name;
  line1.append(name);
  for (const badge of draftStateBadges(p.key, p.body)) line1.append(badge);
  if (S.compose.items.includes(p.key)) line1.append(el("span", "row-tag", "compose"));
  col.append(line1);
  if (p.desc) {
    const desc = el("span", "row-desc", p.desc);
    desc.title = p.desc;
    col.append(desc);
  }
  row.append(col);

  if (!manageActive) {
    const rowCopy = button({ label: "Copy", variant: "ghost", title: "Copy prompt body", className: "row-copy",
      onClick: (e) => { e.stopPropagation(); copyPrompt(p); } });
    row.append(rowCopy);
  }

  if (isFavSection && !S.favManageMode) {
    // Native HTML5 drag-and-drop: within a group, or into another group (or back to the ungrouped list).
    row.draggable = true;
    row.ondragstart = (e) => { e.dataTransfer.setData("text/plain", p.key); row.classList.add("dragging"); };
    row.ondragend = () => row.classList.remove("dragging");
    row.ondragover = (e) => { e.preventDefault(); row.classList.add("drag-over"); };
    row.ondragleave = () => row.classList.remove("drag-over");
    row.ondrop = (e) => {
      e.preventDefault(); e.stopPropagation();
      row.classList.remove("drag-over");
      const draggedKey = e.dataTransfer.getData("text/plain");
      if (!draggedKey || draggedKey === p.key) return;
      removeEverywhere(draggedKey);
      const items = itemsOf(where);
      const to = items.indexOf(p.key);
      items.splice(to < 0 ? items.length : to, 0, draggedKey);
      postLayout();
      renderList();
    };
  }

  row.onclick = manageActive ? undefined : () => selectPrompt(p.key);
  return row;
}

// ── pin / unpin ────────────────────────────────────────────────────────────────────
function toggleFavorite(key) {
  if (isPinned(key)) removeEverywhere(key);
  else S.favorites.unshift(key);
  saveLocal();
  renderList();
  if (S.selectedKey === key) renderDetail();
  // Skills and prompts keep a pinned-name set on the server (prompt_index marks `.favorited`); partials
  // have no such field and live in the layout alone. The name toggle goes first and the layout after it,
  // so the two writes to prompt-favorites.yaml cannot interleave.
  const p = S.PMAP.get(key);
  if (p && (p.kind === "skill" || p.kind === "prompt")) {
    fetch("/api/prompts/favorite", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: p.ident }),
    }).catch(() => { /* best-effort — the local pin state is already applied */ }).then(() => postLayout());
  } else {
    postLayout();
  }
}

export { appendFavorites, appendSection, toggleFavorite };
