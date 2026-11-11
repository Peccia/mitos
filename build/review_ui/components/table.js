// Shared table (components/table.css). Variants: standard, interactive (a row click handler), selectable
// (a checkbox column driven by `selected` and `onSelect`). `columns` = [{key, label, render?(row)}]; `rows` = objects.
// A row may carry `group: true` and `label` to draw a heading row, or `editor: Node` to draw an editor under the row above. Cells are filled with textContent or a node.
import { el } from "../core/dom.js";

export function table({ columns = [], rows = [], variant = "standard", onRowClick = null, selected = null, onSelect = null, rowKey = (r) => r.id, className = "" } = {}) {
  const t = el("table", `ui-table ui-table--${variant}${className ? " " + className : ""}`);
  const head = el("tr");
  if (variant === "selectable") head.append(el("th", "ui-table__select"));
  for (const c of columns) head.append(el("th", "", c.label));
  const thead = el("thead"); thead.append(head); t.append(thead);
  const body = el("tbody");
  for (const r of rows) {
    if (r.editor) {                       // an editor opened in place, directly under the row above it
      const er = el("tr", "ui-table__editor");
      const td = el("td"); td.colSpan = columns.length + (variant === "selectable" ? 1 : 0);
      td.append(r.editor); er.append(td); body.append(er); continue;
    }
    if (r.group) {
      const g = el("tr", "ui-table__group");
      const td = el("td", "", r.label); td.colSpan = columns.length + (variant === "selectable" ? 1 : 0);
      g.append(td); body.append(g); continue;
    }
    const tr = el("tr", r.className || "");
    const key = rowKey(r);
    if (variant === "selectable") {
      const td = el("td", "ui-table__select");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = !!(selected && selected.has(key));
      cb.setAttribute("aria-label", "Select row");
      cb.addEventListener("change", () => onSelect && onSelect(key, cb.checked));
      td.append(cb); tr.append(td);
      if (cb.checked) tr.classList.add("is-selected");
    }
    for (const c of columns) {
      const td = el("td");
      const v = c.render ? c.render(r) : r[c.key];
      if (v instanceof Node) td.append(v); else if (v != null) td.textContent = String(v);
      tr.append(td);
    }
    if (variant === "interactive" && onRowClick) {
      tr.tabIndex = 0;
      tr.addEventListener("click", () => onRowClick(r));
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") onRowClick(r); });
    }
    body.append(tr);
  }
  t.append(body);
  return t;
}
