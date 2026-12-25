# Spec 06 — Tasks: Hardening & Smoke Acceptance

**Status** — Gate C verified (2026-12-06). See verification.md.

Conventions: `[X]` done, `[ ]` pending. Phases mirror spec user stories.
All work F6-owned or additive-marked; Feature-1 files untouched.

## Phase 1 — Rate limiting contract (US1, FR-001..003)

- [X] **T001** `core_ai/repository/frontend_run_repo.py`: add
  `count_active(user_id)` to `FrontendRunRepo` ABC,
  `MongoFrontendRunRepo` (`count_documents({user_id, status: {$in:
  [queued, running]}})`), `InMemoryFrontendRunRepo`; add indexes
  `(user_id,status)`, `(status,started_at)`, `(created_at)` in
  `_col()` (FR-007 partial).
- [X] **T002** `services/frontend_testing/rate_limiter.py`: new
  `check_rate_limit(user_id, project_id, target_host)` — Mongo active
  count → Redis `f6:day:{user_id}` (86400s TTL, >20) → Redis
  `f6:host:{host}` (3600s TTL, >`F6_RATE_LIMIT_HOST_RUNS_PER_HOUR`);
  `rate_limited` with `retry_after_seconds`; `RedisError`/Mongo failure
  → `service_unavailable`; add `decrement_counters(user_id, host)`
  compensation helper.
- [X] **T003** `views/frontend_test_views.py`: pass normalized host
  (`urlsplit(target_url).hostname`) to limiter; on dispatch failure call
  `decrement_counters`; emit `Retry-After` header on 429 (from
  `details.retry_after_seconds`).
- [X] **T004** `settings.py` additive F6 block: `F6_ACTIVE_RUN_LIMIT`,
  `F6_DAILY_RUN_LIMIT`, `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` (+ later-phase
  settings added in their phases).
- [X] **T005** Tests `test_rate_limit.py` (new): active/daily/host
  boundaries, TTL behavior, fail-closed 503 on Redis/Mongo down,
  compensation DECR, host normalization (port/userinfo/case).

## Phase 2 — Audit trail (US1, FR-004..005)

- [X] **T006** `core_ai/repository/frontend_audit_repo.py` (new,
  canonical) + `services/frontend_testing/audit.py` re-export shim:
  `record_audit(action, actor, run_id, changes=None)` →
  `frontend_audit` insert_one `{audit_id:ObjectId, run_id, action,
  actor, changes, timestamp}`; all exceptions → warning log, never raise.
  Add `core_ai.repository.frontend_audit_repo` to the F6 unified-module
  whitelist (boundary test, T020).
- [X] **T007** `views/frontend_test_views.py`: `record_audit("created",
  f"user:{user_id}", run_id)` after successful `repo.create`.
- [X] **T008** `celery_tasks/frontend_tasks.py`: audit
  `status_changed` (`actor="worker"`) on `queued→running` and on
  terminal update (after successful `repo.update`, outside retry path).
- [X] **T009** `core_ai/repository/frontend_artifact_repo.py`:
  `audit_drop` delegates to `record_audit` (`actor="worker"`,
  `action="artifact_dropped"`); keep InMemory twin behavior.
- [X] **T010** Tests `test_audit.py` (new) + updates: created/status_
  changed/artifact_dropped docs shape, actor strings, non-blocking on
  audit failure, no secrets/URLs in `changes`.

## Phase 3 — Stuck-run sweeper (US2, FR-006..007, FR-010 partial)

- [X] **T011** `core_ai/repository/frontend_run_repo.py`: add
  `find_stuck_running(cutoff) -> List[Dict]` (Mongo + InMemory).
- [X] **T012** `celery_tasks/frontend_tasks.py`: `f6.sweep_stuck_runs`
  task — `status=running AND started_at < now-F6_STUCK_RUN_MINUTES` →
  `environment_error`/`timeout` + `finished_at` + audit `status_changed`
  (`actor="system"`); per-run try/except; `ignore_result=True`.
- [X] **T013** `worker_ready` handler: schedule `f6.sweep_stuck_runs`
  every `F6_SWEEP_INTERVAL_SECONDS` (300) on `test_frontend` consumers.
- [X] **T014** `settings.py` additive: `F6_STUCK_RUN_MINUTES`,
  `F6_SWEEP_INTERVAL_SECONDS`.
- [X] **T015** Tests: sweeper closes only stale `running` runs; fresh/
  queued/terminal untouched; audit written; Mongo-down path returns
  cleanly; `worker_ready` schedule registration.

## Phase 4 — Retention purge (US3, FR-008..010 partial)

- [X] **T016** `services/frontend_testing/retention.py` (new):
  `purge_expired_artifacts(files_col, runs_col, audit_col, now)` and
  `purge_old_runs(runs_col, files_col, audit_col, now)` — injectable
  collections; GridFS delete via bucket handle; `artifacts_expired=true`
  update_many; 90-day run-doc delete + defensive artifact cascade;
  idempotent; audit `updated`/`deleted` (`actor="system"`).
- [X] **T017** `celery_tasks/frontend_tasks.py`: `f6.purge_retention`
  task wiring `get_mongo_db()` + `GridFS(F6_ARTIFACTS_COLLECTION)`;
  `worker_ready` schedule every `F6_RETENTION_INTERVAL_SECONDS` (86400).
- [X] **T018** `settings.py` additive: `F6_ARTIFACT_RETENTION_DAYS`,
  `F6_RUN_RETENTION_DAYS`, `F6_RETENTION_INTERVAL_SECONDS`.
- [X] **T019** Tests `test_retention.py` (new): backdated artifact →
  files+chunks gone, flag set, second run no-op; old run doc deleted +
  cascade; boundary: `fs` bucket/Feature-1 collections untouched
  (assert via fake collection names).

## Phase 5 — Tests, boundaries, Postman artifacts (all US, FR-013)

- [X] **T020** Update `test_boundaries.py` additively: permit
  `audit.py`/`retention.py` in F6 package scans and
  `core_ai.repository.frontend_audit_repo` in the unified whitelist; add new files to
  docker-import/F1-import checks; no new allowed imports beyond
  `core_ai.mongo_utils`, `core_ai.models.frontend_testing`,
  `core_ai.repository.frontend_*`.
- [X] **T021** `postman/F6-Smoke.postman_collection.json` +
  `F6-Smoke.postman_environment.json` (v2.1): create/list/get run,
  artifact downloads (png/zip/json), 401/404/410/429 assertions.
- [X] **T022** Full `pytest core_ai/tests/frontend_testing/` green;
  fix regressions (rate-limit signature change ripples to
  `test_api.py`/`test_executor.py`).

## Phase 6 — Gate C live verification (US4, SC-001..006)

- [X] **T023** Live SSRF regression: POST private/loopback/link-local/
  metadata IPs + non-80/443 ports → 400 `target_not_allowed`; re-run
  proxy CONNECT probes (blocked IP/port).
- [X] **T024** Live rate-limit proof: 2nd concurrent-active POST → 429 +
  `Retry-After`; daily cap via counters inspection; per-host cap → 429;
  Redis DB 0 `LLEN test_frontend` = 0 throughout.
- [X] **T025** Live audit review: `frontend_audit` docs for created/
  status_changed/artifact_dropped with correct actors; audit-failure
  non-blocking spot check.
- [X] **T026** Sweeper live: kill `f6_worker` mid-run (or backdate
  `started_at`) → run closed `environment_error`/`timeout` within
  threshold+interval; audit row present.
- [X] **T027** Retention live: backdate `metadata.created_at`/`created_at`
  → run `f6.purge_retention` (or wait interval) → GridFS files+chunks
  gone, `artifacts_expired=true`, download → 410; backdated run doc
  deleted; `fs.files` count still 0.
- [X] **T028** Abuse suite: slow page, redirect loop, redirect-to-private
  (e.g. httpbin `/redirect-to?url=http://169.254.169.254/`), large
  response, memory/process pressure — record outcomes; document any
  case impossible under ACL with blocking-layer evidence.
- [X] **T029** Isolation: container on `f6_runner` cannot resolve/reach
  Mongo/Redis; `docker compose config --quiet`; service health.
- [X] **T030** Outage checks: `docker stop ai_redis` → POST 503, no run
  doc; `docker stop ai_mongodb` → 503; restart both; document window.
- [X] **T031** 20-run cleanup: temporary `docker-compose.override.yml`
  raising `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` → 20 sequential runs →
  zero `f6-run-*`/`f6-out-fr_*` residue, temp files clean, DB 0 intact.
- [X] **T032** Postman collection exercised end-to-end (Newman or
  equivalent scripted run); `runbook.md` written.
- [X] **T033** `verification.md` with all raw evidence; `tasks.md` →
  Gate C verified; `git diff --stat` + additive-diff proof on shared
  files; Feature-1 isolation confirmation.

## Phase 7 — Consistency check (Gate B close-out)

- [X] **T034** Cross-check spec.md FRs ↔ tasks ↔ plan; confirm every OQ
  resolution is encoded; confirm no Feature-1/shared-file violations;
  present summary and STOP for Gate C approval.
