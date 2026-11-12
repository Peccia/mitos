// Pure helpers of the Skills workbench: filtering and grouping the list, and planning what Save to inbox
// sends. No imports and no DOM, so the unit tests can load it in Node.

// A skill or agent matches the filter when its name or description contains the text (case-insensitive).
export function matchesFilter(entry, text) {
  const q = String(text || "").trim().toLowerCase();
  if (!q) return true;
  return String(entry.name || "").toLowerCase().includes(q) || String(entry.description || "").toLowerCase().includes(q);
}

// The list under group headings: one group per skill category ("Uncategorised" when none), alphabetical,
// then one "Agents" group. Only entries that match the filter remain; an empty group is dropped.
export function groupEntries(skills, agents, text) {
  const groups = new Map();
  for (const s of skills || []) {
    if (!matchesFilter(s, text)) continue;
    const label = (s.category || "").trim() || "Uncategorised";
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label).push({ kind: "skill", name: s.name, entry: s });
  }
  const out = [...groups.keys()].sort((a, b) => a.localeCompare(b)).map((label) => ({
    id: `category:${label}`, label,
    entries: groups.get(label).sort((a, b) => a.name.localeCompare(b.name)),
  }));
  const ag = (agents || []).filter((a) => matchesFilter(a, text)).map((a) => ({ kind: "agent", name: a.name, entry: a }));
  if (ag.length) out.push({ id: "agents", label: "Agents", entries: ag.sort((a, b) => a.name.localeCompare(b.name)) });
  return out;
}

export function fileList(resources) {
  return ["SKILL.md", ...Object.keys(resources || {}).sort()];
}

export function sameResources(a, b) {
  const ka = Object.keys(a || {}), kb = Object.keys(b || {});
  return ka.length === kb.length && ka.every((k) => (b || {})[k] === (a || {})[k]);
}

function sameValue(a, b) {
  return JSON.stringify(a === undefined ? "" : a) === JSON.stringify(b === undefined ? "" : b);
}

// The fields whose edited value differs from the registry's.
export function changedFields(original, edited) {
  const out = {};
  for (const k of Object.keys(edited || {})) {
    if (!sameValue((original || {})[k], edited[k])) out[k] = edited[k];
  }
  return out;
}

// What Save to inbox sends. One /api/propose request, only when the body, a property or the supporting
// files differ from the registry (the server files a candidate even when nothing changed), and one
// /api/machines/curation request for each machine whose tick changed. Each request names the part it
// carries so the caller can clear that part once its request succeeded.
//
// input: { kind, ident, body, originalBody, originalFields, fields, originalResources, resources,
//          reason, machines: [{name, changed, block}] }
export function planSave(input) {
  const requests = [];
  const fields = changedFields(input.originalFields, input.fields);
  const filesChanged = input.resources !== undefined && !sameResources(input.originalResources, input.resources);
  const bodyChanged = input.body !== input.originalBody;
  if (bodyChanged || Object.keys(fields).length || filesChanged) {
    const payload = { kind: input.kind, ident: input.ident, body: input.body, reason: input.reason || "" };
    if (Object.keys(fields).length) payload.fields = fields;
    if (filesChanged) payload.resources = input.resources;
    requests.push({ part: "entry", path: "/api/propose", payload });
  }
  for (const m of input.machines || []) {
    if (!m.changed) continue;
    requests.push({ part: `machine:${m.name}`, path: "/api/machines/curation",
      payload: { machine: m.name, skills: m.block, reason: input.reason || "" } });
  }
  return requests;
}

// Saved filters (user.yaml console.skill_filters): unique, trimmed, at most 50 of at most 80 characters.
export function addSavedFilter(list, text) {
  const t = String(text || "").trim().slice(0, 80);
  if (!t) return list.slice();
  return [...list.filter((x) => x !== t), t].slice(-50);
}

export function removeSavedFilter(list, text) {
  return list.filter((x) => x !== text);
}
