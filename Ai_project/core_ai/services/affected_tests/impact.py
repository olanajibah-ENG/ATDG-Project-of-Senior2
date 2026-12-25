"""Deterministic F4 hunk mapping and conservative full-mode fallback."""
import re
from collections import defaultdict

from django.conf import settings


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
UNIT_TYPES = {"method", "function"}


def changed_lines(patch):
    """Return old/new changed line sets and whether all hunks were complete."""
    old_lines, new_lines = set(), set()
    old = new = old_end = new_end = None

    def finished():
        return old is None or (old == old_end and new == new_end)

    for line in patch.splitlines():
        header = HUNK.match(line)
        if header:
            if not finished():
                return old_lines, new_lines, False
            old, new = int(header[1]), int(header[3])
            old_end, new_end = old + int(header[2] or 1), new + int(header[4] or 1)
        elif line.startswith("\\ No newline at end of file"):
            continue
        elif old is None:
            return old_lines, new_lines, False
        elif line.startswith("-"):
            old_lines.add(old)
            old += 1
        elif line.startswith("+"):
            new_lines.add(new)
            new += 1
        elif line.startswith(" "):
            old += 1
            new += 1
        else:
            return old_lines, new_lines, False
        if old > old_end or new > new_end:
            return old_lines, new_lines, False
    return old_lines, new_lines, old is not None and finished()


def _units_on_lines(ranges, path, lines):
    mapped, uncovered = set(), set()
    for line in lines:
        matches = {unit for unit, first, last in ranges.get(path, ()) if first <= line <= last}
        if matches:
            mapped.update(matches)
        else:
            uncovered.add(line)
    return mapped, uncovered


def _all_units(ranges, path):
    return {unit for unit, _, _ in ranges.get(path, ())}


def _reverse(roots, graph, *, allow_inferred=False):
    local = {node["id"] for node in graph.get("nodes", []) if node.get("type") in UNIT_TYPES}
    incoming = defaultdict(set)
    for edge in graph.get("edges", []):
        if edge.get("relation") not in ("calls", "dispatch_candidate"):
            continue
        if edge.get("from") not in local or edge.get("to") not in local:
            continue
        if (edge.get("relation") == "calls" and edge.get("confidence") == "EXTRACTED") or allow_inferred:
            incoming[edge["to"]].add(edge["from"])
    seen = set(roots)
    frontier = set(roots)
    for _ in range(2):
        frontier = {caller for unit in frontier for caller in incoming[unit]} - seen
        seen.update(frontier)
    return seen


def calculate_impact(changes, base, head, *, eligible_units, compare_complete=True,
                     baseline_available=True, ancestry_verified=True, force_push=False):
    """Input sides contain unit ranges, a resolved graph and per-unit call-site evidence."""
    reasons = set()
    for condition, reason in (
        (not baseline_available, "baseline_unavailable"), (not compare_complete, "compare_incomplete"),
        (not ancestry_verified, "ancestry_unverified"), (force_push, "force_push"),
    ):
        if condition:
            reasons.add(reason)

    direct = {"base": set(), "head": set()}
    mappings, renames = [], {}
    base_ranges, head_ranges = base["ranges"], head["ranges"]
    for change in changes:
        path, status = change["path"], change.get("status")
        old_path = change.get("previous_path") or path
        if status == "renamed":
            renames[old_path] = path
        mapped = {}
        uncovered = {}
        patch = change.get("patch")
        if status in ("added", "removed") or (status == "renamed" and not patch):
            mapped["base"] = _all_units(base_ranges, old_path) if status != "added" else set()
            mapped["head"] = _all_units(head_ranges, path) if status != "removed" else set()
            if not mapped["base"] and not mapped["head"]:
                reasons.add("impact_mapping_incomplete")
        elif patch:
            old, new, complete = changed_lines(patch)
            mapped["base"], uncovered["base"] = _units_on_lines(base_ranges, old_path, old)
            mapped["head"], uncovered["head"] = _units_on_lines(head_ranges, path, new)
            if not complete or any(uncovered.values()) or not (old or new):
                reasons.add("impact_mapping_incomplete")
        else:
            mapped = {"base": set(), "head": set()}
            reasons.add("impact_mapping_incomplete")
        for side in direct:
            direct[side].update(mapped[side])
        mappings.append({"path": path, "previous_path": old_path, "status": status,
                         "base_units": sorted(mapped["base"]), "head_units": sorted(mapped["head"]),
                         "unmapped_lines": {side: sorted(lines) for side, lines in uncovered.items()}})

    affected = {}
    diagnostics = {}
    for side, data in (("base", base), ("head", head)):
        changed_paths = {item["previous_path"] if side == "base" else item["path"] for item in mappings}
        if any(unit.partition("::")[0] in changed_paths for unit in data.get("incomplete_units", ())):
            reasons.add("impact_mapping_incomplete")
        affected[side] = _reverse(direct[side], data["graph"])
        expanded = _reverse(direct[side], data["graph"], allow_inferred=True)
        inferred = expanded - affected[side]
        if inferred:
            reasons.add("inferred_caller_omitted")
        all_sites = data.get("call_sites", {})
        sites = [site for unit in sorted(direct[side]) for site in all_sites.get(unit, []) if site["kind"] != "external"]
        unresolved = [site for site in sites if site["kind"] == "unresolved"]
        rate = 100 * len(unresolved) / len(sites) if sites else 0
        if len(unresolved) >= settings.F4_UNRESOLVED_CALL_MINIMUM and rate > settings.F4_UNRESOLVED_CALL_PERCENT:
            reasons.add("unresolved_calls_high")
        if set(data.get("incomplete_units", ())) & direct[side]:
            reasons.add("impact_mapping_incomplete")
        inferred_edges = [edge for edge in data["graph"].get("edges", [])
                          if edge.get("relation") == "dispatch_candidate" or (
                              edge.get("relation") == "calls" and edge.get("confidence") == "INFERRED"
                              and not str(edge.get("to", "")).startswith("ext."))]
        diagnostics[side] = {"sites": sites, "unresolved": len(unresolved), "total": len(sites),
                             "rate": rate, "minimum": settings.F4_UNRESOLVED_CALL_MINIMUM,
                             "threshold": settings.F4_UNRESOLVED_CALL_PERCENT,
                             "all_unresolved": [site for unit in sorted(all_sites)
                                                for site in all_sites[unit] if site["kind"] == "unresolved"],
                             "inferred_edges": inferred_edges, "inferred_omitted_callers": sorted(inferred)}

    head_units = {unit for ranges in head_ranges.values() for unit, _, _ in ranges}
    surviving = set()
    removed = set()
    for unit in affected["base"]:
        old_path, _, local = unit.partition("::")
        candidate = f"{renames.get(old_path, old_path)}::{local}"
        if candidate in head_units:
            surviving.add(candidate)
        else:
            removed.add(unit)
    affected_head = affected["head"] | surviving
    eligible = set(eligible_units)
    count = len(eligible & affected_head)
    ratio = 100 * count / len(eligible) if eligible else 0
    if eligible and ratio > settings.F4_AFFECTED_UNIT_PERCENT:
        reasons.add("affected_ratio_exceeded")
    if not eligible:
        reasons.add("empty_scope")
    return {
        "mode": "full" if reasons else "subset", "reasons": sorted(reasons), "mappings": mappings,
        "direct_head_units": sorted(direct["head"]), "affected_units": sorted(affected_head),
        "removed_units": sorted(removed), "base_affected_units": sorted(affected["base"]),
        "ratio": {"affected": count, "eligible": len(eligible), "percent": ratio,
                  "threshold": settings.F4_AFFECTED_UNIT_PERCENT},
        "call_diagnostics": diagnostics,
    }
