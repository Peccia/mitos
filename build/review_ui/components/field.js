// Shared input field (components/field.css). Kinds: text, icon (leading glyph), select, textarea, color, range.
// Returns the wrapper; `.input` is the real <input>/<select>/<textarea>. `onClear` adds a clear control
// that shows while the field holds text (the filter boxes). `hint` explains the setting: it sits behind a help
// mark, beside the label on screen but after the control in the markup, because a label passes a click to the
// first control inside it.
import { el } from "../core/dom.js";
import { helpTip } from "./help-tip.js";

export function field({ kind = "text", label = "", value = "", placeholder = "", options = [], icon = "", hint = "", onInput = null, onChange = null, onClear = null, ariaLabel = "", min = 0, max = 100, step = 1 } = {}) {
  const wrap = el("label", `ui-field ui-field--${kind}`);
  if (label) wrap.append(el("span", "ui-field__label", label));
  const row = el("div", "ui-field__control");
  if (icon) row.append(el("span", "ui-field__icon", icon));
  let control;
  if (kind === "select") {
    control = el("select", "ui-field__input");
    for (const o of options) {
      const opt = el("option", "", typeof o === "string" ? o : o.label);
      opt.value = typeof o === "string" ? o : o.value;
      control.append(opt);
    }
    control.value = value;
  } else if (kind === "textarea") {
    control = el("textarea", "ui-field__input");
    control.value = value;
  } else {
    control = el("input", "ui-field__input");
    control.type = kind === "color" || kind === "range" ? kind : "text";
    if (kind === "range") { control.min = String(min); control.max = String(max); control.step = String(step); }
    control.value = value;
  }
  if (placeholder) control.placeholder = placeholder;
  if (ariaLabel || label) control.setAttribute("aria-label", ariaLabel || label);
  if (onInput) control.addEventListener("input", () => onInput(control.value));
  if (onChange) control.addEventListener("change", () => onChange(control.value));
  row.append(control);
  if (onClear) {
    const clear = el("button", "ui-field__clear", "×");
    clear.type = "button"; clear.title = "Clear"; clear.setAttribute("aria-label", "Clear");
    clear.hidden = !value;
    clear.addEventListener("click", () => { control.value = ""; clear.hidden = true; onClear(); control.focus(); });
    control.addEventListener("input", () => { clear.hidden = !control.value; });
    row.append(clear);
  }
  wrap.append(row);
  if (hint) {
    wrap.classList.add("ui-field--help");
    wrap.append(helpTip({ label: label || ariaLabel, text: hint }));
  }
  wrap.input = control;
  return wrap;
}
