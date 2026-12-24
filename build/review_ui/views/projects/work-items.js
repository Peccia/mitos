import { button } from "../../components/button.js";
import { card } from "../../components/card.js";
import { chip } from "../../components/chip.js";
import { openSlideOver } from "../../components/slide-over.js";
import { toast } from "../../components/toast.js";
import { copyText, el } from "../../core/dom.js";
import { S, LS, store } from "../../core/state.js";
import { renderStagedRows, stagedDoc } from "./discovery.js";
import { bindEnterToApply, leaveEditor, openEditorModal, scrollCardIntoView, workItemDocs } from "./documents.js";
import { draftFor, effortDraftRemove, effortDraftUndo, effortDraftUpsert } from "./drafts.js";
import { renderGraph } from "./list.js";

// ── Work item goals ───────────────────────────────────────────────────────────
// A Work item holds one goal (`goal`) or a list of two or more (`goals: [{key, text}]`, key
// hidden and stable, the displayed number being the rank by key). A document can be parented to a
// goal: its parentId is "<effort-id>/goal/<key>".
function goalParentId(effortId, key) { return `${effortId}/goal/${key}`; }

// The goal list of a Work item, in key order — [] below two goals (a single goal lives in `goal`).
function goalList(effort) {
  const goals = (effort && effort.goals) || [];
  return goals.length >= 2 ? [...goals].sort((a, b) => a.key - b.key) : [];
}

// The effective efforts of a project — registry plus draft adds/edits, a pending removal marked
// `_status: "remove"` — keyed by id. Every view of "what the server will hold" starts here.
function effortMapFor(g) {
  const draft = draftFor(g.slug);
  const effMap = {};
  for (const e of (g.efforts || [])) effMap[e.id] = { ...e };
  for (const e of Object.values(draft.effortAdd)) effMap[e.id] = { ...e, _status: "add" };
  for (const e of Object.values(draft.effortEdit)) effMap[e.id] = { ...effMap[e.id], ...e, _status: "edit" };
  for (const id of Object.keys(draft.effortRemove)) {
    if (effMap[id]) effMap[id] = { ...effMap[id], _status: "remove" };
  }
  return effMap;
}

// DISPLAY ONLY: where the server will put a document whose parent is a goal. A goal that the
// draft removes (or a Work item that drops below two goals) sends its documents to the Work
// item on accept, so the KG tab shows them there now instead of losing them until then. Never
// used for nextGoalKey (it needs the raw parent) or for what the draft stores.
function effectiveParentId(parentId, effortsById) {
  const m = /^(.+)\/goal\/(\d+)$/.exec(parentId || "");
  if (!m) return parentId || "";
  const effort = effortsById[m[1]];
  if (!effort) return parentId;
  return goalList(effort).some((x) => x.key === Number(m[2])) ? parentId : m[1];
}

// Parent choices for a document: the root, each Work item, and each goal of a multi-goal Work
// item as "<Work> › Goal n" (hover shows the goal's text). A falsy rootLabel omits the root.
function parentOptions(efforts, rootLabel) {
  const out = rootLabel ? [{ value: "", label: rootLabel, title: "" }] : [];
  for (const e of efforts) {
    out.push({ value: e.id, label: e.name, title: "" });
    goalList(e).forEach((x, i) => out.push({
      value: goalParentId(e.id, x.key), label: `${e.name} › Goal ${i + 1}`, title: x.text }));
  }
  return out;
}

// The key a new goal of `effortId` takes: one past the highest key seen anywhere it could still
// matter — the accepted goals, the editor's goals, and every document (registry, draft add, draft
// edit) whose RAW parent names a goal of this Work item. Reusing a removed goal's key inside one
// draft would silently hand that goal's documents to the new goal.
function nextGoalKey(g, effortId, goals) {
  let max = 0;
  const see = (k) => { if (Number.isInteger(k) && k > max) max = k; };
  const accepted = (g.efforts || []).find((e) => e.id === effortId);
  for (const x of (accepted && accepted.goals) || []) see(x.key);
  for (const x of goals || []) see(x.key);
  if (effortId) {
    const prefix = effortId + "/goal/";
    const draft = draftFor(g.slug);
    for (const d of [...(g.documents || []), ...Object.values(draft.add), ...Object.values(draft.edit)]) {
      if ((d.parentId || "").startsWith(prefix)) see(Number((d.parentId || "").slice(prefix.length)));
    }
  }
  return max + 1;
}

// Fill a <select> from parentOptions(); `selected` is the option value to preselect.
function fillParentSelect(sel, options, selected) {
  for (const o of options) {
    const opt = el("option", "", o.label);
    opt.value = o.value;
    if (o.title) opt.title = o.title;
    sel.append(opt);
  }
  sel.value = selected || "";
}

function hiddenEffortsFor(g) {
  const effMap = effortMapFor(g);
  return Object.values(effMap).filter((e) => e.hidden)
    .sort((a, b) => (a.name || "").localeCompare(b.name || ""));
}

// ── Work items: a heading with Hidden (n) and + Work, then one card per Work item ─────────────
function buildWorkItemsSection(g) {
  const sec = el("section", "work-items");
  const head = el("div", "pane-head work-items-head");
  head.append(el("h2", "pane-head-title", "Work items"));
  const hiddenCount = hiddenEffortsFor(g).length;
  const toggleHiddenBtn = button({ label: `Hidden (${hiddenCount})`, variant: "ghost",
    className: "hidden-toggle-btn" + (S.hiddenDrawerOpen ? " active" : "") });
  toggleHiddenBtn.title = S.hiddenDrawerOpen ? "Close hidden work items drawer" : "View and manage hidden work items";
  toggleHiddenBtn.onclick = () => {
    if (S.hiddenDrawerOpen) closeHiddenDrawer();
    else openHiddenDrawer(g);
  };
  const addEffortBtn = button({ label: "+ Work", variant: "ghost", className: "add-work-btn", title: "Add a new effort grouping to this project" });
  addEffortBtn.onclick = () => {
    S.openEditor = { where: "registry", lockId: false, kind: "effort", modal: true, from: ".add-work-btn",
                   vals: { id: "", name: "", description: "", keywords: "", goals: [], hidden: false } };
    openEditorModal("New Work item", () => effortEditorCard(g));
  };
  head.append(toggleHiddenBtn, addEffortBtn);
  sec.append(head, el("div", "work-item-cards"));
  setTimeout(() => renderWorkItemCards(g), 0);
  return sec;
}

// ▸ and the name of a Work item, for its card and for the Hidden panel: a click on either opens or closes the
// item. `key` is its flag in S.collapsed (`false` = open) and `redraw` draws the list anew; ▸ is the control
// for the keyboard, says whether the item is open, and has the focus again afterwards.
function itemName(id, name, { key, open, redraw, root, className = "" }) {
  const toggle = () => {
    S.collapsed[key] = open;
    store.set(LS.collapsed, S.collapsed);
    redraw();
    const again = document.querySelector(`${root} .effort-caret[data-effort="${CSS.escape(id)}"]`);
    if (again) again.focus({ preventScroll: true });
  };
  const box = el("div", "work-item-name");
  const caret = button({ variant: "icon", icon: open ? "▾" : "▸", title: open ? "Collapse effort" : "Expand effort", className: "effort-caret", onClick: toggle });
  caret.setAttribute("aria-expanded", String(open));
  caret.dataset.effort = id;
  const label = el("span", className, name);
  label.addEventListener("click", toggle);
  box.append(caret, label);
  return box;
}

// What an open Work item shows below its description: its goals, its Implemented Document and its documents.
function itemDetails(g, effort) {
  const out = [];
  const goals = goalList(effort);
  if (goals.length) {
    const goalEl = el("div", "effort-goal");
    goalEl.append(el("strong", "", "Goals:"));
    const ol = el("ol", "effort-goal-list");
    for (const x of goals) ol.append(el("li", "", x.text));
    goalEl.append(ol);
    out.push(goalEl);
  } else if (effort.goal) {
    const goalEl = el("div", "effort-goal");
    goalEl.append(el("strong", "", "Goal: "), document.createTextNode(effort.goal));
    out.push(goalEl);
  }
  if (effort.status === "done" && effort.evaluation) {
    const evalEl = el("div", "effort-evaluation");
    evalEl.append(el("span", "muted", "Implemented Document: "), el("code", "", effort.evaluation));
    out.push(evalEl);
  }
  out.push(workItemDocs(g, effort));
  return out;
}

// One Work item as a card: name, id chip (a click copies the id), description, the numbered goals,
// its badges, document count, Implemented Document, and Undo / Hide / Edit / Remove. Edit turns the
// card into the Work item's editor in place (the other cards stay where they were).
function renderWorkItemCards(g) {
  const box = document.querySelector("#graph-workspace .work-item-cards");
  if (!box) return;
  box.replaceChildren();
  const draft = draftFor(g.slug);
  const effMap = effortMapFor(g);
  const q = (S.registryFilter || "").trim().toLowerCase();
  const isEffortEditor = S.openEditor && S.openEditor.where === "registry" && S.openEditor.kind === "effort" && !S.openEditor.modal;
  let shown = 0;
  for (const effort of Object.values(effMap).sort((a, b) => (a.name || "").localeCompare(b.name || ""))) {
    const status = effort._status || "mapped";
    const beingEdited = isEffortEditor && S.openEditor.vals.id === effort.id;
    // a hidden Work item has no card, except while it is the one being edited (Edit in the Hidden slide-over)
    if (effort.hidden && !beingEdited) continue;
    if (beingEdited) {
      // the editor, then the documents assigned to this Work item, so they stay manageable while it is edited
      const editing = el("div", "work-item-editing");
      editing.append(effortEditorCard(g), workItemDocs(g, effort));
      box.append(editing); shown++; continue;
    }
    // A card is collapsed until the operator expands it (a stored `false` is "expanded"): collapsed, it shows
    // only its title, id, badges, actions and document count; its description and goals show when expanded.
    // (The documents table's own per-effort groups keep their separate `effort:` flag.)
    const collapseKey = `card:${g.slug}:${effort.id}`;
    const collapsed = S.collapsed[collapseKey] !== false;

    const title = el("div", "work-item-title");
    title.append(itemName(effort.id, effort.name, { key: collapseKey, open: !collapsed, root: ".work-item-cards",
      redraw: () => renderWorkItemCards(g), className: "effort-name" + (status === "remove" ? " struck" : "") }),
      chip({ label: effort.id, id: true, title: `Copy the id ${effort.id}`,
        onClick: () => copyText(effort.id, effort.id, `Copied ${effort.id}`) }));
    if (effort.status === "done") {
      const done = el("span", "badge badge-done", "Done");
      done.title = effort.evaluation ? "Completed against Implemented Document " + effort.evaluation : "Marked Done";
      title.append(done);
    }
    if (effort.hidden) {
      const badge = el("span", "badge", "hidden");
      badge.title = "Kept out of deployed AGENTS.md — the effort and its documents remain in the graph.";
      title.append(badge);
    }
    if (status !== "mapped") {
      title.append(el("span", "badge draft", { add: "Pending add", edit: "Pending edit", remove: "Pending remove" }[status]));
    }

    const actions = [];
    if (status === "add" || status === "edit" || status === "remove") {
      actions.push(button({ label: "Undo", variant: "ghost", onClick: () => { effortDraftUndo(g.slug, effort.id); renderGraph(); } }));
    }
    if (status !== "remove") {
      const visBtn = button({ label: effort.hidden ? "Unhide" : "Hide", variant: "ghost" });
      visBtn.title = effort.hidden ? "Restore to deployed AGENTS.md" : "Hide from deployed AGENTS.md";
      visBtn.onclick = () => {
        const willHide = !effort.hidden;
        effortDraftUpsert(g.slug, { ...effort, hidden: willHide }, status === "add");
        toast(willHide ? `Moved "${effort.name}" to Hidden work items.` : `Restored "${effort.name}" to main document list.`);
        renderGraph();
      };
      actions.push(visBtn);
      const editBtn = button({ label: "Edit", variant: "ghost", onClick: () => {
        S.openEditor = { where: "registry", lockId: true, kind: "effort", from: ".work-item-cards",
                       vals: { id: effort.id, name: effort.name, description: effort.description || "",
                               keywords: effort.keywords || "", goal: effort.goal || "", goals: effort.goals || [],
                               hidden: !!effort.hidden, status: effort.status || "", evaluation: effort.evaluation || "" } };
        renderWorkItemCards(g);
      } });
      editBtn.dataset.edit = `effort:${effort.id}`;
      actions.push(editBtn);
      if (status !== "add") {
        const rm = button({ label: "Remove", variant: "danger" });
        rm.title = "Schedule this effort for removal (its documents reset to Project root)";
        rm.onclick = () => { effortDraftRemove(g.slug, effort); renderGraph(); };
        actions.push(rm);
      }
    }

    const body = [];
    if (!collapsed && effort.description) body.push(el("div", "effort-desc muted", effort.description));
    const goalIds = new Set(goalList(effort).map((x) => goalParentId(effort.id, x.key)));
    const belongs = (d) => { const p = effectiveParentId(d.parentId, effMap); return p === effort.id || goalIds.has(p); };
    const totalDocs = Object.values(draft.add).filter(belongs).length
      + (g.documents || []).filter(belongs).filter((d) => !draft.remove[d.id]).length;
    // collapsed: just the count beside the title; expanded: the goals and the documents, manageable in place
    if (collapsed) title.append(el("span", "muted work-item-count", `${totalDocs} doc${totalDocs === 1 ? "" : "s"}`));
    else body.push(...itemDetails(g, effort));

    if (q && !(effort.name || "").toLowerCase().includes(q) && !totalDocs) continue;
    box.append(card({ variant: "action", title, actions, body, className: "work-item-card" + (status === "remove" ? " effort-remove" : "") }));
    shown++;
  }
  if (!shown) box.append(el("div", "empty-state muted", "No work items yet — add one with + Work."));
}

// The Hidden Work Items slide-over: each hidden Work item with its description and Undo, Unhide, Edit,
// Remove. ▸ or the name opens its goals and documents here, with a flag of the panel's own, so nothing is
// unhidden and the list behind stays as it is. Edit closes it and opens that item's editor card in the list (a hidden Work item has a card
// only while it is being edited), scrolled into view.
let hiddenPanel = null;
function openHiddenDrawer(g) {
  S.hiddenDrawerOpen = true;
  if (hiddenPanel) { renderHiddenDrawer(g); return; }
  hiddenPanel = openSlideOver({ title: "Hidden Work Items", dim: true, className: "hidden-work-panel",
    onClose: () => { hiddenPanel = null; S.hiddenDrawerOpen = false; const btn = document.querySelector(".hidden-toggle-btn"); if (btn) btn.classList.remove("active"); } });
  renderHiddenDrawer(g);
  const btn = document.querySelector(".hidden-toggle-btn");
  if (btn) btn.classList.add("active");
}

function closeHiddenDrawer() {
  S.hiddenDrawerOpen = false;
  if (hiddenPanel) { const p = hiddenPanel; hiddenPanel = null; p.close("closed"); }
}

function renderHiddenDrawer(g) {
  if (!hiddenPanel) return;
  const body = hiddenPanel.content;
  body.replaceChildren();

  const hiddenEfforts = hiddenEffortsFor(g);
  if (!hiddenEfforts.length) {
    body.append(el("div", "hidden-drawer-empty", "No hidden work items in this project."));
    return;
  }

  for (const effort of hiddenEfforts) {
    const isRemoved = effort._status === "remove";
    const actions = [];
    if (effort._status === "add" || effort._status === "edit" || effort._status === "remove") {
      actions.push(button({ label: "Undo", variant: "ghost", onClick: () => { effortDraftUndo(g.slug, effort.id); renderGraph(); } }));
    }
    if (!isRemoved) {
      const unhideBtn = button({ label: "Unhide", variant: "ghost" });
      unhideBtn.title = "Restore to main document list and deployed AGENTS.md";
      unhideBtn.onclick = () => {
        effortDraftUpsert(g.slug, { ...effort, hidden: false }, effort._status === "add");
        toast(`Restored "${effort.name}" to main document list.`);
        renderGraph();
      };
      actions.push(unhideBtn);

      const editBtn = button({ label: "Edit", variant: "ghost" });
      editBtn.title = "Edit this effort in the main registry view";
      editBtn.onclick = () => {
        S.openEditor = {
          where: "registry", lockId: true, kind: "effort", from: ".hidden-toggle-btn",
          vals: { id: effort.id, name: effort.name, description: effort.description || "", keywords: effort.keywords || "",
                  goal: effort.goal || "", goals: effort.goals || [], status: effort.status || "",
                  evaluation: effort.evaluation || "", hidden: !!effort.hidden },
        };
        closeHiddenDrawer();
        renderGraph();
      };
      actions.push(editBtn);

      if (effort._status !== "add") {
        const rmBtn = button({ label: "Remove", variant: "danger" });
        rmBtn.title = "Schedule this effort for removal";
        rmBtn.onclick = () => { effortDraftRemove(g.slug, effort); renderGraph(); };
        actions.push(rmBtn);
      }
    }
    const openKey = `hidden:${g.slug}:${effort.id}`;
    const open = S.collapsed[openKey] === false;
    const label = effort._status && effort._status !== "mapped"
      ? { add: "Pending add", edit: "Pending edit", remove: "Pending remove" }[effort._status] : "";
    const titleRow = el("div", "work-item-title");
    titleRow.append(itemName(effort.id, effort.name, { key: openKey, open, root: ".hidden-work-panel",
      redraw: () => renderHiddenDrawer(g), className: "hidden-effort-name" + (isRemoved ? " struck" : "") }));
    if (label) titleRow.append(el("span", "badge draft", label));
    const cardBody = [];
    if (effort.description) cardBody.push(el("div", "hidden-effort-desc", effort.description));
    if (open) cardBody.push(...itemDetails(g, effort));
    body.append(card({ variant: "action", title: titleRow, actions, body: cardBody, className: "hidden-effort-card" + (isRemoved ? " struck" : "") }));
  }
}

// Inline editor for adding or editing an effort.
function effortEditorCard(g) {
  const card = el("div", "inline-editor");
  const vals = S.openEditor.vals;
  const inputs = {};
  const field = (key, label, ph, readonly) => {
    const wrap = el("div", "graph-field");
    wrap.append(el("label", "", label));
    const inp = el("input");
    inp.type = "text"; inp.value = vals[key] || "";
    if (ph) inp.placeholder = ph;
    if (readonly) { inp.readOnly = true; inp.classList.add("ro"); }
    wrap.append(inp); card.append(wrap); inputs[key] = inp;
    return inp;
  };
  field("id", "Effort ID (slug)", "auth-rework", S.openEditor.lockId);
  field("name", "Name", "Auth Rework");
  field("description", "Description", "short summary (optional)");
  field("keywords", "Also known as", "comma-separated aliases");

  // Goal — free-text outcome statement, often a paragraph or two, so a textarea rather than the
  // single-line inputs above. One goal is today's box; "+ Goal" breaks it out into a list of goals,
  // each just its text. The area keeps its own state and re-renders only itself, so the other
  // inputs keep their focus and half-typed text.
  let goals = (vals.goals || []).length >= 2
    ? vals.goals.map((x) => ({ key: x.key, text: x.text })) : [];
  let singleText = vals.goal || "";
  let areas = [];           // the list-mode textareas, in goal order
  let singleArea = null;
  const goalWrap = el("div", "graph-field goal-area");
  card.append(goalWrap);
  const syncGoalText = () => {
    if (goals.length) goals.forEach((x, i) => { if (areas[i]) x.text = areas[i].value; });
    else if (singleArea) singleText = singleArea.value;
  };
  const addGoalBtn = (title) => {
    const b = button({ label: "+ Goal", variant: "ghost", className: "goal-add" });
    b.type = "button"; b.title = title;
    return b;
  };
  // `focusAt`: index of the list textarea to focus, or -1 for the single Goal textarea.
  const renderGoalArea = (focusAt) => {
    goalWrap.replaceChildren();
    areas = []; singleArea = null;
    if (!goals.length) {
      const head = el("div", "goal-label-row");
      head.append(el("label", "", "Goal"));
      const add = addGoalBtn("Break this goal out into a list of goals");
      add.onclick = () => {
        syncGoalText();
        const k = nextGoalKey(g, vals.id, []);
        goals = [{ key: k, text: singleText }, { key: k + 1, text: "" }];
        renderGoalArea(1);
      };
      head.append(add);
      singleArea = el("textarea");
      singleArea.value = singleText;
      singleArea.placeholder = "what done looks like (optional)";
      singleArea.rows = 3;
      singleArea.setAttribute("aria-label", "Goal");
      goalWrap.append(head, singleArea);
      if (focusAt === -1) singleArea.focus();
      return;
    }
    goalWrap.append(el("label", "", "Goals"));
    const list = el("div", "goal-edit-list");
    goals.forEach((x, i) => {
      const row = el("div", "goal-edit-row");
      row.append(el("span", "goal-edit-num", `${i + 1}.`));
      const area = el("textarea");
      area.value = x.text;
      area.rows = 2;
      area.placeholder = "what done looks like";
      area.setAttribute("aria-label", `Goal ${i + 1}`);
      areas.push(area);
      const rm = button({ label: "×", variant: "danger", className: "goal-remove" });
      rm.type = "button";
      rm.setAttribute("aria-label", `Remove goal ${i + 1}`);
      rm.title = `Remove goal ${i + 1}; its documents return to the Work item`;
      rm.onclick = () => {
        syncGoalText();
        goals.splice(i, 1);
        if (goals.length === 1) {          // back to one goal: today's single box, no number
          singleText = goals[0].text; goals = [];
          renderGoalArea(-1);
        } else {
          renderGoalArea(i < goals.length ? i : i - 1);
        }
      };
      row.append(area, rm);
      list.append(row);
    });
    goalWrap.append(list);
    const add = addGoalBtn("Add another goal");
    add.onclick = () => {
      syncGoalText();
      goals.push({ key: nextGoalKey(g, vals.id, goals), text: "" });
      renderGoalArea(goals.length - 1);
    };
    goalWrap.append(add);
    if (focusAt != null && focusAt >= 0 && areas[focusAt]) areas[focusAt].focus();
  };
  renderGoalArea(null);

  // Hidden — keeps this effort and its documents out of deployed context (AGENTS.md,
  // CLAUDE.md) without touching the graph, which still loads and queries fine.
  const hiddenWrap = el("div", "graph-field");
  const hiddenBox = el("input"); hiddenBox.type = "checkbox"; hiddenBox.checked = !!vals.hidden;
  const hiddenLbl = el("label", "target-check");
  hiddenLbl.append(hiddenBox, document.createTextNode(
    " Hidden — keep out of deployed AGENTS.md"));
  hiddenWrap.append(hiddenLbl); card.append(hiddenWrap);
  inputs.hidden = hiddenBox;

  // Done — the effort's completion state (schema:creativeWorkStatus). Proposing it lands in the
  // Inbox like any edit; the Implemented Document it was completed against must be a document
  // mapped in this project, and needs Done ticked (the server rejects either mismatch).
  const doneWrap = el("div", "graph-field");
  const doneBox = el("input"); doneBox.type = "checkbox"; doneBox.checked = vals.status === "done";
  const doneLbl = el("label", "target-check");
  doneLbl.append(doneBox, document.createTextNode(" Mark as Done"));
  doneWrap.append(doneLbl); card.append(doneWrap);
  inputs.status = doneBox;
  const evalWrap = el("div", "graph-field");
  evalWrap.append(el("label", "", "Implemented Document ID"));
  const evalInp = el("input"); evalInp.type = "text"; evalInp.value = vals.evaluation || "";
  evalInp.placeholder = "document ID in this project (optional)";
  evalWrap.append(evalInp); card.append(evalWrap);
  inputs.evaluation = evalInp;

  inputs.name.focus();

  const actions = el("div", "inline-actions");
  const apply = button({ label: "Apply", variant: "primary" });
  apply.onclick = () => {
    const effort = { id: inputs.id.value.trim().toLowerCase(),
                     name: inputs.name.value.trim(),
                     description: inputs.description.value.trim(),
                     keywords: inputs.keywords ? inputs.keywords.value.trim() : (vals.keywords || ""),
                     goal: "", goals: [],
                     hidden: inputs.hidden.checked,
                     status: inputs.status.checked ? "done" : "",
                     evaluation: inputs.status.checked ? inputs.evaluation.value.trim() : "" };
    syncGoalText();
    if (goals.length) {                     // a list sends its texts and no single goal
      if (goals.some((x) => !x.text.trim())) {
        toast("Each goal needs text — fill it in or remove it."); return;
      }
      effort.goals = goals.map((x) => ({ key: x.key, text: x.text.trim() }));
    } else {
      effort.goal = singleText.trim();
    }
    if (!effort.id || !effort.name) { toast("Effort ID and Name are required."); return; }
    if (!/^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/.test(effort.id)) {
      toast("Effort ID must be lowercase alphanumerics and hyphens, no leading/trailing/consecutive hyphens.");
      return;
    }
    const isAdd = !g.efforts.some((e) => e.id === effort.id);
    effortDraftUpsert(g.slug, effort, isAdd);
    leaveEditor(effort.id);
  };
  const cancel = button({ label: "Cancel", variant: "secondary" });
  cancel.onclick = () => leaveEditor(vals.id);
  actions.append(cancel, apply);
  card.append(actions);        // Cancel, then Apply: the editor's last row, below its last field
  bindEnterToApply(inputs, apply);
  scrollCardIntoView(card);
  return card;
}

async function openTweak(g, d) {
  S.openEditor = { where: "staged", lockId: true, kind: "doc", vals: stagedDoc(d) };
  renderStagedRows(g);
  // Identity-fragment prefill (docs/implemented-document-identity.md): fetched AFTER the
  // editor opens so the map-to-effort flow never blocks on a network round trip — a
  // document with no fragment, or a slow/unreachable store, just leaves the field on
  // "Project root" exactly as it did before this existed.
  try {
    const r = await fetch("/api/graph/peek-identity", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug: g.slug, id: d.id,
                             pool: S.stagedPool === "unassigned" ? "unassigned" : "" }),
    });
    const out = await r.json();
    const effortId = out && out.ok ? (out.effort_id || "") : "";
    // Only apply if this document's editor is still open and untouched — the operator may
    // have cancelled, tweaked another row, or already picked a parent while this was in flight.
    if (effortId && S.openEditor && S.openEditor.where === "staged"
        && S.openEditor.vals && S.openEditor.vals.id === d.id && !S.openEditor.vals.parentId) {
      S.openEditor.vals.parentId = effortId;
      // The fragment names this document an Implemented Document for that effort — offer
      // (never apply) the Done transition. Ticking it stages the effort edit into the SAME
      // draft, so one proposal carries both the mapping and the status change.
      S.openEditor.vals.implementedFor = effortId;
      renderStagedRows(g);
    }
  } catch (e) {
    // no suggestion — the operator maps by hand, exactly as before this existed
  }
}

export { buildWorkItemsSection, closeHiddenDrawer, effectiveParentId, effortEditorCard, effortMapFor, fillParentSelect, goalList, goalParentId, hiddenEffortsFor, openHiddenDrawer, openTweak, parentOptions, renderHiddenDrawer, renderWorkItemCards };
