# Spec 06 — Contract: Hardening API behavior

No new endpoints. This contract pins the changed/added behaviors of
existing routes and background tasks.

## 1. POST `.../frontend-runs` — rate limiting

Order of checks (all before any Mongo write):

1. UPM auth + project ownership (401/404) — unchanged.
2. `CreateRunSerializer` validation → 400 `validation_error`.
3. `validate_target_url` → 400 `target_not_allowed`.
4. Rate limits → 429 or 503.
5. `repo.create` + audit `created` + `send_task` → 202.

### 429 `rate_limited`

```json
{"error": {"code": "rate_limited", "message": "Too many runs",
           "details": {"limit": "<which limit>", "retry_after_seconds": <int>}}}
```

- `limit` values: `"1 active run"`, `"20 runs per day"`,
  `"<n> runs per hour per host"`.
- Response MUST include header `Retry-After: <retry_after_seconds>`.
- No run document, no audit `created`, no Celery task, no counter burn
  beyond the check-increment (compensated only on dispatch failure).

### 503 `service_unavailable`

Redis DB 1 unreachable during daily/host check, or Mongo unreachable
during active-count check or `repo.create` → 503; nothing queued.

## 2. Audit events (`frontend_audit`)

See `data-model.md` §1 for the document shape and event table. Audit
writes are best-effort: a Mongo error during audit insert is logged and
does not alter the API response or task outcome.

## 3. Background tasks (queue `test_frontend`, Redis DB 1)

| Task | Schedule | Effect |
|---|---|---|
| `f6.reap_expired` | every 300 s (existing) | remove expired runner containers |
| `f6.sweep_stuck_runs` | every `F6_SWEEP_INTERVAL_SECONDS` (300) | `running` >10 min → `environment_error`/`timeout` + `finished_at` + audit |
| `f6.purge_retention` | every `F6_RETENTION_INTERVAL_SECONDS` (86400) | 30-day artifact purge + `artifacts_expired`; 90-day run-doc delete + cascade |

All `ignore_result=True` except `f6.run_smoke`; all idempotent; per-item
failures logged, never raised.

## 4. Download behavior after purge

Unchanged contract: `GET .../artifacts/{id}` → 410 `artifacts_expired`
once the run doc flag is set; 404 if the GridFS file is already gone
(flag set but file deleted → flag wins, 410; file gone without flag →
404 `artifact_not_found`).
