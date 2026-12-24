// Console preferences: the theme and the seven adjustable style values per theme (border colour,
// border strength, button outline, four accents). The owner's choices live in the overlay user.yaml `console:` block
// (served as state.console_prefs); this module holds the note's defaults, resolves what is in effect and
// applies it as CSS variables. Pure except `applyTheme` / `applyAppearance` (DOM) and the localStorage
// mirror that lets the first paint use the saved look before /api/state answers. No imports.

export const KEYS = ["border", "border_strength", "button_outline", "primary", "secondary", "pending", "error"];
export const COLOR_KEYS = ["border", "button_outline", "primary", "secondary", "pending", "error"];
export const THEMES = ["dark", "light"];

// The defaults of the design system note (clew/references/mitos_ui_redesign/mitos_design_system.md).
export const DEFAULTS = {
  dark: { border: "#94a3b8", border_strength: 14, button_outline: "#64748b", primary: "#38bdf8", secondary: "#34d399", pending: "#f59e0b", error: "#f87171" },
  light: { border: "#e2e8f0", border_strength: 100, button_outline: "#64748b", primary: "#0284c7", secondary: "#10b981", pending: "#f59e0b", error: "#ef4444" },
};

const MIRROR_KEY = "oc.prefs";

// The theme in effect: the saved choice, else the system setting.
export function resolveTheme(saved, systemPrefersLight) {
  const t = saved && saved.theme;
  return t === "dark" || t === "light" ? t : (systemPrefersLight ? "light" : "dark");
}

// A theme's values in effect: what the owner saved over the note's defaults.
export function effectiveValues(theme, saved) {
  const stored = (saved && saved.appearance && saved.appearance[theme]) || {};
  const out = { ...DEFAULTS[theme] };
  for (const k of KEYS) if (stored[k] !== undefined && stored[k] !== null) out[k] = stored[k];
  return out;
}

// Only the values that differ from the defaults: what is stored in user.yaml ("only what the owner changed").
export function deltaFromDefaults(theme, values) {
  const out = {};
  for (const k of KEYS) {
    if (values[k] !== undefined && String(values[k]).toLowerCase() !== String(DEFAULTS[theme][k]).toLowerCase()) {
      out[k] = k === "border_strength" ? Number(values[k]) : String(values[k]).toLowerCase();
    }
  }
  return out;
}

// The CSS custom properties a set of values sets on :root.
export function cssVars(values) {
  return {
    "--border-color": values.border,
    "--border-strength": `${values.border_strength}%`,
    "--btn-line": values.button_outline,
    "--primary": values.primary,
    "--secondary": values.secondary,
    "--pending": values.pending,
    "--error": values.error,
  };
}

export function applyAppearance(values, root) {
  const el = root || document.documentElement;
  for (const [name, v] of Object.entries(cssVars(values))) el.style.setProperty(name, v);
}

export function applyTheme(theme, root) {
  (root || document.documentElement).dataset.theme = theme;
}

export function systemPrefersLight() {
  try { return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches); }
  catch (e) { return false; }
}

// Apply the theme and its appearance together; returns the theme applied.
export function applyPrefs(saved) {
  const theme = resolveTheme(saved, systemPrefersLight());
  applyTheme(theme);
  applyAppearance(effectiveValues(theme, saved));
  return theme;
}

// ── the localStorage mirror (first paint only; the server's console_prefs is the truth) ──
export function readMirror() {
  try { const v = JSON.parse(localStorage.getItem(MIRROR_KEY)); return v && typeof v === "object" ? v : null; }
  catch (e) { return null; }
}

export function writeMirror(saved) {
  try { localStorage.setItem(MIRROR_KEY, JSON.stringify({ theme: saved && saved.theme, appearance: (saved && saved.appearance) || {} })); }
  catch (e) { /* private mode */ }
}
