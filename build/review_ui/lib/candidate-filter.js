// The Inbox list filter: a candidate matches when the text is part of its path, its kind or its source
// machine or tool (case-insensitive). Pure: no imports and no DOM, so the unit tests load it in Node.
export function candidateMatches(c, text) {
  const q = String(text || "").trim().toLowerCase();
  if (!q) return true;
  const src = c.source || {};
  const hay = [c.registry_path, c.deploy_path, c.id, c.kind || "drift", src.machine, src.tool]
    .filter(Boolean).join(" ").toLowerCase();
  return hay.includes(q);
}
