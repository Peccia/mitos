"""The compiler verbs: compile, deploy, diff, adopt, harvest.

classify_output() is the shared three-way comparison (render vs. lockfile vs. disk).
Deploy-safety invariants (Phase 4a):
  - a drifted file is captured into inbox/ before it is ever overwritten;
  - a machine profile only deploys on a matching OS, unless sandboxed via --root;
  - env outputs merge their .local overlay at deploy time — secrets never enter dist/.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field, replace
from io import StringIO
from pathlib import Path, PurePosixPath

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from . import loader, lockfile, planner, render, selfdoc, sshkey, tomlmerge
from .io import (dump_json, expand, read_server_secrets, safe_rel, sha256, write_bytes,
                 write_text, write_text_atomic, zip_bytes, zip_bytes_multiple)
from .loader import Registry
from .planner import CloneSpec, Output, plan_clones, plan_machine, skill_deploy_warnings

_ruamel = YAML()
_ruamel.preserve_quotes = True
_ruamel.width = 4096


DECISIONS = "decisions.jsonl"        # the inbox's decision log (written by review.py, read here)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_os() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def _dest(deploy_path: str, root: Path | None) -> Path:
    """Sandbox-aware destination: under --root, mirror the path via safe_rel."""
    return (root / safe_rel(deploy_path)) if root is not None else expand(deploy_path)


def _machine_outputs(reg: Registry, machine: str, *,
                     secrets: bool = False) -> tuple[list[Output], list[str]]:
    """Plan a machine's outputs with env templates materialized (overlay merged).

    With `secrets=True` — only a deploy plan — each wired MCP server's local secret values
    (`.local/<server>.env`, `io.read_server_secrets`) are resolved into its harness entries;
    a server missing one is left unwired and named in the second return value, one
    `server '<s>' needs secret '<NAME>', missing from <file> — left unwired` per gap. Compile,
    the console's views, diff and harvest plan without secrets, so a `${NAME}` placeholder
    never turns into a value outside a deploy."""
    values = None
    warnings: list[str] = []
    if secrets:
        values = {key: read_server_secrets(reg.root, key, server)
                  for key, server in planner.wired_servers(reg, machine)[0].items()}
        _, gaps = planner.wired_servers(reg, machine, values)
        warnings = [f"server '{g['server']}' needs secret '{g['missing']}', missing from "
                    f"{g['file']} — left unwired" for g in gaps]
    outputs = [(_materialize_env(reg, o) if o.kind == "env" else o)
               for o in plan_machine(reg, machine, values)]
    return outputs, warnings


def _materialize_env(reg: Registry, o: Output) -> Output:
    """Merge the `.local/` overlay over an env template, at deploy/diff time only."""
    overlay_text = None
    if o.env_local:
        p = reg.root / o.env_local
        if p.is_file():
            overlay_text = p.read_text(encoding="utf-8")
        else:
            print(f"  warn: no overlay at {o.env_local} — "
                  f"template values only for {o.deploy_path}")
    return replace(o, content=render.merge_env(o.content, overlay_text))


def _payload(o: Output) -> bytes:
    """The exact bytes this output materializes as (zip kinds derive deterministic
    archive bytes from the member text; everything else is UTF-8 text). A zip with
    `zip_members` set (a skill bundling examples/scripts) packs every member; otherwise
    it's the single-member SKILL.md-only zip."""
    if o.kind == "zip":
        if o.zip_members:
            return zip_bytes_multiple(o.zip_members)
        return zip_bytes(o.zip_member, o.content)
    return o.content.encode("utf-8")


def _live_hash(o: Output, dest: Path) -> str:
    """Compute live file hash. To prevent Git's core.autocrlf on Windows from
    falsely flagging plain-text files as drifted, we read all non-zip files as
    text (which automatically normalizes CRLF to LF) before hashing.
    """
    if o.kind == "zip":
        return sha256(dest.read_bytes())
    try:
        # read_text translates CRLF to LF automatically
        return sha256(dest.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return sha256(dest.read_bytes())


MERGE_KINDS = ("yaml_merge", "json_merge", "toml_merge")


def _captures_drift(output: Output) -> bool:
    # Merge and connection files can hold machine-local credentials.
    return (output.kind not in ("env", "zip", *MERGE_KINDS)
            and output.lane != "connections" and output.drift_policy != "generated")


def _merge_scope(outputs: list[Output]) -> tuple[dict[str, set], dict[str, set]]:
    """What the merge outputs in `outputs` own, per deploy path: (keys, prefixes). A path with
    owned prefixes owns its keys as LISTS those prefixes live in (an allow list), not as
    entries of their own."""
    keys: dict[str, set] = {}
    prefixes: dict[str, set] = {}
    for o in outputs:
        if o.kind in MERGE_KINDS:
            keys.setdefault(o.deploy_path, set()).update(o.owned_keys)
            prefixes.setdefault(o.deploy_path, set()).update(o.owned_prefixes)
    return keys, prefixes


def _stale_entries(prior: dict, planned_keys: dict[str, set], planned_prefixes: dict[str, set],
                   held: dict[str, set] | None = None) -> dict[str, dict]:
    """Merge entries a prior deploy wrote that the plan no longer owns, per path:
    `{path: {"keys": [...], "prefixes": [...]}}`. A key is an `mcpServers.<entry>` the plan no
    longer plans; a prefix is a grant prefix (`mcp(<entry>/`) it no longer plans. The list
    key a prefix lives in is never an entry of its own. `held` names keys/prefixes to treat
    as still planned (a server left unwired for a missing secret keeps its entries)."""
    held = held or {}
    stale: dict[str, dict] = {}
    for path, entry in prior.items():
        if entry.get("kind") not in MERGE_KINDS:
            continue
        pk = set(entry.get("owned_keys") or [])
        pp = set(entry.get("owned_prefixes") or [])
        keep = planned_keys.get(path, set()) | held.get(path, set())
        keep_p = planned_prefixes.get(path, set()) | held.get(path, set())
        keys = sorted(pk - keep) if not pp else []
        prefixes = sorted(pp - keep_p)
        if keys or prefixes:
            stale[path] = {"keys": keys, "prefixes": prefixes}
    return stale


def _merge_record(planned: list[Output], prior: dict | None,
                  pruned_keys: set, pruned_prefixes: set) -> dict | None:
    """The lock record of a merge path: `{kind, drift_policy, owned_keys, owned_prefixes,
    sources}`, no content and no hash — the union of every key and prefix a planned output
    owns and every prior one not pruned in this run. None when it ends empty."""
    prior = prior or {}
    prior_keys = set(prior.get("owned_keys") or [])
    prior_prefixes = set(prior.get("owned_prefixes") or [])
    keys = set(prior_keys - pruned_keys) if not prior_prefixes else set()
    prefixes = prior_prefixes - pruned_prefixes
    for o in planned:
        keys.update(o.owned_keys)
        prefixes.update(o.owned_prefixes)
    if prior_prefixes and prefixes:
        keys.update(prior_keys)               # the lists those prefixes live in
    if not keys and not prefixes:
        return None
    first = planned[0] if planned else None
    scope = {key: prior[key] for key in ("target", "lane", "shared_targets") if key in prior}
    if first:
        scope = _output_scope(first)
        sharers = {name for o in planned for name in (o.target, *o.shared_targets)} - {first.target}
        if sharers:
            scope["shared_targets"] = sorted(sharers)
    return {
        "kind": first.kind if first else prior.get("kind", "json_merge"),
        "drift_policy": first.drift_policy if first else prior.get("drift_policy", "protect"),
        "owned_keys": sorted(keys),
        "owned_prefixes": sorted(prefixes),
        "sources": list(first.sources) if first else list(prior.get("sources") or []),
        **scope,
    }


def _output_scope(output: Output) -> dict:
    return {"target": output.target, "lane": output.lane,
            **({"shared_targets": list(output.shared_targets)} if output.shared_targets else {})}


def _delete_merge_keys(document: dict, keys: list[str]) -> bool:
    changed = False
    for dotted in keys:
        *parents, leaf = dotted.split(".")
        node = document
        for key in parents:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict) and leaf in node:
            del node[leaf]
            changed = True
    return changed


def _prune_yaml_entries(path: str, keys: list[str], root: Path | None) -> bool:
    destination = _dest(path, root)
    if not destination.exists():
        return True
    try:
        live = _ruamel.load(destination.read_text(encoding="utf-8"))
        if live is None:
            return True
        if not isinstance(live, dict):
            raise ValueError("top level is not a mapping")
        if _delete_merge_keys(live, keys):
            buffer = StringIO()
            _ruamel.dump(live, buffer)
            write_text_atomic(destination, buffer.getvalue())
    except (OSError, ValueError, YAMLError):
        print(f"  warn: {path} could not be pruned as YAML — entries left in place")
        return False
    return True


def _prune_merge_entries(path: str, keys: list[str], prefixes: list[str],
                         list_keys: list[str], root: Path | None) -> bool:
    """Remove ONLY the stale entries of a merge path from its live file: each dotted key's
    dict entry, and the list elements starting with a stale prefix (the list itself stays).
    Never unlinks the file and never captures it. False when the file could not be updated
    (not valid JSON, not writable), so the caller keeps the entries recorded."""
    tgt = _dest(path, root)
    if not tgt.exists():
        return True
    try:
        live = json.loads(tgt.read_text(encoding="utf-8"))
        if not isinstance(live, dict):
            raise ValueError("top level is not an object")
    except (ValueError, OSError):
        print(f"  warn: {path} is not valid JSON — entries left in place; "
              f"fix or remove them by hand")
        return False
    before = json.dumps(live, sort_keys=True)
    _delete_merge_keys(live, keys)
    for dotted in list_keys:
        parts = dotted.split(".")
        node = live
        for k in parts[:-1]:
            node = node.get(k) if isinstance(node, dict) else None
        if isinstance(node, dict) and isinstance(node.get(parts[-1]), list):
            node[parts[-1]] = [e for e in node[parts[-1]]
                               if not any(str(e).startswith(p) for p in prefixes)]
    if json.dumps(live, sort_keys=True) != before:
        try:
            write_text_atomic(tgt, json.dumps(live, indent=2, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"  warn: could not update {path}: {e} — entries left in place")
            return False
    return True


def _plain_path(path: str, windows: bool) -> str:
    """A deploy path in the one spelling two paths are compared in."""
    p = str(path).replace("\\", "/").rstrip("/")
    return p.casefold() if windows else p


def _nearest_folder(folders: list[tuple[str, str]], path: str, windows: bool) -> str | None:
    """The owner of the deepest of `folders` ([(folder, owner)]) that `path` lies in, else None.
    Of two owners of one folder the first wins."""
    p, best, depth = _plain_path(path, windows), None, -1
    for folder, owner in folders:
        f = _plain_path(folder, windows)
        if f and len(f) > depth and (p == f or p.startswith(f + "/")):
            best, depth = owner, len(f)
    return best


def _is_windows(reg: Registry, machine: str) -> bool:
    return str((reg.machines.get(machine) or {}).get("os", "")).lower() == "windows"


def _project_folders(reg: Registry, machine: str) -> list[tuple[str, str]]:
    """`[(folder, slug)]` of every project with a folder on this PC; empty for an unknown PC."""
    if machine not in reg.machines:
        return []
    return [(folder, slug) for slug, proj in reg.projects.items()
            if (folder := planner._local(reg, machine, proj))]


def project_of_path(reg: Registry, machine: str, path: str) -> str | None:
    """The project whose folder on `machine` is the nearest one above `path`. None when no
    project's folder is above it, or when the PC has no profile any more."""
    return _nearest_folder(_project_folders(reg, machine), path, _is_windows(reg, machine))


def read_decisions(inbox: Path) -> list[dict]:
    """Every record of the decision log in order, wherever its line breaks are: a git merge can leave
    two records on one line. Text that is not a record is passed over; no log is no records."""
    try:
        text = (inbox / DECISIONS).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out, decoder, at = [], json.JSONDecoder(), text.find("{")
    while at >= 0:
        try:
            record, end = decoder.raw_decode(text, at)
        except ValueError:
            record, end = None, at + 1
        if isinstance(record, dict) and "decision" in record:     # not a piece inside a broken record
            out.append(record)
        at = text.find("{", end)
    return out


def deleted_projects(reg: Registry) -> list[dict]:
    """`[{slug, local_path, context}]` for every project deleted in the console on any PC, from the
    overlay's own log (also when a deploy runs with `--root`)."""
    out = []
    for r in read_decisions(loader.inbox_dir(reg)):
        if r["decision"] == "delete" and r.get("kind") == "project":
            folders = r.get("local_path")
            out.append({"slug": str(r.get("project") or ""),
                        "local_path": folders if isinstance(folders, dict) else {},
                        "context": str(r.get("context") or "")})
    return out


def _left_by_deleted_projects(reg: Registry, machine: str, unplanned: dict) -> set[str]:
    """The recorded files no longer planned that lie nearest to a deleted project's folder on this PC. Its folders are
    the ones its settings held, plus the folder of each recorded page made from its context file (a
    page in a context tree, in another project's folder, or in a folder the project was moved out
    of) unless a current project uses that context file now."""
    deleted = deleted_projects(reg)
    if not deleted:
        return set()
    used = {str(p).split("registry/", 1)[-1] for proj in reg.projects.values()
            for p in (proj.get("context") or {}).values()}
    contexts = {d["context"] for d in deleted if d["context"]} - used
    folders = _project_folders(reg, machine)            # first: of two in one place the current one wins
    for d in deleted:
        if raw := d["local_path"].get(machine):
            with contextlib.suppress(loader.RegistryError):
                folders.append((loader.resolve_local_path(machine, reg.machines[machine], raw), ""))
    for path, entry in unplanned.items():
        if contexts & set(entry.get("sources") or []):
            folders.append((path.replace("\\", "/").rsplit("/", 1)[0], ""))
    windows = _is_windows(reg, machine)
    return {p for p in unplanned if _nearest_folder(folders, p, windows) == ""}


def _filter_prior_by_machine_paths(reg: Registry, machine_name: str, prior: dict) -> dict:
    """Filter out lockfile entries that do not reside under any of the machine's
    currently configured path roots. This cleans up stale entries when a machine's
    root paths (like projects_root) change drives or locations.
    """
    from .loader import resolve_local_path

    machine_spec = reg.machines.get(machine_name) or {}
    paths = machine_spec.get("paths") or {}
    destinations = set()
    for value in paths.values():
        if value:
            try:
                destinations.add(resolve_local_path(machine_name, machine_spec, value))
            except loader.RegistryError:
                continue
    # Disabled targets still supply their default roots for cleanup.
    for spec in reg.targets.values():
        blocks = [spec[name] for name in ("context_file", "project_roster", "skills", "agents",
                                        "mcp_config", "permissions", "mcp") if name in spec]
        blocks.extend((spec.get("trees") or {}).values())
        blocks.extend(spec.get("config_files", []))
        for block in blocks:
            destinations.update(path for path in (planner._block_root(block, paths), block.get("default"))
                                if path)
    destinations.update(local for project in reg.projects.values()
                        if (local := planner._local(reg, machine_name, project)))
    roots: set[Path] = set()
    for destination in destinations:
        try:
            roots.add(expand(destination).resolve())
        except (OSError, RuntimeError, ValueError):
            continue
    if not roots:
        return prior

    filtered = {}
    for p, entry in prior.items():
        if entry.get("kind") in MERGE_KINDS:
            # a merge path (~/.claude.json) is a tool's own file, usually outside every
            # configured root; its record is what lets removed entries be reported
            filtered[p] = entry
            continue
        try:
            p_resolved = expand(p).resolve()
        except Exception:
            continue

        if any(p_resolved.is_relative_to(root) for root in roots):
            filtered[p] = entry

    return filtered


# ── compile ──────────────────────────────────────────────────────────────────
# Example machines are copy-templates, not a live fleet. Once your overlay defines a real
# machine they step aside — otherwise they'd render to dist/, populate the console's deploy
# selector, and tempt a deploy to real paths. With no real machine yet (a fresh clone), they
# stand in so the quick-start works. One rule, shared by compile, compile_status, and the
# console's machine selector (review.state).
def real_machines(reg: Registry) -> list[str]:
    real = [n for n, m in reg.machines.items() if not m.get("example")]
    return real or list(reg.machines)


def cmd_compile(reg: Registry, dist_dir: Path, only_target: str | None = None) -> int:
    for w in getattr(reg, "warnings", []):
        print(w)
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    skipped_machines = set(getattr(reg, "skipped_machines", {}).keys())
    machine_names = [m for m in real_machines(reg) if m not in skipped_machines]
    skipped = [n for n in reg.machines if n not in machine_names and n not in skipped_machines]
    total = 0
    for machine_name in machine_names:
        outputs = plan_machine(reg, machine_name)
        if only_target:
            outputs = [o for o in outputs if o.includes_target(only_target)]
        if only_target in (None, "codex"):
            for warning in planner.codex_connection_warnings(reg, machine_name):
                print(f"  warn: {machine_name}: {warning}")
        manifest = []
        for o in outputs:
            dest = dist_dir / machine_name / o.dist_rel
            payload = _payload(o)
            if o.kind == "zip":
                write_bytes(dest, payload)
            else:
                write_text(dest, o.content)
            manifest.append({
                "deploy_path": o.deploy_path,
                "dist_rel": o.dist_rel,
                "target": o.target,
                "kind": o.kind,
                "drift_policy": o.drift_policy,
                "hash": sha256(payload),
                "sources": o.sources,
                "owned_keys": o.owned_keys,
                "owned_prefixes": o.owned_prefixes,
                "target_file": o.target_file,
                **({"shared_targets": list(o.shared_targets)} if o.shared_targets else {}),
            })
        dump_json(dist_dir / machine_name / "manifest.json",
                  {"machine": machine_name, "compiled_at": _now(), "files": manifest})
        print(f"  {machine_name}: {len(outputs)} file(s)")
        total += len(outputs)
    print(f"compiled {total} file(s) into {dist_dir}/")
    if skipped:
        print(f"  (skipped {len(skipped)} example template(s): {', '.join(skipped)} — "
              f"copy one into registry/local/machines/ to make it your own)")
    # The repo's own AGENTS.md is this project's artifact, but no machine's local_path
    # points at a contributor's checkout, so deploy can't keep it fresh — compile does.
    # No-ops for any registry that isn't this repo (the suite's temp copies).
    if selfdoc.rewrite(reg.root):
        print("  rewrote AGENTS.md from registry/context/projects/mitos-repo.md")
    return 0


def compile_status(reg: Registry, dist_dir: Path) -> dict:
    """Read-only: does the registry's current render match what's already in dist_dir/?
    Compares a fresh plan_machine() hash per output against the hashes cmd_compile recorded
    in each machine's manifest.json — no writes, safe to call on every console refresh."""
    skipped_machines = set(getattr(reg, "skipped_machines", {}).keys())
    machine_names = [m for m in real_machines(reg) if m not in skipped_machines]
    stale_machines = []
    for machine_name in machine_names:
        manifest_path = dist_dir / machine_name / "manifest.json"
        if not manifest_path.is_file():
            stale_machines.append(machine_name)
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stale_machines.append(machine_name)
            continue
        recorded = {f["dist_rel"]: f["hash"] for f in manifest.get("files", [])}
        current = {o.dist_rel: sha256(_payload(o)) for o in plan_machine(reg, machine_name)}
        if current != recorded:
            stale_machines.append(machine_name)
    return {"stale": bool(stale_machines), "stale_machines": stale_machines,
            "checked_machines": machine_names}


# ── classification (shared by deploy / diff / harvest) ───────────────────────
@dataclass
class Status:
    output: Output
    state: str          # create | unchanged | resolved | pending | drift | conflict | merge
    detail: str = ""


def classify_output(reg: Registry, machine: str, o: Output, lock: dict,
                    root: Path | None = None) -> Status:
    if o.kind in MERGE_KINDS:
        tgt = _dest(o.target_file, root)
        if o.kind == "toml_merge":
            prior = lockfile.machine_files(lock, machine).get(o.deploy_path) or {}
            error = tomlmerge.config_conflict(tgt, o.owned_keys, set(prior.get("owned_keys") or []))
            if error:
                return Status(o, "conflict", error)
        return Status(o, "merge", "exists" if tgt.exists() else "target-missing")
    dest = _dest(o.deploy_path, root)
    locked = lockfile.machine_files(lock, machine).get(o.deploy_path)
    new_hash = sha256(_payload(o))
    if not dest.exists():
        return Status(o, "create")
    live_hash = _live_hash(o, dest)
    if locked is None:
        # never deployed by us, but a file is already there
        return Status(o, "unchanged" if live_hash == new_hash else "conflict",
                      "untracked existing file")
    if live_hash == new_hash:
        # convergence: disk already matches the registry (e.g. right after adopt) —
        # never demand --force for a conflict that no longer exists, just relock
        if new_hash == locked.get("source_hash") and live_hash == locked.get("deployed_hash"):
            return Status(o, "unchanged")
        return Status(o, "resolved", "live already matches registry; relock")
    # mixed prose+generated file: protect only the prose, let the generated block (graph
    # regen, or a hand-edit of it) pass through without blocking. Falls back to the
    # whole-file compare below when there is no recorded section base or an edit straddles.
    sa = _section_aware_status(o, locked, dest, new_hash)
    if sa is not None:
        return sa
    drifted = live_hash != locked.get("deployed_hash")
    pending = new_hash != locked.get("source_hash")
    if drifted and pending:
        return Status(o, "conflict", "edited in place AND registry changed")
    if drifted:
        return Status(o, "drift", f"edited in place ({o.drift_policy})")
    if pending:
        return Status(o, "pending", "registry changed")
    return Status(o, "unchanged")


def _section_aware_status(o: Output, locked: dict, dest: Path, new_hash: str) -> Status | None:
    """Drift/pending for an AGENTS.md that is user prose followed by a generated document
    block (tagged render.GENERATED_SECTION). Compares ONLY the prose sections against what
    we deployed, so:
      - a prose edit  -> drift (adoptable, protected);
      - graph regen   -> pending (redeploys, overwrites the block);
      - a hand-edit of the generated block only -> unchanged (silently regenerated).
    Returns None (fall back to whole-file compare) when there's no recorded section base,
    or an edit straddles the prose/generated boundary so it can't be attributed cleanly."""
    if o.kind != "text" or not any(render.is_generated_source(s) for s, _ in o.section_bodies):
        return None
    base = locked.get("sections")
    if not base:
        return None
    base_sections = [(s["source"], s["text"]) for s in base]
    if not any(render.is_generated_source(s) for s, _ in base_sections):
        return None
    carved = render.split_live_sections(base_sections, dest.read_text(encoding="utf-8"))
    if carved is None:
        return None
    # Positional, not by-source: a partial split around a generated region contributes
    # several prose regions, and `join_prose` concatenates them in the same document
    # order — so the two sides stay comparable however the regions are interleaved.
    deployed_prose = render.join_prose(base_sections)
    live_prose = render.join_prose(carved)
    drifted = live_prose != deployed_prose
    pending = new_hash != locked.get("source_hash")
    if drifted and pending:
        return Status(o, "conflict", "prose edited AND registry/graph changed")
    if drifted:
        return Status(o, "drift", f"prose edited ({o.drift_policy})")
    if pending:
        return Status(o, "pending", "registry or graph changed")
    return Status(o, "unchanged")


# ── inbox capture (the moat's intake valve — V2.1 candidate format) ──────────
def _slug(o: Output) -> str:
    # single-source outputs (skills) name the candidate after the source; compiled
    # multi-source documents after their deploy path (the source list would mislead)
    src = (o.sources[0] if len(o.sources) == 1 else o.deploy_path).replace("\\", "/")
    parts = PurePosixPath(src).parts
    base = "-".join(parts[-2:]) if len(parts) >= 2 else parts[-1]
    base = base.rsplit(".", 1)[0] if "." in base.rsplit("/", 1)[-1] else base
    return re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-").lower()


def _capture_to_inbox(reg: Registry, machine: str, s: Status, lock: dict,
                      root: Path | None) -> Path:
    """Snapshot a drifted deployed file into inbox/ as a review candidate, BEFORE
    deploy overwrites it. Proposals must survive deploys — nothing vanishes silently.
    """
    o = s.output
    live = _dest(o.deploy_path, root).read_text(encoding="utf-8")
    locked = lockfile.machine_files(lock, machine).get(o.deploy_path) or {}
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H%MZ")
    inbox = loader.inbox_dir(reg, root)
    folder = inbox / f"{ts}--{machine}--{_slug(o)}"
    n = 2
    while folder.exists():
        folder = inbox / f"{ts}--{machine}--{_slug(o)}-{n}"
        n += 1
    # a mixed prose+generated file routes via `sections` (the generated half maps to no
    # partial), so its single prose source must NOT become a one-path registry_path.
    has_generated = any(render.is_generated_source(s) for s, _ in o.section_bodies)
    meta = {
        # the single registry file this wants to land in — empty for multi-source
        # documents, whose routing comes from `sections` below instead (one path
        # would misdirect an accept into the first partial)
        "registry_path": o.sources[0] if (len(o.sources) == 1 and not has_generated
                                          and o.kind != "codex_agent") else "",
        "kind": "drift",
        "source": {"machine": machine, "tool": o.target},
        "base_hash": locked.get("source_hash", ""),
        "deploy_path": o.deploy_path,
        "sources": o.sources,
        "captured_at": _now(),
        "note": f"captured by deploy before overwrite ({s.state}, "
                f"drift_policy={o.drift_policy})",
    }
    if locked.get("sections"):
        # the per-section base recorded at deploy. The lockfile is per-machine and
        # gitignored, but candidates travel via git — embed the base so a multi-source
        # candidate can be split back into its partials at review time on any machine.
        meta["sections"] = locked["sections"]
    write_text(folder / "meta.yaml",
               yaml.safe_dump(meta, sort_keys=False, allow_unicode=True))
    write_text(folder / PurePosixPath(o.deploy_path.replace("\\", "/")).name, live)
    return folder


# ── repo auto-clone (the deployed project-tree design) ───────────────────────────
def _git(args: list[str], *, cwd: Path | None = None,
         timeout: int = 600) -> tuple[int, str, str]:
    """Run a git command non-interactively (GIT_TERMINAL_PROMPT=0 so a private repo without
    ambient creds FAILS fast instead of prompting). Returns (rc, stdout, stderr-tail).
    Module-level so tests can substitute it."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        proc = subprocess.run(["git", *args], capture_output=True, text=True,
                              timeout=timeout, env=env,
                              cwd=str(cwd) if cwd else None)
    except FileNotFoundError:
        return 1, "", "git not found on PATH"
    except subprocess.TimeoutExpired:
        return 1, "", "git timed out"
    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
    return proc.returncode, (proc.stdout or "").strip(), (tail[-1] if tail else "")


def _apply_ssh_key(dest: Path, ssh_key: str) -> str:
    """Persist `ssh_key` (a `repo_ssh_keys:` entry) as this checkout's `core.sshCommand`, so
    every future fetch/pull on it — even a bare cron `git pull` — authenticates with the right
    key; clearing it when unset keeps the manifest the single source of truth. Mirrors
    `sync/git.py`'s `_apply_ssh_key`, but reports rather than raises (deploy failures are never
    fatal). Returns a warning when the named key file doesn't exist on this machine, else ""."""
    cmd = sshkey.ssh_command(ssh_key)
    if cmd is None:
        _git(["config", "--unset", "core.sshCommand"], cwd=dest)
        return ""
    _git(["config", "core.sshCommand", cmd], cwd=dest)
    key = sshkey.resolve_key_path(ssh_key)
    if not key.exists():
        return (f"ssh key not found at {key.as_posix()} (from repo_ssh_keys: {ssh_key!r}) — "
                f"clone/pull will fail to authenticate")
    return ""


def _git_clone(repo: str, dest: Path, branch: str = "", ssh_key: str = "") -> tuple[int, str]:
    """Clone `repo` into `dest`, optionally onto `branch` and authenticating with `ssh_key` (a
    `repo_ssh_keys:` entry — bare filename or path, resolved by `agentic.sshkey`; "" = the
    ambient default identity). A FULL clone, not shallow: these are working checkouts, and a
    `--depth 1` clone is implicitly single-branch (fetch refspec pinned to the default branch),
    which silently breaks `git checkout <other-branch>` later.
    Returns (returncode, error-tail). Module-level so tests can substitute it."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = sshkey.ssh_command(ssh_key)
    if cmd:
        key = sshkey.resolve_key_path(ssh_key)
        if not key.exists():
            return 1, (f"ssh key not found at {key.as_posix()} "
                       f"(from repo_ssh_keys: {ssh_key!r})")
    args = (["-c", f"core.sshCommand={cmd}"] if cmd else []) + ["clone"]
    if branch:
        args += ["--branch", branch]
    args += [repo, str(dest)]
    rc, _out, err = _git(args)
    if rc == 0 and cmd:
        _git(["config", "core.sshCommand", cmd], cwd=dest)   # persist for future pulls
    return rc, ("" if rc == 0 else (err or "git clone failed"))


def _git_pull(dest: Path, branch: str = "", ssh_key: str = "") -> tuple[str, str]:
    """Fast-forward an existing checkout to its upstream — read-only-ish and NON-destructive
    (design rule #8). Never resets, stashes, checks out over local work, or force-updates.
    Skips (with a reason) when the tree is dirty, detached, on a different branch than the
    manifest names, has no upstream, or has diverged. Returns (outcome, detail) where outcome
    is one of 'pulled' | 'skipped' | 'failed'."""
    # Reconcile the checkout's key with the manifest before touching the network — repo_ssh_keys
    # may have changed (or a key file may be missing) since the last deploy.
    warning = _apply_ssh_key(dest, ssh_key)
    if warning:
        return "failed", warning
    # A dirty working tree is the owner's — never touch it.
    rc, out, err = _git(["status", "--porcelain"], cwd=dest)
    if rc != 0:
        return "failed", err or "git status failed"
    if out.strip():
        return "skipped", "working tree has uncommitted changes"
    # Current branch (empty => detached HEAD).
    rc, cur, err = _git(["symbolic-ref", "--quiet", "--short", "HEAD"], cwd=dest)
    if rc != 0 or not cur:
        return "skipped", "detached HEAD (not on a branch)"
    if branch and cur != branch:
        return "skipped", f"on branch {cur!r}, manifest names {branch!r}"
    # Must have an upstream to fast-forward toward.
    rc, _up, _err = _git(
        ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], cwd=dest)
    if rc != 0:
        return "skipped", f"branch {cur!r} has no upstream"
    rc, _out, err = _git(["fetch", "--quiet"], cwd=dest)
    if rc != 0:
        return "failed", err or "git fetch failed"
    # Fast-forward ONLY — a diverged branch is left exactly as it is.
    rc, _out, err = _git(["merge", "--ff-only", "@{upstream}"], cwd=dest)
    if rc != 0:
        return "skipped", "cannot fast-forward (diverged or ahead of upstream)"
    return "pulled", cur


def _checkout_present(dest: Path) -> bool:
    """A checkout we must never re-clone over: the dir exists and is non-empty."""
    return dest.exists() and any(dest.iterdir())


# ── deploy ───────────────────────────────────────────────────────────────────
def deploy_apply_refusal(reg: Registry, machine: str) -> str | None:
    """The message a real, non-sandboxed deploy of `machine` (dry_run=False, root=None) would
    print and refuse with before computing any plan at all — the two hard, machine-level
    guards in cmd_deploy below. None if a real apply is not pre-emptively blocked (drift/
    orphan/blocked-file concerns are a separate, softer signal from compute_deploy_plan —
    those are recoverable and safe to preview even when present; these two are not)."""
    if reg.machines[machine].get("example"):
        return (f"refusing to deploy example template {machine!r} to real paths. Copy "
                f"machines/{machine}.yaml into registry/local/machines/, rename and customize "
                f"it, then deploy that. (Preview with --dry-run, or sandbox with --root <dir>.)")
    machine_os = reg.machines[machine].get("os")
    if machine_os and machine_os != _local_os():
        return (f"error: machine {machine!r} is {machine_os!r} but this host is "
                f"{_local_os()!r} — refusing to write into this host's filesystem.\n"
                f"Use --root <dir> to rehearse this deploy into a sandbox tree.")
    return None


@dataclass
class DeployPlan:
    """The read-only half of a deploy: everything cmd_deploy needs to print a plan (or an
    API caller needs to render a preview) before any file is written. Computed fresh every
    call — cheap (no I/O beyond reading the lockfile), safe to call anytime, including while
    another deploy is mid-flight."""
    outputs: list[Output]
    statuses: list[Status]
    orphans: list[str]
    blocked: list[Status]
    clones: list[CloneSpec]
    skill_warnings: list[str]
    lock: dict
    lock_base: Path
    prior: dict
    # merge entries (`<path> → <key>`, a grant prefix as `<prefix>*`) a prior deploy wrote that
    # the plan no longer owns, and the same as data for the prune: {path: {keys, prefixes}}
    entry_orphans: list[str] = field(default_factory=list)
    stale_entries: dict = field(default_factory=dict)
    # a server the plan left unwired because its local secret is missing — named, never valued
    secret_warnings: list[str] = field(default_factory=list)


def compute_deploy_plan(reg: Registry, machine: str, root: Path | None = None,
                        lane: str = "all", target: str | None = None) -> DeployPlan:
    lock_base = root if root is not None else reg.root
    lock = lockfile.load(lock_base)

    # Filter prior entries in-place to remove any paths that do not match the current machine roots
    prior_raw = lockfile.machine_files(lock, machine)
    filtered = _filter_prior_by_machine_paths(reg, machine, prior_raw)
    prior_raw.clear()
    prior_raw.update(filtered)

    all_outputs, secret_warnings = _machine_outputs(reg, machine, secrets=True)
    outputs = [o for o in all_outputs
               if lane in ("all", o.lane) and o.includes_target(target)]
    statuses = [classify_output(reg, machine, o, lock, root) for o in outputs]
    # orphans: previously deployed by us, no longer planned at all (a deselected
    # skill, a retired project). Lock entries are KEPT until --prune deletes the
    # files, so pruning works on any later deploy too. Computed against the FULL
    # plan, never the lane/target subset — a filtered deploy must not see false
    # orphans (and never drops the unfiltered outputs' lock entries).
    prior = lockfile.machine_files(lock, machine)
    # a server left unwired for a missing secret keeps what an earlier deploy wrote for it:
    # orphans are judged against the plan WITH its placeholders, which still names that server
    scope_outputs = plan_machine(reg, machine) if secret_warnings else all_outputs
    planned = {o.deploy_path for o in scope_outputs}
    # file orphans: whole files no longer planned. A merge path never is one — only the
    # entries Mitos wrote into it are, and those are reported (and pruned) key by key.
    # What a deleted project left is the owner's to keep: never listed, never pruned.
    unplanned = {p: e for p, e in prior.items()
                 if p not in planned and e.get("kind") not in MERGE_KINDS}
    orphans = sorted(set(unplanned) - _left_by_deleted_projects(reg, machine, unplanned))
    planned_keys, planned_prefixes = _merge_scope(scope_outputs)
    stale = _stale_entries(prior, planned_keys, planned_prefixes)
    def in_scope(entry: dict) -> bool:
        owner = entry.get("target")
        if not owner and entry.get("kind") == "toml_merge":
            owner = "codex"
        if not owner:
            # Older lockfiles scoped only Codex records. Keep that behavior until
            # a deploy writes these entries with ownership metadata.
            return target != "codex"
        entry_lane = entry.get("lane", "connections" if entry.get("kind") == "toml_merge" else "content")
        return (lane in ("all", entry_lane)
                and (target in (None, owner) or target in (entry.get("shared_targets") or [])))

    orphans = [path for path in orphans if in_scope(prior[path])]
    stale = {path: s for path, s in stale.items() if in_scope(prior[path])}
    entry_orphans = [f"{path} → {key}" for path, s in sorted(stale.items()) for key in s["keys"]]
    entry_orphans += [f"{path} → {pre}*" for path, s in sorted(stale.items()) for pre in s["prefixes"]]

    blocked = [s for s in statuses
               if s.state in ("drift", "conflict") and s.output.drift_policy == "protect"]
    # skill diagnostics: compatible-but-not-deployed (machine curation) and scope-ignoring
    # targets receiving a scope: project skill. Warn-only — nothing
    # here changes what deploys, it just makes a previously silent filter visible.
    skill_warnings = (skill_deploy_warnings(reg, machine)
                       if target is None and lane in ("all", "content") else [])
    # repo clones into the Agentic Context tree (claude-code env only; full deploys only).
    clones = (plan_clones(reg, machine)
              if target is None and lane in ("all", "content") else [])
    if target in (None, "codex") and lane in ("all", "connections"):
        secret_warnings += planner.codex_connection_warnings(reg, machine)
    return DeployPlan(outputs=outputs, statuses=statuses, orphans=orphans, blocked=blocked,
                      clones=clones, skill_warnings=skill_warnings, lock=lock,
                      lock_base=lock_base, prior=prior, entry_orphans=entry_orphans,
                      stale_entries=stale, secret_warnings=secret_warnings)


@dataclass
class DeployOutcome:
    """What a deploy did, as data — `cmd_deploy` prints, `mitos update` reports this."""
    rc: int
    dry_run: bool
    counts: dict[str, int]       # state -> n, from plan.statuses
    written: list[str]           # deploy_path of every file actually written
    blocked: list[str]           # deploy_path of protected drift that stopped the deploy
    captured: list[str]          # inbox folders written by _capture_to_inbox
    orphans: list[str]
    error: str | None = None     # refusal / LockBusy text


def cmd_deploy(reg: Registry, machine: str, dry_run: bool, force: bool,
               root: Path | None = None, lane: str = "all",
               prune: bool = False, target: str | None = None) -> int:
    return run_deploy(reg, machine, dry_run, force, root=root, lane=lane, prune=prune,
                      target=target).rc


def run_deploy(reg: Registry, machine: str, dry_run: bool, force: bool,
               root: Path | None = None, lane: str = "all",
               prune: bool = False, target: str | None = None) -> DeployOutcome:
    def refused(rc: int, msg: str) -> DeployOutcome:
        print(msg)
        return DeployOutcome(rc, dry_run, {}, [], [], [], [], error=msg)

    if machine not in reg.machines:
        return refused(2, f"error: unknown machine {machine!r}")
    if machine in getattr(reg, "skipped_machines", {}):
        bad = reg.skipped_machines[machine]
        t = bad[0] if bad else "unknown"
        msg = (
            f"machine {machine}: target '{t}' is not defined — machine skipped. "
            f"If a harness supplies this target, accept its seed in the inbox (mitos review)."
        )
        return refused(1, msg)
    # Example machines are templates: previewing (--dry-run) or sandboxing (--root) is fine,
    # but refuse a real deploy to live paths — copy it into registry/local/machines/ first.
    if reg.machines[machine].get("example") and not dry_run and root is None:
        return refused(2, deploy_apply_refusal(reg, machine))
    if target and target not in reg.targets and target != "env":
        return refused(2, f"error: unknown target {target!r}")
    machine_os = reg.machines[machine].get("os")
    if root is None and machine_os and machine_os != _local_os():
        return refused(2, deploy_apply_refusal(reg, machine))

    # Only an apply takes the cross-process lock (previews never block). It spans loading the
    # lockfile through saving it, which closes the lost-update race between two machines'
    # deploys sharing one .deploy-lock.json.
    guard = contextlib.ExitStack()
    if not dry_run:
        try:
            guard.enter_context(lockfile.deploy_lock(root if root is not None else reg.root))
        except lockfile.LockBusy as e:
            return refused(1, f"error: {e}")
    with guard:
        return _run_deploy_locked(reg, machine, dry_run, force, root, lane, prune, target,
                                  machine_os, guard)


def _sweep_empty_dirs(reg: Registry, machine: str, root: Path | None,
                      pruned_paths: list[str], deploying: set[str]) -> int:
    """After `--prune` has deleted its orphans, remove each directory the deletions left
    empty. Works on LOGICAL deploy paths (`_dest` maps them to disk, so a `--root` sandbox
    needs no special case) and never climbs past a configured folder: the stops are the
    machine's `paths:` values, each project's `local_path` here, and `~`. A pruned path with
    no configured ancestor adds no candidates. Candidates are judged deepest first, so a
    parent emptied by two sibling branches goes too. A non-empty candidate is left alone;
    when nothing this run deploys lives in it, it is reported once as kept. An `rmdir`
    failure is reported and the sweep carries on. Returns the number of directories removed."""
    machine_spec = reg.machines.get(machine) or {}
    stops = {"~"}
    for v in (machine_spec.get("paths") or {}).values():
        if isinstance(v, str) and v:
            stops.add(v.replace("\\", "/").rstrip("/"))
    for proj in reg.projects.values():
        local = planner._local(reg, machine, proj)
        if local:
            stops.add(local.replace("\\", "/").rstrip("/"))

    def under(q: str, s: str) -> bool:
        return planner._roster_folder(q, s) != q

    candidates: set[str] = set()
    for p in pruned_paths:
        norm = p.replace("\\", "/").rstrip("/")
        above = [s for s in stops if s and under(norm, s)]
        if not above:
            continue
        stop = max(above, key=len)
        parent = norm.rsplit("/", 1)[0] if "/" in norm else ""
        while parent and under(parent, stop):
            candidates.add(parent)
            parent = parent.rsplit("/", 1)[0] if "/" in parent else ""
    planned = [d.replace("\\", "/") for d in deploying]
    removed = 0
    for cand in sorted(candidates, key=lambda c: (-c.count("/"), c)):
        d = _dest(cand, root)
        if not d.is_dir():
            continue
        if not any(d.iterdir()):
            try:
                d.rmdir()
            except OSError as e:
                print(f"  could not remove dir {cand}/ ({e})")
                continue
            print(f"  pruned dir {cand}/")
            removed += 1
        elif not any(pp.startswith(cand + "/") for pp in planned):
            print(f"  kept dir {cand}/ (holds files Mitos did not deploy)")
    return removed


def _run_deploy_locked(reg: Registry, machine: str, dry_run: bool, force: bool,
                       root: Path | None, lane: str, prune: bool, target: str | None,
                       machine_os: str | None, guard: contextlib.ExitStack) -> DeployOutcome:
    plan = compute_deploy_plan(reg, machine, root=root, lane=lane, target=target)
    lock, lock_base, prior = plan.lock, plan.lock_base, plan.prior
    outputs, statuses, orphans, blocked = plan.outputs, plan.statuses, plan.orphans, plan.blocked
    entry_orphans, stale = plan.entry_orphans, plan.stale_entries
    clones, skill_warnings = plan.clones, plan.skill_warnings
    secret_warnings = plan.secret_warnings
    hard_blocked = [s for s in statuses if s.state == "conflict" and s.output.kind == "toml_merge"]
    counts: dict[str, int] = {}
    for s in statuses:
        counts[s.state] = counts.get(s.state, 0) + 1
    written_paths: list[str] = []
    captured_paths: list[str] = []

    def result(rc: int) -> DeployOutcome:
        return DeployOutcome(rc, dry_run, counts, written_paths,
                             [s.output.deploy_path for s in (hard_blocked if force else blocked)],
                             captured_paths, list(orphans))

    sandbox = f", sandbox root {root}" if root is not None else ""
    lane_note = f", lane {lane}" if lane != "all" else ""
    target_note = f", target {target}" if target else ""
    print(f"deploy plan for {machine} "
          f"({'dry-run' if dry_run else 'apply'}{sandbox}{lane_note}{target_note}):")
    for s in statuses:
        flag = ""
        if s.state in ("drift", "conflict"):
            if s in hard_blocked or (s in blocked and not force):
                flag = "  <-- protected, blocked"
            elif _captures_drift(s.output):
                flag = "  <-- will capture to inbox/, then overwrite"
            else:
                flag = "  <-- will overwrite"
        print(f"  [{s.state:9}] {s.output.deploy_path}{(' — ' + s.detail) if s.detail else ''}{flag}")
    if orphans or entry_orphans:
        note = ("files will be deleted (drifted ones captured to inbox/ first); merge entries "
                "are removed key by key, never the file" if prune
                else "kept on disk — re-run with --prune to delete")
        print(f"  {len(orphans) + len(entry_orphans)} orphan(s) — previously deployed, "
              f"no longer planned ({note}):")
        for p in orphans:
            print(f"  [orphan   ] {p}")
        for e in entry_orphans:
            print(f"  [orphan   ] {e}")
    if skill_warnings:
        print(f"  {len(skill_warnings)} skill warning(s):")
        for w in skill_warnings:
            print(f"  [warn     ] {w}")
    for w in secret_warnings:
        print(f"  warn: {w}")
    if clones:
        print(f"  {len(clones)} repo checkout(s) (clone-if-absent; existing checkouts "
              f"fast-forwarded, never reset):")
        for c in clones:
            onto = f" @{c.branch}" if c.branch else ""
            onto += f" (key: {c.ssh_key})" if c.ssh_key else ""
            here = "present -> fast-forward if clean" \
                if _checkout_present(_dest(c.dest, root)) else "absent -> will clone"
            print(f"  [clone    ] {c.dest}{onto} — {here}")

    if hard_blocked:
        print("\nrefusing to deploy: resolve the TOML configuration conflicts above.")
        if not dry_run:
            return result(1)
    elif blocked and not force:
        print(f"\nrefusing to deploy: {len(blocked)} protected file(s) drifted. "
              f"Resolve with `adopt` / `harvest`, or pass --force.")
        if dry_run:
            pass  # still allow showing the plan
        else:
            return result(1)
    if dry_run:
        print("\n(dry-run: nothing written)")
        return result(0)

    # everything not deployed in this run keeps its lock entry: the other lane's
    # files, and orphans (so a later --prune can still find and delete them)
    deploying = {o.deploy_path for o in outputs}
    files_record: dict = {p: e for p, e in prior.items() if p not in deploying}
    written = 0
    captured = 0
    pruned = 0
    config_failed = False
    pruned_dirs = 0
    unlinked: list[str] = []
    pruned_entries: dict[str, tuple[set, set]] = {}     # path -> (keys, prefixes) removed
    deploying_paths = {o.deploy_path for o in outputs}
    if prune:
        for p in orphans:
            dest = _dest(p, root)
            entry = prior.get(p) or {}
            sources = entry.get("sources") or []
            from_connections = entry.get("lane") == "connections" or any(
                str(source).replace("\\", "/").startswith("connections/") for source in sources)
            if dest.exists() and entry.get("kind") is None and from_connections:
                # an MCP config an earlier release wrote whole: its lock entry has no keys, so
                # it cannot be pruned entry by entry and the file may hold the user's own
                # entries — drop the record, leave the file, say so
                print(f"  kept {p}: MCP config written before entry tracking — "
                      f"remove its entries by hand")
                files_record.pop(p, None)
                pruned += 1
                continue
            if dest.exists():
                is_binary = p.endswith(".zip")
                if is_binary:
                    live_hash = sha256(dest.read_bytes())
                else:
                    try:
                        live_hash = sha256(dest.read_text(encoding="utf-8"))
                    except UnicodeDecodeError:
                        live_hash = sha256(dest.read_bytes())
                if (live_hash != entry.get("deployed_hash") and entry.get("kind") != "env"
                        and not from_connections):
                    # the tool edited it since we deployed it — a proposal is a
                    # proposal, even on a file being retired: capture before delete.
                    # Never an env file or a connection file: inbox/ is tracked in git
                    # and must never hold a value that came from .local/
                    try:
                        kind = "codex_agent" if entry.get("kind") == "codex_agent" else "text"
                        fake = Output(target="orphan", kind=kind, deploy_path=p,
                                      dist_rel="", content="",
                                      drift_policy=entry.get("drift_policy", "protect"),
                                      sources=entry.get("sources") or [])
                        folder = _capture_to_inbox(reg, machine, Status(fake, "orphan"),
                                                   lock, root)
                        captured += 1
                        captured_paths.append(folder.relative_to(lock_base).as_posix())
                        print(f"  captured -> {captured_paths[-1]}")
                    except UnicodeDecodeError:
                        print(f"  (binary orphan not captured: {p})")
                dest.unlink()
                unlinked.append(p)
                print(f"  pruned {p}")
            pruned += 1
            files_record.pop(p, None)
        # merge entries: only the stale entries leave their live file — never the file, and
        # nothing is captured (a config file can hold values that came from .local/)
        for path, s_ in stale.items():
            prior_entry = prior.get(path) or {}
            list_keys = list(prior_entry.get("owned_keys") or []) if s_["prefixes"] else []
            if prior_entry.get("kind") == "toml_merge":
                error = tomlmerge.prune_config(_dest(path, root), s_["keys"])
                if error:
                    print(f"  warn: {path}: {error} — entries left in place")
                    config_failed = True
                    continue
            elif prior_entry.get("kind") == "yaml_merge":
                if not _prune_yaml_entries(path, s_["keys"], root):
                    config_failed = True
                    continue
            elif not _prune_merge_entries(path, s_["keys"], s_["prefixes"], list_keys, root):
                config_failed |= prior_entry.get("lane") == "content"
                continue
            for k in s_["keys"]:
                print(f"  pruned entry {k} from {path}")
            for pre in s_["prefixes"]:
                print(f"  pruned grants {pre}* from {path}")
            pruned_entries[path] = (set(s_["keys"]), set(s_["prefixes"]))
            pruned += len(s_["keys"]) + len(s_["prefixes"])
            if path not in deploying_paths:
                rec = _merge_record([], prior_entry, *pruned_entries[path])
                if rec:
                    files_record[path] = rec
                else:
                    files_record.pop(path, None)
        pruned_dirs = _sweep_empty_dirs(reg, machine, root, unlinked, deploying)
    merge_outputs: dict[str, list[Output]] = {}
    merge_failed: set[str] = set()
    for s in statuses:
        o = s.output
        if s.state in ("drift", "conflict") and o.drift_policy == "protect" and not force:
            # preserve existing lock entry; skip writing
            prev = lockfile.machine_files(lock, machine).get(o.deploy_path)
            if prev:
                files_record[o.deploy_path] = prev
            continue
        if s.state in ("drift", "conflict") and _captures_drift(o):
            # about to overwrite an in-place edit (harvest policy, or protect + --force):
            # snapshot it into inbox/ first — the proposal must survive the deploy.
            folder = _capture_to_inbox(reg, machine, s, lock, root)
            captured += 1
            captured_paths.append(folder.relative_to(lock_base).as_posix())
            print(f"  captured -> {captured_paths[-1]}")
        if o.kind in MERGE_KINDS:
            if o.kind == "toml_merge":
                entry = prior.get(o.deploy_path) or {}
                error = tomlmerge.merge_config(_dest(o.target_file, root), o.content, o.owned_keys,
                                               set(entry.get("owned_keys") or []))
                ok = error is None
                if ok:
                    print(f"  merged {o.owned_keys} into {o.target_file}")
                else:
                    print(f"  warn: {o.target_file}: {error} — left untouched")
                    config_failed = True
            elif o.kind == "yaml_merge":
                ok = _apply_yaml_merge(o, root)
            else:
                ok = _apply_json_merge(o, root, prior.get(o.deploy_path),
                                       strict_parents=o.strict_parents or o.lane == "content")
            merge_outputs.setdefault(o.deploy_path, []).append(o)
            if ok:
                written += 1
                written_paths.append(o.deploy_path)
            else:
                merge_failed.add(o.deploy_path)
                config_failed |= o.strict_parents or o.lane == "content"
            continue
        payload = _payload(o)
        if o.kind == "zip":
            write_bytes(_dest(o.deploy_path, root), payload)
        else:
            dest_path = _dest(o.deploy_path, root)
            write_text(dest_path, o.content)
            if o.executable and machine_os != "windows":
                try:
                    os.chmod(dest_path, 0o755)
                except OSError:
                    pass
        written += 1
        written_paths.append(o.deploy_path)
        h = sha256(payload)
        entry = {
            "kind": o.kind,
            "source_hash": h, "deployed_hash": h,
            "drift_policy": o.drift_policy, "sources": o.sources,
            **_output_scope(o),
        }
        if o.section_bodies:
            # multi-source doc: record the per-section base so adopt can route an edit
            # back to its partial without any provenance markers in the deployed file
            entry["sections"] = [{"source": s, "text": b} for s, b in o.section_bodies]
        files_record[o.deploy_path] = entry
    # merge paths are recorded by KEY, never by content or hash: what Mitos owns in a tool's
    # file is a set of entries, and a removed entry can only be reported if it was recorded.
    # A merge that could not be applied (an unreadable file) keeps its previous record.
    for path, planned_here in merge_outputs.items():
        prior_entry = prior.get(path)
        pk, pp = pruned_entries.get(path, (set(), set()))
        if path in merge_failed:
            if planned_here[0].kind == "toml_merge":
                rec = _merge_record([], prior_entry, pk, pp)
                if rec:
                    files_record[path] = rec
            elif prior_entry:
                files_record[path] = prior_entry
            continue
        rec = _merge_record(planned_here, prior_entry, pk, pp)
        if rec:
            files_record[path] = rec
        else:
            files_record.pop(path, None)
    lockfile.record(lock, machine, _now(), files_record)
    lockfile.save(lock_base, lock)
    guard.close()   # lockfile saved; the clones below can be slow and touch no shared state
    # clone repos AFTER files land. NON-destructive (design rule #8): an absent checkout is
    # cloned (onto its manifest branch); an existing one is fast-forwarded only — never reset,
    # stashed, re-checked-out, or deleted. A clone failure (e.g. a private repo without ambient
    # creds) or a skipped pull is reported, never fatal — the deploy succeeded.
    cloned = clone_failed = pulled = pull_skipped = 0
    for c in clones:
        dest = _dest(c.dest, root)
        if _checkout_present(dest):
            outcome, detail = _git_pull(dest, c.branch, c.ssh_key)
            if outcome == "pulled":
                pulled += 1
                print(f"  pulled {c.slug} ({detail}) <- upstream")
            elif outcome == "skipped":
                pull_skipped += 1
                print(f"  pull skipped for {c.slug}: {detail} — left untouched")
            else:
                clone_failed += 1
                print(f"  pull failed for {c.slug}: {detail} — reported, not fatal")
            continue
        rc_c, err = _git_clone(c.repo, dest, c.branch, c.ssh_key)
        if rc_c == 0:
            cloned += 1
            onto = f" (branch {c.branch})" if c.branch else ""
            print(f"  cloned {c.repo} -> {c.dest}{onto}")
        else:
            clone_failed += 1
            print(f"  clone failed for {c.slug} ({c.repo}): {err} — reported, not fatal")
    tail = f"; captured {captured} inbox candidate(s)" if captured else ""
    tail += f"; pruned {pruned} orphan(s)" if pruned else ""
    tail += f"; pruned {pruned_dirs} empty dir(s)" if pruned_dirs else ""
    tail += f"; cloned {cloned} repo(s)" if cloned else ""
    tail += f"; pulled {pulled} repo(s)" if pulled else ""
    tail += f"; {pull_skipped} pull(s) skipped" if pull_skipped else ""
    tail += f"; {clone_failed} clone/pull(s) failed (reported)" if clone_failed else ""
    print(f"\ndeployed {written} file(s); updated {lockfile.LOCK_NAME}{tail}")
    return result(1 if config_failed else 0)


def cmd_graph_strip_retired(reg: Registry, project: str | None = None,
                            all_graphs: bool = False) -> int:
    """Propose stripping retired predicates (peccia:orgDomain, peccia:deliverable,
    peccia:requirementsCoverage) as kind: graph inbox candidates (ARB-02).
    """
    from . import review
    if not all_graphs and not project:
        print("error: specify --project <slug> or --all")
        return 2
    slugs = sorted(reg.graphs) if all_graphs else [project]
    count = 0
    for slug in slugs:
        res = review.propose_strip_retired(reg, slug)
        if not res.get("ok"):
            print(f"error ({slug}): {res.get('error')}")
            return 2
        if res.get("proposed"):
            count += 1
            print(f"proposed strip-retired candidate for {slug} -> {res.get('id')}")
    if count == 0:
        print("no graphs contain retired predicates")
    return 0


# ── graph ────────────────────────────────────────────────────────────────────
def cmd_graph(reg: Registry, project: str | None = None, query: str = "documents", *,
              action: str | None = None,
              all_graphs: bool = False,
              complete_effort: str | None = None,
              evaluation_doc: str | None = None) -> int:
    """Inspect/validate the knowledge graph and run a saved SPARQL query.

    With no --project, list every loaded project graph. With one, validate it (loading
    already did, loudly), report whether it is canonically serialized, and print the
    result of the named saved query (default: its document index).

    `--complete-effort` instead PROPOSES marking an effort Done: it lands a `kind: graph`
    Inbox candidate and never writes the graph (invariant #3) — accept it in the console.
    """
    from . import graph as graphmod
    if action == "strip-retired":
        return cmd_graph_strip_retired(reg, project=project, all_graphs=all_graphs)
    if evaluation_doc and not complete_effort:
        print("error: --evaluation-doc requires --complete-effort")
        return 2
    if complete_effort:
        return _propose_complete_effort(reg, project, complete_effort, evaluation_doc or "")
    if not reg.graphs:
        print("no project graphs — add registry/graph/<slug>.jsonld "
              "(see the knowledge-graph design).")
        return 0
    if project is None:
        print(f"{len(reg.graphs)} project graph(s):")
        for slug, pg in sorted(reg.graphs.items()):
            print(f"  {slug:20} {len(pg.documents):3} doc(s)  {pg.name}")
        return 0
    pg = reg.graphs.get(project)
    if pg is None:
        print(f"error: no graph for project {project!r} "
              f"(have: {', '.join(sorted(reg.graphs)) or 'none'})")
        return 2
    canon = "canonical" if graphmod.is_canonical(pg.path, pg) else (
        "NOT canonical — run `graph` re-serialization to normalize")
    print(f"{pg.name} ({pg.slug}) — {len(pg.documents)} document(s) [{canon}]")
    if pg.description:
        print(f"  {pg.description}")
    try:
        rows = graphmod.run_query(pg, query)
    except graphmod.GraphError as e:
        print(f"error: {e}")
        return 2
    print(f"\nquery {query!r}: {len(rows)} row(s)")
    for r in rows:
        print("  " + "  ".join(f"{k}={v}" for k, v in r.items()))
    return 0


def _propose_complete_effort(reg: Registry, project: str | None, effort_id: str,
                             evaluation_doc: str) -> int:
    """`graph --complete-effort`: propose status "done" (and the evaluation reference) for one
    effort through review.propose_graph_change. Every other effort field rides along unchanged
    (the valve would preserve them anyway; sending them keeps the candidate self-describing)."""
    from . import review
    if not project:
        print("error: --complete-effort requires --project")
        return 2
    pg = reg.graphs.get(project)
    effort = next((e for e in pg.efforts if e.id == effort_id), None) if pg else None
    if effort is None:
        have = ", ".join(e.id for e in pg.efforts) if pg else "no graph"
        print(f"error: no effort {effort_id!r} in project {project!r} (have: {have or 'none'})")
        return 2
    out = review.propose_graph_change(reg, project, documents=[], efforts=[{
        "id": effort.id, "name": effort.name, "description": effort.description,
        "goal": effort.goal,
        "keywords": effort.keywords, "hidden": effort.hidden,
        "status": "done", "evaluation": evaluation_doc}],
        reason=f"CLI complete-effort {effort_id}")
    if not out["ok"]:
        print(f"error: {out['error']}")
        return 2
    print(f"proposed: inbox/{out['id']} — marks {effort_id!r} Done"
          + (f" with Implemented Document {evaluation_doc!r}" if evaluation_doc else ""))
    print("review and accept it in the console Inbox (`mitos review`); the graph is unchanged "
          "until then.")
    return 0


# ── diff ─────────────────────────────────────────────────────────────────────
def cmd_diff(reg: Registry, machine: str, root: Path | None = None,
             lane: str = "all", target: str | None = None) -> int:
    if machine not in reg.machines:
        print(f"error: unknown machine {machine!r}")
        return 2
    lock_base = root if root is not None else reg.root
    lock = lockfile.load(lock_base)
    statuses = [classify_output(reg, machine, o, lock, root)
                for o in _machine_outputs(reg, machine)[0]
                if lane in ("all", o.lane) and o.includes_target(target)]
    order = ["conflict", "drift", "resolved", "pending", "create", "merge", "unchanged"]
    lane_note = f" (lane {lane})" if lane != "all" else ""
    print(f"drift report for {machine}{lane_note}:")
    for state in order:
        rows = [s for s in statuses if s.state == state]
        for s in rows:
            tag = f" ({s.output.drift_policy})" if state in ("drift", "conflict") else ""
            print(f"  [{state:9}]{tag} {s.output.deploy_path}"
                  f"{(' — ' + s.detail) if s.detail else ''}")
    drifted = [s for s in statuses if s.state in ("drift", "conflict")]
    harvestable = [s for s in drifted if s.output.drift_policy == "harvest"]
    if harvestable:
        print(f"\n{len(harvestable)} harvest candidate(s) — run `harvest --machine {machine}`.")
    return 0


# ── adopt ────────────────────────────────────────────────────────────────────
def cmd_adopt(reg: Registry, path: str) -> int:
    resolved = Path(path).expanduser().resolve()
    match = _find_output(reg, resolved)
    if not match:
        print(f"error: no compiled output deploys to {resolved}")
        return 2
    machine, o = match
    if o.kind == "env":
        print("env files are not adopted; edit the .local/ overlay (or the template in "
              "connections/env/) and re-deploy.")
        return 1
    if o.kind == "zip":
        print("staged claude.ai zips are build artifacts — edit the skill under "
              "registry/skills/ and recompile, then re-upload the refreshed zip.")
        return 1
    if o.kind == "codex_agent":
        print(f"Codex agents are generated from registry/{o.sources[0]}; edit the Markdown source.")
        return 1
    if o.kind in MERGE_KINDS or o.kind in ("toml", "json", "yaml"):
        if o.lane == "connections":
            print("MCP configuration is generated from connections/servers.yaml; edit the server definition.")
        else:
            print(f"Configuration is generated by target {o.target!r}; edit its target spec or machine profile.")
        return 1
    if o.drift_policy == "generated":
        print("this file is generated from the knowledge graph (non-adoptable) — edit "
              "registry/graph/<project>.jsonld and redeploy.")
        return 1
    if o.kind != "text":
        print("adopt supports text files only; JSON/YAML configs are generated from "
              "connections/servers.yaml — edit that instead.")
        return 1
    live = resolved.read_text(encoding="utf-8")

    # Prefer the recorded per-section base whenever the file has more than one section
    # (a multi-partial doc, OR prose + a generated block). Only a genuinely single-source
    # file routes the whole body to one partial.
    base = _lock_sections(reg, machine, o.deploy_path) or (o.section_bodies or None)
    if base and len(base) > 1:
        # reconstruct the per-section split (no in-file markers) using the base recorded
        # at deploy; the generated section maps to no partial and is skipped.
        changed, warnings, err = route_into_registry(reg, "", live, sections=base)
    elif len(o.sources) == 1:
        changed, warnings, err = route_into_registry(reg, o.sources[0], live)
    else:
        print("error: cannot adopt multi-source file without a lockfile section map.")
        print("To resolve, review the changes on disk and manually edit the registry partials:")
        for src in o.sources:
            print(f"  - registry/{_real_registry_rel(reg, src)}")
        return 1
    for w in warnings:
        print(f"  warn: {w}")
    if err:
        print(err)
        return 1
    print("adopted -> " + ", ".join(f"registry/{c}" for c in changed) if changed
          else "no changes detected — registry already matches.")
    return 0


def route_into_registry(reg: Registry, registry_path: str, payload_text: str,
                        sections: list[tuple[str, str]] | None = None,
                        keep_frontmatter: bool = False,
                        ) -> tuple[list[str], list[str], str | None]:
    """The accept engine — one routing core, two entrances: `adopt` (a live deployed
    file) and `review` (an inbox candidate snapshot) both end here.

    Single source: the whole body maps back to the one registry file (skills carry
    rendered frontmatter in the payload; it's stripped — the registry copy keeps its
    own). A brand-new path (`kind: new` candidates) is written verbatim.
    With `sections` (the per-section base of a multi-source document): the payload is
    split back into its partials via difflib alignment, every line of it to exactly one, and
    only the partials whose text changed are written.
    With `keep_frontmatter=True` (a console structured-metadata edit, `verbatim: true`
    in its meta): the payload IS the full file — frontmatter reassembled server-side by
    `review.propose_meta_edit`, never operator-typed — so it's diffed and written whole
    instead of having its frontmatter stripped first.

    Returns (changed registry-relative paths, warnings, error). error is None on
    success; changed is empty when the payload already matches the registry.
    """
    if sections:
        carved = render.split_live_sections(sections, payload_text)
        if carved is None:
            srcs = "\n".join(f"  - registry/{src}" for src, _ in sections)
            return [], [], ("an edit spans a section boundary — it can't be attributed "
                            f"cleanly. Apply it by hand to the relevant partial(s):\n{srcs}")
        changed, warnings = [], []
        # One partial may own several regions (its prose split around a generated one, e.g.
        # a project node's `## Navigation` repo roster). Route it ONCE, from its regions
        # rejoined in document order — per-region writes would each clobber the last.
        for src in dict.fromkeys(s for s, _ in carved):
            if render.is_generated_source(src):
                continue   # a generated block routes to no registry partial — never adopted
            new_body = render.rejoin_regions(carved, src)
            partial = reg.partials.get(src)
            if partial is None:
                warnings.append(f"section {src!r} maps to no registry partial; skipped")
                continue
            # Fold any expanded personalization values back into their placeholder
            # tokens BEFORE comparing — scoped to the tokens `partial.body` actually
            # contains, so a partial that never used a placeholder is never touched.
            # Doing this before the comparison (not after, in _rewrite_registry_body)
            # matters: comparing expanded `new_body` against the placeholder-bearing
            # `partial.body` directly would report a phantom change on every deploy of
            # a personalized file and bake real values into the registry.
            reversed_body = render.reverse_expand_placeholders(reg, partial.body, new_body)
            if reversed_body != partial.body:
                _rewrite_registry_body(reg, src, reversed_body)
                changed.append(partial.rel)   # the real path — overlay-aware
        return changed, warnings, None
    if not registry_path:
        return [], [], ("no registry route for this content (multi-source candidate "
                        "without a per-section base) — apply it by hand.")
    clean = PurePosixPath(registry_path.replace("\\", "/"))
    if clean.is_absolute() or ".." in clean.parts:
        return [], [], f"path traversal refused: {registry_path!r} resolves outside its allowed directory"
    real = _real_registry_rel(reg, registry_path)   # route overlay-backed paths into local/
    real_clean = PurePosixPath(real.replace("\\", "/"))
    if real_clean.is_absolute() or ".." in real_clean.parts:
        return [], [], f"path traversal refused: {registry_path!r} resolves outside its allowed directory"
    dest = (reg.root / "registry" / real).resolve()
    reg_root_resolved = (reg.root / "registry").resolve()
    try:
        dest.relative_to(reg_root_resolved)
    except ValueError:
        return [], [], f"path traversal refused: {registry_path!r} resolves outside its allowed directory"
    if clean.parts[:2] == ("local", "targets"):
        allowed_dir = (reg.root / "registry" / "local" / "targets").resolve()
        try:
            dest.relative_to(allowed_dir)
        except ValueError:
            return [], [], f"path traversal refused: {registry_path!r} resolves outside its allowed directory"
    elif clean.parts[:2] == ("local", "identity"):
        allowed_dir = (reg.root / "registry" / "local" / "identity").resolve()
        try:
            dest.relative_to(allowed_dir)
        except ValueError:
            return [], [], f"path traversal refused: {registry_path!r} resolves outside its allowed directory"

    if not dest.is_file():
        # a `new` proposal: the payload IS the proposed file, frontmatter and all
        write_text(dest, payload_text.rstrip("\n") + "\n")
        return [real], [], None
    if keep_frontmatter or real.startswith("local/targets/") or real.startswith("local/identity/"):
        new_text = payload_text.rstrip("\n") + "\n"
        if dest.read_text(encoding="utf-8") == new_text:
            return [], [], None
        write_text(dest, new_text)
        return [real], [], None
    body = (render.strip_frontmatter(payload_text)
            if real.endswith("SKILL.md") else payload_text)
    current = dest.read_text(encoding="utf-8")
    m = _FM_SPLIT.match(current)
    current_body = (m.group(2) if m else current).strip("\n")
    # Same scoped reversal as the sectioned path above, keyed off this partial's own
    # current (placeholder-bearing) body.
    reversed_body = render.reverse_expand_placeholders(reg, current_body, body.strip("\n"))
    if reversed_body == current_body:
        return [], [], None
    _rewrite_registry_body(reg, real, reversed_body)
    return [real], [], None


def _lock_sections(reg: Registry, machine: str, deploy_path: str):
    """The (source, base_text) breakdown recorded for a multi-source file at deploy,
    or None if absent (file predates the record, or was never deployed here)."""
    entry = lockfile.machine_files(lockfile.load(reg.root), machine).get(deploy_path) or {}
    secs = entry.get("sections")
    return [(s["source"], s["text"]) for s in secs] if secs else None


# ── harvest ──────────────────────────────────────────────────────────────────
def cmd_harvest(reg: Registry, machine: str | None, adopt_all: bool) -> int:
    machines = [machine] if machine else list(reg.machines)
    lock = lockfile.load(reg.root)
    candidates: list[tuple[str, object]] = []
    for m in machines:
        for s in (classify_output(reg, m, o, lock) for o in _machine_outputs(reg, m)[0]):
            if s.state in ("drift", "conflict") and s.output.drift_policy == "harvest":
                candidates.append((m, s))
    if not candidates:
        print("no harvest candidates — no self-improving tool has edited a harvest file.")
        return 0
    print(f"{len(candidates)} harvest candidate(s) — tool edits to harvest-policy files:")
    for m, s in candidates:
        print(f"  [{m}] {s.output.deploy_path}  ({s.state})")
    if not adopt_all:
        print("\nReview each, then `adopt <path>` to pull it into the registry, "
              "or re-`deploy` to discard (registry wins). Use --adopt-all to adopt every one.")
        return 0
    print("\n--adopt-all: pulling each into the registry...")
    rc = 0
    for _m, s in candidates:
        rc |= cmd_adopt(reg, s.output.deploy_path)
    return rc


# ── registry write-back + lookup helpers ────────────────────────────────────
_FM_SPLIT = re.compile(r"^(---\n.*?\n---\n)(.*)$", re.DOTALL)


def _real_registry_rel(reg: Registry, path: str) -> str:
    """Resolve a logical registry path to the file that actually provides it. A partial
    overridden by the Mitos overlay carries a `local/` rel, so accepting a personal edit
    routes the write into registry/local/ (your private moat) instead of the public core.
    Idempotent: an already-real path (a skill rel, or a `local/...` path) returns unchanged."""
    p = reg.partials.get(path)
    return p.rel if p is not None else path


def _rewrite_registry_body(reg: Registry, rel: str, new_body: str) -> None:
    """Replace the body of a registry partial/skill file, preserving its frontmatter."""
    path = reg.root / "registry" / _real_registry_rel(reg, rel)
    text = path.read_text(encoding="utf-8")
    m = _FM_SPLIT.match(text)
    if m:
        write_text(path, m.group(1) + new_body.rstrip("\n") + "\n")
    else:
        write_text(path, new_body.rstrip("\n") + "\n")


def _find_output(reg: Registry, resolved: Path):
    for machine in reg.machines:
        for o in plan_machine(reg, machine):
            try:
                if expand(o.deploy_path).resolve() == resolved:
                    return machine, o
            except (OSError, RuntimeError):
                continue
    return None


def _apply_json_merge(o: Output, root: Path | None = None, prior: dict | None = None,
                      *, strict_parents: bool = False) -> bool:
    """Splice owned key paths into a tool-owned JSON file, preserving everything else.

    With `owned_prefixes` set and an owned LIST value, ownership narrows further: only
    entries starting with one of the prefixes are replaced (the compiler's own grants); all
    other entries are the user's and survive untouched.

    The target is a live file another program reads and writes (Claude Code's
    ~/.claude.json, a harness config), so the merge is built in memory, skipped when it
    changes nothing, and written through a temp file + `os.replace` — never in place. A
    live file that is not valid JSON is reported and left untouched (False): rewriting it
    would destroy whatever the user was in the middle of editing.

    `prior` is the lock record of this path: an owned entry the live file already holds that
    no earlier deploy recorded was not written by Mitos (a hand-added server, or one wired
    before entries were tracked) — the registry wins, and the deploy says so.
    """
    tgt = _dest(o.target_file, root)
    new_doc = json.loads(o.content)
    if not tgt.exists():
        try:
            write_text_atomic(tgt, o.content)
        except OSError:
            print(f"  warn: could not create {o.target_file}")
            return False
        print(f"  created {o.target_file} (merge target was absent)")
        return True
    try:
        live = json.loads(tgt.read_text(encoding="utf-8"))
        if not isinstance(live, dict):
            raise ValueError("top level is not an object")
    except (ValueError, OSError):
        print(f"  warn: {o.target_file} is not valid JSON — left untouched; "
              f"fix or remove it, then deploy again")
        return False
    before = json.dumps(live, sort_keys=True)
    for dotted in o.owned_keys:
        keys = dotted.split(".")
        new_val = new_doc
        for k in keys:
            new_val = new_val[k]
        node = live
        for k in keys[:-1]:
            if strict_parents and k in node and not isinstance(node[k], dict):
                print(f"  warn: {o.target_file}: {dotted} has a parent that is not a mapping")
                return False
            if not isinstance(node.get(k), dict):
                node[k] = {}                # absent, null or a scalar: replace with a mapping
            node = node[k]
        leaf = keys[-1]
        if (not (o.owned_prefixes and isinstance(new_val, list)) and leaf in node
                and dotted not in set((prior or {}).get("owned_keys") or [])):
            print(f"  replacing {dotted} in {o.target_file}: not written by Mitos")
        if o.owned_prefixes and isinstance(new_val, list):
            current = node.get(leaf)
            kept = [e for e in (current if isinstance(current, list) else [])
                    if not any(str(e).startswith(p) for p in o.owned_prefixes)]
            node[leaf] = kept + new_val
        else:
            node[leaf] = new_val
    if json.dumps(live, sort_keys=True) == before:
        return True                         # already as the registry says — leave the file alone
    try:
        write_text_atomic(tgt, json.dumps(live, indent=2, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"  warn: could not update {o.target_file}: {e} — left as it was; deploy again")
        return False
    print(f"  merged {o.owned_keys} into {o.target_file}")
    return True


def _apply_yaml_merge(o: Output, root: Path | None = None) -> bool:
    """Splice owned dotted keys into YAML while preserving user comments and fields."""
    tgt = _dest(o.target_file, root)
    try:
        original = tgt.read_text(encoding="utf-8") if tgt.exists() else ""
        live = _ruamel.load(original)
        if live is None:
            live = {}
        if not isinstance(live, dict):
            raise ValueError("top level is not a mapping")
        block = _ruamel.load(o.content)
    except (OSError, ValueError, YAMLError):
        print(f"  warn: {o.target_file} is unreadable or invalid YAML — left untouched")
        return False
    changed = False
    for dotted in o.owned_keys:
        keys = dotted.split(".")
        new_val = block
        for k in keys:
            new_val = new_val[k]
        node = live
        for k in keys[:-1]:
            node = node.setdefault(k, {})
            if not isinstance(node, dict):
                print(f"  warn: {o.target_file}: {dotted} has a parent that is not a mapping")
                return False
        if keys[-1] not in node or node[keys[-1]] != new_val:
            node[keys[-1]] = new_val
            changed = True
    if changed:
        buffer = StringIO()
        _ruamel.dump(live, buffer)
        try:
            write_text_atomic(tgt, buffer.getvalue())
        except OSError:
            print(f"  warn: could not update {o.target_file} — left untouched")
            return False
    print(f"  merged {o.owned_keys} into {o.target_file}")
    return True
