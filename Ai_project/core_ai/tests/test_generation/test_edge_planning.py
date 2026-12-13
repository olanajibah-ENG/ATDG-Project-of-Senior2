import pytest

from core_ai.services.test_generation.languages.python_hints import edge_hints
from core_ai.services.test_generation.planner import build_plan, work_items
from core_ai.services.test_generation.runner import run_pass
from .test_generation import NOW, start


@pytest.mark.parametrize("body", [
    "if ok: pass", "if x: pass\nelif y: pass", "return a if ok else b",
    "while active: break", "match value:\n    case _: pass", "return a in b",
    "return x <= 1", "raise ValueError()", "return min(items)", "return max(items)",
])
def test_qualifying_bodies(body):
    hints, reason = edge_hints(body)
    assert hints and reason is None


@pytest.mark.parametrize("body", [
    "for x in values: pass", "assert value", "try: pass\nexcept Exception: pass",
    "a and b", "x = 3", "def inner(): return x < 7", "async def inner(): raise ValueError()",
    "class Inner: x = max(items)", "return lambda x: x > 1",
])
def test_ineligible_bodies(body):
    assert edge_hints(body) == ([], "no_edge_conditions")


def test_cap_and_order_without_running_body():
    body = "dangerous_call()\n" + "\n".join(f"value == {i}" for i in range(15))
    hints, _ = edge_hints(body)
    assert [h["expression"] for h in hints] == [f"value == {i}" for i in range(12)]
    hints, _ = edge_hints("return max(a) if ok else min(b)")
    assert [h["expression"] for h in hints] == ["max(a)", "ok", "min(b)"]


def test_edge_plan_skip_precedence():
    functions = [
        {"name": "_hidden", "body": None}, {"name": "absent"},
        {"name": "broken", "body": "if ("}, {"name": "cut", "body": "if x: pass", "body_truncated": True},
        {"name": "plain", "body": "return value"}, {"name": "ready", "body": "return min(items)"},
    ]
    analysis = {"class_diagram_data": {"module_functions": functions}}
    plan, _ = build_plan([("demo.py", analysis)], [], ["edge"])
    assert plan["work_items_count"] == 1
    assert [u["id"] for u in plan["units"]] == ["demo.py::ready"]
    assert {s["unit"].split("::")[1]: s["reason"] for s in plan["skipped"]} == {
        "_hidden": "private", "absent": "body_truncated", "broken": "body_truncated",
        "cut": "body_truncated", "plain": "no_edge_conditions",
    }
    mixed, _ = build_plan([("demo.py", analysis)], [], ["unit", "edge"])
    assert "demo.py::plain" in [u["id"] for u in mixed["units"]]


def test_mixed_plan_keeps_unit_work_and_stores_edge_skip_internally():
    analysis = {"class_diagram_data": {"module_functions": [
        {"name": "plain", "body": "return value"},
    ]}}
    levels = ["unit", "edge"]
    plan, _ = build_plan([("demo.py", analysis)], [], levels)

    assert [(unit["id"], level) for unit, level in work_items(plan, levels)] == [
        ("demo.py::plain", "unit"),
    ]
    assert plan["skipped"] == []
    assert plan["level_skips"] == [{
        "level": "edge", "path": "demo.py", "unit": "demo.py::plain", "reason": "no_edge_conditions",
    }]


def test_edge_only_plan_counts_unit_without_edge_work_as_skipped():
    analysis = {"class_diagram_data": {"module_functions": [
        {"name": "plain", "body": "return value"},
    ]}}
    plan, _ = build_plan([("demo.py", analysis)], [], ["edge"])

    assert plan["units"] == []
    assert plan["work_items_count"] == 0
    assert plan["skipped"] == [{"path": "demo.py", "unit": "demo.py::plain", "reason": "no_edge_conditions"}]
    assert plan["level_skips"] == []


@pytest.mark.parametrize("level,count,done", [("edge", 7, False), ("integration", 3, False)])
def test_single_level_planning(level, count, done, repo, reader, records, make_project):
    make_project({"game.py": "game.py"})
    job_id = start(repo, reader, levels=[level])
    result = run_pass(job_id, repo, reader, None, NOW, then_generate=True, record_repo=records)
    job = repo.get(job_id)
    assert result.done is done
    assert job["plan"]["work_items_count"] == count
    assert len(records.list(job_id)) == (0 if done else count)
    assert job["stage"] == ("planned" if done else "preflight")


def test_zero_edge_job_finishes_in_planning(repo, reader, records, make_project):
    make_project({"empty.py": "no_units.py"})
    job_id = start(repo, reader, levels=["edge"])
    result = run_pass(job_id, repo, reader, None, NOW, then_generate=True, record_repo=records)
    job = repo.get(job_id)
    assert result.done and job["status"] == "completed" and job["stage"] == "planned"
    assert job["coverage"] == {"available": False, "reason": "no_ready_tests"}
    assert job["llm_requests"] == 0 and records.list(job_id) == []
