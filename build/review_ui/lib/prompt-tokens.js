// {{tokens}} in a prompt body, split by what Copy does with them. Pure: no imports and no DOM, so the unit
// tests load it in Node.
//
//   user_*      (user tokens)    — Mitos-owned, resolved from the overlay user.yaml; substituted silently.
//   machine_*   (machine tokens) — Mitos-owned but machine-scoped; left literal, never asked (a copied prompt goes
//                                  to a chat app, not a machine deploy).
//   everything else              — the owner's own fillable inputs, of three forms:
//
//   {{name}}                an input (one line)
//   {{#name}}               a multi-line input (console-only; a deploy never matches it)
//   {{@first,second,third}} a choice: the copy dialog shows a dropdown of the choices with the first selected
//
// render._PLACEHOLDER_RE is \{\{(\w+)\}\}, so a deploy matches none of the `#` and `@` forms: they reach a
// deployed prompt as written. {{#name}} and {{name}} are the same input. Identical choice-token text is one
// input; a choice token with no choice left stays literal and asks nothing.
export const TOKEN_RE = /\{\{(?:(#?)(\w+)|@([^{}]*))\}\}/g;

export function parseChoices(raw) {
  return String(raw || "").split(",").map((c) => c.trim()).filter(Boolean);
}

// The inputs the copy dialog asks for, in first-seen order: { kind, name, multiline?, choices?, token }.
// `name` is what the value is keyed by: the variable name, or the token text for a choice.
export function parseTokens(text, userTokens, machineTokens) {
  const user = userTokens || {};
  const machine = new Set(machineTokens || []);
  const inputs = [];
  for (const m of String(text || "").matchAll(TOKEN_RE)) {
    if (m[3] !== undefined) {
      const choices = parseChoices(m[3]);
      if (!choices.length) continue;                    // nothing to choose: the token stays literal
      const name = `@${m[3]}`;
      if (!inputs.some((i) => i.name === name)) inputs.push({ kind: "choice", name, choices, token: m[0] });
      continue;
    }
    const tok = m[2];
    if (tok in user || machine.has(tok)) continue;
    const seen = inputs.find((i) => i.kind !== "choice" && i.name === tok);
    if (seen) {
      if (m[1] === "#") { seen.multiline = true; seen.kind = "multiline"; }
    } else {
      inputs.push({ kind: m[1] === "#" ? "multiline" : "input", name: tok, multiline: m[1] === "#", token: m[0] });
    }
  }
  return inputs;
}

// The text to copy: the reserved user tokens and the owner's values substituted. A blank input keeps its
// token literal (visibly incomplete rather than silently missing a word); a choice is replaced by the chosen
// value, or by its first choice when none was given; a choice token with no choice stays literal.
export function fillTokens(text, values, userTokens) {
  const user = userTokens || {};
  const vals = values || {};
  return String(text || "").replace(TOKEN_RE, (whole, _hash, tok, choiceRaw) => {
    if (choiceRaw !== undefined) {
      const choices = parseChoices(choiceRaw);
      if (!choices.length) return whole;
      const v = vals[`@${choiceRaw}`];
      return choices.includes(v) ? v : choices[0];
    }
    if (tok in user) return user[tok];
    const v = vals[tok];
    return v ? v : whole;
  });
}
