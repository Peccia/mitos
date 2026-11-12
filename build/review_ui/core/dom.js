import { toast } from "../components/toast.js";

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

// `note`, when given, replaces the character count in the success toast.
async function copyText(text, label, note) {
  try {
    await navigator.clipboard.writeText(text);
    toast(note || `Copied ${label} (${text.length.toLocaleString()} chars)`);
  } catch (e) {
    toast("Clipboard unavailable — select and copy from the expanded text.");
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

export { $, copyText, el, makeRowFocusable, truncate };
