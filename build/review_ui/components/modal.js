// Shared modal dialog (components/modal.css). Contract: Esc and Cancel close it and leave the view as it
// was; a backdrop click closes it only when it holds no form (`hasForm` false); focus is trapped inside and
// returns to the opener; an Escape the editor used to leave fullscreen (preventDefault) closes nothing.
import { el } from "../core/dom.js";
import { button } from "./button.js";
import { withHelp } from "./help-tip.js";

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
let openCount = 0;

export function modalOpen() { return openCount > 0; }

// openModal({title, body, actions, hasForm, onClose}) -> {close, root, panel}
// `help` is an explanation of the dialog, behind a help mark beside its title.
// `actions` = [{label, variant, onClick(close, button)}]; a Cancel button is added first unless `cancel: false`.
export function openModal({ title = "", help = "", body = [], actions = [], hasForm = false, cancel = true, cancelLabel = "Cancel", onClose = null, className = "" } = {}) {
  const opener = document.activeElement;
  const root = el("div", "ui-modal");
  const panel = el("div", `ui-modal__panel${className ? " " + className : ""}`);
  panel.setAttribute("role", "dialog"); panel.setAttribute("aria-modal", "true"); panel.setAttribute("aria-label", title);
  const head = el("div", "ui-modal__head");
  const heading = el("h3", "ui-modal__title", title);
  head.append(help ? withHelp(heading, title, help) : heading);
  const content = el("div", "ui-modal__body");
  content.append(...[].concat(body));
  const foot = el("div", "ui-modal__foot");
  let closed = false;
  function close(reason) {
    if (closed) return;
    closed = true;
    openCount--;
    document.removeEventListener("keydown", onKey);
    root.remove();
    if (opener && opener.focus) opener.focus();
    if (onClose) onClose(reason || "close");
  }
  head.append(button({ variant: "icon", icon: "×", title: "Close (Esc)", onClick: () => close("cancel") }));
  if (cancel) foot.append(button({ label: cancelLabel, variant: "secondary", onClick: () => close("cancel") }));
  for (const a of actions) {
    const b = button({ label: a.label, variant: a.variant || "secondary", disabled: a.disabled });
    b.addEventListener("click", () => a.onClick && a.onClick(close, b));     // the button is passed so a handler can disable it mid-request
    foot.append(b);
  }
  panel.append(head, content);
  if (cancel || actions.length) panel.append(foot);
  root.append(panel);
  function onKey(e) {
    if (e.key === "Escape") {
      if (e.defaultPrevented) return;        // the editor just left fullscreen with this Escape
      e.preventDefault(); e.stopPropagation(); close("cancel");
    } else if (e.key === "Tab") {
      const items = [...panel.querySelectorAll(FOCUSABLE)].filter((n) => !n.hidden && n.offsetParent !== null);
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!panel.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    }
  }
  root.addEventListener("mousedown", (e) => { if (e.target === root && !hasForm) close("cancel"); });
  document.addEventListener("keydown", onKey);
  openCount++;
  document.body.append(root);
  const first = content.querySelector("input, select, textarea") || panel.querySelector(FOCUSABLE);
  if (first) first.focus();
  return { close, root, panel, content };
}
