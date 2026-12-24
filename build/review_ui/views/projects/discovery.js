import { button } from "../../components/button.js";
import { card } from "../../components/card.js";
import { field } from "../../components/field.js";
import { withHelp } from "../../components/help-tip.js";
import { toast } from "../../components/toast.js";
import { copyText, el } from "../../core/dom.js";
import { S } from "../../core/state.js";
import { editorCard } from "./documents.js";
import { draftFor, draftUndo, draftUpsert, pendingDocIds, todayISO } from "./drafts.js";
import { renderGraph } from "./list.js";
import { loadDismissed } from "./recovery.js";
import { openTweak } from "./work-items.js";

function curStagedSel() { return S.stagedSel[S.stagedPool]; }

async function loadStaged(slug) {
  try {
    const r = await fetch("/api/graph/staged?slug=" + encodeURIComponent(slug)
      + (S.stagedPool === "unassigned" ? "&pool=unassigned" : ""));
    S.stagedData = await r.json();
    // no selection clear here — a refetch of the same pool (e.g. after an accept) must
    // not wipe the operator's in-progress checklist (FM3).
    renderGraph();
  } catch (e) {
    // fail silently — discovery pane shows the "run mitos connect --stage" hint
  }
}

// Documents in the staged pool that aren't already mapped into the project graph or
// dismissed into Recovery, plus the subset matching the current filter. Recomputed
// cheaply on each targeted update.
function stagedVisible(g) {
  const mappedIds = new Set((g.documents || []).map((d) => d.id));
  // The shared unassigned pool is drawn from across all projects, so a document already
  // mapped to ANY project (not just the selected one) is spoken for and must not reappear
  // here. Per-project staging keeps the narrower selected-project-only exclusion.
  if (S.stagedData && S.stagedData.is_unassigned) {
    ((S.STATE && S.STATE.graphs) || []).forEach((gr) =>
      (gr.documents || []).forEach((d) => mappedIds.add(d.id)));
  }
  // all_ids, not documents: the Recovery list hides permanently-dismissed rows, but
  // Discovery must still filter their ids out — that's what "permanent" means.
  const dismissedIds = new Set(
    (S.dismissedData && S.dismissedData.slug === g.slug && S.dismissedData.all_ids) || []);
  const all = (S.stagedData.documents || [])
    .filter((d) => !mappedIds.has(d.id) && !dismissedIds.has(d.id));
  const q = S.stagedFilter.trim().toLowerCase();
  const filtered = q
    ? all.filter((d) => (d.name + " " + (d.description || "")).toLowerCase().includes(q))
    : all;
  return { all, filtered };
}

function buildDiscoveryPane(container, g) {
  const head = el("div", "pane-head");
  const toggle = el("div", "pool-toggle");
  for (const [val, label] of [["project", "Staged"], ["unassigned", "Unassigned"]]) {
    const b = button({ label, variant: S.stagedPool === val ? "primary" : "secondary",
      className: "pool-opt" + (S.stagedPool === val ? " active" : "") });
    b.setAttribute("aria-pressed", String(S.stagedPool === val));
    b.onclick = () => {
      if (S.stagedPool === val) return;
      // selection is per-pool (stagedSel[val]) — switching pools must not touch it
      S.stagedPool = val; S.stagedData = null; S.stagedFilter = ""; S.dismissedData = null;
      loadStaged(g.slug);
      loadDismissed(g.slug);
    };
    toggle.append(b);
  }
  head.append(toggle);
  container.append(head);

  // `listings` empty is the "no staging file at all (or nothing left after removing every
  // watch)" case: load_staged answers ok:true with an empty list there, so testing .ok
  // alone would only catch an UNREADABLE file and leave the common never-staged-yet case
  // without guidance.
  if (!S.stagedData || !S.stagedData.ok || S.stagedData.slug !== S.graphSlug
      || !(S.stagedData.listings && S.stagedData.listings.length)) {
    // No listing yet — the first stage of a folder happens in a terminal (it may need an
    // interactive OAuth consent, which has no business behind a web button). Hand over the
    // exact command; every refresh after that is the one-click button in the watched-scopes
    // strip below, once at least one watch exists.
    if (S.stagedData && !S.stagedData.ok && S.stagedData.error) {
      container.append(el("div", "muted pane-hint", S.stagedData.error));
    }
    container.append(stageCommandCard(g));
    return;
  }

  container.append(renderWatchedScopes(g));

  const sbar = el("div", "staged-bar");
  const search = field({ kind: "icon", icon: "⌕", value: S.stagedFilter, placeholder: "Filter staged…", ariaLabel: "Filter staged",
    onInput: (v) => { S.stagedFilter = v; renderStagedRows(g); },
    onClear: () => { S.stagedFilter = ""; renderStagedRows(g); } });
  search.classList.add("staged-search");
  const info = el("span", "muted staged-info");
  const selAll = button({ label: "Select all", variant: "ghost" });
  selAll.onclick = () => {
    const pending = pendingDocIds(g.slug);
    const d = draftFor(g.slug);
    stagedVisible(g).filtered.forEach((doc) => {
      if (!pending.has(doc.id) && !d.add[doc.id]) curStagedSel().add(doc.id);
    });
    renderStagedRows(g);
  };
  const clr = button({ label: "Clear", variant: "ghost" });
  clr.onclick = () => { curStagedSel().clear(); renderStagedRows(g); };
  const add = button({ variant: "primary", className: "staged-add" });
  add.onclick = () => addSelectedStaged(g);
  const dismissSel = button({ label: "Dismiss selected", variant: "danger" });
  dismissSel.title = "Move the selected documents to Recovery so they stop showing up here";
  dismissSel.onclick = () => {
    const picked = (S.stagedData && S.stagedData.documents || []).filter((d) => curStagedSel().has(d.id));
    if (!picked.length) { toast("Tick at least one document."); return; }
    dismissStaged(g, picked);
  };
  sbar.append(search, info, selAll, clr, add, dismissSel);
  container.append(sbar);
  container.append(el("div", "staged-rows"));
  // Defer until the workspace is in the DOM (querySelector needs #graph-workspace present)
  setTimeout(() => renderStagedRows(g), 0);
}

// Short human label for a scope — mirrors staging.scope_label (build/agentic/staging.py)
// exactly; presentation-only, so a small duplication here is fine (no correctness risk).
function scopeLabel(scope) {
  scope = scope || {};
  if (scope.folder_id) return "folder " + scope.folder_id + (scope.recursive ? " (recursive)" : "");
  if (scope.query) return `query "${scope.query}"`;
  return "unscoped";
}

// What to call a watch in prose (confirms, tooltips, toasts) — the operator's name when
// they've set one, else the derived scope. Mirrors staging.listing_label server-side.
function watchName(l) {
  return (l && l.label) || scopeLabel(l && l.scope);
}

// "2026-07-15T2309Z" → "2026-07-15". The staging timestamp is written by
// connectors/bootstrap.py; only its date is worth a column-constrained meta line, and
// the full value stays in the row's title attribute.
function shortStagedAt(s) {
  const m = /^(\d{4}-\d{2}-\d{2})/.exec(String(s || ""));
  return m ? m[1] : String(s || "");
}

// The "watch more than one folder" story made visible: one row per watched listing (a
// project can stage several disjoint — or overlapping — scopes at once, see
// staging.merge_documents). Each row's own ↻ Refresh replays JUST that scope
// (POST /api/graph/refresh with its scope_key); Remove watch drops it from the file
// entirely. A listing staged before scopes carried folder_id/query has neither — Refresh
// is simply omitted for it, same as the old single-listing fallback.
function renderWatchedScopes(g) {
  const box = el("div", "watched-scopes");
  const listings = (S.stagedData && S.stagedData.listings) || [];
  for (const l of listings) {
    // A named watch leads with its name; the raw scope drops to the meta line so the
    // identity the system actually refreshes on is never hidden, only de-emphasized.
    const named = !!l.label;
    const scopeText = scopeLabel(l.scope);
    // A named watch's raw scope (a 33-char folder id, or a query string) is redundant
    // noise on the visible line — the name IS the identity the operator recognises. It
    // moves to the card's tooltip, alongside the full timestamp. An UNNAMED watch keeps
    // it in the label above, because there it's the only identity there is.
    const bits = [`${l.count} doc${l.count === 1 ? "" : "s"}`];
    if (l.staged_at) bits.push(shortStagedAt(l.staged_at));
    if (l.connector) bits.push(l.connector);
    if (l.scope && l.scope.store) bits.push(l.scope.store);
    const meta = el("span", "muted watched-scope-meta", bits.join(" · "));
    const fullBits = [`${l.count} doc${l.count === 1 ? "" : "s"}`];
    if (named) fullBits.push(scopeText);
    if (l.staged_at) fullBits.push(l.staged_at);
    if (l.connector) fullBits.push(l.connector);
    if (l.scope && l.scope.store) fullBits.push(l.scope.store);
    meta.title = fullBits.join(" · ");

    const rename = button({ label: "Rename", variant: "ghost" });
    rename.title = named
      ? "Rename this watch. The folder it watches doesn't change."
      : "Give this watch a human-readable name. The folder it watches doesn't change.";
    rename.onclick = () => renameWatch(g, l);
    const actions = [rename];
    if (l.scope && (l.scope.folder_id || l.scope.query)) {
      const rescan = button({ label: "↻ Refresh", variant: "ghost" });
      rescan.title = "Re-enumerate " + watchName(l) + " and surface any new documents";
      rescan.onclick = () => refreshStaging(g, rescan, l.scope_key);
      actions.push(rescan);
    }
    const remove = button({ label: "Remove watch", variant: "danger" });
    remove.title = "Stop watching this scope. Its documents leave Discovery — anything "
      + "already mapped into the graph is unaffected. Re-stage it later from the CLI to "
      + "watch it again.";
    remove.onclick = () => unwatchScope(g, l.scope_key, watchName(l));
    actions.push(remove);
    box.append(card({ variant: "action", className: "watched-scope-row",
      title: el("span", "watched-scope-label" + (named ? "" : " untitled"), named ? l.label : scopeText),
      actions, body: [meta] }));
  }
  return box;
}

// "Rename" — POST /api/graph/rename-watch. Cosmetic only: the scope_key the server
// refreshes and dedupes on is untouched, so this is safe to do freely and needs no confirm
// (unlike Remove watch). Submitting an empty name clears the label and the row falls back
// to its derived scope — that's the undo.
async function renameWatch(g, l) {
  const next = prompt(`Name this watch\n\n${scopeLabel(l.scope)}\n\n`
    + "Renaming affects this label only — the folder being watched and its refresh are "
    + "unchanged. Leave blank to go back to the folder id.", l.label || "");
  if (next === null || next === (l.label || "")) return;
  try {
    const r = await fetch("/api/graph/rename-watch", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: g.slug, scope_key: l.scope_key, label: next,
        pool: S.stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Rename failed.", 6000); return; }
    S.stagedData = out.staged && out.staged.ok ? out.staged : S.stagedData;
    renderGraph();
    toast(next.trim() ? "Watch renamed." : "Name cleared.");
  } catch (e) {
    toast("Rename failed — server unreachable.");
  }
}

// "Remove watch" — POST /api/graph/unwatch. Confirmed first: unlike a refresh, this can't
// be undone from the console (re-staging the scope from the CLI is the only way back).
async function unwatchScope(g, scopeKey, label) {
  if (!confirm(`Stop watching ${label}?\n\n`
    + "Its documents leave Discovery. Anything already mapped into the graph stays there — "
    + "this only affects what's offered for mapping.")) return;
  try {
    const r = await fetch("/api/graph/unwatch", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: g.slug, scope_key: scopeKey,
        pool: S.stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Remove watch failed.", 6000); return; }
    S.stagedData = out.staged && out.staged.ok ? out.staged : S.stagedData;
    // in_scope flags are derived from the listings that just changed — force a refetch.
    S.dismissedData = null;
    loadDismissed(g.slug);
    renderGraph();
    toast("Watch removed.");
  } catch (e) {
    toast("Remove watch failed — server unreachable.");
  }
}

// The empty-Discovery card: the copyable command that stages a folder for the first time.
// Deliberately NOT a button — a store's first enumeration can need an interactive OAuth
// consent, which belongs in a terminal. Once it has run once, the recorded scope powers the
// one-click "↻ Refresh folder" above.
function stageCommandCard(g) {
  const box = el("div", "stage-cmd-card");
  const heading = S.stagedPool === "unassigned"
    ? "Stage documents into the shared unassigned pool"
    : `Stage documents for ${g.slug}`;
  box.append(withHelp(el("div", "stage-cmd-title", heading), heading,
    "Run it once in a terminal — it records the folder scope, and this pane then refreshes "
    + "it on a click. Omit --folder-id to pick a folder interactively."));
  const cmd = S.stagedPool === "unassigned"
    ? "python build/mitos.py connect --stage"
    : `python build/mitos.py connect --project ${g.slug} --stage`;
  const hint = cmd + " [--store NAME] [--folder-id ID [--recursive]] [--query TEXT]";
  const pre = el("pre", "stage-cmd-line", hint);
  box.append(pre);
  const bar = el("div", "stage-cmd-actions");
  const copy = button({ label: "Copy command", variant: "ghost" });
  copy.onclick = () => copyText(cmd, "connect command");
  const again = button({ label: "↻ Check for staged", variant: "ghost" });
  again.title = "Re-read the staging file after running the command";
  again.onclick = () => loadStaged(g.slug);
  bar.append(copy, again);
  box.append(bar);
  return box;
}

// Replay ONE watched listing's enumeration server-side (POST /api/graph/refresh → a
// mitos.py subprocess). `scopeKey` picks which listing — omit it only when there's
// exactly one (refresh_staging's single-listing convenience); the watched-scopes strip
// always passes its own row's key. New files land in Discovery; the button is disabled
// for the duration since a connector round-trip is not instant.
async function refreshStaging(g, btn, scopeKey) {
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Refreshing…";
  try {
    const r = await fetch("/api/graph/refresh", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: g.slug, pool: S.stagedPool === "unassigned" ? "unassigned" : "",
        scope_key: scopeKey || "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Refresh failed.", 8000); return; }
    const before = new Set(((S.stagedData && S.stagedData.documents) || []).map((d) => d.id));
    S.stagedData = out.staged && out.staged.ok ? out.staged : S.stagedData;
    const added = ((S.stagedData && S.stagedData.documents) || [])
      .filter((d) => !before.has(d.id)).length;
    // Recovery's in_scope flags are derived from the listings, so they're stale now.
    S.dismissedData = null;
    loadDismissed(g.slug);
    renderGraph();
    toast(added ? `Refreshed — ${added} new document(s) in Discovery.`
                : "Refreshed — no new documents.");
  } catch (e) {
    toast("Refresh failed — server unreachable.");
  } finally {
    btn.disabled = false; btn.textContent = label;
  }
}

// Rebuild ONLY the staged rows (and the counter/add button). Never touches the search box.
function renderStagedRows(g) {
  const rows = document.querySelector("#graph-workspace .staged-rows");
  if (!rows) return;
  const isUnassigned = S.stagedData && S.stagedData.is_unassigned;
  const pending = pendingDocIds(g.slug);
  const draft = draftFor(g.slug);
  for (const id of [...curStagedSel()]) if (pending.has(id) || draft.add[id]) curStagedSel().delete(id);
  const { all, filtered } = stagedVisible(g);
  const listings = (S.stagedData && S.stagedData.listings) || [];
  // Built once per render pass, not per row — nameByKey.get(key) below replaces an
  // O(listings) filter+map that used to rerun for every staged document.
  const nameByKey = new Map(listings.map((l) => [l.scope_key, watchName(l)]));

  rows.replaceChildren();
  if (all.length === 0) {
    rows.append(el("div", "muted", isUnassigned
      ? "Unassigned pool is empty or all documents are already mapped."
      : "Nothing staged. Run `mitos connect --project " + g.slug
        + " --stage --query …` to discover documents."));
  } else if (filtered.length === 0) {
    rows.append(el("div", "muted", "No matches for current filter."));
  } else {
    for (const d of filtered) {
      // An open "Tweak" editor for this staged doc replaces its row in place.
      if (S.openEditor && S.openEditor.where === "staged" && S.openEditor.vals.id === d.id) {
        rows.append(editorCard(g)); continue;
      }
      const isPending = pending.has(d.id);
      const inDraft = !!draft.add[d.id];
      const row = el("div", "staged-row" + (isPending ? " pending" : "") + (inDraft ? " indraft" : ""));
      const cb = el("input"); cb.type = "checkbox";
      cb.checked = curStagedSel().has(d.id); cb.disabled = isPending || inDraft;
      cb.onchange = () => {
        if (cb.checked) curStagedSel().add(d.id); else curStagedSel().delete(d.id);
        updateStagedMeta(g);
      };
      const body = el("div", "staged-body");
      const nameLine = el("div", "staged-nameline");
      nameLine.append(el("span", "staged-name", d.name));
      if (isPending) nameLine.append(el("span", "badge pending", "Pending"));
      if (inDraft) nameLine.append(el("span", "badge draft", "In draft"));
      // Only worth showing once there's more than one watched listing to distinguish —
      // with a single watch every row trivially belongs to it, so the chip is pure noise.
      if (listings.length > 1 && d.scope_keys && d.scope_keys.length) {
        const chip = el("span", "badge scope-count",
          d.scope_keys.length > 1 ? `${d.scope_keys.length} watches` : "1 watch");
        // Naming the watches is the whole point of labels — an operator with several
        // folders staged can tell WHICH ones a document came from, not just how many.
        const names = d.scope_keys.map((k) => nameByKey.get(k)).filter(Boolean).join(", ");
        chip.title = (d.scope_keys.length > 1
          ? "Seen in more than one watched scope — removing one watch won't drop it from here"
          : "Seen in one watched scope") + (names ? ":\n" + names : "");
        nameLine.append(chip);
      }
      body.append(nameLine);
      const meta = el("div", "staged-meta");
      if (d.dateModified) meta.append(el("span", "muted staged-mod", d.dateModified));
      if (isPending) {
        meta.append(el("span", "muted", "awaiting review"));
      } else if (inDraft) {
        const actions = el("span", "row-actions");
        const undo = button({ label: "Undo", variant: "ghost" });
        undo.onclick = () => { draftUndo(g.slug, d.id); renderGraph(); };
        actions.append(undo);
        meta.append(actions);
      } else {
        const actions = el("span", "row-actions");
        const map = button({ label: "Map", variant: "ghost" });
        map.title = "Add this document to the draft with its staged values";
        map.onclick = () => { draftUpsert(g.slug, stagedDoc(d), true); renderGraph(); };
        const tweak = button({ label: "Tweak & map", variant: "ghost" });
        tweak.title = "Edit the title/description before adding to the draft";
        tweak.dataset.edit = `doc:${d.id}`;
        tweak.onclick = () => openTweak(g, d);
        const dismiss = button({ label: "Dismiss", variant: "danger" });
        dismiss.title = "Move to Recovery — won't reappear here until restored";
        dismiss.onclick = () => dismissStaged(g, [d]);
        actions.append(map, tweak, dismiss);
        meta.append(actions);
      }
      if (d.webUrl) {
        const a = el("a", "staged-link", "Open");
        a.target = "_blank"; a.rel = "noopener";
        a.href = d.webUrl;   // webUrl is a known-safe workspace URL from the connector
        meta.append(a);
      }
      body.append(meta);
      row.append(cb, body);
      rows.append(row);
    }
  }
  updateStagedMeta(g);
}

// Mirrors graph.friendly_doc_type's raster set: the server normalizes these to "image".
const IMAGE_KINDS = new Set(["image", "png", "jpg", "jpeg", "gif", "webp",
                             "image/png", "image/jpeg", "image/gif", "image/webp"]);
function isImageKind(t) { return IMAGE_KINDS.has((t || "").trim().toLowerCase()); }

function stagedDoc(d) {
  return { id: d.id, name: d.name, description: d.description || "",
           dateModified: d.dateModified || todayISO(), keywords: d.keywords || "",
           type: d.type || "" };
}

function updateStagedMeta(g) {
  const info = document.querySelector("#graph-workspace .staged-info");
  const add = document.querySelector("#graph-workspace .staged-add");
  const { all } = stagedVisible(g);
  // Per-listing staged_at now lives in the watched-scopes strip above these rows — this
  // line stays a plain count.
  if (info) {
    info.textContent = `${all.length} staged · ${curStagedSel().size} selected`;
  }
  if (add) {
    add.textContent = `Add selected (${curStagedSel().size})`;
    add.disabled = curStagedSel().size === 0;
  }
}

function addSelectedStaged(g) {
  // stagedData is always the CURRENT pool's fetch, so filtering it against the current
  // pool's selection is correct here — cross-pool selections stay in their own set and
  // are never visible (or addable) while the other pool is showing.
  const picked = (S.stagedData && S.stagedData.documents || []).filter((d) => curStagedSel().has(d.id));
  if (!picked.length) { toast("Tick at least one document."); return; }
  for (const d of picked) draftUpsert(g.slug, stagedDoc(d), true);
  curStagedSel().clear();
  toast(`Added ${picked.length} to the draft — review in the dock, then Propose.`);
  renderGraph();
}

// Moves one or more staged docs to Recovery — a manual dismissal (as opposed to the
// server's auto-dismissal of docs dropped by an accepted removal).
async function dismissStaged(g, docs) {
  if (!docs.length) return;
  try {
    const r = await fetch("/api/graph/dismiss", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: g.slug, documents: docs,
        pool: S.stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Dismiss failed."); return; }
    for (const d of docs) curStagedSel().delete(d.id);
    S.dismissedData = null;
    toast(`Dismissed ${docs.length} — find ${docs.length === 1 ? "it" : "them"} in Recovery.`);
    loadDismissed(g.slug);
  } catch (e) {
    toast("Dismiss failed — server unreachable.");
  }
}

export { buildDiscoveryPane, isImageKind, loadStaged, renderStagedRows, stagedDoc, stagedVisible };
