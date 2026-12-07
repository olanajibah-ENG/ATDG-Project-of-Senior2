from core_ai.services.test_generation import planner
from core_ai.services.test_generation.integration_planning import _candidate_context, plan_groups
from core_ai.services.test_generation.languages.python_adapter import find_entry
from core_ai.services.test_generation.graphify import loader, merge, resolver
from core_ai.tests.test_generation.conftest import analysis_for

ALL = ["unit", "edge", "integration"]


def _ready(files):
    return [(path, analysis_for(name)) for path, name in files.items()]


def _graph(ready):
    fgs = [loader.load_file(p, a) for p, a in ready]
    return resolver.resolve_calls(merge.merge(fgs), fgs)


def test_game_plan_counts():
    plan, no_units = planner.build_plan(_ready({"game.py": "game.py"}), [], ALL)
    assert len(plan["units"]) == 14
    assert plan["skipped"] == []
    assert plan["work_items_count"] == 21
    assert no_units == []


def test_integration_planning_keeps_cross_owner_calls_and_skips_singletons():
    ready = _ready({"game.py": "game.py"})
    plan, _ = planner.build_plan(ready, [], ["unit"])
    groups, skips = plan_groups(_graph(ready), plan["units"], dict(ready))
    entry = "game.py::Student.enroll"
    enrollment = next(group for group in groups if group["entry_unit_id"] == entry)
    assert enrollment["member_unit_ids"] == [entry, "game.py::Course.add_student"]
    assert len(enrollment["group_id"]) == 64
    assert any(skip["reason"] == "no_integration_calls" for skip in skips)


def test_integration_planning_rejects_same_owner_two_hop_chain():
    entry, helper, leaf = ("cart.py::Cart.checkout", "cart.py::Cart._validate", "cart.py::Cart._price")
    graph = {
        "nodes": [{"id": unit, "type": "method"} for unit in (entry, helper, leaf)],
        "edges": [
            {"relation": "calls", "confidence": "EXTRACTED", "from": caller, "to": target}
            for caller, target in ((entry, helper), (helper, leaf))
        ],
    }
    groups, skips = plan_groups(graph, [{"id": entry}], {"cart.py": {}})
    assert groups == []
    assert skips == [{
        "level": "integration", "unit": entry, "path": "cart.py", "reason": "no_cross_owner_calls",
    }]


def test_integration_group_identity_does_not_depend_on_member_discovery_order():
    from core_ai.services.test_generation.integration_planning import group_identity

    entry, first, second = "a.py::start", "b.py::first", "c.py::second"
    assert group_identity(entry, [entry, first, second]) == group_identity(entry, [entry, second, first])
    assert group_identity(entry, [entry, first, second]) != group_identity(first, [entry, first, second])


def test_integration_planning_deduplicates_before_removing_strict_subsets():
    ready = _ready({"game.py": "game.py"})
    first, second, parent = (
        "game.py::Course.add_student", "game.py::Student.enroll", "game.py::University.create_department",
    )
    graph = {
        "nodes": [{"id": uid, "type": "method"} for uid in (first, second, parent)],
        "edges": [
            {"relation": "calls", "confidence": "EXTRACTED", "from": caller, "to": target}
            for caller, target in [(second, first), (parent, first), (first, second)]
        ],
    }

    groups, skips = plan_groups(graph, [{"id": uid} for uid in (parent, second, first)], dict(ready))
    assert [group["member_unit_ids"] for group in groups] == [[parent, first, second]]
    assert {skip["unit"]: skip["reason"] for skip in skips} == {
        first: "subsumed_integration_group",
        second: "duplicate_integration_group",
    }


def test_integration_context_maps_import_alias_and_rejects_unbound_io():
    ready = _ready({"game.py": "game.py"})
    graph = _graph(ready)
    entry, callee = "game.py::Student.enroll", "game.py::Course.add_student"
    graph["edges"].append({"relation": "calls", "from": callee, "to": "ext.client.get"})
    imports = {"game.py": [{"module": "requests", "name": None, "asname": "client", "level": 0}]}

    context, reason = _candidate_context(graph, [entry, callee], dict(ready), imports)
    assert reason is None
    assert context["mock_targets"] == [
        {"unit_id": callee, "kind": "network", "patch_target": "game.client.get"},
    ]
    assert (entry, callee) in context["calls"]

    graph["edges"][-1]["to"] = "ext.requests.get"
    assert _candidate_context(graph, [entry, callee], dict(ready), imports) == (None, "external_unmockable")


def test_integration_context_measures_utf8_bytes_and_preserves_skip_precedence():
    from copy import deepcopy

    ready = deepcopy(_ready({"game.py": "game.py"}))
    graph = _graph(ready)
    entry, callee = "game.py::Student.enroll", "game.py::Course.add_student"
    analyses = dict(ready)
    _, callee_entry = find_entry(analyses["game.py"], callee)
    callee_entry["body"] = 'return "' + "é" * 13000 + '"'
    imports = {"game.py": []}

    assert _candidate_context(graph, [entry, callee], analyses, imports) == (None, "integration_context_too_large")
    graph["edges"].append({"relation": "calls", "from": callee, "to": "ext.requests.get"})
    assert _candidate_context(graph, [entry, callee], analyses, imports) == (None, "external_unmockable")
    callee_entry["body_truncated"] = True
    assert _candidate_context(graph, [entry, callee], analyses, imports) == (None, "body_truncated")


def test_work_items_follow_requested_levels():
    plan, _ = planner.build_plan(_ready({"game.py": "game.py"}), [], ["unit"])
    assert plan["work_items_count"] == 14
    plan, _ = planner.build_plan(_ready({"game.py": "game.py"}), [], ["unit", "edge"])
    assert plan["work_items_count"] == 21


def test_every_function_appears_exactly_once():
    plan, _ = planner.build_plan(_ready({"edge_cases.py": "edge_cases.py"}), [], ALL)
    planned = [u["id"] for u in plan["units"]]
    skipped = [s["unit"] for s in plan["skipped"]]
    assert len(planned) == len(set(planned))
    assert len(skipped) == len(set(skipped))
    assert set(planned).isdisjoint(skipped)
    assert len(planned) + len(skipped) == 11


def test_skip_shapes_for_files_and_units():
    plan, no_units = planner.build_plan(
        _ready({"edge_cases.py": "edge_cases.py", "no_units.py": "no_units.py"}),
        [{"path": "app.js", "reason": "unsupported_language"}],
        ALL,
    )
    assert {"path": "app.js", "reason": "unsupported_language"} in plan["skipped"]
    assert {"path": "no_units.py", "reason": "no_units"} in plan["skipped"]
    assert {"path": "edge_cases.py", "unit": "edge_cases.py::_helper", "reason": "private"} in plan["skipped"]
    assert no_units == ["no_units.py"]


def test_a_skip_never_removes_other_files_units():
    plan, _ = planner.build_plan(
        _ready({"game.py": "game.py", "no_units.py": "no_units.py"}),
        [{"path": "broken.py", "reason": "analysis_failed"}],
        ALL,
    )
    assert len(plan["units"]) == 14


def test_units_are_in_a_stable_order():
    ready = _ready({"b/game.py": "game.py", "a/game.py": "game.py"})
    first, _ = planner.build_plan(ready, [], ALL)
    second, _ = planner.build_plan(list(reversed(ready)), [], ALL)
    assert [u["id"] for u in first["units"]] == [u["id"] for u in second["units"]]
    assert first["units"][0]["id"] == "a/game.py::Person.__init__"
    assert first["units"][14]["id"] == "b/game.py::Person.__init__"


def test_units_carry_their_callees_when_a_graph_is_given():
    ready = _ready({"game.py": "game.py"})
    plan, _ = planner.build_plan(ready, [], ALL, _graph(ready))
    by_id = {u["id"]: u for u in plan["units"]}
    assert by_id["game.py::Student.enroll"]["callees"] == ["game.py::Course.add_student"]
    assert by_id["game.py::Course.add_student"]["callees"] == []
    assert "line" not in by_id["game.py::Student.enroll"]


def test_units_carry_their_externals_without_builtins():
    ready = _ready({"game.py": "game.py"})
    plan, _ = planner.build_plan(ready, [], ALL, _graph(ready))
    by_id = {u["id"]: u for u in plan["units"]}
    # enroll calls len() and print(): builtins are not externals
    assert by_id["game.py::Student.enroll"]["externals"] == []
    assert all("print" not in u["externals"] and "len" not in u["externals"] for u in plan["units"])


def test_real_externals_are_listed():
    from core_ai.services.test_generation.graphify import queries

    graph = {"nodes": [], "edges": [
        {"from": "a.py::f", "to": "ext.os.getcwd", "relation": "calls", "confidence": "INFERRED"},
        {"from": "a.py::f", "to": "ext.print", "relation": "calls", "confidence": "INFERRED"},
        {"from": "a.py::f", "to": "ext.os.getcwd", "relation": "calls", "confidence": "INFERRED"},
        {"from": "a.py::f", "to": "ext.typing", "relation": "imports", "confidence": "EXTRACTED"},
        {"from": "a.py::g", "to": "ext.requests.get", "relation": "calls", "confidence": "INFERRED"},
    ]}
    assert queries.externals(graph, "a.py::f") == ["os.getcwd"]
    assert queries.externals(graph, "a.py::g") == ["requests.get"]
