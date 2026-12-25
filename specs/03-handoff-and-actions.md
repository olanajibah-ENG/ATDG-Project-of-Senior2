# 03 — Hand-off bundle and GitHub Actions evaluation

Spec 02 (merge + AST gate) owns `merged_raw/` and `merged_ready/`. This spec
covers packaging (`tgeval_lite/`) and the `evaluate-lite` workflow. The gold
arm needs no merge: `export-arm --arm gold` reads `test_src` from the parquet.

## Pipeline

1. `make_batch.py` builds `batch/` (`batch.json` + `<id>/meta.json`) from
   `lite-local/input.json` + `tgeval_lite/data/test-lite.parquet`. `meta.json`
   carries id, instance_id, repo, text version, base_commit, code_file and the
   harness image name.
2. `plan_units.py` (inside `ai_web`, no LLM) writes
   `lite-local/results/<id>/chunk_manifest.json` using the same deterministic
   planner (`PythonProcessor` + `python_adapter.list_units`) and the same chunk
   sizing as `run_batch.py`. Needed for pre-generation bundles (gold smoke) and
   cross-checked against `run_state.json` after real runs.
3. `handoff.py pack` → `handoff/<label>/` + `.tar.gz` + `.sha256`.
   `handoff.py verify` checks sums, schema, text version, expected
   prompt/eval_tag, merge gate (`merge_report.json ok`) and chunk manifests.
   `oversize_ids` come from `tgeval_lite/batches_lite.json` (55 rows whose
   definition or unit count exceeds 30); `--strict-exclude-oversize` rejects
   them, otherwise they must carry `chunk_count >= 2` + manifest.
4. Upload the bundle to a `handoff` branch (`handoff/<label>/`) or as a Release
   asset (`<label>.tar.gz` + `.sha256`), then run `evaluate-lite` manually.

## Harness contract (verified against the pinned commit)

- `tasks.json` = parquet rows projected to repo, version, base_commit,
  preds_context, test_patch, test_file, code_file, patch, id, instance_id.
- `predictions.jsonl` records need `id`, `instance_id`,
  `model_name_or_path`, `preds={"full": [<merged test file text>]}`.
- The harness derives the image itself:
  `kdjain/swe-bench-<repo_with_underscores>-testbed:<version>`, except
  scikit-learn which uses `-instance:<instance_id>` (`lite_common.py`).
- Logs are `<id>.<model>.full.eval.log` with markers
  `>>>>> All Tests Passed`, `>>>>> Unfiltered Tests Passed`,
  `CoverageLOG: <pct>%`, `MutationLOG: <pct>%`.
- `record_eval_result.py` maps: any_pass = filtered suite passed (paper
  pass@1), all_pass = unfiltered suite passed (paper all pass@1),
  coverage/mutation stored as fractions. Per-test names are not recoverable
  from logs, so `counts` is null and `unit_all_pass`/`test_pass_rate` degrade
  to the unit-count fallback in `compute_metrics.py`.

## Deviations from the files originally attached

- `make_predictions.py` and `record_eval_result.py` were rewritten: the
  attached versions used fields the harness does not read (`model_patch`,
  `test_path`) and log names/patterns that do not exist.
- `harness_log_counts.patch` was dropped: it is corrupt and targets
  `report_helpers.py`, which does not exist at the pinned commit. Per-test
  counts are therefore unavailable (see above).
- `split_predictions.py` is used as attached; it groups by the `image` field
  emitted by `make_predictions.py`.

## Local smoke (gold arm, no LLM)

```powershell
# inside ai_web (deterministic planner, no model calls)
docker compose exec -T ai_web python -m evaluation.testgeneval.plan_units --ids sympy__sympy-20442-43,sympy__sympy-22005-21,sympy__sympy-18621-185

# host
python tgeval_lite/make_batch.py --out tmp/batch_smoke --ids sympy__sympy-20442-43,sympy__sympy-22005-21,sympy__sympy-18621-185
python -c "import json; json.dump({'unit_prompt':'unit-v5','eval_tag':'tgeval-lite-unit-v5-r1'}, open('tmp/expected.json','w'))"
python tgeval_lite/handoff.py pack --results Ai_project/lite-local/results --batch tmp/batch_smoke --out tmp/handoff_out --label sympy-smoke-gold --expected tmp/expected.json
python tgeval_lite/handoff.py verify tmp/handoff_out/sympy-smoke-gold --expected tmp/expected.json --batches tgeval_lite/batches_lite.json --arm gold
python tgeval_lite/handoff.py export-arm tmp/handoff_out/sympy-smoke-gold --arm gold --out tmp/merged_gold --parquet tgeval_lite/data/test-lite.parquet
python tgeval_lite/make_predictions.py --parquet tgeval_lite/data/test-lite.parquet --merged-root tmp/merged_gold --model atdg-gold-smoke --arm gold --out-dir tmp/eval_in
python tgeval_lite/split_predictions.py --predictions tmp/eval_in/predictions.jsonl --merged-root tmp/merged_gold --out tmp/eval_in/by_image
python -m unittest tgeval_lite.test_lite_eval
```

For `raw`/`ready` arms, Spec 02 must first produce `lite-local/results/
merged_<arm>/<id>/{merged_test.py,merge_report.json}`; `pack` picks them up
when `run_state.json` exists, and `verify --arm raw|ready` requires the
requested arm on every non-empty row.
