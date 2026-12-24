// Shared slide-over (components/slide-over.css): a panel from the right edge; `dim` darkens the view
// behind it; `help` is an explanation behind a help mark beside the title; Esc closes it (unless an editor just used that Escape to leave fullscreen).
import { el } from "../core/dom.js";
import { button } from "./button.js";
import { withHelp } from "./help-tip.js";

let openCount = 0;
export function slideOverOpen() { return openCount > 0; }

export function openSlideOver({ title = "", help = "", body = [], dim = false, onClose = null, className = "" } = {}) {
  const opener = document.activeElement;
  const root = el("div", `ui-slide-over${dim ? " ui-slide-over--dim" : ""}`);
  const panel = el("div", `ui-slide-over__panel${className ? " " + className : ""}`);
  panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", title);
  const head = el("div", "ui-slide-over__head");
  const heading = el("h3", "ui-slide-over__title", title);
  head.append(help ? withHelp(heading, title, help) : heading);
  const content = el("div", "ui-slide-over__body");
  content.append(...[].concat(body));
  let closed = false;
  function close(reason) {
    if (closed) return;
    closed = true; openCount--;
    document.removeEventListener("keydown", onKey);
    root.remove();
    if (opener && opener.focus) opener.focus();
    if (onClose) onClose(reason || "close");
  }
  function onKey(e) { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); close("cancel"); } }
  head.append(button({ variant: "icon", icon: "×", title: "Close (Esc)", onClick: () => close("cancel") }));
  panel.append(head, content);
  root.append(panel);
  if (dim) root.addEventListener("mousedown", (e) => { if (e.target === root) close("cancel"); });
  document.addEventListener("keydown", onKey);
  openCount++;
  document.body.append(root);
  return { close, root, panel, content };
}
