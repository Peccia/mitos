// Operator console client. One rule above all: candidate and registry text is
// untrusted — it only ever reaches the page through textContent, never innerHTML.
// Operator console client: boot, routing and event wiring. Plain ES modules, no build step
// (invariant 10). Layout: core/ (state, dom, api), components/ (shared pieces), shell/ (rail,
// ops, palette, compose), views/ (one folder or file per view). Every former top-level `let`
// of the single-script console is a property of `S` in core/state.js.

import { helpTip } from "./components/help-tip.js";
import { modalOpen } from "./components/modal.js";
import { slideOverOpen } from "./components/slide-over.js";
import { toast } from "./components/toast.js";
import { refresh, reloadFromDisk } from "./core/api.js";
import { $, copyText } from "./core/dom.js";
import { S, LS, store } from "./core/state.js";
import { composeOutput, renderCompose } from "./shell/compose.js";
import { closeDeployConfirm, confirmDeploy, openCommitDialog, openDeployConfirm, repositionOpsDrawer, runCompile, runPull } from "./shell/ops.js";
import { closePalette, movePaletteSelection, openPalette, renderPaletteResults, selectPaletteResult } from "./shell/palette.js";
import { bootTheme, wireHeader } from "./shell/header.js";
import { showTab } from "./shell/rail.js";
import { loadStaged } from "./views/projects/discovery.js";
import { discardGraphDraft, proposeGraphDraft } from "./views/projects/drafts.js";
import { renderGraph } from "./views/projects/list.js";
import { loadDismissed } from "./views/projects/recovery.js";
import { closePromptInputs, copyPrompt } from "./views/prompts/detail.js";
import { moveSelection, renderChips, renderList } from "./views/prompts/library.js";
import { renderSkills } from "./views/skills/cards.js";



// First paint uses the last saved look (a localStorage mirror); /api/state then reconciles it.
bootTheme();
wireHeader();

$("cmdk-input").oninput = (e) => renderPaletteResults(e.target.value);
$("cmdk-input").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); movePaletteSelection(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); movePaletteSelection(-1); }
  else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
    // Ctrl/Cmd+Enter copies the highlighted result's body without opening it —
    // the palette stays open so the user can keep browsing.
    e.preventDefault();
    const p = S.paletteResults[S.paletteIdx];
    if (p) { copyPrompt(p); }
  }
  else if (e.key === "Enter") { e.preventDefault(); selectPaletteResult(S.paletteIdx); }
  else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
});
$("cmdk").onclick = (e) => { if (e.target.id === "cmdk") closePalette(); };

document.addEventListener("keydown", (e) => {
  // Global: Ctrl/Cmd+K opens the command palette from anywhere
  if ((e.metaKey || e.ctrlKey) && e.key === "k") {
    e.preventDefault();
    openPalette();
    return;
  }
  // Checked before deploy-confirm: the input modal sits above it in the z-ramp, so if
  // both were somehow open, Escape must dismiss the topmost one first.
  if (e.key === "Escape" && !$("prompt-input-modal").hidden) {
    e.preventDefault();
    closePromptInputs();
    return;
  }
  if (e.key === "Escape" && !$("deploy-confirm").hidden) {
    e.preventDefault();
    closeDeployConfirm();
    return;
  }
  // Prompt-library shortcuts only apply when that view is active — and stand down while a dialog, a slide-over
  // or the palette is open, and when the focus is in a select, button, input or textarea (the list's own search
  // box keeps its arrows), so a dropdown or a dialog keeps its keys.
  if ($("view-prompts").hidden) return;
  if (modalOpen() || slideOverOpen() || !$("cmdk").hidden || !$("prompt-input-modal").hidden) return;
  const t = e.target;
  const tag = t && t.tagName;
  if (tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON" || (tag === "INPUT" && t.id !== "search")) return;
  if (e.key === "ArrowDown") { e.preventDefault(); moveSelection(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveSelection(-1); }
  else if (e.key === "Enter" && S.selectedKey) {
    const p = S.PMAP.get(S.selectedKey);
    if (p) { e.preventDefault(); copyPrompt(p); }
  } else if (e.key === "/" && !(t && t.id === "search")) {
    e.preventDefault(); $("search").focus();
  }
});

$("compose-help").append(helpTip({ label: "the composed text",
  text: 'Edit below freely — "Copy composed" copies exactly what you see.' }));

// sidebar navigation
$("nav-inbox").onclick = () => showTab("inbox");
$("nav-graph").onclick = () => {
  showTab("graph");
  if (S.graphSlug && !S.stagedData) loadStaged(S.graphSlug);
  if (S.graphSlug && !S.dismissedData) loadDismissed(S.graphSlug);
};
$("nav-skills").onclick = () => showTab("skills");
$("nav-prompts").onclick = () => { S.filterChip = "all"; showTab("prompts"); renderChips(); renderList(); };

// global controls
$("graph-dock-propose").onclick = () => proposeGraphDraft();
// Enter in the dock's reason field proposes (inbox-only, never a registry write) — safe
// to bind, unlike the inbox card's Reason field which must NOT trigger Accept.
$("graph-dock-reason").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); $("graph-dock-propose").click(); }
});
$("graph-dock-propose-accept").onclick = () => proposeGraphDraft(S.graphSlug, null, true);
$("graph-dock-discard").onclick = () => discardGraphDraft();
$("refresh").onclick = () => reloadFromDisk();
$("nav-compile").onclick = () => runCompile();
$("nav-deploy").onclick = () => openDeployConfirm();
$("nav-pull").onclick = () => runPull();
$("nav-commit").onclick = () => openCommitDialog();
$("ops-machine").onchange = () => {
  S.opsMachine = $("ops-machine").value || null;
  store.set(LS.opsMachine, S.opsMachine);
};
$("ops-drawer-toggle").onclick = () => {
  const body = $("ops-drawer-body");
  body.hidden = !body.hidden;
  $("ops-drawer-toggle").textContent = body.hidden ? "▸" : "▾";
};
$("ops-drawer-dismiss").onclick = () => { $("ops-drawer").hidden = true; };
window.addEventListener("resize", repositionOpsDrawer);
$("deploy-confirm-cancel").onclick = () => closeDeployConfirm();
$("deploy-confirm-go").onclick = () => confirmDeploy();
$("deploy-confirm").onclick = (e) => { if (e.target.id === "deploy-confirm") closeDeployConfirm(); };
$("search").oninput = () => renderList();
$("compose-copy").onclick = () => copyText(composeOutput(), "composed prompt");
$("compose-clear").onclick = () => {
  S.compose = { items: [], text: null };
  store.set(LS.compose, S.compose);
  renderCompose();
  renderList();
};
$("compose-toggle").onclick = () => {
  const body = $("compose-body");
  body.hidden = !body.hidden;
  $("compose-toggle").textContent = body.hidden ? "▸" : "▾";
  repositionOpsDrawer();
};
$("compose-rebuild").onclick = () => {
  S.compose.text = null;
  store.set(LS.compose, S.compose);
  renderCompose();
};

showTab("inbox");  // set initial active nav + title before data loads
refresh().catch((e) => toast(`Failed to load state: ${e}`, 6000));
