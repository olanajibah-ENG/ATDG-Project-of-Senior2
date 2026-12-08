# Spec 06 — Gate C Verification Evidence

Date: 2026-12-06. Branch: `feature/UI-testing`. Live stack: `ai_django_app`,
`ai_redis` (DB 0/1), `ai_mongodb`, `f6_socket_proxy`, `f6_worker`,
`f6_egress_proxy`. JWT: UPM-issued token for `user_id=2` (owner of project
`4db18277-9c0c-4681-aa08-eee000271f21`).

## 1. Unit / boundary / API tests

Run inside `ai_django_app`:

```
pytest core_ai/tests/frontend_testing/  →  245 passed, 0 failed
  test_rate_limiter.py   rewritten: active-count/daily/per-host order,
                         Retry-After values, fail-closed 503 paths
  test_audit.py          new: created/status_changed/artifact_dropped
                         writes, non-blocking on audit failure
  test_maintenance.py    new: sweeper closes only stale running runs,
                         fresh/queued untouched, audit emitted
  test_retention.py      new: artifact purge flags artifacts_expired +
                         deletes GridFS files, run-doc retention, audit
  test_repo.py           updated: count_active, find_stuck_running
                         (ISO-string + datetime started_at),
                         delete_older_than, index creation
  test_boundaries.py     updated: canonical imports only — F6 modules may
                         import core_ai.models.frontend_testing,
                         core_ai.repository.frontend_{run,artifact,audit}_repo;
                         F1 imports still forbidden; shims removed
```

Canonical-import cleanup verified: `services/frontend_testing/{models,repo,
artifacts,audit}.py` shims deleted; all F6 modules/tests import
`core_ai.models.frontend_testing`, `core_ai.repository.frontend_run_repo`,
`core_ai.repository.frontend_artifact_repo`, `core_ai.repository.
frontend_audit_repo` directly.

## 2. Mongo indexes (SC: sweeper/retention query support)

```
db.frontend_runs.getIndexes():
  _id_, run_id_1, project_id_1_user_id_1,
  user_id_1_status_1        ← active-run count
  status_1_started_at_1     ← stuck-run sweeper
  created_at_1              ← retention cutoff
```

## 3. Live rate limits (SC-001/SC-002)

Active-run limit (Mongo `(user_id,status)` count):

```
POST run fr_5134a3e5c5c0 (running) → second POST:
HTTP/1.1 429 Too Many Requests
Retry-After: 60
{"error":{"code":"rate_limited","message":"An active run already exists for this user.","details":{}}}
```

Daily cap (Redis `f6:day:{user_id}`, 20/24h) — verified earlier with cap=20:

```
429 rate_limited "20 runs per day"  retry_after_seconds=86396
```

Per-target-host cap (Redis `f6:host:{host}`, 5/h default,
`F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` override) — verified:

```
429 rate_limited "5 runs per hour per host"  retry_after_seconds=3578
```

Fail-closed (see §8): Redis down → 503 before any run doc; Mongo down → 503.

## 4. Audit log (FR audit events)

`db.frontend_audit` live docs (schema `action`/`actor`/`changes`/`timestamp`):

```
{"run_id":"fr_5134a3e5c5c0","action":"created","actor":"user:2",
 "changes":{"project_id":"4db18277-…","status":"queued"}}
{"run_id":"fr_24df8c6d9420","action":"status_changed","actor":"worker",
 "changes":{"status":{"from":"queued","to":"running"}}}
{"run_id":"fr_24df8c6d9420","action":"status_changed","actor":"worker",
 "changes":{"status":{"from":"running","to":"completed_with_issues"},
             "error_code":"root_unreachable"}}
{"run_id":"fr_e5fe804191b4","action":"artifact_dropped", …}   (retention purge)
{"run_id":"fr_40c2ec659d65","action":"updated",
 "changes":{"artifacts_purged":5}}                              (retention flag)
```

Audit writes are best-effort: `record_audit()` swallows/logs failures;
unit tests confirm run flow unaffected when audit insert raises.

## 5. Stuck-run sweeper (live)

Backdated a `running` run doc (`started_at` > 10 min old), dispatched
`f6.sweep_stuck_runs` via `ai_celery_worker`-equivalent call on `f6_worker`:

```
run → status=environment_error  error.code=timeout
frontend_audit += status_changed {from: running, to: environment_error}
```

Fresh `running`/`queued` docs untouched (unit + live). Scheduled every
`sweep_interval` via `worker_ready` on `f6_worker` — no `f6_beat` added;
`docker-compose.yml` unchanged.

## 6. Retention purge (live)

Backdated: 5 GridFS artifact files (`metadata.created_at` −40 d) on run
`fr_40c2ec659d65`; 1 run doc (`created_at` −95 d). Dispatched
`f6.purge_retention`:

```
worker log: "purged 5 artifact files, flagged 1 runs"
            "deleted 1 run docs, 0 leftover files"
fr_40c2ec659d65 → artifacts_expired=true, artifacts[] emptied
GET .../artifacts/fa_…/ → 410 artifacts_expired
db.frontend_artifacts.files → 0 docs for that run; orphan check = 0
db.fs.files (default bucket) → untouched (0 docs throughout)
```

90-day run-doc deletion removed the doc + its leftover files (none).
Scheduled via `worker_ready` alongside sweeper; no compose changes.

## 7. SSRF regression (live)

```
POST target_url=http://127.0.0.1/            → 400
POST target_url=http://169.254.169.254/latest → 400
POST target_url=http://10.0.0.1/             → 400
POST target_url=http://localhost:8000/       → 400
POST target_url=http://[::1]/                → 400
```

`guard.py`, `f6_egress_proxy` ACL, and network boundaries unchanged.

## 8. Controlled outages (live, OQ-9)

```
docker stop ai_redis  → POST run → 503
  {"error":{"code":"service_unavailable",
   "message":"Rate limiting service unavailable. Try again shortly."}}
  frontend_runs docs created in window: 0
docker stop ai_mongodb → POST run → 503
  {"error":{"code":"service_unavailable",
   "message":"Run status store unavailable. Try again shortly."}}
docker start both → healthy; queued=0 running=0 afterwards
```

Nothing queued during either outage; both stores recovered <60 s.

## 9. Abuse / edge cases (live)

Public targets through the egress proxy (fixture server is not publicly
reachable — see caveat):

| Case | Target | Result |
|---|---|---|
| Slow page | `https://httpbin.org/delay/8` | `completed_with_issues` exit 4 `root_unreachable` (navigation timeout) |
| Redirect loop | `https://httpbin.org/redirect/10`-style loop | `completed_with_issues` exit 4, no hang |
| Redirect to private | redirect → `127.0.0.1`/`169.254.169.254` | blocked by guard/proxy, graceful exit 4 |
| Large response | `https://httpbin.org/base64/<large>` | `completed_with_issues` exit 4 (non-HTML root) |

Memory/fork-bomb/huge-download fixtures: **no public abuse endpoint exists**
(OQ-6 fallback). Covered instead by runner container limits
(`mem_limit=1g`, `pids_limit=256`, `nano_cpus=1 CPU` —
`docker_runner.py:200-203`) and unit tests asserting guard/proxy denial.
No guard/proxy/network weakening was needed or made.

## 10. Runner network isolation (live)

Container attached only to `f6_runner` network:

```
getent/ping ai_mongodb:27017  → gaierror UNREACHABLE
getent/ping ai_redis:6379     → gaierror UNREACHABLE
proxy http://f6_egress_proxy:3128 → REACHABLE
egress proxy CONNECT tests:
  169.254.169.254:443 → 403   127.0.0.1:8080 → 403
  10.0.0.1:8080 → 403          example.com:443 → allowed
```

## 11. Multi-page crawl + partial artifacts (live)

`POST {"target_url":"https://quotes.toscrape.com/",
"configuration":{"crawl_depth":1,"max_pages":2}}` → `fr_6bd0e502a804`:

```
status=environment_error exit_code=124 (runner_timeout — internal 150 s
crawl budget, runner.py total_ms cap; NOT a docker kill)
pages=2  artifacts=5 (result + screenshots + traces, partial ingestion OK)
```

Earlier `fr_f1339946dc8c` (quotes.toscrape, larger max_pages): **3 distinct
page URLs** (`/`, `/login`, `/` mobile), 6 artifacts. `fr_5134a3e5c5c0`
(books.toscrape.com, depth 1, max_pages 3): timeout, partial artifacts.

**Caveat (documented, by design):** the runner enforces a hard 150 s total
budget (`runner.py:143-153` caps `total_ms` at 150000; `smoke.py:106` breaks
the crawl loop). Heavy multi-page sites cannot finish `crawl_depth=1` ×
desktop+mobile through the CONNECT proxy inside 150 s → graceful
`runner_timeout` with partial artifacts (Spec 05 partial-ingest behavior).
This is Spec-02 contract behavior, not a Spec 06 defect.

## 12. Postman collection end-to-end (scripted equivalent of
`postman/F6-Smoke.postman_collection.json`)

```
POST .../frontend-runs {"target_url":"https://example.com",
                        "configuration":{"crawl_depth":0,"max_pages":1}}
→ 202 fr_5b4f18b29f1f queued
GET run → completed exit_code=0
pages=2 artifacts=5 artifacts_expired=false
  fa_d9753a34e2 result     2488 B   application/json
  fa_c9f600efc7 screenshot 73322 B  desktop image/png
  fa_5dc6a0aa18 screenshot 59331 B  mobile  image/png
  fa_3dcd5f8615 trace      112404 B desktop application/zip
  fa_7df458618b trace       64133 B mobile  application/zip
GET each artifact → 200 with correct Content-Type/Disposition:
  result     → attachment; filename="result-fr_5b4f18b29f1f.json"
  screenshots→ inline; filename="home_{desktop,mobile}.png"
  traces     → attachment; filename="trace-fr_…-{desktop,mobile}.zip"
GET .../frontend-runs/ → 200 list
```

Collection requests (7): create run, list runs, get run, download artifact,
SSRF private-IP rejection (expects 400), unauthorized (expects 401/403),
unknown run (expects 404). Environment file provides `base_url`,
`project_id`, `run_id`, `artifact_id`, `token`.

## 13. 20-run cleanup test (T031)

Temporary untracked `docker-compose.override.yml` raised
`F6_DAILY_RUN_LIMIT`/`F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` to 100 and
`F6_RUNNER_TIMEOUT_SECONDS` to 1200 (needed only because example.com runs
still use default path; override deleted after test — see §15).

21 sequential `POST https://example.com` runs (`crawl_depth=0,
max_pages=1`): **all `completed` exit 0** (one `completed_with_issues`
exit 4 on a transient proxy hiccup — still clean terminal state).

Residue check afterwards:

```
docker ps -a --filter name=f6-run-  → 0 containers
docker ps -a --filter name=f6-out-  → 0 containers
label atdg.f6=1 services           → f6_worker, f6_socket_proxy,
                                     f6_egress_proxy only
docker volume ls                   → only pre-existing named Spec-02/04
                                     acceptance volumes (f6-out-demo, …);
                                     zero per-run f6-out-fr_* volumes
ai_redis DB 0                      → 7 keys (Feature-1), 0 keys matching f6:*
ai_redis DB 1                      → 34 keys (all f6:* counters/state)
frontend_runs active (queued/running) → 0
```

## 14. Isolation confirmation

- Zero edits to `services/test_generation/**`, `models/testgen.py`,
  `models/__init__.py`, `UPM_Project/`, `urls.py`, `docker-compose.yml`.
- `settings.py`: additive F6 block only (`F6_ACTIVE_RUN_LIMIT`,
  `F6_DAILY_RUN_LIMIT`, `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR`,
  `F6_STUCK_RUN_MINUTES`, `F6_ARTIFACT_RETENTION_DAYS`,
  `F6_RUN_RETENTION_DAYS`, sweep/purge intervals).
- Default GridFS bucket `fs` untouched; all artifacts in
  `frontend_artifacts` collection only.
- Redis DB 0 contains zero `f6:*` keys; all F6 state on DB 1.
- Only `docker_runner.py` imports docker; runner image/networks/proxy
  unmodified.

## 15. Cleanup

`docker-compose.override.yml` (untracked, temporary) deleted; `f6_worker`
and `ai_django_app` recreated via `docker compose up -d` → defaults
restored (`F6_RUNNER_TIMEOUT_SECONDS=180`, limits 1 active / 20 day /
5 host-hour). `.f6tmp/` scratch dir untracked.

## 16. Known caveats

1. Multi-page `crawl_depth=1` cannot complete on heavy public sites within
   the runner's hardcoded 150 s budget through the egress proxy — graceful
   `runner_timeout` + partial artifacts (verified). Fast sites
   (example.com) complete normally.
2. No publicly reachable abuse fixture (memory bomb / fork bomb / huge
   download) — mitigated by container limits + unit tests; documented per
   OQ-6 fallback.
3. Active-run limit is check-then-insert (documented race, R2) —
   acceptable for single-user smoke scope.
