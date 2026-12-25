# 00 — TestGenEvalLite scope

Evaluate unit-v5 with repair-v2 on all 160 distinct Parquet `id` values. Keep
the original text `version` and the complete row population, including rows
without eligible units. Exclude edge and integration levels. Gold tests never
enter generation. Upload the full source file at its original path.

`oversize_ids` is descriptive. All 55 files with more than 30 eligible
definitions remain in scope. Also split any row whose worst-case request
count exceeds 30. The current planner keys work items by unit id, so duplicate
definitions in a file can map to one work item. Preserve both counts. On the
supplied archive the local Python processor found 53 rows above 30 distinct
IDs, 127 needing multiple chunks at five units per job and one with no units.
The persisted worker plan determines the actual run.

[Spec 01](01-freeze-and-quota-runner.md) owns generation and checkpoints.
Merging, AST validation of generated tests, packaging and benchmark scoring
are subsequent stages.
