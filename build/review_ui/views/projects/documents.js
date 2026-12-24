import { button } from "../../components/button.js";
import { chip } from "../../components/chip.js";
import { field } from "../../components/field.js";
import { openModal } from "../../components/modal.js";
import { table } from "../../components/table.js";
import { toast } from "../../components/toast.js";
import { el } from "../../core/dom.js";
import { S, LS, store } from "../../core/state.js";
import { isImageKind, stagedVisible } from "./discovery.js";
import { draftFor, draftRemove, draftUndo, draftUpsert, effortDraftUpsert, pendingDocIds, todayISO } from "./drafts.js";
import { renderGraph } from "./list.js";
import { buildWorkItemsSection, renderWorkItemCards, effectiveParentId, effortMapFor, fillParentSelect, goalList, goalParentId, parentOptions } from "./work-items.js";

// An editor opened in a modal over the view (+ Doc, + Work): Cancel and Apply inside the editor close it
// through closeEditorModal(); Esc, the × and the dialog's own Cancel drop the editor with no draft change.
let editorModal = null;
function openEditorModal(title, build) {
  closeEditorModal();
  const ref = openModal({
    title, hasForm: true, cancel: false, className: "editor-modal", body: [build()],
    onClose: () => { editorModal = null; if (S.openEditor && S.openEditor.modal) S.openEditor = null; },
  });
  editorModal = ref;
  return ref;
}
function closeEditorModal() {
  if (editorModal) { const m = editorModal; editorModal = null; m.close("done"); }
}

// Cancel and Apply both end here: the editor goes, the view is drawn anew and the focus is on the Edit
// button of the row (`id`) the editor belongs to. `S.openEditor.from` is a selector for where it was
// opened: the part of the view whose row counts first, or the button itself (Hidden, + Work, + Doc).
function leaveEditor(id) {
  const { kind = "", from = "" } = S.openEditor || {};
  S.openEditor = null;
  closeEditorModal();
  renderGraph();
  setTimeout(() => {               // the rows are drawn in a timeout of their own, queued before this one
    const edit = `[data-edit="${CSS.escape(`${kind}:${id}`)}"]`;
    const start = from ? document.querySelector(from) : null;
    const target = start && from === ".hidden-toggle-btn" ? start
      : (start && start.querySelector(edit)) || document.querySelector(edit) || start;
    if (target) target.focus();
  }, 0);
}

// ── right pane: the Work item cards, then the project's mapped documents + draft adds in a table ──
function buildRegistryPane(container, g, open) {
  container.append(buildWorkItemsSection(g));

  const head = el("div", "pane-head");
  head.append(el("h2", "pane-head-title", "Registry"));
  const stagedCount = (S.stagedData && stagedVisible(g).all.length) || 0;
  const isDiscOpen = open !== undefined ? open : (S.discoveryOpen ?? (S.stagedData == null || stagedCount > 0 || S.leftTab === "recovery"));
  if (!isDiscOpen) {
    // the open panel carries its own Hide Discovery control (list.js); closed, this brings it back
    const showBtn = button({ label: `Discovery (${stagedCount})`, variant: "ghost", title: "Show the Discovery pane",
      onClick: () => { S.discoveryOpen = true; renderGraph(); } });
    head.append(showBtn);
  }
  const search = field({ kind: "icon", icon: "⌕", value: S.registryFilter, placeholder: "Filter documents…", ariaLabel: "Filter documents",
    onInput: (v) => { S.registryFilter = v; renderRegistryRows(g); renderWorkItemCards(g); },
    onClear: () => { S.registryFilter = ""; renderRegistryRows(g); renderWorkItemCards(g); } });
  search.classList.add("registry-search");
  head.append(search);
  const addDocBtn = button({ label: "+ Doc", variant: "ghost", className: "add-doc-btn", title: "Map a document by hand (e.g. a document ID that isn't staged)",
    onClick: () => {
      S.openEditor = { where: "registry", lockId: false, kind: "doc", modal: true, from: ".add-doc-btn",
                     vals: { id: "", name: "", description: "", dateModified: todayISO(), keywords: "", parentId: "",
                             type: (S.STATE.known_doc_types || ["document"])[0] } };
      openEditorModal("New document", () => editorCard());
    } });
  head.append(addDocBtn);
  container.append(head);
  container.append(el("div", "registry-rows"));
  setTimeout(() => renderRegistryRows(g), 0);
}

function docColumns(g, ctx) {
  return [
    { label: "Document name", render: (r) => nameCell(g, r, ctx) },
    { label: "Description", render: (r) => descCell(r.doc) },
    { label: "Date", render: (r) => (r.doc.dateModified ? el("span", "muted num", r.doc.dateModified) : "") },
    { label: "Actions", render: (r) => actionsCell(g, r, ctx) },
  ];
}

function renderRegistryRows(g) {
  const box = document.querySelector("#graph-workspace .registry-rows");
  if (!box) return;
  box.replaceChildren();
  const draft = draftFor(g.slug);
  const pending = pendingDocIds(g.slug);
  const isEditorOpen = S.openEditor && S.openEditor.where === "registry";
  const isDocEditor = isEditorOpen && S.openEditor.kind === "doc";

  // ── effort-grouped rendering ──────────────────────────────────────────────
  const q = (S.registryFilter || "").trim().toLowerCase();
  const docMatches = (d) => {
    if (!q) return true;
    const hay = ((d.name || "") + " " + (d.description || "") + " " + (d.keywords || "")).toLowerCase();
    return hay.includes(q);
  };

  // Effective efforts = registry + draft adds/edits, minus draft removes
  const effMap = effortMapFor(g);
  const activeEfforts = Object.values(effMap).filter((e) => e._status !== "remove" && !e.hidden)
    .sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  const hasEfforts = Object.keys(effMap).length > 0;
  const ctx = { draft, pending, activeEfforts };

  // "project root" / "Unassigned" section: draft adds without a parentId, then docs with parentId=""
  const rootDraftAdds = Object.values(draft.add).filter((d) => !d.parentId);
  const rootDocs = (g.documents || []).filter((d) => !d.parentId);
  const unassignedCount = rootDraftAdds.length + rootDocs.filter((d) => !draft.remove[d.id]).length;

  // Prune registrySel for any ids no longer in unassigned
  const unassignedIds = new Set([...rootDraftAdds.map((d) => d.id), ...rootDocs.map((d) => d.id)]);
  for (const id of S.registrySel) {
    if (!unassignedIds.has(id)) S.registrySel.delete(id);
  }

  const filteredRootAdds = rootDraftAdds.filter((d) => docMatches(d));
  const filteredRootDocs = rootDocs.filter((d) => docMatches(draft.edit[d.id] || d));

  const rows = [];
  // one document's rows: the row, then — when this document's editor is open — the editor directly under it
  const pushDoc = (doc, status, isUnassigned) => {
    rows.push({ doc, status, isUnassigned, id: doc.id });
    if (isDocEditor && !S.openEditor.modal && S.openEditor.vals.id === doc.id) rows.push({ editor: editorCard() });
  };
  const pushDocs = (adds, docs, isUnassigned) => {
    for (const doc of adds) pushDoc(doc, "add", isUnassigned);
    for (const doc of docs) {
      const removed = !!draft.remove[doc.id];
      const edited = draft.edit[doc.id];
      pushDoc(edited || doc, removed ? "remove" : (edited ? "edit" : "mapped"), isUnassigned);
    }
  };

  let groups = 0;
  if (hasEfforts) {
    if (!q || filteredRootAdds.length > 0 || filteredRootDocs.length > 0) {
      rows.push({ group: true, label: `Unassigned (${unassignedCount})` });
      pushDocs(filteredRootAdds, filteredRootDocs, true);
      groups++;
    }
  } else {
    // No efforts — flat list with pending doc adds first
    pushDocs(filteredRootAdds, filteredRootDocs, false);
    if (filteredRootAdds.length > 0 || filteredRootDocs.length > 0) groups++;
  }

  // ── Work item and goal groups ─────────────────────────────────────────────
  for (const effort of Object.values(effMap).sort((a, b) => (a.name || "").localeCompare(b.name || ""))) {
    const status = effort._status || "mapped";
    // documents belonging to this effort: its own and, for a multi-goal Work item, its goals'.
    // Membership is by EFFECTIVE parent, so a document whose goal the draft removes stays visible
    // (on the Work item) instead of vanishing until accept.
    const goals = goalList(effort);
    const isMulti = goals.length >= 2;
    const goalIds = new Set(goals.map((x) => goalParentId(effort.id, x.key)));
    const belongs = (d) => {
      const p = effectiveParentId(d.parentId, effMap);
      return p === effort.id || goalIds.has(p);
    };
    const effortDraftAdds = Object.values(draft.add).filter(belongs);
    const effortDocs = (g.documents || []).filter(belongs);

    const effortNameMatches = !q || (effort.name || "").toLowerCase().includes(q);
    const filteredEffortAdds = effortNameMatches ? effortDraftAdds : effortDraftAdds.filter((d) => docMatches(d));
    const filteredEffortDocs = effortNameMatches ? effortDocs : effortDocs.filter((d) => docMatches(draft.edit[d.id] || d));

    const isCurrentEffortEditor = isEditorOpen && S.openEditor.kind === "effort" && S.openEditor.vals.id === effort.id;
    if (effort.hidden && !isCurrentEffortEditor) continue;
    if (q && !effortNameMatches && !filteredEffortAdds.length && !filteredEffortDocs.length) continue;

    const parentIs = (key) => (d) => effectiveParentId(d.parentId, effMap) === key;
    const ownAdds = filteredEffortAdds.filter(parentIs(effort.id));
    const ownDocs = filteredEffortDocs.filter(parentIs(effort.id));
    const collapsed = !q && !!S.collapsed[`effort:${g.slug}:${effort.id}`];
    const total = effortDraftAdds.length + effortDocs.filter((d) => !draft.remove[d.id]).length;
    rows.push({ group: true, label: `${effort.name}${status === "remove" ? " (pending remove)" : ""} (${collapsed ? total : ownAdds.length + ownDocs.filter((d) => !draft.remove[d.id]).length})` });
    groups++;
    if (collapsed) continue;
    pushDocs(ownAdds, ownDocs, false);
    if (isMulti) {
      goals.forEach((x, i) => {
        const pid = goalParentId(effort.id, x.key);
        const gAdds = filteredEffortAdds.filter(parentIs(pid));
        const gDocs = filteredEffortDocs.filter(parentIs(pid));
        rows.push({ group: true, label: `${effort.name} › Goal ${i + 1} (${gAdds.length + gDocs.filter((d) => !draft.remove[d.id]).length})` });
        pushDocs(gAdds, gDocs, false);
      });
    }
  }

  // bulk move of the selected unassigned documents. The bar is always there while there is something to
  // select (its controls disabled until a box is ticked): one that appeared on the first tick would push
  // the whole table down and make every row jump under the pointer.
  if (unassignedCount > 0 && activeEfforts.length > 0 && hasEfforts) {
    const none = S.registrySel.size === 0;
    const bar = el("div", "bulk-move-bar");
    bar.append(el("span", "muted", none ? "Tick documents to move them together · Move to " : `${S.registrySel.size} selected · Move to `));
    const moveF = field({ kind: "select", options: [], ariaLabel: "Move selected documents to" });
    const moveSel = moveF.input;
    const moveOpts = parentOptions(activeEfforts, "");
    fillParentSelect(moveSel, moveOpts, moveOpts.length ? moveOpts[0].value : "");
    bar.append(moveF);
    const applyBtn = button({ label: "Apply", variant: "primary", onClick: () => {
      const targetEffortId = moveSel.value;
      if (!targetEffortId) return;
      for (const docId of S.registrySel) {
        const doc = (g.documents || []).find((d) => d.id === docId) || draft.add[docId] || draft.edit[docId];
        if (doc) draftUpsert(g.slug, { ...doc, parentId: targetEffortId }, !!draft.add[docId]);
      }
      S.registrySel.clear();
      renderGraph();
    } });
    const clearBtn = button({ label: "Clear", variant: "ghost", onClick: () => { S.registrySel.clear(); renderRegistryRows(g); } });
    moveSel.disabled = applyBtn.disabled = clearBtn.disabled = none;
    bar.append(applyBtn, clearBtn);
    box.append(bar);
  }

  if (rows.length) box.append(table({ columns: docColumns(g, ctx), rows, variant: "standard", className: "registry-table" }));

  if (!q && !hasEfforts && !(g.documents || []).length && !Object.keys(draft.add).length && !isEditorOpen) {
    box.append(el("div", "empty-state", "No documents mapped yet — Add one or Map from Discovery."));
  }
  if (!q && groups === 0 && hasEfforts) {
    const hiddenCount = Object.values(effMap).filter((e) => e.hidden && e._status !== "remove").length;
    if (hiddenCount > 0) {
      box.append(el("div", "empty-state", `${hiddenCount} work item${hiddenCount === 1 ? " is" : "s are"} hidden — open Hidden (${hiddenCount}) above to view.`));
    }
  }
  if (q && groups === 0) box.append(el("div", "empty-state", "No documents match."));
}

// A Work item's own documents (and, for a multi-goal Work item, each goal's), with the same per-document
// controls as the Registry table: open, move to another Work item, edit, remove, undo. Shown inside the
// expanded Work item card and under its editor, so the documents assigned to a Work item are managed where
// the Work item is.
function workItemDocs(g, effort) {
  const draft = draftFor(g.slug);
  const effMap = effortMapFor(g);
  // a hidden Work item is a choice for its own documents only, so that their selector shows where they are
  const activeEfforts = Object.values(effMap).filter((e) => e._status !== "remove" && (!e.hidden || e.id === effort.id))
    .sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  const ctx = { draft, pending: pendingDocIds(g.slug), activeEfforts, modal: true };
  const goals = goalList(effort);
  const parentIs = (key) => (d) => effectiveParentId(d.parentId, effMap) === key;
  const rows = [];
  const pushFor = (key) => {
    for (const doc of Object.values(draft.add).filter(parentIs(key))) rows.push({ doc, status: "add", isUnassigned: false, id: doc.id });
    for (const doc of (g.documents || []).filter(parentIs(key))) {
      const removed = !!draft.remove[doc.id], edited = draft.edit[doc.id];
      rows.push({ doc: edited || doc, status: removed ? "remove" : (edited ? "edit" : "mapped"), isUnassigned: false, id: doc.id });
    }
  };
  pushFor(effort.id);
  if (goals.length >= 2) {
    goals.forEach((x, i) => { rows.push({ group: true, label: `Goal ${i + 1}` }); pushFor(goalParentId(effort.id, x.key)); });
  }
  const wrap = el("div", "work-item-docs");
  const shown = rows.filter((r) => !r.group).length;
  wrap.append(el("div", "work-item-docs-head", `Documents (${shown})`));
  if (!shown) wrap.append(el("div", "muted", "No documents assigned yet. Move one here from the Registry below, or map one from Discovery."));
  else wrap.append(table({ columns: docColumns(g, ctx), rows, variant: "standard", className: "registry-table work-item-doc-table" }));
  return wrap;
}

// F5 of the console usability audit: the registry used to be a flex column of variable-height blocks with
// no shared column edges. It is a table now (components/table.js): name, description, date, actions.
function nameCell(g, r, ctx) {
  const { doc, status } = r;
  const isPending = ctx.pending.has(doc.id);
  const cell = el("div", "rrow-name");
  if (r.isUnassigned && !isPending && status !== "remove") {
    const cb = el("input"); cb.type = "checkbox";
    cb.setAttribute("aria-label", `Select ${doc.name}`);
    cb.checked = S.registrySel.has(doc.id);
    cb.onchange = () => {
      if (cb.checked) S.registrySel.add(doc.id);
      else S.registrySel.delete(doc.id);
      renderRegistryRows(g);
    };
    cell.append(cb);
  }
  const contentWrap = el("span", "rrow-name-content");
  contentWrap.append(el("span", "rrow-name-text" + (status === "remove" ? " struck" : ""), doc.name));
  const badge = { add: "Pending add", edit: "Pending edit", remove: "Pending remove" }[status];
  if (badge) contentWrap.append(chip({ label: badge, tone: "pending" }));
  if (isPending) contentWrap.append(chip({ label: "Awaiting review", tone: "pending" }));
  cell.append(contentWrap);
  return cell;
}

function descCell(doc) {
  const cell = el("div", "rrow-desc");
  if (doc.description) cell.append(el("div", "registry-desc muted", doc.description));
  if (doc.keywords) {
    const tags = el("div", "doc-tags");
    doc.keywords.split(",").forEach((t) => {
      const c = t.trim(); if (c) tags.append(el("span", "tag-chip muted", c));
    });
    cell.append(tags);
  }
  return cell;
}

function actionsCell(g, r, ctx) {
  const { doc, status } = r;
  const isPending = ctx.pending.has(doc.id);
  const cell = el("div", "ui-table__actions rrow-actions");
  if (doc.webUrl) {
    const openLink = el("a", "staged-link", "Open");
    openLink.target = "_blank"; openLink.rel = "noopener"; openLink.href = doc.webUrl;
    cell.append(openLink);
  }

  if (ctx.activeEfforts && ctx.activeEfforts.length > 0 && status !== "remove" && !isPending) {
    const moveF = field({ kind: "select", options: [], ariaLabel: "Move document to" });
    const moveSel = moveF.input;
    moveSel.title = "Move document to effort";
    const byId = Object.fromEntries(ctx.activeEfforts.map((e) => [e.id, e]));
    fillParentSelect(moveSel, parentOptions(ctx.activeEfforts, "Unassigned"), effectiveParentId(doc.parentId, byId));
    moveSel.onchange = () => {
      draftUpsert(g.slug, { ...doc, parentId: moveSel.value }, status === "add");
      renderGraph();
    };
    cell.append(moveF);
  }

  if (status === "remove" || status === "add" || status === "edit") {
    cell.append(button({ label: "Undo", variant: "ghost", onClick: () => { draftUndo(g.slug, doc.id); renderGraph(); } }));
  }
  if (status !== "remove" && !isPending) {
    const edit = button({ label: "Edit", variant: "ghost", onClick: () => {
      S.openEditor = { where: "registry", lockId: true, kind: "doc",
                     from: cell.closest(".hidden-work-panel") ? ".hidden-work-panel" : ctx.modal ? ".work-item-cards" : ".registry-rows",
                     vals: { id: doc.id, name: doc.name,
                             description: doc.description || "", dateModified: doc.dateModified,
                             keywords: doc.keywords || "", parentId: doc.parentId || "",
                             type: doc.type || "" } };
      // inside a Work item card there is no row to open the editor under: it opens in a dialog, as + Doc does
      if (ctx.modal) { S.openEditor.modal = true; openEditorModal("Edit document", () => editorCard()); }
      else renderRegistryRows(g);
    } });
    edit.dataset.edit = `doc:${doc.id}`;
    cell.append(edit);
    if (status !== "add") {   // a draft add is undone, not removed — it isn't in the registry yet
      const rm = button({ label: "Remove", variant: "danger", onClick: () => { draftRemove(g.slug, doc); renderGraph(); } });
      rm.title = "Schedule this mapping for removal from the registry";
      cell.append(rm);
    }
  }
  return cell;
}

// One inline editor for a document: manual add, staged "Tweak & map", or editing a mapped doc.
// Inputs are local until Apply, so typing never triggers a re-render (focus-safe).
function editorCard() {
  const g = (S.STATE.graphs || []).find((x) => x.slug === S.graphSlug);
  const card = el("div", "inline-editor");
  const vals = S.openEditor.vals;
  const inputs = {};
  const textField = (key, label, ph, type, readonly) => {
    const wrap = el("div", "graph-field");
    wrap.append(el("label", "", label));
    const inp = el("input");
    inp.type = type || "text"; inp.value = vals[key] || "";
    if (ph) inp.placeholder = ph;
    if (readonly) { inp.readOnly = true; inp.classList.add("ro"); }
    if (type === "date") inp.classList.add("date");
    wrap.append(inp); card.append(wrap); inputs[key] = inp;
    return inp;
  };
  textField("id", "Document ID", "1AbC…xyz", "text", S.openEditor.lockId);
  textField("name", "Title", "Forecast UI Spec");
  textField("description", "Description", "one-line summary");
  textField("dateModified", "Modified", "", "date");
  textField("keywords", "Tags", "strategy, Q4, draft");
  // Type dropdown over the supported kinds (a new document arrives preset to "document").
  // An existing entry keeps what it has: an untyped one offers "(unset)" rather than being
  // silently typed on edit, and a kind a store reported outside the list stays selectable.
  {
    const wrap = el("div", "graph-field");
    wrap.append(el("label", "", "Type"));
    const selF = field({ kind: "select", options: [], ariaLabel: "Type" });
    const sel = selF.input;
    const cur = vals.type || "";
    const kinds = [...(S.STATE.known_doc_types || ["document"])];
    if (cur && !kinds.includes(cur)) kinds.push(cur);
    if (!cur) kinds.unshift("");
    for (const k of kinds) {
      const opt = el("option"); opt.value = k; opt.textContent = k || "(unset)";
      if (k === cur) opt.selected = true;
      sel.append(opt);
    }
    wrap.append(selF); card.append(wrap); inputs.type = sel;
  }

  // Parent effort dropdown
  const draft = draftFor(g.slug);
  const effMap = {};
  for (const e of (g.efforts || [])) effMap[e.id] = e;
  for (const e of Object.values(draft.effortAdd)) effMap[e.id] = e;
  for (const e of Object.values(draft.effortEdit)) effMap[e.id] = { ...effMap[e.id], ...e };
  for (const id of Object.keys(draft.effortRemove)) delete effMap[id];
  const effortList = Object.values(effMap).sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  if (effortList.length) {
    const wrap = el("div", "graph-field");
    wrap.append(el("label", "", "Parent"));
    const selF = field({ kind: "select", options: [], ariaLabel: "Parent" });
    const sel = selF.input;
    fillParentSelect(sel, parentOptions(effortList, "Project root"),
                     effectiveParentId(vals.parentId, effMap));
    wrap.append(selF); card.append(wrap); inputs.parentId = sel;
  }

  // Offered only when the identity peek (openTweak) found an Implemented Document fragment
  // naming an effort that exists here. Unticked by default: mapping a document alone never
  // changes an effort's status.
  let markDone = null;
  if (vals.implementedFor && effMap[vals.implementedFor]) {
    const wrap = el("div", "graph-field");
    markDone = el("input"); markDone.type = "checkbox";
    const lbl = el("label", "target-check");
    lbl.append(markDone, document.createTextNode(
      " Mark effort as Done with this Implemented Document"));
    wrap.append(lbl); card.append(wrap);
  }

  inputs.name.focus();

  const actions = el("div", "inline-actions");
  const apply = button({ label: "Apply", variant: "primary" });
  apply.onclick = () => {
    const doc = { id: inputs.id.value.trim(), name: inputs.name.value.trim(),
                  description: inputs.description.value.trim(),
                  dateModified: inputs.dateModified.value.trim(),
                  keywords: inputs.keywords.value.trim(),
                  type: inputs.type.value.trim(),
                  parentId: inputs.parentId ? inputs.parentId.value : "" };
    if (!doc.id || !doc.name || !doc.dateModified) {
      toast("Document ID, Title, and Modified are required."); return;
    }
    if (isImageKind(doc.type) && !doc.description) {
      toast("An image needs a description: it is the only text a harness can match it on.");
      return;
    }
    const isAdd = !g.documents.some((d) => d.id === doc.id);
    draftUpsert(g.slug, doc, isAdd);
    if (markDone && markDone.checked) {
      const eff = effMap[vals.implementedFor];
      const effIsAdd = !g.efforts.some((e) => e.id === eff.id);
      const { _status, ...base } = eff;
      effortDraftUpsert(g.slug, { ...base, status: "done", evaluation: doc.id }, effIsAdd);
    }
    leaveEditor(doc.id);
  };
  const cancel = button({ label: "Cancel", variant: "secondary" });
  cancel.onclick = () => leaveEditor(vals.id);
  actions.append(cancel, apply);
  card.append(actions);        // Cancel, then Apply: the editor's last row, below its last field
  bindEnterToApply(inputs, apply);
  scrollCardIntoView(card);
  return card;
}

// The card isn't in the DOM yet when built — the caller appends it synchronously right
// after this returns, so a 0ms timeout runs just after that append lands. Softens the
// layout shift an in-place row-replacement editor causes (no reachability hunt after).
function scrollCardIntoView(card) {
  setTimeout(() => card.scrollIntoView({ block: "nearest", behavior: "smooth" }), 0);
}

// Enter in a single-line field editor submits the card's non-destructive Apply action —
// never a registry write, so binding the most reflexive keystroke here is safe (contrast
// the inbox Reason field, which deliberately does NOT bind Enter to Accept).
function bindEnterToApply(inputs, apply) {
  for (const inp of Object.values(inputs)) {
    // Bind only real HTML elements, skipping groups or non-HTMLElement values.
    if (!(inp instanceof HTMLElement)) continue;
    if (inp.tagName === "SELECT" || inp.tagName === "TEXTAREA") continue;
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); apply.click(); }
    });
  }
}

export { bindEnterToApply, buildRegistryPane, closeEditorModal, editorCard, leaveEditor, openEditorModal, renderRegistryRows, scrollCardIntoView, workItemDocs };
