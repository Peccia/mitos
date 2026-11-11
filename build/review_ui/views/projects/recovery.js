import { button } from "../../components/button.js";
import { field } from "../../components/field.js";
import { toast } from "../../components/toast.js";
import { el } from "../../core/dom.js";
import { S } from "../../core/state.js";
import { renderGraph } from "./list.js";

// Recovery list mirrors the same Staged/Unassigned pool the Discovery toggle shows —
// a dismissal always lands beside whichever staging file surfaced the document.
async function loadDismissed(slug) {
  try {
    const r = await fetch("/api/graph/dismissed?slug=" + encodeURIComponent(slug)
      + (S.stagedPool === "unassigned" ? "&pool=unassigned" : ""));
    S.dismissedData = await r.json();
    renderGraph();
  } catch (e) {
    // fail silently — recovery pane shows an empty state
  }
}

// ── left pane (Recovery tab): docs dismissed from Discovery or dropped by a removal ──
function buildRecoveryPane(container, g) {
  const head = el("div", "pane-head");
  const search = field({ kind: "icon", icon: "⌕", value: S.recoverFilter, placeholder: "Filter recovered…", ariaLabel: "Filter recovered",
    onInput: (v) => { S.recoverFilter = v; renderRecoveryRows(g); },
    onClear: () => { S.recoverFilter = ""; renderRecoveryRows(g); } });
  search.classList.add("staged-search");
  head.append(search);
  // "Clear missing" — only offered when the current listings actually prove some rows are
  // gone from every watched scope (in_scope === false). The server re-checks that before
  // deleting anything, so a stale tab can't clear a document still live in some watch.
  const missing = ((S.dismissedData && S.dismissedData.slug === g.slug
    && S.dismissedData.documents) || []).filter((d) => d.in_scope === false);
  if (missing.length) {
    const clear = button({ label: `Clear missing (${missing.length})`, variant: "danger" });
    clear.title = "Stop tracking the documents that are no longer in any watched scope";
    clear.onclick = () => purgeMissing(g, missing.map((d) => d.id));
    head.append(clear);
  }
  container.append(head);
  container.append(el("div", "recover-rows"));
  setTimeout(() => renderRecoveryRows(g), 0);
}

function renderRecoveryRows(g) {
  const rows = document.querySelector("#graph-workspace .recover-rows");
  if (!rows) return;
  rows.replaceChildren();
  if (!S.dismissedData || !S.dismissedData.ok || S.dismissedData.slug !== g.slug) {
    rows.append(el("div", "muted pane-hint", "Nothing recovered yet."));
    return;
  }
  const all = S.dismissedData.documents || [];
  const q = S.recoverFilter.trim().toLowerCase();
  const visible = q ? all.filter((d) => (d.name || "").toLowerCase().includes(q)) : all;
  if (all.length === 0) {
    rows.append(el("div", "muted",
      "Nothing dismissed, and nothing removed from this project yet."));
    return;
  }
  if (visible.length === 0) {
    rows.append(el("div", "muted", "No matches for current filter."));
    return;
  }
  for (const d of visible) {
    const row = el("div", "staged-row");
    const body = el("div", "staged-body");
    const nameLine = el("div", "staged-nameline");
    nameLine.append(el("span", "staged-name", d.name || d.id));
    const isRemoval = d.source === "removal";
    nameLine.append(el("span", "badge " + (isRemoval ? "removed" : "dismissed"),
      isRemoval ? "Removed" : "Dismissed"));
    // in_scope: false means it's gone from every current watched listing that could speak
    // for it (a full listing, or its own recorded watch — see _in_scope_flags). null = no
    // listing can prove absence yet: no badge then — no claim beats a false claim.
    const gone = d.in_scope === false;
    if (gone) {
      const b = el("span", "badge missing", "Not in any watched scope");
      b.title = "Absent from every listing that could prove it — it looks gone at the source";
      nameLine.append(b);
    }
    body.append(nameLine);
    const meta = el("div", "staged-meta");
    if (d.dismissed_at) meta.append(el("span", "muted staged-mod", d.dismissed_at));
    const actions = el("span", "row-actions");
    // A doc that's gone from every watched scope can't be restored into Discovery
    // (Discovery only ever shows staged documents), so offer the honest action instead:
    // stop tracking it.
    if (gone) {
      const drop = button({ label: "Remove", variant: "danger" });
      drop.title = "Stop tracking this document — it's no longer in any watched scope";
      drop.onclick = () => purgeMissing(g, [d.id]);
      actions.append(drop);
    } else {
      const restore = button({ label: "Restore", variant: "ghost" });
      restore.title = "Move back to Discovery so it can be mapped again";
      restore.onclick = () => restoreDoc(g, d.id);
      actions.append(restore);
      const perm = button({ label: "Permanently dismiss", variant: "danger" });
      perm.title = "Hide for good — it will never reappear in Discovery or Recovery. "
        + "Nothing is deleted from the store; undo means editing the .dismissed.json sidecar.";
      perm.onclick = () => permanentlyDismiss(g, d);
      actions.append(perm);
    }
    meta.append(actions);
    if (d.webUrl) {
      const a = el("a", "staged-link", "Open");
      a.target = "_blank"; a.rel = "noopener";
      a.href = d.webUrl;
      meta.append(a);
    }
    body.append(meta);
    row.append(body);
    rows.append(row);
  }
}

async function restoreDoc(g, id) {
  try {
    const r = await fetch("/api/graph/restore", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: g.slug, ids: [id],
        pool: S.stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Restore failed."); return; }
    S.dismissedData = null;
    toast("Restored — back in Discovery.");
    loadDismissed(g.slug);
  } catch (e) {
    toast("Restore failed — server unreachable.");
  }
}

// Re-dismiss the doc with permanent:true — the sidecar keeps the record (so Discovery goes
// on filtering the id out) while Recovery stops listing it. Confirmed first: it's the one
// action here with no in-console undo.
async function permanentlyDismiss(g, d) {
  if (!confirm(`Permanently dismiss "${d.name || d.id}"?\n\n`
    + "It won't appear in Discovery or Recovery again. Nothing is deleted from the store, "
    + "but undoing this means editing the .dismissed.json sidecar by hand.")) return;
  try {
    const r = await fetch("/api/graph/dismiss", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: g.slug, documents: [d], permanent: true,
        pool: S.stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Permanent dismiss failed."); return; }
    S.dismissedData = null;
    toast("Permanently dismissed.");
    loadDismissed(g.slug);
  } catch (e) {
    toast("Permanent dismiss failed — server unreachable.");
  }
}

// "Clear missing" / per-row "Remove": drop Recovery rows the current listings proved are
// gone from every watched scope. The server re-verifies in_scope before deleting, so this
// can only ever remove what's genuinely absent.
async function purgeMissing(g, ids) {
  if (!ids.length) return;
  try {
    const r = await fetch("/api/graph/purge", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: g.slug, ids,
        pool: S.stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Clear failed.", 6000); return; }
    S.dismissedData = null;
    toast(`Cleared ${out.cleared.length} document(s) no longer in any watched scope.`);
    loadDismissed(g.slug);
  } catch (e) {
    toast("Clear failed — server unreachable.");
  }
}

export { buildRecoveryPane, loadDismissed };
