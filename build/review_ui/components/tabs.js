// Shared tabs (components/tabs.css). `items` = [{id, label, badge?, closable?}]; `active` is the selected id.
// Returns the tab strip; `.select(id)` re-marks the selection without re-rendering the content.
import { el } from "../core/dom.js";

export function tabs({ items = [], active = "", onSelect = null, onClose = null, label = "Tabs" } = {}) {
  const strip = el("div", "ui-tabs");
  strip.setAttribute("role", "tablist"); strip.setAttribute("aria-label", label);
  const buttons = new Map();
  for (const it of items) {
    const b = el("button", "ui-tab");
    b.type = "button"; b.setAttribute("role", "tab");
    b.append(document.createTextNode(it.label));
    if (it.badge) b.append(el("span", "ui-tab__badge", it.badge));
    if (it.closable && onClose) {
      const x = el("span", "ui-tab__close", "×");
      x.setAttribute("role", "button"); x.setAttribute("aria-label", `Close ${it.label}`); x.tabIndex = 0;
      x.addEventListener("click", (e) => { e.stopPropagation(); onClose(it.id); });
      b.append(x);
    }
    b.addEventListener("click", () => { strip.select(it.id); if (onSelect) onSelect(it.id); });
    buttons.set(it.id, b);
    strip.append(b);
  }
  strip.select = (id) => { for (const [k, b] of buttons) b.setAttribute("aria-selected", k === id ? "true" : "false"); };
  strip.select(active);
  return strip;
}
