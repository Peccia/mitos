import { toast } from "../components/toast.js";
import { $, el } from "./dom.js";
import { S, LS, store } from "./state.js";
import { renderOpsBar } from "../shell/ops.js";
import { renderInbox } from "../views/inbox.js";
import { loadStaged } from "../views/projects/discovery.js";
import { renderGraph } from "../views/projects/list.js";
import { loadDismissed } from "../views/projects/recovery.js";
import { renderPrompts } from "../views/prompts/library.js";
import { renderSkills } from "../views/skills/cards.js";
import { appearanceOpen } from "../shell/appearance.js";
import { reconcileTheme } from "../shell/header.js";
import { loadPermissions } from "../views/skills/permissions.js";

// ── data ─────────────────────────────────────────────────────────────────────
// One JSON POST: the parsed body whatever the status (the server answers {ok:false, error} with a 4xx),
// or null when the server cannot be reached.
async function post(path, body) {
  try {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    return await r.json();
  } catch (e) {
    return null;
  }
}


// refresh() serves the server's CACHED registry — cheap, and safe to call after every
// accept/propose. It does NOT re-read registry/ from disk: that's reloadFromDisk(),
// wired to the explicit header button. `pre` lets a caller that already has fresh state
// (reloadFromDisk) reuse it instead of issuing a second fetch.
async function refresh(pre) {
  S.STATE = pre || await (await fetch("/api/state")).json();
  // the saved theme and appearance (overlay user.yaml) — not while the Appearance panel holds unsaved edits
  if (!appearanceOpen()) reconcileTheme();
  // orgData feeds both the Graph tab's effort editor and the Skills tab's org expansion.
  // Load eagerly on every refresh if not yet cached so the Skills tab doesn't need a
  // separate trigger; fall back to empty object so joins against it are always safe.
  // Skipped entirely when nothing that would read it is shown, so the fetch is loopback
  // I/O nobody looks at. Note what does NOT depend on
  // this: which skills the card grid shows is decided by static predicates
  // (isSkillVisible), never by a join against orgData — so a skipped or failed fetch can
  // never leak an org skill into view.
  if (!S.orgData) {
    S.orgData = {};
  }
  if (!S.agentsData) {
    try { S.agentsData = await (await fetch("/api/agents")).json(); }
    catch (e) { S.agentsData = { agents: [], machines: [] }; }
  }
  // Reach is derived from machine profiles, which an accepted curation candidate rewrites:
  // while the Permissions view is open, every refresh re-reads it so it never shows a
  // stale answer (a cheap loopback fetch nobody pays for while the view is closed).
  if (S.permissionsOpen) await loadPermissions();
  const rootEl = $("root");
  if (rootEl) { rootEl.textContent = S.STATE.root; rootEl.title = S.STATE.root; }
  const countEl = $("inbox-count");
  if (countEl) countEl.textContent = S.STATE.candidates.length || "";
  // An accepted graph candidate may have auto-dismissed a removed doc (see
  // _apply_graph_candidate) — refetch Recovery so it doesn't linger stale and let a
  // now-unmapped-but-still-dismissed doc reappear in Discovery until a full reload.
  if (S.graphSlug && S.dismissedData) loadDismissed(S.graphSlug);
  // render the panes independently — a fault in one must not blank the others
  safeRender($("view-inbox"), renderInbox);
  safeRender($("view-graph"), renderGraph);
  safeRender($("view-skills"), renderSkills);
  safeRender($("prompt-list"), renderPrompts);
  safeRender($("ops-bar"), renderOpsBar);
  await fileDriftedDrafts();
}

// A body draft remembers the registry text it started from (draftBase). When that text is no
// longer what is on disk, the draft is stale: file it to the Inbox, where it shows beside the
// current text, and drop it here so Copy gives the registry text instead of the old one.
// Runs at the end of every refresh, so PMAP is current; covers first load and Reload from disk.
async function fileDriftedDrafts() {
  if (S.filingDrift) return;
  S.filingDrift = true;
  let filed = 0;
  try {
    // prune first: ids set below are not in STATE.candidates until the closing refresh()
    const open = new Set(((S.STATE && S.STATE.candidates) || []).map((c) => c.id));
    for (const k of Object.keys(S.driftFiled)) if (!open.has(S.driftFiled[k])) delete S.driftFiled[k];
    for (const key of Object.keys(S.drafts)) {
      const p = S.PMAP.get(key);
      if (!p || S.draftBase[key] == null || p.body === S.draftBase[key]) continue;
      // the registry now says exactly what the draft says (the draft's own candidate was accepted):
      // nothing to file, so drop it rather than file a candidate that changes nothing
      if (S.drafts[key] === p.body) { delete S.drafts[key]; delete S.draftBase[key]; continue; }
      try {
        const res = await fetch("/api/propose", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: p.kind, ident: p.ident, body: S.drafts[key],
                                 reason: "draft started against an older registry text" }),
        });
        const out = await res.json();
        if (out.ok) {
          delete S.drafts[key]; delete S.draftBase[key];
          S.driftFiled[key] = out.id;
          filed++;
        } else {
          toast(`Could not file the older draft of ${p.name}: ${out.error}`, 5000);
        }
      } catch (e) {
        toast(`Could not file the older draft of ${p.name}: ${e}`, 5000);
      }
    }
    store.set(LS.drafts, S.drafts); store.set(LS.draftBase, S.draftBase);
    store.set(LS.driftFiled, S.driftFiled);
  } finally {
    S.filingDrift = false;
  }
  if (filed) {
    toast(`${filed} older draft${filed === 1 ? "" : "s"} moved to the Inbox — the registry text changed under ${filed === 1 ? "it" : "them"}.`, 5000);
    await refresh();            // surface the new candidates; finds no drift, so it ends
  }
}



// The header "Reload from disk" button. GET /api/state answers from the server's cached
// registry, so edits made to registry/local/ after the console started were invisible until
// a restart — this POSTs the reload that actually re-runs loader.load(), then renders the
// state it returns. A loader error (half-saved YAML) leaves the server on its last good
// registry: the console stays up, in-memory drafts survive, and the error is surfaced.
async function reloadFromDisk() {
  let r;
  try {
    r = await (await fetch("/api/reload", { method: "POST" })).json();
  } catch (e) {
    toast(`Reload failed: ${e}`, 6000);
    return;
  }
  if (!r.ok) { toast(`Reload failed — ${r.error}`, 8000); return; }
  // Staged/dismissed panes are fetched separately and may now be stale too; drop the
  // caches so the Projects view refetches them for the selected project.
  S.stagedData = null; S.dismissedData = null; S.orgData = null; S.agentsData = null;
  S.permissionsData = null;
  await refresh(r.state);
  if (S.graphSlug) { loadStaged(S.graphSlug); loadDismissed(S.graphSlug); }
  toast("Reloaded from disk.");
}

function safeRender(box, fn) {
  try {
    fn();
  } catch (e) {
    console.error(e);
    box.replaceChildren(el("div", "empty-state", `Render error: ${e.message}`));
    toast(`Render error: ${e.message}`, 6000);
  }
}

export { post, refresh, reloadFromDisk };
