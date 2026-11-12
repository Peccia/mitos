import { field } from "../../components/field.js";
import { button } from "../../components/button.js";
import { el } from "../../core/dom.js";
import { S } from "../../core/state.js";
import { renderSkills } from "./cards.js";

async function loadOrgTree(machine) {
  const res = await fetch(`/api/org/tree?machine=${encodeURIComponent(machine)}`);
  S.orgTreeCache[machine] = await res.json();
  renderSkills();
}

function renderDomainSummary(data) {
  // A domain playbook is prose about a market's function and output, not a structure to
  // draw. The old role tree visualized a C-suite that no longer exists; what is useful is
  // which skill carries the domain and what it claims to be for.
  const wrap = el("div", "org-tree");
  if (!data) return wrap;
  wrap.append(el("h4", "", data.skill || "domain playbook"));
  if (data.description) wrap.append(el("div", "muted", data.description));
  wrap.append(el("div", "muted", "Open the skill above to read or edit the playbook."));
  return wrap;
}


function renderContextTreePicker() {
  const machines = S.STATE.context_tree_machines || [];
  if (!machines.length) return el("div", "empty-state", "No machine profile deploys context-tree.");
  if (!S.orgMachine || !machines.includes(S.orgMachine)) S.orgMachine = machines[0];
  const wrap = el("div", "org-machine-picker");
  wrap.append(el("label", "", "Machine "));
  const selF = field({ kind: "select", options: machines, value: S.orgMachine, ariaLabel: "Machine" });
  const sel = selF.input;
  sel.onchange = () => { S.orgMachine = sel.value; loadOrgTree(S.orgMachine); };
  wrap.append(selF);
  return wrap;
}

function renderContextTree() {
  if (!S.orgMachine) S.orgMachine = (S.STATE.context_tree_machines || [])[0];
  if (!S.orgMachine) return el("div", "empty-state", "No machine available.");
  const data = S.orgTreeCache[S.orgMachine];
  if (!data) { loadOrgTree(S.orgMachine); return el("div", "empty-state", "Loading…"); }
  if (!data.ok) return el("div", "empty-state", `Error: ${data.error}`);
  if (!data.tree.length) return el("div", "empty-state", "No Context Tree planned for this machine.");
  const root = el("div", "org-tree");
  for (const node of data.tree) root.append(orgTreeNode(node));
  return root;
}

function renderContextTreeSection() {
  const wrap = el("div", "context-tree-section");
  const head = el("div", "skill-actions-bar");
  const backBtn = button({ label: "← Back to skills", variant: "ghost" });
  backBtn.onclick = () => { S.contextTreeOpen = false; renderSkills(); };
  head.append(backBtn);
  wrap.append(head);
  wrap.append(el("h3", "", "Context Tree"));
  wrap.append(renderContextTreePicker());
  wrap.append(renderContextTree());
  return wrap;
}

function orgTreeNode(node) {
  if (!node.children.length) {
    const row = el("div", "org-node org-leaf");
    row.append(el("span", "org-node-name", node.name));
    if (node.deployPath) row.append(el("span", "muted org-node-path", node.deployPath));
    return row;
  }
  const details = el("details", "org-node-group");
  details.open = true;
  details.append(el("summary", "", node.name));
  for (const child of node.children) details.append(orgTreeNode(child));
  return details;
}

export { renderContextTreeSection };
