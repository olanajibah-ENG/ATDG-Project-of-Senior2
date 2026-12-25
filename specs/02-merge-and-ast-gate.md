# 02 — Merge unit outputs and the AST/pyflakes gate

`merge_unit_tests.py` turns `lite-local/results/<id>/{units,raw_units}` into
`lite-local/results/merged_{ready,raw}/<id>/{merged_test.py,merge_report.json}`
— the exact layout `handoff.py pack` copies into the bundle.

## Arms

- **ready** — `units/*.py`: accepted `test_code` after generation+repair.
  Strict gate: every unit must survive.
- **raw** — `raw_units/*.py`: the first raw model answer per unit
  (paper-comparable). Markdown fences are stripped to recover the code block;
  answers that still do not parse are skipped and recorded under `problems`
  but do not fail the row. pyflakes findings are informational only.

## Gate (`merge_report.json`)

- `ok`: merged file parses (`ast.parse`), test function/class names are
  unique across units, at least one unit included; for `ready` additionally
  no unit may be skipped and pyflakes must report no undefined-name
  (F82x) or syntax (E9xx) findings.
- `tests`: `{test_or_class_name: unit_id}` — used by `compute_metrics.py`
  for per-unit pass grouping when per-test counts exist.
- `warnings`: pyflakes style findings (unused imports are expected — every
  unit carries its own imports).

`handoff.py verify --arm raw|ready` requires `merge_report.json.ok` and a
parseable `merged_test.py` for every non-empty row of the requested arm.

## Run

```powershell
python tgeval_lite/merge_unit_tests.py --results Ai_project/lite-local/results
python tgeval_lite/merge_unit_tests.py --results Ai_project/lite-local/results --ids sympy__sympy-20442-43
```

Requires `pyflakes` (`pip install pyflakes`); without it the check is skipped
and recorded under `warnings`.
