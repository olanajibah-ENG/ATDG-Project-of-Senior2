"""Builds the plan of a job: planned units, everything skipped with its reason, and the work-item count.

Each work item pairs one planned unit with one applicable requested level.
"""
from core_ai.services.test_generation.graphify import queries
from core_ai.services.test_generation.languages import python_adapter
from .languages.python_hints import edge_hints
from .integration_planning import plan_groups
from .statuses import Level


def work_items(plan, levels):
    units = {unit["id"]: unit for unit in plan["units"]}
    for unit in units.values():
        for level in levels:
            if level == Level.UNIT or (level == Level.EDGE and unit.get('edge_hints')):
                yield unit, level
    for group in plan.get("integration_groups", ()):
        yield {**units[group["entry_unit_id"]], **group}, Level.INTEGRATION


def build_plan(ready_files, skipped_files, levels, project_graph=None):
    """
    ready_files   : [(path, analysis)] — analysed Python files
    skipped_files : [{path, reason}]   — files the gate or the scope already gave up on
    → ({units, skipped, work_items_count}, no_unit_paths)
    """
    units, skipped, no_unit_paths = [], [], []
    edge_skips = []
    outgoing = queries.index_calls(project_graph) if project_graph else {}
    unit_ids = {node["id"] for node in project_graph["nodes"] if node.get("type") in queries.UNIT_TYPES} if project_graph else set()
    for entry in sorted(skipped_files, key=lambda s: s["path"]):
        skipped.append({"path": entry["path"], "reason": entry["reason"]})

    for path, analysis in sorted(ready_files, key=lambda item: item[0]):
        file_units, file_skips = python_adapter.list_units(path, analysis, edge_requested=Level.EDGE in levels)
        if not file_units and any("unit" not in s for s in file_skips):
            no_unit_paths.append(path)
        for unit in file_units:
            unit = dict(unit)
            unit.pop("line", None)
            unit_graph = {"edges": outgoing.get(unit["id"], ())}
            unit["callees"] = queries.callees(unit_graph, unit["id"], unit_ids=unit_ids)
            unit["externals"] = queries.externals(unit_graph, unit["id"])
            if Level.EDGE in levels:
                _, entry = python_adapter.find_entry(analysis, unit["id"])
                hints, reason = edge_hints((entry or {}).get("body"))
                if reason:
                    skip = {"path": path, "unit": unit["id"], "reason": reason}
                    if levels == [Level.EDGE]:
                        skipped.append(skip)
                        continue
                    edge_skips.append(skip)
                unit["edge_hints"] = hints
            units.append(unit)
        skipped.extend(file_skips)

    groups, integration_skips = [], []
    if Level.INTEGRATION in levels and project_graph:
        groups, integration_skips = plan_groups(project_graph, units, dict(ready_files))
        skipped.extend(integration_skips)

    plan = {"units": units, "skipped": skipped, "integration_groups": groups, "level_skips": []}
    items = list(work_items(plan, levels))
    planned_units = {unit["id"] for unit, _ in items}
    skipped_units = {skip["unit"] for skip in skipped if "unit" in skip}
    for skip in edge_skips:
        unit_id = skip["unit"]
        if unit_id in planned_units or unit_id in skipped_units:
            plan["level_skips"].append({"level": Level.EDGE, **skip})
        else:
            skipped.append(skip)
            skipped_units.add(unit_id)
    plan["work_items_count"] = len(items)
    return plan, no_unit_paths
