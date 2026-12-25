# 01 — Frozen unit generation and quota recovery

## Local setup

Run from the repository root in PowerShell. Host preparation needs PyArrow.
The command reads the single Parquet in the archive or accepts a Parquet
path. It writes only id, repo, text version, code_file and code_src.

```powershell
Push-Location Ai_project
python -m evaluation.testgeneval.run_batch --prepare "$HOME/Downloads/Telegram Desktop/data of TestGenEval_Lite.zip"
python -m unittest evaluation.testgeneval.test_run_batch evaluation.testgeneval.test_lite_planner
Pop-Location
```

Set TESTGEN_UNIT_PROMPT=unit-v5, a fixed TESTGEN_LLM_MODEL, a nonempty
TESTGEN_EVAL_TAG and the local OpenRouter credential in the existing .env.
Keep the same model, provider, context mode and tag for the entire run.
When workers are idle, refresh their environment and code after configuration
changes. UPM, Mongo, Redis, the upload worker and the test sandbox must be up.

```powershell
docker compose up -d --no-deps --force-recreate ai_web celery_worker testgen_sandbox_worker
```

Supply ATDG_USERNAME and ATDG_PASSWORD in the PowerShell environment for a
dedicated local Developer. For a new account only, also pass -e ATDG_EMAIL
before ai_web and append --signup once. Signup takes username, password and
email. Login must return role_type DEVELOPER. Never pass secret values as
command arguments. Use one runner per output directory.

```powershell
docker compose exec -T -e ATDG_USERNAME -e ATDG_PASSWORD ai_web python -m evaluation.testgeneval.run_batch --smoke
```

Smoke uses sympy__sympy-20442-43, sympy__sympy-22005-21 and
sympy__sympy-18621-185 (3, 4 and 33 units in local analysis). Remove --smoke
for all rows. Keep the same output directory to reuse completed smoke work.
To pre-compute chunk manifests without any model call (needed for a gold-arm
bundle before generation), run
`python -m evaluation.testgeneval.plan_units --ids <id,...>` inside ai_web;
it writes the same chunk_manifest.json shape the runner persists.
These commands can consume real model quota. No days or total token budget
is imposed. To change only the key, refresh the worker environment and
repeat the command without --signup.

## Execution and recovery

* The runner uses local UPM projects and folder-upload under /api/upm/.
  It saves task_id before polling tasks, then version_number before planning.
  Each tgeval-lite-<id> has one uploaded version for the run. The dataset's
  version remains a separate string. UPM creation and upload have no replay
  key. If a write response is lost, check UPM before retrying an upload,
  which could allocate a second version.
* The public jobs endpoint only selects paths. Inside ai_web the runner
  uses the same scope resolver, job repository and Celery pipeline after
  checking project access. A separate <id>:plan job stops before generation.
  Only unit records in the saved chunk are generated. The source stays intact.
* Capacity is min(20, floor(30 / ((1 + max repairs) × provider rounds))).
  Strict evaluation disables model fallback. Two repairs and two rounds give
  five units. The first plan freezes ordered chunk membership. Only unfinished
  records from the prior job can return to sandbox or repair. Ready records
  and final failures are never resubmitted.
* Ai_project/lite-local/results/run_manifest.json pins provider endpoint,
  model, prompt, repair, context, limits, owner and input digest. Workers
  check the freeze before advancing. run_state.json uses a flushed temporary
  file and atomic replacement. Each chunk stores task_id, version_number,
  job_id, attempt, job history, unit ids and outcomes. Save the intent
  <id>:<zero-based chunk_idx>:<one-based attempt> before creation. Mongo's
  unique user/key index returns the same job after a lost response. Commit
  the attempt and job_id together before polling. Keep the state directory
  with its account since keys are unique per user.
* Safe transport operations retry up to three times with backoff. An active
  job remains attached after transport exhaustion. blocked_quota, model
  unavailability and gateway failure checkpoint the stopped unit and exit 75.
  The next invocation creates a new job for unfinished work only. Terminal
  unit failures are recorded and the batch advances. Fatal configuration or
  job errors stop the runner for investigation.
* Under each id, raw_units contains first generation replies and units contains
  only accepted code. Map filenames through chunk results. A raw answer can
  be invalid Python. Spec 02 owns merging and AST checks.

## Raw-only mode (--raw-only)

`run_batch.py --raw-only` generates the unit-v5 answers and stops: the job
carries `lite_raw_only`, so `_finish` completes at stage `generated` instead of
handing over to the sandbox, and repair-v2 never runs (no sandbox means no
repairable failures). Chunk sizing drops the repair factor
(`repairs=0` in the budget). Each unit still writes `raw_units/<chunk>_<pos>.py`
plus a local `ast.parse` form check recorded as `syntax: ok|error` in
`records_summary.json`; unit status becomes `raw_generated`, `syntax_error`, or
the record's own failure reason. `blocked_quota` still exits 75 and resumes via
`lite_previous` (previous-job attempts are read for raw answers). The eval tag
and idempotency keys gain a `:raw` marker, and `raw_only` is part of the frozen
manifest. Real execution happens only on GitHub Actions; `map_failures.py`
then joins eval logs back to `unit_source_map` in `merge_report.json`.
