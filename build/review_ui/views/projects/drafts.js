import { toast } from "../../components/toast.js";
import { refresh } from "../../core/api.js";
import { $ } from "../../core/dom.js";
import { S, LS, store } from "../../core/state.js";
import { repositionOpsDrawer } from "../../shell/ops.js";
import { renderGraph } from "./list.js";
import { effectiveParentId, effortMapFor } from "./work-items.js";

// ── knowledge graph: per-project document mappings (draft → propose → inbox) ──
// A project sidebar (left) drives a two-pane workspace: Discovery (the staged/unassigned
// pool, left) and Registry (the project's mapped documents, right). Adds, edits, and
// removals accumulate in a local, per-project `graphDrafts[slug]` and are submitted as ONE
// kind:graph candidate from the persistent dock — never touching registry/ directly
// (invariant #3). Like the prompt library, the structure renders once and only the dynamic
// sub-parts re-render on a keystroke, so focus and half-typed inputs survive.

function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`
    + `-${String(d.getDate()).padStart(2, "0")}`;
}

// ── draft state (per project, persisted) ──────────────────────────────────────
function draftFor(slug) {
  const d = S.graphDrafts[slug] || (S.graphDrafts[slug] = {});
  d.add = d.add || {}; d.edit = d.edit || {}; d.remove = d.remove || {};
  d.effortAdd = d.effortAdd || {}; d.effortEdit = d.effortEdit || {};
  d.effortRemove = d.effortRemove || {};
  return d;
}
function saveDrafts() { store.set(LS.graphDrafts, S.graphDrafts); }
function draftCounts(slug) {
  const d = draftFor(slug);
  return {
    adds: Object.keys(d.add).length, edits: Object.keys(d.edit).length,
    removes: Object.keys(d.remove).length,
    effortAdds: Object.keys(d.effortAdd).length,
    effortEdits: Object.keys(d.effortEdit).length,
    effortRemoves: Object.keys(d.effortRemove).length,
  };
}
function draftTotal(slug) {
  const c = draftCounts(slug);
  return c.adds + c.edits + c.removes + c.effortAdds + c.effortEdits + c.effortRemoves;
}
// Upsert a doc into the draft. `isAdd` routes it to add (a new mapping) vs edit (an existing
// one); either way a pending removal of the same id is cancelled — you can't both keep and drop.
function draftUpsert(slug, doc, isAdd) {
  const d = draftFor(slug);
  delete d.remove[doc.id];
  delete (isAdd ? d.edit : d.add)[doc.id];   // it can only be one of the two
  (isAdd ? d.add : d.edit)[doc.id] = doc;
  saveDrafts();
}
function draftRemove(slug, doc) {
  const d = draftFor(slug);
  delete d.add[doc.id]; delete d.edit[doc.id];   // removing supersedes a pending add/edit
  d.remove[doc.id] = { id: doc.id, name: doc.name };
  saveDrafts();
}
function draftUndo(slug, id) {
  const d = draftFor(slug);
  delete d.add[id]; delete d.edit[id]; delete d.remove[id];
  saveDrafts();
}
function effortDraftUpsert(slug, effort, isAdd) {
  const d = draftFor(slug);
  delete d.effortRemove[effort.id];
  delete (isAdd ? d.effortEdit : d.effortAdd)[effort.id];
  (isAdd ? d.effortAdd : d.effortEdit)[effort.id] = effort;
  saveDrafts();
}
function effortDraftRemove(slug, effort) {
  const d = draftFor(slug);
  delete d.effortAdd[effort.id]; delete d.effortEdit[effort.id];
  d.effortRemove[effort.id] = { id: effort.id, name: effort.name };
  saveDrafts();
}
function effortDraftUndo(slug, id) {
  const d = draftFor(slug);
  delete d.effortAdd[id]; delete d.effortEdit[id]; delete d.effortRemove[id];
  saveDrafts();
}
function draftClear(slug) {
  delete S.graphDrafts[slug];
  saveDrafts();
}
// Another tab wrote the drafts (each tab writes them back whole): take them over, so this one cannot
// bring back a deleted project's changes or drop what the other tab drafted.
window.addEventListener("storage", (e) => {
  if (e.key !== LS.graphDrafts && e.key !== null) return;
  S.graphDrafts = store.get(LS.graphDrafts, {});
  if (S.STATE) renderGraph();
});

// Document IDs already spoken for in the Inbox: a doc with an in-flight kind:graph candidate
// for this project (upsert OR removal) can't be drafted again until it's accepted/rejected.
function pendingDocIds(slug) {
  const ids = new Set();
  for (const c of (S.STATE && S.STATE.candidates) || []) {
    if (c.kind === "graph" && c.project === slug) {
      for (const id of c.doc_ids || []) ids.add(id);
      for (const id of c.removal_ids || []) ids.add(id);
    }
  }
  return ids;
}

function updateGraphDock() {
  const dock = $("graph-dock");
  if (!dock) return;
  const onGraph = !$("view-graph").hidden;
  const c = S.graphSlug ? draftCounts(S.graphSlug) : { adds: 0, edits: 0, removes: 0 };
  const total = c.adds + c.edits + c.removes + (c.effortAdds || 0) + (c.effortEdits || 0)
    + (c.effortRemoves || 0);
  if (!onGraph || !total) { dock.hidden = true; repositionOpsDrawer(); return; }
  dock.hidden = false;
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const parts = [];
  if (c.adds) parts.push(plural(c.adds, "doc addition"));
  if (c.edits) parts.push(plural(c.edits, "doc edit"));
  if (c.removes) parts.push(plural(c.removes, "doc removal"));
  if (c.effortAdds) parts.push(plural(c.effortAdds, "effort"));
  if (c.effortEdits) parts.push(plural(c.effortEdits, "effort edit"));
  if (c.effortRemoves) parts.push(plural(c.effortRemoves, "effort removal"));
  $("graph-dock-summary").textContent = `${S.graphSlug}: ${parts.join(" · ")}`;
  repositionOpsDrawer();
}

async function proposeGraphDraft(slug = S.graphSlug, reason = null, autoAccept = false) {
  if (!slug) return;
  const d = draftFor(slug);
  // A staged document may name a goal the same draft removes; send where it will land, or the whole
  // proposal is refused. Registry documents the operator never staged are re-homed by the server.
  const pg = (S.STATE.graphs || []).find((x) => x.slug === slug);
  const effMap = pg ? effortMapFor(pg) : {};
  const documents = [...Object.values(d.add), ...Object.values(d.edit)].map((x) => ({
    id: x.id, name: x.name, description: x.description || "",
    dateModified: x.dateModified, keywords: x.keywords || "",
    parentId: effectiveParentId(x.parentId, effMap),
    // absent = preserve server-side, so a draft saved before the Type field can't wipe a kind
    ...("type" in x ? { type: x.type || "" } : {}) }));
  const removals = Object.keys(d.remove);
  const efforts = [...Object.values(d.effortAdd), ...Object.values(d.effortEdit)].map((x) => {
    const item = {
      id: x.id, name: x.name, description: x.description || "",
      goal: x.goal || "",
      hidden: !!x.hidden,
    };
    if ("keywords" in x) item.keywords = x.keywords ?? "";
    // goals is preserve-when-absent server-side too: an older draft without it keeps the goal list.
    if ("goals" in x) item.goals = x.goals || [];
    // Absent keys mean "leave as is" server-side (preserve-when-absent), so a draft that never
    // saw the completion state cannot un-mark a Done effort; an explicit "" clears it.
    if ("status" in x) item.status = x.status ?? "";
    if ("evaluation" in x) item.evaluation = x.evaluation ?? "";
    return item;
  });
  const effortRemovals = Object.keys(d.effortRemove);
  if (!documents.length && !removals.length && !efforts.length && !effortRemovals.length) {
    toast("No changes to propose."); return;
  }
  const reasonText = reason != null ? reason
    : (($("graph-dock-reason") && $("graph-dock-reason").value.trim()) || "");
  try {
    const res = await fetch("/api/graph", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug, documents, removals, efforts, effortRemovals,
                            reason: reasonText }),
    });
    const out = await res.json();
    if (!out.ok) { toast(`Error: ${out.error}`, 5000); return; }
    draftClear(slug);
    if ($("graph-dock-reason")) $("graph-dock-reason").value = "";
    if (!autoAccept) {
      toast(`Proposed → inbox/${out.id}. Review and Accept in the Inbox tab.`, 5000);
      await refresh();
      return;
    }
    // Chain straight to accept — same server-side validation and decisions.jsonl entry
    // as a manual Inbox accept (decide() below), just without the tab hop. Nothing here
    // writes registry/ directly (invariant #3 still holds — propose, then decide, same
    // as a human clicking both buttons in sequence).
    const acc = await fetch("/api/decide", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: out.id, decision: "accept", reason: reasonText }),
    });
    const accOut = await acc.json();
    if (accOut.ok) {
      const routed = (accOut.changed || []).length
        ? ` → registry/${accOut.changed.join(", registry/")}` : "";
      toast(`Proposed and accepted${routed} — review git status, then commit.`, 4200);
    } else {
      // propose succeeded but accept failed (validation, staleness, etc.) — the
      // candidate stays in the inbox exactly like a normal failed accept; nothing lost.
      toast(`Proposed → inbox/${out.id}, but accept failed: ${accOut.error}. `
        + `Review it in the Inbox tab.`, 6500);
    }
    await refresh();
  } catch (err) {
    console.error(err);
    toast(`Failed to propose changes: ${err.message || err}`, 6000);
  }
}

function discardGraphDraft(slug = S.graphSlug, after = renderGraph) {
  if (!slug || !draftTotal(slug)) return;
  draftClear(slug);
  S.openEditor = null;
  toast("Draft discarded.");
  after();
}

export { discardGraphDraft, draftClear, draftFor, draftRemove, draftTotal, draftUndo, draftUpsert, effortDraftRemove, effortDraftUndo, effortDraftUpsert, pendingDocIds, proposeGraphDraft, todayISO, updateGraphDock };
