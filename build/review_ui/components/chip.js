// Shared chip (components/chip.css). Variants: action (a button), input (removable), icon (leading glyph),
// status (read-only; `tone` = ok | info | pending | error), stage (the note's violet), id (monospace).
// An id chip that copies passes `onClick`.
import { el } from "../core/dom.js";

export function chip({ label = "", variant = "status", tone = "", icon = "", title = "", onClick = null, onRemove = null, active = false, id = false } = {}) {
  const asButton = !!onClick;
  const nested = asButton && !!onRemove;      // a saved filter: the label applies it, the × deletes it (two buttons, not nested)
  const c = el(asButton && !nested ? "button" : "span", "ui-chip");
  if (asButton && !nested) c.type = "button";
  if (variant === "stage") c.classList.add("ui-chip--stage");
  else if (variant === "status" || tone) c.classList.add("ui-chip--status");
  if (tone) c.classList.add(`ui-chip--${tone}`);
  if (id) c.classList.add("ui-chip--id");
  if (active) c.classList.add("is-active");
  if (icon) c.append(el("span", "ui-chip__icon", icon));
  if (nested) {
    const lb = el("button", "ui-chip__label", label);
    lb.type = "button";
    lb.addEventListener("click", onClick);
    c.append(lb);
  } else {
    c.append(document.createTextNode(label));
    if (onClick) c.addEventListener("click", onClick);
  }
  if (title) c.title = title;
  if (onRemove) {
    const x = el("button", "ui-chip__remove", "×");
    x.type = "button";
    x.setAttribute("aria-label", `Remove ${label}`);
    x.addEventListener("click", (e) => { e.stopPropagation(); onRemove(e); });
    c.append(x);
  }
  return c;
}
