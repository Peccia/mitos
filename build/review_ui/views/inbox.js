import { button } from "../components/button.js";
import { listColumn } from "../components/list-column.js";
import { toast } from "../components/toast.js";
import { refresh } from "../core/api.js";
import { $, copyText, el, makeRowFocusable } from "../core/dom.js";
import { S } from "../core/state.js";
import { candidateMatches } from "../lib/candidate-filter.js";

async function sendDecision(id, decision, reason, force) {
  try {
    const res = await fetch("/api/decide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, decision, reason, force: !!force }),
    });
    const out = await res.json();
    if (out.ok) {
      const routed = (out.changed || []).length
        ? ` → registry/${out.changed.join(", registry/")}` : "";
      toast(`${decision === "accept" ? "Accepted" : "Rejected"} ${id}${routed} — review git status, then commit.`, 4200);
      await refresh();
    } else if (out.stale) {
      // the server re-checked and refused too (the disabled button is only a hint,
      // not enforcement) — surface it exactly like any other rejection.
      toast(`Error: ${out.error}`, 5000);
      await refresh();
    } else {
      toast(`Error: ${out.error}`, 5000);
    }
  } catch (err) {
    console.error(err);
    toast(`Failed to send decision: ${err.message || err}`, 6000);
  }
}

// ── inbox ────────────────────────────────────────────────────────────────────
function renderInbox() {
  const view = $("view-inbox");
  view.replaceChildren();
  const candidates = S.STATE.candidates || [];
  if (!candidates.length) {
    const wrap = el("div", "empty-wrap");
    wrap.append(el("div", "empty-state", "The queue is clear — nothing awaits review."));
    view.append(wrap);
    return;
  }
  if (!S.selectedCandidateId || !candidates.find((c) => c.id === S.selectedCandidateId)) {
    S.selectedCandidateId = candidates[0].id;
  }
  const split = el("div"); split.id = "inbox-split";
  // The list is a shared list column: the title with the pending count, a filter with a clear control (it matches
  // a candidate's path, kind and source machine or tool as text), the collapse control, and one row per candidate;
  // the selected candidate's header, chips and diff are at the right.
  const col = listColumn({
    key: "inbox", title: "Inbox", count: candidates.length,
    filter: { value: S.inboxFilter, placeholder: "Filter candidates…", onInput: (v) => { S.inboxFilter = v; paintRows(); } },
    onToggle: () => renderInbox(),
  });
  col.id = "inbox-list";
  const detail = el("section"); detail.id = "inbox-detail";
  function paintRows() {
    if (!col.bodyEl) return;
    col.bodyEl.replaceChildren();
    const shown = candidates.filter((c) => candidateMatches(c, S.inboxFilter));
    if (!shown.length) { col.bodyEl.append(el("div", "muted inbox-empty", "No candidates match.")); return; }
    for (const c of shown) col.bodyEl.append(inboxListRow(c));
  }
  paintRows();
  const selected = candidates.find((c) => c.id === S.selectedCandidateId);
  if (selected) detail.append(candidateCard(selected));
  split.append(col, detail);
  view.append(split);
}

function inboxListRow(c) {
  const row = el("div", "inbox-list-row" + (c.id === S.selectedCandidateId ? " active" : ""));
  const head = el("div", "inbox-row-head");
  head.append(el("span", "badge kind", c.kind || "drift"));
  if (c.stale === true) head.append(el("span", "badge stale", "moved"));
  if (!c.acceptable) head.append(el("span", "badge manual", "manual"));
  head.append(el("code", "inbox-row-path", c.registry_path || c.deploy_path || c.id));
  row.append(head);
  const src = c.source || {};
  const meta = el("div", "inbox-row-meta");
  meta.textContent = `${src.machine || "?"}/${src.tool || "?"} · ${c.captured_at || ""}`;
  row.append(meta);
  if (c.note) {
    const note = el("div", "inbox-row-note");
    note.textContent = c.note;
    row.append(note);
  }
  row.onclick = () => {
    S.selectedCandidateId = c.id;
    renderInbox();
  };
  makeRowFocusable(row);
  return row;
}

// batch2 item 2 (diff-aware candidates): a graph candidate's added/changed/removed
// document IDs (review._doc_delta, computed store-scoped so a store-A candidate never
// flags store-B's documents) — the concise view; the full line diff over the merged
// JSON-LD moves behind a <details> disclosure in candidateCard so re-running `connect`
// on a whole store doesn't bury the reviewer in unchanged lines.
// Completion-state changes a graph candidate makes (review._effort_delta) — surfaced so a
// Done transition is never buried in the merged JSON-LD line diff.
function effortDeltaSummary(c) {
  const box = el("div", "doc-delta");
  for (const x of c.effort_delta || []) {
    const [was, now] = x.status || ["", ""];
    const [evWas, evNow] = x.evaluation || ["", ""];
    if (was !== now || evWas !== evNow) {
      const cls = now === "done" && was !== "done" ? "ins" : (was === "done" && now !== "done" ? "del" : "chg");
      const r = el("div", "doc-delta-row " + cls);
      r.append(el("span", "doc-delta-label",
        `Effort ${x.id}: ${was || "active"} → ${now || "active"}`));
      if (evNow) r.append(el("code", "doc-delta-ids", "Implemented Document " + evNow));
      box.append(r);
    }
    if (x.goals) {
      // A goal edit is a change in its own right; documents on a removed goal return to the Work item.
      const [oldGoals, newGoals] = x.goals;
      const r = el("div", "doc-delta-row chg");
      r.append(el("span", "doc-delta-label",
        `Effort ${x.id}: goals ${oldGoals.length} → ${newGoals.length}`));
      if (newGoals.length) r.append(el("code", "doc-delta-ids", newGoals.join(" | ")));
      box.append(r);
      const back = x.rehomed || [];
      if (back.length) {
        const rr = el("div", "doc-delta-row chg");
        rr.append(el("span", "doc-delta-label",
          `${back.length} document(s) return to the Work item`));
        rr.append(el("code", "doc-delta-ids", back.join(", ")));
        box.append(rr);
      }
    }
  }
  return box;
}

function docDeltaSummary(c) {
  const box = el("div", "doc-delta");
  const delta = c.doc_delta || {};
  const added = delta.added || [], changed = delta.changed || [], removed = delta.removed || [];
  if (c.no_changes) {
    box.append(el("div", "muted card-note",
      "No changes — every document in this enumeration already matches the registry."));
    return box;
  }
  const row = (label, ids, cls) => {
    if (!ids.length) return;
    const r = el("div", "doc-delta-row " + cls);
    r.append(el("span", "doc-delta-label", `${label} (${ids.length})`));
    r.append(el("code", "doc-delta-ids", ids.join(", ")));
    box.append(r);
  };
  row("Added", added, "ins");
  row("Changed", changed, "chg");
  row("Not in this enumeration", removed, "del");
  if (removed.length) {
    box.append(el("p", "muted doc-delta-note",
      "These exist in the registry but weren't returned by this enumeration — they are "
      + "NOT being removed. Propose an explicit removal separately if that's intended."));
  }
  return box;
}

function candidateCard(c) {
  const card = el("article", "card");

  const head = el("div", "card-head");
  head.append(el("span", "badge kind", c.kind || "drift"));
  if (c.stale === true) head.append(el("span", "badge stale", "registry moved"));
  if (!c.acceptable) head.append(el("span", "badge manual", "manual"));
  if (c.kind !== "new" && c.accept_note.startsWith("new file"))
    head.append(el("span", "badge new", "new"));
  head.append(el("code", "", c.registry_path || c.deploy_path));
  const src = c.source || {};
  head.append(el("span", "muted", `${src.machine || "?"} / ${src.tool || "?"} · ${c.captured_at}`));
  card.append(head);

  if (c.note) card.append(el("div", "card-note muted", c.note));
  if (c.stale === true && c.acceptable) {
    const staleDiv = el("div", "accept-note warning-callout");
    staleDiv.append(el("div", "callout-title", "⚠️ Registry moved since this was captured"));
    const desc = el("div", "callout-body");
    desc.append(el("p", "", "The diff below is against the CURRENT registry file, so it "
      + "already reflects what accepting would overwrite. Confirm you've reviewed it "
      + "before forcing the accept through."));
    staleDiv.append(desc);
    card.append(staleDiv);
  }
  if (c.accept_note && !c.accept_note.startsWith("new file")) {
    if (!c.acceptable) {
      const noteDiv = el("div", "accept-note warning-callout");
      noteDiv.append(el("div", "callout-title", "⚠️ Action Required: Manual Resolution"));

      const desc = el("div", "callout-body");
      desc.append(el("p", "", c.accept_note));

      if (c.sources && c.sources.length > 0) {
        desc.append(el("p", "", "This file is compiled from the following registry sources — edit these by hand:"));
        const list = el("ul");
        c.sources.forEach((src) => {
          const li = el("li");
          li.append(el("code", "", `registry/${src}`));
          list.append(li);
        });
        desc.append(list);
      }

      noteDiv.append(desc);
      card.append(noteDiv);
    } else {
      card.append(el("div", "accept-note", c.accept_note));
    }
  }

  if (c.kind === "new") {
    card.append(el("div", "muted card-note", "New file — nothing to diff against; see the proposed text below."));
  } else if (c.kind === "graph") {
    card.append(docDeltaSummary(c));
    if ((c.effort_delta || []).length) card.append(effortDeltaSummary(c));
    const fullDiff = el("details", "payload");
    fullDiff.append(el("summary", "", "Full graph diff (raw)"));
    fullDiff.append(diffTable(c.diff));
    card.append(fullDiff);
  } else {
    card.append(diffTable(c.diff));
  }

  if ((c.resource_changes || []).length) {
    // The diff above is SKILL.md alone; a supporting file the candidate adds, changes or
    // drops is reviewed here, one row per file, against the files as they are on disk.
    const files = el("div", "resource-changes");
    files.append(el("h4", "", "Supporting files"));
    const badgeClass = { added: "badge new", changed: "badge kind", removed: "badge manual" };
    for (const rc of c.resource_changes) {
      const det = el("details", "payload");
      det.open = true;
      const sum = el("summary", "");
      sum.append(el("span", badgeClass[rc.status] || "badge", rc.status),
                 document.createTextNode(" "), el("code", "", rc.path));
      det.append(sum, diffTable(rc.diff));
      files.append(det);
    }
    card.append(files);
  }

  const details = el("details", "payload");
  details.append(el("summary", "", "Proposed text (raw)"));
  details.append(el("pre", "", c.payload));
  card.append(details);

  const actions = el("div", "card-actions");
  const reason = el("input");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged to decisions.jsonl)";
  const isStale = c.stale === true && c.acceptable;
  const accept = button({ label: isStale ? "Force accept" : "Accept", variant: "primary" });
  // A no-op graph candidate (nothing added/changed/removed) is de-emphasized, never
  // hidden or disabled — the server-side accept path stays the real check regardless
  // (same force-accept principle as the stale-registry gate above).
  if (c.no_changes) accept.classList.add("deemphasized");
  const reject = button({ label: "Reject", variant: "danger" });
  reject.onclick = () => sendDecision(c.id, "reject", reason.value);
  const copy = button({ label: "Copy proposed", variant: "ghost" });
  copy.onclick = () => copyText(c.payload, c.id);
  if (isStale) {
    // stale candidates start disabled — an explicit confirmation is required before
    // the (now-relabeled) button will fire the accept with force:true. This is a UX
    // hint only: the server re-checks staleness itself and refuses without force
    // regardless of what the client sends (review.decide()).
    accept.disabled = true;
    const confirmLabel = el("label", "force-confirm");
    const confirmBox = el("input");
    confirmBox.type = "checkbox";
    confirmBox.onchange = () => { accept.disabled = !confirmBox.checked; };
    confirmLabel.append(confirmBox,
      document.createTextNode(" I understand this reverts newer registry changes"));
    actions.append(confirmLabel);
    accept.onclick = () => sendDecision(c.id, "accept", reason.value, true);
  } else {
    accept.disabled = !c.acceptable;
    if (!c.acceptable) accept.title = c.accept_note;
    accept.onclick = () => sendDecision(c.id, "accept", reason.value, false);
  }
  actions.append(reason, copy, accept, reject);
  card.append(actions);
  return card;
}

function diffTable(rows) {
  const box = el("div", "diff");
  const cell = (text, cls) => {
    const d = el("div", "diff-cell" + (cls ? " " + cls : ""), text === null ? "" : text);
    if (text === null) d.classList.add("empty");
    return d;
  };
  // collapse long runs of unchanged lines, keeping 3 lines of context each side
  let i = 0;
  while (i < rows.length) {
    if (rows[i].t === "eq") {
      let j = i;
      while (j < rows.length && rows[j].t === "eq") j++;
      const run = j - i;
      const emit = (r) => {
        const row = el("div", "diff-row");
        row.append(cell(r.l), cell(r.r));
        box.append(row);
        return row;
      };
      if (run > 8) {
        for (let k = i; k < i + 3; k++) emit(rows[k]);
        const hidden = [];
        for (let k = i + 3; k < j - 3; k++) hidden.push(emit(rows[k]));
        hidden.forEach((r) => r.classList.add("hidden-row"));
        const fold = el("div", "diff-row");
        const foldCell = el("div", "diff-fold", `⋯ ${run - 6} unchanged lines ⋯`);
        foldCell.onclick = () => { hidden.forEach((r) => r.classList.remove("hidden-row")); fold.remove(); };
        fold.append(foldCell);
        box.insertBefore(fold, hidden.length ? hidden[0] : null);
        for (let k = j - 3; k < j; k++) emit(rows[k]);
      } else {
        for (let k = i; k < j; k++) emit(rows[k]);
      }
      i = j;
    } else {
      const r = rows[i];
      const row = el("div", "diff-row");
      if (r.t === "chg") row.append(cell(r.l, "chg"), cell(r.r, "chg"));
      else if (r.t === "del") row.append(cell(r.l, "del"), cell(null));
      else row.append(cell(null), cell(r.r, "ins"));
      box.append(row);
      i++;
    }
  }
  if (!rows.length) box.append(el("div", "diff-fold", "(no current registry text — whole payload is new)"));
  return box;
}

export { renderInbox };
