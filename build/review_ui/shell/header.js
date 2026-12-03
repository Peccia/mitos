// The one header above every view: `mitos / <view>`, the compile pill and machine selector (rendered by
// shell/ops.js into the same elements), Appearance, the Dark/Light toggle, and Reload, Compile, Deploy,
// Pull and Commit (the last two act on the overlay, registry/local, against its hub).
// Static markup lives in index.html; this module owns the view name and the theme toggle.
import { $ } from "../core/dom.js";
import { S } from "../core/state.js";
import { post } from "../core/api.js";
import { applyPrefs, applyAppearance, applyTheme, effectiveValues, readMirror, resolveTheme, systemPrefersLight, writeMirror } from "../core/prefs.js";
import { openAppearance } from "./appearance.js";

// One map from view id to the name the header shows.
export const VIEW_NAMES = { inbox: "inbox", graph: "projects", skills: "skills", prompts: "prompts" };

export function setHeaderView(which) {
  const n = $("header-view");
  if (n) n.textContent = VIEW_NAMES[which] || which;
}

export function currentSaved() {
  return (S.STATE && S.STATE.console_prefs) || {};
}

// First paint: the mirror of the last saved look (before /api/state answers).
export function bootTheme() {
  applyPrefs(readMirror());
}

// After /api/state: the server's console_prefs is the truth; the mirror follows it.
export function reconcileTheme() {
  const saved = currentSaved();
  applyPrefs(saved);
  writeMirror(saved);
  syncToggle();
}

function syncToggle() {
  const b = $("theme-toggle");
  if (!b) return;
  const theme = document.documentElement.dataset.theme;
  b.setAttribute("aria-pressed", theme === "light" ? "true" : "false");
  b.title = `Switch between the dark and the light theme (now ${theme})`;
}

export async function toggleTheme() {
  const saved = currentSaved();
  const now = document.documentElement.dataset.theme || resolveTheme(saved, systemPrefersLight());
  const next = now === "dark" ? "light" : "dark";
  applyTheme(next);
  applyAppearance(effectiveValues(next, saved));
  const out = await post("/api/console/prefs", { theme: next });
  if (out && out.ok) {
    if (S.STATE) S.STATE.console_prefs = out.console_prefs;
    writeMirror(out.console_prefs);
  }
  syncToggle();
}

export function wireHeader() {
  $("theme-toggle").onclick = () => toggleTheme();
  $("appearance-open").onclick = () => openAppearance();
  syncToggle();
}
