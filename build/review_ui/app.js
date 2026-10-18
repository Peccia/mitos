// Operator console client. One rule above all: candidate and registry text is
// untrusted — it only ever reaches the page through textContent, never innerHTML.
"use strict";

let STATE = null;

// ── client-persisted state (localStorage; private-mode safe) ──────────────────
const LS = {
  favorites: "oc.favorites", recents: "oc.recents", drafts: "oc.drafts",
  draftBase: "oc.draftBase", collapsed: "oc.collapsed", compose: "oc.compose",
  graphDrafts: "oc.graphDrafts", editorOrigin: "oc.editorOrigin",
  opsMachine: "oc.opsMachine", driftFiled: "oc.driftFiled",
};
const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem(key); return v == null ? fallback : JSON.parse(v); }
    catch (e) { return fallback; }
  },
  set(key, val) { try { localStorage.setItem(key, JSON.stringify(val)); } catch (e) { /* ignore */ } },
};
let favorites = store.get(LS.favorites, []);   // prompt keys, in pin order
let recents = store.get(LS.recents, []);       // prompt keys, most-recent first
let drafts = store.get(LS.drafts, {});         // key -> in-progress edited body
// key -> the registry body the draft was FIRST made against (recorded once, at the
// no-draft → draft transition). A draft has no server-tracked base (console edits set
// base_hash: "" — see review.py), so this is the only way the client can tell "the
// registry moved under this unsaved draft" from "the user is still just editing" —
// compared directly against p.body since p.body is refetched live on every reload.
let draftBase = store.get(LS.draftBase, {});
// key -> the Inbox candidate id a drifted draft was filed under (see fileDriftedDrafts).
// Kept so Copy can say where the draft went after the draft itself is gone.
let driftFiled = store.get(LS.driftFiled, {});
let filingDrift = false;     // in-flight guard: overlapping refreshes must not file a draft twice
// metaDrafts[key] -> { description?, version?, category?, targets? } — in-progress
// structured frontmatter edits from the metadata panel. Deliberately NOT persisted to
// localStorage (unlike body drafts): a stale metadata draft surviving a refresh could
// silently reapply an outdated targets list on the next Save — the failure mode the
// raw-YAML editing approach was rejected over. Cleared on Revert or on tab reload.
let metaDrafts = {};
// resourceDrafts[key] -> the FULL desired {relpath: text} set for a skill's supporting
// files (examples/*, scripts/*), or undefined when untouched. Same non-persistence
// rationale as metaDrafts: a stale resource draft surviving a refresh could silently
// delete files the operator meant to keep (the absent-vs-empty distinction the server
// enforces — see review.py's R4 design note). Cleared on Revert or on tab reload.
let resourceDrafts = {};
let collapsed = store.get(LS.collapsed, {});   // list group id -> true when collapsed
let compose = store.get(LS.compose, { items: [], text: null }); // items: keys; text: edited merge
let selectedKey = null;                        // the prompt shown in the detail pane
let filterChip = "all";                        // active list filter chip
let promptShowAll = false;                     // see skillShowAll — same default, same escape hatch
let PROMPTS = [];                              // flat prompt list (rebuilt each render)
let PMAP = new Map();                          // key -> prompt
let graphSlug = null;                          // selected project in the Knowledge Graph tab
let graphProjFilter = "";                       // sidebar project-search text
let stagedData = null;   // { ok, slug, documents, staged_at } from /api/graph/staged
// Selection is per-pool — a checked doc in "Staged" must not vanish (or bleed into the
// count/add-list of) "Unassigned" when the operator toggles between them mid-review.
let stagedSel = { project: new Set(), unassigned: new Set() };
function curStagedSel() { return stagedSel[stagedPool]; }
let stagedFilter = "";     // client-side search text for the staged list
let registryFilter = "";   // client-side search text for the registry list
let registrySel = new Set(); // selected unassigned doc IDs for bulk move
let discoveryOpen = null;  // null = auto; boolean = explicit session toggle
let hiddenDrawerOpen = false; // whether the "Hidden (N)" work-items drawer is open in Registry pane
let stagedPool = "project"; // "project" | "unassigned" — which staged pool the toggle shows
let leftTab = "discovery"; // "discovery" | "recovery" — which pane the left column shows
let dismissedData = null; // { ok, slug, documents, is_unassigned } from /api/graph/dismissed
let recoverFilter = "";    // client-side search text for the recovery list
let openEditor = null;     // { where:"registry"|"staged", vals:{id,name,description,dateModified,keywords}, lockId }
let projectEditOpen = false;   // is the Project panel's identity/repo editor open, for graphSlug
let projectEditVals = null;    // { name, description, stage, repos:[{url,description}] } while editing
let projectConfigOpen = false; // is the Project panel's read-only "View config" detail expanded
let newProjectOpen = false;       // is the new project creation form open in Knowledge Graph tab
let newProjectDraft = { slug: "", name: "", document_store: "none" };
function resetNewProjectDraft() {
  newProjectDraft = { slug: "", name: "", document_store: "none" };
}
let selectedCandidateId = null;  // which inbox candidate is shown in the detail pane
// graphDrafts[slug] = {
//   add:{id:doc}, edit:{id:doc}, remove:{id:{id,name}},
//   effortAdd:{id:effort}, effortEdit:{id:effort}, effortRemove:{id:{id,name}}
// } — local, persisted.
let graphDrafts = store.get(LS.graphDrafts, {});

// ── Skills tab state ──────────────────────────────────────────────────────────
let expandedSkillName = null;   // slug of the currently expanded skill row, or null
let skillFilterText = "";       // client-side search text
let skillFilterTarget = "";     // filter by target slug, "" = all
let skillFilterTargetMode = "show"; // "show" (match target) | "hide" (hide target(s))
let skillHiddenTargets = [];    // targets to hide when in hide mode
let skillFilterOrg = false;     // filter to only org-domain skills
// Default view = only what this registry's machines would actually deploy (the server's
// per-item `deploys_here`). A workstation therefore opens on its own skills instead
// of unselected core ones it can never receive; the "All" chip reveals everything.
// Not persisted — a fresh session starts scoped.
let skillShowAll = false;
let orgSkillViewMode = {};      // skill name -> "role" | "agentsmd" per-skill

// ── Ops (compile/deploy from the console) state ─────────────────────────────
let opsMachine = store.get(LS.opsMachine, null);  // last-selected deploy target, persisted
let opsPollTimer = null;                          // setInterval id while an op is running


const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

// Keyboard-focusable clickable row: role=button + tabindex so a plain <div onclick> row
// (the list rows here predate any keyboard-nav need) can be reached and activated
// without a pointer. Reuses whatever the row's own .onclick already does via row.click()
// rather than duplicating the activation logic.
function makeRowFocusable(row) {
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); row.click(); }
  });
}

function toast(msg, ms = 2600) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(t._timer);
  t._timer = setTimeout(() => { t.hidden = true; }, ms);
}

// `note`, when given, replaces the character count in the success toast.
async function copyText(text, label, note) {
  try {
    await navigator.clipboard.writeText(text);
    toast(note || `Copied ${label} (${text.length.toLocaleString()} chars)`);
  } catch (e) {
    toast("Clipboard unavailable — select and copy from the expanded text.");
  }
}

// ── one-shot prompt inputs ───────────────────────────────────────────────────
// A prompt body may carry {{tokens}}. They split three ways, and the split is what keeps
// this feature from fighting Mitos's own placeholder vocabulary:
//
//   user_*      (STATE.user_tokens)     — Mitos-owned, resolved from registry user.yaml.
//                                         Substituted silently: never ask an operator to
//                                         type their own name.
//   machine_*   (STATE.machine_tokens)  — Mitos-owned but machine-scoped. A copied prompt
//                                         goes to a chat app, not a deploy, so no machine's
//                                         paths apply. Left literal, never prompted.
//   everything else                     — the operator's own fillable inputs.
//
// Mirrors render.expand_placeholders' token syntax (\w+ inside {{…}}), plus ONE console-only
// form: {{#name}} asks for a multi-line field. render._PLACEHOLDER_RE is \{\{(\w+)\}\} and
// "#" is not \w, so a deploy never matches {{#name}} — it reaches a deployed prompt as written.
// {{#name}} and {{name}} are the same input: one field, filling every occurrence of either.
const PROMPT_TOKEN_RE = /\{\{(#?)(\w+)\}\}/g;

function promptTokens(text) {
  const userTok = (STATE && STATE.user_tokens) || {};
  const machineTok = new Set((STATE && STATE.machine_tokens) || []);
  const inputs = [];
  for (const m of String(text || "").matchAll(PROMPT_TOKEN_RE)) {
    const tok = m[2];
    if (tok in userTok || machineTok.has(tok)) continue;
    const seen = inputs.find((i) => i.name === tok);       // dedupe, keep first-seen order
    if (seen) seen.multiline = seen.multiline || m[1] === "#";
    else inputs.push({ name: tok, multiline: m[1] === "#" });
  }
  return inputs;
}

// Substitute the reserved user tokens + whatever the operator filled in. A token with no
// value (blank field) stays literal — the copied prompt is then visibly incomplete rather
// than silently missing a word.
function fillPrompt(text, values) {
  const userTok = (STATE && STATE.user_tokens) || {};
  return String(text || "").replace(PROMPT_TOKEN_RE, (whole, _hash, tok) => {
    if (tok in userTok) return userTok[tok];
    const v = values && values[tok];
    return v ? v : whole;
  });
}

// A draft that was filed to the Inbox as drift is gone from `drafts`, so Copy hands out the
// registry text. While that Inbox item is still open, say so; otherwise stay quiet.
function driftNote(p) {
  const id = driftFiled[p.key];
  if (!id || !((STATE && STATE.candidates) || []).some((c) => c.id === id)) return undefined;
  return `Copied the registry text — your older draft of ${p.name} is waiting in the Inbox.`;
}

// The single entry point for copying a prompt/skill body anywhere in the console.
function copyPrompt(p) {
  const body = currentBody(p);
  const inputs = promptTokens(body);
  if (!inputs.length) { copyText(fillPrompt(body, {}), p.name, driftNote(p)); return; }
  openPromptInputs(p, body, inputs);
}

function closePromptInputs() {
  const m = $("prompt-input-modal");
  if (m) m.hidden = true;
}

function openPromptInputs(p, body, inputs) {
  const modal = $("prompt-input-modal");
  const fields = $("prompt-input-fields");
  if (!modal || !fields) { copyText(fillPrompt(body, {}), p.name, driftNote(p)); return; }
  $("prompt-input-sub").textContent =
    `${p.name} — ${inputs.length} input${inputs.length === 1 ? "" : "s"}. `
    + "Leave one blank to keep its token literal.";
  fields.replaceChildren();
  const boxes = {};
  for (const { name: tok, multiline } of inputs) {
    const row = el("div", "prompt-input-row");
    const lab = el("label", "prompt-input-label", tok);
    lab.htmlFor = "pi-" + tok;
    let inp;
    if (multiline) {
      // Enter types a newline here; Copy stays on the button.
      inp = el("textarea", "prompt-input-field multiline");
      inp.rows = 6; inp.spellcheck = false;
      inp.placeholder = `{{#${tok}}}`;
    } else {
      inp = el("input", "prompt-input-field");
      inp.type = "text";
      inp.placeholder = `{{${tok}}}`;
      inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } };
    }
    inp.id = "pi-" + tok; inp.autocomplete = "off";
    boxes[tok] = inp;
    row.append(lab, inp);
    fields.append(row);
  }
  const go = () => {
    const values = {};
    // Blank is blank either way; a filled multi-line value keeps its leading indentation
    // and inner newlines, losing only trailing whitespace.
    for (const { name: tok, multiline } of inputs) {
      const raw = boxes[tok].value;
      values[tok] = multiline ? (raw.trim() ? raw.trimEnd() : "") : raw.trim();
    }
    closePromptInputs();
    copyText(fillPrompt(body, values), p.name, driftNote(p));
  };
  $("prompt-input-copy").onclick = go;
  $("prompt-input-cancel").onclick = closePromptInputs;
  modal.hidden = false;
  boxes[inputs[0].name].focus();
}

// ── data ─────────────────────────────────────────────────────────────────────
// refresh() serves the server's CACHED registry — cheap, and safe to call after every
// accept/propose. It does NOT re-read registry/ from disk: that's reloadFromDisk(),
// wired to the explicit header button. `pre` lets a caller that already has fresh state
// (reloadFromDisk) reuse it instead of issuing a second fetch.
async function refresh(pre) {
  STATE = pre || await (await fetch("/api/state")).json();
  // orgData feeds both the Graph tab's effort editor and the Skills tab's org expansion.
  // Load eagerly on every refresh if not yet cached so the Skills tab doesn't need a
  // separate trigger; fall back to empty object so joins against it are always safe.
  // Skipped entirely when nothing that would read it is shown, so the fetch is loopback
  // I/O nobody looks at. Note what does NOT depend on
  // this: which skills the card grid shows is decided by static predicates
  // (isSkillVisible), never by a join against orgData — so a skipped or failed fetch can
  // never leak an org skill into view.
  if (!orgData) {
    orgData = {};
  }
  if (!agentsData) {
    try { agentsData = await (await fetch("/api/agents")).json(); }
    catch (e) { agentsData = { agents: [], machines: [] }; }
  }
  // Reach is derived from machine profiles, which an accepted curation candidate rewrites:
  // while the Permissions view is open, every refresh re-reads it so it never shows a
  // stale answer (a cheap loopback fetch nobody pays for while the view is closed).
  if (permissionsOpen) await loadPermissions();
  const rootEl = $("root");
  if (rootEl) { rootEl.textContent = STATE.root; rootEl.title = STATE.root; }
  const countEl = $("inbox-count");
  if (countEl) countEl.textContent = STATE.candidates.length || "";
  // An accepted graph candidate may have auto-dismissed a removed doc (see
  // _apply_graph_candidate) — refetch Recovery so it doesn't linger stale and let a
  // now-unmapped-but-still-dismissed doc reappear in Discovery until a full reload.
  if (graphSlug && dismissedData) loadDismissed(graphSlug);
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
  if (filingDrift) return;
  filingDrift = true;
  let filed = 0;
  try {
    // prune first: ids set below are not in STATE.candidates until the closing refresh()
    const open = new Set(((STATE && STATE.candidates) || []).map((c) => c.id));
    for (const k of Object.keys(driftFiled)) if (!open.has(driftFiled[k])) delete driftFiled[k];
    for (const key of Object.keys(drafts)) {
      const p = PMAP.get(key);
      if (!p || draftBase[key] == null || p.body === draftBase[key]) continue;
      try {
        const res = await fetch("/api/propose", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: p.kind, ident: p.ident, body: drafts[key],
                                 reason: "draft started against an older registry text" }),
        });
        const out = await res.json();
        if (out.ok) {
          delete drafts[key]; delete draftBase[key];
          driftFiled[key] = out.id;
          filed++;
        } else {
          toast(`Could not file the older draft of ${p.name}: ${out.error}`, 5000);
        }
      } catch (e) {
        toast(`Could not file the older draft of ${p.name}: ${e}`, 5000);
      }
    }
    store.set(LS.drafts, drafts); store.set(LS.draftBase, draftBase);
    store.set(LS.driftFiled, driftFiled);
  } finally {
    filingDrift = false;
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
  // caches so the Knowledge Graph tab refetches them for the selected project.
  stagedData = null; dismissedData = null; orgData = null; agentsData = null;
  permissionsData = null;
  await refresh(r.state);
  if (graphSlug) { loadStaged(graphSlug); loadDismissed(graphSlug); }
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
  const candidates = STATE.candidates || [];
  if (!candidates.length) {
    const wrap = el("div", "empty-wrap");
    wrap.append(el("div", "empty-state", "The queue is clear — nothing awaits review."));
    view.append(wrap);
    return;
  }
  if (!selectedCandidateId || !candidates.find((c) => c.id === selectedCandidateId)) {
    selectedCandidateId = candidates[0].id;
  }
  const split = el("div"); split.id = "inbox-split";
  const list = el("aside"); list.id = "inbox-list";
  const detail = el("section"); detail.id = "inbox-detail";
  for (const c of candidates) list.append(inboxListRow(c));
  const selected = candidates.find((c) => c.id === selectedCandidateId);
  if (selected) detail.append(candidateCard(selected));
  split.append(list, detail);
  view.append(split);
}

function inboxListRow(c) {
  const row = el("div", "inbox-list-row" + (c.id === selectedCandidateId ? " active" : ""));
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
    selectedCandidateId = c.id;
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
  const accept = el("button", "accept", isStale ? "Force accept" : "Accept");
  // A no-op graph candidate (nothing added/changed/removed) is de-emphasized, never
  // hidden or disabled — the server-side accept path stays the real check regardless
  // (same force-accept principle as the stale-registry gate above).
  if (c.no_changes) accept.classList.add("deemphasized");
  const reject = el("button", "reject", "Reject");
  reject.onclick = () => sendDecision(c.id, "reject", reason.value);
  const copy = el("button", "ghost", "Copy proposed");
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
  const d = graphDrafts[slug] || (graphDrafts[slug] = {});
  d.add = d.add || {}; d.edit = d.edit || {}; d.remove = d.remove || {};
  d.effortAdd = d.effortAdd || {}; d.effortEdit = d.effortEdit || {};
  d.effortRemove = d.effortRemove || {};
  return d;
}
function saveDrafts() { store.set(LS.graphDrafts, graphDrafts); }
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
  delete graphDrafts[slug];
  saveDrafts();
}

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

async function loadStaged(slug) {
  try {
    const r = await fetch("/api/graph/staged?slug=" + encodeURIComponent(slug)
      + (stagedPool === "unassigned" ? "&pool=unassigned" : ""));
    stagedData = await r.json();
    // no selection clear here — a refetch of the same pool (e.g. after an accept) must
    // not wipe the operator's in-progress checklist (FM3).
    renderGraph();
  } catch (e) {
    // fail silently — discovery pane shows the "run mitos connect --stage" hint
  }
}

// Recovery list mirrors the same Staged/Unassigned pool the Discovery toggle shows —
// a dismissal always lands beside whichever staging file surfaced the document.
async function loadDismissed(slug) {
  try {
    const r = await fetch("/api/graph/dismissed?slug=" + encodeURIComponent(slug)
      + (stagedPool === "unassigned" ? "&pool=unassigned" : ""));
    dismissedData = await r.json();
    renderGraph();
  } catch (e) {
    // fail silently — recovery pane shows an empty state
  }
}

// Document IDs already spoken for in the Inbox: a doc with an in-flight kind:graph candidate
// for this project (upsert OR removal) can't be drafted again until it's accepted/rejected.
function pendingDocIds(slug) {
  const ids = new Set();
  for (const c of (STATE && STATE.candidates) || []) {
    if (c.kind === "graph" && c.project === slug) {
      for (const id of c.doc_ids || []) ids.add(id);
      for (const id of c.removal_ids || []) ids.add(id);
    }
  }
  return ids;
}

function renderGraph() {
  const view = $("view-graph");
  view.replaceChildren();
  const graphs = (STATE && STATE.graphs) || [];
  if (!graphs.length) {
    if (newProjectOpen) {
      view.append(buildNewProjectWorkspace());
    } else {
      const empty = el("div", "empty-state");
      empty.append(el("p", "", "No projects in the registry."));
      const btn = el("button", "accept tiny", "+ New project");
      btn.onclick = () => { newProjectOpen = true; renderGraph(); };
      empty.append(btn);
      view.append(empty);
    }
    updateGraphDock();
    return;
  }
  if (!graphs.some((g) => g.slug === graphSlug)) graphSlug = graphs[0].slug;
  const g = graphs.find((x) => x.slug === graphSlug);

  const split = el("div"); split.id = "graph-split";
  split.append(buildGraphSidebar(graphs), newProjectOpen ? buildNewProjectWorkspace() : buildGraphWorkspace(g));
  view.append(split);
  updateGraphDock();
  if (hiddenDrawerOpen && g) renderHiddenDrawer(g);
}

// ── left: searchable project sidebar (scales to 100s–1000s of projects) ───────
function buildGraphSidebar(graphs) {
  const aside = el("aside"); aside.id = "graph-sidebar";
  const head = el("div", "graph-sidebar-head");
  head.append(el("span", "graph-sidebar-title", "Projects"));
  const newBtn = el("button", "tiny accept", "+ New");
  newBtn.title = "Create a new project (Stage 1)";
  newBtn.onclick = () => { newProjectOpen = true; renderGraph(); };
  head.append(newBtn);
  aside.append(head);

  const search = el("input", "field graph-proj-search");
  search.setAttribute("aria-label", "Filter projects");
  search.type = "search"; search.placeholder = "Filter projects…"; search.value = graphProjFilter;
  // Only the rows re-render on a keystroke — this input survives, so focus is never lost.
  search.oninput = () => { graphProjFilter = search.value; renderProjRows(); };
  aside.append(search, el("div", "graph-proj-list"));
  // rows are drawn after the sidebar is in the DOM (renderGraph appends it)
  setTimeout(renderProjRows, 0);
  return aside;
}

function renderProjRows() {
  const list = document.querySelector("#graph-sidebar .graph-proj-list");
  if (!list) return;
  const graphs = (STATE && STATE.graphs) || [];
  const q = graphProjFilter.trim().toLowerCase();
  const matches = q
    ? graphs.filter((g) => (g.name + " " + g.slug).toLowerCase().includes(q))
    : graphs;
  list.replaceChildren();
  if (!matches.length) { list.append(el("div", "muted graph-proj-empty", "No projects match.")); return; }
  for (const g of matches) {
    const row = el("div", "graph-proj-row" + (!newProjectOpen && g.slug === graphSlug ? " active" : ""));
    const dot = el("span", "graph-proj-dot " + (g.has_graph ? "mapped" : "empty"));
    dot.title = g.has_graph ? "Has document mappings" : "No graph yet";
    const col = el("div", "graph-proj-col");
    col.append(el("div", "graph-proj-name", g.name));
    const sub = el("div", "graph-proj-sub muted");
    sub.append(el("span", "", `${g.documents.length} doc${g.documents.length === 1 ? "" : "s"}`));
    const dt = draftTotal(g.slug);
    if (dt) sub.append(el("span", "badge draft", `${dt} draft`));
    col.append(sub);
    row.append(dot, col);
    row.onclick = () => selectProject(g.slug);
    makeRowFocusable(row);
    list.append(row);
  }
}

function selectProject(slug) {
  if (slug === graphSlug && !newProjectOpen) return;
  graphSlug = slug;
  newProjectOpen = false;
  stagedData = null; stagedSel = { project: new Set(), unassigned: new Set() };
  stagedFilter = ""; stagedPool = "project";
  registryFilter = ""; registrySel.clear();
  discoveryOpen = null;
  closeHiddenDrawer();
  dismissedData = null; recoverFilter = ""; leftTab = "discovery";
  openEditor = null;
  projectEditOpen = false; projectEditVals = null; projectConfigOpen = false;
  renderGraph();
  loadStaged(slug);
  loadDismissed(slug);
}

// Open a project's Edit-properties form from anywhere (the Project panel's own button, a
// project chip in the Permissions view): switch to the Knowledge Graph tab, select the
// project, and seed the editor from its current manifest.
function openProjectEdit(slug) {
  const g = (STATE.graphs || []).find((x) => x.slug === slug);
  if (!g) { toast(`Project ${slug} not found.`, 3000); return; }
  showTab("graph");
  selectProject(slug);
  projectEditVals = {
    name: g.name || "", description: g.description || "", stage: g.stage || "",
    document_store: g.document_store || "none",
    hidden: !!g.hidden,
    skills: (g.skills || []).slice(),
    repos: (g.repo || []).map((url) => ({ url, description: (g.repo_notes || {})[repoBasename(url)] || "" })),
  };
  projectEditOpen = true;
  renderGraph();
}

// ── Project panel: identity (name/description/stage) + repos, the Knowledge Graph
// tab's first step toward a full Project view. Edits propose a `kind: project` inbox
// candidate (POST /api/project/edit) — reviewed and Accepted in the Inbox tab like
// everything else; nothing here writes the registry directly.
//
// Resting state is a single summary line (F1 of the console usability audit): the repo
// roster and description used to render in full on every visit, costing 340–560px of
// vertical space and pushing the first document below the fold at common viewport
// heights. "View config" now discloses that read-only detail on demand; "Edit
// properties" opens the existing inline editor exactly as before.
function buildProjectPanel(container, g) {
  const card = el("div", "card project-panel");
  if (projectEditOpen && projectEditVals) {
    card.append(projectEditorCard(g));
    container.append(card);
    return;
  }
  const repoCount = (g.repo || []).length;
  const docCount = (g.documents || []).length;

  const allRegSkills = (STATE.prompts && STATE.prompts.skills) || [];
  const regSkillMap = new Map(allRegSkills.map((s) => [s.name, s]));
  const boundSkills = g.skills || [];
  const projectScopedBound = [];
  const globalBound = [];
  const unknownBound = [];
  for (const sname of boundSkills) {
    const s = regSkillMap.get(sname);
    if (!s) {
      unknownBound.push(sname);
    } else if ((s.frontmatter && s.frontmatter.scope) === "project") {
      projectScopedBound.push(sname);
    } else {
      globalBound.push(sname);
    }
  }

  const head = el("div", "card-head");
  head.append(el("h1", "project-panel-title", g.name), el("code", "", g.slug));
  if (g.stage) head.append(el("span", "badge stage", g.stage));
  if (g.is_local) head.append(el("span", "badge overlay", "overlay"));
  if (g.hidden) {
    const badge = el("span", "badge", "hidden");
    badge.title = "Kept out of every deployed tree — the manifest and graph still load and query fine.";
    head.append(badge);
  }
  head.append(el("span", "muted", `${docCount} mapped`));
  if (repoCount) head.append(el("span", "muted", `${repoCount} repo${repoCount === 1 ? "" : "s"}`));
  if (projectScopedBound.length) {
    head.append(el("span", "muted", `${projectScopedBound.length} bound skill${projectScopedBound.length === 1 ? "" : "s"}`));
  }

  const actions = el("span", "push-right project-panel-actions");
  const configBtn = el("button", "tiny ghost", projectConfigOpen ? "Hide config" : "View config");
  configBtn.setAttribute("aria-expanded", String(projectConfigOpen));
  configBtn.onclick = () => { projectConfigOpen = !projectConfigOpen; renderGraph(); };
  const editBtn = el("button", "tiny", "Edit properties");
  editBtn.onclick = () => openProjectEdit(g.slug);
  actions.append(configBtn, editBtn);
  head.append(actions);
  card.append(head);

  if (projectConfigOpen) {
    const detail = el("div", "project-config-detail");
    if (g.description) detail.append(el("p", "card-note muted", g.description));
    detail.append(el("p", "card-note muted", `Document store: ${g.document_store || "none"}`));
    if (projectScopedBound.length) {
      detail.append(el("p", "card-note muted", `Bound skills: ${projectScopedBound.join(", ")}`));
    }
    if (globalBound.length) {
      detail.append(el("p", "card-note muted", `no effect: ${globalBound.join(", ")}`));
    }
    if (unknownBound.length) {
      detail.append(el("p", "card-note muted", `unknown: ${unknownBound.join(", ")}`));
    }
    if (repoCount) {
      const list = el("div", "card-note project-repo-list");
      for (const url of g.repo) {
        const bn = repoBasename(url);
        const desc = (g.repo_notes || {})[bn] || "";
        const row = el("div", "project-repo-view-row");
        row.append(el("code", "", bn + "/"));
        if (desc) row.append(el("span", "muted", desc));
        row.append(el("span", "muted repo-url", url));
        list.append(row);
      }
      detail.append(list);
    }
    if (!g.description && !repoCount && !boundSkills.length) detail.append(el("p", "card-note muted", "No description or repos set."));
    card.append(detail);
  }
  container.append(card);
}

// Last path segment of a git URL, minus a trailing .git — mirrors loader._repo_basename
// client-side (the server is the source of truth; this is purely for display grouping,
// matching repo URLs in g.repo to their g.repo_notes description).
function repoBasename(url) {
  let s = (url || "").trim().replace(/\/+$/, "");
  if (s.endsWith(".git")) s = s.slice(0, -4);
  const parts = s.replace(/:/g, "/").split("/");
  return parts[parts.length - 1] || "repo";
}

function projectEditorCard(g) {
  const card = el("div", "inline-editor");
  const vals = projectEditVals;
  const inputs = {};
  const field = (key, label, ph) => {
    const wrap = el("div", "graph-field");
    wrap.append(el("label", "", label));
    const inp = el("input");
    inp.type = "text"; inp.value = vals[key] || "";
    if (ph) inp.placeholder = ph;
    wrap.append(inp); card.append(wrap); inputs[key] = inp;
    return inp;
  };
  field("name", "Name", "Project name");
  const descWrap = el("div", "graph-field");
  descWrap.append(el("label", "", "Description"));
  const descArea = el("textarea");
  descArea.value = vals.description || "";
  descArea.placeholder = "one-line summary shown on the generated Project Roster";
  descArea.rows = 2;
  descWrap.append(descArea); card.append(descWrap); inputs.description = descArea;

  const stageWrap = el("div", "graph-field");
  stageWrap.append(el("label", "", "Stage"));
  const stageSel = el("select", "graph-select");
  for (const s of ["ideation", "speccing", "build", "maintain"]) {
    const opt = el("option", "", s); opt.value = s;
    if (vals.stage === s) opt.selected = true;
    stageSel.append(opt);
  }
  stageWrap.append(stageSel); card.append(stageWrap); inputs.stage = stageSel;

  const storeWrap = el("div", "graph-field");
  storeWrap.append(el("label", "", "Document Store"));
  const storeSel = el("select", "graph-select");
  const noneOpt = el("option", "", "none (no document store)");
  noneOpt.value = "none";
  if (!vals.document_store || vals.document_store === "none") noneOpt.selected = true;
  storeSel.append(noneOpt);
  for (const s of (STATE.known_stores || [])) {
    const opt = el("option", "", s);
    opt.value = s;
    if (vals.document_store === s) opt.selected = true;
    storeSel.append(opt);
  }
  storeWrap.append(storeSel);
  card.append(storeWrap);
  inputs.document_store = storeSel;

  // Hidden — keeps a finished/parked project out of every deployed tree (no tree node, no
  // roster entry, no clone, no per-project AGENTS.md/CLAUDE.md) without touching the
  // manifest or graph, which still load and query fine. Deliberately separate from Stage:
  // a `maintain` project still needs its context deployed.
  const hiddenWrap = el("div", "graph-field");
  const hiddenBox = el("input"); hiddenBox.type = "checkbox"; hiddenBox.checked = !!vals.hidden;
  const hiddenLbl = el("label", "target-check");
  hiddenLbl.append(hiddenBox, document.createTextNode(
    " Hidden — keep out of every deployed tree"));
  hiddenWrap.append(hiddenLbl); card.append(hiddenWrap);
  inputs.hidden = hiddenBox;


  // Bound skills (this project's checkouts)
  const skillsWrap = el("div", "graph-field");
  skillsWrap.append(el("label", "", "Bound skills (this project's checkouts)"));
  const skillsGroup = el("div", "target-checks");
  const boundChecked = new Set(vals.skills || []);
  const skillBoxes = {};

  const allRegSkills = (STATE.prompts && STATE.prompts.skills) || [];
  const regSkillMap = new Map(allRegSkills.map((s) => [s.name, s]));
  const candidateSkills = new Set();
  for (const s of allRegSkills) {
    const isProjectScope = (s.frontmatter && s.frontmatter.scope) === "project";
    const targets = s.targets || [];
    const hasTarget = targets.includes("claude-code") || targets.includes("antigravity");
    if (isProjectScope && hasTarget) {
      candidateSkills.add(s.name);
    }
  }
  for (const name of boundChecked) {
    candidateSkills.add(name);
  }

  const sortedSkillNames = Array.from(candidateSkills).sort();
  for (const name of sortedSkillNames) {
    const lbl = el("label", "target-check");
    const box = el("input"); box.type = "checkbox"; box.checked = boundChecked.has(name);
    skillBoxes[name] = box;
    lbl.append(box, document.createTextNode(" " + name));

    const s = regSkillMap.get(name);
    if (!s) {
      lbl.append(el("span", "muted", " (unknown)"));
    } else if ((s.frontmatter && s.frontmatter.scope) !== "project") {
      const warn = el("span", "muted", " (global — binding has no effect)");
      warn.title = "Global skills deploy to every shared directory; a project binding only affects scope: project skills";
      lbl.append(warn);
    }
    skillsGroup.append(lbl);
  }
  skillsWrap.append(skillsGroup); card.append(skillsWrap);
  inputs.skillBoxes = skillBoxes;

  // Repos — url + one-line description per row (repo_notes, keyed by checkout basename
  // server-side); add/remove rows freely, order doesn't matter to the manifest.
  const reposWrap = el("div", "graph-field");
  reposWrap.append(el("label", "", "Repositories"));
  const rows = el("div", "project-repo-rows");
  const rowInputs = [];
  const addRow = (url, description) => {
    const row = el("div", "project-repo-row");
    const urlInp = el("input"); urlInp.type = "text"; urlInp.placeholder = "git@github.com:owner/name.git";
    urlInp.value = url || "";
    const descInp = el("input"); descInp.type = "text"; descInp.placeholder = "description (optional)";
    descInp.value = description || "";
    const rm = el("button", "tiny danger", "×");
    rm.type = "button";
    rm.onclick = () => { row.remove(); const i = rowInputs.indexOf(entry); if (i >= 0) rowInputs.splice(i, 1); };
    row.append(urlInp, descInp, rm);
    rows.append(row);
    const entry = { urlInp, descInp };
    rowInputs.push(entry);
  };
  for (const r of vals.repos || []) addRow(r.url, r.description);
  reposWrap.append(rows);
  const addBtn = el("button", "tiny ghost", "+ Add repo");
  addBtn.type = "button";
  addBtn.onclick = () => addRow("", "");
  reposWrap.append(addBtn);
  card.append(reposWrap);

  inputs.name.focus();

  const actions = el("div", "inline-actions");
  const save = el("button", "accept tiny", "Save");
  save.onclick = async () => {
    const name = inputs.name.value.trim();
    if (!name) { toast("Name is required."); return; }
    const repos = rowInputs
      .map((r) => ({ url: r.urlInp.value.trim(), description: r.descInp.value.trim() }))
      .filter((r) => r.url);
    const seen = new Set();
    for (const r of repos) {
      if (seen.has(r.url)) { toast(`Duplicate repo URL: ${r.url}`); return; }
      seen.add(r.url);
    }
    const repoNotes = {};
    for (const r of repos) if (r.description) repoNotes[repoBasename(r.url)] = r.description;
    const fields = {
      name, description: inputs.description.value.trim(), stage: inputs.stage.value,
      document_store: inputs.document_store.value,
      hidden: inputs.hidden.checked,
      skills: Object.keys(inputs.skillBoxes).filter((n) => inputs.skillBoxes[n] && inputs.skillBoxes[n].checked),
      repo: repos.map((r) => r.url), repo_notes: repoNotes,
    };
    save.disabled = true;
    try {
      const res = await fetch("/api/project/edit", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slug: g.slug, fields }),
      });
      const out = await res.json();
      if (!out.ok) { toast(`Error: ${out.error}`, 6000); save.disabled = false; return; }
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      projectEditOpen = false; projectEditVals = null;
      await refresh();
    } catch (e) {
      toast(`Error: ${e}`, 5000);
      save.disabled = false;
    }
  };
  const cancel = el("button", "ghost tiny", "Cancel");
  cancel.onclick = () => { projectEditOpen = false; projectEditVals = null; renderGraph(); };
  actions.append(save, cancel);
  card.append(actions);
  scrollCardIntoView(card);
  return card;
}

function buildNewProjectWorkspace() {
  const ws = el("section"); ws.id = "graph-workspace";
  const wrap = el("div", "new-project-wrap");
  const panel = el("div", "new-project-panel");

  const head = el("div", "new-project-head");
  head.append(el("h1", "new-project-title", "New project"));
  head.append(el("p", "new-project-desc",
    "Scaffold a new project manifest in your private overlay (registry/local/projects/<slug>.yaml) "
    + "via the CLI (Stage 1 of the Knowledge Graph pipeline)."));
  panel.append(head);

  const body = el("div", "new-project-body");

  // Slug
  const slugField = el("div", "new-project-field");
  slugField.append(el("label", "new-project-label", "Slug (identifier) *"));
  const slugInput = el("input", "new-project-input mono");
  slugInput.type = "text";
  slugInput.placeholder = "e.g. acme-web";
  slugInput.value = newProjectDraft.slug || "";
  slugInput.addEventListener("input", () => { newProjectDraft.slug = slugInput.value; });
  slugField.append(slugInput);
  slugField.append(el("span", "new-project-hint",
    "Unique identifier used in filesystem paths and CLI arguments."));
  body.append(slugField);

  // Name
  const nameField = el("div", "new-project-field");
  nameField.append(el("label", "new-project-label", "Display name"));
  const nameInput = el("input", "new-project-input");
  nameInput.type = "text";
  nameInput.placeholder = "e.g. Acme Web (defaults to slug)";
  nameInput.value = newProjectDraft.name || "";
  nameInput.addEventListener("input", () => { newProjectDraft.name = nameInput.value; });
  nameField.append(nameInput);
  nameField.append(el("span", "new-project-hint",
    "Human-readable label shown in navigation and reports."));
  body.append(nameField);

  // Document store
  const storeField = el("div", "new-project-field");
  storeField.append(el("label", "new-project-label", "Document store"));
  const storeSel = el("select", "new-project-select");
  const noneOpt = el("option", "", "none (unmapped / local-file fallback)");
  noneOpt.value = "none";
  storeSel.append(noneOpt);

  const stores = (STATE && STATE.known_stores) ? STATE.known_stores : [];
  for (const s of stores) {
    const opt = el("option", "", s);
    opt.value = s;
    if (newProjectDraft.document_store === s) opt.selected = true;
    storeSel.append(opt);
  }
  if (!newProjectDraft.document_store || newProjectDraft.document_store === "none") {
    noneOpt.selected = true;
  }
  storeSel.addEventListener("change", () => { newProjectDraft.document_store = storeSel.value; });
  storeField.append(storeSel);
  storeField.append(el("span", "new-project-hint",
    "The MCP server backing graph init (mitos connect), or 'none' if unmapped."));
  body.append(storeField);

  panel.append(body);

  const footer = el("div", "new-project-footer");
  const cancelBtn = el("button", "ghost", "Cancel");
  const submitBtn = el("button", "accept", "Create project");

  // Enter in slug moves to name; Enter in name triggers submit
  slugInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); nameInput.focus(); }
  });
  nameInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); submitBtn.click(); }
  });

  submitBtn.onclick = async () => {
    const rawSlug = slugInput.value.trim();
    if (!rawSlug) { toast("Project slug is required."); slugInput.focus(); return; }
    if (!/^[A-Za-z0-9_-]+$/.test(rawSlug)) {
      toast("Invalid slug — use letters, digits, '-' or '_'.");
      slugInput.focus();
      return;
    }
    submitBtn.disabled = true;
    submitBtn.textContent = "Creating…";
    try {
      const res = await fetch("/api/project/new", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          slug: rawSlug,
          name: nameInput.value.trim(),
          document_store: storeSel.value,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        toast(data.error || "Failed to create project.");
        submitBtn.disabled = false;
        submitBtn.textContent = "Create project";
        return;
      }
      if (data.state) STATE = data.state;
      newProjectOpen = false;
      resetNewProjectDraft();
      toast(`Created project "${data.slug}" in overlay.`);
      selectProject(data.slug);
    } catch (e) {
      toast("Request failed: " + e.message);
      submitBtn.disabled = false;
      submitBtn.textContent = "Create project";
    }
  };

  cancelBtn.onclick = () => {
    newProjectOpen = false;
    resetNewProjectDraft();
    renderGraph();
  };

  footer.append(cancelBtn, submitBtn);
  panel.append(footer);
  wrap.append(panel);
  ws.append(wrap);

  setTimeout(() => slugInput.focus(), 0);
  return ws;
}

// ── right: workspace = Discovery/Recovery tabs (left) | Registry pane (right) ──
// #graph-workspace is the scroll container (F4 of the console usability audit — the
// Knowledge Graph tab used to scroll as one 3,000–4,800px document; now the project
// sidebar and this pane's own head stay put while its body scrolls). The head — project
// identity + the one-line usage hint — is sticky at the top of that scroll so the
// operator always knows which project they're editing, however far down the registry
// they've scrolled.
function buildGraphWorkspace(g) {
  const ws = el("section"); ws.id = "graph-workspace";
  const sticky = el("div", "graph-ws-sticky");
  buildProjectPanel(sticky, g);
  sticky.append(el("p", "graph-help muted",
    "Map, edit, and remove documents below — changes collect in the dock and submit as one "
    + "kind:graph candidate to Accept in the Inbox. Nothing writes the registry directly."));
  ws.append(sticky);

  const open = discoveryOpen ?? (stagedData == null || stagedVisible(g).all.length > 0 || leftTab === "recovery");
  const panes = el("div", "graph-panes" + (open ? "" : " discovery-collapsed"));
  if (open) {
    const discovery = el("div", "graph-pane");
    panes.append(discovery);
    buildLeftPane(discovery, g);
  }
  const registry = el("div", "graph-pane");
  panes.append(registry);
  buildRegistryPane(registry, g, open);
  ws.append(panes);
  return ws;
}

// Left column is tabbed: Discovery (staged docs not yet mapped) and Recovery (docs
// dismissed from Discovery, or auto-dismissed when removed from the registry).
function buildLeftPane(container, g) {
  const tabs = el("div", "left-pane-tabs");
  tabs.setAttribute("role", "tablist");
  for (const [val, label] of [["discovery", "Discovery"], ["recovery", "Recovery"]]) {
    const isActive = leftTab === val;
    const b = el("button", "left-tab" + (isActive ? " active" : ""), label);
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(isActive));
    b.onclick = () => {
      if (leftTab === val) return;
      leftTab = val;
      renderGraph();
      if (val === "recovery" && (!dismissedData || dismissedData.slug !== g.slug)) loadDismissed(g.slug);
    };
    tabs.append(b);
  }
  container.append(tabs);
  if (leftTab === "recovery") buildRecoveryPane(container, g);
  else buildDiscoveryPane(container, g);
}

// Documents in the staged pool that aren't already mapped into the project graph or
// dismissed into Recovery, plus the subset matching the current filter. Recomputed
// cheaply on each targeted update.
function stagedVisible(g) {
  const mappedIds = new Set((g.documents || []).map((d) => d.id));
  // The shared unassigned pool is drawn from across all projects, so a document already
  // mapped to ANY project (not just the selected one) is spoken for and must not reappear
  // here. Per-project staging keeps the narrower selected-project-only exclusion.
  if (stagedData && stagedData.is_unassigned) {
    ((STATE && STATE.graphs) || []).forEach((gr) =>
      (gr.documents || []).forEach((d) => mappedIds.add(d.id)));
  }
  // all_ids, not documents: the Recovery list hides permanently-dismissed rows, but
  // Discovery must still filter their ids out — that's what "permanent" means.
  const dismissedIds = new Set(
    (dismissedData && dismissedData.slug === g.slug && dismissedData.all_ids) || []);
  const all = (stagedData.documents || [])
    .filter((d) => !mappedIds.has(d.id) && !dismissedIds.has(d.id));
  const q = stagedFilter.trim().toLowerCase();
  const filtered = q
    ? all.filter((d) => (d.name + " " + (d.description || "")).toLowerCase().includes(q))
    : all;
  return { all, filtered };
}

function buildDiscoveryPane(container, g) {
  const head = el("div", "pane-head");
  const toggle = el("div", "pool-toggle");
  for (const [val, label] of [["project", "Staged"], ["unassigned", "Unassigned"]]) {
    const b = el("button", "pool-opt" + (stagedPool === val ? " active" : ""), label);
    b.setAttribute("aria-pressed", String(stagedPool === val));
    b.onclick = () => {
      if (stagedPool === val) return;
      // selection is per-pool (stagedSel[val]) — switching pools must not touch it
      stagedPool = val; stagedData = null; stagedFilter = ""; dismissedData = null;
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
  if (!stagedData || !stagedData.ok || stagedData.slug !== graphSlug
      || !(stagedData.listings && stagedData.listings.length)) {
    // No listing yet — the first stage of a folder happens in a terminal (it may need an
    // interactive OAuth consent, which has no business behind a web button). Hand over the
    // exact command; every refresh after that is the one-click button in the watched-scopes
    // strip below, once at least one watch exists.
    if (stagedData && !stagedData.ok && stagedData.error) {
      container.append(el("div", "muted pane-hint", stagedData.error));
    }
    container.append(stageCommandCard(g));
    return;
  }

  container.append(renderWatchedScopes(g));

  const sbar = el("div", "staged-bar");
  const search = el("input", "field staged-search");
  search.type = "search"; search.placeholder = "Filter staged…"; search.value = stagedFilter;
  search.oninput = () => { stagedFilter = search.value; renderStagedRows(g); };
  const info = el("span", "muted staged-info");
  const selAll = el("button", "ghost tiny", "Select all");
  selAll.onclick = () => {
    const pending = pendingDocIds(g.slug);
    const d = draftFor(g.slug);
    stagedVisible(g).filtered.forEach((doc) => {
      if (!pending.has(doc.id) && !d.add[doc.id]) curStagedSel().add(doc.id);
    });
    renderStagedRows(g);
  };
  const clr = el("button", "ghost tiny", "Clear");
  clr.onclick = () => { curStagedSel().clear(); renderStagedRows(g); };
  const add = el("button", "accept tiny staged-add");
  add.onclick = () => addSelectedStaged(g);
  const dismissSel = el("button", "ghost tiny danger", "Dismiss selected");
  dismissSel.title = "Move the selected documents to Recovery so they stop showing up here";
  dismissSel.onclick = () => {
    const picked = (stagedData && stagedData.documents || []).filter((d) => curStagedSel().has(d.id));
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
  const listings = (stagedData && stagedData.listings) || [];
  for (const l of listings) {
    const row = el("div", "watched-scope-row");
    const info = el("div", "watched-scope-info");
    // A named watch leads with its name; the raw scope drops to the meta line so the
    // identity the system actually refreshes on is never hidden, only de-emphasized.
    const named = !!l.label;
    const scopeText = scopeLabel(l.scope);
    info.append(el("span", "watched-scope-label" + (named ? "" : " untitled"),
      named ? l.label : scopeText));
    // A named watch's raw scope (a 33-char folder id, or a query string) is redundant
    // noise on the visible line — the name IS the identity the operator recognises. It
    // moves to the row's tooltip, alongside the full timestamp. An UNNAMED watch keeps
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
    info.append(meta);
    row.append(info);

    const actions = el("span", "row-actions");
    const rename = el("button", "ghost tiny", "Rename");
    rename.title = named
      ? "Rename this watch. The folder it watches doesn't change."
      : "Give this watch a human-readable name. The folder it watches doesn't change.";
    rename.onclick = () => renameWatch(g, l);
    actions.append(rename);
    if (l.scope && (l.scope.folder_id || l.scope.query)) {
      const rescan = el("button", "ghost tiny", "↻ Refresh");
      rescan.title = "Re-enumerate " + watchName(l) + " and surface any new documents";
      rescan.onclick = () => refreshStaging(g, rescan, l.scope_key);
      actions.append(rescan);
    }
    const remove = el("button", "ghost tiny danger", "Remove watch");
    remove.title = "Stop watching this scope. Its documents leave Discovery — anything "
      + "already mapped into the graph is unaffected. Re-stage it later from the CLI to "
      + "watch it again.";
    remove.onclick = () => unwatchScope(g, l.scope_key, watchName(l));
    actions.append(remove);
    row.append(actions);
    box.append(row);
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
        pool: stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Rename failed.", 6000); return; }
    stagedData = out.staged && out.staged.ok ? out.staged : stagedData;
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
        pool: stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Remove watch failed.", 6000); return; }
    stagedData = out.staged && out.staged.ok ? out.staged : stagedData;
    // in_scope flags are derived from the listings that just changed — force a refetch.
    dismissedData = null;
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
  box.append(el("div", "stage-cmd-title", stagedPool === "unassigned"
    ? "Stage documents into the shared unassigned pool"
    : `Stage documents for ${g.slug}`));
  const cmd = stagedPool === "unassigned"
    ? "python build/mitos.py connect --stage"
    : `python build/mitos.py connect --project ${g.slug} --stage`;
  const hint = cmd + " [--store NAME] [--folder-id ID [--recursive]] [--query TEXT]";
  const pre = el("pre", "stage-cmd-line", hint);
  box.append(pre);
  box.append(el("div", "muted stage-cmd-hint",
    "Run it once in a terminal — it records the folder scope, and this pane then refreshes "
    + "it on a click. Omit --folder-id to pick a folder interactively."));
  const bar = el("div", "stage-cmd-actions");
  const copy = el("button", "ghost tiny", "Copy command");
  copy.onclick = () => copyText(cmd, "connect command");
  const again = el("button", "ghost tiny", "↻ Check for staged");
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
        slug: g.slug, pool: stagedPool === "unassigned" ? "unassigned" : "",
        scope_key: scopeKey || "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Refresh failed.", 8000); return; }
    const before = new Set(((stagedData && stagedData.documents) || []).map((d) => d.id));
    stagedData = out.staged && out.staged.ok ? out.staged : stagedData;
    const added = ((stagedData && stagedData.documents) || [])
      .filter((d) => !before.has(d.id)).length;
    // Recovery's in_scope flags are derived from the listings, so they're stale now.
    dismissedData = null;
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
  const isUnassigned = stagedData && stagedData.is_unassigned;
  const pending = pendingDocIds(g.slug);
  const draft = draftFor(g.slug);
  for (const id of [...curStagedSel()]) if (pending.has(id) || draft.add[id]) curStagedSel().delete(id);
  const { all, filtered } = stagedVisible(g);
  const listings = (stagedData && stagedData.listings) || [];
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
      if (openEditor && openEditor.where === "staged" && openEditor.vals.id === d.id) {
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
        const undo = el("button", "ghost tiny", "Undo");
        undo.onclick = () => { draftUndo(g.slug, d.id); renderGraph(); };
        actions.append(undo);
        meta.append(actions);
      } else {
        const actions = el("span", "row-actions");
        const map = el("button", "ghost tiny", "Map");
        map.title = "Add this document to the draft with its staged values";
        map.onclick = () => { draftUpsert(g.slug, stagedDoc(d), true); renderGraph(); };
        const tweak = el("button", "ghost tiny", "Tweak & map");
        tweak.title = "Edit the title/description before adding to the draft";
        tweak.onclick = () => openTweak(g, d);
        const dismiss = el("button", "ghost tiny danger", "Dismiss");
        dismiss.title = "Move to Recovery — won't reappear here until restored";
        dismiss.onclick = () => dismissStaged(g, [d]);
        actions.append(map, tweak, dismiss);
        meta.append(actions);
      }
      if (d.webUrl) {
        const a = el("a", "staged-link", "Open");
        a.target = "_blank"; a.rel = "noopener";
        a.href = d.webUrl;   // webUrl is a known-safe Drive/workspace URL from the connector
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
  const picked = (stagedData && stagedData.documents || []).filter((d) => curStagedSel().has(d.id));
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
        pool: stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Dismiss failed."); return; }
    for (const d of docs) curStagedSel().delete(d.id);
    dismissedData = null;
    toast(`Dismissed ${docs.length} — find ${docs.length === 1 ? "it" : "them"} in Recovery.`);
    loadDismissed(g.slug);
  } catch (e) {
    toast("Dismiss failed — server unreachable.");
  }
}

// ── left pane (Recovery tab): docs dismissed from Discovery or dropped by a removal ──
function buildRecoveryPane(container, g) {
  const head = el("div", "pane-head");
  const search = el("input", "field staged-search");
  search.type = "search"; search.placeholder = "Filter recovered…"; search.value = recoverFilter;
  search.oninput = () => { recoverFilter = search.value; renderRecoveryRows(g); };
  head.append(search);
  // "Clear missing" — only offered when the current listings actually prove some rows are
  // gone from every watched scope (in_scope === false). The server re-checks that before
  // deleting anything, so a stale tab can't clear a document still live in some watch.
  const missing = ((dismissedData && dismissedData.slug === g.slug
    && dismissedData.documents) || []).filter((d) => d.in_scope === false);
  if (missing.length) {
    const clear = el("button", "ghost tiny danger", `Clear missing (${missing.length})`);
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
  if (!dismissedData || !dismissedData.ok || dismissedData.slug !== g.slug) {
    rows.append(el("div", "muted pane-hint", "Nothing recovered yet."));
    return;
  }
  const all = dismissedData.documents || [];
  const q = recoverFilter.trim().toLowerCase();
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
      const drop = el("button", "ghost tiny danger", "Remove");
      drop.title = "Stop tracking this document — it's no longer in any watched scope";
      drop.onclick = () => purgeMissing(g, [d.id]);
      actions.append(drop);
    } else {
      const restore = el("button", "ghost tiny", "Restore");
      restore.title = "Move back to Discovery so it can be mapped again";
      restore.onclick = () => restoreDoc(g, d.id);
      actions.append(restore);
      const perm = el("button", "ghost tiny danger", "Permanently dismiss");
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
        pool: stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Restore failed."); return; }
    dismissedData = null;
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
        pool: stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Permanent dismiss failed."); return; }
    dismissedData = null;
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
        pool: stagedPool === "unassigned" ? "unassigned" : "",
      }),
    });
    const out = await r.json();
    if (!out.ok) { toast(out.error || "Clear failed.", 6000); return; }
    dismissedData = null;
    toast(`Cleared ${out.cleared.length} document(s) no longer in any watched scope.`);
    loadDismissed(g.slug);
  } catch (e) {
    toast("Clear failed — server unreachable.");
  }
}

function hiddenEffortsFor(g) {
  const draft = draftFor(g.slug);
  const effMap = {};
  for (const e of (g.efforts || [])) effMap[e.id] = { ...e };
  for (const e of Object.values(draft.effortAdd)) effMap[e.id] = { ...e, _status: "add" };
  for (const e of Object.values(draft.effortEdit)) effMap[e.id] = { ...effMap[e.id], ...e, _status: "edit" };
  for (const id of Object.keys(draft.effortRemove)) {
    if (effMap[id]) effMap[id] = { ...effMap[id], _status: "remove" };
  }
  return Object.values(effMap).filter((e) => e.hidden)
    .sort((a, b) => (a.name || "").localeCompare(b.name || ""));
}

function openHiddenDrawer(g) {
  hiddenDrawerOpen = true;
  const drawer = $("hidden-work-drawer");
  if (!drawer) return;
  renderHiddenDrawer(g);
  drawer.hidden = false;
  requestAnimationFrame(() => drawer.classList.add("open"));
  const btn = document.querySelector(".hidden-toggle-btn");
  if (btn) btn.classList.add("active");
}

function closeHiddenDrawer() {
  hiddenDrawerOpen = false;
  const drawer = $("hidden-work-drawer");
  if (drawer) {
    drawer.classList.remove("open");
    drawer.hidden = true;
  }
  const btn = document.querySelector(".hidden-toggle-btn");
  if (btn) btn.classList.remove("active");
}

function renderHiddenDrawer(g) {
  const body = $("hidden-work-drawer-body");
  if (!body) return;
  body.replaceChildren();

  const hiddenEfforts = hiddenEffortsFor(g);
  if (!hiddenEfforts.length) {
    body.append(el("div", "hidden-drawer-empty", "No hidden work items in this project."));
    return;
  }

  for (const effort of hiddenEfforts) {
    const isRemoved = effort._status === "remove";
    const card = el("div", "hidden-effort-card" + (isRemoved ? " struck" : ""));
    const head = el("div", "hidden-effort-head");
    const nameEl = el("span", "hidden-effort-name" + (isRemoved ? " struck" : ""), effort.name);
    head.append(nameEl);

    if (effort._status && effort._status !== "mapped") {
      const label = { add: "Pending add", edit: "Pending edit", remove: "Pending remove" }[effort._status];
      if (label) head.append(el("span", "badge draft", label));
    }

    const actions = el("span", "hidden-effort-actions");
    if (effort._status === "add" || effort._status === "edit" || effort._status === "remove") {
      const undo = el("button", "ghost tiny", "Undo");
      undo.onclick = () => {
        effortDraftUndo(g.slug, effort.id);
        renderGraph();
      };
      actions.append(undo);
    }
    if (!isRemoved) {
      const unhideBtn = el("button", "ghost tiny", "Unhide");
      unhideBtn.title = "Restore to main document list and deployed AGENTS.md";
      unhideBtn.onclick = () => {
        effortDraftUpsert(g.slug, { ...effort, hidden: false }, effort._status === "add");
        toast(`Restored "${effort.name}" to main document list.`);
        renderGraph();
      };
      actions.append(unhideBtn);

      const editBtn = el("button", "ghost tiny", "Edit");
      editBtn.title = "Edit this effort in the main registry view";
      editBtn.onclick = () => {
        openEditor = {
          where: "registry",
          lockId: true,
          kind: "effort",
          vals: {
            id: effort.id,
            name: effort.name,
            description: effort.description || "",
            keywords: effort.keywords || "",
            goal: effort.goal || "",
            goals: effort.goals || [],
            status: effort.status || "",
            evaluation: effort.evaluation || "",
            hidden: !!effort.hidden,
          }
        };
        closeHiddenDrawer();
        renderGraph();
      };
      actions.append(editBtn);

      if (effort._status !== "add") {
        const rmBtn = el("button", "ghost tiny danger", "Remove");
        rmBtn.title = "Schedule this effort for removal";
        rmBtn.onclick = () => {
          effortDraftRemove(g.slug, effort);
          renderGraph();
        };
        actions.append(rmBtn);
      }
    }
    head.append(actions);
    card.append(head);

    if (effort.description) {
      card.append(el("div", "hidden-effort-desc", effort.description));
    }

    body.append(card);
  }
}

// ── right pane: the project's mapped documents + draft adds, grouped by effort ──
function buildRegistryPane(container, g, open) {
  const head = el("div", "pane-head");
  head.append(el("h2", "pane-head-title", "Registry"));
  const stagedCount = (stagedData && stagedVisible(g).all.length) || 0;
  const isDiscOpen = open !== undefined ? open : (discoveryOpen ?? (stagedData == null || stagedCount > 0 || leftTab === "recovery"));
  const toggleDiscBtn = el("button", "ghost tiny", isDiscOpen ? "Hide Discovery" : `Discovery (${stagedCount})`);
  toggleDiscBtn.title = isDiscOpen ? "Hide the Discovery pane" : "Show the Discovery pane";
  toggleDiscBtn.onclick = () => {
    discoveryOpen = !isDiscOpen;
    renderGraph();
  };
  head.append(toggleDiscBtn);

  const hiddenEfforts = hiddenEffortsFor(g);
  const hiddenCount = hiddenEfforts.length;
  const toggleHiddenBtn = el("button", "ghost tiny hidden-toggle-btn" + (hiddenDrawerOpen ? " active" : ""),
    `Hidden (${hiddenCount})`);
  toggleHiddenBtn.title = hiddenDrawerOpen ? "Close hidden work items drawer" : "View and manage hidden work items";
  toggleHiddenBtn.onclick = () => {
    if (hiddenDrawerOpen) closeHiddenDrawer();
    else openHiddenDrawer(g);
  };
  head.append(toggleHiddenBtn);
  const search = el("input", "field registry-search");
  search.type = "search"; search.placeholder = "Filter documents…"; search.value = registryFilter;
  search.oninput = () => { registryFilter = search.value; renderRegistryRows(g); };
  head.append(search);
  const addDocBtn = el("button", "ghost tiny", "+ Doc");
  addDocBtn.title = "Map a document by hand (e.g. a Drive ID that isn't staged)";
  addDocBtn.onclick = () => {
    openEditor = { where: "registry", lockId: false, kind: "doc",
                   vals: { id: "", name: "", description: "", dateModified: todayISO(), keywords: "", parentId: "",
                           type: (STATE.known_doc_types || ["document"])[0] } };
    renderRegistryRows(g);
  };
  const addEffortBtn = el("button", "ghost tiny", "+ Work");
  addEffortBtn.title = "Add a new effort grouping to this project";
  addEffortBtn.onclick = () => {
    openEditor = { where: "registry", lockId: false, kind: "effort",
                   vals: { id: "", name: "", description: "", keywords: "", goals: [], hidden: false } };
    renderRegistryRows(g);
  };
  head.append(addDocBtn, addEffortBtn);
  container.append(head);
  container.append(registryHeaderRow());
  container.append(el("div", "registry-rows"));
  setTimeout(() => renderRegistryRows(g), 0);
}

function renderRegistryRows(g) {
  const box = document.querySelector("#graph-workspace .registry-rows");
  if (!box) return;
  box.replaceChildren();
  const draft = draftFor(g.slug);
  const pending = pendingDocIds(g.slug);

  // ── unplaced editor: a fresh add (doc or effort) with no matching existing row ──
  const isEditorOpen = openEditor && openEditor.where === "registry";
  const editorId = isEditorOpen ? openEditor.vals.id : null;
  const isEffortEditor = isEditorOpen && openEditor.kind === "effort";
  const isDocEditor = isEditorOpen && openEditor.kind === "doc";
  const editorUnplaced = isEditorOpen && editorId === ""
    || (isDocEditor && !g.documents.some((d) => d.id === editorId) && !draft.add[editorId])
    || (isEffortEditor && !g.efforts.some((e) => e.id === editorId) && !draft.effortAdd[editorId]);
  if (editorUnplaced && isEffortEditor) box.append(effortEditorCard(g));
  else if (editorUnplaced && isDocEditor) box.append(editorCard(g));

  // ── effort-grouped rendering ──────────────────────────────────────────────
  const q = (registryFilter || "").trim().toLowerCase();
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

  // "project root" / "Unassigned" section: draft adds without a parentId, then docs with parentId=""
  const rootDraftAdds = Object.values(draft.add).filter((d) => !d.parentId);
  const rootDocs = (g.documents || []).filter((d) => !d.parentId);
  const unassignedCount = rootDraftAdds.length + rootDocs.filter((d) => !draft.remove[d.id]).length;

  // Prune registrySel for any ids no longer in unassigned
  const unassignedIds = new Set([...rootDraftAdds.map((d) => d.id), ...rootDocs.map((d) => d.id)]);
  for (const id of registrySel) {
    if (!unassignedIds.has(id)) registrySel.delete(id);
  }

  const filteredRootAdds = rootDraftAdds.filter((d) => docMatches(d));
  const filteredRootDocs = rootDocs.filter((d) => {
    const eff = draft.edit[d.id] || d;
    return docMatches(eff);
  });

  let renderedSections = 0;

  if (hasEfforts) {
    if (!q || filteredRootAdds.length > 0 || filteredRootDocs.length > 0) {
      const rootSection = el("div", "effort-section");
      const rootHead = el("div", "effort-header");
      rootHead.append(el("span", "effort-name", `Unassigned (${unassignedCount})`));
      rootSection.append(rootHead);

      if (registrySel.size > 0 && activeEfforts.length > 0) {
        const bar = el("div", "bulk-move-bar");
        bar.append(el("span", "muted", `${registrySel.size} selected · Move to `));
        const moveSel = el("select", "graph-select rrow-move-select");
        moveSel.setAttribute("aria-label", "Move selected documents to");
        const moveOpts = parentOptions(activeEfforts, "");
        fillParentSelect(moveSel, moveOpts, moveOpts.length ? moveOpts[0].value : "");
        bar.append(moveSel);
        const applyBtn = el("button", "accept tiny", "Apply");
        applyBtn.onclick = () => {
          const targetEffortId = moveSel.value;
          if (!targetEffortId) return;
          for (const docId of registrySel) {
            const doc = (g.documents || []).find((d) => d.id === docId)
                        || draft.add[docId]
                        || draft.edit[docId];
            if (doc) {
              const isAdd = !!draft.add[docId];
              draftUpsert(g.slug, { ...doc, parentId: targetEffortId }, isAdd);
            }
          }
          registrySel.clear();
          renderGraph();
        };
        const clearBtn = el("button", "ghost tiny", "Clear");
        clearBtn.onclick = () => {
          registrySel.clear();
          renderRegistryRows(g);
        };
        bar.append(applyBtn, clearBtn);
        rootSection.append(bar);
      }

      const rootDocs2 = el("div", "effort-docs");
      _renderDocGroup(rootDocs2, g, filteredRootAdds, filteredRootDocs, draft, pending, false, activeEfforts, true);
      rootSection.append(rootDocs2);
      box.append(rootSection);
      renderedSections++;
    }
  } else {
    // No efforts — flat list with pending doc adds first
    _renderDocGroup(box, g, filteredRootAdds, filteredRootDocs, draft, pending, !q, activeEfforts, false);
    if (!q && !(g.documents || []).length && !Object.keys(draft.add).length && !isEditorOpen) {
      box.append(el("div", "empty-state", "No documents mapped yet — Add one or Map from Discovery."));
    }
    if (filteredRootAdds.length > 0 || filteredRootDocs.length > 0) renderedSections++;
  }

  // ── effort sections ───────────────────────────────────────────────────────
  for (const effort of Object.values(effMap).sort((a, b) =>
      (a.name || "").localeCompare(b.name || ""))) {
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
    const filteredEffortDocs = effortNameMatches ? effortDocs : effortDocs.filter((d) => {
      const eff = draft.edit[d.id] || d;
      return docMatches(eff);
    });

    const isCurrentEffortEditor = isEffortEditor && editorId === effort.id;
    if (effort.hidden && !isCurrentEffortEditor) {
      continue;
    }
    if (q && !effortNameMatches && !filteredEffortAdds.length && !filteredEffortDocs.length && !isCurrentEffortEditor) {
      continue;
    }

    const effortCollapseKey = `effort:${g.slug}:${effort.id}`;
    const isEffortCollapsed = !q && !isCurrentEffortEditor && !!collapsed[effortCollapseKey];

    const section = el("div", "effort-section" + (status === "remove" ? " effort-remove" : ""));

    // effort header row
    const head = el("div", "effort-header");
    head.onclick = (e) => {
      if (e.target.closest("button, select, input, a")) return;
      collapsed[effortCollapseKey] = !isEffortCollapsed;
      store.set(LS.collapsed, collapsed);
      renderRegistryRows(g);
    };

    const caret = el("span", "caret effort-caret", isEffortCollapsed ? "▸" : "▾");
    caret.title = isEffortCollapsed ? "Expand effort" : "Collapse effort";
    head.append(caret);

    const nameSpan = el("span", "effort-name" + (status === "remove" ? " struck" : ""), effort.name);
    head.append(nameSpan);
    if (effort.status === "done") {
      const done = el("span", "badge badge-done", "Done");
      done.title = effort.evaluation
        ? "Completed against Implemented Document " + effort.evaluation
        : "Marked Done";
      head.append(done);
    }
    if (effort.hidden) {
      const badge = el("span", "badge", "hidden");
      badge.title = "Kept out of deployed AGENTS.md — the effort and its documents remain in the graph.";
      head.append(badge);
    }
    if (status !== "mapped") {
      const label = { add: "Pending add", edit: "Pending edit", remove: "Pending remove" }[status];
      head.append(el("span", "badge draft", label));
    }
    const actions = el("span", "row-actions");
    if (status === "add" || status === "edit" || status === "remove") {
      const undo = el("button", "ghost tiny", "Undo");
      undo.onclick = () => { effortDraftUndo(g.slug, effort.id); renderGraph(); };
      actions.append(undo);
    }
    if (status !== "remove") {
      const visBtn = el("button", "ghost tiny", effort.hidden ? "Unhide" : "Hide");
      visBtn.title = effort.hidden ? "Restore to deployed AGENTS.md" : "Hide from deployed AGENTS.md";
      visBtn.onclick = () => {
        const willHide = !effort.hidden;
        effortDraftUpsert(g.slug, { ...effort, hidden: willHide }, status === "add");
        if (willHide) {
          toast(`Moved "${effort.name}" to Hidden work items.`);
        } else {
          toast(`Restored "${effort.name}" to main document list.`);
        }
        renderGraph();
      };
      actions.append(visBtn);
      const edit = el("button", "ghost tiny", "Edit");
      edit.onclick = () => {
        openEditor = { where: "registry", lockId: true, kind: "effort",
                       vals: { id: effort.id, name: effort.name, description: effort.description || "",
                               keywords: effort.keywords || "",
                               goal: effort.goal || "",
                               goals: effort.goals || [],
                               hidden: !!effort.hidden,
                               status: effort.status || "",
                               evaluation: effort.evaluation || "" } };
        renderRegistryRows(g);
      };
      actions.append(edit);
      if (status !== "add") {
        const rm = el("button", "ghost tiny danger", "Remove");
        rm.title = "Schedule this effort for removal (its documents reset to Project root)";
        rm.onclick = () => { effortDraftRemove(g.slug, effort); renderGraph(); };
        actions.append(rm);
      }
    }
    head.append(actions);
    section.append(head);

    if (isEffortCollapsed) {
      if (isMulti) {
        const goalEl = el("div", "effort-goal");
        goalEl.append(el("strong", "", "Goals:"));
        const ol = el("ol", "effort-goal-list");
        for (const x of goals) ol.append(el("li", "", x.text));
        goalEl.append(ol);
        section.append(goalEl);
      } else if (effort.goal) {
        const goalEl = el("div", "effort-goal");
        goalEl.append(el("strong", "", "Goal: "), document.createTextNode(effort.goal));
        section.append(goalEl);
      }
      const nonRemovedDocs = effortDocs.filter((d) => !draft.remove[d.id]);
      const totalDocs = effortDraftAdds.length + nonRemovedDocs.length;
      const countEl = el("div", "effort-docs muted", `${totalDocs} doc${totalDocs === 1 ? "" : "s"}`);
      countEl.style.fontSize = ".78rem";
      countEl.style.marginBottom = ".3rem";
      section.append(countEl);
      box.append(section);
      renderedSections++;
      continue;
    }

    if (effort.description) {
      section.append(el("div", "effort-desc muted", effort.description));
    }

    if (!isMulti && effort.goal) {
      const goalEl = el("div", "effort-goal");
      goalEl.append(el("strong", "", "Goal: "), document.createTextNode(effort.goal));
      section.append(goalEl);
    }

    if (effort.status === "done" && effort.evaluation) {
      const evalEl = el("div", "effort-evaluation");
      evalEl.append(el("span", "muted", "Implemented Document: "),
                    el("code", "", effort.evaluation));
      section.append(evalEl);
    }

    // effort editor in-place
    if (isEffortEditor && editorId === effort.id) {
      section.append(effortEditorCard(g));
    }

    // The Work item's own documents come first, unlabelled, then (multi-goal only) the goal list,
    // each goal followed by its documents.
    const parentIs = (key) => (d) => effectiveParentId(d.parentId, effMap) === key;
    const docBox = el("div", "effort-docs");
    _renderDocGroup(docBox, g, filteredEffortAdds.filter(parentIs(effort.id)),
                    filteredEffortDocs.filter(parentIs(effort.id)), draft, pending, false,
                    activeEfforts, false);
    section.append(docBox);
    if (isMulti) {
      const list = el("div", "effort-goals");
      goals.forEach((x, i) => {
        const pid = goalParentId(effort.id, x.key);
        const row = el("div", "goal-row");
        const rowHead = el("div", "goal-row-head");
        rowHead.append(el("span", "goal-num", `${i + 1}.`), el("span", "goal-text", x.text));
        if (effort.status === "done") rowHead.append(el("span", "badge badge-done", "Done"));
        row.append(rowHead);
        const goalDocs = el("div", "effort-docs goal-docs");
        _renderDocGroup(goalDocs, g, filteredEffortAdds.filter(parentIs(pid)),
                        filteredEffortDocs.filter(parentIs(pid)), draft, pending, false,
                        activeEfforts, false);
        row.append(goalDocs);
        list.append(row);
      });
      section.append(list);
    }

    box.append(section);
    renderedSections++;
  }

  if (!q && renderedSections === 0) {
    const hiddenCount = Object.values(effMap).filter((e) => e.hidden && e._status !== "remove").length;
    if (hiddenCount > 0) {
      box.append(el("div", "empty-state", `${hiddenCount} work item${hiddenCount === 1 ? " is" : "s are"} hidden — open Hidden (${hiddenCount}) above to view.`));
    }
  }

  if (q && renderedSections === 0) {
    box.append(el("div", "empty-state", "No documents match."));
  }
}

function _renderDocGroup(container, g, draftAdds, registryDocs, draft, pending, showEmpty, activeEfforts, isUnassigned) {
  const isEditorOpen = openEditor && openEditor.where === "registry" && openEditor.kind === "doc";
  for (const doc of draftAdds) {
    if (isEditorOpen && openEditor.vals.id === doc.id) {
      container.append(editorCard(g));
    } else {
      container.append(registryRow(g, doc, "add", pending, activeEfforts, isUnassigned));
    }
  }
  if (showEmpty && !registryDocs.length && !draftAdds.length && !openEditor) {
    container.append(el("div", "empty-state", "No documents mapped yet — Add one or Map from Discovery."));
  }
  for (const doc of registryDocs) {
    if (isEditorOpen && openEditor.vals.id === doc.id) {
      container.append(editorCard(g)); continue;
    }
    const removed = !!draft.remove[doc.id];
    const edited = draft.edit[doc.id];
    const status = removed ? "remove" : (edited ? "edit" : "mapped");
    container.append(registryRow(g, edited || doc, status, pending, activeEfforts, isUnassigned));
  }
}

// F5 of the console usability audit: the registry used to be a flex column of
// variable-height blocks with no shared column edges — an ID and three buttons could
// end up wrapped onto their own line. It's a grid now (registryHeaderRow below defines
// the matching header), four cells per row: name, description, date, id+actions.
function registryRow(g, doc, status, pending, activeEfforts, isUnassigned) {
  const isPending = pending.has(doc.id);
  const row = el("div", "registry-row " + status + (isPending ? " pending" : ""));

  const nameCell = el("div", "rrow-cell rrow-name");
  if (isUnassigned && !isPending && status !== "remove") {
    const cb = el("input"); cb.type = "checkbox";
    cb.checked = registrySel.has(doc.id);
    cb.onchange = () => {
      if (cb.checked) registrySel.add(doc.id);
      else registrySel.delete(doc.id);
      renderRegistryRows(g);
    };
    nameCell.append(cb);
  }
  const contentWrap = el("span", "rrow-name-content");
  const name = el("span", "rrow-name-text" + (status === "remove" ? " struck" : ""), doc.name);
  contentWrap.append(name);
  const badge = { add: "Pending add", edit: "Pending edit", remove: "Pending remove" }[status];
  if (badge) contentWrap.append(el("span", "badge draft", badge));
  if (isPending) contentWrap.append(el("span", "badge pending", "Awaiting review"));
  nameCell.append(contentWrap);

  const descCell = el("div", "rrow-cell rrow-desc");
  if (doc.description) descCell.append(el("div", "registry-desc muted", doc.description));
  if (doc.keywords) {
    const chips = el("div", "doc-tags");
    doc.keywords.split(",").forEach((t) => {
      const c = t.trim(); if (c) chips.append(el("span", "tag-chip muted", c));
    });
    descCell.append(chips);
  }

  const dateCell = el("div", "rrow-cell rrow-date");
  if (doc.dateModified) dateCell.append(el("span", "muted num", doc.dateModified));

  const actionsCell = el("div", "rrow-cell rrow-actions");
  const openUrl = doc.webUrl || `https://drive.google.com/open?id=${doc.id}`;
  const openLink = el("a", "staged-link", "Open");
  openLink.target = "_blank"; openLink.rel = "noopener"; openLink.href = openUrl;
  actionsCell.append(openLink);

  if (activeEfforts && activeEfforts.length > 0 && status !== "remove" && !isPending) {
    const moveSel = el("select", "graph-select rrow-move-select");
    moveSel.title = "Move document to effort";
    moveSel.setAttribute("aria-label", "Move document to");
    const byId = Object.fromEntries(activeEfforts.map((e) => [e.id, e]));
    fillParentSelect(moveSel, parentOptions(activeEfforts, "Unassigned"),
                     effectiveParentId(doc.parentId, byId));
    moveSel.onchange = () => {
      draftUpsert(g.slug, { ...doc, parentId: moveSel.value }, status === "add");
      renderGraph();
    };
    actionsCell.append(moveSel);
  }

  const actions = el("span", "row-actions");
  if (status === "remove" || status === "add" || status === "edit") {
    const undo = el("button", "ghost tiny", "Undo");
    undo.onclick = () => { draftUndo(g.slug, doc.id); renderGraph(); };
    actions.append(undo);
  }
  if (status !== "remove" && !isPending) {
    const edit = el("button", "ghost tiny", "Edit");
    edit.onclick = () => {
      openEditor = { where: "registry", lockId: true, kind: "doc",
                     vals: { id: doc.id, name: doc.name,
                             description: doc.description || "", dateModified: doc.dateModified,
                             keywords: doc.keywords || "", parentId: doc.parentId || "",
                             type: doc.type || "" } };
      renderRegistryRows(g);
    };
    actions.append(edit);
    if (status !== "add") {   // a draft add is undone, not removed — it isn't in the registry yet
      const rm = el("button", "ghost tiny danger", "Remove");
      rm.title = "Schedule this mapping for removal from the registry";
      rm.onclick = () => { draftRemove(g.slug, doc); renderGraph(); };
      actions.append(rm);
    }
  }
  actionsCell.append(actions);

  row.append(nameCell, descCell, dateCell, actionsCell);
  return row;
}

// One shared column header — column widths are defined once on .registry-row /
// .registry-header-row (style.css) so header and body cells align exactly. The trailing
// cell labels the actions column, which is intentionally unlabelled visually.
function registryHeaderRow() {
  const row = el("div", "registry-header-row");
  row.append(
    el("span", "", "Document name"),
    el("span", "", "Description"),
    el("span", "", "Date"),
    el("span", "sr-only", "Actions"),
  );
  return row;
}

// One inline editor for a document: manual add, staged "Tweak & map", or editing a mapped doc.
// Inputs are local until Apply, so typing never triggers a re-render (focus-safe).
function editorCard() {
  const g = (STATE.graphs || []).find((x) => x.slug === graphSlug);
  const card = el("div", "inline-editor");
  const vals = openEditor.vals;
  const inputs = {};
  const field = (key, label, ph, type, readonly) => {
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
  field("id", "Drive ID", "1AbC…xyz", "text", openEditor.lockId);
  field("name", "Title", "Forecast UI Spec");
  field("description", "Description", "one-line summary");
  field("dateModified", "Modified", "", "date");
  field("keywords", "Tags", "strategy, Q4, draft");
  // Type dropdown over the supported kinds (a new document arrives preset to "document").
  // An existing entry keeps what it has: an untyped one offers "(unset)" rather than being
  // silently typed on edit, and a kind a store reported outside the list stays selectable.
  {
    const wrap = el("div", "graph-field");
    wrap.append(el("label", "", "Type"));
    const sel = el("select", "graph-select");
    const cur = vals.type || "";
    const kinds = [...(STATE.known_doc_types || ["document"])];
    if (cur && !kinds.includes(cur)) kinds.push(cur);
    if (!cur) kinds.unshift("");
    for (const k of kinds) {
      const opt = el("option"); opt.value = k; opt.textContent = k || "(unset)";
      if (k === cur) opt.selected = true;
      sel.append(opt);
    }
    wrap.append(sel); card.append(wrap); inputs.type = sel;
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
    const sel = el("select", "graph-select");
    fillParentSelect(sel, parentOptions(effortList, "Project root"),
                     effectiveParentId(vals.parentId, effMap));
    wrap.append(sel); card.append(wrap); inputs.parentId = sel;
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
  const apply = el("button", "accept tiny", "Apply");
  apply.onclick = () => {
    const doc = { id: inputs.id.value.trim(), name: inputs.name.value.trim(),
                  description: inputs.description.value.trim(),
                  dateModified: inputs.dateModified.value.trim(),
                  keywords: inputs.keywords.value.trim(),
                  type: inputs.type.value.trim(),
                  parentId: inputs.parentId ? inputs.parentId.value : "" };
    if (!doc.id || !doc.name || !doc.dateModified) {
      toast("Drive ID, Title, and Modified are required."); return;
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
    openEditor = null;
    renderGraph();
  };
  const cancel = el("button", "ghost tiny", "Cancel");
  cancel.onclick = () => { openEditor = null; renderGraph(); };
  actions.append(apply, cancel);
  card.append(actions);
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

// Inline editor for adding or editing an effort.
function effortEditorCard(g) {
  const card = el("div", "inline-editor");
  const vals = openEditor.vals;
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
  field("id", "Effort ID (slug)", "auth-rework", openEditor.lockId);
  field("name", "Name", "Auth Rework");
  field("description", "Description", "short summary (optional)");
  field("keywords", "Also known as", "comma-separated aliases");

  // Goal — free-text outcome statement, often a paragraph or two, so a textarea rather than the
  // single-line inputs above. One goal is today's box; "+" breaks it out into a list of goals,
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
  const addGoalBtn = (label, title) => {
    const b = el("button", "ghost tiny goal-add", "+");
    b.type = "button"; b.title = title; b.setAttribute("aria-label", label);
    return b;
  };
  // `focusAt`: index of the list textarea to focus, or -1 for the single Goal textarea.
  const renderGoalArea = (focusAt) => {
    goalWrap.replaceChildren();
    areas = []; singleArea = null;
    if (!goals.length) {
      const head = el("div", "goal-label-row");
      head.append(el("label", "", "Goal"));
      const add = addGoalBtn("Add goal", "Break this goal out into a list of goals");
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
      const rm = el("button", "ghost tiny danger goal-remove", "×");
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
    const add = addGoalBtn("Add goal", "Add another goal");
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
  const apply = el("button", "accept tiny", "Apply");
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
    openEditor = null;
    renderGraph();
  };
  const cancel = el("button", "ghost tiny", "Cancel");
  cancel.onclick = () => { openEditor = null; renderGraph(); };
  actions.append(apply, cancel);
  card.append(actions);
  bindEnterToApply(inputs, apply);
  scrollCardIntoView(card);
  return card;
}

async function openTweak(g, d) {
  openEditor = { where: "staged", lockId: true, kind: "doc", vals: stagedDoc(d) };
  renderStagedRows(g);
  // Identity-fragment prefill (docs/implemented-document-identity.md): fetched AFTER the
  // editor opens so the map-to-effort flow never blocks on a network round trip — a
  // document with no fragment, or a slow/unreachable store, just leaves the field on
  // "Project root" exactly as it did before this existed.
  try {
    const r = await fetch("/api/graph/peek-identity", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug: g.slug, id: d.id,
                             pool: stagedPool === "unassigned" ? "unassigned" : "" }),
    });
    const out = await r.json();
    const effortId = out && out.ok ? (out.effort_id || "") : "";
    // Only apply if this document's editor is still open and untouched — the operator may
    // have cancelled, tweaked another row, or already picked a parent while this was in flight.
    if (effortId && openEditor && openEditor.where === "staged"
        && openEditor.vals && openEditor.vals.id === d.id && !openEditor.vals.parentId) {
      openEditor.vals.parentId = effortId;
      // The fragment names this document an Implemented Document for that effort — offer
      // (never apply) the Done transition. Ticking it stages the effort edit into the SAME
      // draft, so one proposal carries both the mapping and the status change.
      openEditor.vals.implementedFor = effortId;
      renderStagedRows(g);
    }
  } catch (e) {
    // no suggestion — the operator maps by hand, exactly as before this existed
  }
}

// ── persistent proposal dock ──────────────────────────────────────────────────
// #ops-drawer, #graph-dock and #compose all sit fixed at the viewport's bottom edge.
// graph-dock and compose are mutually exclusive (one per tab), but ops-drawer can open
// on top of either from the global Compile/Deploy buttons — so it must stack ABOVE
// whichever of the two is currently showing, never cover it. Called any time a dock's
// visibility or height changes.
function repositionOpsDrawer() {
  const drawer = $("ops-drawer");
  if (!drawer) return;
  const graphDock = $("graph-dock");
  const compose = $("compose");
  let offset = 0;
  if (graphDock && !graphDock.hidden) offset = graphDock.getBoundingClientRect().height;
  else if (compose && !compose.hidden) offset = compose.getBoundingClientRect().height;
  drawer.style.bottom = offset ? `${offset}px` : "";
}

function updateGraphDock() {
  const dock = $("graph-dock");
  if (!dock) return;
  const onGraph = !$("view-graph").hidden;
  const c = graphSlug ? draftCounts(graphSlug) : { adds: 0, edits: 0, removes: 0 };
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
  $("graph-dock-summary").textContent = `${graphSlug}: ${parts.join(" · ")}`;
  repositionOpsDrawer();
}

async function proposeGraphDraft(slug = graphSlug, reason = null, autoAccept = false) {
  if (!slug) return;
  const d = draftFor(slug);
  // A staged document may name a goal the same draft removes; send where it will land, or the whole
  // proposal is refused. Registry documents the operator never staged are re-homed by the server.
  const pg = (STATE.graphs || []).find((x) => x.slug === slug);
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

function discardGraphDraft(slug = graphSlug, after = renderGraph) {
  if (!slug || !draftTotal(slug)) return;
  draftClear(slug);
  openEditor = null;
  toast("Draft discarded.");
  after();
}

// ── New prompt form ───────────────────────────────────────────────────────────
let newPromptOpen = false;
let newPromptDraftBody = "";
let newPromptFieldDraft = { name: "", description: "", version: "", category: "", targets: null };

function resetNewPromptDraft() {
  newPromptOpen = false;
  newPromptDraftBody = "";
  newPromptFieldDraft = { name: "", description: "", version: "", category: "", targets: null };
}

function newPromptForm() {
  const wrap = el("div", "new-skill-form");
  wrap.append(el("h3", "", "New prompt"));

  const inputs = {};
  const field = (key, label, ph) => {
    const f = el("div", "graph-field");
    f.append(el("label", "", label));
    const inp = el("input");
    inp.type = "text";
    if (ph) inp.placeholder = ph;
    f.append(inp);
    wrap.append(f);
    inputs[key] = inp;
    return inp;
  };
  const nameInput = field("name", "Name (slug)", "my-new-prompt");
  nameInput.value = newPromptFieldDraft.name;
  nameInput.addEventListener("input", () => { newPromptFieldDraft.name = nameInput.value; });
  const descInput = field("description", "Description", "One-line summary");
  descInput.value = newPromptFieldDraft.description;
  descInput.addEventListener("input", () => { newPromptFieldDraft.description = descInput.value; });
  const verInput = field("version", "Version", "1.0.0");
  verInput.value = newPromptFieldDraft.version;
  verInput.addEventListener("input", () => { newPromptFieldDraft.version = verInput.value; });
  const catInput = field("category", "Category", "general");
  catInput.value = newPromptFieldDraft.category;
  catInput.addEventListener("input", () => { newPromptFieldDraft.category = catInput.value; });

  const focusNext = (next) => (e) => { if (e.key === "Enter") { e.preventDefault(); next.focus(); } };
  nameInput.addEventListener("keydown", focusNext(descInput));
  descInput.addEventListener("keydown", focusNext(verInput));
  verInput.addEventListener("keydown", focusNext(catInput));

  const targetsWrap = el("div", "graph-field");
  targetsWrap.append(el("label", "", "Targets (optional — leave empty for console-only)"));
  const targetsRow = el("div", "target-checks");
  const targetBoxes = {};
  for (const t of (STATE.known_targets || [])) {
    const label = el("label", "target-check");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = t;
    if (newPromptFieldDraft.targets) cb.checked = newPromptFieldDraft.targets.includes(t);
    cb.onchange = () => {
      newPromptFieldDraft.targets = (STATE.known_targets || []).filter((tt) => targetBoxes[tt].checked);
    };
    label.append(cb, document.createTextNode(" " + t));
    targetsRow.append(label);
    targetBoxes[t] = cb;
  }
  targetsWrap.append(targetsRow);
  wrap.append(targetsWrap);

  const editor = buildContextualEditor({
    value: newPromptDraftBody,
    onInput(value) { newPromptDraftBody = value; },
    statusText(value) { return `${value.length.toLocaleString()} chars · new prompt body`; },
  });
  wrap.append(editor.root);

  const actions = el("div", "detail-actions");
  const reason = el("input");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged on accept)";
  const create = el("button", "accept", "Create prompt");
  create.onclick = async () => {
    const targets = Object.keys(targetBoxes).filter((t) => targetBoxes[t].checked);
    const fm = { description: descInput.value.trim(), version: verInput.value.trim(), category: catInput.value.trim(), targets };
    const res = await fetch("/api/prompts/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: nameInput.value.trim(),
        frontmatter: fm,
        body: editor.textarea.value,
        reason: reason.value,
      }),
    });
    const out = await res.json();
    if (out.ok) {
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      resetNewPromptDraft();
      await refresh();
    } else {
      toast(`Error: ${out.error}`, 5000);
    }
  };
  const cancel = el("button", "ghost", "Cancel");
  cancel.onclick = () => { resetNewPromptDraft(); renderPrompts(); };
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
  for (const s of STATE.prompts.skills) {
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
  for (const p of STATE.prompts.prompts) {
    out.push({
      key: `prompt:${p.name}`, kind: "prompt", ident: p.name, name: p.name, label: p.name,
      desc: p.description || "", catName: p.category,
      meta: p.description || "", targets: p.targets || [], body: p.body,
      fm: p.frontmatter || {},
      group: `prompt:${p.category}`,
      groupLabel: catLabels[p.category] || p.category.replace(/^./, (c) => c.toUpperCase()),
      search: `${p.name} ${p.description || ""} ${p.body}`.toLowerCase(),
      favorited: !!p.favorited,
      deploysHere: p.deploys_here !== false,
    });
  }
  const labels = { identity: "Identity", context: "Context", projects: "Projects" };
  for (const p of STATE.prompts.partials) {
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

function renderPrompts() {
  PROMPTS = buildPrompts();
  PMAP = new Map(PROMPTS.map((p) => [p.key, p]));
  pruneKeys();                 // drop keys for prompts that no longer exist
  seedServerFavorites();       // pick up pins made from another session/device
  renderChips();
  renderList();
  renderDetail();
  renderCompose();
}

// prompt_index() only tracks .favorited on skills/prompts (registry/local/prompt-
// favorites.yaml has no per-partial entries), so this is a one-way, additive merge —
// it never removes a local pin, only adds ones the server knows about that this
// session hasn't seen yet. A real unfavorite always goes through toggleFavorite(),
// which tells the server directly.
function seedServerFavorites() {
  let changed = false;
  for (const p of PROMPTS) {
    if (p.favorited && !favorites.includes(p.key)) { favorites.push(p.key); changed = true; }
  }
  if (changed) store.set(LS.favorites, favorites);
}

function pruneKeys() {
  favorites = favorites.filter((k) => PMAP.has(k));
  recents = recents.filter((k) => PMAP.has(k));
  compose.items = compose.items.filter((k) => PMAP.has(k));
  for (const k of Object.keys(drafts)) if (!PMAP.has(k)) delete drafts[k];
  for (const k of Object.keys(draftBase)) if (!PMAP.has(k)) delete draftBase[k];
  if (selectedKey && !PMAP.has(selectedKey)) selectedKey = null;
}

// ── left pane: filterable, collapsible, with Favorites + Recent pinned on top ──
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
  const scoped = PROMPTS.filter(inScope);
  if (PROMPTS.some((p) => !p.deploysHere)) {
    for (const [label, all, title] of [
      ["My machines", false, "Only prose a machine in your registry would actually receive"],
      ["All", true, "Everything in the registry, including prose no machine of yours receives"],
    ]) {
      const active = promptShowAll === all;
      const c = el("button", "chip" + (active ? " active" : ""), label);
      c.title = title;
      c.setAttribute("aria-pressed", String(active));
      c.onclick = () => { promptShowAll = all; filterChip = "all"; renderChips(); renderList(); };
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
  if (!chips.some(([id]) => id === filterChip)) filterChip = "all";
  for (const [id, label] of chips) {
    const c = el("button", "chip" + (filterChip === id ? " active" : ""), label);
    c.onclick = () => { filterChip = id; renderChips(); renderList(); };
    box.append(c);
  }
}

function inScope(p) {
  return promptShowAll || p.deploysHere;
}

function chipAllows(p) {
  if (!inScope(p)) return false;
  if (filterChip === "all") return true;
  if (filterChip === "skill") return p.kind === "skill";
  if (filterChip === "prompt") return p.kind === "prompt";
  return p.kind === "partial" && p.catName === filterChip;
}

function renderList() {
  const list = $("prompt-list");
  const q = $("search").value.trim().toLowerCase();
  const matches = (p) => (!q || p.search.includes(q)) && chipAllows(p);
  list.replaceChildren();

  const newBtnWrap = el("div", "list-actions-wrap");
  const newBtn = el("button", "new-skill-btn", "+ New prompt");
  newBtn.onclick = () => {
    selectedKey = null;
    newPromptOpen = true;
    renderPrompts();
  };
  newBtnWrap.append(newBtn);
  list.append(newBtnWrap);

  const pick = (keys) => keys.map((k) => PMAP.get(k)).filter(Boolean).filter(matches);
  const favs = pick(favorites);
  const recs = pick(recents).filter((p) => !favorites.includes(p.key));
  if (favs.length) appendSection(list, "_fav", "★ Favorites", favs);
  if (recs.length) appendSection(list, "_recent", "⮌ Recently used", recs);

  const groups = new Map();
  for (const p of PROMPTS) {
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

let favManageMode = false;      // Favorites section: "Manage" mode (checkboxes, no drag)
let favSelection = new Set();   // keys checked while in manage mode

function appendSection(list, gid, label, items) {
  const isCollapsed = !!collapsed[gid];
  const isFav = gid === "_fav";
  const header = el("div", "list-group");
  header.append(el("span", "caret", isCollapsed ? "▸" : "▾"),
                el("span", "list-group-label", label),
                el("span", "list-count", String(items.length)));
  if (isFav && items.length) {
    const manageBtn = el("button", "chip tiny fav-manage-btn", favManageMode ? "Done" : "Manage");
    manageBtn.onclick = (e) => {
      e.stopPropagation();
      favManageMode = !favManageMode;
      if (!favManageMode) favSelection.clear();
      renderList();
    };
    header.append(manageBtn);
  }
  header.onclick = () => {
    collapsed[gid] = !isCollapsed;
    store.set(LS.collapsed, collapsed);
    renderList();
  };
  list.append(header);
  if (isCollapsed) return;
  if (isFav && favManageMode && items.length) {
    const bar = el("div", "fav-manage-bar");
    const unpinBtn = el("button", "chip tiny", `Unpin selected (${favSelection.size})`);
    unpinBtn.disabled = favSelection.size === 0;
    unpinBtn.onclick = () => {
      for (const key of favSelection) toggleFavorite(key);
      favSelection.clear();
      renderList();
    };
    bar.append(unpinBtn);
    list.append(bar);
  }
  for (const p of items) list.append(listRow(p, isFav));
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
  if (drafts[key] == null) return [];
  const edited = el("span", "state-badge edited", "E");
  edited.title = "Unsaved draft — edited since the registry copy";
  edited.setAttribute("aria-label", "Edited");
  const out = [edited];
  if (draftBase[key] != null && draftBase[key] !== body) {
    const stale = el("span", "state-badge stale", "M");
    stale.title = "The registry file changed since this draft was started — review "
      + "before saving, the old base is no longer what Save to Inbox would diff against.";
    stale.setAttribute("aria-label", "Base moved");
    out.push(stale);
  }
  return out;
}

function listRow(p, isFavSection = false) {
  const row = el("div", "list-row" + (p.key === selectedKey ? " active" : ""));
  row.dataset.key = p.key;
  const pinned = favorites.includes(p.key);
  const manageActive = isFavSection && favManageMode;

  if (manageActive) {
    const cb = el("input");
    cb.type = "checkbox";
    cb.className = "fav-select-cb";
    cb.checked = favSelection.has(p.key);
    cb.onclick = (e) => e.stopPropagation();
    cb.onchange = () => {
      if (cb.checked) favSelection.add(p.key); else favSelection.delete(p.key);
      renderList();
    };
    row.append(cb);
  } else {
    const star = el("button", "row-star" + (pinned ? " on" : ""), pinned ? "★" : "☆");
    star.title = pinned ? "Unpin from Favorites" : "Pin to Favorites";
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
  if (compose.items.includes(p.key)) line1.append(el("span", "row-tag", "compose"));
  col.append(line1);
  if (p.desc) {
    const desc = el("span", "row-desc", p.desc);
    desc.title = p.desc;
    col.append(desc);
  }

  row.append(col);

  if (!manageActive) {
    const rowCopy = el("button", "row-copy ghost tiny", "Copy");
    rowCopy.title = "Copy prompt body";
    rowCopy.onclick = (e) => {
      e.stopPropagation();
      copyPrompt(p);
      pushRecent(p.key);
    };
    row.append(rowCopy);
  }

  if (isFavSection && !favManageMode) {
    // Native HTML5 drag-and-drop reorders `favorites` in place — no library needed.
    row.draggable = true;
    row.ondragstart = (e) => {
      e.dataTransfer.setData("text/plain", p.key);
      row.classList.add("dragging");
    };
    row.ondragend = () => row.classList.remove("dragging");
    row.ondragover = (e) => { e.preventDefault(); row.classList.add("drag-over"); };
    row.ondragleave = () => row.classList.remove("drag-over");
    row.ondrop = (e) => {
      e.preventDefault();
      row.classList.remove("drag-over");
      const draggedKey = e.dataTransfer.getData("text/plain");
      if (!draggedKey || draggedKey === p.key) return;
      const from = favorites.indexOf(draggedKey);
      const to = favorites.indexOf(p.key);
      if (from < 0 || to < 0) return;
      favorites.splice(from, 1);
      favorites.splice(to, 0, draggedKey);
      store.set(LS.favorites, favorites);
      renderList();
    };
  }

  row.onclick = manageActive ? undefined : () => selectPrompt(p.key);
  return row;
}

function setActiveRow() {
  for (const row of $("prompt-list").querySelectorAll(".list-row"))
    row.classList.toggle("active", row.dataset.key === selectedKey);
}

// ── right pane: the editable detail / proposal editor ─────────────────────────
function selectPrompt(key) {
  selectedKey = key;
  setActiveRow();      // cheap highlight, preserves list scroll
  renderDetail();
}

// ── Contextual Return Bar: lets a "jump to edit" flow (e.g. Skills card → Edit Base
// Prompt) return to where it came from. Persisted so a refresh doesn't lose it;
// re-verified against live STATE at render time so it never restores against a
// deleted/renamed origin (accept/deploy/sync can remove the thing we'd return to) —
// no hashing or timestamps needed, an existence recheck is enough.
let editorOrigin = store.get(LS.editorOrigin, null);   // {tab, key, scrollY} | null

function openContextualEditor({ kind, ident, returnTab, returnExtra }) {
  if (returnTab) {
    editorOrigin = { tab: returnTab, key: `${kind}:${ident}`, scrollY: window.scrollY,
                     ...(returnExtra || {}) };
    store.set(LS.editorOrigin, editorOrigin);
  }
  filterChip = "all";
  showTab("prompts");
  renderChips();
  renderList();
  selectPrompt(`${kind}:${ident}`);
}

function originStillValid() {
  if (!editorOrigin) return false;
  const sep = editorOrigin.key.indexOf(":");
  const kind = editorOrigin.key.slice(0, sep), ident = editorOrigin.key.slice(sep + 1);
  if (kind === "skill") return (STATE?.prompts?.skills || []).some((s) => s.name === ident);
  if (kind === "prompt") return (STATE?.prompts?.prompts || []).some((p) => p.name === ident);
  return false;
}

function renderReturnBar(box, key) {
  if (!editorOrigin || editorOrigin.key !== key) return;
  if (!originStillValid()) { editorOrigin = null; store.set(LS.editorOrigin, null); return; }
  const label = editorOrigin.tab.charAt(0).toUpperCase() + editorOrigin.tab.slice(1);
  const bar = el("div", "return-bar", `← Return to ${label}`);
  bar.onclick = () => {
    const { tab, scrollY } = editorOrigin;
    editorOrigin = null;
    store.set(LS.editorOrigin, null);
    showTab(tab);
    window.scrollTo(0, scrollY || 0);
  };
  box.append(bar);
}

// ── Contextual Editor: the shared textarea+gutter+toolbar+preview editing surface,
// used by the Prompt Library detail pane (below) and the Skills tab's skill editor.
// A caller owns everything around it — header, status text, action row — since those
// differ per context (Save-to-inbox/Revert here, Save-as-new-skill/Cancel there); this
// only owns the editing surface itself.
//
// opts: { value: string, onInput(newValue), statusText(value) -> string,
//         isModified?() -> bool, hideFullscreen?: bool }
// returns: { root, textarea, refreshStatus() }
function buildContextualEditor(opts) {
  const root = el("div", "ce-root");
  const ta = el("textarea");
  ta.spellcheck = false;
  ta.value = opts.value;

  // ── markdown toolbar: wraps the selection (or inserts at the cursor) — plain
  // textarea selection splicing, no editor library needed. ──────────────────────
  function wrapSelection(before, after) {
    const start = ta.selectionStart, end = ta.selectionEnd;
    const sel = ta.value.slice(start, end);
    ta.value = ta.value.slice(0, start) + before + sel + after + ta.value.slice(end);
    ta.selectionStart = start + before.length;
    ta.selectionEnd = start + before.length + sel.length;
    ta.dispatchEvent(new Event("input"));
    ta.focus();
  }
  function prefixLines(prefix) {
    const start = ta.selectionStart, end = ta.selectionEnd;
    const lineStart = ta.value.lastIndexOf("\n", start - 1) + 1;
    let lineEnd = ta.value.indexOf("\n", end);
    if (lineEnd < 0) lineEnd = ta.value.length;
    const block = ta.value.slice(lineStart, lineEnd);
    const prefixed = block.split("\n").map((l) => prefix + l).join("\n");
    ta.value = ta.value.slice(0, lineStart) + prefixed + ta.value.slice(lineEnd);
    ta.selectionStart = lineStart;
    ta.selectionEnd = lineStart + prefixed.length;
    ta.dispatchEvent(new Event("input"));
    ta.focus();
  }
  const toolbar = el("div", "editor-toolbar");
  const tbtn = (icon, title, action) => {
    const b = el("button", "tiny ghost icon-btn", icon);
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    b.onclick = (e) => { e.preventDefault(); action(); };
    return b;
  };
  toolbar.append(
    tbtn("B", "Bold", () => wrapSelection("**", "**")),
    tbtn("I", "Italic", () => wrapSelection("_", "_")),
    tbtn("</>", "Inline code", () => wrapSelection("`", "`")),
    tbtn("🔗", "Link", () => wrapSelection("[", "](url)")),
    tbtn("H", "Heading", () => prefixLines("## ")),
    tbtn("≡", "Bulleted list", () => prefixLines("- ")),
    el("span", "toolbar-divider"),
  );
  const previewToggle = el("button", "tiny ghost", "Preview");
  previewToggle.type = "button";
  toolbar.append(previewToggle);

  // Fullscreen toggle — a pure CSS class swap (.ce-root.fullscreen fixes the whole
  // editor over the viewport), no layout library needed. Escape exits from anywhere,
  // matching the convention every other overlay in this app already uses (cmdk, drawers).
  const fullscreenToggle = tbtn("⤢", "Toggle fullscreen", () => {
    root.classList.toggle("fullscreen");
    fullscreenToggle.classList.toggle("active", root.classList.contains("fullscreen"));
    ta.focus();
  });
  // `hideFullscreen`: a host that is already full-size (the file workspace) has nothing to
  // expand into, so the toggle and its Escape handler are not attached at all.
  if (!opts.hideFullscreen) {
    toolbar.append(fullscreenToggle);
    // Scoped to `root` (not document) so it only ever fires while focus is somewhere
    // inside this editor instance, and needs no manual teardown — once a re-render
    // detaches `root` from the DOM, it stops receiving bubbled events on its own.
    root.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && root.classList.contains("fullscreen")) {
        root.classList.remove("fullscreen");
        fullscreenToggle.classList.remove("active");
      }
    });
  }

  const editorWrap = el("div", "editor-wrap");
  const gutter = el("div", "line-nums");
  const preview = el("div", "md-preview");
  preview.hidden = true;

  function syncGutter() {
    const n = ta.value === "" ? 1 : ta.value.split("\n").length;
    gutter.textContent = Array.from({length: n}, (_, i) => i + 1).join("\n");
    gutter.scrollTop = ta.scrollTop;
  }

  // The one deliberate, narrowly-scoped exception to this file's "textContent only,
  // never innerHTML" rule (see the header comment) — a sanitized markdown preview.
  // window.marked's output ALWAYS passes through window.DOMPurify.sanitize()
  // before touching the DOM; never used for candidate/registry raw text elsewhere.
  // breaks: true keeps the single-newline-is-a-line-break feel prompts were written
  // against; marked itself does no sanitizing, which is DOMPurify's job below.
  function updatePreview() {
    if (preview.hidden) return;
    const html = window.marked ? window.marked.parse(ta.value, {gfm: true, breaks: true}) : "";
    preview.innerHTML = window.DOMPurify ? window.DOMPurify.sanitize(html) : "";
  }

  previewToggle.onclick = () => {
    preview.hidden = !preview.hidden;
    previewToggle.classList.toggle("active", !preview.hidden);
    editorWrap.classList.toggle("with-preview", !preview.hidden);
    updatePreview();
  };

  function refreshStatus() {
    let cursor = "";
    if (document.activeElement === ta) {
      const before = ta.value.slice(0, ta.selectionStart);
      const ln = before.split("\n");
      cursor = ` · Ln ${ln.length}, Col ${ln[ln.length - 1].length + 1}`;
    }
    status.textContent = opts.statusText(ta.value) + cursor;
    status.classList.toggle("modified", !!(opts.isModified && opts.isModified()));
  }

  ta.oninput = () => {
    syncGutter();
    updatePreview();
    opts.onInput(ta.value);
    refreshStatus();
  };
  ta.addEventListener("scroll", () => { gutter.scrollTop = ta.scrollTop; });
  ta.addEventListener("click", refreshStatus);
  ta.addEventListener("keyup", refreshStatus);
  ta.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    e.preventDefault();
    const start = ta.selectionStart, end = ta.selectionEnd;
    ta.value = ta.value.slice(0, start) + "  " + ta.value.slice(end);
    ta.selectionStart = ta.selectionEnd = start + 2;
    ta.dispatchEvent(new Event("input"));
  });

  editorWrap.append(gutter, ta, preview);
  syncGutter();
  const status = el("div", "detail-status muted");
  root.append(toolbar, editorWrap, status);
  refreshStatus();

  return { root, textarea: ta, refreshStatus };
}

// parent skill's raw body (mirrors review.py's _ORG_ROLE_HEADING_RE parsing) so the
// dropdown works without depending on orgData, which only covers org_domain skills and
// may not be fetched yet when a skill is opened from the Prompt Library. ────────────
const EXT_ROLE_HEADING_RE = /^###\s+(.+?)\s+—\s+.+$/;

// roleVal)` fires after any user change (including the automatic role reset when the
// parent skill changes) — callers use it to persist drafts or refresh dependent UI
// (e.g. the New Skill form's target checkboxes). Preselects `currentSkill`/`currentRole`
// even if they no longer resolve (stale registry state), injecting them as an extra
// option rather than silently discarding the saved value.
function fieldWrap(label, node) {
  const f = el("div", "graph-field");
  f.append(el("label", "", label));
  f.append(node);
  return f;
}

// ── metadata panel: structured frontmatter fields for skills/prompts — no raw YAML
// ever reaches the operator. Server (propose_meta_edit) reassembles the frontmatter
// from these fields; partials carry none of this (body-only, as before). ────────────
function metaCurrent(p) {
  return { ...(p.fm || {}), ...(metaDrafts[p.key] || {}) };
}

function metaModified(p) {
  const d = metaDrafts[p.key];
  return !!d && Object.keys(d).length > 0;
}

function buildMetaPanel(p) {
  if (p.kind === "partial") return null;   // partials have no editable frontmatter
  const wrap = el("div", "meta-panel");
  const current = metaCurrent(p);

  const setField = (key, val) => {
    metaDrafts[p.key] = metaDrafts[p.key] || {};
    metaDrafts[p.key][key] = val;
  };

  const textField = (key, label, ph) => {
    const f = el("div", "graph-field");
    f.append(el("label", "", label));
    const inp = el("input");
    inp.type = "text";
    inp.value = current[key] || "";
    if (ph) inp.placeholder = ph;
    inp.oninput = () => { setField(key, inp.value); refreshStatusBadge(); };
    f.append(inp);
    return f;
  };

  // full-width — the auto-fit meta-grid squeezed this to a narrow column
  wrap.append(textField("description", "Description"));

  const grid = el("div", "meta-grid");
  grid.append(textField("version", "Version", "1.0.0"));
  grid.append(textField("category", "Category", "general"));
  wrap.append(grid);
  // — not here, to avoid the same two-tabs-edit-the-same-thing problem Supporting Files had.

  const targetsWrap = el("div", "graph-field");
  targetsWrap.append(el("label", "", "Targets"));
  const targetsRow = el("div", "target-checks");
  const currentTargets = new Set(current.targets || []);
  for (const t of (STATE.known_targets || [])) {
    const label = el("label", "target-check");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = t;
    cb.checked = currentTargets.has(t);
    cb.onchange = () => {
      const next = new Set(current.targets || []);
      if (cb.checked) next.add(t); else next.delete(t);
      setField("targets", [...next]);
      refreshStatusBadge();
    };
    label.append(cb, document.createTextNode(" " + t));
    targetsRow.append(label);
  }
  targetsWrap.append(targetsRow);
  wrap.append(targetsWrap);

  const badge = el("span", "meta-modified-badge" + (metaModified(p) ? "" : " hidden"),
                   "● metadata modified");
  badge.id = "meta-modified-badge";
  wrap.append(badge);
  function refreshStatusBadge() {
    badge.classList.toggle("hidden", !metaModified(p));
  }

  return wrap;
}

// ── skill supporting files — a shared inline editor ─────────────────────────────
// used by both the skill detail pane (Prompt Library) and the New Skill form.
// Mirrors loader._SKILL_RESOURCE_DIRS (the union of the harnesses' conventions).
const RESOURCE_PATH_RE = /^(examples|scripts|references|templates|resources)\/[^/].*[^/]$/;
const RESOURCE_SCRIPT_EXTENSIONS = new Set(["py", "js", "sh", "ps1"]);

function routeForFilename(filename) {
  const ext = (filename.split(".").pop() || "").toLowerCase();
  return (RESOURCE_SCRIPT_EXTENSIONS.has(ext) ? "scripts" : "examples") + "/" + filename;
}

function readFileAsText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error || new Error("read failed"));
    reader.readAsText(file);
  });
}

// U+FFFD (replacement character) is what a UTF-8 decode emits in place of any byte
// sequence it can't decode — a cheap proxy for "this wasn't text to begin with" without
// re-reading the file as raw bytes. Mirrors the server's hard UnicodeDecodeError
// (loader._load_skill_resources) — this is just an earlier, friendlier warning.
const REPLACEMENT_CHAR = String.fromCharCode(0xFFFD);
const NULL_CHAR = String.fromCharCode(0);
function looksBinary(text) {
  return text.includes(NULL_CHAR) || text.includes(REPLACEMENT_CHAR);
}

function buildResourceEditor(getResources, setResources) {
  const wrap = el("div", "resource-editor");
  const list = el("div", "resource-list");
  const fileEditor = el("div", "resource-file-editor hidden");

  function closeFileEditor() { fileEditor.replaceChildren(); fileEditor.classList.add("hidden"); }

  function openFileEditor(path, text) {
    fileEditor.replaceChildren();
    fileEditor.classList.remove("hidden");
    fileEditor.append(el("label", "resource-file-label", path));
    const ta = document.createElement("textarea");
    ta.className = "resource-textarea";
    ta.value = text;
    fileEditor.append(ta);
    const actions = el("div", "detail-actions");
    const saveBtn = el("button", "tiny accept", "Save file");
    saveBtn.onclick = () => {
      setResources({ ...getResources(), [path]: ta.value });
      closeFileEditor();
      renderRows();
    };
    const cancelBtn = el("button", "tiny ghost", "Cancel");
    cancelBtn.onclick = closeFileEditor;
    actions.append(saveBtn, cancelBtn);
    fileEditor.append(actions);
  }

  function renderRows() {
    list.replaceChildren();
    const res = getResources();
    const paths = Object.keys(res).sort();
    if (!paths.length) list.append(el("div", "muted", "No supporting files."));
    for (const path of paths) {
      const row = el("div", "resource-row");
      row.append(el("span", "resource-path", path));
      const editBtn = el("button", "tiny", "Edit");
      editBtn.onclick = () => openFileEditor(path, res[path]);
      const delBtn = el("button", "tiny ghost", "×");
      delBtn.title = "Delete this file";
      delBtn.onclick = () => {
        const next = { ...getResources() };
        delete next[path];
        setResources(next);
        renderRows();
      };
      row.append(editBtn, delBtn);
      list.append(row);
    }
  }

  const addRow = el("div", "resource-add-row");
  const pathInput = el("input");
  pathInput.type = "text";
  pathInput.placeholder = "examples/sample.md or scripts/validate.sh";
  const addBtn = el("button", "ghost tiny", "+ Add file");
  addBtn.onclick = () => {
    const p = pathInput.value.trim();
    if (!RESOURCE_PATH_RE.test(p)) {
      toast("Path must be under examples/, scripts/, references/, templates/ or resources/ — e.g. examples/sample.md", 4000);
      return;
    }
    pathInput.value = "";
    openFileEditor(p, "");
  };
  addRow.append(pathInput, addBtn);

  const uploadInput = document.createElement("input");
  uploadInput.type = "file";
  uploadInput.multiple = true;
  uploadInput.hidden = true;
  uploadInput.onchange = async () => {
    const files = Array.from(uploadInput.files || []);
    uploadInput.value = "";   // allow re-selecting the same file(s) later
    let current = getResources();
    let changed = false;
    for (const file of files) {
      let text;
      try {
        text = await readFileAsText(file);
      } catch (e) {
        toast(`Could not read ${file.name} — skipped.`, 4000);
        continue;
      }
      if (looksBinary(text)) {
        toast(`${file.name} looks like a binary file — only UTF-8 text is supported here, skipped.`, 5000);
        continue;
      }
      const path = routeForFilename(file.name);
      if (current[path] !== undefined) toast(`Replaced existing ${path}`, 3000);
      current = { ...current, [path]: text };
      changed = true;
    }
    if (changed) {
      setResources(current);
      renderRows();
    }
  };
  const uploadBtn = el("button", "ghost tiny", "Upload file(s)");
  uploadBtn.title = "Pick one or more UTF-8 text files — routed to examples/ or scripts/ by extension";
  uploadBtn.onclick = () => uploadInput.click();
  addRow.append(uploadBtn, uploadInput);

  wrap.append(list, addRow, fileEditor);
  renderRows();
  return wrap;
}

// ── the full-size file workspace ─────────────────────────────────────────────
// ONE surface for editing a definition's files: a file list on the left, the Contextual
// Editor filling the rest. Hosts: a skill (SKILL.md + supporting files) and an agent (its
// one definition file). The host owns the data and everything around it (Reason, Save,
// Revert, Close); this owns only list + editor, and funnels every keystroke through
// `setText`, so switching files can never lose what was typed — the host's draft maps are
// the single source of truth, never the textarea.
//
// opts: { files() -> [path], selected, onSelect?(path), getText(path), setText(path, value),
//         isModified(path) -> bool, statusText(path, value) -> string, onChange?(),
//         canAddRemove?, fixed? (the path that can never be deleted), addFile?(path, text),
//         removeFile?(path) }
// returns: { root, current() -> path }
function buildFileWorkspace(opts) {
  const root = el("div", "file-workspace");
  const side = el("div", "fw-side");
  const list = el("div", "fw-list");
  const pane = el("div", "fw-pane");
  side.append(list);
  root.append(side, pane);
  let selected = opts.selected;
  const dots = {};

  function refreshDot(path) { if (dots[path]) dots[path].hidden = !opts.isModified(path); }

  function select(path) {
    selected = path;
    if (opts.onSelect) opts.onSelect(path);
    renderList();
    renderEditor();
  }

  function renderList() {
    list.replaceChildren();
    for (const k of Object.keys(dots)) delete dots[k];
    const all = opts.files();
    if (!all.includes(selected)) selected = all[0];
    for (const path of all) {
      const row = el("div", "fw-row" + (path === selected ? " active" : ""));
      const pick = el("button", "fw-file", "");
      pick.type = "button";
      if (path === selected) pick.setAttribute("aria-current", "true");
      pick.append(el("span", "fw-name", path));
      const dot = el("span", "fw-dot", "●");
      dot.title = "Edited"; dot.setAttribute("aria-label", "Edited");
      dot.hidden = !opts.isModified(path);
      dots[path] = dot;
      pick.append(dot);
      pick.onclick = () => select(path);
      row.append(pick);
      if (opts.canAddRemove && path !== opts.fixed) {
        const del = el("button", "tiny ghost fw-del", "×");
        del.type = "button";
        del.title = `Delete ${path}`;
        del.setAttribute("aria-label", `Delete ${path}`);
        del.onclick = () => {
          opts.removeFile(path);
          if (opts.onChange) opts.onChange();
          renderList();
          renderEditor();
        };
        row.append(del);
      }
      list.append(row);
    }
  }

  function renderEditor() {
    pane.replaceChildren();
    const path = selected;
    const ed = buildContextualEditor({
      value: opts.getText(path),
      hideFullscreen: true,
      onInput(value) {
        opts.setText(path, value);
        refreshDot(path);
        if (opts.onChange) opts.onChange();
      },
      statusText(value) { return opts.statusText(path, value); },
      isModified() { return opts.isModified(path); },
    });
    pane.append(ed.root);
  }

  if (opts.canAddRemove) {
    const add = el("div", "fw-add");
    const pathInput = el("input");
    pathInput.type = "text";
    pathInput.placeholder = "examples/sample.md";
    pathInput.setAttribute("aria-label", "New file path");
    const addBtn = el("button", "ghost tiny", "+ Add file");
    addBtn.type = "button";
    addBtn.onclick = () => {
      const p = pathInput.value.trim();
      if (!RESOURCE_PATH_RE.test(p)) {
        toast("Path must be under examples/, scripts/, references/, templates/ or resources/ — e.g. examples/sample.md", 4000);
        return;
      }
      if (opts.files().includes(p)) { toast(`${p} already exists`, 3000); return; }
      pathInput.value = "";
      opts.addFile(p, "");
      if (opts.onChange) opts.onChange();
      select(p);
    };
    const uploadInput = document.createElement("input");
    uploadInput.type = "file";
    uploadInput.multiple = true;
    uploadInput.hidden = true;
    uploadInput.onchange = async () => {
      const picked = Array.from(uploadInput.files || []);
      uploadInput.value = "";   // allow re-selecting the same file(s) later
      let last = null;
      for (const file of picked) {
        let text;
        try { text = await readFileAsText(file); }
        catch (e) { toast(`Could not read ${file.name} — skipped.`, 4000); continue; }
        if (looksBinary(text)) {
          toast(`${file.name} looks like a binary file — only UTF-8 text is supported here, skipped.`, 5000);
          continue;
        }
        const path = routeForFilename(file.name);
        if (opts.files().includes(path)) toast(`Replaced existing ${path}`, 3000);
        opts.addFile(path, text);
        last = path;
      }
      if (last) { if (opts.onChange) opts.onChange(); select(last); }
    };
    const uploadBtn = el("button", "ghost tiny", "Upload…");
    uploadBtn.type = "button";
    uploadBtn.onclick = () => uploadInput.click();
    add.append(pathInput, addBtn, uploadBtn, uploadInput);
    side.append(add);
  }

  renderList();
  renderEditor();
  return { root, current: () => selected };
}

// Supporting files themselves are edited in the full-size file workspace (Skills tab →
// Properties → Edit files →) — this stays only to gate the Prompt Library's "Revert"
// button, which resets a skill's body + metadata + any pending resource draft together as
// one full discard.
function resourcesModified(p) {
  return resourceDrafts[p.key] !== undefined;
}

function renderDetail() {
  const box = $("prompt-detail");
  box.replaceChildren();

  if (newPromptOpen) {
    box.append(newPromptForm());
    return;
  }

  const p = selectedKey && PMAP.get(selectedKey);
  if (!p) {
    box.append(el("div", "empty-state",
      "Select a prompt to view, edit, copy, or compose."));
    return;
  }
  renderReturnBar(box, p.key);
  const head = el("div", "detail-head-banner");
  const headTop = el("div", "detail-head");
  headTop.append(el("strong", "detail-name", p.name));
  if (p.kind === "skill") headTop.append(el("span", "badge kind", p.catName));
  head.append(headTop);
  const chips = el("div", "doc-tags");
  if (p.kind === "partial") {
    // partials: show audience info (no editable targets)
    if (p.targets && p.targets.length) {
      for (const t of p.targets) chips.append(el("span", "tag-chip", t));
    } else if (p.meta) {
      chips.append(el("span", "muted", p.meta));
    }
  } else if (p.kind === "prompt") {
    // prompts: show live targets from the metadata panel draft (or the saved value)
    const liveTargets = metaCurrent(p).targets;
    if (liveTargets && liveTargets.length) {
      for (const t of liveTargets) chips.append(el("span", "tag-chip", t));
    }
  }
  // skills: no chips here — targets are editable in the metadata panel directly below
  if (chips.children.length) head.append(chips);

  box.append(head);

  const metaPanel = buildMetaPanel(p);
  if (metaPanel) box.append(metaPanel);

  // Tracks the edited/not-edited transition so the sidebar's E/M badge appears the
  // moment a draft starts (or clears the moment it's undone back to the registry text)
  // instead of waiting for some unrelated action (search, favorite, tab switch) to
  // happen to call renderList() next. Gated on the transition, not every keystroke —
  // draftBase only pins once per draft, so the badge state can't change mid-typing.
  let wasEditing = drafts[p.key] != null;
  const editor = buildContextualEditor({
    value: drafts[p.key] != null ? drafts[p.key] : p.body,
    onInput(value) {
      if (value === p.body) { delete drafts[p.key]; delete draftBase[p.key]; }
      else {
        if (drafts[p.key] == null) draftBase[p.key] = p.body;  // first edit: pin the base
        drafts[p.key] = value;
      }
      store.set(LS.drafts, drafts);
      store.set(LS.draftBase, draftBase);
      const isEditing = drafts[p.key] != null;
      if (isEditing !== wasEditing) { wasEditing = isEditing; renderList(); }
    },
    statusText(value) {
      const modified = drafts[p.key] != null;
      return `${modified ? "● " : ""}${value.length.toLocaleString()} chars · ${p.kind} · ${p.ident}`;
    },
    isModified() { return drafts[p.key] != null; },
  });
  editor.textarea.id = "detail-body";
  box.append(editor.root);

  const actions = el("div", "detail-actions");
  const left = el("span", "action-group");
  const copy = el("button", "", "Copy");
  copy.onclick = () => { copyPrompt(p); pushRecent(p.key); };
  const inComp = compose.items.includes(p.key);
  const comp = el("button", "ghost", inComp ? "Remove from compose" : "Add to compose");
  comp.onclick = () => toggleCompose(p.key);
  const pinned = favorites.includes(p.key);
  const pin = el("button", "ghost", pinned ? "★ Pinned" : "☆ Pin");
  pin.onclick = () => { toggleFavorite(p.key); renderDetail(); };
  left.append(copy, comp, pin);

  const right = el("span", "action-group save-group");
  const reason = el("input");
  reason.type = "text";
  reason.id = "detail-reason";
  reason.className = "detail-reason";
  reason.placeholder = "Reason (optional — logged on accept)";
  const save = el("button", "accept", "Save to inbox");
  save.title = "Propose this edited prompt as an inbox candidate to Accept later";
  save.onclick = () => saveDraft(p, currentBody(p), reason.value);
  const revert = el("button", "reject", "Revert");
  revert.disabled = drafts[p.key] == null && !metaModified(p) && !resourcesModified(p);
  revert.title = "Discard local edits (body + metadata + supporting files) and restore the registry text";
  revert.onclick = () => {
    delete drafts[p.key];
    delete draftBase[p.key];
    delete metaDrafts[p.key];
    delete resourceDrafts[p.key];
    store.set(LS.drafts, drafts);
    store.set(LS.draftBase, draftBase);
    renderDetail();
    renderList();
  };
  right.append(reason, save, revert);
  actions.append(left, right);
  box.append(actions);
}

function currentBody(p) {
  const ta = $("detail-body");
  return ta && selectedKey === p.key ? ta.value
    : (drafts[p.key] != null ? drafts[p.key] : p.body);
}

async function saveDraft(p, body, reason) {
  const payload = { kind: p.kind, ident: p.ident, body, reason };
  if (p.kind !== "partial" && metaDrafts[p.key]) payload.fields = metaDrafts[p.key];
  if (p.kind === "skill" && resourceDrafts[p.key] !== undefined) {
    payload.resources = resourceDrafts[p.key];
  }
  const res = await fetch("/api/propose", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const out = await res.json();
  if (out.ok) {
    toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
    pushRecent(p.key);
    await refresh();          // surface the new candidate + bump the Inbox pill
  } else {
    toast(`Error: ${out.error}`, 5000);
  }
}

// ── Skills tab: card grid over registry skills ──────────────────────────────────
// Two target lists reach this tab from /api/state, and they are not interchangeable:
//   STATE.known_targets   — every adapter Mitos has (loader.KNOWN_TARGETS). Used by the
//                           AUTHORING forms: a skill may declare any target, including one
//                           for a machine you have not built yet.
//   STATE.machine_targets — only what this registry's machines declare. Used by the FILTER
//                           chips, which exist to narrow what you actually have.
// Mixing them is what put an unconfigured filter chip on a coding-harness box.

function truncate(s, n) {
  return s.length > n ? s.slice(0, n).trimEnd() + "…" : s;
}

const isTargetVisible = (t) => t !== "context-tree";
const isSkillVisible = (s) => true;

let skillShowingAgents = false;
let agentsData = null;
let newAgentOpen = false;
let editingAgentName = null;
let permissionsOpen = false;      // the Permissions sub-view (like Context Tree, replaces the grid)
let skillFilesOpen = null;        // skill name whose full-size file workspace is showing
let skillFilesSelected = "SKILL.md";   // survives a refresh() re-render; resets per skill
let newAgentFieldDraft = { name: "", description: "", targets: [], goal: "", skills: [] };
let newAgentDraftBody = "# Instructions\n\n";
let agentEditDraft = {};

function resetNewAgentDraft() {
  newAgentDraftBody = "# Instructions\n\n";
  newAgentFieldDraft = { name: "", description: "", targets: [], goal: "", skills: [] };
}


function renderSkills() {

  const box = $("view-skills");

  // The create forms replace the grid entirely — the drawer must not hang over them.
  // (These return early, before the drawer-sync tail at the end of this function.)
  if (newSkillOpen || newAgentOpen || editingAgentName || skillFilesOpen || permissionsOpen || contextTreeOpen) closeSkillDrawer();
  if (newSkillOpen)     { box.replaceChildren(newSkillForm());      return; }
  if (newAgentOpen)     { box.replaceChildren(newAgentForm());      return; }
  if (editingAgentName) { box.replaceChildren(editAgentForm(editingAgentName)); return; }
  if (skillFilesOpen)   { box.replaceChildren(skillFilesWorkspace(skillFilesOpen)); return; }
  if (permissionsOpen)  { box.replaceChildren(renderPermissionsView()); return; }
  if (contextTreeOpen)  { box.replaceChildren(renderContextTreeSection()); return; }

  // ── build domain-by-skill lookup from orgData ────────────────────────────
  // orgData is keyed by domain ("software"), each entry has .skill ("org-software").
  // Join direction: skill name → domain key. orgData may be null on first paint.
  // Built BEFORE the toolbar: the "Orgs only" chip needs it to decide whether to render.
  const orgDomainBySkill = {};
  for (const [dom, data] of Object.entries(orgData || {})) {
    orgDomainBySkill[data.skill] = dom;
  }

  let toolbar = box.querySelector(".skills-toolbar");
  let gridWrap = box.querySelector(".skills-grid-wrap");
  let searchInp;
  let chipRow;
  let btnGroup;

  if (!toolbar || !gridWrap) {
    box.replaceChildren();
    toolbar = el("div", "skills-toolbar");

    const filterBar = el("div", "skill-filter-bar");
    searchInp = el("input");
    searchInp.type = "text";
    searchInp.placeholder = "Filter skills…";
    searchInp.value = skillFilterText;
    filterBar.append(searchInp);

    chipRow = el("div", "skill-filter-chips");
    filterBar.append(chipRow);
    toolbar.append(filterBar);

    btnGroup = el("div", "skill-toolbar-btns");
    toolbar.append(btnGroup);

    gridWrap = el("div", "skills-grid-wrap");
    box.append(toolbar, gridWrap);
  } else {
    searchInp = toolbar.querySelector(".skill-filter-bar input");
    if (searchInp && searchInp !== document.activeElement) {
      searchInp.value = skillFilterText;
    }
    chipRow = toolbar.querySelector(".skill-filter-chips");
    btnGroup = toolbar.querySelector(".skill-toolbar-btns");
  }

  // Only the grid re-renders on a keystroke — this input survives, so focus is never lost.
  searchInp.oninput = () => {
    skillFilterText = searchInp.value;
    if (skillShowingAgents) {
      renderAgentsGrid(gridWrap);
    } else {
      renderSkillsGrid(gridWrap, orgDomainBySkill);
    }
  };

  btnGroup.replaceChildren();
  if (skillShowingAgents) {
    const newAgentBtn = el("button", "accept", "+ New agent");
    newAgentBtn.onclick = () => { newAgentOpen = true; renderSkills(); };
    btnGroup.append(newAgentBtn);
  } else {
    const newSkillBtn = el("button", "accept", "+ New skill");
    newSkillBtn.onclick = () => { newSkillOpen = true; renderSkills(); };
    btnGroup.append(newSkillBtn);
  }
  const treeBtn = el("button", "", "Context Tree");
  treeBtn.title = "View planned Context Tree";
  treeBtn.onclick = () => { contextTreeOpen = true; renderSkills(); };
  btnGroup.append(treeBtn);
  const permBtn = el("button", "", "Permissions");
  permBtn.title = "What reaches each machine, and why";
  permBtn.onclick = openPermissions;
  btnGroup.append(permBtn);

  chipRow.replaceChildren();

  // Scope toggle: what this registry's machines deploy (default) vs. everything. Shown only
  // when something is actually withheld. Rendered only when something is actually being withheld.
  const anyWithheld = (STATE.prompts.skills || []).some((s) => s.deploys_here === false);
  if (anyWithheld) {
    for (const [label, all, title] of [
      ["My machines", false, "Only skills a machine in your registry would actually deploy"],
      ["All", true, "Every skill in the registry, including ones no machine of yours receives"],
    ]) {
      const active = skillShowAll === all;
      const b = el("button", "pool-opt" + (active ? " active" : ""), label);
      b.title = title;
      b.setAttribute("aria-pressed", String(active));
      b.onclick = () => { skillShowAll = all; renderSkills(); };
      chipRow.append(b);
    }
    chipRow.append(el("span", "chip-sep"));
  } else {
    skillShowAll = false;
  }

  // Target filter chips — in the scoped view they come from the targets this registry's
  // machines DECLARE (STATE.machine_targets), not the full adapter set: offering an unused target as
  // a filter on a coding-harness box is a control that can only ever empty the list.
  // Note: context-tree never deploys skills, so it is always filtered out of skill target
  // filters — isTargetVisible holds that rule.
  const targetOpts = (skillShowAll ? (STATE.known_targets || []) : (STATE.machine_targets || []))
    .filter(isTargetVisible);
  // Drop a narrow left over from the other scope BEFORE rendering. Without this the list empties
  // with no active chip on screen to explain why, which reads as a bug rather than a filter.
  if (skillFilterTarget && !targetOpts.includes(skillFilterTarget)) skillFilterTarget = "";
  skillHiddenTargets = skillHiddenTargets.filter((t) => targetOpts.includes(t));
  if (targetOpts.length > 1) {          // nothing to narrow between when there's only one
    const modeToggle = el("div", "pool-toggle");
    for (const [id, label, title] of [
      ["show", "Show", "Show skills matching a specific target"],
      ["hide", "Hide", "Hide all skills associated with selected target(s)"],
    ]) {
      const active = skillFilterTargetMode === id;
      const b = el("button", "pool-opt" + (active ? " active" : ""), label);
      b.title = title;
      b.setAttribute("aria-pressed", String(active));
      b.onclick = () => { skillFilterTargetMode = id; renderSkills(); };
      modeToggle.append(b);
    }
    chipRow.append(modeToggle);

    if (skillFilterTargetMode === "show") {
      for (const t of ["any", ...targetOpts]) {
        const active = (t === "any" ? "" : t) === skillFilterTarget;
        const b = el("button", "pool-opt" + (active ? " active" : ""), t === "any" ? "Any target" : t);
        b.setAttribute("aria-pressed", String(active));
        b.onclick = () => {
          skillFilterTarget = (skillFilterTarget === t || t === "any") ? "" : t;
          renderSkills();
        };
        chipRow.append(b);
      }
    } else {
      const noneActive = skillHiddenTargets.length === 0;
      const bNone = el("button", "pool-opt" + (noneActive ? " active" : ""), "Hide none");
      bNone.setAttribute("aria-pressed", String(noneActive));
      bNone.onclick = () => { skillHiddenTargets = []; renderSkills(); };
      chipRow.append(bNone);

      for (const t of targetOpts) {
        const isHidden = skillHiddenTargets.includes(t);
        const b = el("button", "pool-opt" + (isHidden ? " active hide-active" : ""), (isHidden ? "✕ " : "") + t);
        b.title = isHidden ? `Click to unhide ${t}` : `Hide skills associated with ${t}`;
        b.setAttribute("aria-pressed", String(isHidden));
        b.onclick = () => {
          if (skillHiddenTargets.includes(t)) {
            skillHiddenTargets = skillHiddenTargets.filter((x) => x !== t);
          } else {
            skillHiddenTargets.push(t);
          }
          renderSkills();
        };
        chipRow.append(b);
      }
    }
    chipRow.append(el("span", "chip-sep"));
  }
  if (skillFilterOrg) {
    skillFilterOrg = false;
  }

  const agentsChip = el("button", "pool-opt" + (skillShowingAgents ? " active" : ""), "Agents");
  agentsChip.title = "View and manage agents";
  agentsChip.setAttribute("aria-pressed", String(skillShowingAgents));
  agentsChip.onclick = () => {
    skillShowingAgents = !skillShowingAgents;
    renderSkills();
  };
  chipRow.append(agentsChip);

  if (skillShowingAgents) {
    renderAgentsGrid(gridWrap);
  } else {
    renderSkillsGrid(gridWrap, orgDomainBySkill);
  }
}

function renderSkillsGrid(container, orgDomainBySkill) {
  // ── filter ───────────────────────────────────────────────────────────────
  const q = skillFilterText.trim().toLowerCase();
  const skills = (STATE.prompts.skills || []).filter(isSkillVisible);
  const visible = skills.filter(s => {
    if (!skillShowAll && s.deploys_here === false) return false;
    if (skillFilterOrg && !orgDomainBySkill[s.name]) return false;
    if (skillFilterTargetMode === "show") {
      if (skillFilterTarget && !(s.targets || []).includes(skillFilterTarget)) return false;
    } else if (skillFilterTargetMode === "hide") {
      if (skillHiddenTargets.length && (s.targets || []).some((t) => skillHiddenTargets.includes(t))) return false;
    }
    if (q && !s.name.includes(q) && !(s.description || "").toLowerCase().includes(q)) return false;
    return true;
  });

  container.replaceChildren();

  if (!visible.length) {
    // Distinguish "you have none" from "the scope hid them" — otherwise a fresh
    // coding-harness install reads as a broken registry rather than an empty one.
    const hiddenByScope = !skillShowAll && skills.some(s => s.deploys_here === false);
    container.append(el("div", "empty-state",
      !skills.length ? "No skills yet — create one to get started."
      : hiddenByScope ? "No skills deploy to your machines yet — create one, or pick All to "
                        + "browse the ones that ship with Mitos."
      : "No skills match the current filter."));
    return;
  }

  const list = el("div", "skills-list");
  for (const s of visible) {
    list.append(skillCard(s, orgDomainBySkill[s.name] || null));
  }
  container.append(list);

  // The drawer lives outside #view-skills (it's a fixed overlay), so re-rendering the grid
  // doesn't touch it. Keep it in sync with the freshly-rendered data: if its skill is gone
  // (filtered out is fine — deleted is not), close rather than show stale detail.
  if (expandedSkillName) {
    const s = skills.find((x) => x.name === expandedSkillName);
    if (s) renderSkillDrawer(s, orgDomainBySkill[s.name] || null);
    else closeSkillDrawer();
  }
}

// ── skillCard: the grid tile ─────────────────────────────────────────────────
// Every skill carries the same property set, so an accordion made each row re-render the
// same shapes inline and pushed the actual content down the page. The card face now carries
// only what distinguishes one skill from another (identity, category, org/scope, targets,
// draft state); the uniform detail — Version/Author/License/Platforms, supporting files,
// extension, scope — lives in ONE reusable drawer (#skill-edit-drawer).
function skillCard(s, domain) {
  const isOpen = expandedSkillName === s.name;
  const card = el("div", "skill-card" + (isOpen ? " active" : ""));

  const head = el("div", "skill-card-head");
  head.append(el("strong", "skill-card-name", s.name));
  const catBadge = el("span", "badge kind", s.category || "general");
  catBadge.dataset.category = s.category || "general";
  head.append(catBadge);
  card.append(head);

  const badges = el("div", "skill-card-badges");
  if (domain) badges.append(el("span", "skill-org-badge", "org: " + domain));
  // scope: project is the noteworthy state (global is the silent default) — surface it on
  // the card face so it's visible without opening anything.
  const draftScope = (metaDrafts[`skill:${s.name}`] || {}).scope;
  if ((draftScope || s.frontmatter.scope) === "project") {
    badges.append(el("span", "skill-org-badge", "scope: project"));
  }
  // Same drafts/draftBase state the Prompt Library row reads, so the card can never
  // disagree with it about whether an edit is pending.
  for (const badge of draftStateBadges(`skill:${s.name}`, s.body)) badges.append(badge);
  if (badges.children.length) card.append(badges);

  if (s.description) {
    card.append(el("div", "muted skill-card-desc", truncate(s.description, 150)));
  }

  if (s.targets && s.targets.length) {
    const chips = el("div", "doc-tags skill-card-targets");
    for (const t of s.targets) {
      const chip = el("span", "tag-chip", t);
      chip.dataset.target = t;
      chips.append(chip);
    }
    card.append(chips);
  }

  const acts = el("div", "skill-card-actions");
  const editBtn = el("button", "ghost tiny", "Edit prompt →");
  editBtn.title = "Open in Prompt Library to edit body and metadata";
  editBtn.onclick = () =>
    openContextualEditor({ kind: "skill", ident: s.name, returnTab: "skills" });
  const propBtn = el("button", "ghost tiny", "Properties");
  propBtn.title = "Open metadata, supporting files, extension and scope";
  propBtn.onclick = () => openSkillDrawer(s, domain);
  acts.append(editBtn, propBtn);
  card.append(acts);

  return card;
}

// ── the reusable skill drawer ────────────────────────────────────────────────
// One panel, populated per skill. `expandedSkillName` (unchanged name, new meaning) is the
// active skill. The sections below are the SAME functions the accordion used — but their
// post-save callbacks re-render through renderSkills(), which would previously have rebuilt
// the row they lived in. Now they live in a fixed overlay outside #view-skills, so
// renderSkills() re-renders the drawer explicitly (see the tail of renderSkills) instead of
// the drawer vanishing mid-edit.
function openSkillDrawer(s, domain) {
  expandedSkillName = s.name;
  renderSkillDrawer(s, domain);
  renderSkills();   // repaint the grid so the active card shows as selected
}

function closeSkillDrawer() {
  expandedSkillName = null;
  const d = $("skill-edit-drawer");
  if (d) { d.classList.remove("open"); d.hidden = true; }
}

function renderSkillDrawer(s, domain) {
  const drawer = $("skill-edit-drawer");
  const body = $("skill-edit-drawer-body");
  if (!drawer || !body) return;
  $("skill-edit-drawer-title").textContent = s.name;
  body.replaceChildren();

  // Version/Author/License/Platforms: one compact muted line, not a grid of cards. They're
  // rarely-consulted provenance — they shouldn't out-weigh the content they describe.
  const metaBits = [
    ["v", s.frontmatter.version],
    ["by", s.frontmatter.author],
    ["©", s.frontmatter.license],
    ["platforms", (s.frontmatter.platforms || []).join(", ")],
  ].filter(([, v]) => v);
  const metaLine = el("div", "muted skill-drawer-meta");
  if (metaBits.length) {
    metaLine.textContent = metaBits.map(([k, v]) => `${k} ${v}`).join("  ·  ");
  } else {
    metaLine.textContent = "no version/author/license set";
  }
  body.append(metaLine);

  const actBar = el("div", "skill-actions-bar");
  const editBtn = el("button", "ghost tiny", "Edit prompt →");
  editBtn.title = "Open in Prompt Library to edit body and metadata";
  editBtn.onclick = () =>
    openContextualEditor({ kind: "skill", ident: s.name, returnTab: "skills" });
  actBar.append(editBtn);
  body.append(actBar);

  body.append(renderSkillFilesSection(s));
  body.append(renderSkillScopeSection(s));


  drawer.hidden = false;
  // Next frame, so the transform transition has a start state to animate from.
  requestAnimationFrame(() => drawer.classList.add("open"));
}

// ── skill files: the drawer only points at the full-size workspace ───────────────
// The Supporting Files editor that used to live in this drawer is now the file list of the
// full-size workspace below (SKILL.md + every supporting file, one editor). Drafts are the
// same `drafts`/`resourceDrafts` maps under the `skill:<name>` key the Prompt Library reads,
// so a draft started on either surface is visible — and savable — from both.
function renderSkillFilesSection(s) {
  const section = el("div", "skill-files-section");
  const n = Object.keys(s.resources || {}).length;
  const row = el("div", "skill-files-line");
  row.append(el("span", "muted", `${n} supporting file${n === 1 ? "" : "s"}`));
  const open = el("button", "ghost tiny", "Edit files →");
  open.title = "Open SKILL.md and its supporting files in the full-size editor";
  open.onclick = () => {
    skillFilesOpen = s.name;
    skillFilesSelected = "SKILL.md";
    renderSkills();
  };
  row.append(open);
  section.append(row);
  return section;
}

function skillFilesWorkspace(skillName) {
  const s = (STATE.prompts.skills || []).find((x) => x.name === skillName);
  if (!s) {
    skillFilesOpen = null;
    return el("div", "empty-state", `Skill ${skillName} not found.`);
  }
  const key = `skill:${s.name}`;
  const original = s.resources || {};
  const res = () => resourceDrafts[key] !== undefined ? resourceDrafts[key] : original;
  // A resource draft identical to the registry's set is "untouched" (undefined), not an
  // explicit replacement: the server only rewrites the files when one is provided.
  const setRes = (next) => {
    const same = Object.keys(next).length === Object.keys(original).length
      && Object.keys(next).every((k) => original[k] === next[k]);
    if (same) delete resourceDrafts[key]; else resourceDrafts[key] = next;
  };
  const bodyNow = () => drafts[key] != null ? drafts[key] : s.body;

  const wrap = el("div", "new-skill-form file-workspace-host");
  wrap.append(el("h3", "", `Files: ${s.name}`));

  const ws = buildFileWorkspace({
    files: () => ["SKILL.md", ...Object.keys(res()).sort()],
    selected: skillFilesSelected,
    onSelect: (path) => { skillFilesSelected = path; },
    getText: (path) => path === "SKILL.md" ? bodyNow() : (res()[path] ?? ""),
    setText: (path, value) => {
      if (path === "SKILL.md") {
        // same bookkeeping as the Prompt Library editor, so the E/M badges agree
        if (value === s.body) { delete drafts[key]; delete draftBase[key]; }
        else {
          if (drafts[key] == null) draftBase[key] = s.body;
          drafts[key] = value;
        }
        store.set(LS.drafts, drafts);
        store.set(LS.draftBase, draftBase);
      } else {
        setRes({ ...res(), [path]: value });
      }
    },
    isModified: (path) => path === "SKILL.md"
      ? drafts[key] != null
      : resourceDrafts[key] !== undefined && original[path] !== res()[path],
    statusText: (path, value) => `${value.length.toLocaleString()} chars · ${s.name}/${path}`,
    onChange: () => refreshActions(),
    canAddRemove: true,
    fixed: "SKILL.md",
    addFile: (path, text) => setRes({ ...res(), [path]: text }),
    removeFile: (path) => { const next = { ...res() }; delete next[path]; setRes(next); },
  });
  wrap.append(ws.root);

  const actions = el("div", "detail-actions");
  const reason = el("input", "detail-reason");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged on accept)";
  const save = el("button", "accept", "Save to inbox");
  save.title = "Propose SKILL.md and the supporting files as one inbox candidate";
  const revert = el("button", "reject", "Revert");
  revert.title = "Discard local edits to SKILL.md and the supporting files";
  const close = el("button", "ghost", "Close");
  close.title = "Back to the skill; unsaved edits are kept";
  function refreshActions() {
    const dirty = drafts[key] != null || resourceDrafts[key] !== undefined;
    save.disabled = !dirty;
    revert.disabled = !dirty;
  }
  refreshActions();
  save.onclick = () => saveDraft({ key, kind: "skill", ident: s.name }, bodyNow(), reason.value);
  revert.onclick = () => {
    delete drafts[key]; delete draftBase[key]; delete resourceDrafts[key];
    store.set(LS.drafts, drafts);
    store.set(LS.draftBase, draftBase);
    renderSkills();
  };
  close.onclick = () => {
    expandedSkillName = skillFilesOpen;   // the grid tail re-opens the drawer for it
    skillFilesOpen = null;
    renderSkills();
  };
  const btns = el("div", "action-group");
  btns.append(save, revert, close);
  actions.append(reason, btns);
  wrap.append(actions);
  return wrap;
}

// Prompt Library metadata panel for the same reason as Supporting Files — it's a
// structural choice about where this skill sits in an org, not part of authoring its
// body. Shares metaDrafts (only the two extension keys) and saveDraft with the Prompt
// Library, same `skill:<name>` key, so a draft either surface starts is visible from
// both and Prompt Library's "Revert" still discards it as part of a full reset. ────
// ── skill-row scope assignment: global (default, deploys to every shared/global
// directory a target offers — the antigravity_skills dir, the personal
// claude_code_skills dir, claude-app) vs project (deploys ONLY to the
// projects that name this skill in their manifest's `skills:` list, on whichever of
// claude-code/antigravity it targets). Mirrors the Supporting Files panel's pattern —
// same metaDrafts/saveDraft plumbing, same skill:<name> key. The list of bound
// projects itself is read-only here: change which projects bind this skill from
// each project's Knowledge Graph → Edit properties (or edit its manifest YAML). ──
function renderSkillScopeSection(s) {
  const key = `skill:${s.name}`;
  const section = el("div", "skill-extension-section");
  const hasProjects = !!(s.bound_projects && s.bound_projects.length);

  const header = el("div", "resources-panel-header");
  header.append(el("h4", "", "Scope"));
  const badge = el("span", "meta-modified-badge hidden", "● scope modified");
  header.append(badge);
  section.append(header);
  section.append(el("div", "muted resources-hint",
    "Global (default): deploys to every shared directory this skill's targets offer. "
    + "Project: deploys only to the projects below, on claude-code/antigravity — targets "
    + "without project scope ignore this and always stay global."));
  section.append(el("div", "muted resources-hint",
    "Change which projects bind this skill from each project's Knowledge Graph → Edit properties."));

  function refreshActionState() {
    const d = metaDrafts[key];
    const hasDraft = !!d && ("scope" in d);
    // Block save when the effective scope is "project" but no project manifest
    // lists this skill — saving that state would produce an inbox candidate that
    // deploys the skill nowhere, which is never useful.
    const effectiveScope = (d && "scope" in d) ? d.scope : (s.frontmatter.scope || "global");
    const projectBlocksSave = effectiveScope === "project" && !hasProjects;
    save.disabled = !hasDraft || projectBlocksSave;
    if (projectBlocksSave) {
      save.title = "Add this skill to a project's registry/projects/<slug>.yaml first";
    } else {
      save.title = "Propose this skill's scope as an inbox candidate";
    }
    revert.disabled = !hasDraft;
    badge.classList.toggle("hidden", !hasDraft);
  }

  const current = { ...(s.frontmatter || {}), ...(metaDrafts[key] || {}) };
  const scopeRow = el("div", "meta-grid");
  const scopeSelect = el("select", "graph-select");
  for (const [val, label] of [
    ["global", "Global"],
    ["project", hasProjects ? "Project" : "Project (configure in a project manifest first)"],
  ]) {
    const opt = el("option", "", label);
    opt.value = val;
    if (!hasProjects && val === "project") opt.disabled = true;
    if ((current.scope || "global") === val) opt.selected = true;
    scopeSelect.append(opt);
  }
  scopeSelect.onchange = () => {
    metaDrafts[key] = metaDrafts[key] || {};
    metaDrafts[key].scope = scopeSelect.value;
    refreshActionState();
    renderSkills();
  };
  scopeRow.append(scopeSelect);
  section.append(scopeRow);

  if ((current.scope || "global") === "project") {
    const boundWrap = el("div", "graph-field");
    boundWrap.append(el("label", "", "Bound projects (edit their manifest to change)"));
    if (hasProjects) {
      const chips = el("div", "doc-tags");
      for (const slug of s.bound_projects) chips.append(el("span", "tag-chip", slug));
      boundWrap.append(chips);
    } else {
      boundWrap.append(el("div", "muted",
        "No project currently lists this skill — it will deploy nowhere until a "
        + "project's registry/projects/<slug>.yaml adds it to `skills:`."));
    }
    section.append(boundWrap);
  }

  const actions = el("div", "detail-actions");
  const reason = el("input", "detail-reason");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged on accept)";
  const save = el("button", "accept tiny", "Save scope to inbox");
  const revert = el("button", "reject tiny", "Revert scope");
  revert.title = "Discard the local scope edit for this skill";
  save.onclick = () => {
    const body = drafts[key] != null ? drafts[key] : s.body;
    saveDraft({ key, kind: "skill", ident: s.name }, body, reason.value);
  };
  revert.onclick = () => {
    const d = metaDrafts[key];
    if (d) {
      delete d.scope;
      if (!Object.keys(d).length) delete metaDrafts[key];
    }
    renderSkills();
  };
  const btns = el("div", "action-group");
  btns.append(save, revert);
  actions.append(reason, btns);
  section.append(actions);
  refreshActionState();
  return section;
}


// ── New skill form ────────────────────────────────────────────────────────────
// Feeds POST /api/skills/new. Nothing writes registry/ directly (invariant #3);
// this lands a `kind: new` inbox candidate like every other console write.
let newSkillOpen = false;
let newSkillDraftBody = "# Instructions\n\n";
let newSkillPrefillName = "";         // set by the Org tab's "Edit playbook" before jumping here
// Everything the operator types survives a re-render while the form is open (e.g. an
// unrelated refresh() firing elsewhere, or loadOrgTree()'s renderSkills() call landing
// mid-edit) — without this, any such render rebuilds the form from scratch: prefills
// were already consumed-and-cleared (see newSkillPrefill* above, correctly, they can't
// leak), but live typed input had nowhere to survive to and was silently dropped.
// `targets: null` means "not yet touched by the operator" — applyParentTargets() may
// still auto-populate it; once the operator toggles a checkbox it becomes an explicit
// array and further auto-population is skipped.
let newSkillFieldDraft = { name: "", description: "", category: "", targets: null };
let newSkillResources = {};

function resetNewSkillDraft() {
  newSkillDraftBody = "# Instructions\n\n";
  newSkillFieldDraft = { name: "", description: "", category: "", targets: null };
  newSkillResources = {};
}

function newSkillForm() {
  const wrap = el("div", "new-skill-form");
  wrap.append(el("h3", "", "New skill"));

  const inputs = {};
  const field = (key, label, ph) => {
    const f = el("div", "graph-field");
    f.append(el("label", "", label));
    const inp = el("input");
    inp.type = "text";
    if (ph) inp.placeholder = ph;
    f.append(inp);
    wrap.append(f);
    inputs[key] = inp;
    return inp;
  };
  const nameInput = field("name", "Name (slug)", "my-new-skill");
  nameInput.value = newSkillFieldDraft.name || newSkillPrefillName;
  newSkillPrefillName = "";  // consumed on first render either way — never leaks forward
  nameInput.addEventListener("input", () => { newSkillFieldDraft.name = nameInput.value; });
  const descInput = field("description", "Description", "One-line summary");
  descInput.value = newSkillFieldDraft.description;
  descInput.addEventListener("input", () => { newSkillFieldDraft.description = descInput.value; });
  const catInput = field("category", "Category", "general");
  catInput.value = newSkillFieldDraft.category;
  catInput.addEventListener("input", () => { newSkillFieldDraft.category = catInput.value; });
  // Enter moves to the next field rather than submitting — this form has required
  // fields (targets) further down that Enter can't satisfy, so focus-advance is the
  // safe non-destructive action here (contrast bindEnterToApply, used where a single
  // Enter press really can complete the form).
  const focusNext = (next) => (e) => { if (e.key === "Enter") { e.preventDefault(); next.focus(); } };
  nameInput.addEventListener("keydown", focusNext(descInput));
  descInput.addEventListener("keydown", focusNext(catInput));

  const targetsWrap = el("div", "graph-field");
  targetsWrap.append(el("label", "", "Targets"));
  const targetsRow = el("div", "target-checks");
  const targetBoxes = {};
  // context-tree deploys no skills — isTargetVisible holds that rule.
  // Only the NEW-skill form filters: the
  // metadata editor for an existing skill must keep showing what it declares,
  // or saving it would quietly drop the target.
  for (const t of (STATE.known_targets || []).filter(isTargetVisible)) {
    const label = el("label", "target-check");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = t;
    if (newSkillFieldDraft.targets) cb.checked = newSkillFieldDraft.targets.includes(t);
    cb.onchange = () => {
      newSkillFieldDraft.targets = Object.keys(targetBoxes).filter((tt) => targetBoxes[tt].checked);
    };
    label.append(cb, document.createTextNode(" " + t));
    targetsRow.append(label);
    targetBoxes[t] = cb;
  }
  targetsWrap.append(targetsRow);

  // an extension defaults to its parent's targets — it never deploys standalone, but
  // targets is still required shape (schema uniformity), so save the operator a click.
  // Re-applied live whenever the parent select changes, not just on initial prefill.
  wrap.append(targetsWrap);

  const editor = buildContextualEditor({
    value: newSkillDraftBody,
    onInput(value) { newSkillDraftBody = value; },
    statusText(value) { return `${value.length.toLocaleString()} chars · new skill body`; },
  });
  wrap.append(editor.root);

  const resWrap = el("div", "resources-panel");
  resWrap.append(el("div", "resources-panel-header", "Supporting Files (optional)"));
  resWrap.append(buildResourceEditor(
    () => newSkillResources, (next) => { newSkillResources = next; }));
  wrap.append(resWrap);

  const actions = el("div", "detail-actions");
  const reason = el("input", "detail-reason");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged on accept)";
  const create = el("button", "accept", "Create skill");
  create.onclick = async () => {
    const targets = Object.keys(targetBoxes).filter((t) => targetBoxes[t].checked);
    const fm = { description: descInput.value.trim(), category: catInput.value.trim(), targets };
    const res = await fetch("/api/skills/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: nameInput.value.trim(),
        frontmatter: fm,
        body: editor.textarea.value,
        reason: reason.value,
        resources: Object.keys(newSkillResources).length ? newSkillResources : undefined,
      }),
    });
    const out = await res.json();
    if (out.ok) {
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      newSkillOpen = false;
      resetNewSkillDraft();
      await refresh();
    } else {
      toast(`Error: ${out.error}`, 5000);
    }
  };
  const cancel = el("button", "ghost", "Cancel");
  cancel.onclick = () => { newSkillOpen = false; resetNewSkillDraft(); renderSkills(); };
  const btns = el("div", "action-group");
  btns.append(create, cancel);
  actions.append(reason, btns);
  wrap.append(actions);
  return wrap;
}

let orgData = null;          // /api/org response, fetched once and cached
let orgTreeCache = {};       // machine -> /api/org/tree response, cached per machine
let orgMachine = null;       // selected machine for the Context Tree folder view
let contextTreeOpen = false; // Context Tree standalone view toggle

async function loadOrgTree(machine) {
  const res = await fetch(`/api/org/tree?machine=${encodeURIComponent(machine)}`);
  orgTreeCache[machine] = await res.json();
  renderSkills();
}

// ── Agents View & Forms ───────────────────────────────────────────────────────
function renderAgentsGrid(container) {
  const q = skillFilterText.trim().toLowerCase();
  const rawAgents = (agentsData && agentsData.agents) || [];
  const machinesInfo = (agentsData && agentsData.machines) || [];
  const visible = rawAgents.filter((a) => {
    if (q && !a.name.includes(q) && !(a.description || "").toLowerCase().includes(q) && !(a.goal || "").toLowerCase().includes(q)) {
      return false;
    }
    return true;
  });

  container.replaceChildren();

  if (!visible.length) {
    container.append(el("div", "empty-state",
      !rawAgents.length
        ? "No agents defined yet — create one to get started."
        : "No agents match the current filter."));
    return;
  }

  const grid = el("div", "skills-grid");
  for (const agent of visible) {
    const card = el("div", "skill-card agent-card");
    const head = el("div", "skill-card-head");
    const nameSpan = el("span", "skill-card-name bold", agent.name);
    head.append(nameSpan);
    const badges = el("div", "skill-card-badges");
    badges.append(el("span", "tag-chip", "agent"));
    head.append(badges);
    card.append(head);

    if (agent.description) {
      card.append(el("div", "skill-card-desc", agent.description));
    }
    if (agent.goal) {
      const goalEl = el("div", "skill-card-desc muted");
      goalEl.textContent = `Goal: ${agent.goal}`;
      card.append(goalEl);
    }

    // Skills section - each linking to its skill card
    const skillsRow = el("div", "skill-card-targets");
    for (const sk of (agent.skills || [])) {
      const skChip = el("button", "tag-chip skill-link-chip", sk);
      skChip.title = `View skill ${sk}`;
      skChip.onclick = (e) => {
        e.stopPropagation();
        skillShowingAgents = false;
        skillFilterText = sk;
        renderSkills();
        const skillObj = (STATE?.prompts?.skills || []).find((s) => s.name === sk);
        if (skillObj) openSkillDrawer(skillObj);
      };
      skillsRow.append(skChip);
    }
    card.append(skillsRow);

    // Machines section
    const machRow = el("div", "skill-card-targets muted small");
    for (const mname of (agent.machines || [])) {
      const chip = el("span", "tag-chip machine-chip", mname);
      machRow.append(chip);
    }
    card.append(machRow);

    // Card actions
    const actions = el("div", "skill-card-actions");
    const editBtn = el("button", "ghost tiny", "Edit agent →");
    editBtn.onclick = () => {
      editingAgentName = agent.name;
      renderSkills();
    };
    actions.append(editBtn);
    card.append(actions);

    grid.append(card);
  }
  container.append(grid);
}

function newAgentForm() {
  const wrap = el("div", "new-skill-form");
  wrap.append(el("h3", "", "New agent"));

  const field = (label, ph, val, onInput) => {
    const f = el("div", "graph-field");
    f.append(el("label", "", label));
    const inp = el("input");
    inp.type = "text";
    if (ph) inp.placeholder = ph;
    inp.value = val || "";
    inp.addEventListener("input", () => onInput(inp.value));
    f.append(inp);
    wrap.append(f);
    return inp;
  };

  const nameInput = field("Name (slug)", "my-agent", newAgentFieldDraft.name,
    (v) => { newAgentFieldDraft.name = v; });
  const descInput = field("Description", "One-line summary", newAgentFieldDraft.description,
    (v) => { newAgentFieldDraft.description = v; });
  const goalInput = field("Goal", "Intended outcome", newAgentFieldDraft.goal,
    (v) => { newAgentFieldDraft.goal = v; });

  const focusNext = (next) => (e) => { if (e.key === "Enter") { e.preventDefault(); next.focus(); } };
  nameInput.addEventListener("keydown", focusNext(descInput));
  descInput.addEventListener("keydown", focusNext(goalInput));

  const targetsWrap = el("div", "graph-field");
  targetsWrap.append(el("label", "", "Targets"));
  const targetsRow = el("div", "target-checks");
  const targetBoxes = {};
  const visibleTargets = (STATE.known_targets || []).filter(isTargetVisible);
  for (const t of visibleTargets) {
    const label = el("label", "target-check");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = t;
    if (newAgentFieldDraft.targets && newAgentFieldDraft.targets.includes(t)) {
      cb.checked = true;
    }
    cb.onchange = () => {
      newAgentFieldDraft.targets = Object.keys(targetBoxes).filter((tt) => targetBoxes[tt].checked);
      updateSkillPicker();
    };
    label.append(cb, document.createTextNode(" " + t));
    targetsRow.append(label);
    targetBoxes[t] = cb;
  }
  targetsWrap.append(targetsRow);
  wrap.append(targetsWrap);

  // Skills picker filtered by chosen targets with inline missing-skill warning
  const skillsWrap = el("div", "graph-field");
  skillsWrap.append(el("label", "", "Skills"));
  const skillsRow = el("div", "target-checks");
  const skillWarning = el("div", "missing-skill-warning muted small");
  skillsWrap.append(skillsRow, skillWarning);

  const skillBoxes = {};
  const updateSkillPicker = () => {
    const chosenTargets = Object.keys(targetBoxes).filter((tt) => targetBoxes[tt].checked);
    skillsRow.replaceChildren();
    skillWarning.replaceChildren();

    const allSkills = STATE?.prompts?.skills || [];
    const compatibleSkills = chosenTargets.length === 0
      ? allSkills
      : allSkills.filter((s) => chosenTargets.every((t) => (s.targets || []).includes(t)));

    for (const s of compatibleSkills) {
      const label = el("label", "target-check");
      const cb = el("input");
      cb.type = "checkbox";
      cb.value = s.name;
      if (newAgentFieldDraft.skills && newAgentFieldDraft.skills.includes(s.name)) {
        cb.checked = true;
      }
      cb.onchange = () => {
        newAgentFieldDraft.skills = Object.keys(skillBoxes).filter((k) => skillBoxes[k]?.checked);
      };
      label.append(cb, document.createTextNode(" " + s.name));
      skillsRow.append(label);
      skillBoxes[s.name] = cb;
    }

    if (newAgentFieldDraft.skills && chosenTargets.length > 0) {
      const incompatible = [];
      for (const sk of newAgentFieldDraft.skills) {
        const skObj = allSkills.find((s) => s.name === sk);
        const missing = chosenTargets.filter((t) => !(skObj?.targets || []).includes(t));
        if (missing.length > 0) {
          incompatible.push(`${sk} (missing for: ${missing.join(", ")})`);
        }
      }
      if (incompatible.length > 0) {
        skillWarning.textContent = `Warning: selected skill(s) do not deploy to all chosen targets: ${incompatible.join("; ")}`;
        skillWarning.style.color = "var(--warn-text, #e2903b)";
      }
    }
  };
  updateSkillPicker();
  wrap.append(skillsWrap);

  const editor = buildContextualEditor({
    value: newAgentDraftBody,
    onInput(value) { newAgentDraftBody = value; },
    statusText(value) { return `${value.length.toLocaleString()} chars · new agent body`; },
  });
  wrap.append(editor.root);

  const actions = el("div", "detail-actions");
  const reason = el("input", "detail-reason");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged on accept)";

  const create = el("button", "accept", "Create agent");
  create.onclick = async () => {
    const targets = Object.keys(targetBoxes).filter((k) => targetBoxes[k].checked);
    const skills = Object.keys(skillBoxes).filter((k) => skillBoxes[k]?.checked);
    const fm = {
      description: descInput.value.trim(),
      targets,
      goal: goalInput.value.trim(),
      skills,
    };
    const res = await fetch("/api/agents/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: nameInput.value.trim(),
        frontmatter: fm,
        body: editor.textarea.value,
        reason: reason.value,
      }),
    });
    const out = await res.json();
    if (out.ok) {
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      newAgentOpen = false;
      resetNewAgentDraft();
      agentsData = null;
      await refresh();
    } else {
      toast(`Error: ${out.error}`, 5000);
    }
  };

  const cancel = el("button", "ghost", "Cancel");
  cancel.onclick = () => {
    newAgentOpen = false;
    resetNewAgentDraft();
    renderSkills();
  };

  const btns = el("div", "action-group");
  btns.append(create, cancel);
  actions.append(reason, btns);
  wrap.append(actions);
  return wrap;
}

function editAgentForm(agentName) {
  const agent = ((agentsData && agentsData.agents) || []).find((a) => a.name === agentName);
  if (!agent) {
    editingAgentName = null;
    return el("div", "empty-state", `Agent ${agentName} not found.`);
  }

  if (!agentEditDraft[agentName]) {
    agentEditDraft[agentName] = {
      description: agent.description || "",
      targets: [...(agent.targets || [])],
      goal: agent.goal || "",
      skills: [...(agent.skills || [])],
      body: agent.body || "",
    };
  }
  const draft = agentEditDraft[agentName];

  const wrap = el("div", "new-skill-form");
  wrap.append(el("h3", "", `Edit agent: ${agentName}`));

  const field = (label, ph, val, onInput) => {
    const f = el("div", "graph-field");
    f.append(el("label", "", label));
    const inp = el("input");
    inp.type = "text";
    if (ph) inp.placeholder = ph;
    inp.value = val || "";
    inp.addEventListener("input", () => onInput(inp.value));
    f.append(inp);
    wrap.append(f);
    return inp;
  };

  const descInput = field("Description", "One-line summary", draft.description,
    (v) => { draft.description = v; });
  const goalInput = field("Goal", "Intended outcome", draft.goal,
    (v) => { draft.goal = v; });

  const targetsWrap = el("div", "graph-field");
  targetsWrap.append(el("label", "", "Targets"));
  const targetsRow = el("div", "target-checks");
  const targetBoxes = {};
  const visibleTargets = (STATE.known_targets || []).filter(isTargetVisible);
  for (const t of visibleTargets) {
    const label = el("label", "target-check");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = t;
    if (draft.targets && draft.targets.includes(t)) {
      cb.checked = true;
    }
    cb.onchange = () => {
      draft.targets = Object.keys(targetBoxes).filter((tt) => targetBoxes[tt].checked);
      updateSkillPicker();
    };
    label.append(cb, document.createTextNode(" " + t));
    targetsRow.append(label);
    targetBoxes[t] = cb;
  }
  targetsWrap.append(targetsRow);
  wrap.append(targetsWrap);

  // Skills picker filtered by chosen targets with inline missing-skill warning
  const skillsWrap = el("div", "graph-field");
  skillsWrap.append(el("label", "", "Skills"));
  const skillsRow = el("div", "target-checks");
  const skillWarning = el("div", "missing-skill-warning muted small");
  skillsWrap.append(skillsRow, skillWarning);

  const skillBoxes = {};
  const updateSkillPicker = () => {
    const chosenTargets = Object.keys(targetBoxes).filter((tt) => targetBoxes[tt].checked);
    skillsRow.replaceChildren();
    skillWarning.replaceChildren();

    const allSkills = STATE?.prompts?.skills || [];
    const compatibleSkills = chosenTargets.length === 0
      ? allSkills
      : allSkills.filter((s) => chosenTargets.every((t) => (s.targets || []).includes(t)));

    for (const s of compatibleSkills) {
      const label = el("label", "target-check");
      const cb = el("input");
      cb.type = "checkbox";
      cb.value = s.name;
      if (draft.skills && draft.skills.includes(s.name)) {
        cb.checked = true;
      }
      cb.onchange = () => {
        draft.skills = Object.keys(skillBoxes).filter((k) => skillBoxes[k]?.checked);
      };
      label.append(cb, document.createTextNode(" " + s.name));
      skillsRow.append(label);
      skillBoxes[s.name] = cb;
    }

    if (draft.skills && chosenTargets.length > 0) {
      const incompatible = [];
      for (const sk of draft.skills) {
        const skObj = allSkills.find((s) => s.name === sk);
        const missing = chosenTargets.filter((t) => !(skObj?.targets || []).includes(t));
        if (missing.length > 0) {
          incompatible.push(`${sk} (missing for: ${missing.join(", ")})`);
        }
      }
      if (incompatible.length > 0) {
        skillWarning.textContent = `Warning: selected skill(s) do not deploy to all chosen targets: ${incompatible.join("; ")}`;
        skillWarning.style.color = "var(--warn-text, #e2903b)";
      }
    }
  };
  updateSkillPicker();
  wrap.append(skillsWrap);

  // The same full-size workspace a skill's files use, listing the agent's one definition
  // file. Its body lives in `draft.body` — kept current on every keystroke — and that, not
  // the textarea, is what Save sends.
  const agentFile = String(agent.source || "").split(/[\/]/).pop() || `${agentName}.md`;
  const editor = buildFileWorkspace({
    files: () => [agentFile],
    selected: agentFile,
    getText: () => draft.body,
    setText: (_path, value) => { draft.body = value; },
    isModified: () => draft.body !== (agent.body || ""),
    statusText: (_path, value) => `${value.length.toLocaleString()} chars · agent · ${agentName}`,
    canAddRemove: false,
  });
  wrap.append(editor.root);

  const actions = el("div", "detail-actions");
  const reason = el("input", "detail-reason");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged on accept)";

  const save = el("button", "accept", "Save agent");
  save.onclick = async () => {
    const targets = Object.keys(targetBoxes).filter((k) => targetBoxes[k].checked);
    const skills = Object.keys(skillBoxes).filter((k) => skillBoxes[k]?.checked);
    const fields = {
      description: descInput.value.trim(),
      targets,
      goal: goalInput.value.trim(),
      skills,
    };
    const res = await fetch("/api/propose", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        kind: "agent",
        ident: agentName,
        fields,
        body: draft.body,
        reason: reason.value,
      }),
    });
    const out = await res.json();
    if (out.ok) {
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      delete agentEditDraft[agentName];
      editingAgentName = null;
      agentsData = null;
      await refresh();
    } else {
      toast(`Error: ${out.error}`, 5000);
    }
  };

  const revert = el("button", "reject", "Revert");
  revert.title = "Discard local edits and restore the registry copy";
  revert.onclick = () => {
    delete agentEditDraft[agentName];
    renderSkills();          // re-seeds the draft from agentsData
  };

  const cancel = el("button", "ghost", "Cancel");
  cancel.onclick = () => {
    editingAgentName = null;
    renderSkills();
  };

  const btns = el("div", "action-group");
  btns.append(save, revert, cancel);
  actions.append(reason, btns);
  wrap.append(actions);
  return wrap;
}

function renderDomainSummary(data) {
  // A domain playbook is prose about a market's function and output, not a structure to
  // draw. The old role tree visualized a C-suite that no longer exists; what is useful is
  // which skill carries the domain and what it claims to be for.
  const wrap = el("div", "org-tree");
  if (!data) return wrap;
  wrap.append(el("h4", "", data.skill || "domain playbook"));
  if (data.description) wrap.append(el("div", "muted", data.description));
  wrap.append(el("div", "muted", "Open the skill above to read or edit the playbook."));
  return wrap;
}


function renderContextTreePicker() {
  const machines = STATE.context_tree_machines || [];
  if (!machines.length) return el("div", "empty-state", "No machine profile deploys context-tree.");
  if (!orgMachine || !machines.includes(orgMachine)) orgMachine = machines[0];
  const wrap = el("div", "org-machine-picker");
  wrap.append(el("label", "", "Machine "));
  const sel = el("select", "graph-select");
  for (const m of machines) {
    const opt = el("option");
    opt.value = m; opt.textContent = m;
    if (m === orgMachine) opt.selected = true;
    sel.append(opt);
  }
  sel.onchange = () => { orgMachine = sel.value; loadOrgTree(orgMachine); };
  wrap.append(sel);
  return wrap;
}

function renderContextTree() {
  if (!orgMachine) orgMachine = (STATE.context_tree_machines || [])[0];
  if (!orgMachine) return el("div", "empty-state", "No machine available.");
  const data = orgTreeCache[orgMachine];
  if (!data) { loadOrgTree(orgMachine); return el("div", "empty-state", "Loading…"); }
  if (!data.ok) return el("div", "empty-state", `Error: ${data.error}`);
  if (!data.tree.length) return el("div", "empty-state", "No Context Tree planned for this machine.");
  const root = el("div", "org-tree");
  for (const node of data.tree) root.append(orgTreeNode(node));
  return root;
}

function renderContextTreeSection() {
  const wrap = el("div", "context-tree-section");
  const head = el("div", "skill-actions-bar");
  const backBtn = el("button", "ghost", "← Back to skills");
  backBtn.onclick = () => { contextTreeOpen = false; renderSkills(); };
  head.append(backBtn);
  wrap.append(head);
  wrap.append(el("h3", "", "Context Tree"));
  wrap.append(renderContextTreePicker());
  wrap.append(renderContextTree());
  return wrap;
}

// ── Permissions: what reaches each machine, and why ──────────────────────────────
// A read-mostly index fed by ONE endpoint (GET /api/permissions) whose reach and reason come
// from the same gate the deploy uses (planner.skill_gate), so this view cannot disagree with
// what a deploy does. Every relationship links to the editor that already owns it; the one
// thing written here is a machine's per-target skill curation, and it is a draft like every
// other edit in the console: held in `curationDrafts` (it survives leaving the view), marked
// with a dot, discardable with Revert, and only ever PROPOSED (POST /api/machines/curation
// → a kind: machine Inbox candidate). Nothing writes registry/ but the Inbox's Accept.
let permissionsData = null;          // the last GET /api/permissions, or null while loading
let permSeg = "machines";            // machines | targets | agents | skills
let permSel = {};                    // segment -> selected name (survives a segment switch)
let permFilter = "";
// machine -> { <target>: {include?: [..], exclude?: [..]} }: the operator's pending blocks,
// one per target they touched. Module-level on purpose (like drafts/agentEditDraft): leaving
// the view, following an edit link or switching tabs loses nothing.
let curationDrafts = {};

async function loadPermissions() {
  try { permissionsData = await (await fetch("/api/permissions")).json(); }
  catch (e) { permissionsData = null; toast(`Could not load permissions: ${e}`, 5000); }
}

function openPermissions() {
  permissionsOpen = true;
  permissionsData = null;
  permFilter = "";
  renderSkills();                               // "Loading…" first, then the real thing
  loadPermissions().then(() => { if (permissionsOpen) renderSkills(); });
}

function permBlock(m, target) {
  const d = curationDrafts[m.name];
  return (d && target in d ? d[target] : (m.curation || {})[target]) || {};
}

// The curation half of planner.skill_gate, for the checkbox's drafted state.
function permDeploys(block, skill) {
  if (block.include && !block.include.includes(skill)) return false;
  return !(block.exclude || []).includes(skill);
}

function permNorm(b) {
  const out = {};
  if (b.include) out.include = [...b.include].sort();
  if (b.exclude && b.exclude.length) out.exclude = [...b.exclude].sort();
  return JSON.stringify(out);
}

function setPermDeploy(m, target, skill, on) {
  const cur = permBlock(m, target);
  const next = {};
  if (cur.include) next.include = cur.include.filter((n) => n !== skill);
  if (cur.exclude) next.exclude = cur.exclude.filter((n) => n !== skill);
  if (on && next.include) next.include.push(skill);
  if (!on && !next.include) next.exclude = [...(next.exclude || []), skill];
  if (next.exclude && !next.exclude.length) delete next.exclude;
  const d = (curationDrafts[m.name] = curationDrafts[m.name] || {});
  d[target] = next;
  // a block equal to what is loaded is no draft at all
  for (const t of Object.keys(d)) {
    if (permNorm(d[t]) === permNorm((m.curation || {})[t] || {})) delete d[t];
  }
  if (!Object.keys(d).length) delete curationDrafts[m.name];
}

function permGlyph(reaches) {
  const g = el("span", "perm-glyph " + (reaches ? "reach" : "noreach"), reaches ? "✓" : "✗");
  g.setAttribute("aria-hidden", "true");
  const sr = el("span", "sr-only", reaches ? "Reaches" : "Does not reach");
  const wrap = el("span", "perm-reach");
  wrap.append(g, sr);
  return wrap;
}

function renderPermissionsView() {
  const wrap = el("div", "permissions-view");
  const head = el("div", "skill-actions-bar");
  const back = el("button", "ghost", "← Back to skills");
  back.onclick = () => { permissionsOpen = false; renderSkills(); };
  head.append(back);
  wrap.append(head);
  wrap.append(el("h3", "", "Permissions"));
  if (!permissionsData) {
    wrap.append(el("div", "muted", "Loading permissions…"));
    return wrap;
  }
  const d = permissionsData;
  wrap.append(el("div", "muted resources-hint",
    "What reaches each machine, and why — the same gate a deploy uses. "
    + "Skills are curated per machine here; everything else links to its own editor."));

  const SEGS = [
    ["machines", "Machines", d.machines], ["targets", "Targets", d.targets],
    ["agents", "Agents", d.agents], ["skills", "Skills", d.skills],
  ];
  const namesOf = (seg) => (SEGS.find(([k]) => k === seg)[2]).map((x) => x.name);
  // a selection is never blank on entry, and never points at something that no longer exists
  const ensureSel = () => {
    const names = namesOf(permSeg);
    if (!names.includes(permSel[permSeg])) permSel[permSeg] = names[0] || null;
  };
  ensureSel();

  const cols = el("div", "perm-cols");
  const left = el("div", "perm-left");
  const seg = el("div", "perm-seg");
  const filterInp = el("input");
  filterInp.type = "text";
  filterInp.placeholder = "Filter…";
  filterInp.setAttribute("aria-label", "Filter the list");
  filterInp.value = permFilter;
  const list = el("div", "perm-list");
  const panel = el("div", "perm-panel");

  const select = (name) => { permSel[permSeg] = name; renderList(); renderPanel(); };
  const go = (segment, name) => {           // a link from one panel to another segment
    permSeg = segment; permSel[segment] = name; permFilter = ""; renderSkills();
  };

  function renderSeg() {
    seg.replaceChildren();
    for (const [key, label, items] of SEGS) {
      const b = el("button", "pool-opt" + (permSeg === key ? " active" : ""), `${label} ${items.length}`);
      b.setAttribute("aria-pressed", String(permSeg === key));
      b.onclick = () => { permSeg = key; permFilter = ""; filterInp.value = ""; ensureSel(); renderSeg(); renderList(); renderPanel(); };
      seg.append(b);
    }
  }

  function renderList() {
    list.replaceChildren();
    const label = SEGS.find(([k]) => k === permSeg)[1].toLowerCase();
    const all = SEGS.find(([k]) => k === permSeg)[2];
    const q = permFilter.trim().toLowerCase();
    const shown = all.filter((x) => !q || x.name.toLowerCase().includes(q));
    if (!all.length) { list.append(el("div", "muted", `No ${label} in this registry`)); return; }
    if (!shown.length) { list.append(el("div", "muted", `No ${label} match '${permFilter.trim()}'`)); return; }
    for (const x of shown) {
      const b = el("button", "perm-item" + (permSel[permSeg] === x.name ? " active" : ""), "");
      b.type = "button";
      if (permSel[permSeg] === x.name) b.setAttribute("aria-current", "true");
      b.append(el("span", "perm-item-name", x.name));
      if (permSeg === "machines") {
        if (curationDrafts[x.name]) {
          const dot = el("span", "fw-dot", "●");
          dot.title = "Edited"; dot.setAttribute("aria-label", "Edited");
          b.append(dot);
        }
        if (!x.editable) b.append(el("span", "muted perm-tag", "read-only"));
      } else if (permSeg === "targets" && x.manual) {
        b.append(el("span", "muted perm-tag", "manual"));
      }
      b.onclick = () => select(x.name);
      list.append(b);
    }
  }

  filterInp.oninput = () => { permFilter = filterInp.value; renderList(); };

  function renderPanel() {
    panel.replaceChildren();
    const name = permSel[permSeg];
    if (!name) return;
    const build = { machines: permMachinePanel, targets: permTargetPanel,
                    agents: permAgentPanel, skills: permSkillPanel }[permSeg];
    panel.append(build(d, name, { go, refreshList: renderList }));
  }

  left.append(seg, filterInp, list);
  cols.append(left, panel);
  wrap.append(cols);
  renderSeg(); renderList(); renderPanel();
  return wrap;
}

function permSkillRows(d, machine, target) {
  return d.skill_reach.filter((r) => r.machine === machine && r.target === target);
}

function permMachinePanel(d, name, ctx) {
  const m = d.machines.find((x) => x.name === name);
  const box = el("div", "perm-machine");
  box.append(el("h4", "", m.name));
  box.append(el("div", "muted", `Targets: ${m.targets.join(", ") || "none"} · Connections: `
    + (m.document_stores.length ? m.document_stores.join(", ") : "none wired")));
  if (!m.editable) {
    box.append(el("div", "muted perm-note",
      "Read-only: this machine has no profile under registry/local/machines/, so there is "
      + "nothing here to edit."));
  }

  const lane = new Set(d.targets.map((t) => t.name));
  const manual = new Set(d.targets.filter((t) => t.manual).map((t) => t.name));
  const pendingTags = [];
  const refreshActions = () => {
    const dirty = !!curationDrafts[m.name];
    save.disabled = !dirty; revert.disabled = !dirty;
    for (const fn of pendingTags) fn();
    ctx.refreshList();
  };

  for (const target of m.targets.filter((t) => lane.has(t))) {
    const rows = permSkillRows(d, m.name, target);
    const det = el("details", "perm-group");
    const sum = el("summary", "");
    sum.append(el("strong", "", target),
      el("span", "muted", ` — ${rows.filter((r) => r.reaches).length} of ${rows.length} skills reach`
        + (manual.has(target) ? " · chosen at upload time" : "")));
    det.append(sum);
    // rows are built when the group first opens, not up front (NFR-2: a registry with many
    // skills × targets must not pay for groups nobody looked at)
    det.addEventListener("toggle", () => {
      if (!det.open || det.dataset.built) return;
      det.dataset.built = "1";
      for (const r of rows) {
        const row = el("div", "perm-row");
        const block = () => permBlock(m, target);
        if (r.curatable) {
          const cb = el("input");
          cb.type = "checkbox";
          cb.checked = permDeploys(block(), r.skill);
          cb.setAttribute("aria-label", `Deploy ${r.skill} to ${m.name} ${target}`);
          cb.onchange = () => { setPermDeploy(m, target, r.skill, cb.checked); refreshActions(); };
          row.append(cb);
        } else {
          row.append(el("span", "perm-nocb"));
        }
        const link = el("button", "link-btn", r.skill);
        link.type = "button";
        link.onclick = () => ctx.go("skills", r.skill);
        row.append(link, permGlyph(r.reaches), el("span", "muted perm-reason", r.reason));
        if (r.note) row.append(el("span", "muted perm-reason", `· ${r.note}`));
        const pending = el("span", "muted perm-reason", "");
        const syncPending = () => {
          const want = r.curatable ? permDeploys(block(), r.skill) : r.reaches;
          pending.textContent = want !== r.reaches ? (want ? "· will deploy after save" : "· will stop after save") : "";
        };
        pendingTags.push(syncPending);
        syncPending();
        row.append(pending);
        det.append(row);
      }
    });
    box.append(det);
  }

  // this machine's agents: reach and reason, each linking to the agent form
  const agents = d.agent_reach.filter((r) => r.machine === m.name);
  if (agents.length) {
    box.append(el("h5", "", "Agents"));
    for (const r of agents) {
      const row = el("div", "perm-row");
      row.append(el("span", "perm-nocb"));
      const link = el("button", "link-btn", r.agent);
      link.type = "button";
      link.onclick = () => ctx.go("agents", r.agent);
      row.append(link, permGlyph(r.reaches), el("span", "muted perm-reason", r.reason));
      box.append(row);
    }
  }

  const actions = el("div", "detail-actions");
  const reason = el("input", "detail-reason");
  reason.type = "text";
  reason.placeholder = "Reason (optional — logged on accept)";
  const save = el("button", "accept", "Save to inbox");
  save.title = "Propose this machine's curation as an inbox candidate";
  const revert = el("button", "reject tiny", "Revert");
  revert.title = "Discard pending curation changes for this machine";
  save.onclick = async () => {
    const block = {};
    for (const [t, b] of Object.entries(m.curation || {})) block[t] = b;
    for (const [t, b] of Object.entries(curationDrafts[m.name] || {})) block[t] = b;
    const res = await fetch("/api/machines/curation", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine: m.name, skills: block, reason: reason.value }),
    });
    const out = await res.json();
    if (out.ok) {
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      delete curationDrafts[m.name];
      await refresh();
    } else {
      toast(`Error: ${out.error}`, 6000);
    }
  };
  revert.onclick = () => { delete curationDrafts[m.name]; renderSkills(); };
  const btns = el("div", "action-group");
  btns.append(save, revert);
  if (m.editable) {
    actions.append(reason, btns);
    box.append(actions);
    const dirty = !!curationDrafts[m.name];
    save.disabled = !dirty; revert.disabled = !dirty;
  }
  return box;
}

function permChips(d, rowsOf) {
  const chips = el("div", "perm-chips");
  for (const r of rowsOf) {
    const c = el("span", "perm-chip " + (r.reaches ? "reach" : "noreach"));
    c.title = r.reason;
    c.append(permGlyph(r.reaches), document.createTextNode(" " + r.machine));
    chips.append(c);
  }
  return chips;
}

function permTargetPanel(d, name, ctx) {
  const box = el("div", "perm-target");
  const t = d.targets.find((x) => x.name === name);
  box.append(el("h4", "", name));
  box.append(el("div", "muted",
    (t.manual ? "Manual: stages a menu you upload by hand — no curation. " : "")
    + (t.project_surface ? "Has a project-scoped skill surface." : "Global skills only.")));
  const machines = d.machines.filter((m) => m.targets.includes(name));
  box.append(el("h5", "", "Machines running it"));
  const mrow = el("div", "perm-chips");
  for (const m of machines) {
    const b = el("button", "link-btn", m.name);
    b.type = "button";
    b.onclick = () => ctx.go("machines", m.name);
    mrow.append(b);
  }
  if (!machines.length) mrow.append(el("span", "muted", "No machine runs this target."));
  box.append(mrow);
  box.append(el("h5", "", "Skills targeting it"));
  const skills = d.skills.filter((s) => s.targets.includes(name));
  if (!skills.length) box.append(el("div", "muted", "None."));
  for (const s of skills) {
    const row = el("div", "perm-row");
    const link = el("button", "link-btn", s.name);
    link.type = "button";
    link.onclick = () => ctx.go("skills", s.name);
    row.append(link, permChips(d, d.skill_reach.filter((r) => r.target === name && r.skill === s.name)));
    box.append(row);
  }
  const agents = d.agents.filter((a) => a.targets.includes(name));
  box.append(el("h5", "", "Agents targeting it"));
  if (!agents.length) box.append(el("div", "muted", "None."));
  for (const a of agents) {
    const link = el("button", "link-btn", a.name);
    link.type = "button";
    link.onclick = () => ctx.go("agents", a.name);
    box.append(link);
  }
  return box;
}

function permAgentPanel(d, name, ctx) {
  const a = d.agents.find((x) => x.name === name);
  const box = el("div", "perm-agent");
  box.append(el("h4", "", name));
  box.append(el("div", "muted", `Targets: ${a.targets.join(", ") || "none"}`));
  const edit = el("button", "tiny", "Edit agent");
  edit.onclick = () => { editingAgentName = name; renderSkills(); };
  box.append(edit);
  box.append(el("h5", "", "Machines it reaches"));
  const reach = d.agent_reach.filter((r) => r.agent === name);
  if (!reach.length) box.append(el("div", "muted", "No machines."));
  for (const r of reach) {
    const row = el("div", "perm-row");
    const link = el("button", "link-btn", r.machine);
    link.type = "button";
    link.onclick = () => ctx.go("machines", r.machine);
    row.append(link, permGlyph(r.reaches), el("span", "muted perm-reason", r.reason));
    box.append(row);
  }
  box.append(el("h5", "", "Skills it uses"));
  if (!a.skills.length) box.append(el("div", "muted", "None."));
  for (const sk of a.skills) {
    const row = el("div", "perm-row");
    const link = el("button", "link-btn", sk);
    link.type = "button";
    link.onclick = () => ctx.go("skills", sk);
    const rows = d.skill_reach.filter((r) => r.skill === sk && a.targets.includes(r.target));
    row.append(link, permChips(d, rows));
    box.append(row);
  }
  return box;
}

function permSkillPanel(d, name, ctx) {
  const sk = d.skills.find((x) => x.name === name);
  const box = el("div", "perm-skill");
  box.append(el("h4", "", name));

  box.append(el("h5", "", "Targets"));
  box.append(el("div", "muted", sk.targets.join(", ") || "none"));
  const editT = el("button", "tiny", "Edit targets");
  editT.onclick = () => { permissionsOpen = false; openContextualEditor({ kind: "skill", ident: name, returnTab: "skills" }); };
  box.append(editT);

  box.append(el("h5", "", "Scope"));
  box.append(el("div", "muted", sk.scope === "project"
    ? "project: deploys only to the projects below, on targets with a project-scoped surface"
    : "global: deploys to every shared directory its targets offer"));
  const chips = el("div", "perm-chips");
  for (const slug of sk.bound_projects) {
    const b = el("button", "link-btn", slug);
    b.type = "button";
    b.title = "Edit this project's properties";
    b.onclick = () => { permissionsOpen = false; openProjectEdit(slug); };
    chips.append(b);
  }
  if (!sk.bound_projects.length) chips.append(el("span", "muted", "No project binds it."));
  box.append(chips);
  const editS = el("button", "tiny", "Edit scope");
  editS.onclick = () => {
    const s = (STATE.prompts.skills || []).find((x) => x.name === name);
    if (!s) return;
    permissionsOpen = false;
    openSkillDrawer(s, null);
  };
  box.append(editS);

  box.append(el("h5", "", "Required connection"));
  if (!sk.requires_server) {
    box.append(el("div", "muted", "None."));
  } else {
    for (const m of d.machines) {
      const wired = m.document_stores.includes(sk.requires_server);
      const row = el("div", "perm-row");
      row.append(el("span", "perm-nocb"), permGlyph(wired),
        el("span", "", m.name),
        el("span", "muted perm-reason", wired ? `${sk.requires_server} is wired` : `${sk.requires_server} is not wired`));
      box.append(row);
    }
  }

  box.append(el("h5", "", "Reach"));
  const rows = d.skill_reach.filter((r) => r.skill === name);
  if (!rows.length) box.append(el("div", "muted", "No machine has a target this skill is for."));
  for (const r of rows) {
    const row = el("div", "perm-row");
    row.append(el("span", "perm-nocb"), permGlyph(r.reaches), el("span", "", `${r.machine} · ${r.target}`),
      el("span", "muted perm-reason", r.reason));
    if (r.note) row.append(el("span", "muted perm-reason", `· ${r.note}`));
    box.append(row);
  }

  box.append(el("h5", "", "Agents that use it"));
  const users = d.agents.filter((a) => a.skills.includes(name));
  if (!users.length) box.append(el("div", "muted", "None."));
  for (const a of users) {
    const b = el("button", "link-btn", a.name);
    b.type = "button";
    b.onclick = () => ctx.go("agents", a.name);
    box.append(b);
  }
  return box;
}

function orgTreeNode(node) {
  if (!node.children.length) {
    const row = el("div", "org-node org-leaf");
    row.append(el("span", "org-node-name", node.name));
    if (node.deployPath) row.append(el("span", "muted org-node-path", node.deployPath));
    return row;
  }
  const details = el("details", "org-node-group");
  details.open = true;
  details.append(el("summary", "", node.name));
  for (const child of node.children) details.append(orgTreeNode(child));
  return details;
}

// ── favorites / recents ───────────────────────────────────────────────────────
function toggleFavorite(key) {
  const i = favorites.indexOf(key);
  if (i >= 0) favorites.splice(i, 1);
  else favorites.unshift(key);
  store.set(LS.favorites, favorites);
  renderList();
  if (selectedKey === key) renderDetail();
  // Partials have no backend-tracked favorite field (prompt_index() only marks
  // .favorited on prompts/skills) — their pin state stays a local-only scratchpad.
  const p = PMAP.get(key);
  if (p && (p.kind === "skill" || p.kind === "prompt")) {
    fetch("/api/prompts/favorite", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: p.ident }),
    }).catch(() => { /* best-effort — local pin state already applied */ });
  }
}

function pushRecent(key) {
  const i = recents.indexOf(key);
  if (i >= 0) recents.splice(i, 1);
  recents.unshift(key);
  if (recents.length > 12) recents.length = 12;
  store.set(LS.recents, recents);
  renderList();
}

// ── composer: an ordered, editable, persisted scratchpad ──────────────────────
function effectiveBody(key) {
  const p = PMAP.get(key);
  if (!p) return "";
  return (drafts[key] != null ? drafts[key] : p.body).trim();
}
function composeDerive() {
  return compose.items.map(effectiveBody).filter(Boolean).join("\n\n");
}
function composeOutput() {
  return compose.text != null ? compose.text : composeDerive();
}

function toggleCompose(key) {
  const i = compose.items.indexOf(key);
  if (i >= 0) {
    compose.items.splice(i, 1);
  } else {
    compose.items.push(key);
    // extend a hand-edited buffer in place; otherwise keep deriving from parts
    if (compose.text != null) {
      compose.text = (compose.text.trim() + "\n\n" + effectiveBody(key)).trim();
    }
  }
  store.set(LS.compose, compose);
  renderCompose();
  renderList();
  if (selectedKey === key) renderDetail();
}

function moveCompose(idx, d) {
  const j = idx + d;
  if (j < 0 || j >= compose.items.length) return;
  [compose.items[idx], compose.items[j]] = [compose.items[j], compose.items[idx]];
  store.set(LS.compose, compose);
  renderCompose();
}

function removeCompose(idx) {
  compose.items.splice(idx, 1);
  store.set(LS.compose, compose);
  renderCompose();
  renderList();
}

function renderCompose() {
  const bar = $("compose");
  const hasText = compose.text != null && compose.text.trim() !== "";
  if (!compose.items.length && !hasText) { bar.hidden = true; repositionOpsDrawer(); return; }
  bar.hidden = false;
  const out = composeOutput();
  const edited = compose.text != null ? " · edited" : "";
  $("compose-info").textContent =
    `${compose.items.length} part(s)${edited} · ${out.length.toLocaleString()} chars`;

  const parts = $("compose-parts");
  parts.replaceChildren();
  compose.items.forEach((key, idx) => {
    const p = PMAP.get(key);
    const row = el("div", "compose-part");
    row.append(el("span", "part-name", p ? p.name : key));
    const ctl = el("span", "part-ctl");
    const up = el("button", "tiny", "↑"); up.disabled = idx === 0;
    up.onclick = () => moveCompose(idx, -1);
    const down = el("button", "tiny", "↓"); down.disabled = idx === compose.items.length - 1;
    down.onclick = () => moveCompose(idx, 1);
    const rm = el("button", "tiny", "×"); rm.title = "Remove from compose";
    rm.onclick = () => removeCompose(idx);
    ctl.append(up, down, rm);
    row.append(ctl);
    parts.append(row);
  });

  const ta = $("compose-text");
  if (document.activeElement !== ta) ta.value = out;   // don't clobber mid-typing
  ta.oninput = () => {
    compose.text = ta.value;
    store.set(LS.compose, compose);
    $("compose-info").textContent =
      `${compose.items.length} part(s) · edited · ${ta.value.length.toLocaleString()} chars`;
  };
  repositionOpsDrawer();
}

// ── wiring ───────────────────────────────────────────────────────────────────
function showTab(which) {
  $("view-inbox").hidden  = which !== "inbox";
  $("view-graph").hidden  = which !== "graph";
  $("view-skills").hidden = which !== "skills";
  $("view-prompts").hidden = which !== "prompts";

  if (which !== "prompts") resetNewPromptDraft();
  if (which !== "graph") closeHiddenDrawer();

  // sidebar active state
  const activeNav = { inbox: "nav-inbox", graph: "nav-graph",
    skills: "nav-skills", prompts: "nav-prompts" }[which] || "";
  for (const id of ["nav-graph", "nav-skills", "nav-prompts", "nav-inbox"]) {
    const n = $(id); if (!n) continue;
    const isActive = id === activeNav;
    n.classList.toggle("active", isActive);
    if (isActive) n.setAttribute("aria-current", "page"); else n.removeAttribute("aria-current");
  }

  updateGraphDock();
  if (which === "prompts") { renderCompose(); $("search").focus(); }
  else { $("compose").hidden = true; repositionOpsDrawer(); }
}


// Keyboard-first finding: ↑/↓ move the selection, Enter copies it, "/" jumps to the
// search box — the whole library is reachable without the mouse. Editors and the
// reason box are never hijacked; ArrowDown from the search box steps into the list.
function moveSelection(delta) {
  const rows = [...$("prompt-list").querySelectorAll(".list-row")];
  if (!rows.length) return;
  let idx = rows.findIndex((r) => r.dataset.key === selectedKey);
  idx = idx < 0 ? (delta > 0 ? 0 : rows.length - 1) : idx + delta;
  idx = Math.max(0, Math.min(rows.length - 1, idx));
  selectPrompt(rows[idx].dataset.key);
  rows[idx].scrollIntoView({ block: "nearest" });
}

// ── command palette: Ctrl/Cmd+K, find anything across skills/prompts/partials ──
let paletteResults = [];
let paletteIdx = 0;

function openPalette() {
  $("cmdk").hidden = false;
  const input = $("cmdk-input");
  input.value = "";
  renderPaletteResults("");
  input.focus();
}

function closePalette() {
  $("cmdk").hidden = true;
  $("cmdk-input").blur();
}

function renderPaletteResults(query) {
  const q = query.trim().toLowerCase();
  paletteResults = (q ? PROMPTS.filter((p) => p.search.includes(q)) : PROMPTS).slice(0, 40);
  paletteIdx = 0;
  renderPaletteRows();
}

function renderPaletteRows() {
  const box = $("cmdk-results");
  box.replaceChildren();
  if (!paletteResults.length) {
    box.append(el("div", "empty-state", "No matches."));
    return;
  }
  paletteResults.forEach((p, i) => {
    const row = el("div", "cmdk-row" + (i === paletteIdx ? " active" : ""));
    row.append(el("span", "badge kind", p.kind));
    const col = el("div", "row-col");
    col.append(el("div", "row-name", p.label));
    if (p.desc) col.append(el("div", "row-desc", p.desc));
    row.append(col);
    row.onclick = () => selectPaletteResult(i);
    box.append(row);
  });
  box.children[paletteIdx]?.scrollIntoView({ block: "nearest" });
}

function movePaletteSelection(delta) {
  if (!paletteResults.length) return;
  paletteIdx = Math.max(0, Math.min(paletteResults.length - 1, paletteIdx + delta));
  renderPaletteRows();
}

function selectPaletteResult(i) {
  const p = paletteResults[i];
  if (!p) return;
  closePalette();
  filterChip = "all";
  showTab("prompts");
  renderChips();
  renderList();
  selectPrompt(p.key);
  pushRecent(p.key);
}

$("cmdk-input").oninput = (e) => renderPaletteResults(e.target.value);
$("cmdk-input").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); movePaletteSelection(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); movePaletteSelection(-1); }
  else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
    // Ctrl/Cmd+Enter copies the highlighted result's body without opening it —
    // the palette stays open so the user can keep browsing.
    e.preventDefault();
    const p = paletteResults[paletteIdx];
    if (p) { copyPrompt(p); pushRecent(p.key); }
  }
  else if (e.key === "Enter") { e.preventDefault(); selectPaletteResult(paletteIdx); }
  else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
});
$("cmdk").onclick = (e) => { if (e.target.id === "cmdk") closePalette(); };

document.addEventListener("keydown", (e) => {
  // Global: Ctrl/Cmd+K opens the command palette from anywhere
  if ((e.metaKey || e.ctrlKey) && e.key === "k") {
    e.preventDefault();
    openPalette();
    return;
  }
  // Checked before deploy-confirm: the input modal sits above it in the z-ramp, so if
  // both were somehow open, Escape must dismiss the topmost one first.
  if (e.key === "Escape" && !$("prompt-input-modal").hidden) {
    e.preventDefault();
    closePromptInputs();
    return;
  }
  if (e.key === "Escape" && !$("skill-edit-drawer").hidden) {
    e.preventDefault();
    closeSkillDrawer();
    renderSkills();
    return;
  }
  if (e.key === "Escape" && !$("deploy-confirm").hidden) {
    e.preventDefault();
    closeDeployConfirm();
    return;
  }
  if (e.key === "Escape" && hiddenDrawerOpen) {
    e.preventDefault();
    closeHiddenDrawer();
    return;
  }
  if (e.key === "Escape" && newProjectOpen) {
    e.preventDefault();
    newProjectOpen = false;
    resetNewProjectDraft();
    renderGraph();
    return;
  }
  // Prompt-library shortcuts only apply when that view is active
  if ($("view-prompts").hidden) return;
  const t = e.target;
  if (t && (t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && t.id !== "search")))
    return;
  if (e.key === "ArrowDown") { e.preventDefault(); moveSelection(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveSelection(-1); }
  else if (e.key === "Enter" && selectedKey) {
    const p = PMAP.get(selectedKey);
    if (p) { e.preventDefault(); copyPrompt(p); pushRecent(p.key); }
  } else if (e.key === "/" && t.id !== "search") {
    e.preventDefault(); $("search").focus();
  }
});

document.addEventListener("click", (e) => {
  if (hiddenDrawerOpen && !e.target.closest("#hidden-work-drawer, .hidden-toggle-btn")) {
    closeHiddenDrawer();
  }
});

// ── Ops: compile/deploy from the console ────────────────────────────────────
function renderOpsBar() {
  const badge = $("ops-compile-badge");
  const sel = $("ops-machine");
  if (!badge || !sel || !STATE) return;
  const c = STATE.ops && STATE.ops.compile;
  if (c) {
    badge.className = "badge " + (c.stale ? "stale" : "compiled");
    badge.textContent = c.stale ? `Compile needed (${c.stale_machines.length})` : "Compiled";
    badge.title = c.stale
      ? `Stale for: ${c.stale_machines.join(", ")}`
      : "dist/ matches the current registry";
  }
  const machines = STATE.machines || [];
  const prevValue = sel.value;
  sel.replaceChildren(...machines.map((m) => {
    const opt = el("option", null, m);
    opt.value = m;
    return opt;
  }));
  if (opsMachine && machines.includes(opsMachine)) sel.value = opsMachine;
  else if (machines.includes(prevValue)) sel.value = prevValue;
  else if (machines.length) sel.value = machines[0];
  opsMachine = sel.value || null;

  const warnBanner = $("warning-banner");
  if (warnBanner) {
    const warnings = (STATE && STATE.warnings) || [];
    if (warnings.length > 0) {
      warnBanner.hidden = false;
      warnBanner.replaceChildren(
        el("div", "callout-title", "Registry Warning(s)"),
        ...warnings.map((w) => el("p", null, w))
      );
    } else {
      warnBanner.hidden = true;
      warnBanner.replaceChildren();
    }
  }
}

function openOpsDrawer() {
  $("ops-drawer").hidden = false;
  $("ops-drawer-body").hidden = false;
  $("ops-drawer-toggle").textContent = "▾";
  repositionOpsDrawer();
}

function renderOpsSnapshot(snap) {
  const status = $("ops-drawer-status");
  const log = $("ops-drawer-log");
  log.textContent = snap.log || "";
  log.scrollTop = log.scrollHeight;
  const verb = snap.kind === "deploy" ? "Deploy" : "Compile";
  if (snap.running) {
    status.replaceChildren(el("span", "spinner"),
      document.createTextNode(`${verb}ing${snap.machine ? " " + snap.machine : ""}…`));
  } else {
    status.textContent = snap.rc === 0 ? `${verb} succeeded` : `${verb} failed (rc ${snap.rc})`;
  }
}

// No existing setInterval-based polling exists elsewhere in this file — deploy is the one
// op that can run long enough (repo clones, up to 600s each) to need it; compile always
// finishes synchronously in the request that starts it.
function startOpsPolling() {
  if (opsPollTimer) return;
  opsPollTimer = setInterval(async () => {
    try {
      const res = await fetch("/api/ops/status");
      const snap = await res.json();
      renderOpsSnapshot(snap);
      if (!snap.running) {
        clearInterval(opsPollTimer);
        opsPollTimer = null;
        await refresh();
      }
    } catch (err) {
      console.error(err);
      clearInterval(opsPollTimer);
      opsPollTimer = null;
    }
  }, 700);
}

async function runCompile() {
  try {
    const res = await fetch("/api/ops/compile", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    const out = await res.json();
    if (!out.ok) { toast(`Error: ${out.error}`, 5000); return; }
    openOpsDrawer();
    renderOpsSnapshot({ running: false, kind: "compile", log: out.log, rc: out.rc });
    toast(out.rc === 0 ? "Compiled." : `Compile failed (rc ${out.rc}).`, 4000);
    await refresh();
  } catch (err) {
    console.error(err);
    toast(`Failed to compile: ${err.message || err}`, 6000);
  }
}

function renderDeployPlan(plan) {
  const body = $("deploy-confirm-body");
  const goBtn = $("deploy-confirm-go");
  body.replaceChildren();
  if (plan.refusal) {
    // a hard, machine-level guard (example template / OS mismatch) — this deploy will be
    // refused outright, before any file is even considered. Disable Confirm rather than
    // let the operator find out only after clicking it and reading the log drawer.
    body.append(el("div", "accept-note warning-callout", plan.refusal));
    goBtn.disabled = true;
    goBtn.title = "This deploy will be refused — see the message above.";
  } else {
    goBtn.disabled = false;
    goBtn.title = "";
  }
  if (!plan.statuses.length) {
    body.append(el("div", "empty-state", "Nothing planned for this machine."));
  }
  for (const s of plan.statuses) {
    const row = el("div", "deploy-plan-row" + (s.blocked ? " is-blocked" : ""));
    row.append(el("span", "plan-state", s.state));
    row.append(el("span", "plan-path", s.path));
    if (s.detail) row.append(el("span", "plan-detail", `— ${s.detail}`));
    if (s.blocked) row.append(el("span", "badge blocked", "blocked"));
    body.append(row);
  }
  if (plan.blocked_count) {
    body.append(el("div", "accept-note warning-callout",
      `${plan.blocked_count} protected file(s) are drifted — deploy will refuse and change `
      + `nothing until resolved via adopt/harvest.`));
  }
  const section = (label, items, render) => {
    if (!items.length) return;
    const sec = el("div", "deploy-plan-section");
    sec.append(el("h4", null, `${items.length} ${label}`));
    for (const item of items) sec.append(el("div", "deploy-plan-row", render(item)));
    body.append(sec);
  };
  section("orphan(s) — kept on disk (--prune is CLI-only)", plan.orphans, (p) => p);
  section("skill warning(s)", plan.skill_warnings, (w) => w);
  section("repo clone(s)", plan.clones,
    (c) => `${c.dest} — ${c.present ? "present, untouched" : "absent -> will clone"}`);
}

async function openDeployConfirm() {
  const machine = opsMachine || ($("ops-machine") && $("ops-machine").value);
  if (!machine) { toast("No machine selected."); return; }
  $("deploy-confirm-machine").textContent = machine;
  const body = $("deploy-confirm-body");
  const goBtn = $("deploy-confirm-go");
  body.replaceChildren(el("div", "empty-state", "Loading plan…"));
  goBtn.disabled = true;
  goBtn.title = "";
  $("deploy-confirm").hidden = false;
  try {
    const res = await fetch("/api/ops/deploy/plan", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine }),
    });
    const out = await res.json();
    if (!out.ok) {
      body.replaceChildren(el("div", "empty-state", `Error: ${out.error}`));
      return;
    }
    renderDeployPlan(out);
  } catch (err) {
    console.error(err);
    body.replaceChildren(el("div", "empty-state", `Failed to load plan: ${err.message || err}`));
  }
}

function closeDeployConfirm() { $("deploy-confirm").hidden = true; }

async function confirmDeploy() {
  const machine = $("deploy-confirm-machine").textContent;
  closeDeployConfirm();
  try {
    const res = await fetch("/api/ops/deploy/apply", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine }),
    });
    const out = await res.json();
    if (!out.ok) { toast(`Error: ${out.error}`, 5000); return; }
    openOpsDrawer();
    renderOpsSnapshot({ running: true, kind: "deploy", machine, log: "" });
    startOpsPolling();
  } catch (err) {
    console.error(err);
    toast(`Failed to start deploy: ${err.message || err}`, 6000);
  }
}

// sidebar navigation
$("nav-inbox").onclick = () => showTab("inbox");
$("nav-graph").onclick = () => {
  showTab("graph");
  if (graphSlug && !stagedData) loadStaged(graphSlug);
  if (graphSlug && !dismissedData) loadDismissed(graphSlug);
};
$("nav-skills").onclick = () => showTab("skills");
$("nav-prompts").onclick = () => { filterChip = "all"; showTab("prompts"); renderChips(); renderList(); };

// global controls
$("graph-dock-propose").onclick = () => proposeGraphDraft();
// Enter in the dock's reason field proposes (inbox-only, never a registry write) — safe
// to bind, unlike the inbox card's Reason field which must NOT trigger Accept.
$("graph-dock-reason").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); $("graph-dock-propose").click(); }
});
$("graph-dock-propose-accept").onclick = () => proposeGraphDraft(graphSlug, null, true);
$("graph-dock-discard").onclick = () => discardGraphDraft();
$("refresh").onclick = () => reloadFromDisk();
$("nav-compile").onclick = () => runCompile();
$("nav-deploy").onclick = () => openDeployConfirm();
$("ops-machine").onchange = () => {
  opsMachine = $("ops-machine").value || null;
  store.set(LS.opsMachine, opsMachine);
};
$("ops-drawer-toggle").onclick = () => {
  const body = $("ops-drawer-body");
  body.hidden = !body.hidden;
  $("ops-drawer-toggle").textContent = body.hidden ? "▸" : "▾";
};
$("ops-drawer-dismiss").onclick = () => { $("ops-drawer").hidden = true; };
window.addEventListener("resize", repositionOpsDrawer);
$("skill-edit-drawer-close").onclick = () => { closeSkillDrawer(); renderSkills(); };
$("hidden-work-drawer-close").onclick = () => closeHiddenDrawer();
$("deploy-confirm-cancel").onclick = () => closeDeployConfirm();
$("deploy-confirm-go").onclick = () => confirmDeploy();
$("deploy-confirm").onclick = (e) => { if (e.target.id === "deploy-confirm") closeDeployConfirm(); };
$("search").oninput = () => renderList();
$("compose-copy").onclick = () => copyText(composeOutput(), "composed prompt");
$("compose-clear").onclick = () => {
  compose = { items: [], text: null };
  store.set(LS.compose, compose);
  renderCompose();
  renderList();
};
$("compose-toggle").onclick = () => {
  const body = $("compose-body");
  body.hidden = !body.hidden;
  $("compose-toggle").textContent = body.hidden ? "▸" : "▾";
  repositionOpsDrawer();
};
$("compose-rebuild").onclick = () => {
  compose.text = null;
  store.set(LS.compose, compose);
  renderCompose();
};

showTab("inbox");  // set initial active nav + title before data loads
refresh().catch((e) => toast(`Failed to load state: ${e}`, 6000));
