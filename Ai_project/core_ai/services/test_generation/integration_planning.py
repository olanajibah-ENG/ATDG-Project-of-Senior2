"""Eligibility and stable identity for integration plans."""

import hashlib
import json

from .context import build_unit_context, test_name_stem
from .graphify.loader import load_file
from .graphify.queries import externals, index_calls, integration_candidates
from .languages.base import PythonAdapter
from .languages.python_adapter import find_entry, module_name, split_unit_id


_IO_ROOTS = {
    "network": {"requests", "httpx", "urllib", "socket", "aiohttp", "http"},
    "database": {"sqlite3", "psycopg", "psycopg2", "pymongo", "sqlalchemy"},
    "filesystem": {"pathlib", "shutil", "builtins"},
    "process": {"subprocess", "multiprocessing"},
}
_OS_IO = {"open", "remove", "unlink", "mkdir", "makedirs", "listdir", "scandir", "rename",
          "replace", "rmdir", "stat", "walk", "system", "popen", "fork", "execv", "spawnv"}


def _owner(unit_id):
    path, class_name, _ = split_unit_id(unit_id)
    return module_name(path), class_name


def group_identity(entry, members):
    canonical = json.dumps([entry, sorted(members)], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _io_kind(name):
    root, _, member = name.partition(".")
    if name == "open" or root == "os" and member in _OS_IO:
        return "process" if member in {"system", "popen", "fork", "execv", "spawnv"} else "filesystem"
    return next((kind for kind, roots in _IO_ROOTS.items() if root in roots), None)


def _mock_targets(graph, member, imports):
    path, _, _ = split_unit_id(member)
    module = module_name(path)
    bindings = {}
    for imported in imports:
        if imported["level"] or not imported["module"]:
            continue
        root = imported["module"]
        name = imported["name"]
        spelling = imported["asname"] or name or root.split(".")[0]
        bindings[spelling] = (
            f"{root}.{name}" if name else root if imported["asname"] else spelling
        )

    calls = set(externals(graph, member))
    if any(edge.get("from") == member and edge.get("to") == "ext.open"
           and edge.get("relation") == "calls" for edge in graph["edges"]):
        calls.add("open")
    targets = []
    for call in sorted(calls):
        root, sep, suffix = call.partition(".")
        resolved = f"{bindings[root]}{sep}{suffix}" if root in bindings else call
        kind = _io_kind(resolved)
        if not kind:
            continue
        if root in bindings:
            patch_target = f"{module}.{call}"
        elif call == "open":
            patch_target = "builtins.open"
        else:
            return None
        targets.append({"unit_id": member, "kind": kind, "patch_target": patch_target})
    return targets


def _candidate_context(graph, members, analyses, imports):
    if len(members) < 2:
        return None, "no_integration_calls"
    if len({_owner(member) for member in members}) == 1:
        return None, "no_cross_owner_calls"

    bodies = []
    for member in members:
        path, _, _ = split_unit_id(member)
        _, entry = find_entry(analyses[path], member)
        if not entry or entry.get("body_truncated") or not entry.get("line_start"):
            return None, "body_truncated"
        body = entry.get("body")
        if not isinstance(body, str) or not body.strip():
            return None, "body_truncated"
        bodies.append(body)

    mocks = []
    for member in members:
        path, _, _ = split_unit_id(member)
        targets = _mock_targets(graph, member, imports[path])
        if targets is None:
            return None, "external_unmockable"
        mocks.extend(targets)

    entry = members[0]
    key = group_identity(entry, members)
    position = {member: index for index, member in enumerate(members)}
    edges = {
        (edge["from"], edge["to"]) for edge in graph["edges"]
        if edge.get("relation") == "calls" and edge.get("confidence") == "EXTRACTED"
        and edge.get("from") in position and edge.get("to") in position
    }
    group = {
        "group_id": key,
        "entry_unit_id": entry,
        "member_unit_ids": members,
        "calls": sorted(edges, key=lambda pair: (position[pair[0]], position[pair[1]])),
        "mock_targets": mocks,
    }
    context = build_group_context(group, analyses, PythonAdapter())
    encoded = json.dumps(context, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    if any(len(body.splitlines()) > 120 for body in bodies) or len(encoded) > 24 * 1024:
        return None, "integration_context_too_large"
    return group, None


def build_group_context(group, analyses, adapter):
    member_contexts = []
    for member in group["member_unit_ids"]:
        path, owner, _ = split_unit_id(member)
        unit = {"id": member, "file": path, "kind": "method" if owner else "function"}
        context = build_unit_context(unit, analyses, adapter, level="integration")
        if context is None:
            return None
        member_contexts.append({"unit": context["unit"], "class": context["class"]})

    entry, key = group["entry_unit_id"], group["group_id"]
    return {
        "kind": "integration",
        "group_id": key,
        "entry_unit_id": entry,
        "members": member_contexts,
        "calls": group["calls"],
        "mock_targets": group["mock_targets"],
        "rules": {"framework": "pytest", "test_name": f"test_{test_name_stem(entry)}_{key}__integration_<n>"},
    }


def plan_groups(project_graph, units, analyses):
    groups, skips = [], []
    candidates = {}
    imports = {path: load_file(path, analysis)["imports"] for path, analysis in analyses.items()}
    outgoing = index_calls(project_graph)

    def skip(entry, reason):
        path, _, _ = split_unit_id(entry)
        skips.append({"level": "integration", "unit": entry, "path": path, "reason": reason})

    for members in integration_candidates(project_graph, (unit["id"] for unit in units), analyses):
        entry = members[0]
        group_graph = {"edges": [edge for member in members for edge in outgoing.get(member, ())]}
        group, reason = _candidate_context(group_graph, members, analyses, imports)
        key = frozenset(members)
        if reason:
            skip(entry, reason)
        elif key in candidates:
            skip(entry, "duplicate_integration_group")
        else:
            candidates[key] = group

    for key, group in candidates.items():
        entry = group["entry_unit_id"]
        if any(key < other for other in candidates):
            skip(entry, "subsumed_integration_group")
            continue
        groups.append(group)

    return groups, sorted(skips, key=lambda item: item["unit"])
