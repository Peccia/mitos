---
name: example-prompt
description: "Demonstrate the prompts/ frontmatter schema — used from the Prompts view only"
version: 1.0.0
category: example
---

This is an example prompt. A prompt is plain Markdown that you use from the console's
Prompts view (copy it, fill in its placeholders, paste it into a chat or harness). It has
no harness packaging and Mitos never deploys it anywhere.

**Frontmatter fields:**

- `name` (required) — unique key; must match no other prompt in the registry.
- `description` — one-line summary shown in the Prompts view.
- `version` — semver string; bump when the prompt substantively changes.
- `category` — groups prompts in the Prompts view (e.g. `engineering`, `planning`, `writing`).

A prompt is used from the Prompts view only. Content that a harness should load on its own
belongs in a skill, not a prompt.

**To author your own:**

Copy this file to `registry/local/prompts/<your-name>.md`, fill in the frontmatter,
and write your prompt in the body. Run `python build/compile.py compile` to validate it,
then open it in the Prompts view (`python build/compile.py review`).
