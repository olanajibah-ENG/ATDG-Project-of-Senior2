from core_ai.services.affected_tests.impact import calculate_impact, changed_lines


def side(units, edges=(), sites=None):
    ranges = {}
    for path, name, first, last in units:
        ranges.setdefault(path, []).append((f"{path}::{name}", first, last))
    return {"ranges": ranges, "graph": {"nodes": [{"id": unit, "type": "function"}
            for values in ranges.values() for unit, _, _ in values], "edges": list(edges)},
            "call_sites": sites or {}}


def edge(source, target, confidence="EXTRACTED"):
    return {"from": source, "to": target, "relation": "calls", "confidence": confidence}


def test_hunk_maps_only_changed_unit_and_two_reverse_hops():
    units = [("a.py", "one", 1, 3), ("a.py", "two", 5, 8), ("b.py", "caller", 1, 2),
             ("c.py", "outer", 1, 2), ("d.py", "third", 1, 2), ("e.py", "other", 1, 2)]
    graph = [edge("b.py::caller", "a.py::one"), edge("c.py::outer", "b.py::caller"),
             edge("d.py::third", "c.py::outer")]
    state = side(units, graph)
    patch = "@@ -2 +2 @@\n-    return 1\n+    return 2"
    result = calculate_impact([{"path": "a.py", "status": "modified", "patch": patch}],
                              state, state, eligible_units=[f"{p}::{n}" for p, n, _, _ in units])
    assert result["direct_head_units"] == ["a.py::one"]
    assert result["affected_units"] == ["a.py::one", "b.py::caller", "c.py::outer"]
    assert result["ratio"]["percent"] == 50
    assert result["mode"] == "subset"


def test_rename_and_removed_base_caller_evidence():
    base = side([("old.py", "f", 1, 2), ("caller.py", "c", 1, 2)], [edge("caller.py::c", "old.py::f")])
    head = side([("new.py", "f", 1, 2), ("caller.py", "c", 1, 2), ("other.py", "x", 1, 2)])
    result = calculate_impact([{"path": "new.py", "previous_path": "old.py", "status": "renamed"}],
                              base, head, eligible_units=["new.py::f", "caller.py::c", "other.py::x"])
    assert result["affected_units"] == ["caller.py::c", "new.py::f"]
    assert result["removed_units"] == []
    assert result["mode"] == "full"


def test_unresolved_threshold_and_inferred_caller_fallback():
    units = [("a.py", "f", 1, 3), ("b.py", "g", 1, 2), ("c.py", "h", 1, 2), ("d.py", "i", 1, 2)]
    sites = {"a.py::f": [{"kind": "unresolved", "unit": "a.py::f", "line": n} for n in range(3)]}
    state = side(units, [edge("b.py::g", "a.py::f", "INFERRED")], sites)
    result = calculate_impact([{"path": "a.py", "status": "modified", "patch": "@@ -2 +2 @@\n-x\n+y"}],
                              state, state, eligible_units=[f"{p}::{n}" for p, n, _, _ in units])
    assert "inferred_caller_omitted" in result["reasons"]
    assert "unresolved_calls_high" in result["reasons"]
    assert result["mode"] == "full"


def test_incomplete_hunk_requires_full():
    old, new, complete = changed_lines("@@ -1,2 +1,2 @@\n-old\n+new")
    assert not complete
    assert old == new == {1}

def test_analysis_adapter_uses_f1_unit_plan_and_distinct_call_sites():
    from core_ai.services.affected_tests.impact_adapter import analysis_side
    from core_ai.services.test_generation.readers import InMemoryAnalysisReader

    reader = InMemoryAnalysisReader()
    reader.add_file("file", "source.py", analysis={"class_diagram_data": {"module_functions": [
        {"name": "public", "body": "print(1)\nunknown()\nunknown()", "line_start": 1, "line_end": 4},
        {"name": "_private", "body": "return 1", "line_start": 6, "line_end": 7},
    ]}})
    reader.add_version("fixture", 1, ["file"])
    state = analysis_side(reader, "fixture", 1)
    assert state["eligible_units"] == ["source.py::public"]
    sites = state["call_sites"]["source.py::public"]
    assert [site["kind"] for site in sites].count("unresolved") == 2
    assert [site["kind"] for site in sites].count("external") == 1
