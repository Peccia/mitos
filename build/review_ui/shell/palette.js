import { $, el } from "../core/dom.js";
import { S } from "../core/state.js";
import { showTab } from "./rail.js";
import { renderChips, renderList, selectPrompt } from "../views/prompts/library.js";

function openPalette() {
  $("cmdk").hidden = false;
  const input = $("cmdk-input");
  input.value = "";
  renderPaletteResults("");
  input.focus();
}

function closePalette() {
  $("cmdk").hidden = true;
  $("cmdk-input").blur();
}

function renderPaletteResults(query) {
  const q = query.trim().toLowerCase();
  S.paletteResults = (q ? S.PROMPTS.filter((p) => p.search.includes(q)) : S.PROMPTS).slice(0, 40);
  S.paletteIdx = 0;
  renderPaletteRows();
}

function renderPaletteRows() {
  const box = $("cmdk-results");
  box.replaceChildren();
  if (!S.paletteResults.length) {
    box.append(el("div", "empty-state", "No matches."));
    return;
  }
  S.paletteResults.forEach((p, i) => {
    const row = el("div", "cmdk-row" + (i === S.paletteIdx ? " active" : ""));
    row.append(el("span", "badge kind", p.kind));
    const col = el("div", "row-col");
    col.append(el("div", "row-name", p.label));
    if (p.desc) col.append(el("div", "row-desc", p.desc));
    row.append(col);
    row.onclick = () => selectPaletteResult(i);
    box.append(row);
  });
  box.children[S.paletteIdx]?.scrollIntoView({ block: "nearest" });
}

function movePaletteSelection(delta) {
  if (!S.paletteResults.length) return;
  S.paletteIdx = Math.max(0, Math.min(S.paletteResults.length - 1, S.paletteIdx + delta));
  renderPaletteRows();
}

function selectPaletteResult(i) {
  const p = S.paletteResults[i];
  if (!p) return;
  closePalette();
  S.filterChip = "all";
  showTab("prompts");
  renderChips();
  renderList();
  selectPrompt(p.key);
}

export { closePalette, movePaletteSelection, openPalette, renderPaletteResults, selectPaletteResult };
