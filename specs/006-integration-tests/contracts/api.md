# S6 API Contract — Integration Tests

**Status**: Approved for implementation

Use the existing authenticated API under `/api/analysis/tests/jobs/`. Job-specific paths below are relative to `/api/analysis/tests/jobs/{job_id}/`. The existing Bearer authentication, job ownership and project-access rules apply. Errors use the existing envelope with mandatory `error.code`, `error.message` and `error.details`. Messages in examples are illustrative.

The S6 error codes extend the existing code set and use the same envelope. Stored subset run errors use the same inner error structure.

## Create or replay a job

Send `POST /api/analysis/tests/jobs/` with the existing creation body, for example:

```json
{"project_id":"project-id","version_number":1,"paths":["registration.py"],"levels":["integration"]}
```

New jobs return 202. An optional `Idempotency-Key` header scopes replay to the authenticated caller. A matching normalized request against a stored job returns 200 with the same response shape and the original job's current status. Authorize and validate each request. Replaying a request for a stored job does not enqueue it again. A key is reusable after the job is deleted or expired.

```json
{"job_id":"job_123","status":"pending","project_id":"project-id","version_number":1}
```

A different normalized request with the same bound key returns 409 and code `idempotency_key_conflict`.

A 200 replay may return a terminal status such as `completed`. A 202 response acknowledges a newly created job.

## Read plans and records

| Request | Contract |
| --- | --- |
| `GET plan/` | Existing fields plus `integration_groups` in new plans. Each group exposes `group_id`, `entry_unit_id` and `member_unit_ids` in deterministic breadth-first order, entry first and neighbors traversed in `unit_id` order. Integration skips include `level`, `unit`, `path` and `reason`. |
| `GET records/?level=integration` | Existing `items` and filtered `total`. Combine with `status=ready`, `status=cancelled` or another supported status. |
| `GET records/{record_id}/` | A new integration record exposes `group_id`, `entry_unit_id`, `member_unit_ids`, `covered_unit_ids`, `test_path` and existing run and evidence fields. Its `unit_id` is the entry ID. |
| `GET coverage/` and `GET bundle/` | Existing full-job artifacts. Accepted integration files are under `tests/generated/integration/`. Subset activity leaves both artifacts intact. |

Integration list items and detail expose `covered_unit_ids` as a lexicographically ordered array of member ID strings, initially empty. A legacy placeholder can omit the new integration fields. Progress totals count actual records planned across levels. For zero work, the job is `completed` at stage `planned` with zero records and model requests. Coverage reports `{"available":false,"reason":"no_ready_tests"}`.

## Submit a subset run

`POST runs/` accepts:

```json
{"mode":"subset","record_ids":["t_123","t_456"]}
```

Only `completed` and `completed_with_issues` jobs are eligible. Any invalid selection returns 400 with `invalid_subset_selection`, including missing acceptance metadata at submission. After authentication and ownership checks, verify job eligibility before validating the selection. Active, failed and cancelled jobs return 409 with `job_not_subset_eligible` even when the selection is invalid. Neither case schedules a run. A valid submission returns 202:

```json
{"run_id":"run_123","mode":"subset","record_ids":["t_123","t_456"],"status":"queued"}
```

Each successful submission receives a distinct run ID. Multiple submissions can run concurrently, and selected test hashes and source version are pinned per run. This contract provides direct lookup by run ID and has no `GET runs/` listing.

Two submissions with the same `record_ids` receive separate run IDs and independent results, including when both runs overlap.

For a 400 selection error, `error.details.reason` may identify the problem, such as `duplicate_id` or `not_ready`, when it can be reported without disclosing records from another job. Subset run listing is outside S6.

## Read a subset run

`GET runs/{run_id}/` returns 200 with mandatory `run_id`, `mode`, `record_ids`, `status`, `results` and `error`. A missing run or a run belonging to another job returns 404. For `queued` or `running`, both `results` and `error` are null. A completed run returns `results.records` in submitted record order, with `record_id`, `test_sha256` and nonnegative integer counts `passed`, `failed`, `errors`, `skipped` for each record, including zero counts. For example, failed and skipped tests can appear in the same completed run:

```json
{
  "run_id":"run_123",
  "mode":"subset",
  "record_ids":["t_123"],
  "status":"completed",
  "results":{"records":[{"record_id":"t_123","test_sha256":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","passed":0,"failed":1,"errors":0,"skipped":1}]},
  "error":null
}
```

A failed run has null `results` and an error. For example, the accepted file is unavailable or its hash differs at execution time:

```json
{
  "run_id":"run_456",
  "mode":"subset",
  "record_ids":["t_123"],
  "status":"failed",
  "results":null,
  "error":{"code":"subset_artifact_unavailable","message":"The selected test artifact could not be verified.","details":{}}
}
```

For sandbox failures that prevent test outcomes, use `subset_execution_failed`. Later changes to the original record leave terminal subset results intact.

## Cancel a job

`POST cancel/` takes no request fields. A new accepted cancellation returns 202. Repeating an accepted cancellation returns 200, including after finalization. Both responses include `job_id`, current `status` and the original UTC `cancel_requested_at`. Poll job detail for terminal `cancelled`.

A 200 repeat returns the original `cancel_requested_at`, including for a job already in `cancelled`. While finalization is in progress, the response may still report `running`. Poll job detail to learn when cancellation has finished.

```json
{"job_id":"job_123","status":"running","cancel_requested_at":"2026-12-02T12:00:00Z"}
```

For `completed`, `completed_with_issues` or `failed`, return 409:

```json
{"error":{"code":"job_not_cancellable","message":"The job has already finished.","details":{}}}
```

Cancelled unfinished records are visible via `GET records/?status=cancelled` with reason code `job_cancelled`. Job detail retains the stage stored when cancellation committed. Progress keeps its original total, counts cancelled records in `done` and includes `by_status.cancelled` (zero if there were none). Records finalized before the cutoff retain their outcomes.
