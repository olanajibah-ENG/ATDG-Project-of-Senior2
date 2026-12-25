# 02 — Merge unit outputs and the AST/pyflakes gates

`merge_unit_tests.py` turns `lite-local/results/<id>/{units,raw_units}` into
`lite-local/results/merged_{ready,raw}/<id>/{merged_test.py,merge_report.json}`
— the exact layout `handoff.py pack` copies into the bundle.

## Arms

- **ready** — `units/*.py`: accepted `test_code` after generation+repair.
- **raw** — `raw_units/*.py`: the first raw model answer per unit
  (paper-comparable). Markdown fences are stripped to recover the code block.

## Ordering

Units are merged in `chunk_manifest.json` order (chunk `index`, then position
inside `chunks[].units`). `records_summary.json` (`unit_id → file`) is the
primary file lookup; the `# unit:` header and the `{chunk}_{pos}.py` filename
are fallbacks. Files not covered by the manifest are appended last, sorted by
name, and listed under `unplanned_units`.

## Per-unit gate

Each unit is gated before merging; a failing unit is **excluded** and recorded
under `problems` — the row survives as long as other units do:

- `ast.parse` must succeed;
- pyflakes must report no hard errors (`UndefinedName`, `UndefinedLocal`,
  `DuplicateArgument`, `ReturnOutsideFunction`, … — see `PROBLEM_MSG`).
  Style findings (unused imports, redefinitions) are warnings only.

Missing outputs (manifest unit with no file in the arm directory) are excluded
the same way.

## Merge transform (deterministic)

- `from __future__ import …` is hoisted to the top of the merged file.
- **Exact duplicates dropped**: a top-level `def`/`class`/`import`/`from`/
  `assign` whose `ast.dump` equals an earlier binding is removed. Nested or
  side-effecting duplicates are renamed instead of dropped.
- **Collisions renamed**: a different definition under a taken name becomes
  `<name>__lite<N>` (N = global sequence in manifest order). Every `Name`
  reference inside that unit that resolves to module scope is rewritten —
  scope-aware, so params/locals/class bodies/comprehension targets are
  respected. Test logic and `assert` statements are never modified.
- **Fixture params follow**: pytest injects fixtures by parameter name, so
  when a `@pytest.fixture` def is renamed, same-unit function parameters
  with that name (and their local references) are renamed too — otherwise
  the test would silently receive the earlier unit's fixture.
- **Import conflicts**: `import x.y as z` collisions get `as z__liteN`;
  `from m import n` collisions get `as n__liteN`; a dotted `import a.b.c`
  that would clobber an existing non-package `a` becomes
  `a__liteN = __import__('a.b.c')`. Two plain `import a.b`/`import a.c`
  sharing top package `a` are compatible and both kept.

## Merged-file gate and `ok`

The merged file must `ast.parse` and pyflakes must report no hard errors.
`ok=false` **only** when the merged file fails or no eligible unit survives
(`units_included == 0`). Per-unit exclusions do not fail the row.

`merge_report.json` fields: `ok`, `arm`, `units_count` (pinned to the
manifest's planned `unit_count`), `units`/`units_included`,
`units_excluded`, `units_deduped`, `empty`, `skipped`, `problems`,
`warnings`, `tests` (`{final_test_name: unit_id}`), `renames`,
`unplanned_units`. `handoff.py verify --arm raw|ready` requires `ok`, a
parseable `merged_test.py`, and `units_count == manifest.unit_count` for
every non-empty row of the requested arm.

## Metric caveat — excluded units can inflate scores

The raw arm intentionally tolerates broken first answers: unusable units are
excluded instead of sinking the row. This means `all_pass`/`any_pass` for
`raw` are computed over the **surviving** subset — a row whose broken units
are dropped can score higher than the paper's raw number, which counts every
planned unit. `compute_metrics.py` therefore emits `excluded_units`
(`count` + `rows`) in `metrics.json`; **always report it next to
the pass rates** when comparing `raw` vs `ready` vs `gold`, and prefer the
paper-comparable reading that treats excluded units as failures.

Empty rows (`no_eligible_units`) get `ok=true`, `empty=true`, and **no**
`merged_test.py`, so they stay out of every arm.

## Run

```powershell
python tgeval_lite/merge_unit_tests.py --results Ai_project/lite-local/results
python tgeval_lite/merge_unit_tests.py --results Ai_project/lite-local/results --ids sympy__sympy-20442-43
```

Requires `pyflakes` (`pip install pyflakes`); without it the check falls back
to the `python -m pyflakes` CLI and is noted under `warnings`.
