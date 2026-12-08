# Spec 06 — Data Model Additions

All collections/schemas below are F6-owned. No Feature-1 collections or
the default `fs` GridFS bucket are read or written.

## 1. `frontend_audit` documents (schema per Spec 01 data-model.md)

Written by `record_audit()` (`core_ai/repository/frontend_audit_repo.py`; re-exported via `services/frontend_testing/audit.py`):

```json
{
  "audit_id": "ObjectId(...)",
  "run_id": "fr_...",
  "action": "created | status_changed | artifact_dropped | updated | deleted",
  "actor": "user:{user_id} | worker | system",
  "changes": { "...": "delta or context; codes/statuses only" } | null,
  "timestamp": "datetime UTC"
}
```

| Event | action | actor | changes |
|---|---|---|---|
| Run created (POST 202) | `created` | `user:{user_id}` | `{"target_url": "<sanitized>", "project_id": "..."}` — sanitized URL only |
| queued→running | `status_changed` | `worker` | `{"status": {"from": "queued", "to": "running"}}` |
| terminal transition | `status_changed` | `worker` | `{"status": {"from": "running", "to": "<final>"}, "error_code": <code|null>}` |
| Sweeper close | `status_changed` | `system` | same shape, `to: "environment_error"`, `error_code: "timeout"` |
| Artifact policy drop | `artifact_dropped` | `worker` | `{"path": "...", "reason": "...", "type": "..."}` (existing shape) |
| Retention flag set | `updated` | `system` | `{"artifacts_expired": true, "artifacts_purged": <n>}` |
| Run doc deleted (90d) | `deleted` | `system` | `{"run_id": "...", "artifacts_deleted": <n>}` |

Constraints: never store secrets, credential-bearing URLs, or artifact
bytes. Audit write failure → warning log only.

## 2. Redis DB 1 keys (`f6:` prefix, DB 1 only)

| Key | Type | TTL | Meaning |
|---|---|---|---|
| `f6:rate_limit:{user_id}:{project_id}` | string counter | 3600s | **legacy** — superseded by new scheme; left to expire naturally |
| `f6:day:{user_id}` | counter | 86400s (set on first INCR) | runs created by user in current 24 h window; limit `F6_DAILY_RUN_LIMIT` (20) |
| `f6:host:{host}` | counter | 3600s (set on first INCR) | runs created against target host in current hour; limit `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` (5) |

Active-run limit is **not** a Redis key — it is a Mongo
`count_documents({user_id, status: {$in: ["queued","running"]}})` against
`frontend_runs`, requiring index `(user_id, status)`.

Compensation: on Celery dispatch failure the view `DECR`s `f6:day:*` and
`f6:host:*` (best-effort).

## 3. `frontend_runs` — no schema change

Sweeper writes existing fields only: `status`, `error`, `finished_at`,
`updated_at`. Retention deletes whole documents.

New indexes (additive, `MongoFrontendRunRepo._col`):
`(user_id, 1, status, 1)`, `(status, 1, started_at, 1)`,
`(created_at, 1)`.

## 4. GridFS `frontend_artifacts` — retention semantics

- Purge selector: `files.metadata.created_at < now - F6_ARTIFACT_RETENTION_DAYS`.
- Deletion: `GridFS.delete(file_id)` removes `files` + `chunks` docs.
- After purge of a run's files: `frontend_runs.update_many(
  {run_id: {$in: ids}, artifacts_expired: {$ne: true}},
  {$set: {artifacts_expired: true}})`.
- 90-day run deletion also deletes any `files` docs with
  `metadata.run_id == run_id` (defensive; normally already purged).

## 5. New `F6_*` settings

| Setting | Default | Env override |
|---|---|---|
| `F6_ACTIVE_RUN_LIMIT` | 1 | `F6_ACTIVE_RUN_LIMIT` |
| `F6_DAILY_RUN_LIMIT` | 20 | `F6_DAILY_RUN_LIMIT` |
| `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` | 5 | `F6_RATE_LIMIT_HOST_RUNS_PER_HOUR` |
| `F6_STUCK_RUN_MINUTES` | 10 | `F6_STUCK_RUN_MINUTES` |
| `F6_SWEEP_INTERVAL_SECONDS` | 300 | `F6_SWEEP_INTERVAL_SECONDS` |
| `F6_ARTIFACT_RETENTION_DAYS` | 30 | `F6_ARTIFACT_RETENTION_DAYS` |
| `F6_RUN_RETENTION_DAYS` | 90 | `F6_RUN_RETENTION_DAYS` |
| `F6_RETENTION_INTERVAL_SECONDS` | 86400 | `F6_RETENTION_INTERVAL_SECONDS` |

`F6_RATE_LIMIT_RUNS_PER_HOUR` becomes unused (kept defined; F6-owned
settings line — removal optional at Gate C with justification).
