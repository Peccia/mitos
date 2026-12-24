// The Appearance panel: a slide-over from the right (it does not dim the view, so the owner sees every
// border and accent change live) with a colour input for the border, a range for its strength, a colour
// input for the button outline and four for the accents, all for the current theme. A change sets the CSS variables at once.
// Save posts that theme's changed values to /api/console/prefs (the overlay user.yaml `console:` block);
// Cancel restores the saved values; Reset loads the note's defaults into the controls and Save then
// stores `appearance.<theme>: null`.
import { toast } from "../components/toast.js";
import { button } from "../components/button.js";
import { openSlideOver } from "../components/slide-over.js";
import { field } from "../components/field.js";
import { el } from "../core/dom.js";
import { S } from "../core/state.js";
import { post } from "../core/api.js";
import { applyAppearance, DEFAULTS, deltaFromDefaults, effectiveValues, KEYS, writeMirror } from "../core/prefs.js";

let panel = null;

export function appearanceOpen() { return !!panel; }

const LABELS = {
  border: "Border colour", border_strength: "Border strength", button_outline: "Button outline", primary: "Primary",
  secondary: "Secondary", pending: "Pending", error: "Error",
};

export function openAppearance() {
  if (panel) return panel;
  const saved = (S.STATE && S.STATE.console_prefs) || {};
  const theme = document.documentElement.dataset.theme || "dark";
  const savedValues = effectiveValues(theme, saved);
  const values = { ...savedValues };
  let reset = false;
  const inputs = {};

  const rows = [];
  for (const key of KEYS) {
    const row = el("div", "appearance-row");
    row.append(el("span", "appearance-label", LABELS[key]));
    const readout = el("span", "appearance-readout", key === "border_strength" ? `${values[key]}%` : String(values[key]));
    const f = field({
      kind: key === "border_strength" ? "range" : "color", value: String(values[key]), min: 5, max: 100, step: 1,
      ariaLabel: `${LABELS[key]} (${theme} theme)`,
      onInput: (v) => {
        values[key] = key === "border_strength" ? Number(v) : v;
        readout.textContent = key === "border_strength" ? `${values[key]}%` : v;
        applyAppearance(values);
      },
    });
    const input = f.input;
    inputs[key] = { input, readout };
    row.append(f, readout);
    rows.push(row);
  }

  const note = el("p", "appearance-note", `These settings are for the ${theme} theme; the ${theme === "dark" ? "light" : "dark"} theme keeps its own. They are saved in your overlay user.yaml (console:) and never reach a deployed file.`);

  function fill(vals) {
    for (const key of KEYS) {
      values[key] = vals[key];
      inputs[key].input.value = String(vals[key]);
      inputs[key].readout.textContent = key === "border_strength" ? `${vals[key]}%` : String(vals[key]);
    }
    applyAppearance(values);
  }

  const resetBtn = button({ label: "Reset", variant: "ghost", title: `Return the ${theme} theme to the design system defaults`,
    onClick: () => { reset = true; fill(DEFAULTS[theme]); } });
  const saveBtn = button({ label: "Save", variant: "primary", onClick: async () => {
    const delta = deltaFromDefaults(theme, values);
    const appearance = { [theme]: Object.keys(delta).length ? delta : null };   // null = back to the note's defaults
    const out = await post("/api/console/prefs", { appearance });
    if (out && out.ok) {
      if (S.STATE) S.STATE.console_prefs = out.console_prefs;
      writeMirror(out.console_prefs);
      toast("Appearance saved");
      saved.appearance = out.console_prefs.appearance;
      closed = true;
      ref.close("saved");
    } else {
      toast(`Could not save: ${(out && out.error) || "server unreachable"}`);
    }
  } });

  let closed = false;
  const ref = openSlideOver({
    title: "Appearance", dim: false, className: "appearance-panel",
    body: [note, ...rows, el("div", "appearance-actions")],
    onClose: () => {
      panel = null;
      if (!closed) applyAppearance(effectiveValues(theme, (S.STATE && S.STATE.console_prefs) || {}));   // Cancel / Esc restores
    },
  });
  const actions = ref.content.querySelector(".appearance-actions");
  actions.append(resetBtn, button({ label: "Cancel", onClick: () => ref.close("cancel") }), saveBtn);
  panel = ref;
  return ref;
}
