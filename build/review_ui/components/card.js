// Shared card (components/card.css). Variants: elevated, action (header with controls), interactive
// (the whole card is a button). `body` takes nodes or strings; `actions` takes nodes for the header's right side.
import { el } from "../core/dom.js";

export function card({ variant = "", title = "", actions = [], body = [], onClick = null, className = "" } = {}) {
  const root = el(onClick ? "button" : "div", `ui-card${variant ? " ui-card--" + variant : ""}${onClick ? " ui-card--interactive" : ""}${className ? " " + className : ""}`);
  if (onClick) { root.type = "button"; root.addEventListener("click", onClick); }
  if (title || actions.length) {
    const head = el("div", "ui-card__head");
    head.append(typeof title === "string" ? el("div", "ui-card__title", title) : title);
    if (actions.length) { const a = el("div", "ui-card__actions"); a.append(...actions); head.append(a); }
    root.append(head);
  }
  const content = el("div", "ui-card__body");
  content.append(...[].concat(body));
  root.append(content);
  root.bodyEl = content;
  return root;
}
