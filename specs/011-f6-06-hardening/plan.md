# Spec 06 — Implementation Plan: Hardening & Smoke Acceptance

## 1. Technical context

- Django + Celery (`test_frontend` queue, Redis DB 1), MongoDB via
  `get_mongo_db()`, GridFS bucket `frontend_artifacts`, pymongo GridFS,
  `redis` client already used by `rate_limiter.py`.
- F6-owned code now spans `core_ai/services/frontend_testing/` (shims +
  service modules), `core_ai/models/frontend_testing.py`,
  `core_ai/repository/frontend_{run,artifact}_repo.py`,
  `core_ai/celery_tasks/frontend_tasks.py`,
  `core_ai/views/frontend_test_views.py`.
- Periodic work uses the `worker_ready` signal pattern already proven for
  `f6.reap_expired` (no Celery beat service).

## 2. Component design

### 2.1 Rate limiting — `services/frontend_testing/rate_limiter.py`

Keep class name `RateLimiter` and fail-closed semantics; change signature
to `check_rate_limit(user_id, project_id, target_host)`:

1. **Active run (Mongo, fail closed)**: count
   `frontend_runs` docs `{user_id, status in (queued, running)}` via the
   run repo's collection (add `count_active(user_id)` to
   `MongoFrontendRunRepo`/`InMemoryFrontendRunRepo` — F6-owned file).
   `>= F6_ACTIVE_RUN_LIMIT` (1) → `rate_limited` with
   `retry_after_seconds` = min(time-to-live estimate, 60).
2. **Daily (Redis)**: `INCR f6:day:{user_id}`; `EXPIRE 86400` on first hit.
   `> F6_DAILY_RUN_LIMIT` (20) → 429.
3. **Per-host (Redis)**: `INCR f6:host:{host}`; `EXPIRE 3600` on first
   hit. `> F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` (5) → 429.

Counters 2–3 increment during the check (check-and-increment in one
pipeline). `CreateRunView` compensates with `DECR` on both keys if
`send_task` dispatch fails (best-effort, logged). Host key =
`urlsplit(target_url).hostname` lowercased — port/userinfo excluded.

Ordering note: validation (`validate_target_url`) still runs **before**
the limiter so malformed/blocked targets never consume quota.

### 2.2 Audit — `core_ai/repository/frontend_audit_repo.py` (new, canonical)

Placed in the unified repository layout so `frontend_artifact_repo.py`
(F6-owned, outside the service package) can import it without violating
the "only entry files import the F6 package" boundary rule.
`services/frontend_testing/audit.py` is a thin re-export shim.

```python
def record_audit(action: str, actor: str, run_id: str,
                 changes: Optional[dict] = None) -> None
```

- `insert_one` into `settings.F6_AUDIT_COLLECTION`:
  `{audit_id: ObjectId(), run_id, action, actor, changes, timestamp}`.
- Whole body wrapped: any exception → `logger.warning`, return `None`.
- Actors: `user:{user_id}` (API create), `worker` (run_smoke
  transitions), `system` (sweeper, retention).
- `changes` for `status_changed`: `{"status": {"from": <old>, "to": <new>},
  "error_code": <code|null>}` — codes only, never URLs/secrets.
- `artifact_dropped` in `frontend_artifact_repo.py` calls
  `core_ai.repository.frontend_audit_repo.record_audit` (single writer; audit collection name stays
  `F6_AUDIT_COLLECTION`).

### 2.3 Wiring audit + limits — `views/frontend_test_views.py`,
`celery_tasks/frontend_tasks.py`

- `CreateRunView.post`: after `repo.create` → `record_audit("created",
  f"user:{user_id}", run_id)`; on dispatch failure → counter `DECR`
  compensation + audit `status_changed`? (run stays `queued`; audit a
  `dispatch_failed` note is out of schema — skip, log only).
- `run_smoke`: audit `status_changed` for `queued→running` and for the
  terminal write (inside the same `try` as `repo.update`; audit after
  successful update, before return — audit failure must not trigger
  retry).
- Sweeper/purge: audit with `actor="system"`.

### 2.4 Sweeper — `frontend_tasks.py`

```python
@shared_task(name="f6.sweep_stuck_runs", queue="test_frontend",
             ignore_result=True)
def sweep_stuck_runs():
    cutoff = utcnow - F6_STUCK_RUN_MINUTES
    for run in repo.find_stuck_running(cutoff):   # new repo method
        repo.update(run_id, {status: environment_error,
            error: {code: "timeout", ...}, finished_at})
        record_audit("status_changed", "system", run_id, changes)
```

- New repo methods (F6-owned `frontend_run_repo.py`):
  `count_active(user_id)`, `find_stuck_running(cutoff)`,
  `delete_older_than(cutoff)` (retention), `find_artifact_run_ids`? —
  retention lives in `retention.py` operating on collections directly.
- `worker_ready`: add `f6.sweep_stuck_runs` every
  `F6_SWEEP_INTERVAL_SECONDS` (300) and `f6.purge_retention` every
  `F6_RETENTION_INTERVAL_SECONDS` (86400) next to `f6.reap_expired`.
- Indexes (additive in `MongoFrontendRunRepo._col`):
  `(user_id, 1, status, 1)`, `(status, 1, started_at, 1)`,
  `(created_at, 1)` — created_at may already exist implicitly; create
  explicitly for retention.

### 2.5 Retention — `services/frontend_testing/retention.py` (new)

Pure-ish functions with injectable collections (unit-testable without
Mongo):

```python
def purge_expired_artifacts(files_col, runs_col, audit_col, now) -> dict
def purge_old_runs(runs_col, fs_bucket_files_col, audit_col, now) -> dict
```

- `purge_expired_artifacts`: find `frontend_artifacts.files` docs with
  `metadata.created_at < now - 30d` → `GridFS.delete(file_id)` each
  (removes chunks + files doc) → collect distinct `metadata.run_id` →
  `update_many({run_id in ids, artifacts_expired: {$ne: true}},
  {$set: {artifacts_expired: true}})` → audit `updated`/`system` per run
  (batched single audit doc per run with count in `changes`).
- `purge_old_runs`: `frontend_runs` docs `created_at < now - 90d` → for
  each, delete remaining GridFS files `metadata.run_id == run_id`
  (defensive), delete run doc, audit `deleted`/`system`.
- Cutoff parsing: `metadata.created_at` stored as datetime (Spec 05
  writes `datetime`); run `created_at` is datetime — compare directly.
- `f6.purge_retention` task wires real collections from `get_mongo_db()`
  + `GridFS(db, collection=F6_ARTIFACTS_COLLECTION)`; returns counts.

### 2.6 Settings — `Ai_project/settings.py` (additive F6 block only)

```
F6_ACTIVE_RUN_LIMIT = env 1
F6_DAILY_RUN_LIMIT = env 20
F6_RATE_LIMIT_HOST_RUNS_PER_HOUR = env 5
F6_STUCK_RUN_MINUTES = env 10
F6_SWEEP_INTERVAL_SECONDS = env 300
F6_ARTIFACT_RETENTION_DAYS = env 30
F6_RUN_RETENTION_DAYS = env 90
F6_RETENTION_INTERVAL_SECONDS = env 86400
```

`F6_RATE_LIMIT_RUNS_PER_HOUR` stays defined but unused (removing an
F6-owned line is permitted; decide at Gate C — default: leave, mark
deprecated in comment inside F6 block only if the block allows edits;
otherwise leave untouched).

### 2.7 API surface

No new routes. `urls.py` untouched. 429 responses gain a `Retry-After`
header — implemented in the view's exception path
(`rate_limited` ApiError → header from `details.retry_after_seconds`).

### 2.8 Postman + runbook deliverables

- `postman/F6-Smoke.postman_collection.json` (v2.1): POST run, GET list,
  GET run, GET artifact (png/zip/json), 401/404/410/429 cases with test
  scripts asserting status + `error.code`.
- `postman/F6-Smoke.postman_environment.json`: `base_url`, `token`,
  `project_id`, `run_id`, `artifact_id` vars.
- `runbook.md` in spec folder: how to run suite, read audit, manual
  purge/sweep invocation, outage-test procedure, Docker Desktop memory
  notes (`-c 1` worker concurrency, mem limits).

## 3. Data flow

```
POST /frontend-runs
  → validate_target_url (L1)
  → RateLimiter.check_rate_limit(user, project, host)
       Mongo active-count ─┐
       Redis f6:day:*     ─┼─ any fail → 503; over limit → 429+Retry-After
       Redis f6:host:*    ─┘
  → repo.create → record_audit(created)
  → send_task f6.run_smoke (fail → DECR compensation → 503)

f6.run_smoke → repo.update(running) → audit(status_changed)
             → docker run → artifacts → repo.update(terminal) → audit

worker_ready (f6_worker):
  every 300s  f6.reap_expired + f6.sweep_stuck_runs
  every 86400s f6.purge_retention
```

## 4. Fail-closed rules (restated)

- Redis down → 503 before any Mongo write; Mongo down → 503; nothing
  queued, no partial docs.
- Sweeper/purge/audit failures never break runs; logged + retried next
  interval.
- Retention only touches `frontend_artifacts` bucket, `frontend_runs`,
  `frontend_audit` — never `fs`, `test_*`, Redis DB 0.

## 5. Risks

- **R1 — Counter compensation**: DECR on dispatch failure is best-effort;
  a crash between INCR and DECR leaks quota for ≤1h/24h. Accepted,
  documented.
- **R2 — Active-count race**: two concurrent POSTs could both pass the
  Mongo count before either inserts. Mitigation: none required (single
  user, low concurrency); documented. Optional Redis `f6:active:{user}`
  SET NX lock could be added — deferred unless Gate C shows need.
- **R3 — Abuse targets**: memory/fork-bomb pages may not exist on public
  endpoints; fallback = container-limit evidence (mem/pids) + documented
  partial coverage. Redirect-to-private via `httpbin.org/redirect-to`
  is the key SSRF-through-browser check.
- **R4 — 20-run rate limits**: per-host 5/h blocks run #6 on one host;
  Gate C uses a temporary `docker-compose.override.yml` (untracked) to
  raise `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` for the cleanup window —
  no shared-file edit.
- **R5 — Outage tests** briefly affect Feature-1 services sharing
  `ai_redis`/`ai_mongodb`; windows kept <60 s, documented.
- **R6 — `metadata.created_at` type**: Spec 05 stores datetime; verify
  no string-encoded timestamps exist before writing cutoff queries
  (Gate C checks live docs first).
