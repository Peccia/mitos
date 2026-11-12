import { $ } from "../../core/dom.js";
import { S } from "../../core/state.js";
import { renderContextTreeSection } from "./context-tree.js";
import { renderPermissionsView } from "./permissions.js";
import { renderWorkbench } from "./workbench.js";

// context-tree never deploys skills, so it is never offered as a skill target filter or checkbox
const isTargetVisible = (t) => t !== "context-tree";

// The Skills view: the workbench, or the Permissions view or the Context Tree, each replacing it and
// returning to it with the same entry selected (S.wbSel is kept).
function renderSkills() {
  const box = $("view-skills");
  const screen = S.permissionsOpen ? renderPermissionsView()
    : S.contextTreeOpen ? renderContextTreeSection()
    : null;
  box.classList.toggle("workbench", !screen);
  if (screen) { box.replaceChildren(screen); return; }
  renderWorkbench(box);
}

export { isTargetVisible, renderSkills };
