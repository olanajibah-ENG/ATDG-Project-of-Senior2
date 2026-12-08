# F6 Smoke — Operator Runbook (Spec 06)

Scope: Feature 6 Phase-1 Smoke path end-to-end. Backend only; verified via
Postman/CLI. All F6 state lives in Mongo (`frontend_runs`, `frontend_audit`,
`frontend_secrets`), Redis DB 1 (`f6:` keys, queue `test_frontend`), and the
GridFS bucket `frontend_artifacts`.

## 1. Services

| Service | Role | Queue/networks |
|---|---|---|
| `ai_web` (`ai_django_app`) | REST API (gunicorn) | `upm_network` |
| `f6_worker` | Celery worker, `--concurrency 1 -Q test_frontend`, Redis DB 1 | `upm_network` + `f6_control` |
| `f6_socket_proxy` | restricted Docker socket API | `f6_control` only |
| `f6_egress_proxy` | CONNECT proxy + L3 ACL (ports 80/443, public IPs only) | `f6_runner` only |
| runner containers | ephemeral `atdg-f6-runner:1`, `f6-run-<run_id>` | `f6_runner` only |

## 2. Queues and periodic tasks

- Dispatch: `POST .../frontend-runs` → `f6.run_smoke` on `test_frontend`
  (Redis DB 1). `ai_web` never touches DB 1; `redis-cli -n 0 LLEN
  test_frontend` must stay 0.
- Periodic (scheduled by `worker_ready` on `f6_worker`, no beat service):
  - `f6.reap_expired` every 300 s — removes runner containers past their
    `f6.runner.expires` label.
  - `f6.sweep_stuck_runs` every `F6_SWEEP_INTERVAL_SECONDS` (300) —
    `running` > `F6_STUCK_RUN_MINUTES` (10) → `environment_error`/`timeout`.
  - `f6.purge_retention` every `F6_RETENTION_INTERVAL_SECONDS` (86400) —
    30-day artifact purge + `artifacts_expired`; 90-day run-doc delete.

Manual invocation (inside `ai_django_app` or any Django shell):

```python
from kombu import Connection
from celery import current_app
from django.conf import settings
conn = Connection(settings.F6_WORKER_BROKER_URL)
current_app.send_task("f6.sweep_stuck_runs", queue="test_frontend", connection=conn)
current_app.send_task("f6.purge_retention", queue="test_frontend", connection=conn)
```

## 3. Rate limits (Redis DB 1, `f6:` prefix)

| Limit | Key | Default |
|---|---|---|
| 1 active run/user | Mongo `frontend_runs` count `(user_id,status∈{queued,running})` | `F6_ACTIVE_RUN_LIMIT=1` |
| 20 runs/day/user | `f6:day:{user_id}` (24 h TTL) | `F6_DAILY_RUN_LIMIT=20` |
| 5 runs/hour/target host | `f6:host:{host}` (1 h TTL) | `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR=5` |

429 responses carry `Retry-After`. Redis or Mongo down → 503, nothing
queued. Inspect counters: `docker exec ai_redis redis-cli -n 1 --scan
--pattern 'f6:*'`.

## 4. Audit

`frontend_audit` documents: `{audit_id, run_id, action, actor, changes,
timestamp}`. Actions: `created` (`user:{id}`), `status_changed`
(`worker`/`system`), `artifact_dropped` (`worker`), `updated`/`deleted`
(`system`, retention). Writes are best-effort — never block runs.

## 5. Retention

- Artifacts: `frontend_artifacts.files.metadata.created_at` older than
  `F6_ARTIFACT_RETENTION_DAYS` (30) → files+chunks deleted → run doc
  `artifacts_expired=true` → downloads return 410.
- Runs: `frontend_runs.created_at` older than `F6_RUN_RETENTION_DAYS`
  (90) → doc deleted + defensive artifact cascade.
- Verify purge manually: backdate `metadata.created_at`/`created_at` in
  `ai_mongodb`, dispatch `f6.purge_retention`, check
  `frontend_artifacts.files`/`chunks` counts and `fs.files` stays 0.

## 6. Docker Desktop resource notes

- `f6_worker` runs `--concurrency 1`: one run at a time; sweep/purge tasks
  queue behind a running smoke test — expected, not a stall.
- Runner container limits: `mem_limit=1g`, `memswap=1g`, `pids_limit=256`,
  `nano_cpus=1e9`, `shm_size=512m`, `read_only` + tmpfs `/tmp` 128m,
  `cap_drop ALL`, `no-new-privileges`. Wall-clock `F6_RUNNER_TIMEOUT_SECONDS`
  (180 default; 600 used for deep crawls in verification) → exit 124 →
  `environment_error`/`runner_timeout`; OOM kill → exit 137 →
  `environment_error`/`runner_oom`.
- Deep crawls (`crawl_depth=1`, `max_pages≥2`) can exceed 300 s through
  the egress proxy on slow targets — this is a target/proxy latency
  property, not a defect; partial artifacts are still stored.

## 7. Outage procedure (verification only)

```bash
docker stop ai_redis      # POST /frontend-runs → 503, no run doc
docker start ai_redis
docker stop ai_mongodb    # POST /frontend-runs → 503
docker start ai_mongodb
```

Windows must stay short — Feature 1 shares these services.

## 8. Troubleshooting

- Run stuck `queued`: check `redis-cli -n 1 LLEN test_frontend` and
  `f6_worker` logs; dispatch failure leaves `queued` + 503 to caller.
- Run stuck `running`: sweeper closes it after 10 min; check
  `docker ps -a --filter name=f6-run` for a leftover container (reaper
  removes it after label expiry).
- Artifact 410: retention ran; expected. 404: artifact never stored or
  wrong run/project.
- Intermittent `proxy_unavailable`/DNS flakes on Docker Desktop: retry;
  documented environment issue, not a code bug.
