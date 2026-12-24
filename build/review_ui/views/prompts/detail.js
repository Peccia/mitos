import { button } from "../../components/button.js";
import { buildContextualEditor } from "../../components/editor.js";
import { field } from "../../components/field.js";
import { helpTip } from "../../components/help-tip.js";
import { toast } from "../../components/toast.js";
import { refresh } from "../../core/api.js";
import { $, copyText, el } from "../../core/dom.js";
import { S, LS, store } from "../../core/state.js";
import { fillTokens, parseTokens } from "../../lib/prompt-tokens.js";
import { toggleCompose } from "../../shell/compose.js";
import { showTab } from "../../shell/rail.js";
import { isPinned, toggleFavorite } from "./favorites.js";
import { renderChips, renderList, selectPrompt } from "./library.js";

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
// The grammar and the substitution are the pure functions of lib/prompt-tokens.js: {{name}}, {{#name}} (multi-line)
// and the choice token {{@first,second,third}} (a dropdown, first choice selected).
function promptTokens(text) {
  return parseTokens(text, S.STATE && S.STATE.user_tokens, S.STATE && S.STATE.machine_tokens);
}

// Substitute the reserved user tokens + whatever the operator filled in or chose. A blank input keeps its
// token literal — the copied prompt is then visibly incomplete rather than silently missing a word.
function fillPrompt(text, values) {
  return fillTokens(text, values, S.STATE && S.STATE.user_tokens);
}

// A draft that was filed to the Inbox as drift is gone from `drafts`, so Copy hands out the
// registry text. While that Inbox item is still open, say so; otherwise stay quiet.
function driftNote(p) {
  const id = S.driftFiled[p.key];
  if (!id || !((S.STATE && S.STATE.candidates) || []).some((c) => c.id === id)) return undefined;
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
  $("prompt-input-sub").replaceChildren(
    `${p.name} — ${inputs.length} input${inputs.length === 1 ? "" : "s"}. `,
    helpTip({ label: "the inputs", text: "Leave one blank to keep its token literal." }));
  fields.replaceChildren();
  const boxes = {};
  for (const input of inputs) {
    const tok = input.name;
    const row = el("div", "prompt-input-row");
    const lab = el("label", "prompt-input-label", input.kind === "choice" ? input.token : tok);
    lab.htmlFor = "pi-" + tok;
    let inp;
    if (input.kind === "choice") {
      // a dropdown of the choices, the first selected; Enter on it confirms the dialog
      const f = field({ kind: "select", options: input.choices, value: input.choices[0], ariaLabel: input.token });
      inp = f.input;
      inp.classList.add("prompt-input-field", "choice");
      inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } };
      inp.id = "pi-" + tok; inp.autocomplete = "off";
      boxes[tok] = inp;
      row.append(lab, f);
      fields.append(row);
      continue;
    }
    let wrapEl;
    if (input.multiline) {
      // Enter types a newline here; Copy stays on the button.
      wrapEl = field({ kind: "textarea", ariaLabel: tok, placeholder: `{{#${tok}}}` });
      inp = wrapEl.input;
      inp.classList.add("prompt-input-field", "multiline");
      inp.rows = 6; inp.spellcheck = false;
    } else {
      wrapEl = field({ ariaLabel: tok, placeholder: `{{${tok}}}` });
      inp = wrapEl.input;
      inp.classList.add("prompt-input-field");
      inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } };
    }
    inp.id = "pi-" + tok; inp.autocomplete = "off";
    boxes[tok] = inp;
    row.append(lab, wrapEl);
    fields.append(row);
  }
  const go = () => {
    const values = {};
    // Blank is blank either way; a filled multi-line value keeps its leading indentation
    // and inner newlines, losing only trailing whitespace.
    for (const input of inputs) {
      const raw = boxes[input.name].value;
      values[input.name] = input.multiline ? (raw.trim() ? raw.trimEnd() : "") : raw.trim();
    }
    closePromptInputs();
    copyText(fillPrompt(body, values), p.name, driftNote(p));
  };
  $("prompt-input-copy").onclick = go;
  $("prompt-input-cancel").onclick = closePromptInputs;
  modal.hidden = false;
  boxes[inputs[0].name].focus();
}

function openContextualEditor({ kind, ident }) {
  S.filterChip = "all";
  showTab("prompts");
  renderChips();
  renderList();
  selectPrompt(`${kind}:${ident}`);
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
  return { ...(p.fm || {}), ...(S.metaDrafts[p.key] || {}) };
}

function metaModified(p) {
  const d = S.metaDrafts[p.key];
  return !!d && Object.keys(d).length > 0;
}

function buildMetaPanel(p) {
  if (p.kind === "partial") return null;   // partials have no editable frontmatter
  const wrap = el("div", "meta-panel");
  const current = metaCurrent(p);

  const setField = (key, val) => {
    S.metaDrafts[p.key] = S.metaDrafts[p.key] || {};
    S.metaDrafts[p.key][key] = val;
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

  // Skills deploy to harnesses, so they carry targets; a prompt never deploys (it is used
  // from this view only), so its panel is description, version and category alone.
  if (p.kind !== "prompt") {
    const targetsWrap = el("div", "graph-field");
    targetsWrap.append(el("label", "", "Targets"));
    const targetsRow = el("div", "target-checks");
    const currentTargets = new Set(current.targets || []);
    for (const t of (S.STATE.known_targets || [])) {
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
  }

  const badge = el("span", "meta-modified-badge" + (metaModified(p) ? "" : " hidden"),
                   "● metadata modified");
  badge.id = "meta-modified-badge";
  wrap.append(badge);
  function refreshStatusBadge() {
    badge.classList.toggle("hidden", !metaModified(p));
  }

  return wrap;
}

// Supporting files themselves are edited in the full-size file workspace (Skills tab →
// Properties → Edit files →) — this stays only to gate the Prompt Library's "Revert"
// button, which resets a skill's body + metadata + any pending resource draft together as
// one full discard.
function resourcesModified(p) {
  return S.resourceDrafts[p.key] !== undefined;
}

function renderDetail() {
  const box = $("prompt-detail");
  box.replaceChildren();

  const p = S.selectedKey && S.PMAP.get(S.selectedKey);
  if (!p) {
    box.append(el("div", "empty-state",
      "Select a prompt to view, edit, copy, or compose."));
    return;
  }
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
  }
  // prompts: no chips — a prompt has no targets and never deploys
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
  let wasEditing = S.drafts[p.key] != null;
  const editor = buildContextualEditor({
    value: S.drafts[p.key] != null ? S.drafts[p.key] : p.body,
    onInput(value) {
      if (value === p.body) { delete S.drafts[p.key]; delete S.draftBase[p.key]; }
      else {
        if (S.drafts[p.key] == null) S.draftBase[p.key] = p.body;  // first edit: pin the base
        S.drafts[p.key] = value;
      }
      store.set(LS.drafts, S.drafts);
      store.set(LS.draftBase, S.draftBase);
      const isEditing = S.drafts[p.key] != null;
      if (isEditing !== wasEditing) { wasEditing = isEditing; renderList(); }
    },
    statusText(value) {
      const modified = S.drafts[p.key] != null;
      return `${modified ? "● " : ""}${value.length.toLocaleString()} chars · ${p.kind} · ${p.ident}`;
    },
    isModified() { return S.drafts[p.key] != null; },
  });
  editor.textarea.id = "detail-body";
  box.append(editor.root);

  const actions = el("div", "detail-actions");
  const left = el("span", "action-group");
  const copy = button({ label: "Copy", variant: "secondary" });
  copy.onclick = () => { copyPrompt(p); };
  const inComp = S.compose.items.includes(p.key);
  const comp = button({ label: inComp ? "Remove from compose" : "Add to compose", variant: "ghost" });
  comp.onclick = () => toggleCompose(p.key);
  const pinned = isPinned(p.key);
  const pin = button({ label: pinned ? "★ Pinned" : "☆ Pin", variant: "ghost" });
  pin.onclick = () => { toggleFavorite(p.key); renderDetail(); };
  left.append(copy, comp, pin);

  const right = el("span", "action-group save-group");
  const reason = el("input");
  reason.type = "text";
  reason.id = "detail-reason";
  reason.className = "detail-reason";
  reason.placeholder = "Reason (optional — logged on accept)";
  const save = button({ label: "Save to inbox", variant: "primary" });
  save.title = "Propose this edited prompt as an inbox candidate to Accept later";
  save.onclick = async () => {
    save.disabled = true;           // one click files one candidate: a second click while this runs does nothing
    try { await saveDraft(p, currentBody(p), reason.value); } finally { save.disabled = false; }
  };
  const revert = button({ label: "Revert", variant: "danger" });
  revert.disabled = S.drafts[p.key] == null && !metaModified(p) && !resourcesModified(p);
  revert.title = "Discard local edits (body + metadata + supporting files) and restore the registry text";
  revert.onclick = () => {
    delete S.drafts[p.key];
    delete S.draftBase[p.key];
    delete S.metaDrafts[p.key];
    delete S.resourceDrafts[p.key];
    store.set(LS.drafts, S.drafts);
    store.set(LS.draftBase, S.draftBase);
    renderDetail();
    renderList();
  };
  right.append(reason, save, revert);
  actions.append(left, right);
  box.append(actions);
}

function currentBody(p) {
  const ta = $("detail-body");
  return ta && S.selectedKey === p.key ? ta.value
    : (S.drafts[p.key] != null ? S.drafts[p.key] : p.body);
}

async function saveDraft(p, body, reason) {
  const payload = { kind: p.kind, ident: p.ident, body, reason };
  if (p.kind !== "partial" && S.metaDrafts[p.key]) payload.fields = S.metaDrafts[p.key];
  if (p.kind === "skill" && S.resourceDrafts[p.key] !== undefined) {
    payload.resources = S.resourceDrafts[p.key];
  }
  const res = await fetch("/api/propose", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const out = await res.json();
  if (out.ok) {
    toast(out.duplicate
      ? `Already proposed → inbox/${out.id} — review it in the Inbox tab.`
      : `Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
    // what was filed is now the candidate; the local copy is dropped, as the Skills workbench does
    delete S.drafts[p.key]; delete S.draftBase[p.key]; delete S.metaDrafts[p.key]; delete S.resourceDrafts[p.key];
    store.set(LS.drafts, S.drafts); store.set(LS.draftBase, S.draftBase);
    await refresh();          // surface the new candidate + bump the Inbox pill
  } else {
    toast(`Error: ${out.error}`, 5000);
  }
}

export { closePromptInputs, copyPrompt, openContextualEditor, renderDetail, saveDraft };
