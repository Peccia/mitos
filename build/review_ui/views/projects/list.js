import { button } from "../../components/button.js";
import { listColumn } from "../../components/list-column.js";
import { tabs } from "../../components/tabs.js";
import { $, el, makeRowFocusable } from "../../core/dom.js";
import { S } from "../../core/state.js";
import { buildDiscoveryPane, loadStaged, stagedVisible } from "./discovery.js";
import { buildRegistryPane } from "./documents.js";
import { draftTotal, updateGraphDock } from "./drafts.js";
import { buildProjectPanel, openNewProjectModal } from "./header.js";
import { buildRecoveryPane, loadDismissed } from "./recovery.js";
import { closeHiddenDrawer, renderHiddenDrawer } from "./work-items.js";

// The workspace and the project list keep their scroll position across a re-render of the same project (a tab
// click, an Apply, a refresh), so the page never jumps to the top; opening another project starts at the top.
let renderedSlug = null;
function renderGraph() {
  const view = $("view-graph");
  const sameProject = renderedSlug === S.graphSlug;
  const oldWs = $("graph-workspace"), oldList = document.querySelector("#graph-sidebar .graph-proj-list");
  const keep = { ws: sameProject && oldWs ? oldWs.scrollTop : 0, list: oldList ? oldList.scrollTop : 0 };
  view.replaceChildren();
  const graphs = (S.STATE && S.STATE.graphs) || [];
  if (!graphs.length) {
    const empty = el("div", "empty-state");
    empty.append(el("p", "", "No projects in the registry."));
    empty.append(button({ label: "+ New project", variant: "primary", onClick: () => openNewProjectModal() }));
    view.append(empty);
    updateGraphDock();
    return;
  }
  if (!graphs.some((g) => g.slug === S.graphSlug)) S.graphSlug = graphs[0].slug;
  const g = graphs.find((x) => x.slug === S.graphSlug);

  const split = el("div"); split.id = "graph-split";
  split.append(buildGraphSidebar(graphs), buildGraphWorkspace(g));
  view.append(split);
  renderedSlug = S.graphSlug;
  const restore = () => {
    const ws = $("graph-workspace"), list = document.querySelector("#graph-sidebar .graph-proj-list");
    if (ws) ws.scrollTop = keep.ws;
    if (list) list.scrollTop = keep.list;
  };
  restore();
  setTimeout(restore, 0);      // the document rows are drawn on a timeout; restore again once they are there
  updateGraphDock();
  if (S.hiddenDrawerOpen && g) renderHiddenDrawer(g);
}

// ── left: searchable project list column (scales to 100s–1000s of projects) ────
// A shared list column: the title with the project count, a filter with a clear control, a
// collapse control (its state is kept in this browser) and one row per project with its
// document count and draft count.
function buildGraphSidebar(graphs) {
  const newBtn = button({ label: "+ New", variant: "primary", title: "Create a new project (Stage 1)",
    onClick: () => openNewProjectModal() });
  const col = listColumn({
    key: "projects", title: "Projects", count: graphs.length, actions: [newBtn],
    filter: { value: S.graphProjFilter, placeholder: "Filter projects…",
      // Only the rows re-render on a keystroke — the input survives, so focus is never lost.
      onInput: (v) => { S.graphProjFilter = v; renderProjRows(); } },
    onToggle: () => renderGraph(),
  });
  col.id = "graph-sidebar";
  if (col.bodyEl) { col.bodyEl.classList.add("graph-proj-list"); renderProjRows(col.bodyEl); }
  return col;
}

function renderProjRows(list) {
  list = list || document.querySelector("#graph-sidebar .graph-proj-list");
  if (!list) return;
  const graphs = (S.STATE && S.STATE.graphs) || [];
  const q = S.graphProjFilter.trim().toLowerCase();
  const matches = q
    ? graphs.filter((g) => (g.name + " " + g.slug).toLowerCase().includes(q))
    : graphs;
  list.replaceChildren();
  if (!matches.length) { list.append(el("div", "muted graph-proj-empty", "No projects match.")); return; }
  for (const g of matches) {
    const row = el("div", "graph-proj-row" + (g.slug === S.graphSlug ? " active" : ""));
    const dot = el("span", "graph-proj-dot " + (g.has_graph ? "mapped" : "empty"));
    dot.title = g.has_graph ? "Has document mappings" : "No graph yet";
    const col = el("div", "graph-proj-col");
    col.append(el("div", "graph-proj-name", g.name));
    const sub = el("div", "graph-proj-sub muted");
    sub.append(el("span", "", `${g.documents.length} doc${g.documents.length === 1 ? "" : "s"}`));
    const dt = draftTotal(g.slug);
    if (dt) sub.append(el("span", "badge draft", `${dt} draft`));
    col.append(sub);
    row.append(dot, col);
    row.onclick = () => selectProject(g.slug);
    makeRowFocusable(row);
    list.append(row);
  }
}

function selectProject(slug) {
  if (slug === S.graphSlug) return;
  S.graphSlug = slug;
  S.stagedData = null; S.stagedSel = { project: new Set(), unassigned: new Set() };
  S.stagedFilter = ""; S.stagedPool = "project";
  S.registryFilter = ""; S.registrySel.clear();
  S.discoveryOpen = null;
  closeHiddenDrawer();
  S.dismissedData = null; S.recoverFilter = ""; S.leftTab = "discovery";
  S.openEditor = null;
  S.projectEditOpen = false; S.projectEditVals = null; S.projectConfigOpen = false;
  renderGraph();
  loadStaged(slug);
  loadDismissed(slug);
}

// ── right: workspace = Work items, then the registry's documents with the Discovery/Recovery drawer above them ──
// #graph-workspace is the scroll container (F4 of the console usability audit — the
// Projects view used to scroll as one 3,000–4,800px document; now the project list and
// this pane's own head stay put while its body scrolls). The head — project identity + the
// one-line usage hint — is sticky at the top of that scroll so the operator always knows
// which project they're editing, however far down the registry they've scrolled.
function buildGraphWorkspace(g) {
  const ws = el("section"); ws.id = "graph-workspace";
  const sticky = el("div", "graph-ws-sticky");
  buildProjectPanel(sticky, g);
  sticky.append(el("p", "graph-help muted",
    "Map, edit, and remove documents below — changes collect in the dock and submit as one "
    + "kind:graph candidate to Accept in the Inbox. These changes never write the registry directly."));
  ws.append(sticky);

  const open = S.discoveryOpen ?? (S.stagedData == null || stagedVisible(g).all.length > 0 || S.leftTab === "recovery");
  // One column, as the concept draws it: the Work items, then the registry's header, then the Discovery /
  // Recovery drawer (when open), then the documents table.
  const panes = el("div", "graph-panes");
  const registry = el("div", "graph-pane");
  panes.append(registry);
  buildRegistryPane(registry, g, open);
  if (open) {
    const discovery = el("div", "graph-pane graph-discovery");
    buildLeftPane(discovery, g);
    registry.insertBefore(discovery, registry.querySelector(".registry-rows"));
  }
  ws.append(panes);
  return ws;
}

// Left column is tabbed: Discovery (staged docs not yet mapped) and Recovery (docs
// dismissed from Discovery, or auto-dismissed when removed from the registry).
function buildLeftPane(container, g) {
  const strip = tabs({
    label: "Discovery and Recovery", active: S.leftTab,
    items: [{ id: "discovery", label: "Discovery" }, { id: "recovery", label: "Recovery" }],
    onSelect: (val) => {
      if (S.leftTab === val) return;
      S.leftTab = val;
      renderGraph();
      if (val === "recovery" && (!S.dismissedData || S.dismissedData.slug !== g.slug)) loadDismissed(g.slug);
    },
  });
  strip.classList.add("left-pane-tabs");
  // One panel: the Discovery / Recovery switch and the Hide Discovery control share its head.
  const hideBtn = button({ label: "Hide Discovery", variant: "ghost", title: "Hide the Discovery pane",
    onClick: () => { S.discoveryOpen = false; renderGraph(); } });
  const panelHead = el("div", "discovery-panel-head");
  panelHead.append(strip, hideBtn);
  container.append(panelHead);
  if (S.leftTab === "recovery") buildRecoveryPane(container, g);
  else buildDiscoveryPane(container, g);
}

export { renderGraph, selectProject };
