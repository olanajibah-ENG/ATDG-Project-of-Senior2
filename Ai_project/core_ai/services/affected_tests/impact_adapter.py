"""Build impact inputs from the existing F1 graph resolver and analysis reader."""
import ast
import builtins

from core_ai.services.test_generation import planner
from core_ai.services.test_generation.graphify import loader, merge, resolver
from core_ai.services.test_generation.languages.python_adapter import is_python


def requires_analysis(file_type, path):
    """The F1 planner consumes analyzed Python source, not support files."""
    return is_python(file_type, path)


def analysis_side(reader, project_id, version_number):
    if version_number is None:
        return {"ranges": {}, "graph": {"nodes": [], "edges": []}, "call_sites": {},
                "incomplete_units": [], "eligible_units": []}
    analyzed = []
    incomplete = []
    for file in reader.files_of_version(project_id, version_number):
        if not requires_analysis(file.get("file_type"), file["path"]):
            continue
        analysis = reader.analysis_of(file["file_id"])
        if analysis is None:
            incomplete.append(f"{file['path']}::__unknown__")
        else:
            analyzed.append((file["path"], analysis))
    file_graphs = [loader.load_file(path, analysis) for path, analysis in analyzed]
    graph = resolver.resolve_calls(merge.merge(file_graphs), file_graphs)
    index = resolver._Index(file_graphs)
    paths = {item["path"] for item in file_graphs}
    ranges, sites, signatures = {}, {}, {}

    for fg in file_graphs:
        path = fg["path"]
        units = [(None, name, entry) for name, entry in fg["functions"].items()]
        for class_name, cls in fg["classes"].items():
            units.extend((class_name, name, entry) for name, entry in cls["methods"].items())
        external_names = {
            imp.get("asname") or imp.get("name") or (imp.get("module") or "").split(".")[0]
            for imp in fg["imports"]
            if imp.get("module") and resolver._module_file(imp["module"], imp.get("level", 0), path, paths) is None
        }
        ranges[path] = []
        for class_name, name, entry in units:
            unit = merge.qualify(path, f"{class_name}.{name}" if class_name else name)
            first, last = entry.get("line_start"), entry.get("line_end")
            if not isinstance(first, int) or not isinstance(last, int) or first <= 0 or last < first:
                incomplete.append(unit)
                continue
            ranges[path].append((unit, first, last))
            signatures[unit] = ({key: entry.get(key) for key in ("parameters", "return_type", "decorators", "is_async")}
                                if isinstance(entry.get("parameters"), list) else None)
            tree = resolver._parse_body(entry)
            resolved = resolver._resolve_unit(index, path, class_name, entry)
            if tree is None or resolved is None:
                incomplete.append(unit)
                continue
            _, handled = resolved
            diagnostics = []
            for call in ast.walk(tree):
                if not isinstance(call, ast.Call):
                    continue
                name = ast.unparse(call.func)
                root = name.split(".", 1)[0]
                if name in handled or (name.startswith("super().") and "super" in handled):
                    kind = "resolved"
                elif (isinstance(call.func, ast.Name) and hasattr(builtins, name)) or root in external_names:
                    kind = "external"
                else:
                    kind = "unresolved"
                diagnostics.append({"unit": unit, "line": call.lineno, "column": call.col_offset,
                                    "expression": name, "kind": kind})
            sites[unit] = diagnostics

    plan, _ = planner.build_plan(analyzed, [], ["unit"], graph)
    group_plan, _ = planner.build_plan(analyzed, [], ["unit", "edge", "integration"], graph)
    work_items = [{"unit_id": unit.get("entry_unit_id", unit["id"]), "level": level,
                   **({"member_unit_ids": unit["member_unit_ids"]} if level == "integration" else {})}
                  for unit, level in planner.work_items(group_plan, ["unit", "edge", "integration"])]
    return {"ranges": ranges, "graph": graph, "call_sites": sites, "incomplete_units": incomplete,
            "signatures": signatures, "groups": group_plan["integration_groups"], "work_items": work_items,
            "eligible_units": [unit["id"] for unit, level in planner.work_items(plan, ["unit"])]}
