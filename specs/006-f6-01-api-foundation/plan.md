# Implementation Plan: F6 Spec 01 — API Foundation

**Feature**: [Frozen specification](spec.md) | **Date**: 2026-12-02 | **Status**: Approved for Gate B (2026-12-02)

## Summary

Build the foundational API layer for frontend UI testing with Playwright. Spec 01 covers API endpoints (POST run, list runs, GET run, GET artifact placeholder), MongoDB collections, Redis DB 1 integration, SSRF L1 URL validation, rate limiting, error handling, and repository pattern. Runs remain in `queued` state; execution is deferred to Spec 02. No Docker executor, runner, or beat scheduler in this spec.

## Technical Context

Django REST Framework, MongoDB (pymongo), Redis (celery[redis]), Python `ipaddress` module for SSRF L1 validation. Reuse Feature 1's `UpmJWTAuthentication`, `ensure_can_use_project`, and `get_mongo_db` via the seam module `services/frontend_testing/upm_access.py`. Mirror Feature 1's error shape and repository pattern.

## Constitution Check

- F6 Charter Section 4: Ownership and isolation enforced. F6 owns `services/frontend_testing/`, specific MongoDB collections, Redis DB 1, and Celery queue `test_frontend`.
- F6 Charter Section 5: Shared files edited only additively with clearly marked F6 blocks.
- F6 Charter Section 6: Only `services/frontend_testing/upm_access.py` may import from Feature 1.
- F6 Charter Section 7: Errata applied (UUID project_id, 403/404 → 404, GET by stored user_id + project_id).
- F6 Charter Section 8: Fail closed on Redis/Mongo unavailability (503 service_unavailable).

## Project Structure

### Documentation (this feature)

Review sequence: spec.md, checklists/requirements.md, this plan, research.md, data-model.md, contracts/api.md, quickstart.md, and tasks.md.

### Source Code (repository root)

Paths below are relative to the repository root.

| Area | Planned change |
|---|---|
| `Ai_project/core_ai/services/frontend_testing/` | New F6 package: models.py, errors.py, statuses.py, repo.py, upm_access.py, url_validator.py, rate_limiter.py |
| `Ai_project/core_ai/views/frontend_test_views.py` | New F6 views: CreateRunView, ListRunsView, GetRunView, GetArtifactView |
| `Ai_project/core_ai/serializers/frontend_test_serializer.py` | New F6 serializers: RunSerializer, ArtifactSerializer |
| `Ai_project/core_ai/celery_tasks/frontend_tasks.py` | New F6 tasks (placeholder for Spec 02) |
| `Ai_project/core_ai/tests/frontend_testing/` | New F6 tests: test_api.py, test_auth.py, test_boundaries.py, test_repo.py, test_url_validator.py, test_rate_limiter.py |
| `Ai_project/core_ai/urls.py` | Additive F6 routes section |
| `Ai_project/core_ai/tests/test_generation/test_boundaries.py` | Additive: add F6 seam module to SHARED_ALLOWED, add F6 entry files to ENTRY_FILES |
| `Ai_project/Ai_project/settings.py` | Additive: F6 env vars (F6_RATE_LIMIT_RUNS_PER_HOUR, F6_REDIS_DB, F6_REDIS_PREFIX) |
| `docker-compose.yml` | No changes in Spec 01 (F6 services added in Spec 02) |

### Flow of one run

1. Client POSTs to create run with Bearer token, project_id (UUID), target_url, configuration.
2. View validates token via `UpmJWTAuthentication`, extracts user_id.
3. View validates project ownership via `ensure_can_use_project` (403/404 → 404, 401 → 401, other → 503).
4. View validates target_url via SSRF L1 check (public http/https on ports 80/443 only).
5. View checks rate limit via Redis (DB 1, key `f6:rate_limit:{user_id}:{project_id}`).
6. View generates `fr_` ID via `new_run_id()`, creates run document via `get_run_repo().create()`.
7. View returns 202 Accepted with run details.
8. Client GETs runs list: view validates ownership, returns runs for project.
9. Client GETs run by run_id: view authorizes by stored user_id + project_id, returns 404 on mismatch.
10. Client GETs artifact: Spec 01 returns 404 `artifact_not_found` (route shape only).

### Security layers

1. **Authentication**: `UpmJWTAuthentication` validates token signature and expiry.
2. **Authorization**: `ensure_can_use_project` checks UPM project ownership; GET checks stored user_id.
3. **SSRF L1**: URL validation blocks localhost, private IPs, link-local, metadata.
4. **Rate limiting**: Redis-based per-user-per-project limit (default 10/hour).
5. **Fail closed**: Redis/Mongo unavailability returns 503 `service_unavailable`.

### Repository pattern

Mirror Feature 1's pattern:
- Interface: `FrontendRunRepo` with `create()`, `get()`, `list_by_project()`, `update()`
- Implementations: `InMemoryFrontendRunRepo` (tests), `MongoFrontendRunRepo` (production)
- Global helpers: `get_run_repo()`, `set_run_repo()`
- Index creation: Unique index on `run_id`, compound index on `project_id` + `user_id`

### Error handling

Mirror Feature 1's error shape:
- `errors.py` with helper functions: `validation_error()`, `unauthorized()`, `not_found()`, `service_unavailable()`
- `to_response()` converts `ApiError` to DRF Response
- 401 adds `WWW-Authenticate: Bearer` header

## Implementation audit and handoff to tasks

The tasks document (tasks.md) is the single source of truth for all implementation tasks (T000-T026). See tasks.md for the complete task list including baseline verification, package structure, utilities, repository pattern, URL validator, rate limiter, views/serializers, shared file edits, boundary tests, integration, and acceptance.

## Additional task and test requirements

- **Repository tests**: Test both InMemory and Mongo implementations. Verify index creation.
- **URL validator tests**: Test allowed URLs, blocked localhost/private IPs, blocked ports.
- **Rate limiter tests**: Test INCR/EXPIRE logic, limit enforcement, TTL expiration.
- **API tests**: Test success cases, error cases, authorization, rate limiting.
- **Boundary tests**: Verify F6 imports only allowed modules via test_boundaries.py.
- **Fail closed tests**: Mock Redis/Mongo unavailability, verify 503 response.

## Acceptance evidence

Record Postman requests/responses for:
- POST run with valid project_id and public URL (202 Accepted)
- POST run with non-owner project (404)
- POST run with localhost URL (400)
- POST run exceeding rate limit (429 rate_limited)
- GET runs list (200)
- GET run by run_id (200, 404 on mismatch)
- GET artifact (404 artifact_not_found)

## Complexity Tracking

Spec 01 is foundational: API layer, persistence, security basics. No concurrency concerns (runs stay queued). No Docker executor (Spec 02). No artifact storage (Spec 05). Complexity is low to moderate, focused on correct integration with existing Feature 1 infrastructure.
