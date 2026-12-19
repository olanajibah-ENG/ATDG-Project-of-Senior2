from core_ai.services.affected_tests.coverage import merge_rows


def row(path, covered):
    return {"file": path, "statements": 10, "covered": covered, "branches": 0, "branches_covered": 0}


def test_partial_touched_file_cannot_replace_old_coverage():
    measured = {"files": [row("a.py", 4)]}
    baseline = {"files": [row("a.py", 8), row("b.py", 7), row("deleted.py", 3)]}
    common = dict(python_paths={"a.py", "b.py"}, touched_paths={"a.py"},
                  eligible_units={"a.py::f", "a.py::g", "b.py::h"}, mode="subset")
    assert merge_rows(measured, baseline, executed_units={"a.py::f"}, **common) is None
    merged = merge_rows(measured, baseline, executed_units={"a.py::f", "a.py::g"}, **common)
    assert merged["totals"]["line_pct"] == 55
    assert [row["provenance"] for row in merged["files"]] == ["subset", "carried_forward"]
    assert "deleted.py" not in [row["file"] for row in merged["files"]]
