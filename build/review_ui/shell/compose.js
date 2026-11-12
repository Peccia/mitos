import { button } from "../components/button.js";
import { $, el } from "../core/dom.js";
import { S, LS, store } from "../core/state.js";
import { repositionOpsDrawer } from "./ops.js";
import { renderDetail } from "../views/prompts/detail.js";
import { renderList } from "../views/prompts/library.js";

// ── composer: an ordered, editable, persisted scratchpad ──────────────────────
function effectiveBody(key) {
  const p = S.PMAP.get(key);
  if (!p) return "";
  return (S.drafts[key] != null ? S.drafts[key] : p.body).trim();
}
function composeDerive() {
  return S.compose.items.map(effectiveBody).filter(Boolean).join("\n\n");
}
function composeOutput() {
  return S.compose.text != null ? S.compose.text : composeDerive();
}

function toggleCompose(key) {
  const i = S.compose.items.indexOf(key);
  if (i >= 0) {
    S.compose.items.splice(i, 1);
  } else {
    S.compose.items.push(key);
    // extend a hand-edited buffer in place; otherwise keep deriving from parts
    if (S.compose.text != null) {
      S.compose.text = (S.compose.text.trim() + "\n\n" + effectiveBody(key)).trim();
    }
  }
  store.set(LS.compose, S.compose);
  renderCompose();
  renderList();
  if (S.selectedKey === key) renderDetail();
}

function moveCompose(idx, d) {
  const j = idx + d;
  if (j < 0 || j >= S.compose.items.length) return;
  [S.compose.items[idx], S.compose.items[j]] = [S.compose.items[j], S.compose.items[idx]];
  store.set(LS.compose, S.compose);
  renderCompose();
}

function removeCompose(idx) {
  S.compose.items.splice(idx, 1);
  store.set(LS.compose, S.compose);
  renderCompose();
  renderList();
}

function renderCompose() {
  const bar = $("compose");
  const hasText = S.compose.text != null && S.compose.text.trim() !== "";
  if (!S.compose.items.length && !hasText) { bar.hidden = true; repositionOpsDrawer(); return; }
  bar.hidden = false;
  const out = composeOutput();
  const edited = S.compose.text != null ? " · edited" : "";
  $("compose-info").textContent =
    `${S.compose.items.length} part(s)${edited} · ${out.length.toLocaleString()} chars`;

  const parts = $("compose-parts");
  parts.replaceChildren();
  S.compose.items.forEach((key, idx) => {
    const p = S.PMAP.get(key);
    const row = el("div", "compose-part");
    row.append(el("span", "part-name", p ? p.name : key));
    const ctl = el("span", "part-ctl");
    const up = button({ variant: "ghost", label: "↑", disabled: idx === 0, onClick: () => moveCompose(idx, -1) });
    const down = button({ variant: "ghost", label: "↓", disabled: idx === S.compose.items.length - 1, onClick: () => moveCompose(idx, 1) });
    const rm = button({ variant: "ghost", label: "×", title: "Remove from compose", onClick: () => removeCompose(idx) });
    ctl.append(up, down, rm);
    row.append(ctl);
    parts.append(row);
  });

  const ta = $("compose-text");
  if (document.activeElement !== ta) ta.value = out;   // don't clobber mid-typing
  ta.oninput = () => {
    S.compose.text = ta.value;
    store.set(LS.compose, S.compose);
    $("compose-info").textContent =
      `${S.compose.items.length} part(s) · edited · ${ta.value.length.toLocaleString()} chars`;
  };
  repositionOpsDrawer();
}

export { composeOutput, renderCompose, toggleCompose };
