import { el } from "../core/dom.js";

// ── Contextual Editor: the shared textarea+gutter+toolbar+preview editing surface,
// used by the Prompt Library detail pane (below) and the Skills tab's skill editor.
// A caller owns everything around it — header, status text, action row — since those
// differ per context (Save-to-inbox/Revert here, Save-as-new-skill/Cancel there); this
// only owns the editing surface itself.
//
// opts: { value: string, onInput(newValue), statusText(value) -> string,
//         isModified?() -> bool, hideFullscreen?: bool }
// returns: { root, textarea, refreshStatus() }
function buildContextualEditor(opts) {
  const root = el("div", "ce-root");
  const ta = el("textarea");
  ta.spellcheck = false;
  ta.value = opts.value;

  // ── markdown toolbar: wraps the selection (or inserts at the cursor) — plain
  // textarea selection splicing, no editor library needed. ──────────────────────
  function wrapSelection(before, after) {
    const start = ta.selectionStart, end = ta.selectionEnd;
    const sel = ta.value.slice(start, end);
    ta.value = ta.value.slice(0, start) + before + sel + after + ta.value.slice(end);
    ta.selectionStart = start + before.length;
    ta.selectionEnd = start + before.length + sel.length;
    ta.dispatchEvent(new Event("input"));
    ta.focus();
  }
  function prefixLines(prefix) {
    const start = ta.selectionStart, end = ta.selectionEnd;
    const lineStart = ta.value.lastIndexOf("\n", start - 1) + 1;
    let lineEnd = ta.value.indexOf("\n", end);
    if (lineEnd < 0) lineEnd = ta.value.length;
    const block = ta.value.slice(lineStart, lineEnd);
    const prefixed = block.split("\n").map((l) => prefix + l).join("\n");
    ta.value = ta.value.slice(0, lineStart) + prefixed + ta.value.slice(lineEnd);
    ta.selectionStart = lineStart;
    ta.selectionEnd = lineStart + prefixed.length;
    ta.dispatchEvent(new Event("input"));
    ta.focus();
  }
  const toolbar = el("div", "editor-toolbar");
  const tbtn = (icon, title, action) => {
    const b = el("button", "tiny ghost icon-btn", icon);
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    b.onclick = (e) => { e.preventDefault(); action(); };
    return b;
  };
  toolbar.append(
    tbtn("B", "Bold", () => wrapSelection("**", "**")),
    tbtn("I", "Italic", () => wrapSelection("_", "_")),
    tbtn("</>", "Inline code", () => wrapSelection("`", "`")),
    tbtn("🔗", "Link", () => wrapSelection("[", "](url)")),
    tbtn("H", "Heading", () => prefixLines("## ")),
    tbtn("≡", "Bulleted list", () => prefixLines("- ")),
    el("span", "toolbar-divider"),
  );
  const previewToggle = el("button", "tiny ghost", "Preview");
  previewToggle.type = "button";
  toolbar.append(previewToggle);

  // Fullscreen toggle — a pure CSS class swap (.ce-root.fullscreen fixes the whole
  // editor over the viewport), no layout library needed. Escape exits from anywhere,
  // matching the convention every other overlay in this app already uses (cmdk, drawers).
  const fullscreenToggle = tbtn("⤢", "Toggle fullscreen", () => {
    root.classList.toggle("fullscreen");
    fullscreenToggle.classList.toggle("active", root.classList.contains("fullscreen"));
    ta.focus();
  });
  // `hideFullscreen`: a host that is already full-size (the file workspace) has nothing to
  // expand into, so the toggle and its Escape handler are not attached at all.
  if (!opts.hideFullscreen) {
    toolbar.append(fullscreenToggle);
    // Scoped to `root` (not document) so it only ever fires while focus is somewhere
    // inside this editor instance, and needs no manual teardown — once a re-render
    // detaches `root` from the DOM, it stops receiving bubbled events on its own.
    root.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && root.classList.contains("fullscreen")) {
        root.classList.remove("fullscreen");
        fullscreenToggle.classList.remove("active");
        // Leaves fullscreen and goes no further: a modal or slide-over around the editor stays open.
        e.preventDefault();
        e.stopPropagation();
      }
    });
  }

  const editorWrap = el("div", "editor-wrap");
  const gutter = el("div", "line-nums");
  const preview = el("div", "md-preview");
  preview.hidden = true;

  function syncGutter() {
    const n = ta.value === "" ? 1 : ta.value.split("\n").length;
    gutter.textContent = Array.from({length: n}, (_, i) => i + 1).join("\n");
    gutter.scrollTop = ta.scrollTop;
  }

  // The one deliberate, narrowly-scoped exception to this file's "textContent only,
  // never innerHTML" rule (see the header comment) — a sanitized markdown preview.
  // window.marked's output ALWAYS passes through window.DOMPurify.sanitize()
  // before touching the DOM; never used for candidate/registry raw text elsewhere.
  // breaks: true keeps the single-newline-is-a-line-break feel prompts were written
  // against; marked itself does no sanitizing, which is DOMPurify's job below.
  function updatePreview() {
    if (preview.hidden) return;
    const html = window.marked ? window.marked.parse(ta.value, {gfm: true, breaks: true}) : "";
    preview.innerHTML = window.DOMPurify ? window.DOMPurify.sanitize(html) : "";
  }

  previewToggle.onclick = () => {
    preview.hidden = !preview.hidden;
    previewToggle.classList.toggle("active", !preview.hidden);
    editorWrap.classList.toggle("with-preview", !preview.hidden);
    updatePreview();
  };

  function refreshStatus() {
    let cursor = "";
    if (document.activeElement === ta) {
      const before = ta.value.slice(0, ta.selectionStart);
      const ln = before.split("\n");
      cursor = ` · Ln ${ln.length}, Col ${ln[ln.length - 1].length + 1}`;
    }
    status.textContent = opts.statusText(ta.value) + cursor;
    status.classList.toggle("modified", !!(opts.isModified && opts.isModified()));
  }

  ta.oninput = () => {
    syncGutter();
    updatePreview();
    opts.onInput(ta.value);
    refreshStatus();
  };
  ta.addEventListener("scroll", () => { gutter.scrollTop = ta.scrollTop; });
  ta.addEventListener("click", refreshStatus);
  ta.addEventListener("keyup", refreshStatus);
  ta.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    e.preventDefault();
    const start = ta.selectionStart, end = ta.selectionEnd;
    ta.value = ta.value.slice(0, start) + "  " + ta.value.slice(end);
    ta.selectionStart = ta.selectionEnd = start + 2;
    ta.dispatchEvent(new Event("input"));
  });

  editorWrap.append(gutter, ta, preview);
  syncGutter();
  const status = el("div", "detail-status muted");
  root.append(toolbar, editorWrap, status);
  refreshStatus();

  return { root, textarea: ta, refreshStatus };
}

export { buildContextualEditor };
