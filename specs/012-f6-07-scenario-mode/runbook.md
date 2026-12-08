# F6 Scenario Mode — Operator Runbook (Spec 07)

Extends the Spec 06 runbook (`specs/011-f6-06-hardening/runbook.md`).
Scenario mode adds `steps[]` execution, `${secret:NAME}` handling, and a
`frontend_secrets` Mongo collection. All F6 state remains in Mongo
(`frontend_runs`, `frontend_audit`, `frontend_secrets`), Redis DB 1
(`f6:` keys, queue `test_frontend`), and GridFS bucket
`frontend_artifacts`.

## 1. Request shape

Two accepted shapes; both normalize to the same run config:

- **Flat (spec-kit)**: `{target_url, mode:"scenario", ownership_confirmed:true,
  steps:[…], secrets:{…}, allow_submit, viewports:[…], timeouts}`
- **Legacy**: `{target_url, configuration:{mode:"scenario", steps:[…], …}}`

Scenario-only fields (`steps`, `secrets`, `allow_submit`) are rejected on
smoke requests; scenario requests require `ownership_confirmed:true` and
reject smoke-only fields (`crawl_depth`, `max_pages`, …).

## 2. Steps contract

- 1–`F6_SCENARIO_MAX_STEPS` (30) steps; recommended ≤12 for the default
  budget. Per-step timeout `F6_SCENARIO_STEP_TIMEOUT_MS` (10 s default,
  overridable per run via `step_timeout_ms` in the run spec).
- Actions: `goto`, `click`, `fill`, `select`, `check`, `press`,
  `wait_for`, `expect_visible`, `expect_text`, `expect_url`,
  `screenshot`. Selectors: `role`+`name`, `label`, `text`, `test_id`,
  `css`. `goto` must be same-origin as `target_url`.
- At most one submit per step stream (`allow_submit:true` required;
  submit = submit-type controls or Enter inside a form). A second
  submit or any submit when disallowed fails the step with
  `submit_not_allowed`.
- First failed step → `status: failed`, failure screenshot captured and
  linked via `steps[i].screenshot_artifact_id`; remaining steps recorded
  as `skipped`. Run maps to `completed_with_issues` with
  `error.code=step_failed` (or `submit_not_allowed` details).

## 3. Secrets lifecycle

- `secrets:{NAME: value}` → Fernet-encrypted into `frontend_secrets`
  (key `run_id`, TTL `expires_at` = `F6_SECRETS_TTL_SECONDS`, 3600 s;
  unique index on `run_id`, TTL index on `expires_at`). Max
  `F6_SECRETS_MAX_PER_RUN` (20) entries; values capped.
- Celery dispatch carries only `${secret:NAME}` references — plaintext
  never enters the broker message or run doc. Worker resolves secrets
  and injects them into the runner container via `F6_SECRETS_B64` env.
- After the run reaches a terminal state the worker rewrites the result
  payload and trace-zip bytes replacing every secret value with `***`
  before artifact ingestion, then deletes the `frontend_secrets` doc.
  `f6.purge_retention` also sweeps `delete_expired()`.
- `F6_SECRETS_KEY` must be set or any run using `secrets` fails closed
  (run → `environment_error`). Generate: `python -c "from cryptography
  .fernet import Fernet; print(Fernet.generate_key().decode())"`.

## 4. Multi-viewport behavior

`viewports` defaults to `["desktop"]`; scenario accepts a non-empty subset
of `desktop`/`mobile` only (no `tablet`). Steps replay per viewport;
results carry `viewport` on each entry; screenshot artifacts are named
`<name>-<viewport>_<step>.png` to avoid collisions.

## 5. Budget / timeouts

- Runner budget `timeouts.total_ms` default raised for scenario;
  30 steps × 10 s can exceed a tight budget — set `total_ms` explicitly
  or keep step counts modest. Per-viewport time multiplies wall clock.
- `F6_RUNNER_TIMEOUT_SECONDS` (Docker kill) must stay above
  `total_ms` + margin so artifacts flush before SIGKILL — verified
  aligned during Gate C; do not lower it below the runner budget.

## 6. Troubleshooting

- `environment_error` at start with secrets configured → `F6_SECRETS_KEY`
  missing/invalid in `ai_django_app`/`f6_worker` env.
- `step_failed` with `blocked` → target page fired a request the L2
  guard rejected (long third-party URLs, private IPs). Check run
  `artifacts` trace; this is guard behavior, not a scenario bug.
- Secrets lingering in `frontend_secrets` → worker was killed mid-run;
  TTL index or `f6.purge_retention` cleans up. Never store plaintext
  there manually.
- Per-host 429s during verification → `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR`
  (5/h) per target host; expected.
