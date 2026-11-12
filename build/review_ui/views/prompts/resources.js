import { button } from "../../components/button.js";
import { tabs } from "../../components/tabs.js";
import { buildContextualEditor } from "../../components/editor.js";
import { toast } from "../../components/toast.js";
import { el } from "../../core/dom.js";
import { renderList } from "./library.js";

// ── skill supporting files — a shared inline editor ─────────────────────────────
// used by both the skill detail pane (Prompt Library) and the New Skill form.
// Mirrors loader._SKILL_RESOURCE_DIRS (the union of the harnesses' conventions).
const RESOURCE_PATH_RE = /^(examples|scripts|references|templates|resources)\/[^/].*[^/]$/;
const RESOURCE_SCRIPT_EXTENSIONS = new Set(["py", "js", "sh", "ps1"]);

function routeForFilename(filename) {
  const ext = (filename.split(".").pop() || "").toLowerCase();
  return (RESOURCE_SCRIPT_EXTENSIONS.has(ext) ? "scripts" : "examples") + "/" + filename;
}

function readFileAsText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error || new Error("read failed"));
    reader.readAsText(file);
  });
}

// U+FFFD (replacement character) is what a UTF-8 decode emits in place of any byte
// sequence it can't decode — a cheap proxy for "this wasn't text to begin with" without
// re-reading the file as raw bytes. Mirrors the server's hard UnicodeDecodeError
// (loader._load_skill_resources) — this is just an earlier, friendlier warning.
const REPLACEMENT_CHAR = String.fromCharCode(0xFFFD);
const NULL_CHAR = String.fromCharCode(0);
function looksBinary(text) {
  return text.includes(NULL_CHAR) || text.includes(REPLACEMENT_CHAR);
}

function buildResourceEditor(getResources, setResources) {
  const wrap = el("div", "resource-editor");
  const list = el("div", "resource-list");
  const fileEditor = el("div", "resource-file-editor hidden");

  function closeFileEditor() { fileEditor.replaceChildren(); fileEditor.classList.add("hidden"); }

  function openFileEditor(path, text) {
    fileEditor.replaceChildren();
    fileEditor.classList.remove("hidden");
    fileEditor.append(el("label", "resource-file-label", path));
    const ta = document.createElement("textarea");
    ta.className = "resource-textarea";
    ta.value = text;
    fileEditor.append(ta);
    const actions = el("div", "detail-actions");
    const saveBtn = button({ label: "Save file", variant: "primary" });
    saveBtn.onclick = () => {
      setResources({ ...getResources(), [path]: ta.value });
      closeFileEditor();
      renderRows();
    };
    const cancelBtn = button({ label: "Cancel", variant: "ghost" });
    cancelBtn.onclick = closeFileEditor;
    actions.append(saveBtn, cancelBtn);
    fileEditor.append(actions);
  }

  function renderRows() {
    list.replaceChildren();
    const res = getResources();
    const paths = Object.keys(res).sort();
    if (!paths.length) list.append(el("div", "muted", "No supporting files."));
    for (const path of paths) {
      const row = el("div", "resource-row");
      row.append(el("span", "resource-path", path));
      const editBtn = button({ label: "Edit", variant: "secondary" });
      editBtn.onclick = () => openFileEditor(path, res[path]);
      const delBtn = button({ label: "×", variant: "ghost" });
      delBtn.title = "Delete this file";
      delBtn.onclick = () => {
        const next = { ...getResources() };
        delete next[path];
        setResources(next);
        renderRows();
      };
      row.append(editBtn, delBtn);
      list.append(row);
    }
  }

  const addRow = el("div", "resource-add-row");
  const pathInput = el("input");
  pathInput.type = "text";
  pathInput.placeholder = "examples/sample.md or scripts/validate.sh";
  const addBtn = button({ label: "+ Add file", variant: "ghost" });
  addBtn.onclick = () => {
    const p = pathInput.value.trim();
    if (!RESOURCE_PATH_RE.test(p)) {
      toast("Path must be under examples/, scripts/, references/, templates/ or resources/ — e.g. examples/sample.md", 4000);
      return;
    }
    pathInput.value = "";
    openFileEditor(p, "");
  };
  addRow.append(pathInput, addBtn);

  const uploadInput = document.createElement("input");
  uploadInput.type = "file";
  uploadInput.multiple = true;
  uploadInput.hidden = true;
  uploadInput.onchange = async () => {
    const files = Array.from(uploadInput.files || []);
    uploadInput.value = "";   // allow re-selecting the same file(s) later
    let current = getResources();
    let changed = false;
    for (const file of files) {
      let text;
      try {
        text = await readFileAsText(file);
      } catch (e) {
        toast(`Could not read ${file.name} — skipped.`, 4000);
        continue;
      }
      if (looksBinary(text)) {
        toast(`${file.name} looks like a binary file — only UTF-8 text is supported here, skipped.`, 5000);
        continue;
      }
      const path = routeForFilename(file.name);
      if (current[path] !== undefined) toast(`Replaced existing ${path}`, 3000);
      current = { ...current, [path]: text };
      changed = true;
    }
    if (changed) {
      setResources(current);
      renderRows();
    }
  };
  const uploadBtn = button({ label: "Upload file(s)", variant: "ghost" });
  uploadBtn.title = "Pick one or more UTF-8 text files — routed to examples/ or scripts/ by extension";
  uploadBtn.onclick = () => uploadInput.click();
  addRow.append(uploadBtn, uploadInput);

  wrap.append(list, addRow, fileEditor);
  renderRows();
  return wrap;
}

// ── the full-size file workspace ─────────────────────────────────────────────
// ONE surface for editing a definition's files: a file list on the left, the Contextual
// Editor filling the rest. Hosts: a skill (SKILL.md + supporting files) and an agent (its
// one definition file). The host owns the data and everything around it (Reason, Save,
// Revert, Close); this owns only list + editor, and funnels every keystroke through
// `setText`, so switching files can never lose what was typed — the host's draft maps are
// the single source of truth, never the textarea.
//
// opts: { files() -> [path], selected, onSelect?(path), getText(path), setText(path, value),
//         isModified(path) -> bool, statusText(path, value) -> string, onChange?(),
//         canAddRemove?, fixed? (the path that can never be deleted), addFile?(path, text),
//         removeFile?(path) }
// returns: { root, current() -> path }
function buildFileWorkspace(opts) {
  const asTabs = opts.layout === "tabs";   // the Skills workbench draws the files as tabs, not a side list
  const root = el("div", "file-workspace" + (asTabs ? " file-tabs" : ""));
  const side = el("div", "fw-side");
  const list = el("div", "fw-list");
  const pane = el("div", "fw-pane");
  side.append(list);
  root.append(side, pane);
  if (asTabs) side.classList.add("fw-tabs");
  let selected = opts.selected;
  const dots = {};

  function refreshDot(path) {
    if (asTabs) { renderList(); return; }      // the tab badge is part of the strip
    if (dots[path]) dots[path].hidden = !opts.isModified(path);
  }

  function select(path) {
    selected = path;
    if (opts.onSelect) opts.onSelect(path);
    renderList();
    renderEditor();
  }

  function renderList() {
    list.replaceChildren();
    for (const k of Object.keys(dots)) delete dots[k];
    const all = opts.files();
    if (!all.includes(selected)) selected = all[0];
    if (asTabs) {
      list.append(tabs({
        label: "Files", active: selected,
        items: all.map((path) => ({ id: path, label: path, badge: opts.isModified(path) ? " ●" : "",
          closable: !!(opts.canAddRemove && path !== opts.fixed) })),
        onSelect: (path) => select(path),
        onClose: (path) => { opts.removeFile(path); if (opts.onChange) opts.onChange(); renderList(); renderEditor(); },
      }));
      return;
    }
    for (const path of all) {
      const row = el("div", "fw-row" + (path === selected ? " active" : ""));
      const pick = button({ label: "", variant: "secondary", className: "fw-file" });
      pick.type = "button";
      if (path === selected) pick.setAttribute("aria-current", "true");
      pick.append(el("span", "fw-name", path));
      const dot = el("span", "fw-dot", "●");
      dot.title = "Edited"; dot.setAttribute("aria-label", "Edited");
      dot.hidden = !opts.isModified(path);
      dots[path] = dot;
      pick.append(dot);
      pick.onclick = () => select(path);
      row.append(pick);
      if (opts.canAddRemove && path !== opts.fixed) {
        const del = button({ label: "×", variant: "ghost", className: "fw-del" });
        del.type = "button";
        del.title = `Delete ${path}`;
        del.setAttribute("aria-label", `Delete ${path}`);
        del.onclick = () => {
          opts.removeFile(path);
          if (opts.onChange) opts.onChange();
          renderList();
          renderEditor();
        };
        row.append(del);
      }
      list.append(row);
    }
  }

  function renderEditor() {
    pane.replaceChildren();
    const path = selected;
    const ed = buildContextualEditor({
      value: opts.getText(path),
      hideFullscreen: true,
      onInput(value) {
        opts.setText(path, value);
        refreshDot(path);
        if (opts.onChange) opts.onChange();
      },
      statusText(value) { return opts.statusText(path, value); },
      isModified() { return opts.isModified(path); },
    });
    pane.append(ed.root);
  }

  if (opts.canAddRemove) {
    const add = el("div", "fw-add");
    const pathInput = el("input");
    pathInput.type = "text";
    pathInput.placeholder = "examples/sample.md";
    pathInput.setAttribute("aria-label", "New file path");
    const addBtn = button({ label: "+ Add file", variant: "ghost" });
    addBtn.type = "button";
    addBtn.onclick = () => {
      const p = pathInput.value.trim();
      if (!RESOURCE_PATH_RE.test(p)) {
        toast("Path must be under examples/, scripts/, references/, templates/ or resources/ — e.g. examples/sample.md", 4000);
        return;
      }
      if (opts.files().includes(p)) { toast(`${p} already exists`, 3000); return; }
      pathInput.value = "";
      opts.addFile(p, "");
      if (opts.onChange) opts.onChange();
      select(p);
    };
    const uploadInput = document.createElement("input");
    uploadInput.type = "file";
    uploadInput.multiple = true;
    uploadInput.hidden = true;
    uploadInput.onchange = async () => {
      const picked = Array.from(uploadInput.files || []);
      uploadInput.value = "";   // allow re-selecting the same file(s) later
      let last = null;
      for (const file of picked) {
        let text;
        try { text = await readFileAsText(file); }
        catch (e) { toast(`Could not read ${file.name} — skipped.`, 4000); continue; }
        if (looksBinary(text)) {
          toast(`${file.name} looks like a binary file — only UTF-8 text is supported here, skipped.`, 5000);
          continue;
        }
        const path = routeForFilename(file.name);
        if (opts.files().includes(path)) toast(`Replaced existing ${path}`, 3000);
        opts.addFile(path, text);
        last = path;
      }
      if (last) { if (opts.onChange) opts.onChange(); select(last); }
    };
    const uploadBtn = button({ label: "Upload…", variant: "ghost" });
    uploadBtn.type = "button";
    uploadBtn.onclick = () => uploadInput.click();
    add.append(pathInput, addBtn, uploadBtn, uploadInput);
    side.append(add);
  }

  renderList();
  renderEditor();
  return { root, current: () => selected };
}

export { buildFileWorkspace, buildResourceEditor };
