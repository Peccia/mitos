import { field } from "../../components/field.js";
import { button } from "../../components/button.js";
import { withHelp } from "../../components/help-tip.js";
import { toast } from "../../components/toast.js";
import { refresh } from "../../core/api.js";
import { el } from "../../core/dom.js";
import { S } from "../../core/state.js";
import { openProjectEdit } from "../projects/header.js";
import { renderList } from "../prompts/library.js";
import { renderSkills } from "./cards.js";
import { openInWorkbench } from "./workbench.js";

async function loadPermissions() {
  try { S.permissionsData = await (await fetch("/api/permissions")).json(); }
  catch (e) { S.permissionsData = null; toast(`Could not load permissions: ${e}`, 5000); }
}

function openPermissions() {
  S.permissionsOpen = true;
  S.permissionsData = null;
  S.permFilter = "";
  renderSkills();                               // "Loading…" first, then the real thing
  loadPermissions().then(() => { if (S.permissionsOpen) renderSkills(); });
}

function permBlock(m, target) {
  const d = S.curationDrafts[m.name];
  return (d && target in d ? d[target] : (m.curation || {})[target]) || {};
}

// The curation half of planner.skill_gate, for the checkbox's drafted state.
function permDeploys(block, skill) {
  if (block.include && !block.include.includes(skill)) return false;
  return !(block.exclude || []).includes(skill);
}

function permNorm(b) {
  const out = {};
  if (b.include) out.include = [...b.include].sort();
  if (b.exclude && b.exclude.length) out.exclude = [...b.exclude].sort();
  return JSON.stringify(out);
}

function setPermDeploy(m, target, skill, on) {
  const cur = permBlock(m, target);
  const next = {};
  if (cur.include) next.include = cur.include.filter((n) => n !== skill);
  if (cur.exclude) next.exclude = cur.exclude.filter((n) => n !== skill);
  if (on && next.include) next.include.push(skill);
  if (!on && !next.include) next.exclude = [...(next.exclude || []), skill];
  if (next.exclude && !next.exclude.length) delete next.exclude;
  const d = (S.curationDrafts[m.name] = S.curationDrafts[m.name] || {});
  d[target] = next;
  // a block equal to what is loaded is no draft at all
  for (const t of Object.keys(d)) {
    if (permNorm(d[t]) === permNorm((m.curation || {})[t] || {})) delete d[t];
  }
  if (!Object.keys(d).length) delete S.curationDrafts[m.name];
}

function permGlyph(reaches) {
  const g = el("span", "perm-glyph " + (reaches ? "reach" : "noreach"), reaches ? "✓" : "✗");
  g.setAttribute("aria-hidden", "true");
  const sr = el("span", "sr-only", reaches ? "Reaches" : "Does not reach");
  const wrap = el("span", "perm-reach");
  wrap.append(g, sr);
  return wrap;
}

function renderPermissionsView() {
  const wrap = el("div", "permissions-view");
  const head = el("div", "skill-actions-bar");
  const back = button({ label: "← Back to skills", variant: "ghost" });
  back.onclick = () => { S.permissionsOpen = false; renderSkills(); };
  head.append(back);
  wrap.append(head);
  wrap.append(withHelp(el("h3", "", "Permissions"), "Permissions",
    "What reaches each machine, and why — the same gate a deploy uses. "
    + "Skills are curated per machine here; everything else links to its own editor."));
  if (!S.permissionsData) {
    wrap.append(el("div", "muted", "Loading permissions…"));
    return wrap;
  }
  const d = S.permissionsData;

  const SEGS = [
    ["machines", "Machines", d.machines], ["targets", "Targets", d.targets],
    ["agents", "Agents", d.agents], ["skills", "Skills", d.skills],
  ];
  const namesOf = (seg) => (SEGS.find(([k]) => k === seg)[2]).map((x) => x.name);
  // a selection is never blank on entry, and never points at something that no longer exists
  const ensureSel = () => {
    const names = namesOf(S.permSeg);
    if (!names.includes(S.permSel[S.permSeg])) S.permSel[S.permSeg] = names[0] || null;
  };
  ensureSel();

  const cols = el("div", "perm-cols");
  const left = el("div", "perm-left");
  const seg = el("div", "perm-seg");
  const filterInp = el("input");
  filterInp.type = "text";
  filterInp.placeholder = "Filter…";
  filterInp.setAttribute("aria-label", "Filter the list");
  filterInp.value = S.permFilter;
  const list = el("div", "perm-list");
  const panel = el("div", "perm-panel");

  const select = (name) => { S.permSel[S.permSeg] = name; renderList(); renderPanel(); };
  const go = (segment, name) => {           // a link from one panel to another segment
    S.permSeg = segment; S.permSel[segment] = name; S.permFilter = ""; renderSkills();
  };

  function renderSeg() {
    seg.replaceChildren();
    for (const [key, label, items] of SEGS) {
      const b = button({ label: `${label} ${items.length}`, variant: S.permSeg === key ? "primary" : "secondary",
        className: "pool-opt" + (S.permSeg === key ? " active" : "") });
      b.setAttribute("aria-pressed", String(S.permSeg === key));
      b.onclick = () => { S.permSeg = key; S.permFilter = ""; filterInp.value = ""; ensureSel(); renderSeg(); renderList(); renderPanel(); };
      seg.append(b);
    }
  }

  function renderList() {
    list.replaceChildren();
    const label = SEGS.find(([k]) => k === S.permSeg)[1].toLowerCase();
    const all = SEGS.find(([k]) => k === S.permSeg)[2];
    const q = S.permFilter.trim().toLowerCase();
    const shown = all.filter((x) => !q || x.name.toLowerCase().includes(q));
    if (!all.length) { list.append(el("div", "muted", `No ${label} in this registry`)); return; }
    if (!shown.length) { list.append(el("div", "muted", `No ${label} match '${S.permFilter.trim()}'`)); return; }
    for (const x of shown) {
      const b = button({ variant: "ghost", className: "perm-item" + (S.permSel[S.permSeg] === x.name ? " active" : "") });
      if (S.permSel[S.permSeg] === x.name) b.setAttribute("aria-current", "true");
      b.append(el("span", "perm-item-name", x.name));
      if (S.permSeg === "machines") {
        if (S.curationDrafts[x.name]) {
          const dot = el("span", "fw-dot", "●");
          dot.title = "Edited"; dot.setAttribute("aria-label", "Edited");
          b.append(dot);
        }
        if (!x.editable) b.append(el("span", "muted perm-tag", "read-only"));
      } else if (S.permSeg === "targets" && x.manual) {
        b.append(el("span", "muted perm-tag", "manual"));
      }
      b.onclick = () => select(x.name);
      list.append(b);
    }
  }

  filterInp.oninput = () => { S.permFilter = filterInp.value; renderList(); };

  function renderPanel() {
    panel.replaceChildren();
    const name = S.permSel[S.permSeg];
    if (!name) return;
    const build = { machines: permMachinePanel, targets: permTargetPanel,
                    agents: permAgentPanel, skills: permSkillPanel }[S.permSeg];
    panel.append(build(d, name, { go, refreshList: renderList }));
  }

  left.append(seg, filterInp, list);
  cols.append(left, panel);
  wrap.append(cols);
  renderSeg(); renderList(); renderPanel();
  return wrap;
}

function permSkillRows(d, machine, target) {
  return d.skill_reach.filter((r) => r.machine === machine && r.target === target);
}

function permMachinePanel(d, name, ctx) {
  const m = d.machines.find((x) => x.name === name);
  const box = el("div", "perm-machine");
  box.append(el("h4", "", m.name));
  box.append(el("div", "muted", `Targets: ${m.targets.join(", ") || "none"} · Connections: `
    + (m.document_stores.length ? m.document_stores.join(", ") : "none wired")));
  if (!m.editable) {
    box.append(el("div", "muted perm-note",
      "Read-only: this machine has no profile under registry/local/machines/, so there is "
      + "nothing here to edit."));
  }

  const lane = new Set(d.targets.map((t) => t.name));
  const manual = new Set(d.targets.filter((t) => t.manual).map((t) => t.name));
  const pendingTags = [];
  const refreshActions = () => {
    const dirty = !!S.curationDrafts[m.name];
    save.disabled = !dirty; revert.disabled = !dirty;
    for (const fn of pendingTags) fn();
    ctx.refreshList();
  };

  for (const target of m.targets.filter((t) => lane.has(t))) {
    const rows = permSkillRows(d, m.name, target);
    const det = el("details", "perm-group");
    const sum = el("summary", "");
    sum.append(el("strong", "", target),
      el("span", "muted", ` — ${rows.filter((r) => r.reaches).length} of ${rows.length} skills reach`
        + (manual.has(target) ? " · chosen at upload time" : "")));
    det.append(sum);
    // rows are built when the group first opens, not up front (NFR-2: a registry with many
    // skills × targets must not pay for groups nobody looked at)
    det.addEventListener("toggle", () => {
      if (!det.open || det.dataset.built) return;
      det.dataset.built = "1";
      for (const r of rows) {
        const row = el("div", "perm-row");
        const block = () => permBlock(m, target);
        if (r.curatable) {
          const cb = el("input");
          cb.type = "checkbox";
          cb.checked = permDeploys(block(), r.skill);
          cb.setAttribute("aria-label", `Deploy ${r.skill} to ${m.name} ${target}`);
          cb.onchange = () => { setPermDeploy(m, target, r.skill, cb.checked); refreshActions(); };
          row.append(cb);
        } else {
          row.append(el("span", "perm-nocb"));
        }
        const link = button({ label: r.skill, variant: "secondary", className: "link-btn" });
        link.type = "button";
        link.onclick = () => ctx.go("skills", r.skill);
        row.append(link, permGlyph(r.reaches), el("span", "muted perm-reason", r.reason));
        if (r.note) row.append(el("span", "muted perm-reason", `· ${r.note}`));
        const pending = el("span", "muted perm-reason", "");
        const syncPending = () => {
          const want = r.curatable ? permDeploys(block(), r.skill) : r.reaches;
          pending.textContent = want !== r.reaches ? (want ? "· will deploy after save" : "· will stop after save") : "";
        };
        pendingTags.push(syncPending);
        syncPending();
        row.append(pending);
        det.append(row);
      }
    });
    box.append(det);
  }

  // this machine's agents: reach and reason, each linking to the agent form
  const agents = d.agent_reach.filter((r) => r.machine === m.name);
  if (agents.length) {
    box.append(el("h5", "", "Agents"));
    for (const r of agents) {
      const row = el("div", "perm-row");
      row.append(el("span", "perm-nocb"));
      const link = button({ label: r.agent, variant: "secondary", className: "link-btn" });
      link.type = "button";
      link.onclick = () => ctx.go("agents", r.agent);
      row.append(link, permGlyph(r.reaches), el("span", "muted perm-reason", r.reason));
      box.append(row);
    }
  }

  const actions = el("div", "detail-actions");
  const reasonF = field({ placeholder: "Reason (optional — logged on accept)", ariaLabel: "Reason" });
  reasonF.classList.add("detail-reason");
  const reason = reasonF.input;
  const save = button({ label: "Save to inbox", variant: "primary" });
  save.title = "Propose this machine's curation as an inbox candidate";
  const revert = button({ label: "Revert", variant: "danger" });
  revert.title = "Discard pending curation changes for this machine";
  save.onclick = async () => {
    const block = {};
    for (const [t, b] of Object.entries(m.curation || {})) block[t] = b;
    for (const [t, b] of Object.entries(S.curationDrafts[m.name] || {})) block[t] = b;
    const res = await fetch("/api/machines/curation", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine: m.name, skills: block, reason: reason.value }),
    });
    const out = await res.json();
    if (out.ok) {
      toast(`Proposed → inbox/${out.id} — review in the Inbox tab, then Accept.`, 5000);
      delete S.curationDrafts[m.name];
      await refresh();
    } else {
      toast(`Error: ${out.error}`, 6000);
    }
  };
  revert.onclick = () => { delete S.curationDrafts[m.name]; renderSkills(); };
  const btns = el("div", "action-group");
  btns.append(save, revert);
  if (m.editable) {
    actions.append(reasonF, btns);
    box.append(actions);
    const dirty = !!S.curationDrafts[m.name];
    save.disabled = !dirty; revert.disabled = !dirty;
  }
  return box;
}

function permChips(d, rowsOf) {
  const chips = el("div", "perm-chips");
  for (const r of rowsOf) {
    const c = el("span", "perm-chip " + (r.reaches ? "reach" : "noreach"));
    c.title = r.reason;
    c.append(permGlyph(r.reaches), document.createTextNode(" " + r.machine));
    chips.append(c);
  }
  return chips;
}

function permTargetPanel(d, name, ctx) {
  const box = el("div", "perm-target");
  const t = d.targets.find((x) => x.name === name);
  box.append(el("h4", "", name));
  box.append(el("div", "muted",
    (t.manual ? "Manual: stages a menu you upload by hand — no curation. " : "")
    + (t.project_surface ? "Has a project-scoped skill surface." : "Global skills only.")));
  const machines = d.machines.filter((m) => m.targets.includes(name));
  box.append(el("h5", "", "Machines running it"));
  const mrow = el("div", "perm-chips");
  for (const m of machines) {
    const b = button({ label: m.name, variant: "secondary", className: "link-btn" });
    b.type = "button";
    b.onclick = () => ctx.go("machines", m.name);
    mrow.append(b);
  }
  if (!machines.length) mrow.append(el("span", "muted", "No machine runs this target."));
  box.append(mrow);
  box.append(el("h5", "", "Skills targeting it"));
  const skills = d.skills.filter((s) => s.targets.includes(name));
  if (!skills.length) box.append(el("div", "muted", "None."));
  for (const s of skills) {
    const row = el("div", "perm-row");
    const link = button({ label: s.name, variant: "secondary", className: "link-btn" });
    link.type = "button";
    link.onclick = () => ctx.go("skills", s.name);
    row.append(link, permChips(d, d.skill_reach.filter((r) => r.target === name && r.skill === s.name)));
    box.append(row);
  }
  const agents = d.agents.filter((a) => a.targets.includes(name));
  box.append(el("h5", "", "Agents targeting it"));
  if (!agents.length) box.append(el("div", "muted", "None."));
  for (const a of agents) {
    const link = button({ label: a.name, variant: "secondary", className: "link-btn" });
    link.type = "button";
    link.onclick = () => ctx.go("agents", a.name);
    box.append(link);
  }
  return box;
}

function permAgentPanel(d, name, ctx) {
  const a = d.agents.find((x) => x.name === name);
  const box = el("div", "perm-agent");
  box.append(el("h4", "", name));
  box.append(el("div", "muted", `Targets: ${a.targets.join(", ") || "none"}`));
  const edit = button({ label: "Edit agent", variant: "secondary" });
  edit.onclick = () => openInWorkbench("agent", name);
  box.append(edit);
  box.append(el("h5", "", "Machines it reaches"));
  const reach = d.agent_reach.filter((r) => r.agent === name);
  if (!reach.length) box.append(el("div", "muted", "No machines."));
  for (const r of reach) {
    const row = el("div", "perm-row");
    const link = button({ label: r.machine, variant: "secondary", className: "link-btn" });
    link.type = "button";
    link.onclick = () => ctx.go("machines", r.machine);
    row.append(link, permGlyph(r.reaches), el("span", "muted perm-reason", r.reason));
    box.append(row);
  }
  box.append(el("h5", "", "Skills it uses"));
  if (!a.skills.length) box.append(el("div", "muted", "None."));
  for (const sk of a.skills) {
    const row = el("div", "perm-row");
    if (!d.skills.some((s) => s.name === sk)) { row.append(el("span", "", sk)); box.append(row); continue; }   // no panel to open
    const link = button({ label: sk, variant: "secondary", className: "link-btn" });
    link.type = "button";
    link.onclick = () => ctx.go("skills", sk);
    const rows = d.skill_reach.filter((r) => r.skill === sk && a.targets.includes(r.target));
    row.append(link, permChips(d, rows));
    box.append(row);
  }
  return box;
}

function permSkillPanel(d, name, ctx) {
  const sk = d.skills.find((x) => x.name === name);
  const box = el("div", "perm-skill");
  box.append(el("h4", "", name));

  const openWb = button({ label: "Open in workbench", variant: "secondary" });
  openWb.title = "Edit this skill's body, properties and files in the Skills workbench";
  openWb.onclick = () => openInWorkbench("skill", name);
  box.append(openWb);

  box.append(el("h5", "", "Targets"));
  box.append(el("div", "muted", sk.targets.join(", ") || "none"));
  const editT = button({ label: "Edit targets", variant: "secondary" });
  editT.onclick = () => openInWorkbench("skill", name);
  box.append(editT);

  box.append(withHelp(el("h5", "", "Scope"), "Scope", sk.scope === "project"
    ? "Project limits this skill to the projects below in tools that support project skills."
    : "Global makes this skill available across projects. The project list has no effect."));
  box.append(el("div", "muted", sk.scope === "project" ? "Project" : "Global"));
  const chips = el("div", "perm-chips");
  for (const slug of sk.bound_projects) {
    const b = button({ label: slug, variant: "secondary", className: "link-btn" });
    b.type = "button";
    b.title = "Edit this project's properties";
    b.onclick = () => { S.permissionsOpen = false; openProjectEdit(slug); };
    chips.append(b);
  }
  if (!sk.bound_projects.length) chips.append(el("span", "muted", "No project selected."));
  box.append(chips);
  const editS = button({ label: "Edit scope", variant: "secondary" });
  editS.onclick = () => openInWorkbench("skill", name);
  box.append(editS);

  const needs = el("h5", "", "Required connection");
  box.append(sk.requires_server
    ? withHelp(needs, "Required connection", "Mitos skips this skill on computers without this connection.") : needs);
  if (!sk.requires_server) {
    box.append(el("div", "muted", "None. This skill needs no connection."));
  } else {
    for (const m of d.machines) {
      const wired = m.document_stores.includes(sk.requires_server);
      const row = el("div", "perm-row");
      row.append(el("span", "perm-nocb"), permGlyph(wired),
        el("span", "", m.name),
        el("span", "muted perm-reason", wired ? `${sk.requires_server} is in the machine profile` : `${sk.requires_server} is missing from the machine profile`));
      box.append(row);
    }
  }

  box.append(el("h5", "", "Reach"));
  const rows = d.skill_reach.filter((r) => r.skill === name);
  if (!rows.length) box.append(el("div", "muted", "No machine has a target this skill is for."));
  for (const r of rows) {
    const row = el("div", "perm-row");
    row.append(el("span", "perm-nocb"), permGlyph(r.reaches), el("span", "", `${r.machine} · ${r.target}`),
      el("span", "muted perm-reason", r.reason));
    if (r.note) row.append(el("span", "muted perm-reason", `· ${r.note}`));
    box.append(row);
  }

  box.append(el("h5", "", "Agents that use it"));
  const users = d.agents.filter((a) => a.skills.includes(name));
  if (!users.length) box.append(el("div", "muted", "None."));
  for (const a of users) {
    const b = button({ label: a.name, variant: "secondary", className: "link-btn" });
    b.type = "button";
    b.onclick = () => ctx.go("agents", a.name);
    box.append(b);
  }
  return box;
}

export { loadPermissions, openPermissions, permBlock, permDeploys, renderPermissionsView, setPermDeploy };
