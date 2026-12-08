# Implementation Plan: F6 Spec 05 — Artifact Storage

**Feature**: [Frozen specification](spec.md) | **Date**: 2026-12-06 | **Status**: Gate B draft

## Summary

Persist runner `/out` artifacts (result.json, screenshots, traces) into GridFS
bucket `frontend_artifacts`, expose them on the run document, and implement the
single-artifact download endpoint. Four workstreams:

1. `artifacts.py` — policy, sanitization, idempotent GridFS store, run-doc assembly.
2. `docker_runner.py` — bounded whole-`/out` archive into `RunResult.out_files`.
3. `frontend_tasks.py` — ingestion call merged into the terminal `repo.update()`.
4. API — `GetArtifactView` implementation, `artifacts_expired` 410 path,
   serializer fields.

## Technical Context

### GridFS bucket (never `fs`)

```python
from gridfs import GridFS
from core_ai.services.frontend_testing.upm_access import get_mongo_db  # seam
fs = GridFS(get_mongo_db(), collection=settings.F6_ARTIFACTS_COLLECTION)
```

`mongo_utils.get_gridfs()`/`save_to_gridfs()` are Feature-1 helpers bound to the
default `fs` bucket — **not used**. `F6_ARTIFACTS_COLLECTION` already exists in
settings (`frontend_artifacts`).

### Idempotency (OQ-4)

Before each `put`: `db["frontend_artifacts.files"].find_one(
{"metadata.run_id": run_id, "metadata.path": rel_path})`. Hit → reuse
`metadata.artifact_id`, skip put. The `artifact_id` unique index guards the
(unlikely) race; a duplicate-key error on put is caught and treated as
already-stored (re-read the existing doc's `artifact_id`).

### Ingestion ordering inside `run_smoke`

```
run_result = F6DockerRunner().run(...)          # Spec 04, now also fills out_files
status_value, error = _map_result(run_result)
artifacts, pages, audit = artifact_store.store_run_artifacts(
    run, run_result.result_json, run_result.out_files)
terminal = {status, error, finished_at, pages(with screenshot_artifact_id),
            exit_code, blocked, artifacts, artifacts_expired: False}
repo.update(run_id, terminal)                    # single atomic write
```

Per-file policy failures never raise; catastrophic store failure (Mongo down)
raises before `repo.update` → Celery retry → idempotent re-ingest.

### `/out` archival (inside existing lifecycle)

In `run()`, after `_read_result_json(container)` and before `finally`:
`container.get_archive("/out")` → tar stream → per-member bytes, skipping
directories and `result.json` dedupe is unnecessary (store may re-derive it;
keep `result.json` in `out_files` too so the store can persist it as `type=result`).
Bound: stop accumulating past 50 MiB ceiling (`F6_ARTIFACT_TOTAL_BYTES` constant,
default 50*1024*1024); keep what fit. All exceptions → log + empty/partial map.

### Download response

`HttpResponse(content_bytes, content_type=...)` (files ≤20 MiB — in-memory fine;
streaming optional, `StreamingHttpResponse` acceptable). Headers per OQ-9.
Lookup: `fs.get_last_version`? No — query `frontend_artifacts.files` by
`metadata.artifact_id` (+`metadata.run_id`), then `fs.get(file_id)`.

## Project Structure

### New files
- `Ai_project/core_ai/services/frontend_testing/artifacts.py` — store + policy.
- `Ai_project/core_ai/tests/frontend_testing/test_artifacts.py` — unit tests.

### Modified files (all F6-owned except noted)
- `docker_runner.py` — `out_files` + archive step.
- `frontend_tasks.py` — ingestion wiring.
- `errors.py` — `artifacts_expired()` helper.
- `frontend_test_views.py` — `GetArtifactView` body + 410 status-map entry.
- `frontend_test_serializer.py` — `RunSerializer.artifacts/artifacts_expired`,
  `ArtifactSerializer` field updates.
- `test_executor.py`, `test_api.py`, `test_boundaries.py` — additive tests.
- `urls.py` — **no change expected** (route exists). If Gate C finds the list
  route required, additive F6 Spec 05 block only.
- `settings.py` — **no change expected** (bucket name setting exists). New
  `F6_ARTIFACT_*` cap constants preferred as module constants.
- `docker-compose.yml` — **no change expected**.

## Data Flow

runner `/out` → `get_archive` tar → `RunResult.out_files` → `artifacts.py`
(policy → sanitize → idempotent GridFS put) → `artifacts[]` + page links →
single `repo.update()` → `GET run` embeds list → `GET .../artifacts/<id>/`
streams from GridFS.

## Error Handling / Fail-Closed

- GridFS/Mongo down during store → raise → Celery retry (idempotent).
- GridFS/Mongo down during download → 503 `service_unavailable`.
- `artifacts_expired=true` → 410 before artifact lookup.
- Artifact missing/wrong run/user → 404 `not_found` (no existence leak).
- Policy drops → `artifact_dropped` audit + log; never fail the run.

## Testing Plan

- `test_artifacts.py`: policy unit tests (magic bytes, caps, 50 MB priority,
  sanitization, type map, idempotent skip with InMemory/Mongo-mock store).
- `test_executor.py` additions: `out_files` populated on happy path; archive
  failure tolerated; `finally` cleanup still runs.
- `test_api.py` additions: 200 png/zip/json headers; 404 owner mismatch; 410
  expired; 404 unknown artifact; 503 on store failure.
- Live Gate C: real run → mongo `frontend_artifacts.files` inspection → curl
  downloads with JWT → negative auth cases.

## Risks

- Whole-`/out` tar may be large (bounded at 50 MiB) — memory OK in `f6_worker`
  (concurrency 1).
- `get_archive("/out")` returns a tar of the directory; member names may be
  prefixed — normalize to `/out`-relative POSIX paths.
- `frontend_audit` has **no existing writer** (collection declared in Spec 01,
  settings `F6_AUDIT_COLLECTION` exists, zero code references). `artifacts.py`
  implements a minimal `insert_one` for `artifact_dropped` events
  (`run_id, project_id, user_id, event_type, created_at` + `details`); audit-write
  failure is logged and never fails ingestion.
- `pages[].screenshot` values are `/out`-relative already (`screenshots/x.png`)
  — join key for `page_url`/`screenshot_artifact_id`.
