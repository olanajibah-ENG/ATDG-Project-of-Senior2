# Spec 06 — Hardening & Smoke Acceptance

**Feature**: F6 Frontend UI Testing (Playwright) — Phase 1 completion spec.
**Branch**: `feature/UI-testing`. **Charter**: `docs/f6/F6_CHARTER.md`.
**Status**: Gate B draft — implementation not authorized until Gate C approval.

---

## 1. Purpose

Close out the Smoke path (Specs 01–05) with the hardening controls the Spec
Kit assigns to this slice and produce the acceptance evidence package:
Postman collection, test report, runbook, and recorded-verification notes.

Scope per Spec Kit: SSRF regression through the real API and network;
abuse fixtures (memory pressure, fork/process pressure, redirect loop,
large download, slow page); 20-run cleanup test; per-target-host limit in
Redis DB 1; audit log review; structured logs with `run_id`; boundary
tests; documented Docker Desktop memory and `-c 1`.

Out of scope: Scenario mode, Observe mode, AI values, Vision (Specs
07–10). No new API endpoints. No frontend code.

## 2. Binding resolved decisions (Gate A OQ resolutions)

- **OQ-1**: Spec 06 implements retention — 30-day artifact purge (delete
  GridFS files+chunks, then set `artifacts_expired=true` on affected run
  docs) and 90-day run-document cleanup.
- **OQ-2**: New `f6.sweep_stuck_runs` task marks runs stuck in `running`
  longer than 10 minutes as `environment_error`/`timeout`; required Mongo
  indexes added.
- **OQ-3**: Keep `worker_ready`-based periodic scheduling on `f6_worker`.
  No `f6_beat` service; no `docker-compose.yml` service additions.
- **OQ-4**: Redis DB 1 (`f6:` prefix) rate limits become: **1 active run
  per user** (Mongo `(user_id,status)` count — fail closed on Mongo),
  **20 runs per day per user** (Redis daily counter), **per-target-host
  limit** default **5 runs/hour per host** (configurable
  `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR`). All 429s carry `Retry-After`;
  Redis/Mongo down → 503 `service_unavailable`, nothing queued. The
  previous 10-runs/hour-per-(user,project) limit is superseded.
- **OQ-5**: `frontend_audit` records `created` (run creation),
  `status_changed` (every run status transition incl. sweeper/retention
  writes), and `artifact_dropped` (already exists — routed through the
  shared audit helper). Audit write failures are logged, never blocking.
- **OQ-6**: Abuse/edge coverage (memory, fork/process pressure, redirect
  loop, large response, slow page) and SSRF/proxy/isolation re-checks are
  verified live **without** weakening `guard.py`, `f6_egress_proxy`, or
  network boundaries; unreachable-in-principle cases are documented as
  such with the strongest available evidence.
- **OQ-7**: Postman collection saved under
  `specs/011-f6-06-hardening/postman/` (Collection v2.1 JSON + environment
  file).
- **OQ-8**: 20-run cleanup test and Redis DB 0/DB 1 isolation checks are
  part of Gate C live verification.
- **OQ-9**: Outage→503 verification uses short, controlled
  `docker stop`/`start` windows on `ai_redis`/`ai_mongodb` with immediate
  restart and Feature-1 impact documented.
- **OQ-10**: `verification.md` carries the full runbook-style evidence;
  a literal screen recording is not required — raw request/response,
  mongo/redis/docker output, and pytest logs are the record.

## 3. User stories

### US1 — Contract rate limits and audit trail (P1)

As the platform owner, every run creation is bounded by the documented
limits (1 active/user, 20/day/user, per-host/hour) with `Retry-After`,
and every lifecycle transition lands in `frontend_audit`, so abuse is
contained and reviewable.

- **AC1.1**: POST run while the same user already has a `queued`/`running`
  run → 429 `rate_limited`, `Retry-After` header present, no run doc, no
  Celery task.
- **AC1.2**: 21st run by same user within the day window → 429
  `rate_limited`; 20th succeeds.
- **AC1.3**: Runs against the same target host beyond the per-host hourly
  cap → 429 `rate_limited` (distinct `details` identifying the host
  limit); different hosts unaffected.
- **AC1.4**: Redis DB 1 unreachable → 503 `service_unavailable`, no run
  doc created (fail closed).
- **AC1.5**: Mongo unreachable during active-count check → 503
  `service_unavailable`, nothing queued.
- **AC1.6**: Successful POST writes one `frontend_audit` doc
  (`action=created`, `actor=user:{id}`, `run_id`, `timestamp`); worker
  terminal transition writes `status_changed` (`actor=worker`,
  `changes.status.from/to`); sweeper writes `status_changed`
  (`actor=system`); `artifact_dropped` events continue via the same
  helper (`actor=worker`). Audit failures never change API/task outcome.

### US2 — Stuck-run sweeper (P1)

As the platform owner, a run whose worker died mid-execution cannot stay
`running` forever; the sweeper closes it as `environment_error`/`timeout`.

- **AC2.1**: Run in `running` with `started_at` older than 10 minutes →
  sweeper sets `status=environment_error`,
  `error.code=timeout`, `finished_at`, and audits `status_changed`.
- **AC2.2**: Runs `queued`/`running` younger than threshold, and terminal
  runs, are untouched.
- **AC2.3**: Sweeper never raises per-run; Mongo down → task logs and
  returns cleanly (next interval retries); it is scheduled on
  `test_frontend` via the existing `worker_ready` mechanism.
- **AC2.4**: Killing `f6_worker` mid-run (Gate C) results in the run
  being closed by the sweeper within threshold+interval.

### US3 — Retention purge (P1)

As the platform owner, artifact binaries and run documents expire on the
documented schedule without manual cleanup.

- **AC3.1**: GridFS files whose `metadata.created_at` is older than
  `F6_ARTIFACT_RETENTION_DAYS` (30) are deleted (files + chunks docs);
  affected run docs get `artifacts_expired=true`; subsequent artifact
  downloads return 410.
- **AC3.2**: `frontend_runs` docs older than `F6_RUN_RETENTION_DAYS` (90)
  are deleted together with any remaining GridFS files for that `run_id`
  (defensive cascade).
- **AC3.3**: Purge is idempotent (re-run deletes nothing twice), audited
  (`actor=system`), scheduled periodically via `worker_ready`, and never
  touches the default `fs` bucket or Feature-1 collections.
- **AC3.4**: Gate C verifies the 30-day path by backdating
  `metadata.created_at`/`created_at` in Mongo (no clock manipulation).

### US4 — Smoke acceptance evidence (P1)

As the reviewer, Specs 01–05 attack/cleanup checks are re-run live, abuse
and isolation cases are exercised, 20 runs leave zero residue, and the
Postman collection + runbook + verification.md constitute the acceptance
package.

- **AC4.1**: SSRF regression suite via real API: private/loopback/
  link-local/metadata IPs and non-80/443 ports → 400 `target_not_allowed`
  before queueing; proxy CONNECT probes re-confirmed.
- **AC4.2**: Abuse suite: slow page, redirect loop, redirect-to-private,
  large response, and memory/process pressure cases exercised against
  reachable targets; outcomes mapped to expected statuses/errors; cases
  impossible under the egress ACL are documented with evidence of the
  blocking layer.
- **AC4.3**: Runner isolation: Mongo/Redis unreachable from a container
  on `f6_runner`; Redis DB 0 `LLEN test_frontend` = 0 and DB 1 drains.
- **AC4.4**: Outage checks: `ai_redis` stop → POST returns 503 and no run
  doc/queued task; `ai_mongodb` stop → 503; services restarted
  immediately; Feature-1 impact window documented.
- **AC4.5**: 20-run cleanup test: 20 sequential smoke runs complete;
  afterwards zero `f6-run-*` containers, zero `f6-out-fr_*` volumes, no
  temp files, DB 0 untouched.
- **AC4.6**: `postman/` collection + environment committed; verification
  evidence shows the collection's requests exercised end-to-end.
- **AC4.7**: `verification.md` + runbook document every check with raw
  output; pytest suite green; `docker compose config --quiet` clean;
  boundary tests pass.

## 4. Edge cases

- Rate-limit counter increments must be compensated if dispatch fails
  after the check (best-effort `DECR`), so failed dispatches do not burn
  quota permanently; documented as best-effort.
- Daily counter uses a fixed 24 h TTL window from first hit (not calendar
  day) — simple, documented.
- Sweeper vs. in-flight retry: a run `running` >10 min whose Celery retry
  is still legitimately executing (timeout is 180 s + retry delays ≤ ~2
  min) cannot legitimately exceed ~5–6 min; 10 min threshold is safe.
  Sweeper sets terminal status; a late `run_smoke` retry sees terminal
  status and exits (existing guard).
- Retention purge vs. concurrent download: GridFS delete is atomic per
  file; a download racing purge may 404/410 — acceptable, documented.
- `artifacts_expired` is set only on runs that actually had artifact
  files purged; runs with zero artifacts are untouched.
- Per-host key uses the normalized hostname (no port/userinfo) so
  `https://example.com:443/` and `https://example.com/` share a bucket.
- Audit `changes` payloads contain status/error codes only — never
  secrets, URLs with credentials, or artifact bytes.

## 5. Functional requirements

- **FR-001**: `RateLimiter.check_rate_limit(user_id, project_id,
  target_host)` MUST enforce, in order: active-run count (Mongo
  `count_documents({user_id, status in [queued,running]}) >= 1` → 429),
  daily counter (`f6:day:{user_id}`, 24 h TTL, >20 → 429), per-host
  counter (`f6:host:{host}`, 1 h TTL, >`F6_RATE_LIMIT_HOST_RUNS_PER_HOUR`
  → 429). All 429s via `rate_limited()` with `retry_after_seconds`.
- **FR-002**: `CreateRunView.post` MUST pass the normalized target host
  to the limiter, compensate counters on dispatch failure, and emit
  `Retry-After` header on 429 responses.
- **FR-003**: Redis `RedisError` or Mongo failure during any check →
  503 `service_unavailable`; no run document may be created.
- **FR-004**: New `core_ai/repository/frontend_audit_repo.py` MUST
  provide `record_audit(action, actor, run_id, changes=None)` writing
  `{audit_id: ObjectId, run_id, action, actor, changes, timestamp}` to
  `settings.F6_AUDIT_COLLECTION`; failures logged at warning, never
  raised.
- **FR-005**: `created` audit on successful run creation
  (`actor=user:{user_id}`); `status_changed` audit on every status write
  in `run_smoke` (running + terminal), sweeper closes, and retention
  updates (`actor=worker`/`system`); `artifact_dropped` routed through
  `record_audit` (`actor=worker`).
- **FR-006**: `f6.sweep_stuck_runs` MUST be
  `@shared_task(name="f6.sweep_stuck_runs", queue="test_frontend",
  ignore_result=True)`; select `status=running` AND `started_at <
  now - F6_STUCK_RUN_MINUTES` (default 10); set
  `environment_error`/`timeout` + `finished_at`; audit; never raise per
  run.
- **FR-007**: Mongo indexes added (additive, F6-owned repo):
  `(user_id, status)`, `(status, started_at)`, `(created_at)` on
  `frontend_runs`.
- **FR-008**: New `core_ai/services/frontend_testing/retention.py` MUST
  implement `purge_artifacts_expired(db, now)` (GridFS delete for
  `metadata.created_at < now-30d`, set `artifacts_expired=true` on their
  run docs) and `purge_old_runs(db, now)` (delete run docs
  `created_at < now-90d` + defensive GridFS cascade by `metadata.run_id`).
  Idempotent; injectable collections for tests; never touches `fs`.
- **FR-009**: `f6.purge_retention`
  (`@shared_task(name="f6.purge_retention", queue="test_frontend",
  ignore_result=True)`) runs both purges and audits `updated`/`deleted`
  (`actor=system`); scheduled via `worker_ready` every
  `F6_RETENTION_INTERVAL_SECONDS` (default 86400).
- **FR-010**: `worker_ready` schedules `f6.sweep_stuck_runs` every
  `F6_SWEEP_INTERVAL_SECONDS` (default 300) alongside the existing
  `f6.reap_expired`.
- **FR-011**: New `F6_*` settings (additive block): `F6_ACTIVE_RUN_LIMIT`
  (1), `F6_DAILY_RUN_LIMIT` (20), `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` (5),
  `F6_STUCK_RUN_MINUTES` (10), `F6_SWEEP_INTERVAL_SECONDS` (300),
  `F6_ARTIFACT_RETENTION_DAYS` (30), `F6_RUN_RETENTION_DAYS` (90),
  `F6_RETENTION_INTERVAL_SECONDS` (86400). `F6_RATE_LIMIT_RUNS_PER_HOUR`
  becomes unused (removed only if inside the F6-owned settings block with
  justification).
- **FR-012**: No changes to `guard.py`, `modes/smoke.py`,
  `f6_egress_proxy`, networks, Feature-1 files, Redis DB 0, or `fs`.
- **FR-013**: `postman/F6-Smoke.postman_collection.json` +
  `F6-Smoke.postman_environment.json` committed covering auth'd flows
  (create run, list, get run, artifact download, error cases).
- **FR-014**: `verification.md` + runbook evidence per US4; unit tests
  for limiter/audit/sweeper/retention; boundary tests updated additively.

## 6. Success criteria

- **SC-001**: All US1–US4 acceptance criteria demonstrated live or by
  automated test.
- **SC-002**: pytest `core_ai/tests/frontend_testing/` 100% pass;
  boundary tests enforce the new module layout.
- **SC-003**: 20 live runs → zero leftover containers/volumes/temp files;
  Redis DB 0 untouched.
- **SC-004**: Postman collection + environment committed and exercised.
- **SC-005**: `docker compose config --quiet` exit 0; no new compose
  services required.
- **SC-006**: `git diff` on shared files strictly additive; zero edits to
  Feature-1-owned paths.

## 7. Dependencies / prior-spec carry-over

- Relies on Spec 04 lifecycle (`running`/`started_at`/`finished_at`,
  terminal statuses, `worker_ready` pattern) and Spec 05 artifact store
  (`artifacts_expired` flag, GridFS metadata schema).
- Supersedes Spec 01's 10/hour rate limit (contract correction, not a
  regression — documented in plan).
- Rate-limit daily/per-host counters are Redis-only (no Mongo writes per
  request beyond the active-count read).
