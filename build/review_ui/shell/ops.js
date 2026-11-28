import { toast } from "../components/toast.js";
import { refresh } from "../core/api.js";
import { $, el } from "../core/dom.js";
import { S } from "../core/state.js";

// ── persistent proposal dock ──────────────────────────────────────────────────
// #ops-drawer, #graph-dock and #compose all sit fixed at the viewport's bottom edge.
// graph-dock and compose are mutually exclusive (one per tab), but ops-drawer can open
// on top of either from the global Compile/Deploy buttons — so it must stack ABOVE
// whichever of the two is currently showing, never cover it. Called any time a dock's
// visibility or height changes.
function repositionOpsDrawer() {
  const drawer = $("ops-drawer");
  if (!drawer) return;
  const graphDock = $("graph-dock");
  const compose = $("compose");
  let offset = 0;
  if (graphDock && !graphDock.hidden) offset = graphDock.getBoundingClientRect().height;
  else if (compose && !compose.hidden) offset = compose.getBoundingClientRect().height;
  drawer.style.bottom = offset ? `${offset}px` : "";
}

// ── Ops: compile/deploy from the console ────────────────────────────────────
function renderOpsBar() {
  const badge = $("ops-compile-badge");
  const sel = $("ops-machine");
  if (!badge || !sel || !S.STATE) return;
  const c = S.STATE.ops && S.STATE.ops.compile;
  if (c) {
    badge.className = "badge " + (c.stale ? "stale" : "compiled");
    badge.textContent = c.stale ? `Compile needed (${c.stale_machines.length})` : "Compiled";
    badge.title = c.stale
      ? `Stale for: ${c.stale_machines.join(", ")}`
      : "dist/ matches the current registry";
  }
  const machines = S.STATE.machines || [];
  const prevValue = sel.value;
  sel.replaceChildren(...machines.map((m) => {
    const opt = el("option", null, m);
    opt.value = m;
    return opt;
  }));
  if (S.opsMachine && machines.includes(S.opsMachine)) sel.value = S.opsMachine;
  else if (machines.includes(prevValue)) sel.value = prevValue;
  else if (machines.length) sel.value = machines[0];
  S.opsMachine = sel.value || null;

  const warnBanner = $("warning-banner");
  if (warnBanner) {
    const warnings = (S.STATE && S.STATE.warnings) || [];
    if (warnings.length > 0) {
      warnBanner.hidden = false;
      warnBanner.replaceChildren(
        el("div", "callout-title", "Registry Warning(s)"),
        ...warnings.map((w) => el("p", null, w))
      );
    } else {
      warnBanner.hidden = true;
      warnBanner.replaceChildren();
    }
  }
}

function openOpsDrawer() {
  $("ops-drawer").hidden = false;
  $("ops-drawer-body").hidden = false;
  $("ops-drawer-toggle").textContent = "▾";
  repositionOpsDrawer();
}

function renderOpsSnapshot(snap) {
  const status = $("ops-drawer-status");
  const log = $("ops-drawer-log");
  log.textContent = snap.log || "";
  log.scrollTop = log.scrollHeight;
  const verb = snap.kind === "deploy" ? "Deploy" : "Compile";
  if (snap.running) {
    status.replaceChildren(el("span", "spinner"),
      document.createTextNode(`${verb}ing${snap.machine ? " " + snap.machine : ""}…`));
  } else {
    status.textContent = snap.rc === 0 ? `${verb} succeeded` : `${verb} failed (rc ${snap.rc})`;
  }
}

// No existing setInterval-based polling exists elsewhere in this file — deploy is the one
// op that can run long enough (repo clones, up to 600s each) to need it; compile always
// finishes synchronously in the request that starts it.
function startOpsPolling() {
  if (S.opsPollTimer) return;
  S.opsPollTimer = setInterval(async () => {
    try {
      const res = await fetch("/api/ops/status");
      const snap = await res.json();
      renderOpsSnapshot(snap);
      if (!snap.running) {
        clearInterval(S.opsPollTimer);
        S.opsPollTimer = null;
        await refresh();
      }
    } catch (err) {
      console.error(err);
      clearInterval(S.opsPollTimer);
      S.opsPollTimer = null;
    }
  }, 700);
}

async function runCompile() {
  try {
    const res = await fetch("/api/ops/compile", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    const out = await res.json();
    if (!out.ok) { toast(`Error: ${out.error}`, 5000); return; }
    openOpsDrawer();
    renderOpsSnapshot({ running: false, kind: "compile", log: out.log, rc: out.rc });
    toast(out.rc === 0 ? "Compiled." : `Compile failed (rc ${out.rc}).`, 4000);
    await refresh();
  } catch (err) {
    console.error(err);
    toast(`Failed to compile: ${err.message || err}`, 6000);
  }
}

function renderDeployPlan(plan) {
  const body = $("deploy-confirm-body");
  const goBtn = $("deploy-confirm-go");
  body.replaceChildren();
  if (plan.refusal) {
    // a hard, machine-level guard (example template / OS mismatch) — this deploy will be
    // refused outright, before any file is even considered. Disable Confirm rather than
    // let the operator find out only after clicking it and reading the log drawer.
    body.append(el("div", "accept-note warning-callout", plan.refusal));
    goBtn.disabled = true;
    goBtn.title = "This deploy will be refused — see the message above.";
  } else {
    goBtn.disabled = false;
    goBtn.title = "";
  }
  if (!plan.statuses.length) {
    body.append(el("div", "empty-state", "Nothing planned for this machine."));
  }
  for (const s of plan.statuses) {
    const row = el("div", "deploy-plan-row" + (s.blocked ? " is-blocked" : ""));
    row.append(el("span", "plan-state", s.state));
    row.append(el("span", "plan-path", s.path));
    if (s.detail) row.append(el("span", "plan-detail", `— ${s.detail}`));
    if (s.blocked) row.append(el("span", "badge blocked", "blocked"));
    body.append(row);
  }
  if (plan.blocked_count) {
    body.append(el("div", "accept-note warning-callout",
      `${plan.blocked_count} protected file(s) are drifted — deploy will refuse and change `
      + `nothing until resolved via adopt/harvest.`));
  }
  const section = (label, items, render) => {
    if (!items.length) return;
    const sec = el("div", "deploy-plan-section");
    sec.append(el("h4", null, `${items.length} ${label}`));
    for (const item of items) sec.append(el("div", "deploy-plan-row", render(item)));
    body.append(sec);
  };
  section("orphan(s) — kept on disk (--prune is CLI-only)", plan.orphans, (p) => p);
  section("orphaned MCP entr(ies) — kept in their config file (--prune is CLI-only)",
    plan.entry_orphans || [], (e) => e);
  section("skill warning(s)", plan.skill_warnings, (w) => w);
  section("secret warning(s)", plan.secret_warnings || [], (w) => w);
  section("repo clone(s)", plan.clones,
    (c) => `${c.dest} — ${c.present ? "present, untouched" : "absent -> will clone"}`);
}

async function openDeployConfirm() {
  const machine = S.opsMachine || ($("ops-machine") && $("ops-machine").value);
  if (!machine) { toast("No machine selected."); return; }
  $("deploy-confirm-machine").textContent = machine;
  const body = $("deploy-confirm-body");
  const goBtn = $("deploy-confirm-go");
  body.replaceChildren(el("div", "empty-state", "Loading plan…"));
  goBtn.disabled = true;
  goBtn.title = "";
  $("deploy-confirm").hidden = false;
  try {
    const res = await fetch("/api/ops/deploy/plan", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine }),
    });
    const out = await res.json();
    if (!out.ok) {
      body.replaceChildren(el("div", "empty-state", `Error: ${out.error}`));
      return;
    }
    renderDeployPlan(out);
  } catch (err) {
    console.error(err);
    body.replaceChildren(el("div", "empty-state", `Failed to load plan: ${err.message || err}`));
  }
}

function closeDeployConfirm() { $("deploy-confirm").hidden = true; }

async function confirmDeploy() {
  const machine = $("deploy-confirm-machine").textContent;
  closeDeployConfirm();
  try {
    const res = await fetch("/api/ops/deploy/apply", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine }),
    });
    const out = await res.json();
    if (!out.ok) { toast(`Error: ${out.error}`, 5000); return; }
    openOpsDrawer();
    renderOpsSnapshot({ running: true, kind: "deploy", machine, log: "" });
    startOpsPolling();
  } catch (err) {
    console.error(err);
    toast(`Failed to start deploy: ${err.message || err}`, 6000);
  }
}

export { closeDeployConfirm, confirmDeploy, openDeployConfirm, renderOpsBar, repositionOpsDrawer, runCompile };
