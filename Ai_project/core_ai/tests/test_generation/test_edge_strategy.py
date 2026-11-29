from core_ai.services.test_generation.languages.base import adapter_for
from core_ai.services.test_generation.planner import build_plan
from core_ai.services.test_generation.strategies import STRATEGIES
from core_ai.services.test_generation.validation.examples import documented_test
from core_ai.services.test_generation.validation.validator import validate


def test_same_unit_has_distinct_edge_context_prompt_and_cache_key():
    entry = {"name": "limit", "body": "return min(n, 5)", "signature": "limit(n)"}
    analysis = {"class_diagram_data": {"module_functions": [entry]}}
    plan, _ = build_plan([("demo.py", analysis)], [], ["unit", "edge"])
    unit, = plan["units"]
    adapter = adapter_for("python")
    edge = STRATEGIES["edge"]()
    ordinary = STRATEGIES["unit"]()
    inputs = (unit, {"demo.py": analysis}, adapter)
    context = edge.build_context(*inputs)
    assert context["edge_hints"] == [{"kind": "boundary", "expression": "min(n, 5)"}]
    assert context["kind"] == "edge" and edge.prompt_version == "edge-v2"
    assert edge.request_hash(context) != ordinary.request_hash(ordinary.build_context(*inputs))
    _, prompt = edge.build_prompt(context, adapter)
    assert "min(n, 5)" in prompt and "test_limit__edge_<n>" in prompt


def test_edge_literal_doctest_and_compound_example():
    context = {"unit": {"name": "count", "import_statement": "from demo import count",
                        "docstring": ">>> count([])\n0\n>>> x = []; count(x)\n0"}}
    example = documented_test(context)
    assert example.count("    assert") == 1
    assert "assert count([]) == 0" in example


def test_exception_only_edge_test_passes_validation():
    answer = ("import pytest\nfrom demo import reserve\n"
              "def test_negative():\n    with pytest.raises(ValueError):\n        reserve(-1)")
    result = validate(answer, unit_id="demo.py::reserve", level="edge", allowed_roots={"demo"})
    assert result.ok
    assert "test_reserve__edge_1" in result.code
