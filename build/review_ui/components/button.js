// Shared button (components/button.css). Variants: primary, secondary (default), ghost, danger, icon.
// `icon` adds a leading glyph to any variant (the console draws glyphs as text, no icon font).
import { el } from "../core/dom.js";

export function button({ label = "", variant = "secondary", icon = "", title = "", onClick = null, disabled = false, type = "button", className = "" } = {}) {
  const b = el("button", `ui-btn ui-btn--${variant}${className ? " " + className : ""}`);
  b.type = type;
  if (icon) b.append(el("span", "ui-btn__icon", icon));
  if (label) b.append(document.createTextNode(label));
  if (variant === "icon") b.setAttribute("aria-label", title || label);
  if (title) b.title = title;
  b.disabled = !!disabled;
  if (onClick) b.addEventListener("click", onClick);
  return b;
}
