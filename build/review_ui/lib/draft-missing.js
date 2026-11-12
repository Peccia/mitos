// What a new skill or agent draft still lacks before Save to inbox may be pressed. Pure: no imports, no DOM.
// The server's own checks stay (review.propose_new_skill / propose_new_agent); this only tells the owner
// early and keeps the button unavailable until the list is empty.
export const NAME_RE = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/;

// draft: { kind: "skill"|"agent", name, targets: [], body, description?, skills?: [] }
// state: { skillNames: [], agentNames: [], skills: [{name, targets: []}] }
export function draftMissing(draft, state) {
  const out = [];
  const name = String(draft.name || "").trim();
  const taken = draft.kind === "agent" ? (state.agentNames || []) : (state.skillNames || []);
  if (!name) out.push("a name");
  else if (!NAME_RE.test(name)) out.push("a name of lowercase letters, digits and hyphens");
  else if (taken.includes(name)) out.push(`a name that is free (${name} is taken)`);
  const targets = draft.targets || [];
  if (!targets.length) out.push("a target");
  if (!String(draft.body || "").trim()) out.push("a body");
  if (draft.kind === "agent") {
    if (!String(draft.description || "").trim()) out.push("a description");
    for (const sk of draft.skills || []) {
      const obj = (state.skills || []).find((s) => s.name === sk);
      const have = (obj && obj.targets) || [];
      const missing = targets.filter((t) => !have.includes(t));
      if (missing.length) out.push(`skill ${sk} covers every target of the agent (missing for: ${missing.join(", ")})`);
    }
  }
  return out;
}
