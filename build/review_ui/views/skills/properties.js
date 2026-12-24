// The Skills workbench properties column: what a skill or an agent is (targets, scope, required
// connection, machine reach, bound projects, supporting files, the agents that use it) with each
// editable value kept as a draft until Save to inbox. Drafts reuse the console's existing maps: a skill's
// field edits live in `S.metaDrafts["skill:<name>"]`, an agent's in `S.agentEditDraft[<name>]`, a
// machine's tick in `S.curationDrafts[<machine>]`.
import { button } from "../../components/button.js";
import { chip } from "../../components/chip.js";
import { field } from "../../components/field.js";
import { withHelp } from "../../components/help-tip.js";
import { el } from "../../core/dom.js";
import { S, skillsToLookUp } from "../../core/state.js";
import { openProjectEdit } from "../projects/header.js";
import { permBlock, permDeploys, setPermDeploy } from "./permissions.js";
import { isTargetVisible } from "./cards.js";
import { dismissFollowup, followupLabel, followupsFor, missingFor, proposeFollowup, saveDrafts } from "./drafts.js";

const SKILL_TEXT_FIELDS = [
  ["description", "Description", "One-line summary"],
  ["version", "Version", "1.0.0"],
  ["author", "Author", ""],
  ["license", "License", ""],
  ["category", "Category", "e.g. productivity"],
];

const TARGETS_HINT = "Choose the AI tools that can use this skill.";
const SCOPE_HINT = "Global (default) shares the skill across projects. Project limits it to the projects you choose in tools like Codex, Claude Code and Antigravity.";
const CONNECTION_HINT = "Leave this as None unless the skill needs a service. Mitos skips the skill where that connection is missing.";

function section(title, ...children) {
  const s = el("section", "wb-section");
  s.append(el("h4", "wb-section-title", title), ...children);
  return s;
}

// a section whose title carries a help mark
function helpSection(title, help, ...children) {
  const s = el("section", "wb-section");
  s.append(withHelp(el("h4", "wb-section-title", title), title, help), ...children);
  return s;
}

// A skill's edited frontmatter value: the draft if one exists, else the registry's.
export function skillValue(s, key) {
  const d = S.metaDrafts[`skill:${s.name}`] || {};
  if (key in d) return d[key];
  const fm = s.frontmatter || {};
  return key === "scope" ? (fm.scope || "global") : fm[key];
}

export function setSkillValue(s, key, value, onChange) {
  const dkey = `skill:${s.name}`;
  const orig = (s.frontmatter || {})[key];
  const same = JSON.stringify(value === undefined ? "" : value) === JSON.stringify(orig === undefined ? (key === "scope" ? "global" : "") : orig)
    || (key === "scope" && value === (orig || "global"));
  const d = (S.metaDrafts[dkey] = S.metaDrafts[dkey] || {});
  if (same) delete d[key]; else d[key] = value;
  if (!Object.keys(d).length) delete S.metaDrafts[dkey];
  if (onChange) onChange();
}

// The machines this skill can reach, each with its tick state: ticked = the machine's curation lets the
// skill deploy on every target it shares with the skill. `curatable` is false (with the reason) for a
// machine with no overlay profile and for a row that no curation applies to.
export function machineReach(skillName) {
  const d = S.permissionsData;
  if (!d) return null;
  const out = [];
  for (const m of d.machines) {
    const rows = d.skill_reach.filter((r) => r.skill === skillName && r.machine === m.name);
    if (!rows.length) continue;
    const curatable = m.editable && rows.some((r) => r.curatable);
    const ticked = rows.filter((r) => r.curatable).length
      ? rows.filter((r) => r.curatable).every((r) => permDeploys(permBlock(m, r.target), skillName))
      : rows.some((r) => r.reaches);
    const reason = !m.editable
      ? "no overlay profile for this machine — nothing here to edit"
      : (rows.find((r) => !r.curatable) && !curatable ? rows[0].reason : rows[0].reason);
    out.push({ machine: m, rows, curatable, ticked, reason, note: rows.map((r) => r.note).filter(Boolean)[0] || "" });
  }
  return out;
}

export function machineTickChanged(skillName, machineName) {
  const d = S.permissionsData;
  if (!d) return false;
  const m = d.machines.find((x) => x.name === machineName);
  const draft = S.curationDrafts[machineName];
  if (!m || !draft) return false;
  return d.skill_reach.some((r) => r.skill === skillName && r.machine === machineName && r.target in draft
    && permDeploys(permBlock(m, r.target), skillName) !== permDeploys((m.curation || {})[r.target] || {}, skillName));
}

function targetBoxes(current, onChange) {
  const wrap = el("div", "target-checks");
  const boxes = {};
  for (const t of (S.STATE.known_targets || []).filter(isTargetVisible)) {
    const label = el("label", "target-check");
    const cb = el("input"); cb.type = "checkbox"; cb.checked = (current || []).includes(t);
    cb.onchange = () => onChange(Object.keys(boxes).filter((k) => boxes[k].checked));
    label.append(cb, document.createTextNode(" " + t));
    wrap.append(label);
    boxes[t] = cb;
  }
  return wrap;
}

// ── a skill ───────────────────────────────────────────────────────────────────────
export function skillProperties(s, hooks) {
  const root = el("div", "wb-props-body");
  const changed = () => hooks.onChange();
  const key = `skill:${s.name}`;

  const nameF = field({ label: "Name", value: s.name, ariaLabel: "Name" });
  nameF.input.readOnly = true; nameF.input.classList.add("ro");
  nameF.input.title = "A skill's name is its folder name and cannot change here";
  root.append(nameF);
  const fu = followupsSection("skill", s.name, hooks);
  if (fu) root.prepend(fu);
  const fm = s.frontmatter || {};
  if (!fm.version && !fm.author && !fm.license) root.append(el("div", "muted skill-drawer-meta", "no version/author/license set"));

  for (const [k, label, ph] of SKILL_TEXT_FIELDS) {
    root.append(field({ label, value: String(skillValue(s, k) ?? ""), placeholder: ph, ariaLabel: label,
      onInput: (v) => setSkillValue(s, k, v, changed) }));
  }
  root.append(field({ label: "Platforms", value: (skillValue(s, "platforms") || []).join(", "), placeholder: "comma separated", ariaLabel: "Platforms",
    onInput: (v) => setSkillValue(s, "platforms", v.split(",").map((x) => x.trim()).filter(Boolean), changed) }));

  const targetsWrap = el("div", "graph-field");
  targetsWrap.append(withHelp(el("label", "", "Targets"), "Targets", TARGETS_HINT));
  targetsWrap.append(targetBoxes(skillValue(s, "targets") || s.targets, (list) => setSkillValue(s, "targets", list, changed)));
  root.append(targetsWrap);

  // Scope: Project is always offered — a global skill can be set to project before a project binds it
  // (the bound-projects text below is a hint, not a block).
  const hasProjects = !!(s.bound_projects && s.bound_projects.length);
  const scopeF = field({ kind: "select", label: "Scope", value: skillValue(s, "scope") || "global", ariaLabel: "Scope",
    hint: SCOPE_HINT,
    options: [{ value: "global", label: "Global" }, { value: "project", label: "Project" }],
    onChange: (v) => { setSkillValue(s, "scope", v, changed); hooks.refresh(); } });
  root.append(scopeF);

  // Required connection: None, or one of the registry's own connections (state.known_stores).
  const stores = S.STATE.known_stores || [];
  const reqF = field({ kind: "select", label: "Required connection", value: skillValue(s, "requires_server") || "", ariaLabel: "Required connection",
    hint: CONNECTION_HINT,
    options: [{ value: "", label: "None" }, ...stores.map((x) => ({ value: x, label: x }))],
    onChange: (v) => setSkillValue(s, "requires_server", v, changed) });
  root.append(reqF);

  // Machine reach: one tick per machine, with the reason; a draft until Save to inbox.
  const reach = machineReach(s.name);
  const reachBox = el("div", "wb-reach");
  if (reach === null) {
    reachBox.append(el("div", "muted", "Loading permissions…"));
  } else if (!reach.length) {
    reachBox.append(el("div", "muted", "No machine has a target this skill is for."));
  } else {
    for (const r of reach) {
      const row = el("label", "perm-row wb-reach-row");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = r.ticked;
      cb.disabled = !r.curatable;
      cb.setAttribute("aria-label", `Deploy ${s.name} to ${r.machine.name}`);
      cb.onchange = () => {
        for (const row2 of r.rows) if (row2.curatable) setPermDeploy(r.machine, row2.target, s.name, cb.checked);
        changed();
        hooks.refresh();
      };
      row.append(cb, el("span", "", r.machine.name), el("span", "muted perm-reason", r.reason));
      if (r.note) row.append(el("span", "muted perm-reason", `· ${r.note}`));
      if (machineTickChanged(s.name, r.machine.name)) row.append(el("span", "muted perm-reason", cb.checked ? "· will deploy after save" : "· will stop after save"));
      reachBox.append(row);
    }
  }
  root.append(helpSection("Machines it reaches",
    "Choose which computers can receive this skill. Each still needs a selected tool and any required connection.", reachBox));

  // Bound projects (edit their manifest to change)
  const bound = el("div", "doc-tags");
  const scopeNow = skillValue(s, "scope") || "global";
  if (hasProjects) {
    for (const slug of s.bound_projects) bound.append(chip({ label: slug, variant: "action", title: "Edit this project's properties", onClick: () => openProjectEdit(slug) }));
  } else if (scopeNow === "project") {
    bound.append(el("div", "muted", "No project selected. Mitos will skip this skill in project folders."));
  }
  root.append(helpSection("Bound projects", scopeNow === "project"
    ? "After accepting the skill changes, choose Projects → Edit properties → Bound skills to add or remove this skill."
    : "Global skills apply across projects. Choose Project under Scope to limit this skill.", bound));

  // Supporting files
  const files = Object.keys(s.resources || {}).sort();
  const filesBox = el("div", "wb-files");
  filesBox.append(el("div", "muted", files.length ? `${files.length} supporting file${files.length === 1 ? "" : "s"}` : "No supporting files."));
  for (const f of files) filesBox.append(el("code", "wb-file-name", f));
  root.append(section("Supporting files", filesBox));

  // The agents that use it
  const agents = ((S.agentsData && S.agentsData.agents) || []).filter((a) => (a.skills || []).includes(s.name));
  const users = el("div", "wb-agents");
  if (!agents.length) users.append(el("div", "muted", "None."));
  for (const a of agents) users.append(chip({ label: a.name, variant: "action", title: `Open ${a.name}`, onClick: () => hooks.open("agent", a.name) }));
  root.append(section("Agents that use it", users));
  return root;
}

// ── an agent ──────────────────────────────────────────────────────────────────────
export function agentDraft(agent) {
  if (!S.agentEditDraft[agent.name]) {
    S.agentEditDraft[agent.name] = {
      description: agent.description || "", targets: [...(agent.targets || [])], goal: agent.goal || "",
      skills: [...(agent.skills || [])], body: agent.body || "",
    };
  }
  return S.agentEditDraft[agent.name];
}

// `list` with `name` added or removed. The saved order is kept, so a tick taken back is no change.
function withName(list, name, on, saved) {
  const next = (list || []).filter((k) => k !== name);
  if (on) next.push(name);
  const rank = (k) => { const i = (saved || []).indexOf(k); return i < 0 ? Infinity : i; };
  return next.sort((a, b) => (rank(a) === rank(b) ? 0 : rank(a) - rank(b)));
}

export function agentProperties(agent, hooks) {
  const root = el("div", "wb-props-body");
  const draft = agentDraft(agent);
  const changed = () => hooks.onChange();
  const nameF = field({ label: "Name", value: agent.name, ariaLabel: "Name" });
  nameF.input.readOnly = true; nameF.input.classList.add("ro");
  nameF.input.title = "An agent's name is its file name and cannot change here";
  const fuAgent = followupsSection("agent", agent.name, hooks);
  if (fuAgent) root.append(fuAgent);
  root.append(nameF,
    field({ label: "Description", value: draft.description, placeholder: "One-line summary", ariaLabel: "Description", onInput: (v) => { draft.description = v; changed(); } }),
    field({ label: "Goal", value: draft.goal, placeholder: "Intended outcome", ariaLabel: "Goal", onInput: (v) => { draft.goal = v; changed(); } }));

  const targetsWrap = el("div", "graph-field");
  targetsWrap.append(el("label", "", "Targets"));
  const skillsRow = el("div", "target-checks");
  const warning = el("div", "missing-skill-warning muted small");
  const paint = () => {
    skillsRow.replaceChildren(); warning.replaceChildren();
    const chosen = draft.targets || [];
    const all = (S.STATE && S.STATE.prompts && S.STATE.prompts.skills) || [];
    const lookUp = skillsToLookUp();
    const compatible = chosen.length === 0 ? all : all.filter((s) => chosen.every((t) => (s.targets || []).includes(t)));
    for (const s of compatible) {
      const label = el("label", "target-check");
      const cb = el("input"); cb.type = "checkbox"; cb.value = s.name; cb.checked = (draft.skills || []).includes(s.name);
      // one tick changes that one name: a chosen skill with no row here stays chosen
      cb.onchange = () => { draft.skills = withName(draft.skills, s.name, cb.checked, agent.skills); changed(); };
      label.append(cb, document.createTextNode(" " + s.name));
      skillsRow.append(label);
    }
    const incompatible = [];
    for (const sk of draft.skills || []) {
      const obj = lookUp.find((s) => s.name === sk);
      const missing = chosen.filter((t) => !((obj && obj.targets) || []).includes(t));
      if (missing.length) incompatible.push(`${sk} (missing for: ${missing.join(", ")})`);
    }
    if (incompatible.length) warning.textContent = `Warning: selected skill(s) do not deploy to all chosen targets: ${incompatible.join("; ")}`;
  };
  targetsWrap.append(targetBoxes(draft.targets, (list) => { draft.targets = list; paint(); changed(); }));
  root.append(targetsWrap);
  const skillsWrap = el("div", "graph-field");
  skillsWrap.append(el("label", "", "Skills"), skillsRow, warning);
  root.append(skillsWrap);
  paint();

  const machines = el("div", "doc-tags");
  const ms = agent.machines || [];
  if (!ms.length) machines.append(el("span", "muted", "No machine runs it."));
  for (const m of ms) machines.append(chip({ label: m, variant: "status" }));
  root.append(section("Machines running it", machines));

  const used = el("div", "wb-agents");
  const listed = new Set(((S.STATE && S.STATE.prompts && S.STATE.prompts.skills) || []).map((s) => s.name));
  for (const sk of draft.skills || []) {
    used.append(listed.has(sk) ? chip({ label: sk, variant: "action", title: `View skill ${sk}`, onClick: () => hooks.open("skill", sk) })
      : chip({ label: sk, variant: "status" }));      // nothing to open: it is not in the list
  }
  if (!(draft.skills || []).length) used.append(el("div", "muted", "None."));
  root.append(section("Skills it uses", used));
  return root;
}

// ── follow-ups waiting on an accepted entry: each filed with one click, or dismissed ─────────────
export function followupsSection(kind, name, hooks) {
  const items = followupsFor(kind, name);
  if (!items.length) return null;
  const box = el("div", "wb-followups");
  for (const f of items) {
    const row = el("div", "wb-followup-row");
    row.append(el("span", "wb-followup-label", followupLabel(f)),
      button({ label: "Propose", variant: "primary", title: "File this as an Inbox candidate", onClick: async (e) => { e.target.disabled = true; await proposeFollowup(kind, name, f); hooks.rerender(); } }),
      button({ label: "Dismiss", variant: "ghost", title: "Drop this follow-up", onClick: () => { dismissFollowup(kind, name, f); hooks.rerender(); } }));
    box.append(row);
  }
  return section("Follow-ups", box);
}

// ── a New draft: the same fields an existing entry has, with the name editable ────────────────────
// Bound projects, machine reach and the agents that use the skill are choices for AFTER the entry is
// accepted (nothing can name a skill the registry does not have yet), so they are held as follow-ups and
// marked as such; they are not sent with the draft.
export function draftProperties(d, hooks) {
  const root = el("div", "wb-props-body");
  const locked = !!d.proposed;
  const changed = () => { saveDrafts(); hooks.onChange(); };
  if (locked) root.append(el("div", "muted wb-note", "Proposed — read-only until the candidate is accepted or rejected in the Inbox."));

  const nameF = field({ label: "Name", value: d.name, placeholder: d.kind === "agent" ? "my-agent" : "my-new-skill", ariaLabel: "Name",
    onInput: (v) => { d.name = v; changed(); } });
  nameF.input.disabled = locked;
  root.append(nameF);
  const text = (key, label, ph) => {
    const f = field({ label, value: String(d[key] || ""), placeholder: ph || "", ariaLabel: label, onInput: (v) => { d[key] = v; changed(); } });
    f.input.disabled = locked;
    return f;
  };
  root.append(text("description", "Description", "One-line summary"));
  if (d.kind === "agent") {
    root.append(text("goal", "Goal", "Intended outcome"));
  } else {
    root.append(text("version", "Version", "1.0.0"), text("author", "Author"), text("license", "License"), text("category", "Category", "general"));
    const plat = field({ label: "Platforms", value: (d.platforms || []).join(", "), placeholder: "comma separated", ariaLabel: "Platforms",
      onInput: (v) => { d.platforms = v.split(",").map((x) => x.trim()).filter(Boolean); changed(); } });
    plat.input.disabled = locked;
    root.append(plat);
  }

  const targetsWrap = el("div", "graph-field");
  const targetsLabel = el("label", "", "Targets");
  targetsWrap.append(d.kind === "skill" ? withHelp(targetsLabel, "Targets", TARGETS_HINT) : targetsLabel);
  const tb = targetBoxes(d.targets, (list) => { d.targets = list; if (d.kind === "agent") paintSkills(); changed(); });
  if (locked) tb.querySelectorAll("input").forEach((i) => { i.disabled = true; });
  targetsWrap.append(tb);
  root.append(targetsWrap);

  const skillsRow = el("div", "target-checks");
  function paintSkills() {
    skillsRow.replaceChildren();
    const all = (S.STATE.prompts.skills || []);
    const chosen = d.targets || [];
    const compatible = chosen.length === 0 ? all : all.filter((s) => chosen.every((t) => (s.targets || []).includes(t)));
    for (const s of compatible) {
      const label = el("label", "target-check");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = (d.skills || []).includes(s.name); cb.disabled = locked;
      cb.onchange = () => { d.skills = cb.checked ? [...new Set([...(d.skills || []), s.name])] : (d.skills || []).filter((x) => x !== s.name); changed(); };
      label.append(cb, document.createTextNode(" " + s.name));
      skillsRow.append(label);
    }
  }
  if (d.kind === "agent") {
    const w = el("div", "graph-field");
    w.append(el("label", "", "Skills"), skillsRow);
    root.append(w);
    paintSkills();
  } else {
    // set on the accepted skill: a new skill is global with no required connection
    const scopeF = field({ kind: "select", label: "Scope", value: "global", hint: SCOPE_HINT, options: [{ value: "global", label: "Global" }, { value: "project", label: "Project" }], ariaLabel: "Scope" });
    scopeF.input.disabled = true;
    const reqF = field({ kind: "select", label: "Required connection", value: "", hint: CONNECTION_HINT, options: [{ value: "", label: "None" }, ...(S.STATE.known_stores || []).map((x) => ({ value: x, label: x }))], ariaLabel: "Required connection" });
    reqF.input.disabled = true;
    root.append(scopeF, reqF, el("div", "muted resources-hint", "You can change Scope and Required connection after you accept the new skill in the Inbox."));
  }

  // follow-ups: chosen here, filed after the entry is accepted
  const followBox = (title, hint, items, key) => {
    const wrap = el("div", "wb-follow-choices");
    for (const item of items) {
      const l = el("label", "target-check");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = (d[key] || []).includes(item.value) !== !!item.inverted; cb.disabled = locked;
      cb.onchange = () => {
        const on = item.inverted ? !cb.checked : cb.checked;
        d[key] = on ? [...new Set([...(d[key] || []), item.value])] : (d[key] || []).filter((x) => x !== item.value);
        changed();
      };
      l.append(cb, document.createTextNode(" " + item.label));
      wrap.append(l);
    }
    if (!items.length) wrap.append(el("div", "muted", "None."));
    return helpSection(title, hint, chip({ label: "follow-up", variant: "status", tone: "pending", title: "Filed after the entry is accepted" }), wrap);
  };
  if (d.kind === "skill") {
    root.append(followBox("Bound projects", "After accepting the skill, set Scope to Project and propose each selected project as a follow-up.",
      (S.STATE.graphs || []).map((g) => ({ value: g.slug, label: g.slug })), "projects"));
    root.append(followBox("Machines it reaches", "Clear a computer to exclude it. After accepting the skill, propose each exclusion as a follow-up.",
      (S.STATE.machines || []).map((m) => ({ value: m, label: m, inverted: true })), "excludeMachines"));
    root.append(followBox("Agents that use it", "Added to each ticked agent's skills after the skill is accepted.",
      ((S.agentsData && S.agentsData.agents) || []).map((a) => ({ value: a.name, label: a.name })), "agents"));
  }

  // what is still missing
  const missBox = el("div", "wb-missing");
  const paintMissing = () => {
    missBox.replaceChildren();
    const m = locked ? [] : missingFor(d);
    if (!m.length) { missBox.append(el("div", "muted", locked ? "Proposed." : "Nothing missing — Save to inbox is available.")); return; }
    const ul = el("ul", "wb-missing-list");
    for (const x of m) ul.append(el("li", "", x));
    missBox.append(el("div", "muted", "Still needed before Save to inbox:"), ul);
  };
  paintMissing();
  root.prepend(section("Missing", missBox));
  root.update = paintMissing;
  return root;
}
