// The Skills workbench properties column: what a skill or an agent is (targets, scope, required
// connection, machine reach, bound projects, supporting files, the agents that use it) with each
// editable value kept as a draft until Save to inbox. Drafts reuse the console's existing maps: a skill's
// field edits live in `S.metaDrafts["skill:<name>"]`, an agent's in `S.agentEditDraft[<name>]`, a
// machine's tick in `S.curationDrafts[<machine>]`.
import { button } from "../../components/button.js";
import { chip } from "../../components/chip.js";
import { field } from "../../components/field.js";
import { el } from "../../core/dom.js";
import { S } from "../../core/state.js";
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

function section(title, ...children) {
  const s = el("section", "wb-section");
  s.append(el("h4", "wb-section-title", title), ...children);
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
  targetsWrap.append(el("label", "", "Targets"));
  targetsWrap.append(targetBoxes(skillValue(s, "targets") || s.targets, (list) => setSkillValue(s, "targets", list, changed)));
  root.append(targetsWrap);

  // Scope: Project is always offered — a global skill can be set to project before a project binds it
  // (the bound-projects text below is a hint, not a block).
  const hasProjects = !!(s.bound_projects && s.bound_projects.length);
  const scopeF = field({ kind: "select", label: "Scope", value: skillValue(s, "scope") || "global", ariaLabel: "Scope",
    options: [{ value: "global", label: "Global" }, { value: "project", label: "Project" }],
    onChange: (v) => { setSkillValue(s, "scope", v, changed); hooks.refresh(); } });
  root.append(scopeF);
  root.append(el("div", "muted resources-hint",
    "Global (default): deploys to every shared directory this skill's targets offer. "
    + "Project: deploys only to the projects below, on Claude Code, Codex, or Antigravity. Targets "
    + "without project scope ignore this and always stay global."));

  // Required connection: None, or one of the registry's own connections (state.known_stores).
  const stores = S.STATE.known_stores || [];
  const reqF = field({ kind: "select", label: "Required connection", value: skillValue(s, "requires_server") || "", ariaLabel: "Required connection",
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
  root.append(section("Machines it reaches", reachBox));

  // Bound projects (edit their manifest to change)
  const bound = el("div", "doc-tags");
  const scopeNow = skillValue(s, "scope") || "global";
  if (hasProjects) {
    for (const slug of s.bound_projects) bound.append(chip({ label: slug, variant: "action", title: "Edit this project's properties", onClick: () => openProjectEdit(slug) }));
  } else if (scopeNow === "project") {
    bound.append(el("div", "muted",
      "No project currently lists this skill — it will deploy nowhere until a "
      + "project's registry/projects/<slug>.yaml adds it to `skills:`."));
  } else {
    bound.append(el("span", "muted", "No project binds it."));
  }
  root.append(section("Bound projects (edit their manifest to change)", bound,
    el("div", "muted resources-hint", "Change which projects bind this skill from each project's Projects → Edit properties.")));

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
  const skillBoxes = {};
  const paint = () => {
    skillsRow.replaceChildren(); warning.replaceChildren();
    const chosen = draft.targets || [];
    const all = (S.STATE && S.STATE.prompts && S.STATE.prompts.skills) || [];
    const compatible = chosen.length === 0 ? all : all.filter((s) => chosen.every((t) => (s.targets || []).includes(t)));
    for (const s of compatible) {
      const label = el("label", "target-check");
      const cb = el("input"); cb.type = "checkbox"; cb.value = s.name; cb.checked = (draft.skills || []).includes(s.name);
      cb.onchange = () => { draft.skills = Object.keys(skillBoxes).filter((k) => skillBoxes[k] && skillBoxes[k].checked); changed(); };
      label.append(cb, document.createTextNode(" " + s.name));
      skillsRow.append(label);
      skillBoxes[s.name] = cb;
    }
    const incompatible = [];
    for (const sk of draft.skills || []) {
      const obj = all.find((s) => s.name === sk);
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
  for (const sk of draft.skills || []) used.append(chip({ label: sk, variant: "action", title: `View skill ${sk}`, onClick: () => hooks.open("skill", sk) }));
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
  targetsWrap.append(el("label", "", "Targets"));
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
    const scopeF = field({ kind: "select", label: "Scope", value: "global", options: [{ value: "global", label: "Global" }, { value: "project", label: "Project" }], ariaLabel: "Scope" });
    scopeF.input.disabled = true;
    const reqF = field({ kind: "select", label: "Required connection", value: "", options: [{ value: "", label: "None" }, ...(S.STATE.known_stores || []).map((x) => ({ value: x, label: x }))], ariaLabel: "Required connection" });
    reqF.input.disabled = true;
    root.append(scopeF, reqF, el("div", "muted resources-hint", "Scope and the required connection are set on the accepted skill."));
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
    return section(title, chip({ label: "follow-up", variant: "status", tone: "pending", title: "Filed after the entry is accepted" }), wrap, el("div", "muted resources-hint", hint));
  };
  if (d.kind === "skill") {
    root.append(followBox("Bound projects (edit their manifest to change)", "Bound to the skill after it is accepted.",
      (S.STATE.graphs || []).map((g) => ({ value: g.slug, label: g.slug })), "projects"));
    root.append(followBox("Machines it reaches", "A machine you untick gets an exclude candidate after the skill is accepted.",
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
