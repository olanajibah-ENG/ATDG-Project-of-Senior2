# Spec 06 — Gate A Research: Hardening & Smoke Acceptance

Branch: `feature/UI-testing`. Charter: `docs/f6/F6_CHARTER.md`.
Spec Kit: `F6_Frontend_Testing_Final_Spec_Kit.pdf` (Spec 06 section,
"Phase 1: complete Smoke path in Docker") and `F6_Frontend_Developer_Handoff.pdf`.

Charter folder mapping (Section 3): `specs/011-f6-06-hardening`.
Per-spec files mirror `specs/005-edge-tests` plus `research.md`,
`verification.md`, and `postman/`.

---

## 1. Spec 06 scope per the Spec Kit

> In: the complete Smoke system. Out: saved Postman collection, test report,
> runbook. State: every transition exercised.

**In scope**
- SSRF regression through the real API and network.
- Abuse fixtures: memory bomb, fork bomb, redirect loop, huge download,
  slow page.
- 20-run cleanup test; per-target-host limit in Redis DB 1; audit log review;
  structured logs with run_id.
- `test_f6_boundaries.py`; documented Docker Desktop memory and `-c 1`.

**Out of scope**: Scenario and AI work (Specs 07–09).

**Security and isolation**
- Re-run every attack and cleanup check from Specs 01 to 05.
- Confirm Mongo and Redis are unreachable from the runner.
- Redis or Mongo outage gives 503 and queues nothing.

**Verify (Postman / CLI / tests)**
- Postman collection passes end to end in one run.
- Zero leftover containers, volumes, or temp files after 20 runs.
- Recorded demo against a deployed public URL.

Adjacent Spec Kit lines that Spec 06 must absorb because earlier specs
deferred them:
- "Beat tasks: container reaper (older than 5 min), stuck-run sweeper
  (running over 10 min), retention purge. All routed to test_frontend."
- Status table: "Run stuck running over 10 min (sweeper) →
  environment_error (timeout)".
- Spec 05 block (deferred by OQ-5 resolution): "retention.py + beat task:
  purge files, then set artifacts_expired at 30 days; delete run documents
  at 90 days."
- Rate-limit contract: "1 active run per user, 20 per day, plus a
  per-target-host limit"; 429 carries `Retry-After`.
- Audit: "202 + frontend_runs document + frontend_audit row"; audit doc
  schema in `specs/006-f6-01-api-foundation/data-model.md` (`action`:
  created/updated/deleted/status_changed; `actor`: `user:{id}`/`system`/
  `worker`).
- Mongo indexes the handoff expects: `(user_id, status)` for active-run
  count, `(status, started_at)` for stuck-run sweeper, `(created_at)` for
  retention.

---

## 2. What is already satisfied (Specs 01–05 evidence)

| Area | Status | Evidence |
|---|---|---|
| API foundation: POST/list/get runs, uuid project_id, owner-only 404, 401/404/429/503 shapes | Done | `specs/006…/verification.md`; `frontend_test_views.py`, `frontend_test_serializer.py` |
| SSRF L1 (`validate_target_url`) + fail-closed 503 on Redis/Mongo down | Done (unit + partial live) | `url_validator.py`, `rate_limiter.py`; Spec 01 verification |
| Runner: guard.py L2 route filter, downloads off, 8 smoke checks, desktop+mobile viewports, proxy fail-closed (exit 2), result.json schema 1 | Done | `Ai_project/frontend_runner/`; Specs 02/03 verification |
| Egress isolation: `f6_egress_proxy` CONNECT ACL (16 blocked ranges, ports 80/443), `f6_runner`/`f6_control` internal flags, runner only on `f6_runner`, worker on `upm_network`+`f6_control` | Done, live-verified | `specs/008…/verification.md` |
| Executor lifecycle: volume+container per run, hardened limits (mem 1g, pids 256, nano_cpus 1, shm 512m, read_only, cap_drop ALL), timeout→124, OOM→137, `finally` cleanup, status mapping | Done | `docker_runner.py`, `specs/009…/verification.md` |
| Container reaper: `f6.reap_expired` every 300s via `worker_ready` on `test_frontend` consumers; removes containers past `f6.runner.expires` label | Done, live-verified | `frontend_tasks.py`, Spec 04 US4 evidence |
| Dispatch isolation: `ai_web` DB 0 → `f6.run_smoke` on `test_frontend`@Redis DB 1; DB 0 `LLEN test_frontend` = 0 | Done, live-verified | Spec 04 SC-008 |
| Artifacts: GridFS `frontend_artifacts` bucket (never `fs`), path/type map, magic bytes, caps (40×5MiB png, 20MiB zip, 50MiB/run, priority result→screenshots→traces), sanitization, idempotent `(run_id,path)` put, `artifacts[]` + `screenshot_artifact_id` on run doc, download API with OQ-9 headers, 404/410/503 | Done, live-verified | `core_ai/repository/frontend_artifact_repo.py`, `specs/010…/verification.md` |
| `artifacts_expired` flag + 410 path | Done (flag + check; purge deferred) | `errors.py`, `GetArtifactView`, Spec 05 OQ-5 |
| Unified layout: F6 models/repos in `core_ai/models/frontend_testing.py`, `core_ai/repository/frontend_{run,artifact}_repo.py` with service-package re-export shims | Done | architectural cleanup, 225 tests green |
| Duplicate `frontend_runner/` consolidated; `Ai_project/frontend_runner/` canonical; `fixture/server.py` preserved | Done | cleanup session |

## 3. Gaps / caveats carried forward

### 3.1 Retention (explicitly deferred to Spec 06 by Spec 05 OQ-5/OQ-7)
- No `retention.py`, no purge task, no `f6_beat` service.
- `artifacts_expired` is always written `false`; the 30-day purge
  (delete GridFS files/chunks → set `artifacts_expired=true`) and 90-day
  run-document deletion are unimplemented.
- Spec Kit assigns retention to Spec 05, but the approved OQ resolution
  moved it here — Spec 06 research treats it as in-scope unless the owner
  says otherwise (OQ-1).

### 3.2 Stuck-run sweeper (Spec Kit status table + beat list)
- Only the **container** reaper exists. Nothing closes a `frontend_runs`
  doc stuck in `running`/`queued` when `f6_worker` is killed mid-run
  (Spec 04 spec.md line ~205 acknowledged this edge).
- Spec Kit expects sweeper → `environment_error`/`timeout` for runs
  `running` > 10 min. Index `(status, started_at)` expected by handoff is
  not yet created (repo creates `run_id` + `(project_id,user_id)` only).

### 3.3 Rate limits vs. contract
- Implemented: `RateLimiter` = **10 runs/hour per (user_id, project_id)**,
  Redis DB 1, `f6:rate_limit:` prefix, fail-closed 503, `Retry-After`.
- Contract (Handoff §Rate limits, Spec Kit 429 example): **1 active run per
  user, 20 per day, plus a per-target-host limit**. None of the three
  contract limits exist; the 10/hour limit deviates from "1 active, 20/day".
- Per-target-host limit: scope confirmed for Spec 06, but **no numeric
  value is stated anywhere** in charter/kit/handoff (OQ-4).

### 3.4 Audit trail
- `frontend_audit` collection exists; only `artifact_dropped` events are
  written (Spec 05, best-effort `insert_one`).
- Spec Kit expects an audit row on run creation ("202 + … + audit row")
  and Spec 06 requires "audit log review". Run lifecycle events
  (`created`, `status_changed`) per the Spec 01 audit schema are not
  written. `frontend_audit` count was 0 at Spec 01 verification.

### 3.5 Abuse fixtures — not yet exercised live
- Container limits exist (mem 1g, pids 256, nano_cpus 1e9, shm 512m,
  timeout 180s→124, OOM→137) but Spec 04 verification explicitly noted
  **no live timeout/OOM run** — those paths are unit-tested only.
- Spec Kit abuse set: memory bomb, fork bomb, redirect loop, huge
  download, slow page. `fixture/server.py` (restored to
  `Ai_project/frontend_runner/fixture/`) serves planted-fault pages
  (`/blank`, `/jserror`, `/overflow`, `/brokenlink`, `/redirect-metadata`,
  `/text`, `/many`, `/one`, `/p0../p49`) but has **no abuse endpoints**
  (no memory-bomb/fork-bomb/slow/hugedownload routes) and is **not baked
  into the runner image** (Dockerfile has no `COPY fixture`; `accept.sh`
  entrypoint was Spec-02-era and is gone).
- Fixture targets are `127.0.0.1`-style local pages — unreachable under
  the egress ACL by design; abuse fixtures likely need either a public
  test target or a runner-side fixture mechanism. Open question (OQ-6).

### 3.6 Other carried-forward verification gaps
- No live private-IP **browser** run (block proven at proxy CONNECT level
  + unit tests only).
- No live `crawl_depth=1` run; `max_pages`/`timeouts`/`user_agent` only
  unit-tested.
- Intermittent local Docker DNS/proxy flakes observed in Specs 04/05
  (`proxy_unavailable`, `Temporary failure in name resolution`) —
  environment caveat to document, not a code bug.
- Mongo/Redis-unreachable-from-runner and outage→503-queues-nothing are
  Spec 06 explicit checks; runner-side unreachability is architecturally
  implied (runner only on `f6_runner`, mongo/redis on `upm_network`) but
  not yet demonstrated live.

### 3.7 Deliverables not yet produced
- `postman/` collection (Charter §3 requires the folder per spec).
- Test report + runbook + "recorded demo against a deployed public URL".

---

## 4. Files Spec 06 would touch in later gates (prediction, all additive/F6-owned)

| File | Expected change |
|---|---|
| `core_ai/services/frontend_testing/retention.py` (new) | 30-day artifact purge (GridFS delete → `artifacts_expired=true`), 90-day run-doc delete; Mongo + InMemory twins per repo pattern |
| `core_ai/celery_tasks/frontend_tasks.py` | new tasks e.g. `f6.sweep_stuck_runs`, `f6.purge_retention`; `worker_ready` schedule additions (or beat config) |
| `core_ai/services/frontend_testing/rate_limiter.py` | active-run (1/user), daily (20), per-target-host counters in Redis DB 1 `f6:` prefix |
| `core_ai/views/frontend_test_views.py` | wire new limit checks + audit writes on create/terminal transitions |
| `core_ai/repository/frontend_run_repo.py` / `frontend_artifact_repo.py` | retention query helpers, audit insert helper, missing indexes (`(user_id,status)`, `(status,started_at)`, `(created_at)`) — F6-owned unified files |
| `core_ai/services/frontend_testing/audit.py` (new, optional) | audit event writer if not folded into repo/tasks |
| `docker-compose.yml` | possibly `f6_beat` service (Spec Kit topology) — additive `# F6 Spec 06` block only if chosen over `worker_ready` |
| `Ai_project/settings.py` | additive `F6_*` settings (retention days, per-host limit, sweeper threshold) inside marked block |
| `Ai_project/frontend_runner/fixture/server.py` (+ Dockerfile?) | abuse endpoints if fixture approach chosen — **note: `frontend_runner/**` is F6-owned but Specs 02–05 treated runner changes as sensitive; Charter forbids changing guard/smoke behavior, fixture additions are additive** |
| `core_ai/tests/frontend_testing/` | `test_retention.py`, rate-limit/audit/sweeper tests, boundary additions |
| `specs/011-f6-06-hardening/postman/` | saved Postman collection |
| `specs/011-f6-06-hardening/{spec,plan,tasks,data-model,contracts,checklists,verification}.md` | Gate B/C artifacts |

**Will NOT touch**: `services/test_generation/**`, `models/testgen.py`,
`models/__init__.py`, `UPM_Project/`, Redis DB 0, default `fs` bucket,
`frontend_runner/guard.py`, `frontend_runner/modes/smoke.py` behavior,
`f6_egress_proxy`, network topology. Shared files (`urls.py`,
`settings.py`, `docker-compose.yml`, `celery_tasks/__init__.py`,
`test_boundaries.py`) only via marked additive F6 blocks.

---

## 5. Open questions for Gate B

- **OQ-1 — Retention ownership**: confirm Spec 06 implements the deferred
  purge (30-day `artifacts_expired` + GridFS chunk/file deletion; 90-day
  run-document deletion) even though the Spec Kit text placed it in
  Spec 05. (Spec 05 Gate B already resolved "defer to Spec 06" — seeking
  final confirmation it lands here.)
- **OQ-2 — Sweeper semantics**: new `f6.sweep_stuck_runs` task closing
  `running` runs older than 10 min as `environment_error`/`timeout`?
  Threshold/interval values (Spec Kit says >10 min; interval unspecified —
  propose 60–300 s)?
- **OQ-3 — Scheduler mechanism**: keep `worker_ready`-based scheduling on
  `f6_worker` (current, working) or add the Spec Kit's `f6_beat`
  (celery beat, PersistentScheduler) compose service? Adding a service is
  additive but increases moving parts; `worker_ready` already proved out.
- **OQ-4 — Rate-limit numbers**: contract says "1 active, 20 per day,
  per-target-host". What replaces the current 10/hour? Per-host limit
  numeric value is unstated — propose e.g. 5/hour/host or ask owner.
  Does the 10/hour limit get removed or kept alongside?
- **OQ-5 — Audit scope**: which events must be written for "audit log
  review" — `created` at POST, `status_changed` at each transition,
  `artifact_dropped` (exists)? Actor strings per Spec 01 schema?
- **OQ-6 — Abuse fixture strategy**: abuse pages need public reachability
  (egress ACL blocks private IPs by design). Options: (a) extend public
  fixture site, (b) host abuse endpoints on a public test domain, (c) use
  existing public targets that naturally exhibit behavior (slow page via
  httpbin-like service?). Memory/fork bomb realistically needs a controlled
  hostile page — is there an approved public fixture URL, or should the
  fixture server be exposed via a sanctioned path?
- **OQ-7 — Postman deliverable**: format/location — `specs/011…/postman/`
  collection JSON (v2.1)? Run via Newman in CI/verification or manual?
- **OQ-8 — 20-run test window**: ~20 sequential smoke runs ≈ 20–40 min live
  evidence; acceptable as a single Gate C session, or split/batched?
- **OQ-9 — Outage test method**: "Redis or Mongo outage → 503 and queues
  nothing" — briefly stop `ai_redis`/`ai_mongodb` during verification
  (affects Feature 1 services on the same stack) or simulate via firewall/
  bad env? Needs owner OK for the disruptive option.
- **OQ-10 — Recorded demo**: "recorded demo against a deployed public URL"
  — is screen recording required as an artifact, or is verification.md +
  Postman run output sufficient evidence?
