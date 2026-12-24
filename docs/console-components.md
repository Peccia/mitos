# Console components

The operator console ([operator-console.md](operator-console.md)) is plain ES modules and hand-written CSS:
no build step, no framework. Every view draws its buttons, cards, chips, input fields, tables, dialogs and
tabs from the shared components below, so a control looks and behaves the same in the Projects view, the
Skills workbench, the Prompt Library and the Inbox. The style comes from the design system note
and component sheets the redesign was drawn from, used as a reference for style and arrangement rather
than copied. Those working files are not part of this repository: the tokens, type roles and components
on this page are the reference.

Each component is one module in `build/review_ui/components/` (a factory that returns a DOM element) and
one stylesheet beside it, linked from `index.html` after `style.css`. Every interactive component keeps a
visible 2px focus ring and a 24px minimum height and width. Every button has, before anyone points at it, an
outline (`--btn-line`) or a fill. The one exception is the star in the Prompt Library's rows.

## Components

### button

`button({label, variant, icon, title, onClick, disabled})` — `components/button.js`.

| Variant | Use it for |
|---|---|
| `primary` | the one high-signal commit of a view or dialog (Apply, Create project, Save to inbox) |
| `secondary` (default) | ordinary actions, Cancel |
| `ghost` | quieter text, same outline: toolbar and row actions that should not compete (↑ ↓ ×, Close) |
| `danger` | the word or mark is red, nothing else: removals and watch terminations (Remove, Remove watch) |
| `icon` | a glyph-only control with an outline (close, collapse); `title` becomes its accessible name |
| with icon | any variant plus `icon: "+"` for additions (`+ Doc`, `+ Work`, `+ New`) |

### card

`card({variant, title, actions, body, onClick})` — `components/card.js`.

| Variant | Use it for |
|---|---|
| `elevated` | a flyout surface: a panel that sits above the page (View config) |
| `action` | a card whose header carries controls at the right (a Work item with Hide, Edit, Remove) |
| `interactive` | a card that is itself a button (`onClick`) |

### chip

`chip({label, variant, tone, icon, onClick, onRemove, active, id})` — `components/chip.js`.

| Variant | Use it for |
|---|---|
| `action` (with `onClick`) | a filter or toggle; an `id` chip that copies its text |
| `input` (with `onRemove`) | a removable value (a saved filter, a bound project) |
| with icon | a chip with a leading glyph |
| `status` + `tone` (`ok`, `info`, `pending`, `error`) | a read-only state: Compiled, Pending, Done, Hidden |

### field

`field({kind, label, value, placeholder, options, icon, hint, onInput, onClear})` — `components/field.js`. The
returned wrapper exposes the real control as `.input`. `hint` explains the setting: it becomes a
[help mark](#help-tip) beside the label.

| Kind | Use it for |
|---|---|
| `text` | a single-line value |
| `icon` | a filter box (`⌕`) with a clear control (`onClear`) |
| `select` | a choice from `options` |
| `textarea` | multi-line text |
| `color`, `range` | a colour picker or a bounded number (Appearance) |

### help-tip

`helpTip({label, text})` — `components/help-tip.js`. A round "?" of 14px, as small as
the label beside it; the pointer and a tap reach it in an area of 24px. `withHelp(node, label, text)` puts one
beside a title or label that is not a `field()`. Use it for a text that explains a setting. A warning, an
error, a reason or an empty-state text never goes behind it.

- **Name.** The mark is "Help for <label>" to a screen reader, and its text is its description
  (`aria-describedby`, `role="tooltip"`). A text that changes while someone types is on `.text`.
- **Opening.** Pointing at the mark, tabbing to it or tapping it shows the whole text, above every dialog and
  inside the window. One text is open at a time, and nothing closes it after a while.
- **Closing.** It closes when the pointer has left both mark and text and the mark has no focus, when the focus
  moves on, at a press elsewhere, and when its view is drawn anew. Escape closes only the text; the focus stays,
  and the text opens again only at a new pointing, tab or tap. A tap on the mark never closes it.
- **Order.** In a `<label>` the mark comes after the control: a label passes a click to its first control.

### table

`table({columns, rows, variant, onRowClick, selected, onSelect})` — `components/table.js`.

| Variant | Use it for |
|---|---|
| `standard` | read-only rows (a candidate's document delta) |
| `interactive` | rows that open something on click or Enter |
| `selectable` | a checkbox column for bulk actions (Move to, Dismiss selected) |

A row with `group: true` draws a heading row with its count.

### modal

`openModal({title, help, body, actions, hasForm})` — `components/modal.js`. `help` explains the dialog, behind a
help mark beside its title. Esc and Cancel close it and leave the
view as it was; a backdrop click closes it only when it holds no form; focus is trapped inside and returns
to the opener; an Escape the editor used to leave fullscreen closes nothing. Use it to take the details of
something new (project, document, Work item, prompt, Favorites group) or an edit of properties.

### slide-over

`openSlideOver({title, help, body, dim})` — `components/slide-over.js`. A panel from the right edge, optionally
dimming the view; Esc closes it. Use it for lists that sit beside the view (Hidden Work items) and for
settings that should be tried live (Appearance).

### tabs

`tabs({items, active, onSelect, onClose})` — `components/tabs.js`. A row of tab buttons with optional badge
and close control (a skill's SKILL.md and supporting files).

### list-column

`listColumn({key, title, count, filter, actions, groups})` — `components/list-column.js`. The left column
of a view: a title with its count, a filter with a clear control, a collapse control (kept per `key` in this
browser) and a grouped body.

### editor

`buildContextualEditor(opts)` — `components/editor.js`. The markdown editor: line numbers, toolbar, Preview
(`marked`, then `DOMPurify`), fullscreen. Escape in fullscreen leaves fullscreen only.

### toast

`toast(message)` — `components/toast.js`. A short message above every dialog and slide-over.

## Tokens

Both palettes live in `style.css` on `:root[data-theme="dark"]` and `:root[data-theme="light"]`.

| Token | Dark | Light |
|---|---|---|
| `--canvas` | `#090d16` | `#f8fafc` |
| `--rail` (rails, list columns) | `#0f1422` | `#f1f5f9` |
| `--card` (cards, cells) | `#141b2d` | `#ffffff` |
| `--flyout` (dialogs, flyouts) | `#1b233a` | `#ffffff` |
| `--text` / `--text-2` | `#f1f5f9` / `#94a3b8` | `#0f172a` / `#475569` |
| `--label` | `#8493ab` | `#566579` |
| `--border-color`, `--border-strength` | `#94a3b8`, 14% | `#e2e8f0`, 100% |
| `--btn-line` (the outline of a button without a fill) | `#64748b` | `#64748b` |
| `--primary` | `#38bdf8` | `#0284c7` |
| `--secondary` | `#34d399` | `#10b981` |
| `--pending` | `#f59e0b` | `#f59e0b` |
| `--error` | `#f87171` | `#ef4444` |
| `--stage` (violet) | `#a78bfa` | `#6d28d9` |

The seven adjustable values are the border colour, the border strength, the button outline and the four
accents; the Appearance panel saves them per theme in the overlay `user.yaml` (see
[operator-console.md](operator-console.md)). Every border is `var(--line)` (the border colour at the strength),
except a button's, which is `var(--btn-line)`. The button outline and the fills (`--btn-primary`,
`--btn-secondary`, `--btn-error`) are the set colours themselves, with nothing mixed in, however faint; text on
a fill is `--on-primary` and its siblings. Tints (`--primary-tint`, …) are mixed from the accents. One change
reaches every view and dialog. A chip has the button outline only when it is a button or can be removed. The
note's label colour and its light-theme accents are under the 4.5:1 text floor the console holds, so text drawn
in a label or accent colour uses the `--label` and `--*-text` shades, which hold 4.5:1 on every surface above
for the default values; fills, dots and borders use the note's values as given.

## Type roles

The note's eleven roles, each a family, size, weight, line height and tracking, as `--type-<role>-*` tokens
and `.type-<role>` classes. Body text is `body-md`.

| Role | Family | Size / line | Weight | Tracking |
|---|---|---|---|---|
| `display` | Geist | 28px / 36px | 600 | -0.025em |
| `headline-lg` | Geist | 22px / 28px | 600 | -0.02em |
| `headline-md` | Geist | 18px / 24px | 600 | -0.015em |
| `headline-sm` | Geist | 15px / 22px | 600 | -0.01em |
| `body-lg` | Geist | 14px / 22px | 400 | -0.005em |
| `body-md` | Geist | 13px / 20px | 400 | 0 |
| `body-sm` | Geist | 12px / 18px | 400 | 0 |
| `code-md` | JetBrains Mono | 12px / 18px | 400 | -0.01em |
| `code-sm` | JetBrains Mono | 11px / 16px | 500 | 0 |
| `label-md` | JetBrains Mono | 11px / 16px | 500 | 0.02em |
| `label-sm` | JetBrains Mono | 10px / 14px | 600 | 0.04em |

Spacing (`--space-xs` … `--space-xl`, `--gutter`, `--margin`) and radii (`--rounded-sm` … `--rounded-full`)
are the note's too.

## Adding a view or a component

One module, one stylesheet, one `<link>`, no build step:

1. A **component** is `components/<name>.js` (a factory returning an element, no state of its own) and
   `components/<name>.css` (rules read tokens only: no literal colour in a border, outline or tint). Add its
   `<link>` to `index.html` after the other component sheets.
2. A **view** is a module (or a folder of modules) under `views/` that imports the components and draws
   through them; its rules live in `views/<name>.css`. Its root fills the space under the header by flex and
   scrolls inside its panes.
3. Add a heading for the component to this page and a test that names it. Modules are plain ES modules with
   relative imports; there is no `package.json`, bundler, framework or CDN script.
