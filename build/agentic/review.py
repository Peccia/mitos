"""The operator console (V2.2): review inbox candidates + browse/copy one-shot prompts.

`compile.py review` serves a single-page app from build/review_ui/ on 127.0.0.1 only.
Two views: the inbox queue (diff each candidate against the *current* registry,
accept/reject) and the prompt library (the registry's prose, copy/compose for one-shot
use in chat applications — the iterative middle layer between the registry and rented
chat tools).

Security: candidates are untrusted, agent-produced text. The server emits JSON only;
the client renders exclusively via textContent — never live HTML/markdown. Accept
routes through the same engine as `adopt` (commands.route_into_registry); every
decision appends to inbox/decisions.jsonl (tracked — V3's procedural-memory signal).
Deleting a project is the one action that cannot be undone: it removes the project's files
from registry/local/ at once, logs one line there too, and is refused to every page but the
console's own (delete_project).
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import difflib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath

import yaml

from . import commands, loader, lockfile, planner, render, staging as staging_mod
from .commands import DECISIONS, _now, _real_registry_rel, route_into_registry
from .io import expand, sha256
from .loader import Registry
from .planner import plan_machine, skill_gate, skill_stores, _project_repos, _selected_skills

UI_DIR = Path(__file__).resolve().parent.parent / "review_ui"


def _partial_logical(rel: str) -> str:
    """Strip the Mitos-overlay `local/` rel prefix (see loader._load_partials) to
    recover the logical name reg.partials is keyed by. A partial's `.rel` carries the
    prefix for overlay-sourced entries (needed so Accept routes edits back into
    registry/local/), but reg.partials itself is keyed by the unprefixed logical
    name — the two diverge for every overlay-sourced partial."""
    prefix = f"{loader.LOCAL_OVERLAY}/"
    return rel[len(prefix):] if rel.startswith(prefix) else rel

_CONTENT_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}


# ── candidates ───────────────────────────────────────────────────────────────
def load_candidates(reg: Registry) -> list[dict]:
    """Every inbox candidate, with its diff against the current registry computed at
    review time (full snapshots, not patches — so this is always the live comparison)."""
    inbox = loader.inbox_dir(reg)
    out: list[dict] = []
    if not inbox.is_dir():
        return out
    for folder in sorted(p for p in inbox.iterdir() if p.is_dir()):
        meta_path = folder / "meta.yaml"
        if not meta_path.is_file():
            continue
        meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
        payload_file = next((f for f in sorted(folder.iterdir())
                             if f.is_file() and f.name != "meta.yaml"), None)
        payload = (payload_file.read_text(encoding="utf-8", errors="replace")
                   if payload_file else "")
        current, proposed, acceptable, note = _bodies(reg, meta, payload)
        # For graph candidates, surface the target project, the document IDs the fragment
        # proposes, and the IDs it removes, so the Projects view can flag in-flight
        # documents without parsing the jsonld (and its IRI scheme) client-side. Empty for
        # non-graph candidates.
        project, doc_ids, removal_ids, effort_ids, effort_removal_ids = \
            _graph_candidate_targets(reg, meta, payload)
        doc_delta = _doc_delta(reg, meta, payload)
        effort_delta = _effort_delta(reg, meta, payload)
        # A graph candidate with nothing to add/change and no in-flight removal is a
        # true no-op — the console de-emphasizes (never hides) Accept for it; the
        # server-side accept path is the real check either way.
        no_changes = (meta.get("kind") == "graph"
                     and not doc_delta.get("added") and not doc_delta.get("changed")
                     and not doc_delta.get("removed") and not effort_delta)
        registry_path = meta.get("registry_path") or ""
        out.append({
            "id": folder.name,
            "registry_path": registry_path,
            "kind": meta.get("kind", ""),
            "resources": (_candidate_resources(folder)
                         if registry_path.endswith("SKILL.md") else {}),
            "resources_provided": bool(meta.get("resources_provided")),
            "resource_changes": _resource_changes(reg, meta, folder),
            "project": project,
            "doc_ids": doc_ids,
            "removal_ids": removal_ids,
            "effort_ids": effort_ids,
            "effort_removal_ids": effort_removal_ids,
            "doc_delta": doc_delta,
            "effort_delta": effort_delta,
            "no_changes": no_changes,
            "store": meta.get("store", ""),
            "source": meta.get("source") or {},
            "deploy_path": meta.get("deploy_path", ""),
            "captured_at": meta.get("captured_at", ""),
            "note": meta.get("note", ""),
            "payload": proposed,
            "diff": _diff_rows(current, proposed),
            "acceptable": acceptable,
            "accept_note": note,
            "stale": _stale(reg, meta),
            # the real (overlay-aware) registry files a manual resolution must edit —
            # a partial overridden by the local overlay routes to its registry/local/ path
            "sources": [_real_registry_rel(reg, s) for s in (meta.get("sources") or [])],
        })
    return out


def _graph_candidate_targets(reg: Registry, meta: dict, payload: str
                             ) -> tuple[str, list[str], list[str], list[str], list[str]]:
    """(project_slug, [upserted_doc_id, …], [removed_doc_id, …],
        [upserted_effort_id, …], [removed_effort_id, …]) a graph candidate proposes;
    ("", [], [], [], []) for non-graph. Removals live in meta (the fragment carries
    only upserts), so removed docs/efforts are flagged in-flight just like upserted
    ones. A `kind: project` candidate isn't a document/effort proposal, but it still
    carries `project:` in its meta — surfaced here too so the console can flag it
    against the same project without a second lookup path."""
    if meta.get("kind") != "graph":
        return meta.get("project") or "", [], [], [], []
    slug = meta.get("project") or ""
    removals = [str(r) for r in (meta.get("removals") or [])]
    effort_removals = [str(r) for r in (meta.get("effort_removals") or [])]
    try:
        from . import graph as graphmod
        _name, _desc, docs, efforts = graphmod.parse_fragment(payload, slug)
        return (slug, [d.drive_id for d in docs], removals, [e.id for e in efforts],
               effort_removals)
    except Exception:
        return slug, [], removals, [], effort_removals


def _doc_delta(reg: Registry, meta: dict, payload: str) -> dict:
    """Added/changed/removed document IDs for a `kind: graph` candidate — the diff-aware
    view (batch2 item 2): re-running `connect` re-enumerates a whole store, so the generic
    line diff over the full merged JSON-LD is noisy; this set-compares the candidate's
    proposed documents against the CURRENT registry/graph/<slug>.jsonld and surfaces only
    what actually differs. "changed" = same drive_id, different name/date_modified/
    web_url/doc_type/store.

    "removed" here means "not present in this candidate's enumeration" — PRESENTATION
    ONLY. The accept/upsert path is untouched (upsert_document never deletes; only an
    explicit `removals` entry in meta does that — see `removal_ids`), so nothing in
    this list is deleted unless the reviewer separately proposes it.

    Scoped to the candidate's own store when one is recorded (meta["store"], from item
    1's one-candidate-per-store shape) so a store-A candidate never flags store-B's (or
    another store's) documents as "removed" — comparing against the whole graph would
    otherwise manufacture a false "these got removed" signal for data the candidate
    never touched. Unscoped (compares the whole graph) for a single-store candidate,
    matching legacy keyless documents. {} for a non-graph candidate or an unparsable one
    (the accept-path's own error already covers that case)."""
    if meta.get("kind") != "graph":
        return {}
    slug = meta.get("project") or ""
    from . import graph as graphmod
    try:
        _name, _desc, docs, _efforts = graphmod.parse_fragment(payload, slug)
    except graphmod.GraphError:
        return {}
    existing_pg = reg.graphs.get(slug)
    existing_docs = existing_pg.documents if existing_pg else []
    store = meta.get("store") or ""
    if store:
        existing_docs = [d for d in existing_docs if d.store == store]
    existing_by_id = {d.drive_id: d for d in existing_docs}
    proposed_by_id = {d.drive_id: d for d in docs}

    def _differs(a, b) -> bool:
        return ((a.name, a.date_modified, a.web_url, a.doc_type, a.store)
                != (b.name, b.date_modified, b.web_url, b.doc_type, b.store))

    added = sorted(i for i in proposed_by_id if i not in existing_by_id)
    changed = sorted(i for i in proposed_by_id
                     if i in existing_by_id and _differs(existing_by_id[i], proposed_by_id[i]))
    removed = sorted(i for i in existing_by_id if i not in proposed_by_id)
    return {"added": added, "changed": changed, "removed": removed}


def _effort_delta(reg: Registry, meta: dict, payload: str) -> list[dict]:
    """Changes a `kind: graph` candidate would make to an effort, per effort:
    [{id, status: [old, new], evaluation: [old, new]}] for each effort whose status or
    evaluation differs from the current graph, plus `goals: [[old texts], [new texts]]` and
    `rehomed: [doc id, …]` when its goal state differs — the documents whose goal the candidate
    removes, which return to the Work item on accept. Scoped to `efforts_touched` when the
    candidate records it — the fragment carries every effort, and only touched ones are merged.
    [] for a non-graph or unparsable candidate."""
    if meta.get("kind") != "graph":
        return []
    slug = meta.get("project") or ""
    from . import graph as graphmod
    try:
        _name, _desc, docs, efforts = graphmod.parse_fragment(payload, slug)
    except graphmod.GraphError:
        return []
    touched = meta.get("efforts_touched")
    existing_pg = reg.graphs.get(slug)
    existing = {e.id: e for e in (existing_pg.efforts if existing_pg else [])}
    moved = {d.drive_id for d in docs} | {str(r) for r in (meta.get("removals") or [])}

    def texts(e) -> list[str]:
        return [t for _k, t in e.goals] if e.goals else ([e.goal] if e.goal else [])

    out = []
    for e in sorted(efforts, key=lambda e: e.id):
        if touched is not None and e.id not in touched:
            continue
        prior = existing.get(e.id)
        old = (prior.status, prior.evaluation) if prior else ("", "")
        entry = {"id": e.id, "status": [old[0], e.status], "evaluation": [old[1], e.evaluation]}
        old_goals = texts(prior) if prior else []
        if old_goals != texts(e) or (prior.goals if prior else ()) != e.goals:
            gone = set(prior.goal_iris if prior else ()) - set(e.goal_iris)
            entry["goals"] = [old_goals, texts(e)]
            entry["rehomed"] = sorted(
                d.drive_id for d in (existing_pg.documents if existing_pg else [])
                if d.is_part_of in gone and d.drive_id not in moved)
        if old != (e.status, e.evaluation) or "goals" in entry:
            out.append(entry)
    return out


def _bodies(reg: Registry, meta: dict, payload: str) -> tuple[str, str, bool, str]:
    """(current_registry_text, proposed_text, acceptable, note) for one candidate —
    derived exactly as accept would route it, so the diff shows what accept would do."""
    if meta.get("kind") == "graph":
        # a knowledge-graph mapping: the diff is current vs. merged canonical JSON-LD
        from . import graph as graphmod
        slug = meta.get("project") or ""
        if slug not in reg.projects:
            return "", payload, False, f"unknown project {slug!r} for graph candidate"
        try:
            merged = _merged_graph(reg, slug, payload, meta.get("removals"),
                                   meta.get("effort_removals"), meta.get("efforts_touched"))
        except graphmod.GraphError as e:
            return "", payload, False, f"invalid graph fragment: {e}"
        current = (graphmod.canonical_jsonld(reg.graphs[slug])
                   if slug in reg.graphs else "")
        return current, graphmod.canonical_jsonld(merged), True, ""
    if meta.get("kind") == "project":
        # a project-manifest edit: the payload IS the full replacement YAML (built by
        # propose_project_edit, already re-validated at propose time) — diff whole-file,
        # same shape as a verbatim skill/prompt edit, but never routed through the
        # Markdown-only checks below (a manifest is YAML, not prose).
        rp = meta.get("registry_path") or ""
        if not rp:
            return "", payload, False, "no registry route for a project candidate"
        dest = reg.root / "registry" / rp
        current = dest.read_text(encoding="utf-8") if dest.is_file() else ""
        return current, payload, True, _identity_note(reg, meta.get("project") or "", payload)
    if meta.get("kind") == "machine":
        # a machine-profile curation edit: the payload IS the full replacement YAML (built
        # by propose_machine_curation) — diffed whole-file, never prose-routed. CRs are
        # dropped for display only: a CRLF profile must not read as all-lines-changed.
        rp = meta.get("registry_path") or ""
        if not rp:
            return "", payload, False, "no registry route for a machine candidate"
        dest = reg.root / "registry" / rp
        current = (dest.read_bytes().decode("utf-8").replace("\r\n", "\n")
                   if dest.is_file() else "")
        return current, payload, True, ""
    if meta.get("sections"):
        cur = [(s["source"], reg.partials[s["source"]].body)
               for s in meta["sections"] if s["source"] in reg.partials]
        return (render.plain_document(cur) if cur else ""), payload, True, ""
    rp = meta.get("registry_path") or ""
    clean = PurePosixPath(rp.replace("\\", "/"))
    is_target = clean.parts[:2] == ("local", "targets")
    is_identity = clean.parts[:2] == ("local", "identity")
    if meta.get("verbatim") or meta.get("kind") == "new" or is_target or is_identity:
        # a structured metadata edit (propose_meta_edit) or new/target/identity file:
        # the payload IS the full file (frontmatter + body) — diff and write it whole,
        # never strip frontmatter first.
        if not rp:
            return "", payload, False, "no registry route for a verbatim candidate"
        if clean.is_absolute() or ".." in clean.parts:
            return "", payload, False, f"path traversal refused: {rp!r} resolves outside its allowed directory"
        real = _real_registry_rel(reg, rp)
        dest = reg.root / "registry" / real
        note = meta.get("note")
        if not dest.is_file():
            return "", payload, True, note or "new file — accept creates it verbatim"
        return dest.read_text(encoding="utf-8"), payload, True, note or ""
    rp = meta.get("registry_path") or ""
    planned = _planned_output(reg, meta.get("deploy_path", ""))
    if planned is not None and planned.kind != "text":
        # a captured config/artifact (e.g. a pre-cutover mcp_config.json): its
        # canonical source is connections/, never a registry prose file
        return "", payload, False, (
            "generated config — not registry prose. If the edit is wanted, apply it to "
            "the canonical source (connections/servers.yaml) and redeploy; then reject.")
    if not rp:
        return "", payload, False, (
            "no registry route — generated config or unrouted content. Review it, fix "
            "the canonical source if warranted, then reject.")
    sources = meta.get("sources")
    if sources is None and planned is not None:
        sources = planned.sources
    if sources is not None and len(sources) > 1:
        cur = [(s, reg.partials[s].body) for s in sources if s in reg.partials]
        return (render.plain_document(cur) if cur else ""), payload, False, (
            "multi-source document captured without a per-section base — route the "
            "edit into its partial(s) by hand, then reject this candidate.")
    if not rp.endswith(".md"):
        # invariant: prose stays prose — only Markdown routes mechanically; YAML
        # (manifests, servers) is structural and gets merged by hand
        return "", payload, False, (
            f"registry path {rp!r} is not Markdown prose — apply it by hand if "
            "warranted, then reject.")
    proposed = (render.strip_frontmatter(payload)
                if rp.endswith("SKILL.md") else payload)
    if rp in reg.partials:
        return reg.partials[rp].body, proposed, True, ""
    skill = next((s for s in reg.skills.values() if s.rel == rp), None)
    if skill is not None:
        return skill.body, proposed, True, ""
    prompt = next((p for p in reg.prompts.values() if p.rel == rp), None)
    if prompt is not None:
        return prompt.body, proposed, True, ""
    agent = next((a for a in reg.agents.values() if a.rel == rp), None)
    if agent is not None:
        return agent.body, proposed, True, ""
    dest = reg.root / "registry" / rp
    if dest.is_file():
        return render.strip_frontmatter(dest.read_text(encoding="utf-8")), proposed, True, ""
    return "", payload, True, "new file — accept creates it verbatim"


def _planned_output(reg: Registry, deploy_path: str):
    """The output currently planned at deploy_path, if any — the fallback context for
    candidates captured before meta recorded `sources`."""
    if not deploy_path:
        return None
    for machine in reg.machines:
        for o in plan_machine(reg, machine):
            if o.deploy_path == deploy_path:
                return o
    return None


def _current_source_text(reg: Registry, meta: dict) -> str | None:
    """Current on-disk text for a drift/verbatim candidate's registry_path — the same
    routing _bodies() diffs against, factored out so propose_edit/propose_meta_edit can
    snapshot a `registry_base_hash` at capture time and _stale() can detect drift
    against it later. None when there's no current file yet (a new-file candidate)."""
    rp = meta.get("registry_path") or ""
    if not rp:
        return None
    if meta.get("kind") == "machine":
        # raw bytes, exactly as on disk: a YAML profile may open with a `---` document
        # marker that strip_frontmatter would mistake for frontmatter, and a CRLF file
        # must hash as it is (never as Python's newline-translated read)
        dest = reg.root / "registry" / rp
        return dest.read_bytes().decode("utf-8") if dest.is_file() else None
    if meta.get("verbatim"):
        real = _real_registry_rel(reg, rp)
        dest = reg.root / "registry" / real
        return dest.read_text(encoding="utf-8") if dest.is_file() else None
    if rp in reg.partials:
        return reg.partials[rp].body
    skill = next((s for s in reg.skills.values() if s.rel == rp), None)
    if skill is not None:
        return skill.body
    prompt = next((p for p in reg.prompts.values() if p.rel == rp), None)
    if prompt is not None:
        return prompt.body
    agent = next((a for a in reg.agents.values() if a.rel == rp), None)
    if agent is not None:
        return agent.body
    dest = reg.root / "registry" / rp
    return (render.strip_frontmatter(dest.read_text(encoding="utf-8"))
            if dest.is_file() else None)


def _stale(reg: Registry, meta: dict) -> bool | None:
    """Has the registry moved since this candidate was captured? None = unknowable
    (no base recorded, or the deployed render flavor can't be reconstructed here)."""
    if meta.get("sections"):
        recorded = [(s["source"], s["text"]) for s in meta["sections"]]
        # A partial split around a generated region contributes several regions; compare
        # it ONCE against its regions rejoined in document order, or each fragment would
        # read as a mismatch against the whole partial body and report permanent staleness.
        for src in dict.fromkeys(s for s, _ in recorded):
            if render.is_generated_source(src):
                continue   # machine-owned — regenerated every deploy, never a staleness signal
            p = reg.partials.get(src)
            if p is None:
                return True
            text = render.rejoin_regions(recorded, src)
            # that text is the EXPANDED form recorded at deploy (planner runs the
            # personalization pass before it lands in the lockfile/meta); `p.body` is
            # always the placeholder form. Fold it back through this partial's own tokens
            # before comparing, or every personalized partial would show as permanently
            # stale regardless of whether it actually changed.
            reversed_text = render.reverse_expand_placeholders(reg, p.body, text.strip("\n"))
            if p.body != reversed_text:
                return True
        return False
    registry_base_hash = meta.get("registry_base_hash") or ""
    if registry_base_hash:
        # console-authored candidates (propose_edit / propose_meta_edit) record the
        # exact current text at propose time — a file that vanished since counts as
        # drift too (accept would otherwise silently recreate it from stale content).
        current = _current_source_text(reg, meta)
        if current is None:
            return True
        if sha256(current.encode("utf-8")) != registry_base_hash:
            return True
        # A replacement supporting-file set is checked against the files as they are on
        # disk now, not the registry loaded at startup.
        resources_base = meta.get("resources_base_hash") or ""
        if resources_base:
            skill_md = reg.root / "registry" / _real_registry_rel(reg, meta.get("registry_path") or "")
            return _disk_resources_hash(skill_md) != resources_base
        return False
    base_hash = meta.get("base_hash") or ""
    if not base_hash:
        return None
    rp = meta.get("registry_path") or ""
    tool = (meta.get("source") or {}).get("tool") or ""
    try:
        if rp.endswith("SKILL.md"):
            skill = next((s for s in reg.skills.values() if s.rel == rp), None)
            if skill is None:
                return None
            return sha256(render.render_skill(skill, tool).encode("utf-8")) != base_hash
        if rp in reg.partials:
            doc = render.plain_document([(rp, reg.partials[rp].body)])
            return sha256(doc.encode("utf-8")) != base_hash
    except (ValueError, KeyError):
        return None
    return None


def _diff_rows(current: str, proposed: str) -> list[dict]:
    """Side-by-side line rows: {t: eq|chg|del|ins, l: str|None, r: str|None}.
    Plain data for the client to render — no HTML generated server-side."""
    a = current.rstrip("\n").split("\n") if current else []
    b = proposed.rstrip("\n").split("\n") if proposed else []
    rows: list[dict] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            rows.extend({"t": "eq", "l": a[i1 + k], "r": b[j1 + k]}
                        for k in range(i2 - i1))
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            left = a[i1 + k] if i1 + k < i2 else None
            right = b[j1 + k] if j1 + k < j2 else None
            t = "chg" if left is not None and right is not None else \
                ("del" if right is None else "ins")
            rows.append({"t": t, "l": left, "r": right})
    return rows


# ── decisions ────────────────────────────────────────────────────────────────
def decide(reg: Registry, candidate_id: str, decision: str, reason: str = "",
          force: bool = False) -> dict:
    """Accept (route into the registry) or reject a candidate. Either way the folder
    is removed and one line lands in inbox/decisions.jsonl.

    An accept whose candidate has drifted (_stale() is True — the registry moved since
    capture) is refused unless `force` is set: the client-side disabled-Accept-button
    was cosmetic only (the client can't be trusted to enforce this), so the gate lives
    here too. `force` still routes through the full accept path below — same
    revalidation, same decisions.jsonl entry — it only skips the staleness refusal."""
    if decision not in ("accept", "reject"):
        return {"ok": False, "error": f"unknown decision {decision!r}"}
    inbox = loader.inbox_dir(reg).resolve()
    if any(sep in candidate_id for sep in ("/", "\\")) or candidate_id in ("", ".", ".."):
        return {"ok": False, "error": "invalid candidate id"}
    folder = inbox / candidate_id
    if not folder.is_dir() or not (folder / "meta.yaml").is_file():
        return {"ok": False, "error": f"unknown candidate {candidate_id!r}"}
    meta = yaml.safe_load((folder / "meta.yaml").read_text(encoding="utf-8")) or {}
    changed: list[str] = []
    warnings: list[str] = []
    if decision == "accept":
        payload_file = next((f for f in sorted(folder.iterdir())
                             if f.is_file() and f.name != "meta.yaml"), None)
        payload = (payload_file.read_text(encoding="utf-8", errors="replace")
                   if payload_file else "")
        _cur, _prop, acceptable, note = _bodies(reg, meta, payload)
        if not acceptable:
            return {"ok": False, "error": note}
        # staleness is only meaningful once the candidate is otherwise acceptable — a
        # boundary-straddling or unroutable candidate should surface ITS specific error,
        # not a generic "moved" one that would mask it.
        if _stale(reg, meta) and not force:
            return {"ok": False, "stale": True,
                    "error": "registry moved since this candidate was captured — "
                             "review the diff, then re-propose or force accept"}
        if meta.get("kind") == "graph":
            # a knowledge-graph mapping upserts into registry/graph/, not prose routing
            changed, err = _apply_graph_candidate(reg, meta, payload)
            if err:
                return {"ok": False, "error": err}
        elif meta.get("kind") == "project":
            # a project-manifest edit writes YAML verbatim, not prose routing
            changed, err = _apply_project_candidate(reg, meta, payload)
            if err:
                return {"ok": False, "error": err}
        elif meta.get("kind") == "machine":
            # a machine-profile curation edit writes YAML verbatim, not prose routing
            changed, err = _apply_machine_candidate(reg, meta, payload)
            if err:
                return {"ok": False, "error": err}
        else:
            rp = meta.get("registry_path") or ""
            clean = PurePosixPath(rp.replace("\\", "/"))
            is_target = clean.parts[:2] == ("local", "targets")
            is_identity = clean.parts[:2] == ("local", "identity")
            verbatim = bool(meta.get("verbatim")) or meta.get("kind") == "new" or is_target or is_identity
            if verbatim or is_target or is_identity or meta.get("kind") == "new" or ".." in clean.parts or clean.is_absolute():
                # the candidate sat on disk as untrusted text since propose — re-run the
                # same frontmatter/target/binding/path checks before it ever reaches route_into_registry's write.
                verr = _revalidate_verbatim(reg, meta, payload)
                if verr:
                    return {"ok": False, "error": verr}
            sections = ([(s["source"], s["text"]) for s in meta["sections"]]
                        if meta.get("sections") else None)
            changed, warnings, err = route_into_registry(
                reg, meta.get("registry_path") or "", payload, sections=sections,
                keep_frontmatter=verbatim)
            if err:
                return {"ok": False, "error": err}
            # sync supporting files (examples/, scripts/) alongside the skill — ONLY
            # when the candidate explicitly carries a resources block (R4: absent must
            # never touch existing files; an explicit empty set deletes them). Runs
            # regardless of whether `changed` is non-empty — a resources-only edit
            # (SKILL.md body/frontmatter untouched) must still sync its files.
            rp = meta.get("registry_path") or ""
            if rp.endswith("SKILL.md") and meta.get("resources_provided"):
                real = _real_registry_rel(reg, rp)
                _sync_skill_resources(reg.root / "registry" / real, folder)
    entry = {
        "id": candidate_id,
        "decision": decision,
        "registry_path": meta.get("registry_path") or "",
        "kind": meta.get("kind", ""),
        "source": meta.get("source") or {},
        "decided_at": _now(),
        "reason": reason,
        "changed": changed,
    }
    with (inbox / DECISIONS).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    shutil.rmtree(folder)
    return {"ok": True, "decision": decision, "changed": changed, "warnings": warnings}


# ── knowledge graph (kind: graph candidates — the one human-gated valve) ──────
def _graph_dir(reg: Registry, slug: str) -> str:
    """`graph` or `local/graph`, depending on whether the project lives in the overlay.
    A local project's graph MUST land under registry/local/graph/ — the loader reads core
    graphs only when no overlay projects exist, so a core write would never be loaded."""
    return "local/graph" if (reg.projects.get(slug) or {}).get("_is_local") else "graph"


def _graph_rel(reg: Registry, slug: str) -> str:
    """Registry-relative path of a project's graph file (e.g. `local/graph/apdict.jsonld`)."""
    return f"{_graph_dir(reg, slug)}/{slug}.jsonld"


def _graph_file(reg: Registry, slug: str) -> Path:
    return reg.root / "registry" / _graph_dir(reg, slug) / f"{slug}.jsonld"


def _merged_graph(reg: Registry, slug: str, fragment_text: str,
                  removals: list[str] | None = None,
                  effort_removals: list[str] | None = None,
                  efforts_touched: list[str] | None = None):
    """The project graph as it WOULD be after accepting this candidate: the existing
    graph (or a fresh one) with the fragment's documents and efforts upserted,
    `removals` dropped, and `effort_removals` removed (resetting their child docs to
    project root). Pure — writes nothing. Raises graph.GraphError on an invalid
    fragment or a missing-name new project. Effort removals are applied before effort
    and doc upserts so any re-parented docs in the fragment land cleanly.

    `efforts_touched` (from candidate meta) scopes the effort upserts: the fragment carries
    every effort as it stood at propose time, so upserting them all would let a stale
    candidate roll back an effort another candidate changed since (e.g. un-mark it Done).
    An untouched effort is still added when the base lacks it, so the fragment's documents
    keep a parent. None (a legacy candidate without the key) upserts every fragment effort.
    The merged completion state is re-validated, so an accept can never land a dangling
    evaluation reference."""
    from . import graph as graphmod
    name, desc, docs, efforts = graphmod.parse_fragment(fragment_text, slug)
    path = _graph_file(reg, slug)
    if slug in reg.graphs:
        base = reg.graphs[slug]
    elif path.is_file():
        base = graphmod.load_project_graph(path)
    else:
        pname = name or (reg.projects.get(slug) or {}).get("name")
        if not pname:
            raise graphmod.GraphError(
                f"no graph yet for {slug!r} and the fragment has no Project node — include "
                f"the Project node or seed registry/graph/{slug}.jsonld first")
        base = graphmod.ProjectGraph(slug=slug, name=pname, description=desc or "",
                                     documents=[], path=path)
    if name:
        base.name = name
    if desc:
        base.description = desc
    # effort removals first — resets child docs before any upserts land
    for eid in (effort_removals or []):
        eid = str(eid).strip()
        if eid:
            base = graphmod.remove_effort(base, eid)
    from dataclasses import replace as _dc_replace
    base_ids = {x.id for x in base.efforts}
    for e in efforts:
        if efforts_touched is not None and e.id not in efforts_touched and e.id in base_ids:
            continue
        # keep every parsed field (notably org_domain) — only normalise the parent IRI;
        # a positional reconstruction here would silently drop fields added later.
        base = graphmod.upsert_effort(base, _dc_replace(e, is_part_of=base.iri))
    for d in docs:
        base = graphmod.upsert_document(base, d)
    for rid in (removals or []):
        rid = str(rid).strip()
        if rid:
            base = graphmod.remove_document(base, rid)
    doc_ids = {d.drive_id for d in base.documents}
    for e in base.efforts:
        graphmod.check_effort_status(e, doc_ids, f"{slug}.jsonld")
    # Every document's parent must still exist: a stale candidate can move a document onto a goal
    # (or a Work item) that another accepted candidate has since removed, and the next compile
    # could not load that graph.
    parents = {""} | {e.iri for e in base.efforts} | {g for e in base.efforts for g in e.goal_iris}
    for d in base.documents:
        if d.is_part_of not in parents:
            raise graphmod.GraphError(
                f"document {d.name!r} would belong to {d.is_part_of}, which is not a Work item "
                f"or goal in {slug}.jsonld")
    base.path = path
    return base


def _apply_graph_candidate(reg: Registry, meta: dict, payload: str) -> tuple[list[str], str | None]:
    """Accept a graph candidate: upsert the fragment into registry/graph/<slug>.jsonld,
    written canonically. Returns (changed_paths, error).

    A doc dropped by `removals` is also auto-dismissed (moved to the Recovery list) so
    it stops resurfacing in Discovery just because it's no longer mapped — the staged
    snapshot that surfaced it originally is never pruned. Snapshotted from the graph
    BEFORE the merge (the fragment carries no metadata for a pure removal), and only
    once the write has actually succeeded."""
    from . import graph as graphmod
    from .io import write_text
    slug = meta.get("project") or ""
    if slug not in reg.projects:
        return [], f"unknown project {slug!r} for graph candidate"
    removals = [str(r) for r in (meta.get("removals") or [])]
    removed_docs = []
    if removals:
        existing = reg.graphs.get(slug)
        by_id = {d.drive_id: d for d in existing.documents} if existing else {}
        removed_docs = [
            {"id": rid, "name": by_id[rid].name, "dateModified": by_id[rid].date_modified,
             "webUrl": _doc_web_url(reg, slug, by_id[rid])}
            for rid in removals if rid in by_id]
    try:
        merged = _merged_graph(reg, slug, payload, meta.get("removals"),
                               meta.get("effort_removals"), meta.get("efforts_touched"))
        write_text(_graph_file(reg, slug), graphmod.canonical_jsonld(merged))
    except graphmod.GraphError as e:
        return [], f"invalid graph fragment: {e}"
    if removed_docs:
        dismiss_docs(reg, slug, removed_docs, source="removal")
    return [_graph_rel(reg, slug)], None


def _apply_project_candidate(reg: Registry, meta: dict, payload: str) -> tuple[list[str], str | None]:
    """Accept a `kind: project` candidate: re-validate the payload one more time (it sat
    on disk as untrusted text since propose — same posture as _revalidate_verbatim for
    skills/prompts) by loading it as YAML, overlaying it onto a scratch copy of the
    registry, and running loader._validate. Only then is it written verbatim to the
    project's manifest file. Returns (changed_paths, error)."""
    slug = meta.get("project") or ""
    if slug not in reg.projects:
        return [], f"unknown project {slug!r} for project candidate"
    rp = meta.get("registry_path") or ""
    if not rp:
        return [], "no registry route for a project candidate"
    try:
        updated = yaml.safe_load(payload) or {}
    except yaml.YAMLError as e:
        return [], f"invalid project manifest YAML: {e}"
    if not isinstance(updated, dict):
        return [], "project manifest must be a mapping"
    from .io import write_text
    error = _project_trial_error(reg, slug, updated)
    if error:
        return [], error
    dest = reg.root / "registry" / rp
    new_text = payload.rstrip("\n") + "\n"
    if dest.is_file() and dest.read_text(encoding="utf-8") == new_text:
        return [], None
    write_text(dest, new_text)
    return [rp], None


def _overlay_machine_file(reg: Registry, name: str) -> Path | None:
    """The `registry/local/machines/*.yaml` file whose `name:` is `name`, or None when the
    machine has no overlay profile (a core example, or one that does not exist). The loader
    keys machines by their `name:` value and records neither file nor layer, so this scans
    instead of assuming `<name>.yaml` — the file name matching is a habit, not a rule."""
    folder = reg.root / "registry" / loader.LOCAL_OVERLAY / "machines"
    if not folder.is_dir():
        return None
    for f in sorted(folder.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(data, dict) and data.get("name") == name:
            return f
    return None


def _machine_skills_block(raw) -> tuple[dict | None, str | None]:
    """Normalize + shape-check a curation block `{<target>: {include?: [..], exclude?: [..]}}`.
    Empty exclude lists and empty target blocks are dropped (an absent key IS "no curation");
    names and targets are validated against the registry by loader._validate, not here."""
    if not isinstance(raw, dict):
        return None, "skills must be a mapping of target -> {include?, exclude?}"
    out: dict[str, dict] = {}
    for target, curation in raw.items():
        if not isinstance(curation, dict):
            return None, f"skills.{target} must be a mapping ({{include: [...]}} or {{exclude: [...]}})"
        unknown = set(curation) - {"include", "exclude"}
        if unknown:
            return None, f"skills.{target}: unknown key(s) {sorted(unknown)}"
        block: dict[str, list[str]] = {}
        for key in ("include", "exclude"):
            if key not in curation:
                continue
            lst = curation[key]
            if not isinstance(lst, list) or not all(isinstance(n, str) for n in lst):
                return None, f"skills.{target}.{key} must be a list of skill names"
            # an EMPTY include list is a real answer — "deploy nothing here" — and must
            # survive; an empty exclude list says nothing, so it is dropped
            if lst or key == "include":
                block[key] = [n.strip() for n in lst if n.strip()]
        if block:
            out[str(target)] = block
    return out, None


def _curated_profile_text(raw_text: str, skills_block: dict) -> str:
    """The profile's text with its `skills:` block replaced, everything else untouched —
    comments, quoting, key order — via ruamel's round trip (commands._ruamel). LF in, LF out:
    the caller restores the file's own line ending."""
    import io as _io
    doc = commands._ruamel.load(raw_text)
    if skills_block:
        doc["skills"] = skills_block
    elif "skills" in doc:
        del doc["skills"]
    out = _io.StringIO()
    commands._ruamel.dump(doc, out)
    return out.getvalue()


def propose_machine_curation(reg: Registry, machine: str, skills_block: dict,
                             reason: str = "") -> dict:
    """Propose a machine profile's per-target skill curation (`skills:`) as a `kind: machine`
    inbox candidate carrying the FULL replacement profile. Only `registry/local/machines/`
    profiles are editable here; a machine with none (a shipped example) is refused. Every
    other line of the profile is preserved. Re-validated against a scratch copy of the whole
    registry before it reaches the inbox (and again at accept) — that is also what refuses
    curation on a manual target (claude-app) and on unknown skills or targets.
    Returns {ok, id, registry_path} or {ok: False, error}."""
    if machine not in reg.machines:
        return {"ok": False, "error": f"unknown machine {machine!r}"}
    dest = _overlay_machine_file(reg, machine)
    if dest is None:
        return {"ok": False, "error": f"machine {machine!r} has no profile under "
                                      "registry/local/machines/ — only overlay profiles are "
                                      "editable from the console"}
    block, err = _machine_skills_block(skills_block)
    if err:
        return {"ok": False, "error": err}
    raw = dest.read_bytes().decode("utf-8")
    eol = "\r\n" if "\r\n" in raw else "\n"
    try:
        payload = _curated_profile_text(raw.replace("\r\n", "\n"), block)
        parsed = yaml.safe_load(payload) or {}
    except Exception as e:     # ruamel raises its own family; any parse failure is a refusal
        return {"ok": False, "error": f"could not rewrite the profile: {e}"}
    if payload == raw.replace("\r\n", "\n"):
        return {"ok": False, "error": "no change — the profile already has this curation"}
    import copy
    trial = copy.deepcopy(reg)
    trial_machine = dict(reg.machines[machine])
    trial_machine.pop("skills", None)
    trial_machine.update(parsed)
    trial.machines[machine] = trial_machine
    try:
        loader._validate(trial)
    except loader.RegistryError as e:
        return {"ok": False, "error": str(e)}
    registry_path = dest.relative_to(reg.root / "registry").as_posix()
    meta = {
        "registry_path": registry_path,
        "kind": "machine",
        "machine": machine,
        "eol": "crlf" if eol == "\r\n" else "lf",
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",
        "deploy_path": "",
        "sources": [registry_path],
        "captured_at": _now(),
        "note": "machine skill curation edited in the operator console",
        "registry_base_hash": sha256(raw),
    }
    if reason:
        meta["reason"] = reason
    cid = _write_candidate(reg, f"machine-{machine}", meta, dest.name, payload)
    return {"ok": True, "id": cid, "registry_path": registry_path}


def _apply_machine_candidate(reg: Registry, meta: dict, payload: str) -> tuple[list[str], str | None]:
    """Accept a `kind: machine` candidate: re-parse and re-validate it (it sat on disk as
    untrusted text since propose), then write the profile verbatim in its own line ending.
    Returns `[registry_path]` as `changed` whenever it writes — that return value is what
    makes the HTTP handler reload the registry, so the Permissions view sees the new curation
    without a manual Reload from disk. Returns (changed_paths, error)."""
    machine = meta.get("machine") or ""
    if machine not in reg.machines:
        return [], f"unknown machine {machine!r} for machine candidate"
    rp = meta.get("registry_path") or ""
    clean = PurePosixPath(rp.replace("\\", "/"))
    if clean.parts[:2] != (loader.LOCAL_OVERLAY, "machines") or ".." in clean.parts:
        return [], f"machine candidates may only write registry/local/machines/: {rp!r}"
    try:
        parsed = yaml.safe_load(payload) or {}
    except yaml.YAMLError as e:
        return [], f"invalid machine profile YAML: {e}"
    if not isinstance(parsed, dict) or parsed.get("name") != machine:
        return [], "machine profile must be a mapping whose name: is this machine"
    import copy
    trial = copy.deepcopy(reg)
    trial_machine = dict(reg.machines[machine])
    trial_machine.pop("skills", None)
    trial_machine.update(parsed)
    trial.machines[machine] = trial_machine
    try:
        loader._validate(trial)
    except loader.RegistryError as e:
        return [], str(e)
    dest = reg.root / "registry" / rp
    eol = "\r\n" if meta.get("eol") == "crlf" else "\n"
    data = payload.replace("\r\n", "\n").replace("\n", eol).encode("utf-8")
    if dest.is_file() and dest.read_bytes() == data:
        return [], None
    dest.write_bytes(data)
    return [rp], None


def permissions_index(reg: Registry) -> dict:
    """The console's Permissions view (GET /api/permissions): for every real machine, what
    reaches it and why, for skills and agents. Reach and reason come from the deploy's own
    gates — `planner.skill_gate` (what `_selected_skills` filters on) and
    `loader.selected_agents` — so this view can never disagree with a deploy.

    Returns {machines, targets, skills, agents, skill_reach, agent_reach}; see each below.
    Only real machines appear (`commands.real_machines`: a shipped example is shown only on
    a registry that has no other), and no shipped example skill once the user has a skill of
    their own (`_stepped_aside_examples`)."""
    names = sorted(commands.real_machines(reg))
    aside, _ = _stepped_aside_examples(reg)
    listed = sorted((s for s in reg.skills.values() if s.name not in aside), key=lambda s: s.name)
    skill_targets = {t: spec["skills"] for t, spec in reg.targets.items()
                     if isinstance(spec, dict) and spec.get("skills")}
    machines, skill_reach, agent_reach = [], [], []
    for mname in names:
        m = reg.machines.get(mname) or {}
        editable = _overlay_machine_file(reg, mname) is not None
        stores = set(loader.document_stores(m.get("document_store")))
        machines.append({
            "name": mname,
            "targets": list(m.get("targets") or []),
            "document_stores": sorted(stores),
            "curation": m.get("skills") or {},
            "editable": editable,
        })
        for target in m.get("targets") or []:
            sk_spec = skill_targets.get(target)
            if sk_spec is None:
                continue
            target_stores = skill_stores(reg, m, target)
            manual = loader.is_manual_skill_target({"skills": sk_spec})
            curation = {} if manual else ((m.get("skills") or {}).get(target) or {})
            for skill in listed:
                if target not in skill.targets:
                    continue
                gate = skill_gate(skill, target, manual, curation, target_stores)
                blocked_by_connection = (skill.requires_server is not None
                                         and skill.requires_server not in target_stores)
                if target == "codex" and blocked_by_connection and skill.requires_server in stores:
                    gate = f"the {skill.requires_server} connection uses an unsupported Codex transport"
                note = ""
                if skill.scope == "project":
                    bound = sorted(slug for slug, proj in reg.projects.items()
                                   if skill.name in (proj.get("skills") or []))
                    if reg.targets[target].get("project_surface"):
                        note = ("Only in " + ", ".join(bound)) if bound \
                            else "Choose a project to install this skill"
                    elif manual:
                        note = "You choose which skills to upload manually"
                    else:
                        note = "This tool shares skills across all projects"
                skill_reach.append({
                    "machine": mname, "target": target, "skill": skill.name,
                    "reaches": gate is None,
                    "reason": gate or ("in this machine's skills: include list"
                                       if curation.get("include") is not None
                                       else f"targets {target}"),
                    "note": note,
                    "curatable": editable and not manual and not blocked_by_connection,
                })
        selected = set(loader.selected_agents(reg, m))
        mtargets = set(m.get("targets") or [])
        mag = m.get("agents") or {}
        for agent in sorted(reg.agents.values(), key=lambda a: a.name):
            if agent.name in selected:
                reason = "targets " + ", ".join(t for t in agent.targets if t in mtargets)
            elif not any(t in mtargets for t in agent.targets):
                reason = "targets none of this machine's targets"
            elif mag.get("include") is not None:
                reason = f"not in machines/{mname}.yaml agents: include list"
            else:
                reason = f"excluded by machines/{mname}.yaml agents:"
            agent_reach.append({"machine": mname, "agent": agent.name,
                                "reaches": agent.name in selected, "reason": reason})
    return {
        "machines": machines,
        "targets": [{"name": t,
                     "manual": loader.is_manual_skill_target({"skills": sp}),
                     "project_surface": bool(reg.targets[t].get("project_surface"))}
                    for t, sp in sorted(skill_targets.items())],
        "skills": [{"name": sk.name, "targets": list(sk.targets),
                    "requires_server": sk.requires_server, "scope": sk.scope,
                    "bound_projects": sorted(slug for slug, proj in reg.projects.items()
                                             if sk.name in (proj.get("skills") or []))}
                   for sk in listed],
        "agents": [{"name": a.name, "targets": list(a.targets), "skills": list(a.skills)}
                   for a in sorted(reg.agents.values(), key=lambda a: a.name)],
        "skill_reach": skill_reach,
        "agent_reach": agent_reach,
    }


def _graph_note(n_docs: int, n_removals: int,
                n_efforts: int = 0, n_effort_removals: int = 0) -> str:
    """Human-readable summary of a graph candidate for the inbox card."""
    parts = []
    if n_docs:
        parts.append(f"{n_docs} document mapping(s)")
    if n_removals:
        parts.append(f"{n_removals} removal(s)")
    if n_efforts:
        parts.append(f"{n_efforts} effort(s)")
    if n_effort_removals:
        parts.append(f"{n_effort_removals} effort removal(s)")
    return (" + ".join(parts) or "no changes") + " proposed in the operator console"


# Built from the loader's whitelist so the console accepts exactly the set the
# compiler deploys — one source of truth, never a second hand-kept list.
_RESOURCE_PATH_RE = re.compile(
    r"^(" + "|".join(loader._SKILL_RESOURCE_DIRS) + r")/[^/].*[^/]$")


def _write_resource_file(folder: Path, relpath: str, text: str) -> None:
    """Write one skill supporting file into a candidate folder, under one of the
    resource subdirectories the loader scans (loader._SKILL_RESOURCE_DIRS)."""
    relpath = str(relpath).replace("\\", "/").strip()
    if not _RESOURCE_PATH_RE.match(relpath) or ".." in PurePosixPath(relpath).parts:
        raise ValueError(f"invalid resource path {relpath!r} — must be under one of "
                         f"{'/, '.join(loader._SKILL_RESOURCE_DIRS)}/ (no '..')")
    dest = folder / relpath
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(str(text), encoding="utf-8", newline="\n")


def _candidate_resources(folder: Path) -> dict[str, str]:
    """Supporting files (loader._SKILL_RESOURCE_DIRS subdirectories) staged alongside a
    skill candidate's payload, for the console's Supporting Files panel. Empty if the
    candidate carries none."""
    out: dict[str, str] = {}
    for sub in loader._SKILL_RESOURCE_DIRS:
        subdir = folder / sub
        if not subdir.is_dir():
            continue
        for f in sorted(subdir.rglob("*")):
            if f.is_file():
                out[f.relative_to(folder).as_posix()] = f.read_text(
                    encoding="utf-8", errors="replace")
    return out


def _disk_resources(skill_md: Path) -> dict[str, str]:
    """The supporting files that sit beside `skill_md` ON DISK right now (the loader's
    resource subdirectories), as {posix path: text}. Reads the filesystem, never the loaded
    registry: a console that has been up while a file changed on disk must still see it."""
    out: dict[str, str] = {}
    for sub in loader._SKILL_RESOURCE_DIRS:
        subdir = skill_md.parent / sub
        if not subdir.is_dir():
            continue
        for f in sorted(subdir.rglob("*")):
            if f.is_file():
                out[f.relative_to(skill_md.parent).as_posix()] = f.read_text(
                    encoding="utf-8", errors="replace")
    return out


def _disk_resources_hash(skill_md: Path) -> str:
    """SHA-256 of a skill's on-disk supporting files — the stale-check base for a candidate
    that carries a replacement set (`_sync_skill_resources` replaces the directories
    wholesale on accept, so a file edited on disk meanwhile would be silently lost)."""
    blob = "".join(f"{path}\0{text}\0" for path, text in sorted(_disk_resources(skill_md).items()))
    return sha256(blob.encode("utf-8"))


def _resource_changes(reg: Registry, meta: dict, folder: Path) -> list[dict]:
    """Per-file diffs of a skill candidate's replacement supporting-file set against the
    files on disk: [{path, status: added|changed|removed, diff}], changed files only.
    Empty when the candidate carries no resources block."""
    rp = meta.get("registry_path") or ""
    if not (rp.endswith("SKILL.md") and meta.get("resources_provided")):
        return []
    disk = _disk_resources(reg.root / "registry" / _real_registry_rel(reg, rp))
    proposed = _candidate_resources(folder)
    out: list[dict] = []
    for path in sorted(set(disk) | set(proposed)):
        old, new = disk.get(path), proposed.get(path)
        if old == new:
            continue
        status = "added" if old is None else ("removed" if new is None else "changed")
        out.append({"path": path, "status": status,
                    "diff": _diff_rows(old or "", new or "")})
    return out


def _sync_skill_resources(dest_skill_md: Path, candidate_folder: Path) -> None:
    """Replace a skill's resource directories (loader._SKILL_RESOURCE_DIRS) with what
    the candidate carries. Only ever called when the candidate's meta marked
    `resources_provided` (R4: an absent resources block must never touch existing files)
    — an explicit empty set deletes the directories, a populated one replaces them
    wholesale."""
    dest_dir = dest_skill_md.parent
    for sub in loader._SKILL_RESOURCE_DIRS:
        existing = dest_dir / sub
        if existing.is_dir():
            shutil.rmtree(existing)
        src = candidate_folder / sub
        if src.is_dir():
            shutil.copytree(src, existing)


def _write_candidate(reg: Registry, slug: str, meta: dict, payload_filename: str,
                     payload_text: str, resources: dict[str, str] | None = None) -> str:
    """Create inbox/<ts>--console--<slug>[-N]/ with meta.yaml + one payload file (+ any
    resource files under examples/, scripts/). Shared by every propose_* function — the
    console never writes registry/ directly (invariant #3), it only ever adds a
    candidate here. Returns the folder name (candidate id)."""
    inbox = loader.inbox_dir(reg)
    inbox.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H%MZ")
    # mkdir() itself is the existence check — two concurrent requests (e.g. a
    # double-clicked Propose button) racing a separate exists()-then-mkdir() would
    # otherwise both pass the check and one loses with an uncaught FileExistsError,
    # which the server has no handler for: it drops the connection with no HTTP
    # response, surfacing to the browser as a bare "Failed to fetch".
    folder = inbox / f"{ts}--console--{slug}"
    n = 2
    while True:
        try:
            folder.mkdir()
            break
        except FileExistsError:
            folder = inbox / f"{ts}--console--{slug}-{n}"
            n += 1
    (folder / "meta.yaml").write_text(
        yaml.safe_dump(meta, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (folder / payload_filename).write_text(payload_text, encoding="utf-8")
    if resources is not None:
        for relpath, text in resources.items():
            _write_resource_file(folder, relpath, text)
    return folder.name


_DUP_META_KEYS = ("registry_path", "kind", "verbatim", "note", "reason", "registry_base_hash",
                  "resources_provided", "resources_base_hash")


def _identical_pending(reg: Registry, meta: dict, payload_filename: str, payload_text: str,
                       resources: dict[str, str] | None = None) -> str | None:
    """The id of a candidate still waiting in the inbox that says exactly what this one would (same
    file, same note and reason, same base, same text, same supporting files), else None. A second Save
    click, or a retried request, then answers with the candidate that is already there instead of filing
    a twin the owner has to decide again. A decided candidate's folder is gone, so only pending ones
    match; a candidate whose base or text differs in any way is never treated as a duplicate."""
    inbox = loader.inbox_dir(reg)
    if not inbox.is_dir():
        return None
    norm = lambda s: str(s).replace("\r\n", "\n")
    want_res = {k: norm(v) for k, v in (resources or {}).items()}
    for folder in sorted(inbox.iterdir()):
        mp, pp = folder / "meta.yaml", folder / payload_filename
        if not (folder.is_dir() and mp.is_file() and pp.is_file()):
            continue
        try:
            old = yaml.safe_load(mp.read_text(encoding="utf-8")) or {}
            same = (isinstance(old, dict)
                    and all(old.get(k) == meta.get(k) for k in _DUP_META_KEYS)
                    and norm(pp.read_text(encoding="utf-8")) == norm(payload_text)
                    and {k: norm(v) for k, v in _candidate_resources(folder).items()} == want_res)
        except (OSError, yaml.YAMLError):
            continue
        if same:
            return folder.name
    return None


def _effort_goals_from_payload(eid: str, prior, goal: str, goals) -> tuple[str, tuple, str]:
    """(goal, goals, error) for one effort of a graph proposal. `goals` is preserve-when-absent
    (a caller that never sends it, such as `graph --complete-effort`, keeps the Work item's
    goal list), so a `goal` text aimed at a multi-goal Work item without `goals` is refused
    rather than merged or dropped. A list of two or more entries carries its own texts, so a
    `goal` beside it is refused too; `goals: []` collapses to the single `goal` as sent."""
    if goals is None:
        if prior is not None and prior.goals:
            if goal:
                return "", (), (
                    f"effort {eid!r} has {len(prior.goals)} goals; pass goals: [] with goal "
                    f"to collapse to one goal, or pass goals: [...]")
            return "", prior.goals, ""
        return goal, (), ""
    if not isinstance(goals, list):
        return "", (), f"effort {eid!r}: goals must be a list of {{key, text}}"
    entries = []
    for g in goals:
        key = g.get("key") if isinstance(g, dict) else None
        text = g.get("text") if isinstance(g, dict) else None
        if isinstance(key, bool) or not isinstance(key, int) or key < 1:
            return "", (), f"effort {eid!r}: each goal needs an integer key of 1 or more"
        if not isinstance(text, str) or not text.strip():
            return "", (), f"effort {eid!r}: goal {key} needs text"
        entries.append((key, text.strip()))
    if len({k for k, _t in entries}) != len(entries):
        return "", (), f"effort {eid!r}: goal keys must be unique"
    entries.sort()
    if not entries:
        return goal, (), ""
    if len(entries) == 1:
        return entries[0][1], (), ""
    if goal:
        return "", (), f"effort {eid!r}: send goal: \"\" with a goal list"
    return "", tuple(entries), ""


def propose_graph_change(reg: Registry, slug: str, documents: list[dict],
                         removals: list[str] | None = None, reason: str = "",
                         efforts: list[dict] | None = None,
                         effort_removals: list[str] | None = None,
                         store: str = "") -> dict:
    """Save proposed document and effort mappings as a `kind: graph` inbox candidate.
    Writes only inbox/, never registry/ (invariant #3).

    `documents` is a list of {id, name, description, dateModified, parentId?} to
    upsert; `removals` is a list of document IDs to drop. `efforts` is a list of
    {id, name, description, orgDomain?, goal?, deliverables?, requirementsCoverage?} to
    upsert; `effort_removals` is a list of
    effort IDs to remove. A candidate may carry only removals (no upserts).
    `parentId` in a document dict is the effort ID (or "" / omitted for project root).

    `store` (optional) is the document_store server key this candidate's documents were
    enumerated from — a multi-store project's connect loop proposes ONE candidate per
    store, so every document in the batch shares it; a document dict may still carry its
    own `store` key to override (e.g. a hand-curated console edit). Recorded on the
    candidate's meta so the review UI can label which store it's for. IDs are store-native
    (a document is identified by its connector-provided ID alone), so a store-A candidate's
    documents can only ever carry store-A IDs — the upsert below (matched by drive_id) never
    touches a different store's nodes.

    The fragment always includes ALL current + proposed efforts so that document
    isPartOf links validate self-consistently. Returns {ok, id, registry_path} or
    {ok: False, error}."""
    from . import graph as graphmod
    if slug not in reg.projects:
        return {"ok": False, "error": f"unknown project {slug!r}"}

    # ── parse document dicts ──────────────────────────────────────────────────
    # An upsert replaces the whole node, so a caller that doesn't send `type`/`store`/`webUrl` (an
    # older console payload) must not wipe an existing annotation — preserve each from the
    # current graph when the key is absent.
    existing = {d.drive_id: d for d in (reg.graphs.get(slug).documents
                                        if reg.graphs.get(slug) else [])}
    docs = []
    for d in documents:
        try:
            parent_id = str(d.get("parentId", "")).strip()
            parent_iri = (graphmod.CREATIVE_WORK_NS + parent_id) if parent_id else ""
            did = str(d["id"]).strip()
            prior = existing.get(did)
            docs.append(graphmod.Document(
                drive_id=did, name=str(d["name"]).strip(),
                description=str(d.get("description", "")).strip(),
                date_modified=str(d["dateModified"]).strip(),
                is_part_of=parent_iri,
                keywords=str(d.get("keywords", "")).strip(),
                web_url=(str(d["webUrl"]).strip() if "webUrl" in d
                         else (prior.web_url if prior else "")),
                doc_type=(graphmod.friendly_doc_type(str(d["type"])) if "type" in d
                          else (prior.doc_type if prior else "")),
                store=(str(d["store"]).strip() if "store" in d
                      else (store or (prior.store if prior else "")))))
        except KeyError as e:
            return {"ok": False, "error": f"document missing required field {e}"}

    removals = [r for r in (str(x).strip() for x in (removals or [])) if r]
    effort_removals = [r for r in (str(x).strip() for x in (effort_removals or [])) if r]

    # A removal whose ID is also being upserted is contradictory — the upsert wins.
    upsert_ids = {d.drive_id for d in docs}
    removals = [r for r in removals if r not in upsert_ids]

    # ── build effective efforts for the fragment ──────────────────────────────
    # Start with existing efforts, apply proposed upserts, remove deleted ones.
    # This ensures the fragment is self-consistent so parse_fragment can validate it.
    existing_pg = reg.graphs.get(slug)
    proj_iri = graphmod.PROJECT_NS + slug
    effective_efforts: dict[str, graphmod.CreativeWork] = {
        e.id: e for e in (existing_pg.efforts if existing_pg else [])}
    for e_dict in (efforts or []):
        try:
            eid = str(e_dict["id"]).strip()
            prev_hidden = effective_efforts[eid].hidden if eid in effective_efforts else False
            hidden_val = bool(e_dict["hidden"]) if "hidden" in e_dict else prev_hidden
            prev_kw = effective_efforts[eid].keywords if eid in effective_efforts else ""
            kw_val = str(e_dict.get("keywords", prev_kw)).strip()
            # Completion state is preserve-when-absent too: a rename or visibility toggle
            # must never silently un-mark a Done effort. An explicit "" clears it.
            prev_status = effective_efforts[eid].status if eid in effective_efforts else ""
            status_val = (str(e_dict["status"] or "").strip() if "status" in e_dict
                          else prev_status)
            prev_eval = effective_efforts[eid].evaluation if eid in effective_efforts else ""
            eval_val = (str(e_dict["evaluation"] or "").strip() if "evaluation" in e_dict
                        else prev_eval)
            if status_val and status_val not in graphmod.KNOWN_STATUSES:
                return {"ok": False, "error": f"unknown status {status_val!r} for effort "
                                              f"{eid!r}; valid: "
                                              f"{', '.join(graphmod.KNOWN_STATUSES)} (or empty)"}
            goal_val, goals_val, goals_err = _effort_goals_from_payload(
                eid, effective_efforts.get(eid), str(e_dict.get("goal", "")).strip(),
                e_dict.get("goals"))
            if goals_err:
                return {"ok": False, "error": goals_err}
            effective_efforts[eid] = graphmod.CreativeWork(
                id=eid, name=str(e_dict["name"]).strip(),
                description=str(e_dict.get("description", "")).strip(),
                is_part_of=proj_iri,
                goal=goal_val,
                keywords=kw_val,
                hidden=hidden_val,
                status=status_val,
                evaluation=eval_val,
                goals=goals_val)
        except KeyError as ex:
            return {"ok": False, "error": f"effort missing required field {ex}"}
    for eid in effort_removals:
        effective_efforts.pop(eid, None)
    # Also remove from effort_removals any effort that is simultaneously being upserted.
    upsert_effort_ids = {str(e["id"]).strip() for e in (efforts or []) if "id" in e}
    effort_removals = [r for r in effort_removals if r not in upsert_effort_ids]

    if not docs and not removals and not efforts and not effort_removals:
        return {"ok": False, "error": "no documents to propose"}

    # Referential integrity for completion state, against the graph as it would stand after
    # this candidate: an evaluation needs status "done" and a document that still exists —
    # so removing an effort's Implemented Document needs its evaluation cleared alongside.
    effective_doc_ids = {d.drive_id for d in existing_pg.documents} if existing_pg else set()
    effective_doc_ids = (effective_doc_ids | upsert_ids) - set(removals)
    for e in effective_efforts.values():
        try:
            graphmod.check_effort_status(e, effective_doc_ids, "proposal")
        except graphmod.GraphError as ex:
            return {"ok": False, "error": str(ex)}

    name = (reg.projects[slug].get("name")) or slug
    desc = reg.graphs[slug].description if slug in reg.graphs else ""
    fragment = graphmod.canonical_jsonld(
        graphmod.ProjectGraph(slug=slug, name=name, description=desc,
                              documents=docs, efforts=list(effective_efforts.values())))
    try:
        graphmod.parse_fragment(fragment, slug)          # defensive: must round-trip
    except graphmod.GraphError as e:
        return {"ok": False, "error": f"invalid document(s) or effort(s): {e}"}
    graph_rel = _graph_rel(reg, slug)
    meta = {
        "registry_path": graph_rel,
        "kind": "graph",
        "project": slug,
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": _now(),
        "note": _graph_note(len(docs), len(removals),
                            len(efforts or []), len(effort_removals)),
    }
    if removals:
        meta["removals"] = removals
    # Only these efforts merge on accept (see _merged_graph) — the fragment carries all of them.
    meta["efforts_touched"] = sorted(upsert_effort_ids)
    if effort_removals:
        meta["effort_removals"] = effort_removals
    if reason:
        meta["reason"] = reason
    if store:
        meta["store"] = store
    cid = _write_candidate(reg, f"graph-{slug}", meta, "graph.jsonld", fragment)
    return {"ok": True, "id": cid, "registry_path": graph_rel}


# ── project manifest editing (the Projects view's Project panel) ─────────
def _project_manifest_fields(proj: dict) -> dict:
    """The persisted-YAML view of a project manifest — every key except the
    loader-computed `_is_local` tag (see loader._load_projects)."""
    return {k: v for k, v in proj.items() if not k.startswith("_")}


def _project_file(reg: Registry, slug: str) -> Path:
    """`registry/projects/<slug>.yaml` or `registry/local/projects/<slug>.yaml`,
    matching whichever layer the project's manifest currently loads from — mirrors
    `_graph_dir`'s core-vs-overlay routing for the same slug."""
    proj = reg.projects.get(slug) or {}
    sub = "local/projects" if proj.get("_is_local") else "projects"
    return reg.root / "registry" / sub / f"{slug}.yaml"


_PROJECT_EDITABLE_FIELDS = {"name", "description", "repo", "repo_notes",
                            "hidden", "document_store", "skills", "local_path", "identity"}

# shown under a ticked personal text in Edit properties and repeated in the proposal's note
PERSONAL_IDENTITY_WARNING = (
    "This text will be in the project's folder, and so will every change you make to it later. "
    "Anyone with the repo can read it.")


def _identity_fields(reg: Registry, proj: dict) -> dict:
    """A project's Identity choice as the Projects view draws it: `loader.identity_choice`, plus
    the line `compile` prints for each missing name and the warning for a personal text."""
    return {**loader.identity_choice(reg, proj),
            "warnings": {n: loader.missing_identity_warning(proj, n)
                         for n in loader.identity_choice(reg, proj)["missing"]},
            "personal_warning": PERSONAL_IDENTITY_WARNING}


def _identity_edit(reg: Registry, proj: dict, raw) -> tuple[list[str] | None, str | None]:
    """The `identity:` value an edit asks for, as `(value, error)`; a value of None means no key.

    None and the standard choice both remove the key, an empty list is a choice of its own, and
    a name without a file is kept only when the settings already hold it."""
    if raw is None:
        return None, None
    if not isinstance(raw, list) or not all(isinstance(n, str) and n.strip() for n in raw):
        return None, "identity must be a list of Identity file names"
    asked = loader.identity_choice(reg, {**proj, "identity": [n.strip() for n in raw]})
    unknown = sorted(set(asked["missing"]) - set(loader.identity_choice(reg, proj)["missing"]))
    if unknown:
        return None, f"unknown Identity text(s): {', '.join(unknown)}"
    ticked = [f for f in asked["files"] if f["on"]]
    by_title: dict[str, list[str]] = {}
    for f in sorted(ticked, key=lambda f: f["assistant"]):
        by_title.setdefault(f["title"], []).append(f["name"])
    for title, names in by_title.items():
        if len(names) > 1:
            return None, f"Pick one {title}: {' or '.join(names)}."
    value = [f["name"] for f in ticked] + asked["missing"]
    standard = loader.identity_choice(reg, {k: v for k, v in proj.items() if k != "identity"})
    if value == [f["name"] for f in standard["files"] if f["on"]]:
        return None, None
    return value, None


def _project_trial_error(reg: Registry, slug: str, updated: dict) -> str | None:
    """Why the registry would not work with `updated` as this project's settings, or None. Asked
    when an edit is proposed and again when it is accepted. A changed Identity choice also plans
    every PC (without secrets): one page that breaks the page rules stops a whole PC's deploy."""
    import copy
    proj = reg.projects[slug]
    trial = copy.deepcopy(reg)
    trial.projects[slug] = {**updated, "_is_local": proj.get("_is_local")}
    try:
        loader._validate(trial)
        if ("identity" in updated, updated.get("identity")) != ("identity" in proj, proj.get("identity")):
            for name in commands.real_machines(trial):
                if name not in trial.skipped_machines:
                    plan_machine(trial, name)
    except loader.RegistryError as e:
        return str(e)
    return None


def _identity_note(reg: Registry, slug: str, payload: str) -> str:
    """What accepting a project proposal changes in the project's Identity texts, or ""."""
    proj = reg.projects.get(slug)
    try:
        updated = yaml.safe_load(payload)
        before, after = (loader.identity_choice(reg, p) for p in (proj, updated))
    except (yaml.YAMLError, TypeError, AttributeError):
        return ""                             # not a manifest: Accept names what is wrong with it
    was = {f["name"]: f for f in before["files"] if f["on"]}
    now = {f["name"]: f for f in after["files"] if f["on"]}

    def label(f):
        return f["title"] + (f" ({f['reader']})" if f["reader"] else "")

    added = [f for n, f in now.items() if n not in was]
    left_out = [f for n, f in was.items() if n not in now]
    cleared = [n for n in before["missing"] if n not in after["missing"]]
    parts = []
    if added:
        parts.append(f"Identity texts added: {', '.join(map(label, added))}.")
    if left_out:
        parts.append(f"Identity texts left out: {', '.join(map(label, left_out))}.")
    if cleared:
        parts.append(f"Old names cleared: {', '.join(cleared)}.")
    parts += [f"{label(f)}: {PERSONAL_IDENTITY_WARNING}" for f in added if f["assistant"]]
    if added or left_out:
        parts.append("After you accept it, deploy on each PC.")
    return " ".join(parts)


def propose_project_edit(reg: Registry, slug: str, fields: dict,
                         reason: str = "") -> dict:
    """Propose an identity/repo edit to a project's manifest as a `kind: project` inbox
    candidate: `name`, `description`, `repo` (the full replacement URL list —
    a single URL collapses to a plain string, matching manifest convention), `repo_notes`
    (the full replacement basename -> description map), `skills` (the full replacement
    bound skills list), `identity` (the Identity files the project gets, see _identity_edit;
    a refusal about it carries `field: "identity"`). Anything not named in `fields` is left untouched — every other
    manifest key (local_path, context, agentic_tree, ...) passes through as-is, same
    "whitelist overlay" shape as propose_meta_edit for skills/prompts.

    The edited manifest is re-validated against a scratch copy of the whole registry
    (loader._validate) before it ever reaches the inbox — "reject early", not just at
    accept time, mirroring propose_meta_edit's pre-validation for skill/prompt frontmatter.
    Returns {ok, id, registry_path} or {ok: False, error}."""
    proj = reg.projects.get(slug)
    if proj is None:
        return {"ok": False, "error": f"unknown project {slug!r}"}
    fields = fields or {}
    unknown = set(fields) - _PROJECT_EDITABLE_FIELDS
    if unknown:
        return {"ok": False, "error": f"unknown or non-editable field(s) {sorted(unknown)}"}

    updated = _project_manifest_fields(proj)
    if "name" in fields:
        name = str(fields["name"]).strip()
        if not name:
            return {"ok": False, "error": "name must not be empty"}
        updated["name"] = name
    if "description" in fields:
        desc = str(fields["description"] or "").strip()
        if desc:
            updated["description"] = desc
        else:
            updated.pop("description", None)
    if "repo" in fields:
        raw = fields["repo"]
        if isinstance(raw, list):
            urls = [str(u).strip() for u in raw if str(u).strip()]
        elif isinstance(raw, str) and raw.strip():
            urls = [raw.strip()]
        else:
            urls = []
        if not urls:
            updated.pop("repo", None)
        elif len(urls) == 1:
            updated["repo"] = urls[0]
        else:
            updated["repo"] = urls
    if "default_deliverables" in fields:
        # An EMPTY list is a real answer — "this project inherits nothing" — and is deliberately
        # distinct from omitting the key, which inherits the registry-wide set. `is None` rather
        # than a falsy test is what keeps the two apart, here and in the resolver.
        raw_dd = fields["default_deliverables"]
        if raw_dd is None:
            updated.pop("default_deliverables", None)
        elif not isinstance(raw_dd, list):
            return {"ok": False, "error": "default_deliverables must be a list"}
        else:
            from . import graph as graphmod
            names = [str(n).strip() for n in raw_dd if str(n).strip()]
            bad = [n for n in names if n not in graphmod.KNOWN_DELIVERABLES]
            if bad:
                return {"ok": False,
                        "error": f"unknown default deliverable(s) {bad}; valid: "
                                 f"{', '.join(graphmod.KNOWN_DELIVERABLES)}"}
            updated["default_deliverables"] = list(graphmod.order_deliverables(names))
    if "hidden" in fields:
        # docs/README's "no side effect once you already answered" convention (mirrors
        # default_deliverables above): only a truthy value is stored, so an un-hidden
        # project's manifest reads exactly as it did before this field existed.
        if fields["hidden"]:
            updated["hidden"] = True
        else:
            updated.pop("hidden", None)
    if "repo_notes" in fields:
        raw_notes = fields["repo_notes"] or {}
        if not isinstance(raw_notes, dict):
            return {"ok": False, "error": "repo_notes must be a mapping"}
        notes = {str(k).strip(): str(v).strip() for k, v in raw_notes.items()
                if str(v).strip()}
        if notes:
            updated["repo_notes"] = notes
        else:
            updated.pop("repo_notes", None)
    if "document_store" in fields:
        raw_ds = fields["document_store"]
        if raw_ds is None or raw_ds == "" or raw_ds == "none":
            updated["document_store"] = "none"
        elif isinstance(raw_ds, str):
            updated["document_store"] = raw_ds.strip()
        elif isinstance(raw_ds, list):
            updated["document_store"] = [str(s).strip() for s in raw_ds if str(s).strip()]
        else:
            return {"ok": False, "error": "document_store must be a string or list of strings"}
    if "local_path" in fields:
        # one folder per machine; the manifest's whole map is replaced, an empty map removes the
        # key, and `context` (and every other key) passes through untouched. The trial
        # `loader._validate` below refuses a machine the registry does not know.
        raw_lp = fields["local_path"] or {}
        if not isinstance(raw_lp, dict):
            return {"ok": False, "error": "local_path must be a mapping of machine to folder"}
        folders = {str(k).strip(): str(v).strip() for k, v in raw_lp.items()}
        if any(not m or not f for m, f in folders.items()):
            return {"ok": False, "error": "local_path needs a machine and a folder on every row"}
        if folders:
            updated["local_path"] = folders
        else:
            updated.pop("local_path", None)
    if "skills" in fields:
        raw_skills = fields["skills"]
        if not isinstance(raw_skills, list):
            return {"ok": False, "error": "skills must be a list"}
        seen = set()
        deduped = []
        for s in raw_skills:
            item = str(s).strip()
            if item and item not in seen:
                seen.add(item)
                deduped.append(item)
        if deduped:
            updated["skills"] = deduped
        else:
            updated.pop("skills", None)

    if "identity" in fields:
        # sent only when the owner changed a tick, so an unrelated edit never makes a choice
        value, error = _identity_edit(reg, proj, fields["identity"])
        if error:
            return {"ok": False, "error": error, "field": "identity"}
        if value is None:
            updated.pop("identity", None)
        else:
            updated["identity"] = value

    error = _project_trial_error(reg, slug, updated)
    if error:
        # the same edit without its Identity change tells whose error it is
        rest = {k: v for k, v in updated.items() if k != "identity"}
        if "identity" in proj:
            rest["identity"] = proj["identity"]
        about = "identity" in fields and rest != updated and not _project_trial_error(reg, slug, rest)
        return {"ok": False, "error": error, **({"field": "identity"} if about else {})}

    dest = _project_file(reg, slug)
    registry_path = str(dest.relative_to(reg.root / "registry")).replace("\\", "/")
    payload = yaml.safe_dump(updated, sort_keys=False, allow_unicode=True)
    meta = {
        "registry_path": registry_path,
        "kind": "project",
        "project": slug,
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",
        "deploy_path": "",
        "sources": [registry_path],
        "captured_at": _now(),
        "note": "project manifest edited in the operator console",
    }
    if dest.is_file():
        meta["registry_base_hash"] = sha256(dest.read_text(encoding="utf-8"))
    if reason:
        meta["reason"] = reason
    cid = _write_candidate(reg, f"project-{slug}", meta, f"{slug}.yaml", payload)
    return {"ok": True, "id": cid, "registry_path": registry_path}


def create_project(reg: Registry, slug: str, name: str = "", document_store: str = "",
                   create_context: bool = False, timeout: int = 30) -> dict:
    """Create a new project manifest in the overlay by delegating to the CLI:
    `python build/mitos.py project add <slug> [--name <name>] [--document-store <store>]
    [--context] [--root <root>]`. `create_context` also writes the project's context file from the
    shipped starter and binds it under `builder`; the CLI refuses, naming the file, when one exists.

    Invariant #11 holds by construction: this shells out to the separate `build/mitos.py`
    entrypoint. The reach lives in a child process, mirroring refresh_staging and
    peek_identity_effort.
    """
    slug = (slug or "").strip()
    if not slug or not all(c.isalnum() or c in "-_" for c in slug):
        return {"ok": False, "error": f"invalid slug {slug!r} — use letters, digits, '-' or '_'"}

    cmd = [sys.executable, str(Path(__file__).resolve().parents[1] / "mitos.py"),
           "project", "add", slug,
           "--document-store", (document_store or "none").strip()]
    if name and name.strip():
        cmd.extend(["--name", name.strip()])
    if create_context:
        cmd.append("--context")
    if reg.root:
        cmd.extend(["--root", str(reg.root)])

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(reg.root if reg.root else Path(__file__).resolve().parents[2]),
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"ok": False, "error": f"project creation failed: {e}"}

    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        if err.startswith("error: "):
            err = err[len("error: "):]
        return {"ok": False, "error": err}

    return {"ok": True, "slug": slug}


# ── delete a project (all of it or nothing) ───────────────────────────────────
class _Blocked(Exception):
    """A file the delete could not remove. `str()` is what the owner reads."""

    def __init__(self, path: Path):
        super().__init__(f"Mitos could not remove {path.name}. Close any program that has it open, "
                         f"then press Delete again.")
        self.name = path.name


def _logical(rel: str) -> str:
    """A registry path as captures and the deploy record spell it: without `registry/` or `local/`."""
    return _partial_logical(str(rel).replace("\\", "/").split("registry/", 1)[-1])


def _own_context(reg: Registry, slug: str) -> str:
    """The project's context file (logical name) when it lies in the overlay and no other project
    names it, else ""."""
    named = {s: {_logical(p) for p in (proj.get("context") or {}).values()}
             for s, proj in reg.projects.items()}
    for rel in sorted(named[slug]):
        partial = reg.partials.get(rel)
        if (partial and partial.rel.startswith(f"{loader.LOCAL_OVERLAY}/")
                and not any(rel in names for s, names in named.items() if s != slug)):
            return rel
    return ""


def _proposals_of(reg: Registry, slug: str, files: set[str]) -> list[Path]:
    """The inbox folders about project `slug`, whose collected `files` are logical names: a proposal
    that names the project, one that would write a collected file, and a capture of a page deployed
    into the project's folder (also when that page edits a shared Identity text)."""
    inbox, out = loader.inbox_dir(reg), []
    if not inbox.is_dir():
        return out
    for folder in sorted(p for p in inbox.iterdir() if (p / "meta.yaml").is_file()):
        try:
            meta = yaml.safe_load((folder / "meta.yaml").read_text(encoding="utf-8"))
        except (OSError, ValueError, yaml.YAMLError):
            continue
        if not isinstance(meta, dict):
            continue
        source = meta.get("source")
        machine = str(source.get("machine", "")) if isinstance(source, dict) else ""
        named = {_logical(p) for p in [meta.get("registry_path") or "", *(meta.get("sources") or [])]}
        if (meta.get("project") == slug or named & files
                or commands.project_of_path(reg, machine, meta.get("deploy_path") or "") == slug):
            out.append(folder)
    return out


def _append_decision(inbox: Path, entry: dict) -> None:
    """Add one line to the decision log and never change an earlier byte: a log without a line break
    at its end gets one first, and a line that was only half written is cut off again."""
    log = inbox / DECISIONS
    before = log.stat().st_size if log.is_file() else None
    line = (json.dumps(entry, ensure_ascii=False) + os.linesep).encode("utf-8")
    try:
        with log.open("ab+") as f:
            if before:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    line = os.linesep.encode() + line
            f.write(line)
    except OSError:
        with contextlib.suppress(OSError):
            if before is None:
                log.unlink(missing_ok=True)
            else:
                os.truncate(log, before)
        raise


def delete_project(reg: Registry, slug: str, typed_name: str) -> dict:
    """Remove a project from the overlay: its waiting proposals, staged and dismissed lists, graph
    (Work items, goals, document list), settings and context file. All of it goes or nothing does.

    Never touched: the project's folder and what Mitos deployed there, repos, documents, bound
    skills, the shared `unassigned` lists, other projects, shipped files.

    The order keeps the registry loadable after every step: a graph without its settings, or
    settings without their context file, stop every load. On any failure each removed file is
    written back with the bytes it had. Returns `{ok, reg, changed}` with the registry as it is on
    disk now, or `{ok: False, error, files}` where `files` names the file that blocked it (and
    `tried` tells a delete that was undone from one that was refused)."""
    def refuse(error: str) -> dict:
        return {"ok": False, "error": error, "files": []}

    proj = reg.projects.get(slug)
    if proj is None:
        return refuse(f"unknown project {slug!r}")
    name = str(proj.get("name") or slug)
    if proj.get("_ships"):
        return refuse(f"{name} comes with Mitos. You can hide it instead.")
    if typed_name != name:
        return refuse(f"This does not match {name}.")
    base = reg.root / "registry"
    settings = base / "local" / "projects" / f"{slug}.yaml"
    try:
        at_home = (yaml.safe_load(settings.read_text(encoding="utf-8")) or {}).get("slug") == slug
    except (OSError, ValueError, AttributeError, yaml.YAMLError):
        at_home = False
    if not at_home:
        return refuse(f"The settings file of {name} must be registry/local/projects/{slug}.yaml. "
                      f"Rename it, then press Delete again.")

    # what goes, in the order it goes
    inbox, context = loader.inbox_dir(reg), _own_context(reg, slug)
    owned = {f"graph/{slug}.jsonld", f"projects/{slug}.yaml"} | ({context} if context else set())
    proposals = _proposals_of(reg, slug, owned)
    paths = [f for folder in proposals for f in sorted(folder.rglob("*")) if f.is_file()]
    lists = [] if slug == "unassigned" else [inbox / "staging" / f"{slug}{end}" for end in (".json", ".dismissed.json")]
    paths += [f for f in (*lists, base / "local" / "graph" / f"{slug}.jsonld", settings,
                          *([base / "local" / context] if context else [])) if f.is_file()]
    folders = [d for folder in proposals
               for d in [*sorted((p for p in folder.rglob("*") if p.is_dir()), reverse=True), folder]]
    changed = [p.relative_to(base).as_posix() for p in paths]

    kept: dict[Path, tuple[bytes, int]] = {}
    gone: list[Path] = []
    try:
        for p in paths:
            try:
                kept[p] = (p.read_bytes(), p.stat().st_mode)
            except OSError:
                raise _Blocked(p) from None
        n = sum(1 for p in paths if any(p.is_relative_to(f) for f in proposals))
        for p, remove in ([(p, p.unlink) for p in paths[:n]] + [(d, d.rmdir) for d in folders]
                          + [(p, p.unlink) for p in paths[n:]]):
            try:
                remove()
            except OSError:
                raise _Blocked(p) from None
            gone.append(p)
        after = loader.load(reg.root)
        inbox.mkdir(parents=True, exist_ok=True)
        try:
            _append_decision(inbox, {
                "id": f"{_dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H%MZ')}--console--{slug}",
                "decision": "delete", "registry_path": f"local/projects/{slug}.yaml", "kind": "project",
                "source": {"machine": socket.gethostname() or "console", "tool": "console"},
                "decided_at": _now(), "reason": "", "changed": changed,
                "project": slug, "name": name, "local_path": dict(proj.get("local_path") or {}),
                "context": context})
        except OSError as e:
            raise RuntimeError(f"Mitos could not write {DECISIONS}: {e.strerror or e}.") from None
    except Exception as e:
        lost = _put_back(gone, kept)
        error = str(e) or type(e).__name__
        if lost:
            error += (f" Mitos could not put these files back: {', '.join(lost)}. Restore them from the "
                      f"overlay's git history.")
        return {"ok": False, "error": error, "files": [e.name] if isinstance(e, _Blocked) else [],
                "tried": True}
    return {"ok": True, "reg": after, "name": name, "changed": changed}


def _put_back(gone: list[Path], kept: dict[Path, tuple[bytes, int]]) -> list[str]:
    """Write every removed file back with the bytes it had; the names of those that would not go."""
    lost = []
    for p in reversed(gone):
        try:
            if p in kept:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(kept[p][0])
                p.chmod(kept[p][1])
            else:
                p.mkdir(parents=True, exist_ok=True)
        except OSError:
            lost.append(p.name)
    return lost


def _files_left_behind(reg: Registry, slug: str) -> dict:
    """The project's folder on this PC and the files Mitos wrote there that still exist, relative to
    it. Read from this PC's deploy record, which can hold more than one PC name; both are empty when
    no such folder exists here."""
    proj, lock = reg.projects.get(slug) or {}, lockfile.load(reg.root)
    folder, files = "", set()
    for machine in sorted(m for m in lock["machines"] if m in reg.machines):
        here = planner._local(reg, machine, proj)
        if not here or (folder and expand(here) != expand(folder)) or not expand(here).is_dir():
            continue
        folder = folder or here
        for path in lockfile.machine_files(lock, machine):
            if (commands.project_of_path(reg, machine, path) == slug and expand(path).is_file()
                    and expand(path).is_relative_to(expand(here))):
                files.add(expand(path).relative_to(expand(here)).as_posix())
    return {"folder": folder.replace("\\", "/"), "files": sorted(files)}


# ── propose (a console prompt-library edit → inbox candidate) ─────────────────
def _slug_path(registry_path: str) -> str:
    """Filesystem-safe candidate slug from a registry path — last two parts, sans
    extension (mirrors commands._slug so console candidates name like captured ones)."""
    parts = PurePosixPath(registry_path).parts
    base = "-".join(parts[-2:]) if len(parts) >= 2 else parts[-1]
    base = base.rsplit(".", 1)[0] if "." in base.rsplit("/", 1)[-1] else base
    return re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-").lower()


def propose_edit(reg: Registry, kind: str, ident: str, body: str,
                 reason: str = "") -> dict:
    """Save an edited prompt-library prompt as an inbox candidate. The console never
    writes registry/ directly (invariant #3) — it drops a candidate the existing Accept
    path (decide → route_into_registry) merges, exactly like a deploy-captured drift.
    Returns {ok, id, registry_path} or {ok: False, error}."""
    if kind == "skill":
        skill = reg.skills.get(ident)
        if skill is None:
            return {"ok": False, "error": f"unknown skill {ident!r}"}
        registry_path = skill.rel
        current_text = skill.body
    elif kind == "prompt":
        prompt = reg.prompts.get(ident)
        if prompt is None:
            return {"ok": False, "error": f"unknown prompt {ident!r}"}
        registry_path = prompt.rel
        current_text = prompt.body
    elif kind == "partial":
        logical = _partial_logical(ident)
        if logical not in reg.partials:
            return {"ok": False, "error": f"unknown partial {ident!r}"}
        registry_path = ident
        current_text = reg.partials[logical].body
    elif kind == "agent":
        agent = reg.agents.get(ident)
        if agent is None:
            return {"ok": False, "error": f"unknown agent {ident!r}"}
        registry_path = agent.rel
        current_text = agent.body
    else:
        return {"ok": False, "error": f"unknown kind {kind!r}"}
    # registry_path is registry-controlled (a known skill.rel / partial key), but guard
    # before it becomes a folder + file name — only Markdown prose routes mechanically.
    if ".." in registry_path or not registry_path.endswith(".md"):
        return {"ok": False, "error": f"unroutable registry path {registry_path!r}"}
    meta = {
        "registry_path": registry_path,
        "kind": "drift",
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",          # legacy deploy-capture field — unused for console edits
        # the exact current body at propose time, so _stale() can detect a registry
        # change before this candidate is accepted (a console edit has no deploy-time
        # base to compare against otherwise — see docs/managing-state.md FM2 fix).
        "registry_base_hash": sha256(current_text.encode("utf-8")),
        "deploy_path": "",        # not a deployed file; routing comes from registry_path
        "sources": [registry_path],
        "captured_at": _now(),
        "note": "edited in the operator console prompt library",
    }
    if reason:
        meta["reason"] = reason
    twin = _identical_pending(reg, meta, PurePosixPath(registry_path).name, body)
    if twin:
        return {"ok": True, "id": twin, "registry_path": registry_path, "duplicate": True}
    cid = _write_candidate(reg, _slug_path(registry_path), meta,
                           PurePosixPath(registry_path).name, body)
    return {"ok": True, "id": cid, "registry_path": registry_path}


# ── structured metadata editing (Track A — no raw YAML ever reaches the operator) ──
# Per-kind editable whitelist: `name` is deliberately never editable (it must stay in
# sync with the skill's folder / the prompt's registered identity). Everything else in
# the skill/prompt's frontmatter that isn't listed here (e.g. a skill's tag block)
# passes through untouched — _validate_meta_fields only ever overlays whitelisted keys
# onto a copy of the current frontmatter, it never drops unknown ones.
_SKILL_META_WHITELIST = {"description", "version", "author", "license", "platforms",
                         "targets", "category", "scope", "requires_server"}
_PROMPT_META_WHITELIST = {"description", "version", "category"}
_AGENT_META_WHITELIST = {"description", "goal", "skills", "targets"}


def _meta_whitelist(kind: str) -> set[str]:
    if kind == "skill":
        return _SKILL_META_WHITELIST
    elif kind == "agent":
        return _AGENT_META_WHITELIST
    return _PROMPT_META_WHITELIST


def _meta_dict(fm: dict, whitelist: set[str]) -> dict:
    """The editable-field subset of a skill/prompt/agent's frontmatter, for the console's
    metadata panel. List-shaped fields default to [] rather than "" when absent."""
    return {k: fm.get(k, [] if k in ("targets", "platforms", "skills") else "") for k in whitelist}


def _validate_meta_fields(kind: str, current_fm: dict, fields: dict,
                          reg: Registry | None = None) -> tuple[dict, str | None]:
    """Overlay whitelisted `fields` onto a copy of `current_fm`. Returns
    (new_frontmatter, error) — error is None on success. `fields` may be a strict subset
    (or empty — a body-only edit); anything not named in `fields` is left untouched."""
    whitelist = _meta_whitelist(kind)
    unknown = set(fields) - whitelist
    if unknown:
        return {}, f"unknown or non-editable field(s) {sorted(unknown)}"
    merged = dict(current_fm)
    for key, val in fields.items():
        if key == "targets":
            if not isinstance(val, list) or not val:
                return {}, "targets must be a non-empty list"
            known_targets = reg.target_names if reg is not None else set()
            bad = set(val) - known_targets
            if bad:
                return {}, f"unknown target(s) {sorted(bad)}"
            merged["targets"] = [str(t) for t in val]
        elif key == "platforms":
            if not isinstance(val, list) or not val:
                return {}, "platforms must be a non-empty list"
            merged["platforms"] = [str(p) for p in val]
        elif key == "requires_server" and kind == "skill":
            # the skill's required connection: one of the registry's own servers, or empty = none
            name = str(val or "").strip()
            if not name:
                merged.pop("requires_server", None)
            else:
                known = set(((reg.servers or {}).get("servers") or {}).keys()) if reg is not None else set()
                if name not in known:
                    return {}, f"unknown connection {name!r} — known: {sorted(known)}"
                merged["requires_server"] = name
        elif key == "skills" and kind == "agent":
            if not isinstance(val, list) or not val or not all(isinstance(s, str) and s.strip() for s in val):
                return {}, "skills must be a non-empty list of skill names"
            merged["skills"] = [str(s).strip() for s in val]
        else:
            merged[key] = str(val)
    return merged, None


def _supports_project_skills(reg: Registry, targets: list[str]) -> bool:
    return any(reg.targets.get(t, {}).get("project_surface") for t in targets)


def _check_target_binding(reg: Registry, skill_name: str, new_targets: list[str]) -> str | None:
    """Keep bound skills on a target that provides a project-scoped skill surface."""
    if _supports_project_skills(reg, new_targets):
        return None
    bound = sorted(slug for slug, proj in reg.projects.items()
                   if skill_name in (proj.get("skills") or []))
    if bound:
        return (f"{skill_name!r} needs a target with a project-scoped skill surface — bound to "
                f"project(s) {bound}")
    return None


def propose_meta_edit(reg: Registry, kind: str, ident: str, fields: dict, body: str,
                      reason: str = "", resources: dict[str, str] | None = None) -> dict:
    """Propose a structured metadata + body edit for a skill or prompt. The server
    reassembles YAML frontmatter itself (current frontmatter, whitelisted fields
    overlaid, `yaml.safe_dump`'d) — the operator only ever fills in form fields and the
    body textarea, never raw YAML. The candidate carries `verbatim: true` so accept
    writes the full file (frontmatter + body) rather than stripping frontmatter first.

    `resources` (skill only) is the FULL replacement set of supporting files
    (examples/*, scripts/*) — omit (None) to leave a skill's existing resources
    untouched; pass {} to delete them all; pass a populated dict to replace them
    wholesale (R4: absent vs. empty is a meaningful distinction, recorded as
    `resources_provided` in the candidate's meta so accept applies it correctly).
    Returns {ok, id, registry_path} or {ok: False, error}."""
    if kind == "skill":
        obj = reg.skills.get(ident)
        if obj is None:
            return {"ok": False, "error": f"unknown skill {ident!r}"}
    elif kind == "prompt":
        obj = reg.prompts.get(ident)
        if obj is None:
            return {"ok": False, "error": f"unknown prompt {ident!r}"}
    elif kind == "agent":
        obj = reg.agents.get(ident)
        if obj is None:
            return {"ok": False, "error": f"unknown agent {ident!r}"}
    else:
        return {"ok": False, "error": f"unknown kind {kind!r} for metadata editing"}
    registry_path = obj.rel
    if ".." in registry_path or not registry_path.endswith(".md"):
        return {"ok": False, "error": f"unroutable registry path {registry_path!r}"}
    if not str(body).strip():
        return {"ok": False, "error": "body is required"}

    fields = fields or {}
    new_fm, err = _validate_meta_fields(kind, obj.frontmatter, fields, reg=reg)
    if err:
        return {"ok": False, "error": err}
    if kind == "skill" and "targets" in fields:
        bind_err = _check_target_binding(reg, ident, new_fm["targets"])
        if bind_err:
            return {"ok": False, "error": bind_err}
    if kind == "skill":
        scope_err = loader.validate_skill_scope(ident, new_fm)
        if scope_err:
            return {"ok": False, "error": scope_err}

    if kind == "agent":
        agent_obj = loader.Agent(
            name=ident,
            description=str(new_fm.get("description", "")).strip(),
            targets=[str(t) for t in (new_fm.get("targets") or [])],
            goal=str(new_fm.get("goal", "")).strip(),
            skills=[str(s).strip() for s in (new_fm.get("skills") or [])],
            body=str(body).rstrip("\n"),
            source=obj.source,
            harness_blocks=dict(obj.harness_blocks),
        )
        payload = render.render_agent(agent_obj)
        _, v_err = loader.validate_agent_file_content(payload, obj.rel, ident, reg.skills, obj.source,
                                                      known_targets=reg.target_names, targets_spec=reg.targets)
        if v_err:
            return {"ok": False, "error": v_err}
    else:
        payload = ("---\n" + yaml.safe_dump(new_fm, sort_keys=False, allow_unicode=True)
                  + "---\n\n" + str(body).rstrip("\n") + "\n")
    meta = {
        "registry_path": registry_path,
        "kind": "drift",
        "verbatim": True,
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",
        "deploy_path": "",
        "sources": [registry_path],
        "captured_at": _now(),
        "note": "metadata edited in the operator console",
    }
    # snapshot the current full file (frontmatter + body) at propose time — a verbatim
    # candidate diffs the whole file, so its stale-check base must be the whole file too.
    real = _real_registry_rel(reg, registry_path)
    dest = reg.root / "registry" / real
    if dest.is_file():
        meta["registry_base_hash"] = sha256(dest.read_text(encoding="utf-8").encode("utf-8"))
    if reason:
        meta["reason"] = reason
    if kind == "skill" and resources is not None:
        meta["resources_provided"] = True
        if dest.is_file():
            meta["resources_base_hash"] = _disk_resources_hash(dest)
    twin = _identical_pending(reg, meta, PurePosixPath(registry_path).name, payload,
                              resources if kind == "skill" else None)
    if twin:
        return {"ok": True, "id": twin, "registry_path": registry_path, "duplicate": True}
    try:
        cid = _write_candidate(reg, _slug_path(registry_path), meta,
                               PurePosixPath(registry_path).name, payload,
                               resources=resources if kind == "skill" else None)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "id": cid, "registry_path": registry_path}


_FM_LINE = re.compile(r"^---\n(.*?)\n---\n?(.*)$", re.DOTALL)


def _revalidate_verbatim(reg: Registry, meta: dict, payload: str) -> str | None:
    """Re-run propose_meta_edit's checks on a verbatim candidate at accept time — it sat
    on disk as untrusted text since propose (this module's own security note). Returns
    an error string, or None when the frontmatter is well-formed and still passes."""
    rp = meta.get("registry_path") or ""
    clean = PurePosixPath(rp.replace("\\", "/"))
    if not rp or clean.is_absolute() or ".." in clean.parts:
        return f"path traversal refused: {rp!r} resolves outside its allowed directory"

    payload_norm = payload.replace("\r\n", "\n")

    # 1. Overlay Targets: local/targets/*.yaml
    if clean.parts[:2] == ("local", "targets"):
        allowed_dir = (reg.root / "registry" / "local" / "targets").resolve()
        real = _real_registry_rel(reg, rp)
        dest = (reg.root / "registry" / real).resolve()
        try:
            dest.relative_to(allowed_dir)
        except ValueError:
            return f"path traversal refused: {rp!r} resolves outside its allowed directory"
        if not rp.endswith(".yaml"):
            return f"target candidate {rp!r} must be a .yaml file"
        try:
            data = yaml.safe_load(payload_norm)
        except yaml.YAMLError as e:
            return f"malformed YAML in target candidate {rp!r}: {e}"
        if not isinstance(data, dict):
            return f"target candidate {rp!r} must be a YAML mapping"
        stem = clean.stem
        target_name = data.get("target")
        if not target_name:
            return f"target candidate {rp!r} missing 'target'"
        if target_name != stem:
            return f"target {target_name!r} must match file stem {stem!r}"
        core_targets_dir = reg.root / "targets"
        core_names = {p.stem for p in core_targets_dir.glob("*.yaml")} if core_targets_dir.is_dir() else set()
        if stem in core_names:
            return f"target {stem!r} collides with a core target"
        if "skills" in data:
            if not isinstance(data["skills"], dict):
                return f"target candidate {rp!r}: 'skills' must be a mapping"
            if "include" in data["skills"] or "exclude" in data["skills"]:
                return f"target candidate {rp!r}: skills.include/exclude is not allowed in target specs"
        if "context_file" in data and not isinstance(data["context_file"], dict):
            return f"target candidate {rp!r}: 'context_file' must be a mapping"
        if "agents" in data and not isinstance(data["agents"], dict):
            return f"target candidate {rp!r}: 'agents' must be a mapping"
        if "mcp" in data and not isinstance(data["mcp"], dict):
            return f"target candidate {rp!r}: 'mcp' must be a mapping"
        if "prompts" in data and not isinstance(data["prompts"], dict):
            return f"target candidate {rp!r}: 'prompts' must be a mapping"
        if "project_surface" in data and not isinstance(data["project_surface"], bool):
            return f"target candidate {rp!r}: 'project_surface' must be a boolean"
        return None

    # 2. Overlay Identity: local/identity/*.md
    if clean.parts[:2] == ("local", "identity"):
        allowed_dir = (reg.root / "registry" / "local" / "identity").resolve()
        real = _real_registry_rel(reg, rp)
        dest = (reg.root / "registry" / real).resolve()
        try:
            dest.relative_to(allowed_dir)
        except ValueError:
            return f"path traversal refused: {rp!r} resolves outside its allowed directory"
        if not rp.endswith(".md"):
            return f"identity candidate {rp!r} must be a .md file"
        m = _FM_LINE.match(payload_norm)
        if not m:
            return f"identity candidate {rp!r} has no YAML frontmatter"
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError as e:
            return f"identity candidate {rp!r} has invalid frontmatter: {e}"
        if not isinstance(fm, dict):
            return f"identity candidate {rp!r} frontmatter must be a mapping"
        aud = fm.get("audience")
        if aud is None:
            return f"{rp!r}: missing 'audience'"
        if not isinstance(aud, list) or not aud:
            return f"{rp!r}: audience must be a non-empty list"
        if not all(isinstance(a, str) and a.strip() for a in aud):
            return f"{rp!r}: audience must be a list of target or role names"
        if "agents-md" in aud:
            return f"{rp!r}: audience 'agents-md' is retired — use 'context-tree'"
        bad = set(aud) - reg.target_names - loader.HARNESS_ROLES
        if bad:
            return (f"{rp!r}: unknown audience(s) {sorted(bad)} — an audience names a target "
                    f"or a role ({', '.join(sorted(loader.HARNESS_ROLES))})")
        return None

    # 3. General (skills, agents, prompts)
    allowed_dir = (reg.root / "registry").resolve()
    real = _real_registry_rel(reg, rp)
    dest = (reg.root / "registry" / real).resolve()
    try:
        dest.relative_to(allowed_dir)
    except ValueError:
        return f"path traversal refused: {rp!r} resolves outside its allowed directory"

    m = _FM_LINE.match(payload_norm)
    if not m:
        return f"verbatim candidate {rp!r} has no YAML frontmatter"
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        return f"verbatim candidate {rp!r} has invalid frontmatter: {e}"
    if not isinstance(fm, dict):
        return f"verbatim candidate {rp!r} frontmatter must be a mapping"
    if rp.endswith("SKILL.md"):
        skill = next((s for s in reg.skills.values() if s.rel == rp), None)
        if skill is None:
            targets = fm.get("targets")
            if not isinstance(targets, list) or not targets:
                return f"{rp!r}: targets must be a non-empty list"
            bad = set(targets) - reg.target_names
            if bad:
                return f"{rp!r}: unknown target(s) {sorted(bad)}"
            return None
        if fm.get("name") != skill.frontmatter.get("name"):
            return f"{rp!r}: 'name' must not change"
        targets = fm.get("targets")
        if not isinstance(targets, list) or not targets:
            return f"{rp!r}: targets must be a non-empty list"
        bad = set(targets) - reg.target_names
        if bad:
            return f"{rp!r}: unknown target(s) {sorted(bad)}"
        bind_err = _check_target_binding(reg, skill.name, [str(t) for t in targets])
        if bind_err:
            return bind_err
        scope_err = loader.validate_skill_scope(skill.name, fm)
        if scope_err:
            return scope_err
    elif "/agents/" in rp or rp.startswith("agents/") or rp.startswith("local/agents/"):
        stem = PurePosixPath(rp).stem
        agent = next((a for a in reg.agents.values() if a.rel == rp), None)
        if agent is not None and fm.get("name") != agent.name:
            return f"{rp!r}: 'name' must not change"
        _, err = loader.validate_agent_file_content(payload_norm, rp, stem, reg.skills)
        if err:
            return err
    else:
        prompt = next((p for p in reg.prompts.values() if p.rel == rp), None)
        if prompt is not None:
            if fm.get("name") != prompt.frontmatter.get("name"):
                return f"{rp!r}: 'name' must not change"
    return None


_SKILL_NAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")


def propose_new_skill(reg: Registry, name: str, frontmatter_fields: dict,
                      body: str, reason: str = "",
                      resources: dict[str, str] | None = None) -> dict:
    """Propose a brand-new skill as a `kind: new` inbox candidate. The console never
    writes registry/ directly (invariant #3) — accept routes through the same
    route_into_registry() path as an edit; since the target path doesn't exist yet,
    route_into_registry writes it verbatim, and _bodies() already reports it as a
    diff-free "new file" candidate. Always lands in the user's private overlay
    (registry/local/skills/<name>/SKILL.md), never core.

    `resources` seeds examples/*, scripts/* files alongside the new SKILL.md (optional).
    Returns {ok, id, registry_path} or {ok: False, error}."""
    name = str(name).strip()
    if not name:
        return {"ok": False, "error": "name is required"}
    if not _SKILL_NAME_RE.match(name):
        return {"ok": False, "error": "name must be lowercase alphanumerics and hyphens "
                                       "(matches the existing skill slug convention)"}
    if name in reg.skills:
        return {"ok": False, "error": f"skill {name!r} already exists"}
    targets = frontmatter_fields.get("targets") or []
    if not isinstance(targets, list) or not targets:
        return {"ok": False, "error": "targets is required and must be a non-empty list"}
    bad = set(targets) - reg.target_names
    if bad:
        return {"ok": False, "error": f"unknown target(s) {sorted(bad)}"}
    if not str(body).strip():
        return {"ok": False, "error": "body is required"}
    meta_fm = {
        "name": name,
        "description": str(frontmatter_fields.get("description", "")),
        "version": str(frontmatter_fields.get("version", "") or "1.0.0"),
        "author": str(frontmatter_fields.get("author", "") or "console"),
        "license": str(frontmatter_fields.get("license", "") or "MIT"),
        "platforms": frontmatter_fields.get("platforms") or ["linux", "macos", "windows"],
        "targets": targets,
        "category": str(frontmatter_fields.get("category", "") or "general"),
    }
    registry_path = f"local/skills/{name}/SKILL.md"
    payload = ("---\n" + yaml.safe_dump(meta_fm, sort_keys=False, allow_unicode=True)
              + "---\n\n" + str(body).rstrip("\n") + "\n")
    meta = {
        "registry_path": registry_path,
        "kind": "new",
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": _now(),
        "note": "new skill created in the operator console",
    }
    if reason:
        meta["reason"] = reason
    if resources is not None:
        meta["resources_provided"] = True
    try:
        cid = _write_candidate(reg, _slug_path(registry_path), meta, "SKILL.md", payload,
                               resources=resources)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "id": cid, "registry_path": registry_path}


def propose_strip_retired(reg: Registry, slug: str) -> dict:
    """Propose stripping retired predicates (peccia:orgDomain, peccia:deliverable,
    peccia:requirementsCoverage) from a project's knowledge graph as a `kind: graph`
    inbox candidate (ARB-02).

    If the graph on disk does not contain retired predicates, proposes nothing.
    Returns {ok: True, id: cid, registry_path: ..., proposed: True} or
    {ok: True, proposed: False, message: ...} or {ok: False, error: ...}.
    """
    from . import graph as graphmod
    if slug not in reg.projects and slug not in reg.graphs:
        return {"ok": False, "error": f"unknown project {slug!r}"}

    graph_file = _graph_file(reg, slug)
    if not graph_file.is_file():
        return {"ok": False, "error": f"graph file not found for {slug!r}"}

    text = graph_file.read_text(encoding="utf-8-sig")
    if not graphmod.has_retired_predicates(text):
        return {"ok": True, "proposed": False, "message": f"no retired predicates in {slug}"}

    # Load in-memory graph (which drops retired predicates)
    pg = graphmod.load_project_graph(graph_file)
    fragment = graphmod.canonical_jsonld(pg)

    graph_rel = _graph_rel(reg, slug)
    meta = {
        "registry_path": graph_rel,
        "kind": "graph",
        "project": slug,
        "source": {"machine": socket.gethostname() or "console", "tool": "strip-retired"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": _now(),
        "note": f"Strip retired predicates from {slug} knowledge graph",
        "efforts_touched": [e.id for e in pg.efforts],
    }
    cid = _write_candidate(reg, f"graph-{slug}", meta, "graph.jsonld", fragment)
    return {"ok": True, "id": cid, "registry_path": graph_rel, "proposed": True}


def propose_new_prompt(reg: Registry, name: str, frontmatter_fields: dict,
                       body: str, reason: str = "") -> dict:
    """Propose a brand-new first-class prompt as a `kind: new` inbox candidate. The
    console never writes registry/ directly (invariant #3) — accept routes through
    route_into_registry(), which writes the file verbatim since the target path
    doesn't exist yet. Always lands in the user's private overlay
    (registry/local/prompts/<name>.md), never core.

    Prompts are simpler than skills: no author/license/platforms/scope/extends/resources,
    and no targets — a prompt never deploys, it is used from the Prompts view. A `targets`
    key in `frontmatter_fields` is ignored and never written.
    Returns {ok, id, registry_path} or {ok: False, error}.
    """
    name = str(name).strip()
    if not name:
        return {"ok": False, "error": "name is required"}
    if not _SKILL_NAME_RE.match(name):
        return {"ok": False, "error": "name must be lowercase alphanumerics and hyphens "
                                      "(matches the existing slug convention)"}
    if name in reg.prompts:
        return {"ok": False, "error": f"prompt {name!r} already exists"}
    if not str(body).strip():
        return {"ok": False, "error": "body is required"}
    meta_fm = {
        "name": name,
        "description": str(frontmatter_fields.get("description", "")),
        "version": str(frontmatter_fields.get("version", "") or "1.0.0"),
        "category": str(frontmatter_fields.get("category", "") or "general"),
    }
    registry_path = f"local/prompts/{name}.md"
    payload = ("---\n" + yaml.safe_dump(meta_fm, sort_keys=False, allow_unicode=True)
              + "---\n\n" + str(body).rstrip("\n") + "\n")
    meta = {
        "registry_path": registry_path,
        "kind": "new",
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": _now(),
        "note": "new prompt created in the operator console",
    }
    if reason:
        meta["reason"] = reason
    try:
        cid = _write_candidate(reg, _slug_path(registry_path), meta, f"{name}.md", payload)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "id": cid, "registry_path": registry_path}


def propose_new_agent(reg: Registry, name: str, frontmatter_fields: dict,
                      body: str, reason: str = "") -> dict:
    """Propose a brand-new agent as a `kind: new` inbox candidate. The console never
    writes registry/ directly (invariant #3) — accept routes through route_into_registry.
    Always lands in the user's private overlay (registry/local/agents/<name>.md), never core.
    Returns {ok, id, registry_path} or {ok: False, error}."""
    name = str(name).strip()
    if not name:
        return {"ok": False, "error": "name is required"}
    if not re.fullmatch(r"[a-z0-9-]+", name):
        return {"ok": False, "error": "agent 'name' is not a valid slug (lowercase [a-z0-9-]+)"}
    if name in reg.agents:
        return {"ok": False, "error": f"agent {name!r} already exists"}
    if not str(body).strip():
        return {"ok": False, "error": "body is required"}

    desc = str(frontmatter_fields.get("description", "")).strip()
    targets = frontmatter_fields.get("targets")
    if not isinstance(targets, list):
        targets = []
    goal = str(frontmatter_fields.get("goal", "")).strip()
    skills = frontmatter_fields.get("skills")
    if not isinstance(skills, list):
        skills = []

    temp_agent = loader.Agent(
        name=name,
        description=desc,
        targets=[str(t) for t in targets],
        goal=goal,
        skills=[str(s).strip() for s in skills],
        body=str(body).rstrip("\n"),
        source=Path(f"local/agents/{name}.md"),
    )
    payload = render.render_agent(temp_agent)

    # Reuse loader's validator on the candidate text
    _, err = loader.validate_agent_file_content(
        payload, f"local/agents/{name}.md", name, reg.skills, temp_agent.source,
        known_targets=reg.target_names, targets_spec=reg.targets)
    if err:
        return {"ok": False, "error": err}

    registry_path = f"local/agents/{name}.md"
    meta = {
        "registry_path": registry_path,
        "kind": "new",
        "source": {"machine": socket.gethostname() or "console", "tool": "console"},
        "base_hash": "",
        "deploy_path": "",
        "captured_at": _now(),
        "note": "new agent created in the operator console",
    }
    if reason:
        meta["reason"] = reason
    try:
        cid = _write_candidate(reg, _slug_path(registry_path), meta, f"{name}.md", payload)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "id": cid, "registry_path": registry_path}


def agents_index(reg: Registry) -> dict:
    """Index of agents and machines deploying them for the console (GET /api/agents).
    Returns {"agents": [{name, description, targets, goal, skills, body, machines, source}],
             "machines": [{name, selected}]}."""
    target_machines = commands.real_machines(reg)

    machine_selected: dict[str, list[str]] = {}
    machines_out = []
    for mname in sorted(target_machines):
        mcfg = reg.machines.get(mname) or {"name": mname, "targets": []}
        try:
            sel = loader.selected_agents(reg, mcfg)
        except Exception:
            sel = []
        machine_selected[mname] = sel
        machines_out.append({
            "name": mname,
            "selected": len(sel),
        })

    agents_out = []
    for agent in sorted(reg.agents.values(), key=lambda a: a.name):
        try:
            src_str = agent.source.relative_to(reg.root / "registry").as_posix()
        except ValueError:
            try:
                src_str = agent.source.relative_to(reg.root).as_posix()
            except ValueError:
                src_str = agent.source.as_posix()
        agent_machines = [
            mname for mname in sorted(target_machines)
            if agent.name in machine_selected.get(mname, [])
        ]
        agents_out.append({
            "name": agent.name,
            "description": agent.description,
            "targets": list(agent.targets),
            "goal": agent.goal,
            "skills": list(agent.skills),
            "body": agent.body,
            "machines": agent_machines,
            "source": src_str,
        })

    return {
        "agents": agents_out,
        "machines": machines_out,
    }


# ── prompt library ───────────────────────────────────────────────────────────
_FAVORITES_FILE = "registry/local/prompt-favorites.yaml"


def _read_favorites_file(root) -> dict:
    p = (root / _FAVORITES_FILE) if root else None
    if not p or not p.is_file():
        return {}
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_favorites(root) -> list[str]:
    """Prompt names the user has pinned, persisted in registry/local/prompt-favorites.yaml."""
    favs = _read_favorites_file(root).get("favorites", [])
    return [str(f) for f in favs] if isinstance(favs, list) else []


_FAV_GROUP_NAME_MAX = 40


def _clean_layout(order, groups) -> tuple[list[str], list[dict]]:
    """The favourites layout as stored: `order` is the ungrouped list of client keys, `groups` the named
    groups, each `{name, items: [key, ...]}`. Raises ValueError on a bad shape."""
    if not isinstance(order, list) or not all(isinstance(k, str) for k in order):
        raise ValueError("order must be a list of strings")
    if not isinstance(groups, list):
        raise ValueError("groups must be a list")
    seen: set[str] = set()
    out_groups: list[dict] = []
    for g in groups:
        if not isinstance(g, dict):
            raise ValueError("each group must be a mapping with a name and items")
        name = g.get("name")
        items = g.get("items", [])
        if not isinstance(name, str) or not name.strip():
            raise ValueError("a group needs a name")
        name = name.strip()
        if len(name) > _FAV_GROUP_NAME_MAX:
            raise ValueError(f"a group name is at most {_FAV_GROUP_NAME_MAX} characters")
        if name.lower() in seen:
            raise ValueError(f"duplicate group name {name!r}")
        seen.add(name.lower())
        if not isinstance(items, list) or not all(isinstance(k, str) for k in items):
            raise ValueError(f"the items of group {name!r} must be a list of strings")
        out_groups.append({"name": name, "items": list(items)})
    return list(order), out_groups


def _load_favorites_layout(root) -> dict:
    """The saved favourites layout. A file with `favorites` alone (written before groups existed) loads with
    no groups and an ungrouped order equal to that list."""
    data = _read_favorites_file(root)
    favs = _load_favorites(root)
    try:
        order, groups = _clean_layout(data.get("order", favs) if "order" in data else favs, data.get("groups", []) or [])
    except ValueError:
        order, groups = favs, []
    return {"order": order, "groups": groups, "saved": ("order" in data or "groups" in data)}


def _write_favorites_file(root, data: dict) -> None:
    p = root / _FAVORITES_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _save_favorites(root, names: list[str]) -> None:
    """Write the favorites name set back to registry/local/prompt-favorites.yaml, keeping the layout."""
    data = _read_favorites_file(root)
    data["favorites"] = sorted(set(names))
    _write_favorites_file(root, data)


def save_favorites_layout(root, order, groups) -> dict:
    """Save the favourites' groups and their order (POST /api/prompts/favorites/layout). Raises ValueError
    on a bad shape; keeps the `favorites` name set as it is."""
    order, groups = _clean_layout(order, groups)
    data = _read_favorites_file(root)
    data.setdefault("favorites", sorted(set(_load_favorites(root))))
    data["order"] = order
    data["groups"] = groups
    _write_favorites_file(root, data)
    return _load_favorites_layout(root)


def toggle_favorite(root, name: str) -> list[str]:
    """Add or remove a prompt name from favorites. Returns the updated list. The layout is kept, and an
    unpinned name is dropped from it."""
    favs = _load_favorites(root)
    removed = name in favs
    if removed:
        favs = [f for f in favs if f != name]
    else:
        favs = favs + [name]
    data = _read_favorites_file(root)
    data["favorites"] = sorted(set(favs))
    if removed:
        gone = {name, f"skill:{name}", f"prompt:{name}"}
        if isinstance(data.get("order"), list):
            data["order"] = [k for k in data["order"] if k not in gone]
        if isinstance(data.get("groups"), list):
            data["groups"] = [{**g, "items": [k for k in (g.get("items") or []) if k not in gone]}
                              for g in data["groups"] if isinstance(g, dict)]
    _write_favorites_file(root, data)
    return sorted(set(favs))


def _suppressed_example_partials(reg: Registry) -> set[str]:
    """Logical context-partial names bound by `example: true` projects — hidden from
    the Prompt Library once the user has overlay projects. The same step-aside
    convention as graph_index here and planner._suppressed_examples: shipped samples
    render only on a fresh clone, never on a configured fleet."""
    if not any(p.get("_is_local") for p in reg.projects.values()):
        return set()
    hidden: set[str] = set()
    for p in reg.projects.values():
        if p.get("example"):
            for path in (p.get("context") or {}).values():
                hidden.add(str(path).split("registry/", 1)[-1])
    return hidden


def _stepped_aside_examples(reg: Registry) -> tuple[set[str], set[str]]:
    """The shipped `category: example` skills and prompts the console leaves out of its lists:
    `(skill names, prompt names)`. Each kind steps aside on its own, once the overlay holds at
    least one entry of that kind. An overlay entry that reuses the example's name replaced it on
    load, so it counts as the owner's. Display only: the planner never asks this."""
    def aside(entries) -> set[str]:
        own = {e.name for e in entries if e.rel.startswith("local/")}
        return {e.name for e in entries if own and e.name not in own and e.category == "example"}
    return aside(reg.skills.values()), aside(reg.prompts.values())


def _deploys_anywhere(reg: Registry) -> tuple[set[str], set[str], set[str]]:
    """What at least one of the user's real machines would actually receive:
    `(skill names, prompt names, partial rels)`.

    ASKED of the functions deploy already uses — `planner._selected_skills` (which crosses a
    skill's `targets:` with the machine's profile AND the `requires_server:`/`document_store:`
    connection gate) and `Partial.visible_to` — never re-derived here. A second copy of that
    logic would drift from the real deploy the moment either gate changed, and the whole
    point of this is to show the operator what their machines get.

    Consumed as a per-item `deploys_here` flag, not as a server-side filter: `prompt_index`
    still returns the rest, so the console's own "All" chip can reveal content this
    machine cannot run (org skills stay readable as reference on a coding-harness box).

    On a fresh clone with no real machines, `commands.real_machines` falls back to the
    shipped examples, so everything reads as deployable — the same quick-start behaviour
    `planner._suppressed_examples` gives sample projects.
    """
    # ponytail: re-walks every machine x target on each /api/state poll. Fine at fleet
    # sizes in the low tens (a handful of machines, five targets, ~10 skills). If a large
    # fleet ever makes the console feel slow, memoize per registry load — the result only
    # changes when machine profiles or skills do, i.e. on "Reload from disk".
    skills: set[str] = set()
    partials: set[str] = set()
    for name in commands.real_machines(reg):
        machine = reg.machines.get(name) or {}
        for target in machine.get("targets", []):
            skills |= {s.name for s in _selected_skills(reg, {"include_target": target},
                                                        machine)}
            role = (reg.targets.get(target) or {}).get("role")
            partials |= {p.rel for p in reg.partials.values() if p.visible_to(target, role)}
        for proj in reg.projects.values():       # a project's own choice reaches its folder too
            if "identity" in proj and name in (proj.get("local_path") or {}):
                partials |= {reg.partials[f["rel"]].rel
                             for f in loader.identity_choice(reg, proj)["files"] if f["on"]}
    # A prompt never deploys (it is used from the Prompts view), so "does a machine receive
    # it" is the wrong question: every prompt always reads as available.
    prompts = {p.name for p in reg.prompts.values()}
    return skills, prompts, partials


def prompt_index(reg: Registry) -> dict:
    """The registry's prose organized into three sections for the Prompt Library tab.

    - prompts: first-class harness-agnostic assets (registry/prompts/)
    - skills: skill bodies (prompts with harness packaging)
    - partials: identity personas and context prose (minus example-project context once
      the user has their own projects — _suppressed_example_partials)

    Every entry also carries `deploys_here` (see _deploys_anywhere): whether any of the
    user's real machines would actually receive it. That flag filters nothing server-side —
    the console defaults its views to it and its "All" chip reveals the rest, so a
    workstation opens showing only its own content while unselected skills stay readable as reference.

    The shipped example of a kind the user has their own entry of is in none of the lists. It is
    returned apart, under `stepped_aside: {prompts, skills}` in the same form, for the places that
    must still know it: a project that binds it, an agent that uses it, a pin on it.

    Favorites are the user's pinned prompts, persisted in registry/local/prompt-favorites.yaml
    and surfaced so the UI can highlight them across sessions.
    """
    favorites = set(_load_favorites(reg.root))
    hidden_partials = _suppressed_example_partials(reg)
    aside_skills, aside_prompts = _stepped_aside_examples(reg)
    live_skills, live_prompts, live_partials = _deploys_anywhere(reg)
    prompts = [{
        "name": p.name,
        "description": p.frontmatter.get("description", ""),
        "category": p.category,
        "body": p.body,
        "frontmatter": _meta_dict(p.frontmatter, _PROMPT_META_WHITELIST),
        "favorited": p.name in favorites,
        "deploys_here": p.name in live_prompts,
    } for p in sorted(reg.prompts.values(), key=lambda p: (p.category, p.name))]
    skills = [{
        "name": s.name,
        "description": s.frontmatter.get("description", ""),
        "category": s.category,
        "targets": s.targets,
        "body": s.body,
        "frontmatter": _meta_dict(s.frontmatter, _SKILL_META_WHITELIST),
        "favorited": s.name in favorites,
        "resources": {relpath: r.text for relpath, r in s.resources.items()},
        "can_bind": s.scope == "project" and _supports_project_skills(reg, s.targets),
        # projects whose manifest `skills:` list names this skill — the read-only
        # "where does scope: project actually apply" view (renderSkillScopeSection).
        # Projects bind skills via each project's manifest YAML or the console's
        # Project panel (Projects → Edit properties → Bound skills).
        "bound_projects": sorted(slug for slug, proj in reg.projects.items()
                                 if s.name in (proj.get("skills") or [])),
        "deploys_here": s.name in live_skills,
    } for s in sorted(reg.skills.values(), key=lambda s: (s.category, s.name))]
    partials = [{
        "rel": p.rel,
        "group": ("identity" if _partial_logical(p.rel).startswith("identity/")
                  else "projects" if _partial_logical(p.rel).startswith("context/projects/")
                  else "context"),
        "audience": p.audience,
        "body": p.body,
        "deploys_here": p.rel in live_partials,
    } for p in sorted(reg.partials.values(), key=lambda p: p.rel)
        if _partial_logical(p.rel) not in hidden_partials]
    return {"prompts": [p for p in prompts if p["name"] not in aside_prompts],
            "skills": [s for s in skills if s["name"] not in aside_skills],
            "partials": partials,
            "stepped_aside": {"prompts": [p for p in prompts if p["name"] in aside_prompts],
                              "skills": [s for s in skills if s["name"] in aside_skills]},
            # the favourites' groups and their order (registry/local/prompt-favorites.yaml), shared by every browser
            "favorites_layout": _load_favorites_layout(reg.root)}


def _read_staging(path: Path, slug: str, is_unassigned: bool) -> dict:
    """Parse inbox/staging/*.json — one or more watched-scope LISTINGS (see
    staging.normalize_staging; legacy single-listing files still read as one) — into the
    console's staged-panel shape. `documents` is the union of every listing, deduped by id
    and tagged with the `scope_keys` that produced it (staging.merge_documents) — that
    plural tag is what lets a document watched by two overlapping scopes show once, and
    what the absence-provenance check in _in_scope_flags keys off of. `listings` carries
    each watch's own metadata (label-able scope, staged_at, doc count) for the console's
    watched-scopes strip, without repeating the documents a second time."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {"ok": False, "error": "staging file is unreadable — re-stage from the CLI"}
    listings = staging_mod.normalize_staging(data)
    documents = staging_mod.merge_documents(listings)
    summaries = [{"scope_key": l["scope_key"], "label": l["label"],
                 "staged_at": l["staged_at"], "connector": l["connector"],
                 "scope": l["scope"], "count": len(l["documents"])}
                for l in listings]
    # Most-recent-first — the console's watched-scopes strip and the legacy single-stamp
    # display (top listing) both want the freshest watch surfaced first.
    summaries.sort(key=lambda s: s["staged_at"], reverse=True)
    return {"ok": True, "slug": slug, "documents": documents, "listings": summaries,
            "is_unassigned": is_unassigned}


def _dismiss_file(reg: Registry, slug: str, pool: str = "") -> tuple[Path, bool]:
    """Resolve which dismissed-list file backs `slug` for the given pool — mirrors
    load_staged's own fallback so a dismissal always lands beside whichever staging
    file Discovery is actually showing: pool=="unassigned" forces the shared file;
    otherwise the per-project file is used when the per-project staging file exists,
    else the shared unassigned file. Returns (path, is_unassigned)."""
    staging = loader.inbox_dir(reg) / "staging"
    unassigned = staging / "unassigned.dismissed.json"
    if pool == "unassigned":
        return unassigned, True
    if (staging / f"{slug}.json").is_file():
        return staging / f"{slug}.dismissed.json", False
    return unassigned, True


def _read_dismissed(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    docs = data.get("documents") if isinstance(data, dict) else None
    return docs if isinstance(docs, list) else []


def _write_dismissed(path: Path, docs: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"documents": docs}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")


def _in_scope_flags(reg: Registry, slug: str, docs: list[dict], pool: str) -> None:
    """Annotate each Recovery doc with `in_scope`: True (present in at least one current
    watched listing), False (provably gone), or None (unknowable). Named `in_scope`, not
    `in_store` — with more than one watched folder/query, presence is always relative to
    a scope, never a flat "is it in the store" fact.

    Staging listings ARE the store's truth as of their own `staged_at` — no connector call
    needed, so this stays offline (invariant #11). Absence is provable two ways:

    - a FULL (unscoped) listing exists and doesn't contain the doc — it enumerates the
      whole store, so its silence about anything is conclusive, regardless of which watch
      (if any) originally surfaced that doc;
    - a SCOPED listing exists whose scope_key matches one this doc's own `scope_keys`
      provenance (recorded at dismiss time — see dismiss_docs) says produced it, and that
      listing no longer contains it — the specific watch that once had it lost it (the
      folder scope narrowed, the file moved out, etc.), even though nothing here can speak
      for OTHER scopes the doc was never part of.

    Anything else is None: no listings at all, or only scoped listings unrelated to this
    doc's provenance. A None doc is never flagged and never purged — the operator sees no
    claim rather than a false one. This generalizes (and, for a single unscoped listing,
    reduces exactly to) the original single-listing rule."""
    staged = load_staged(reg, slug, pool)
    listings = staged.get("listings") or []
    if not staged.get("ok") or not listings:
        for d in docs:
            d["in_scope"] = None
        return
    present = {str(s.get("id")) for s in (staged.get("documents") or []) if s.get("id")}
    full_scope_present = any(staging_mod.is_full_scope(l["scope"]) for l in listings)
    current_keys = {l["scope_key"] for l in listings}
    for d in docs:
        did = str(d.get("id"))
        if did in present:
            d["in_scope"] = True
            continue
        own_keys = set(d.get("scope_keys") or [])
        if full_scope_present or (own_keys & current_keys):
            d["in_scope"] = False
        else:
            d["in_scope"] = None


def load_dismissed(reg: Registry, slug: str, pool: str = "") -> dict:
    """Read the Recovery list backing `slug` — the console's Recovery tab.

    Permanently dismissed documents are filtered out here: the console must never surface
    them again (undo means hand-editing the sidecar), while the record itself stays on disk
    so Discovery keeps filtering the id out too. Everything else is annotated with
    `in_scope` (see _in_scope_flags)."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return {"ok": False, "error": "invalid slug"}
    path, is_unassigned = _dismiss_file(reg, slug, pool)
    rows = _read_dismissed(path)
    docs = [d for d in rows if not d.get("permanent")]
    _in_scope_flags(reg, slug, docs, pool)
    # `all_ids` carries the PERMANENT rows too. Recovery renders `documents` (permanent
    # rows are hidden for good), but Discovery filters on the full id set — otherwise a
    # permanent dismissal, absent from `documents`, would reappear in Discovery: the exact
    # thing "permanent" promises it won't do.
    return {"ok": True, "slug": slug, "documents": docs,
            "all_ids": [str(d["id"]) for d in rows if d.get("id")],
            "is_unassigned": is_unassigned}


def dismiss_docs(reg: Registry, slug: str, docs: list[dict], pool: str = "",
                 source: str = "manual", permanent: bool = False) -> dict:
    """Move one or more documents from Discovery into the Recovery list backing
    `slug`/`pool` (see _dismiss_file). Idempotent — dismissing an already-dismissed id
    updates its entry in place rather than duplicating it. `source` is "manual" (the
    Discovery Dismiss action) or "removal" (auto-dismissed when accept drops the doc
    from the graph).

    `permanent` (the Recovery tab's "Permanently dismiss") hides the document from the
    Recovery UI for good while keeping the sidecar record — the id must stay in the
    dismissed set so Discovery never resurfaces it. Nothing is deleted from the store; the
    console is not a filesystem actor. Undo is deliberate friction: edit the
    `.dismissed.json` sidecar by hand.

    A `d` originating from a Discovery row carries `scope_keys` (which watched listing(s)
    produced it — see staging.merge_documents) — recorded here as provenance so
    _in_scope_flags can later tell "gone from the one scope that ever had it" from "outside
    every scope we're watching". A "removal" auto-dismissal (dropped from the registry
    graph, not from staging) carries none, and stays with none — that's correct: it never
    came from a watched scope in the first place."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return {"ok": False, "error": "invalid slug"}
    if not docs:
        return {"ok": False, "error": "no documents to dismiss"}
    path, _ = _dismiss_file(reg, slug, pool)
    existing = {d["id"]: d for d in _read_dismissed(path) if d.get("id")}
    now = _now()
    src = source if source in ("manual", "removal") else "manual"
    for d in docs:
        did = str(d.get("id") or "").strip()
        if not did:
            continue
        prev = existing.get(did) or {}
        rec = {
            "id": did, "name": d.get("name", ""), "dateModified": d.get("dateModified", ""),
            "webUrl": d.get("webUrl", ""), "dismissed_at": now, "source": src,
        }
        keys = [str(k) for k in (d.get("scope_keys") or []) if k]
        if keys:
            rec["scope_keys"] = keys
        elif prev.get("scope_keys"):
            # Re-dismissing the same id without fresh provenance (e.g. Recovery's
            # Permanently-dismiss button re-posts the existing record) keeps what was
            # already known rather than erasing it.
            rec["scope_keys"] = prev["scope_keys"]
        # A permanent record stays permanent: `permanent=False` is the *default* of every
        # ordinary dismissal, not an instruction to un-permanent an existing one. Only a
        # hand edit of the sidecar reverses it.
        if permanent or prev.get("permanent"):
            rec["permanent"] = True
        existing[did] = rec
    _write_dismissed(path, list(existing.values()))
    return {"ok": True}


def purge_dismissed(reg: Registry, slug: str, ids: list[str], pool: str = "") -> dict:
    """Drop Recovery rows for documents that are gone from the store — the "Clear missing"
    action. Identical mechanics to restore_docs (the record simply leaves the sidecar), but
    a distinct verb because the intent differs: restore means "show it in Discovery again",
    purge means "the store no longer has this, stop tracking it".

    Guarded server-side: only ids the CURRENT listings prove absent (`in_scope is False`)
    are purged. A stale browser tab, or a client that mislabels a row, therefore cannot
    purge a document that's still live in some watched scope."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return {"ok": False, "error": "invalid slug"}
    if not ids:
        return {"ok": False, "error": "no documents to clear"}
    path, _ = _dismiss_file(reg, slug, pool)
    rows = _read_dismissed(path)
    _in_scope_flags(reg, slug, rows, pool)
    missing = {str(d.get("id")) for d in rows if d.get("in_scope") is False}
    asked = {str(i) for i in ids}
    purge = asked & missing
    if not purge:
        return {"ok": False, "error": "those documents are still in a watched scope (or no "
                                      "listing can prove otherwise) — nothing cleared"}
    remaining = [{k: v for k, v in d.items() if k != "in_scope"}
                 for d in rows if str(d.get("id")) not in purge]
    _write_dismissed(path, remaining)
    return {"ok": True, "cleared": sorted(purge)}


def restore_docs(reg: Registry, slug: str, ids: list[str], pool: str = "") -> dict:
    """Remove one or more ids from the Recovery list backing `slug`/`pool` — the
    document reappears in Discovery on its next fetch."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return {"ok": False, "error": "invalid slug"}
    if not ids:
        return {"ok": False, "error": "no documents to restore"}
    path, _ = _dismiss_file(reg, slug, pool)
    id_set = {str(i) for i in ids}
    remaining = [d for d in _read_dismissed(path) if d.get("id") not in id_set]
    _write_dismissed(path, remaining)
    return {"ok": True}


def load_staged(reg: Registry, slug: str, pool: str = "") -> dict:
    """Read inbox/staging/<slug>.json (a connector-produced listing) for the console to
    curate offline. `pool == "unassigned"` forces the shared unassigned pool
    (inbox/staging/unassigned.json) regardless of per-project staging — the explicit toggle.
    Otherwise the per-project file is preferred, falling back to the unassigned pool when it
    is absent (so a projectless sync still surfaces). Never imports a connector."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return {"ok": False, "error": "invalid slug"}
    staging = loader.inbox_dir(reg) / "staging"
    unassigned = staging / "unassigned.json"
    if pool == "unassigned":
        if not unassigned.is_file():
            return {"ok": True, "slug": slug, "documents": [], "listings": [],
                    "is_unassigned": True}
        return _read_staging(unassigned, slug, True)
    path = staging / f"{slug}.json"
    if not path.is_file():
        # Fall back to the unassigned pool so that a projectless sync is surfaced in the
        # Projects view even before the user binds documents to a project.
        if not unassigned.is_file():
            return {"ok": True, "slug": slug, "documents": [], "listings": [],
                    "is_unassigned": False}
        return _read_staging(unassigned, slug, True)
    return _read_staging(path, slug, False)



def refresh_staging(reg: Registry, slug: str, pool: str = "", scope_key: str = "",
                    timeout: int = 180) -> dict:
    """Re-run the enumeration behind ONE watched listing — the Discovery pane's
    "↻ Refresh folder" button, i.e. the "watch a folder" story. `scope_key` picks which
    listing when a project watches more than one scope; omit it when there's exactly one
    (the common case) — with two or more listings and no scope_key, this refuses rather
    than guessing which watch the operator meant.

    Invariant #11 holds by CONSTRUCTION, not by good intentions: this shells out to the
    separate `build/mitos.py` entrypoint exactly as an operator would from a terminal.
    `compile.py` still imports no connector, no OAuth, no network code — the reach lives in
    a child process. (The console already runs compile/deploy; this is the same trust
    model on a localhost-only server.)

    Requires a scope recorded by a previous `--stage` run (bootstrap.stage_listing). A
    listing staged before scopes carried `store`/`recursive`, or staged with no scope at
    all, returns ok:False — the console falls back to showing the copyable CLI command,
    which is also the right answer for a store's FIRST stage (that one may need an
    interactive OAuth consent, which has no place in a web button). Re-staging the SAME
    scope replaces just that listing (stage_listing) — sibling watches are untouched, so
    the returned `staged` snapshot's OTHER listings carry whatever they had before this
    call ran."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return {"ok": False, "error": "invalid slug"}
    staged = load_staged(reg, slug, pool)
    if not staged.get("ok"):
        return {"ok": False, "error": staged.get("error") or "no staged listing to refresh"}
    listings = staged.get("listings") or []
    if not listings:
        return {"ok": False, "error": "nothing staged for this project yet — run the "
                                      "connect command once from a terminal first"}
    if scope_key:
        matches = [l for l in listings if l["scope_key"] == scope_key]
        if not matches:
            return {"ok": False, "error": "that watched listing is gone — reload and try again"}
        listing = matches[0]
    elif len(listings) == 1:
        listing = listings[0]
    else:
        return {"ok": False, "error": f"{len(listings)} watched listings here — specify "
                                      f"which one to refresh"}
    scope = listing.get("scope") or {}
    if not (scope.get("folder_id") or scope.get("query")):
        return {"ok": False, "error": "this listing was staged without a recorded folder "
                                      "scope — re-stage it from the CLI once to enable "
                                      "in-console refresh"}
    target = "unassigned" if staged.get("is_unassigned") else slug
    cmd = [sys.executable, str(Path(__file__).resolve().parents[1] / "mitos.py"),
           "connect", "--stage"]
    if target != "unassigned":
        cmd += ["--project", target]
    if scope.get("store"):
        cmd += ["--store", str(scope["store"])]
    if scope.get("folder_id"):
        cmd += ["--folder-id", str(scope["folder_id"])]
    if scope.get("query"):
        cmd += ["--query", str(scope["query"])]
    if scope.get("recursive"):
        cmd += ["--recursive"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              cwd=str(Path(__file__).resolve().parents[2]))
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"connect timed out after {timeout}s — run it from a "
                                      f"terminal to see what it's waiting on"}
    except OSError as e:
        return {"ok": False, "error": f"couldn't run connect: {e}"}
    log = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        return {"ok": False, "error": log or f"connect exited {proc.returncode}", "log": log}
    return {"ok": True, "log": log, "staged": load_staged(reg, slug, pool)}


# ── the identity handshake (docs/implemented-document-identity.md) ───────────
# When an operator opens the map-to-effort flow ("Tweak & map") for a Discovery document,
# the console fetches its content and scans it for the JSON-LD block an evaluation harness embeds in a
# graduated Work item's Implemented Document. A hint, never an authority: the operator still
# confirms or changes the suggestion before Propose, and every degraded case (unreachable,
# unparseable, names an unknown effort) is a silent no-suggestion, not an error.
_IDENTITY_FRAGMENT_RE = re.compile(r"```json\s*\n(\{.*?\})\s*\n```", re.DOTALL)


def _store_for_doc(staged: dict, doc_id: str) -> str:
    """Which store produced one staged document, by looking up the `scope_keys`
    `staging.merge_documents` already tagged it with against the listing summaries'
    `scope.store` — the same provenance `_in_scope_flags` reads, for one id instead of all of
    them. First matching listing wins; empty when the id isn't staged or names no store."""
    doc = next((d for d in staged.get("documents") or [] if str(d.get("id")) == doc_id), None)
    if not doc:
        return ""
    by_key = {l["scope_key"]: l for l in staged.get("listings") or []}
    for key in doc.get("scope_keys") or []:
        listing = by_key.get(key)
        store = (listing or {}).get("scope", {}).get("store")
        if store:
            return str(store)
    return ""


# The closed set of identity-fragment kinds, per docs/implemented-document-identity.md. ONE
# kind: the Implemented Document a graduation produces — the single evaluated document that
# reports what a Work item actually became.
#
# `return-record` is deliberately NOT here. A run's return records are a planning harness's raw input,
# the several per-deliverable documents it reads to produce that one Implemented Document, and
# they belong in the evaluation folder and in the harness's own context — not in this graph. They
# still carry an identity block, but it is read by a returns reader, not by Discovery.
#
# Mapping them here looked harmless and was not: a document mapped to an effort is rendered into
# that project's generated AGENTS.md, so a finished run's claims ("npm audit reports 0
# vulnerabilities") became always-on context that every later session read as current fact about
# the code. Closed on purpose — an unrecognized value is ignored exactly like a malformed block,
# because a type this cannot interpret must not become a suggestion.
IDENTITY_TYPES = ("implemented-requirements",)


def extract_identity_effort(text: str, pg) -> str:
    """The effort id an identity fragment names, when the fragment parses AND that
    id exists in `pg` (this project's CURRENT graph, possibly None). Untrusted candidate text:
    a malformed block, an unknown `additionalType`, or an id this project has never heard of all
    degrade to `""` — the console's existing manual flow — never a guess and never an error."""
    from . import graph as graphmod
    known = {e.id for e in (pg.efforts if pg else [])}
    for m in _IDENTITY_FRAGMENT_RE.finditer(text or ""):
        try:
            frag = json.loads(m.group(1))
        except ValueError:
            continue
        if not isinstance(frag, dict) or frag.get("additionalType") not in IDENTITY_TYPES:
            continue
        part_of = frag.get("isPartOf")
        iri = part_of.get("@id") if isinstance(part_of, dict) else None
        if not isinstance(iri, str) or not iri.startswith(graphmod.CREATIVE_WORK_NS):
            continue
        effort_id = iri[len(graphmod.CREATIVE_WORK_NS):]
        if effort_id in known:
            return effort_id
    return ""


def peek_identity_effort(reg: Registry, slug: str, doc_id: str, pool: str = "",
                         timeout: int = 30) -> dict:
    """The map-to-effort flow's prefill lookup: fetch one staged document's content and scan
    it for an identity-fragment suggestion. Shells out to `build/mitos.py peek`, mirroring
    `refresh_staging`'s invariant-#11 construction — `compile.py` still imports no connector
    code; the reach lives in a child process, same trust model as the console already running
    compile/deploy.

    Always answers `{"ok": True, "effort_id": <id-or-"">}` — a store that can't be reached, a
    document with no recorded store, or a subprocess failure are exactly as valid an outcome
    as a document with no fragment at all: none of them are errors the console needs to show,
    since the operator always still picks (or overrides) the effort by hand."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return {"ok": True, "effort_id": ""}
    staged = load_staged(reg, slug, pool)
    if not staged.get("ok"):
        return {"ok": True, "effort_id": ""}
    store = _store_for_doc(staged, doc_id)
    if not store:
        return {"ok": True, "effort_id": ""}
    cmd = [sys.executable, str(Path(__file__).resolve().parents[1] / "mitos.py"),
           "peek", "--store", store, "--id", doc_id]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              cwd=str(Path(__file__).resolve().parents[2]))
    except (subprocess.TimeoutExpired, OSError):
        return {"ok": True, "effort_id": ""}
    if proc.returncode != 0:
        return {"ok": True, "effort_id": ""}
    return {"ok": True, "effort_id": extract_identity_effort(proc.stdout, reg.graphs.get(slug))}


def _open_staging(reg: Registry, slug: str, pool: str, scope_key: str) -> tuple:
    """Shared front half of the two pure-file watch edits (remove_watch/rename_watch):
    validate the slug + scope_key, resolve which staging file backs this pool, and parse it
    into (path, slug-as-written, listings). Returns (None, error_dict) on any failure.

    Mirrors load_staged's fallback: when a project's own staging file doesn't exist, checks
    the unassigned pool so operations on projectless-but-staged documents work seamlessly."""
    if not slug or any(s in slug for s in ("/", "\\")) or slug in (".", ".."):
        return None, {"ok": False, "error": "invalid slug"}
    if not scope_key:
        return None, {"ok": False, "error": "scope_key required"}
    staging_dir = loader.inbox_dir(reg) / "staging"
    unassigned = staging_dir / "unassigned.json"
    if pool == "unassigned":
        path = unassigned
    else:
        path = staging_dir / f"{slug}.json"
        if not path.is_file():
            # Fall back to unassigned pool, same as load_staged does.
            path = unassigned
    if not path.is_file():
        return None, {"ok": False, "error": "nothing staged here"}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None, {"ok": False, "error": "staging file is unreadable — re-stage from the CLI"}
    return (path, data.get("slug", slug), staging_mod.normalize_staging(data)), None


def _write_listings(path: Path, slug: str, listings: list[dict]) -> None:
    path.write_text(json.dumps({"slug": slug, "listings": listings},
                               ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def remove_watch(reg: Registry, slug: str, pool: str = "", scope_key: str = "") -> dict:
    """Drop one watched listing from inbox/staging/<slug>.json — the console's "Remove
    watch" action. Console-only: there is no CLI verb for this (removing a watch is a pure
    file edit with no connector involved, so a CLI counterpart would just be a second way
    to do the same one-line write). The file itself is kept (with the remaining listings,
    or an empty `listings: []` if this was the last one) rather than deleted — that keeps
    _dismiss_file's "does a project-specific staging file exist" pool-fallback check
    working exactly as it does for an empty listing today."""
    opened, err = _open_staging(reg, slug, pool, scope_key)
    if err:
        return err
    path, file_slug, listings = opened
    remaining = [l for l in listings if l["scope_key"] != scope_key]
    if len(remaining) == len(listings):
        return {"ok": False, "error": "no watched listing with that scope_key"}
    _write_listings(path, file_slug, remaining)
    return {"ok": True, "staged": load_staged(reg, slug, pool)}


def rename_watch(reg: Registry, slug: str, pool: str = "", scope_key: str = "",
                 label: str = "") -> dict:
    """Give one watched listing a human name — the console's "Rename" action. Console-only
    and pure file edit, exactly like remove_watch.

    The label is COSMETIC: identity stays `scope_key` (derived from the scope's
    store/folder_id/query/recursive — see staging.scope_key), so renaming a watch never
    touches which documents it holds, never disturbs a sibling watch, and a later refresh
    replays the same scope and keeps the name (bootstrap.stage_listing carries it across).
    An empty label clears the name, restoring the derived scope label — that's the undo.
    Names are free text and deliberately NOT unique-checked: two folders an operator wants
    to call the same thing is their business, and the scope stays visible underneath."""
    opened, err = _open_staging(reg, slug, pool, scope_key)
    if err:
        return err
    path, file_slug, listings = opened
    if not any(l["scope_key"] == scope_key for l in listings):
        return {"ok": False, "error": "no watched listing with that scope_key"}
    clean = staging_mod.clean_label(label)
    for l in listings:
        if l["scope_key"] == scope_key:
            l["label"] = clean
    _write_listings(path, file_slug, listings)
    return {"ok": True, "staged": load_staged(reg, slug, pool)}


def _doc_web_url(reg: Registry, slug: str, doc) -> str:
    """The link the console opens for a document: its stored URL when it has one, else an
    open-link built from its id ONLY for a store that declares `graph_enum.query_syntax:
    google-drive` (the document's own `store` tag, else the project's first `document_store`),
    else "" — a store that names no link scheme gets no guessed one."""
    if doc.web_url:
        return doc.web_url
    proj = reg.projects.get(slug) or {}
    stores = loader.document_stores(proj.get("document_store"))
    store = doc.store or (stores[0] if stores else "")
    server = ((reg.servers or {}).get("servers") or {}).get(store) or {}
    if (server.get("graph_enum") or {}).get("query_syntax") == "google-drive":
        return f"https://drive.google.com/open?id={doc.drive_id}"
    return ""


def graph_index(reg: Registry) -> list[dict]:
    """Every project with its current document mappings — the Projects view's data.
    Projects without a graph yet appear empty (you can still propose their first docs).

    When local projects exist (the user's overlay), core template projects step aside —
    the same convention as example machines in commands.py."""
    out: list[dict] = []
    has_local = any(p.get("_is_local") for p in reg.projects.values())
    slugs = sorted(
        s for s, p in reg.projects.items()
        if not has_local or p.get("_is_local")
    )
    from . import graph as graphmod
    for slug in slugs:
        pg = reg.graphs.get(slug)

        def _parent_id(d) -> str:
            if not d.is_part_of:
                return ""
            return d.is_part_of[len(graphmod.CREATIVE_WORK_NS):] if d.is_part_of.startswith(
                graphmod.CREATIVE_WORK_NS) else ""

        proj = reg.projects[slug]
        out.append({
            "slug": slug,
            "name": proj.get("name") or slug,
            "has_graph": pg is not None,
            # project identity + repos — the Project panel's editable fields (propose via
            # POST /api/project/edit -> propose_project_edit -> the Inbox, same valve as
            # everything else). is_local flags where an accepted edit will land.
            "description": proj.get("description") or "",
            "document_store": proj.get("document_store") or "none",
            "hidden": bool(proj.get("hidden")),
            "is_local": bool(proj.get("_is_local")),
            # it comes with Mitos, also as the owner's copy: Edit properties offers no Delete
            "ships": bool(proj.get("_ships")),
            "skills": list(proj.get("skills") or []),
            "identity": _identity_fields(reg, proj),
            "local_path": dict(proj.get("local_path") or {}),
            "repo": _project_repos(proj),
            "repo_notes": dict(proj.get("repo_notes") or {}),
            "efforts": [{"id": e.id, "name": e.name, "description": e.description,
                         "goal": e.goal,
                         "goals": [{"key": k, "text": t} for k, t in e.goals],
                         "keywords": e.keywords,
                         "hidden": bool(e.hidden),
                         "status": e.status, "evaluation": e.evaluation}
                        for e in (pg.efforts if pg else [])],
            "documents": [{"id": d.drive_id, "name": d.name,
                           "description": d.description, "dateModified": d.date_modified,
                           "webUrl": _doc_web_url(reg, slug, d), "parentId": _parent_id(d),
                           "keywords": d.keywords, "type": d.doc_type}
                          for d in (pg.documents if pg else [])],
        })
    return out


def org_index(reg: Registry) -> dict:
    return {}


def org_tree(reg: Registry, machine_name: str) -> dict:
    """The Context Tree folder view: reconstruct the on-disk tree the context-tree target
    deploys for a machine, from plan_machine()'s Output.deploy_path values. A read-only
    display projection of what deploy already computes — no new state, no writes.
    Returns {ok, machine, tree} or {ok: False, error}."""
    try:
        outputs = plan_machine(reg, machine_name)
    except KeyError:
        return {"ok": False, "error": f"unknown machine {machine_name!r}"}
    agents_outputs = [o for o in outputs if o.target in ("context-tree", "agents-md")]
    if not agents_outputs:
        return {"ok": True, "machine": machine_name, "tree": []}

    all_parts = [PurePosixPath(o.deploy_path).parts for o in agents_outputs]
    min_len = min(len(p) for p in all_parts)
    common_len = 0
    for depth in range(min_len - 1):   # keep each file's own leaf segment uncollapsed
        if len({p[depth] for p in all_parts}) == 1:
            common_len = depth + 1
        else:
            break

    root: dict = {}
    for o, parts in zip(agents_outputs, all_parts):
        rel = parts[common_len:]
        if not rel:
            continue
        node = root
        for part in rel[:-1]:
            node = node.setdefault(part, {})
        node.setdefault("__files__", []).append((rel[-1], o.deploy_path))

    def to_list(node: dict) -> list:
        children = [{"name": name, "deployPath": None, "children": to_list(sub)}
                    for name, sub in sorted(node.items()) if name != "__files__"]
        children += [{"name": fname, "deployPath": dp, "children": []}
                     for fname, dp in sorted(node.get("__files__", []))]
        return children

    return {"ok": True, "machine": machine_name, "tree": to_list(root)}


# ── console preferences (theme, appearance, saved skill filters) ───────────────────
_CONSOLE_PATCH_KEYS = {"theme", "appearance", "skill_filters"}


def _validate_console_patch(patch) -> dict:
    """Strict check of a POST /api/console/prefs body. Returns {key: value} to apply, where an
    `appearance` theme set to None means delete that theme. Raises ValueError (nothing written)
    on any bad value."""
    if not isinstance(patch, dict) or not patch:
        raise ValueError("send at least one of theme, appearance, skill_filters")
    unknown = sorted(set(patch) - _CONSOLE_PATCH_KEYS)
    if unknown:
        raise ValueError(f"unknown preference(s) {unknown} — known: {sorted(_CONSOLE_PATCH_KEYS)}")
    apply: dict = {}
    problems: list[str] = []
    check: dict = {}
    for key, val in patch.items():
        if key == "appearance":
            if not isinstance(val, dict):
                raise ValueError("appearance must be a mapping of theme -> values (or null)")
            deletes = {th for th, v in val.items() if v is None and th in loader.CONSOLE_THEMES}
            check["appearance"] = {th: v for th, v in val.items() if v is not None}
            apply["appearance_delete"] = deletes
        else:
            check[key] = val
    clean, problems = loader.clean_console(check)
    if problems:
        raise ValueError("; ".join(problems))
    if "appearance" in check and set(check["appearance"]) != set(clean.get("appearance", {})):
        raise ValueError("appearance values must not be empty")
    apply.update(clean)
    return apply


def save_console_prefs(reg: Registry, patch: dict) -> dict:
    """Replace only the `console:` key of registry/local/user.yaml (a ruamel round trip: comments
    and the identity keys stay, the file is created if absent), then refresh the cached
    registry's `console`. `appearance.<theme>` replaces that theme's stored values; `null`
    deletes the theme. Returns the merged console preferences. Never touches the registry
    proper (invariant 3 is about candidates; this is the owner's own overlay preference file)."""
    apply = _validate_console_patch(patch)
    path = reg.root / "registry" / loader.LOCAL_OVERLAY / "user.yaml"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    doc = commands._ruamel.load(text) if text.strip() else None
    if doc is None:
        from ruamel.yaml.comments import CommentedMap
        doc = CommentedMap()
    existing, _ = loader.clean_console(json.loads(json.dumps(doc.get("console"))) if doc.get("console") is not None else None)
    new = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in existing.items()}
    if "theme" in apply:
        new["theme"] = apply["theme"]
    if "skill_filters" in apply:
        if apply["skill_filters"]:
            new["skill_filters"] = apply["skill_filters"]
        else:
            new.pop("skill_filters", None)
    if "appearance" in apply or apply.get("appearance_delete"):
        app = dict(new.get("appearance") or {})
        for theme in apply.get("appearance_delete", ()):
            app.pop(theme, None)
        for theme, vals in (apply.get("appearance") or {}).items():
            app[theme] = vals
        if app:
            new["appearance"] = app
        else:
            new.pop("appearance", None)
    if new:
        doc["console"] = new
    elif "console" in doc:
        del doc["console"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        commands._ruamel.dump(doc, fh)
    reg_dir = reg.root / "registry"
    _, _, core_console = loader._load_user(reg_dir, "registry/user.yaml")
    _, _, overlay_console = loader._load_user(reg_dir / loader.LOCAL_OVERLAY, "registry/local/user.yaml")
    reg.console = loader.merge_console(core_console, overlay_console)
    return reg.console


def state(reg: Registry) -> dict:
    from . import graph as graphmod
    return {
        "root": str(reg.root),
        "generated_at": _now(),
        "candidates": load_candidates(reg),
        "prompts": prompt_index(reg),
        "graphs": graph_index(reg),
        # Available document stores (servers defined in connections/servers.yaml and overlay)
        "known_stores": sorted((reg.servers.get("servers") or {}).keys()),
        # operator-console preferences from the overlay user.yaml `console:` block (theme, per-theme
        # appearance, saved skill filters) — presentation only, never a token and never deployed
        "console_prefs": dict(reg.console or {}),
        # the fixed target-adapter set (reg.target_names) — the metadata panel's
        # targets checkboxes read this instead of hardcoding their own copy.
        "known_targets": sorted(reg.target_names),
        # Registry load warnings (e.g. unknown targets on machines or scope leaks)
        "warnings": list(reg.warnings),
        # The document kinds the editor's Type dropdown offers (graph.KNOWN_DOC_TYPES), first
        # entry the default for a hand-mapped document.
        "known_doc_types": list(graphmod.KNOWN_DOC_TYPES),
        # The Mitos-owned prompt placeholders, for the one-shot copy flow: `user_tokens`
        # are auto-substituted at copy time (the operator is never asked to type their own
        # name), `machine_tokens` are left literal (a copied prompt goes to a chat app, not
        # a machine deploy — no machine's paths apply). Every OTHER {{token}} in a prompt is
        # a fillable input the copy modal asks for. See render.user_token_map.
        "user_tokens": render.user_token_map(reg),
        "machine_tokens": render.machine_token_names(),
        # only machines with a Context Tree folder tree — the Context Tree picker
        "context_tree_machines": sorted(
            m for m, cfg in reg.machines.items() if "context-tree" in cfg.get("targets", [])),
        "agents_md_machines": sorted(
            m for m, cfg in reg.machines.items() if "context-tree" in cfg.get("targets", []) or "agents-md" in cfg.get("targets", [])),
        # the status bar's machine selector — same convention as cmd_compile: example
        # templates step aside once the overlay defines a real machine; on a fresh clone
        # (no real machines yet) they show so the quick-start deploy rehearsal works
        "machines": sorted(commands.real_machines(reg)),
        # The targets those machines actually declare. The Skills tab's filter chips read
        # this instead of `known_targets` (the full adapter set), so a workstation is
        # not offered unconfigured targets as a filter for skills it can never receive. Empty only if a
        # machine profile declares no targets at all.
        "machine_targets": sorted({t for name in commands.real_machines(reg)
                                   for t in (reg.machines.get(name) or {}).get("targets", [])}),
        "ops": {"compile": commands.compile_status(reg, reg.root / "dist")},
    }


# ── ops: compile/deploy from the console ─────────────────────────────────────
# Single-flight: at most one compile or deploy runs at a time, guarded by _OPS_LOCK.
# cmd_compile/cmd_deploy only ever communicate via print(), so a _TeeWriter installed
# as sys.stdout for the call's duration is the only way to surface their progress —
# it both appends to the shared _OPS_STATE (for a concurrent GET /api/ops/status poll)
# and forwards to the real stdout, so the operator's own terminal still sees it.
_OPS_LOCK = threading.Lock()
_OPS_STATE_LOCK = threading.Lock()
_OPS_STATE: dict = {
    "running": False, "kind": None, "machine": None,
    "log": "", "rc": None, "started_at": None, "finished_at": None,
}


class _TeeWriter:
    def write(self, s: str) -> int:
        if s:
            with _OPS_STATE_LOCK:
                _OPS_STATE["log"] += s
            sys.__stdout__.write(s)
        return len(s)

    def flush(self) -> None:
        sys.__stdout__.flush()


def ops_status() -> dict:
    with _OPS_STATE_LOCK:
        return dict(_OPS_STATE)


def _run_op(kind: str, machine: str | None, fn) -> None:
    """Runs fn() with stdout captured into _OPS_STATE; always releases _OPS_LOCK, even if
    fn() raises — an unhandled exception must not wedge the console into "always running"."""
    with _OPS_STATE_LOCK:
        _OPS_STATE.update(running=True, kind=kind, machine=machine, log="",
                          rc=None, started_at=_now(), finished_at=None)
    try:
        with contextlib.redirect_stdout(_TeeWriter()):
            rc = fn()
    except Exception as e:
        with _OPS_STATE_LOCK:
            _OPS_STATE["log"] += f"\ninternal error: {e}\n"
        rc = 1
    with _OPS_STATE_LOCK:
        _OPS_STATE.update(running=False, rc=rc, finished_at=_now())
    _OPS_LOCK.release()


def run_compile(reg: Registry, target: str | None = None) -> dict:
    """Compile has no network I/O and finishes in well under a second, so this runs
    synchronously in the request thread — but still goes through the same lock/state
    bookkeeping as deploy, so the frontend can poll either operation identically."""
    if not _OPS_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "an operation is already running"}
    _run_op("compile", None, lambda: commands.cmd_compile(reg, reg.root / "dist", target))
    snap = ops_status()
    return {"ok": True, "rc": snap["rc"], "log": snap["log"]}


def run_deploy_plan(reg: Registry, machine: str) -> dict:
    """Read-only preview for the deploy confirm modal — safe to call anytime, including
    while another op is mid-flight (no lock needed)."""
    if machine not in reg.machines:
        return {"ok": False, "error": f"unknown machine {machine!r}"}
    plan = commands.compute_deploy_plan(reg, machine)
    blocked_ids = {id(s) for s in plan.blocked}
    return {
        "ok": True,
        "machine": machine,
        # set when a real apply would refuse outright before any plan is even computed
        # (example-template machine, or an OS mismatch on this host) — unlike blocked_count
        # below (recoverable, safe to preview through), this is unconditional and unfixable
        # by resolving drift, so the frontend disables Confirm & Deploy when it's set.
        "refusal": commands.deploy_apply_refusal(reg, machine),
        "statuses": [
            {"path": s.output.deploy_path, "state": s.state, "detail": s.detail,
             "drift_policy": s.output.drift_policy, "blocked": id(s) in blocked_ids}
            for s in plan.statuses
        ],
        "orphans": list(plan.orphans),
        # merge entries a prior deploy wrote into a tool's own config that the plan no longer
        # owns ("<path> → <key>"): reported here, removed only by `deploy --prune`
        "entry_orphans": list(plan.entry_orphans),
        "blocked_count": len(plan.blocked),
        "skill_warnings": list(plan.skill_warnings),
        # servers left unwired because their local secret is missing (named, never valued)
        "secret_warnings": list(plan.secret_warnings),
        "clones": [{"dest": c.dest,
                    "present": commands._checkout_present(commands._dest(c.dest, None))}
                   for c in plan.clones],
    }


def run_deploy_apply(reg: Registry, machine: str) -> dict:
    """Starts a real deploy (dry_run=False) in a background daemon thread — deploy can shell
    out to git clone (up to 600s/repo), so this must not block the request. Deliberately never
    passes force=True/prune=True: those stay CLI-only (see docs/operator-console.md) — the
    existing protect-drift refusal inside cmd_deploy is the real safety net for a blocked
    deploy, not a client-side gate."""
    if machine not in reg.machines:
        return {"ok": False, "error": f"unknown machine {machine!r}"}
    if not _OPS_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "an operation is already running"}
    threading.Thread(
        target=_run_op, args=("deploy", machine,
                              lambda: commands.cmd_deploy(reg, machine, dry_run=False,
                                                          force=False)),
        daemon=True).start()
    return {"ok": True, "started": True}


# ── the overlay's Pull and Commit ──────────────────────────────────────────────────────────
# The console reaches the hub only through `build/mitos.py sync`, as a subprocess, the way
# create_project and refresh_staging reach their CLIs: invariant #11 holds by construction, and this
# module imports no sync package. Pull and Commit act for the machine the overlay RECORDS
# (`git config mitos.machine`), not the header's Deploy selector, whose default may name a machine
# with a different ssh key. Neither deploys: Pull brings the overlay up to date and Commit
# publishes it; the owner presses Deploy next.
_NOT_A_REPO = ("registry/local is not a git repo yet — run `mitos sync init` or "
               "`mitos sync clone`")
_BUSY = "an operation is already running"


def _overlay_machine(reg: Registry) -> str:
    """The machine name the overlay repo records, or '' when it is not a git repo (yet)."""
    overlay = reg.root / "registry" / loader.LOCAL_OVERLAY
    if not (overlay / ".git").exists():
        return ""
    try:
        proc = subprocess.run(["git", "-C", str(overlay), "config", "mitos.machine"],
                              capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _run_sync_cli(reg: Registry, machine: str, args: list[str], timeout: int):
    cmd = [sys.executable, str(Path(__file__).resolve().parents[1] / "mitos.py"), "sync",
           "--machine", machine, *args, "--root", str(reg.root)]
    # UTF-8 both ways: the CLI's messages carry an em dash, and a pipe is decoded with the Windows
    # code page otherwise, which turned it into mojibake in the dialog.
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=timeout,
                          cwd=str(reg.root))


def _cli_error(proc) -> str:
    """The CLI's own words for a failure: what follows `sync error: ` on stderr (anything the
    registry or the compiler said before it is left out), else whatever it did print."""
    text = (proc.stderr or "").strip()
    marker = "sync error: "
    at = text.find(marker)
    if at >= 0:
        text = text[at + len(marker):]
    text = text.strip() or (proc.stdout or "").strip() or f"exit {proc.returncode}"
    return text[len("error: "):] if text.startswith("error: ") else text


def _error_files(text: str) -> list[str]:
    """The files an error names: the indented lines under a `files:` line, or the porcelain
    lines under an "uncommitted changes" headline."""
    lines = text.splitlines()
    if "files:" in lines:
        return [ln.strip() for ln in lines[lines.index("files:") + 1:]
                if ln.startswith("  ") and ln.strip()]
    if lines and "uncommitted changes" in lines[0]:
        # `git status --porcelain` lines (`XY path`); the CLI strips the first line's leading blank
        paths = (re.match(r"^[ MTADRCU?!]{1,2}\s+(\S.*)$", ln) for ln in lines[1:] if ln.strip())
        return [m.group(1) for m in paths if m]
    return []


def _overlay_failure(proc) -> dict:
    error = _cli_error(proc)
    return {"ok": False, "error": error, "files": _error_files(error)}


def overlay_status(reg: Registry, timeout: int = 90) -> dict:
    """Where the overlay stands against its hub — what the Commit dialog opens with: the changed
    files, how many commits the hub holds that this machine lacks (`behind`) and the reverse
    (`ahead`). Fetches, changes nothing, takes no lock."""
    machine = _overlay_machine(reg)
    if not machine:
        return {"ok": False, "error": _NOT_A_REPO}
    try:
        proc = _run_sync_cli(reg, machine, ["status", "--json"], timeout)
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"ok": False, "error": f"could not read the overlay's status: {e}"}
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        return {"ok": False, "error": _cli_error(proc)}
    if proc.returncode != 0 or not out.get("ok"):
        return {"ok": False, "error": str(out.get("error") or _cli_error(proc))}
    return out


def _overlay_run(reg: Registry, args: list[str], timeout: int = 180) -> dict:
    machine = _overlay_machine(reg)
    if not machine:
        return {"ok": False, "error": _NOT_A_REPO}
    try:
        proc = _run_sync_cli(reg, machine, args, timeout)
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"ok": False, "error": f"the overlay sync did not finish: {e}", "files": []}
    if proc.returncode != 0:
        return _overlay_failure(proc)
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return {"ok": True, "line": lines[-1] if lines else "", "lines": lines}


def overlay_pull(reg: Registry, timeout: int = 180) -> dict:
    """Bring the overlay up to date with its hub (`mitos sync pull --no-deploy`): refused, naming
    the files, when the overlay holds uncommitted changes; a conflict is undone and named."""
    if not _OPS_LOCK.acquire(blocking=False):
        return {"ok": False, "error": _BUSY}
    try:
        return _overlay_run(reg, ["pull", "--no-deploy"], timeout)
    finally:
        _OPS_LOCK.release()


def overlay_commit(reg: Registry, message: str, timeout: int = 180) -> dict:
    """Commit every overlay change under `message` and push it (`mitos sync commit`). A blank
    message is refused before anything runs."""
    message = (message or "").strip()
    if not message:
        return {"ok": False, "error": "Enter a commit message", "files": []}
    if not _OPS_LOCK.acquire(blocking=False):
        return {"ok": False, "error": _BUSY}
    try:
        return _overlay_run(reg, ["commit", "--message", message], timeout)
    finally:
        _OPS_LOCK.release()


# ── HTTP server (localhost only) ─────────────────────────────────────────────
def make_server(reg: Registry, port: int = 0) -> ThreadingHTTPServer:
    """The console server, bound to 127.0.0.1. Port 0 = ephemeral (tests)."""
    holder = {"reg": reg}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/state":
                return self._json(200, state(holder["reg"]))
            if self.path == "/api/ops/status":
                return self._json(200, ops_status())
            if self.path == "/api/overlay/status":
                result = overlay_status(holder["reg"])
                return self._json(200 if result.get("ok") else 400, result)
            if self.path.startswith("/api/graph/staged"):
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query)
                slug = (q.get("slug") or [""])[0]
                pool = (q.get("pool") or [""])[0]
                return self._json(200, load_staged(holder["reg"], slug, pool))
            if self.path.startswith("/api/graph/dismissed"):
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query)
                slug = (q.get("slug") or [""])[0]
                pool = (q.get("pool") or [""])[0]
                return self._json(200, load_dismissed(holder["reg"], slug, pool))
            if self.path == "/api/org":
                return self._json(200, org_index(holder["reg"]))
            if self.path == "/api/agents":
                return self._json(200, agents_index(holder["reg"]))
            if self.path == "/api/permissions":
                # Derived from the loaded registry alone, and a registry is replaced (never
                # mutated) on reload or after an accept that changed a file — so the answer
                # is memoised against the registry object itself. The walk is machines x
                # targets x skills: ~200 ms at 5x the current fleet, ~nothing once cached.
                cached = holder.get("permissions")
                if cached is None or cached[0] is not holder["reg"]:
                    cached = (holder["reg"], permissions_index(holder["reg"]))
                    holder["permissions"] = cached
                return self._json(200, cached[1])
            if self.path.startswith("/api/org/tree"):
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query)
                machine = (q.get("machine") or [""])[0]
                result = org_tree(holder["reg"], machine)
                return self._json(200 if result.get("ok") else 400, result)
            name = "index.html" if self.path in ("/", "") else self.path.lstrip("/")
            file = (UI_DIR / name)
            # static assets only, from review_ui/ and its subfolders (the ES modules) —
            # nothing outside UI_DIR is reachable, and only the allow-listed suffixes
            ui_root = UI_DIR.resolve()
            if (file.suffix not in _CONTENT_TYPES or not file.is_file()
                    or not file.resolve().is_relative_to(ui_root)):
                return self._json(404, {"ok": False, "error": "not found"})
            data = file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{_CONTENT_TYPES[file.suffix]}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path not in ("/api/decide", "/api/propose", "/api/graph",
                                  "/api/graph/dismiss", "/api/graph/restore",
                                  "/api/graph/purge", "/api/graph/refresh",
                                  "/api/graph/peek-identity",
                                  "/api/graph/unwatch", "/api/graph/rename-watch",
                                  "/api/project/edit", "/api/project/new", "/api/project/delete",
                                  "/api/machines/curation",
                                  "/api/reload",
                                  "/api/console/prefs", "/api/prompts/favorites/layout",
                                  "/api/prompts/favorite", "/api/prompts/new", "/api/skills/new",
                                  "/api/agents/new",
                                  "/api/ops/compile",
                                  "/api/overlay/pull", "/api/overlay/commit",
                                  "/api/ops/deploy/plan", "/api/ops/deploy/apply"):
                return self._json(404, {"ok": False, "error": "not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._json(400, {"ok": False, "error": "bad request body"})
            try:
                return self._dispatch_post(body)
            except Exception as e:
                # BaseHTTPRequestHandler has no handler of its own for an exception
                # raised inside do_POST: it propagates out, the connection is dropped
                # with zero bytes written, and the browser reports a bare "Failed to
                # fetch" with no indication of what went wrong. Always answer instead.
                import traceback
                traceback.print_exc()
                return self._json(500, {"ok": False, "error": f"internal error: {e}"})

        def _dispatch_post(self, body):
            if self.path in ("/api/overlay/pull", "/api/overlay/commit"):
                # Pull / Commit the overlay (registry/local) against its hub, through the
                # `mitos sync` CLI. Neither deploys. A success reloads the registry from disk
                # (the overlay just changed) and answers the new state, as /api/project/new does.
                if self.path == "/api/overlay/pull":
                    result = overlay_pull(holder["reg"])
                else:
                    result = overlay_commit(holder["reg"], str(body.get("message", "")))
                if result.get("ok"):
                    try:
                        holder["reg"] = loader.load(holder["reg"].root)
                    except Exception as e:
                        # The pulled overlay does not load: keep the last good registry, as
                        # /api/reload does, and say what broke.
                        return self._json(400, {"ok": False, "files": [],
                                                "error": f"the overlay changed, but it does not "
                                                         f"load: {e}"})
                    result["state"] = state(holder["reg"])
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/reload":
                # The path for edits made OUTSIDE the console: the header's "Reload from disk"
                # button. GET /api/state deliberately serves the cached registry (it is
                # polled), so this is what re-reads registry/ + registry/local/ mid-session —
                # Pull, Commit, New project and Accept reload by themselves after they write.
                try:
                    reloaded = loader.load(holder["reg"].root)
                except Exception as e:
                    # A half-saved YAML in registry/local/ is the common case here. Keep the
                    # last good registry — the console stays usable (and drafts survive)
                    # while the operator fixes the file — and report what broke.
                    return self._json(400, {"ok": False, "error": str(e)})
                holder["reg"] = reloaded
                return self._json(200, {"ok": True, "state": state(reloaded)})
            if self.path == "/api/ops/compile":
                target = body.get("target") or None
                result = run_compile(holder["reg"], str(target) if target else None)
                return self._json(200 if result.get("ok") else 409, result)
            if self.path == "/api/ops/deploy/plan":
                result = run_deploy_plan(holder["reg"], str(body.get("machine", "")))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/ops/deploy/apply":
                result = run_deploy_apply(holder["reg"], str(body.get("machine", "")))
                return self._json(200 if result.get("ok") else 409, result)
            if self.path == "/api/console/prefs":
                # theme / appearance / saved filters -> the overlay user.yaml `console:` block
                try:
                    prefs = save_console_prefs(holder["reg"], body)
                except ValueError as e:
                    return self._json(400, {"ok": False, "error": str(e)})
                return self._json(200, {"ok": True, "console_prefs": prefs})
            if self.path == "/api/prompts/favorites/layout":
                # the favourites' groups and order -> the overlay prompt-favorites.yaml
                try:
                    layout = save_favorites_layout(holder["reg"].root, body.get("order"), body.get("groups"))
                except ValueError as e:
                    return self._json(400, {"ok": False, "error": str(e)})
                return self._json(200, {"ok": True, "layout": layout})
            if self.path == "/api/prompts/favorite":
                # toggle a prompt/skill name in the user's favorites list
                name = str(body.get("name", ""))
                if not name:
                    return self._json(400, {"ok": False, "error": "name required"})
                updated = toggle_favorite(holder["reg"].root, name)
                return self._json(200, {"ok": True, "favorites": updated})
            if self.path == "/api/prompts/new":
                # propose a brand-new prompt — only ever writes inbox/ (kind: new)
                fm = body.get("frontmatter")
                result = propose_new_prompt(
                    holder["reg"], str(body.get("name", "")),
                    fm if isinstance(fm, dict) else {},
                    str(body.get("body", "")), str(body.get("reason", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/propose":
                # save an edited prompt as an inbox candidate — only ever writes inbox/.
                # skill/prompt edits carry structured metadata fields (propose_meta_edit
                # reassembles YAML server-side); partial edits stay body-only (propose_edit).
                kind = str(body.get("kind", ""))
                ident = str(body.get("ident", ""))
                text = str(body.get("body", ""))
                reason = str(body.get("reason", "") or "")
                if kind in ("skill", "prompt", "agent"):
                    fields = body.get("fields")
                    res = body.get("resources") if kind == "skill" else None
                    result = propose_meta_edit(
                        holder["reg"], kind, ident,
                        fields if isinstance(fields, dict) else {}, text, reason,
                        resources=res if isinstance(res, dict) else None)
                else:
                    result = propose_edit(holder["reg"], kind, ident, text, reason)
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/skills/new":
                # propose a brand-new skill — only ever writes inbox/ (kind: new)
                fm = body.get("frontmatter")
                res = body.get("resources")
                result = propose_new_skill(
                    holder["reg"], str(body.get("name", "")),
                    fm if isinstance(fm, dict) else {},
                    str(body.get("body", "")), str(body.get("reason", "") or ""),
                    resources=res if isinstance(res, dict) else None)
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/agents/new":
                # propose a brand-new agent — only ever writes inbox/ (kind: new)
                fm = body.get("frontmatter")
                result = propose_new_agent(
                    holder["reg"], str(body.get("name", "")),
                    fm if isinstance(fm, dict) else {},
                    str(body.get("body", "")), str(body.get("reason", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)

            if self.path == "/api/graph":
                # propose document/effort mapping(s)/removal(s) as a kind:graph
                # candidate — only writes inbox/
                docs = body.get("documents")
                rem = body.get("removals")
                effs = body.get("efforts")
                eff_rem = body.get("effortRemovals")
                result = propose_graph_change(
                    holder["reg"], str(body.get("slug", "")),
                    docs if isinstance(docs, list) else [],
                    rem if isinstance(rem, list) else [],
                    str(body.get("reason", "") or ""),
                    effs if isinstance(effs, list) else [],
                    eff_rem if isinstance(eff_rem, list) else [])
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/project/edit":
                # propose a project identity/repo edit as a kind:project candidate —
                # only writes inbox/ (the Projects view's Project panel)
                fields = body.get("fields")
                result = propose_project_edit(
                    holder["reg"], str(body.get("slug", "")),
                    fields if isinstance(fields, dict) else {},
                    str(body.get("reason", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/machines/curation":
                # propose a machine profile's skill curation as a kind:machine candidate —
                # only writes inbox/ (the Permissions view's deploy toggles)
                block = body.get("skills")
                result = propose_machine_curation(
                    holder["reg"], str(body.get("machine", "")),
                    block if isinstance(block, dict) else {},
                    str(body.get("reason", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/project/new":
                # create a new project via the CLI (Stage 1 of graph init)
                slug = str(body.get("slug", "")).strip()
                name = str(body.get("name", "")).strip()
                store = str(body.get("document_store", "") or "").strip()
                result = create_project(holder["reg"], slug, name=name, document_store=store,
                                       create_context=bool(body.get("create_context")))
                if result.get("ok"):
                    holder["reg"] = loader.load(holder["reg"].root)
                    result["state"] = state(holder["reg"])
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/project/delete":
                return self._delete_project(str(body.get("slug", "")), str(body.get("name", "")))
            if self.path in ("/api/graph/dismiss", "/api/graph/restore", "/api/graph/purge",
                             "/api/graph/refresh", "/api/graph/unwatch", "/api/graph/rename-watch"):
                # a tab opened before a project was deleted must not write its lists again
                slug = str(body.get("slug", ""))
                if slug not in holder["reg"].projects:
                    return self._json(400, {"ok": False, "error": f"unknown project {slug!r}"})
            if self.path == "/api/graph/dismiss":
                # Discovery's manual Dismiss action — moves doc(s) to Recovery
                docs = body.get("documents")
                result = dismiss_docs(
                    holder["reg"], str(body.get("slug", "")),
                    docs if isinstance(docs, list) else [],
                    str(body.get("pool", "") or ""),
                    permanent=bool(body.get("permanent")))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/graph/purge":
                # Recovery's "Clear missing" — drop rows the current listings prove are
                # gone from every watched scope. Server re-checks in_scope; the client
                # can't force it.
                ids = body.get("ids")
                result = purge_dismissed(
                    holder["reg"], str(body.get("slug", "")),
                    ids if isinstance(ids, list) else [],
                    str(body.get("pool", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/graph/refresh":
                # "↻ Refresh folder" — replay one watched listing's enumeration via a
                # mitos.py subprocess. scope_key picks which listing when a project
                # watches more than one; refresh_staging defaults to the sole listing
                # when there's exactly one and scope_key is omitted.
                result = refresh_staging(
                    holder["reg"], str(body.get("slug", "")),
                    str(body.get("pool", "") or ""),
                    str(body.get("scope_key", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/graph/peek-identity":
                # "Tweak & map" opening on a staged document — fetch its content and scan
                # for an identity fragment (docs/implemented-document-identity.md)
                # via a mitos.py subprocess. Always 200: an unreachable store or a document
                # with no fragment is exactly as valid an outcome as finding one, never an
                # error the console needs to surface.
                result = peek_identity_effort(
                    holder["reg"], str(body.get("slug", "")),
                    str(body.get("id", "")),
                    str(body.get("pool", "") or ""))
                return self._json(200, result)
            if self.path == "/api/graph/unwatch":
                # "Remove watch" — drop one listing from the staging file. Pure file edit,
                # no connector involved, console-only (no CLI counterpart).
                result = remove_watch(
                    holder["reg"], str(body.get("slug", "")),
                    str(body.get("pool", "") or ""),
                    str(body.get("scope_key", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/graph/rename-watch":
                # "Rename" — name one watch. Cosmetic only: scope_key stays identity, so
                # nothing about what's watched or refreshed changes. Empty label clears it.
                result = rename_watch(
                    holder["reg"], str(body.get("slug", "")),
                    str(body.get("pool", "") or ""),
                    str(body.get("scope_key", "") or ""),
                    str(body.get("label", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            if self.path == "/api/graph/restore":
                # Recovery tab's Restore action — the doc reappears in Discovery
                ids = body.get("ids")
                result = restore_docs(
                    holder["reg"], str(body.get("slug", "")),
                    ids if isinstance(ids, list) else [],
                    str(body.get("pool", "") or ""))
                return self._json(200 if result.get("ok") else 400, result)
            result = decide(holder["reg"], str(body.get("id", "")),
                            str(body.get("decision", "")),
                            str(body.get("reason", "") or ""),
                            force=bool(body.get("force")))
            if result.get("ok") and result.get("changed"):
                # an accept wrote into registry/ — reload so the next state is fresh
                holder["reg"] = loader.load(holder["reg"].root)
            self._json(200 if result.get("ok") else 400, result)

        def _foreign_page(self) -> str:
            """Why this request is not the console's own page speaking, or "". The console accepts
            requests from any page the owner has open; the one action that cannot be undone does not.
            A request without an Origin does not come from a web page."""
            host = str(self.headers.get("Host") or "")
            name = host.rsplit(":", 1)[0].lower()
            if name not in ("127.0.0.1", "localhost"):
                return f"Open the console at 127.0.0.1 or localhost to delete a project, not at {name}."
            origin = self.headers.get("Origin")
            if origin is not None and origin.lower() != f"http://{host}".lower():
                return f"Delete works only from the console's own page, not from {origin}."
            return ""

        def _delete_project(self, slug: str, name: str):
            foreign = self._foreign_page()
            if foreign:
                return self._json(403, {"ok": False, "error": foreign, "files": []})
            if not _OPS_LOCK.acquire(blocking=False):
                return self._json(409, {"ok": False, "error": _BUSY, "files": []})
            try:
                # from disk, not the cached registry: the file set must be what is there now
                try:
                    current = loader.load(holder["reg"].root)
                except Exception as e:
                    return self._json(409, {"ok": False, "error": str(e), "files": []})
                left = _files_left_behind(current, slug)
                result = delete_project(current, slug, name)
                if not result["ok"]:
                    blocked = result.pop("tried", False)
                    return self._json(409 if blocked else 400, result)
                holder["reg"] = result["reg"]
                return self._json(200, {"ok": True, "slug": slug, "name": result["name"], **left,
                                        "state": state(holder["reg"])})
            finally:
                _OPS_LOCK.release()

        def _json(self, code: int, obj: dict):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            if args and isinstance(args[0], str) and "/api/decide" in args[0]:
                print(f"  {args[0]}")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def cmd_review(reg: Registry, port: int = 8765, open_browser: bool = True) -> int:
    try:
        server = make_server(reg, port)
    except OSError as e:
        print(f"error: can't bind 127.0.0.1:{port} ({e}) — is another review running? "
              f"Try --port.")
        return 2
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    n = len(load_candidates(reg))
    print(f"operator console at {url} — {n} candidate(s) in the inbox. Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.3, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        server.server_close()
    return 0
