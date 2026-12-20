"""Queries over local call relationships and external dependencies."""

from collections import defaultdict, deque

from core_ai.services.test_generation.languages.python_adapter import split_unit_id
UNIT_TYPES = ("method", "function")


def integration_candidates(project_graph, entry_units, scoped_paths):
    """Yield each eligible entry's bounded breadth-first membership, including singletons."""
    scoped_paths = set(scoped_paths)
    local_units = {
        node["id"] for node in project_graph["nodes"]
        if node.get("type") in UNIT_TYPES and split_unit_id(node["id"])[0] in scoped_paths
    }
    neighbors = defaultdict(set)
    for edge in project_graph["edges"]:
        caller, target = edge.get("from"), edge.get("to")
        if (edge.get("relation") == "calls" and edge.get("confidence") == "EXTRACTED"
                and caller in local_units and target in local_units):
            neighbors[caller].add(target)
    ordered = {caller: sorted(targets) for caller, targets in neighbors.items()}

    for entry in sorted(set(entry_units) & local_units):
        if split_unit_id(entry)[2].startswith("_"):
            continue
        members = [entry]
        known = {entry}
        pending = deque([(entry, 0)])
        while pending and len(members) < 4:
            caller, depth = pending.popleft()
            if depth == 2:
                continue
            for target in ordered.get(caller, ()):
                if target in known:
                    continue
                known.add(target)
                members.append(target)
                pending.append((target, depth + 1))
                if len(members) == 4:
                    break
        yield members


def index_calls(project_graph):
    """Index outgoing calls once for planning a whole project."""
    outgoing = defaultdict(list)
    for edge in project_graph["edges"]:
        if edge.get("relation") == "calls":
            outgoing[edge.get("from")].append(edge)
    return outgoing


def callees(project_graph, unit_id, *, unit_ids=None):
    if unit_ids is None:
        unit_ids = {n["id"] for n in project_graph["nodes"] if n.get("type") in UNIT_TYPES}
    out = []
    for edge in project_graph["edges"]:
        if edge.get("relation") != "calls" or edge.get("from") != unit_id:
            continue
        target = edge.get("to")
        if target in unit_ids and target != unit_id and target not in out:
            out.append(target)
    return out


def externals(project_graph, unit_id):
    """External names a unit calls (`ext.os.getcwd` → `os.getcwd`), without Python builtins."""
    import builtins

    out = []
    for edge in project_graph["edges"]:
        if edge.get("relation") != "calls" or edge.get("from") != unit_id:
            continue
        target = edge.get("to") or ""
        if not target.startswith("ext."):
            continue
        name = target[4:]
        if name.split(".")[0] in dir(builtins) or name in out:
            continue
        out.append(name)
    return out
