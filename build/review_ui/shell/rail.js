import { $ } from "../core/dom.js";
import { renderCompose } from "./compose.js";
import { setHeaderView } from "./header.js";
import { repositionOpsDrawer } from "./ops.js";
import { updateGraphDock } from "../views/projects/drafts.js";
import { closeHiddenDrawer } from "../views/projects/work-items.js";
import { resetNewPromptDraft } from "../views/prompts/library.js";

// ── wiring ───────────────────────────────────────────────────────────────────
function showTab(which) {
  $("view-inbox").hidden  = which !== "inbox";
  $("view-graph").hidden  = which !== "graph";
  $("view-skills").hidden = which !== "skills";
  $("view-prompts").hidden = which !== "prompts";

  setHeaderView(which);
  if (which !== "prompts") resetNewPromptDraft();
  if (which !== "graph") closeHiddenDrawer();

  // sidebar active state
  const activeNav = { inbox: "nav-inbox", graph: "nav-graph",
    skills: "nav-skills", prompts: "nav-prompts" }[which] || "";
  for (const id of ["nav-graph", "nav-skills", "nav-prompts", "nav-inbox"]) {
    const n = $(id); if (!n) continue;
    const isActive = id === activeNav;
    n.classList.toggle("active", isActive);
    if (isActive) n.setAttribute("aria-current", "page"); else n.removeAttribute("aria-current");
  }

  updateGraphDock();
  if (which === "prompts") { renderCompose(); $("search").focus(); }
  else { $("compose").hidden = true; repositionOpsDrawer(); }
}

export { showTab };
