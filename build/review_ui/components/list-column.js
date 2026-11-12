// Shared list column (components/list-column.css): title with its count, a filter with a clear control, a
// collapse control and a grouped body. The collapsed state is kept in localStorage under `oc.navCollapsed.<key>`
// so it survives a reload; collapsed, only the expand control remains and the column gives its width away.
import { el } from "../core/dom.js";
import { store } from "../core/state.js";
import { button } from "./button.js";
import { field } from "./field.js";

const KEY = "oc.navCollapsed";

export function isCollapsed(key) { return !!(store.get(KEY, {}) || {})[key]; }
export function setCollapsed(key, value) { const m = { ...(store.get(KEY, {}) || {}) }; m[key] = !!value; store.set(KEY, m); }

// listColumn({key, title, count, filter:{value, placeholder, onInput}, actions, groups, onToggle}) -> element
// `groups` = [{label?, rows:[{label, meta?, current?, onClick, node?}]}]; a row may pass a ready-made `node`.
// The one collapse control every list column uses (Inbox, Projects, Skills, Prompt Library): the same button
// in the same place, at the end of the column's head; collapsed, it is the only thing left, at the top of a
// narrow strip.
export function collapseToggle({ key, title, collapsed, onToggle = null }) {
  return button({ variant: "icon", icon: collapsed ? "›" : "‹", title: collapsed ? `Expand ${title}` : `Collapse ${title}`, className: "ui-list-column__collapse",
    onClick: () => { setCollapsed(key, !collapsed); if (onToggle) onToggle(!collapsed); } });
}

// The head of a list column: the title, its count, the actions, the collapse control.
export function listHead({ key, title, count = null, actions = [], onToggle = null }) {
  const head = el("div", "ui-list-column__head");
  head.append(el("div", "ui-list-column__title", title));
  if (count != null) head.append(el("span", "ui-list-column__count", String(count)));
  head.append(...actions, collapseToggle({ key, title, collapsed: false, onToggle }));
  return head;
}

export function listColumn({ key = "", title = "", count = null, filter = null, actions = [], groups = [], onToggle = null, className = "" } = {}) {
  const collapsed = key ? isCollapsed(key) : false;
  const root = el("aside", `ui-list-column${collapsed ? " is-collapsed" : ""}${className ? " " + className : ""}`);
  if (collapsed) { root.append(collapseToggle({ key, title, collapsed, onToggle })); return root; }
  root.append(listHead({ key, title, count, actions, onToggle }));
  if (filter) {
    const f = field({ kind: "icon", icon: "⌕", value: filter.value || "", placeholder: filter.placeholder || "Filter…", ariaLabel: filter.placeholder || "Filter",
      onInput: filter.onInput, onClear: () => filter.onInput(""), });
    const holder = el("div", "ui-list-column__filter"); holder.append(f);
    root.append(holder);
    root.filterInput = f.input;
  }
  const body = el("div", "ui-list-column__body");
  for (const g of groups) {
    if (g.label) body.append(el("div", "ui-list-column__group", g.label));
    for (const r of g.rows) {
      if (r.node) { body.append(r.node); continue; }
      const row = el("button", "ui-list-column__row");
      row.type = "button";
      row.append(el("span", "", r.label));
      if (r.meta) row.append(el("span", "ui-list-column__count", r.meta));
      if (r.current) row.setAttribute("aria-current", "true");
      row.addEventListener("click", r.onClick);
      body.append(row);
    }
  }
  root.append(body);
  root.bodyEl = body;
  return root;
}
