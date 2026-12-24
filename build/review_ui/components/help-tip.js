// Shared help mark (components/help-tip.css): a round "?" beside a setting or a title; its text shows while
// someone points at it, tabs to it or taps it. Only explanations go behind it: a warning, an error, a reason
// or an empty-state text stays on screen. The rules:
//   - no time limit; the pointer can move onto the text; one text at a time
//   - it closes when mark and text are both left and the mark has no focus, when the focus moves on, and at a
//     tap elsewhere; a tap on the mark never closes it
//   - Escape closes the text and nothing else; it opens again only at a new pointing, tab or tap
//   - a press on the mark never reaches the control beside it
import { el } from "../core/dom.js";

const EDGE = 8;              // px between the text and the window's edges
const LEAVE_MS = 200;        // time to cross from the mark to its text
let seq = 0;
let current = null;          // the open one: { close }

// helpTip({label, text}) -> element, with the text element on `.text` (for a text that changes while someone
// types). The text waits hidden beside its mark; open, it is a child of <body>, so no dialog or panel cuts it
// off or covers it.
export function helpTip({ label = "", text = "" } = {}) {
  const root = el("span", "ui-help");
  const mark = el("button", "ui-help-tip", "?");
  mark.type = "button";
  mark.setAttribute("aria-label", `Help for ${label}`);
  const box = el("span", "ui-help-tip__text", text);
  box.id = `help-tip-${++seq}`;
  box.setAttribute("role", "tooltip");
  box.hidden = true;
  mark.setAttribute("aria-describedby", box.id);
  root.append(mark, box);
  root.text = box;

  const self = { close };
  let onMark = false, onText = false, away = false, timer = 0, watch = null;

  function place() {
    const m = mark.getBoundingClientRect(), b = box.getBoundingClientRect();
    const below = m.bottom + 6, above = m.top - 6 - b.height;
    const top = below + b.height <= innerHeight - EDGE || above < EDGE ? below : above;
    box.style.left = `${Math.max(EDGE, Math.min(m.left, innerWidth - EDGE - b.width))}px`;
    box.style.top = `${Math.max(EDGE, Math.min(top, innerHeight - EDGE - b.height))}px`;
  }
  function open() {
    clearTimeout(timer);
    if (current === self) return;
    if (current) current.close();
    current = self;
    document.body.append(box);
    box.hidden = false;
    mark.classList.add("is-open");
    place();
    addEventListener("keydown", onKey, true);
    addEventListener("pointerdown", onPress, true);
    addEventListener("scroll", place, true);
    addEventListener("resize", place);
    // its view was drawn anew or closed: the text goes too; a text that changed is placed anew
    watch = new MutationObserver(() => { if (mark.isConnected) place(); else close(); });
    watch.observe(document.body, { childList: true, characterData: true, subtree: true });
  }
  function close() {
    clearTimeout(timer);
    if (current !== self) return;
    current = null;
    onText = false;
    watch.disconnect();
    removeEventListener("keydown", onKey, true);
    removeEventListener("pointerdown", onPress, true);
    removeEventListener("scroll", place, true);
    removeEventListener("resize", place);
    box.hidden = true;
    mark.classList.remove("is-open");
    root.append(box);
  }
  function leave() {
    clearTimeout(timer);
    timer = setTimeout(() => { if (!onMark && !onText && document.activeElement !== mark) close(); }, LEAVE_MS);
  }
  // in the capture phase, before any dialog, panel or editor hears it
  function onKey(e) {
    if (e.key !== "Escape") return;
    e.preventDefault(); e.stopImmediatePropagation();
    close();
  }
  function onPress(e) { if (!mark.contains(e.target) && !box.contains(e.target)) close(); }

  const mouse = (fn) => (e) => { if (e.pointerType !== "touch") fn(); };
  mark.addEventListener("pointerenter", mouse(() => { onMark = true; open(); }));
  mark.addEventListener("pointerleave", mouse(() => { onMark = false; leave(); }));
  box.addEventListener("pointerenter", mouse(() => { onText = true; }));
  box.addEventListener("pointerleave", mouse(() => { onText = false; leave(); }));
  mark.addEventListener("focus", () => { if (away) away = false; else open(); });
  mark.addEventListener("blur", () => {
    if (document.activeElement === mark) { away = true; return; }     // the window lost the focus, not the mark
    if (!onText) close();                                             // a press on the text may select from it
  });
  mark.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); open(); });
  return root;
}

// A title or a label with its help mark beside it, for what is not a field().
export function withHelp(node, label, text) {
  const row = el("div", "ui-help-row");
  const tip = helpTip({ label, text });
  row.append(node, tip);
  row.text = tip.text;
  return row;
}
