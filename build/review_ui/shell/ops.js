import { field } from "../components/field.js";
import { openModal } from "../components/modal.js";
import { toast } from "../components/toast.js";
import { post, refresh } from "../core/api.js";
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

// ── Pull and Commit: the overlay (registry/local) against its hub ──────────────────────────
// Both run `mitos sync` on the server, for the machine the overlay records (not the Deploy
// selector), through POST /api/overlay/pull and /api/overlay/commit; neither deploys, so Deploy
// is the next press. A refusal or a conflict names its files and changes nothing: the overlay
// is exactly as it was before the press.
function opsCallout(kind, text) {
  return el("div", `ops-callout ops-callout--${kind}`, text);
}

function opsFileList(lines) {
  const list = el("div", "ops-file-list");
  list.textContent = lines.join("\n");
  return list;
}

// A failure answer ({error, files}) as a dialog body: its headline, then the files it names.
function failureBody(out) {
  const body = [opsCallout("error", String((out && out.error) || "Failed.").split("\n")[0])];
  if (out && out.files && out.files.length) body.push(opsFileList(out.files));
  return body;
}

async function runPull() {
  const btn = $("nav-pull");
  btn.disabled = true;
  const out = await post("/api/overlay/pull", {});
  btn.disabled = false;
  if (!out) { toast("Pull failed: server unreachable.", 6000); return; }
  if (out.ok) {
    await refresh(out.state);
    toast(out.line || "Pulled.", 4000);
    return;
  }
  openModal({ title: "Pull", hasForm: false, cancelLabel: "Close", body: failureBody(out) });
}

async function openCommitDialog() {
  let st = null;
  try { st = await (await fetch("/api/overlay/status")).json(); } catch (err) { console.error(err); }
  if (!st || !st.ok) {
    openModal({ title: "Commit overlay changes", hasForm: false, cancelLabel: "Close",
      body: failureBody(st || { error: "Request failed: server unreachable." }) });
    return;
  }
  const changes = st.changes || [];
  const plural = (n) => `${n} commit${n === 1 ? "" : "s"}`;
  const body = [];
  if (st.fetch_error) body.push(opsCallout("warn", `Could not reach the hub: ${st.fetch_error.split("\n")[0]}`));
  if (st.rebase_in_progress) {
    body.push(opsCallout("error", "A previous sync left an unresolved rebase in registry/local/ — "
      + "resolve it with `mitos sync` in a terminal."));
  }
  if (st.behind > 0) {
    body.push(opsCallout("warn", `The hub holds ${plural(st.behind)} this machine lacks — `
      + "they are pulled in first, then your commit is pushed."));
  }
  if (st.ahead > 0) {
    body.push(el("p", "muted", `This machine holds ${plural(st.ahead)} the hub lacks; \`mitos sync\` publishes them.`));
  }
  if (changes.length) body.push(opsFileList(changes.map(([xy, path]) => `${xy} ${path}`)));
  else body.push(el("p", "muted", "Nothing to commit"));
  const msgF = field({ label: "Message", placeholder: "What changed in the overlay" });
  const slot = el("div", "ops-callout-slot");
  body.push(msgF, slot);

  const ref = openModal({
    title: "Commit overlay changes", hasForm: true, body,
    actions: [{ label: "Commit", variant: "primary", disabled: !changes.length || !!st.rebase_in_progress,
      onClick: async (close, btn) => {
        const message = msgF.input.value.trim();
        slot.replaceChildren();
        if (!message) {
          slot.append(opsCallout("error", "Enter a commit message"));
          msgF.input.focus();
          return;
        }
        btn.disabled = true;
        btn.textContent = "Committing…";
        const out = await post("/api/overlay/commit", { message });
        if (!out || !out.ok) {
          btn.disabled = false;
          btn.textContent = "Commit";
          slot.replaceChildren(...(out ? failureBody(out)
            : [opsCallout("error", "Request failed: server unreachable.")]));
          return;
        }
        close("committed");
        await refresh(out.state);
        toast(out.line || "Committed and pushed.", 4000);
      } }],
  });
  msgF.input.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const go = [...ref.panel.querySelectorAll("button")].find((b) => b.textContent === "Commit");
    if (go && !go.disabled) go.click();
  });
}

export { closeDeployConfirm, confirmDeploy, openCommitDialog, openDeployConfirm, renderOpsBar, repositionOpsDrawer, runCompile, runPull };
