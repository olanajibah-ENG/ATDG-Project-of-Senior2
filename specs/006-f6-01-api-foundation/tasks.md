# Tasks — F6 Spec 01 API Foundation

**Status** — Approved for Gate B, 2026-12-02. Check a task only after recording its result.
Use the [specification](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), [API contract](contracts/api.md) and [quickstart](quickstart.md). Section numbers below refer to research.md. Service paths refer to Ai_project/core_ai/services/frontend_testing. Put regression checks in Ai_project/core_ai/tests/frontend_testing.

## 1. Verify baseline and create structure

- [x] T000 Verify the feature/UI-testing branch exists and is the working branch. Record the branch name.
- [x] T001 Create F6 package structure: `services/frontend_testing/` with __init__.py, models.py, errors.py, statuses.py, repo.py, upm_access.py, url_validator.py, rate_limiter.py.

## 2. Implement shared utilities

- [x] T002 Implement models.py with `new_run_id()` (fr_ + 12 hex) and `new_artifact_id()` (fa_ + 10 hex).
- [x] T003 Implement errors.py mirroring Feature 1 shape: ApiError class, helper functions (validation_error, unauthorized, not_found, service_unavailable), to_response().
- [x] T004 Implement statuses.py with RunStatus class (queued, running, completed, failed, etc.) following Feature 1 pattern.
- [x] T005 Implement upm_access.py: import UpmJWTAuthentication, ensure_can_use_project, get_mongo_db; re-export them. This is the ONLY F6 file allowed to import from Feature 1.

## 3. Implement repository pattern

- [x] T006 Implement repo.py with FrontendRunRepo interface (create, get, list_by_project, update).
- [x] T007 Implement InMemoryFrontendRunRepo with dict + RLock, matching Feature 1 pattern.
- [x] T008 Implement MongoFrontendRunRepo with MongoDB, create unique index on run_id, compound index on project_id + user_id.
- [x] T009 Implement get_run_repo() and set_run_repo() global helpers.
- [x] T010 Write unit tests for InMemoryFrontendRunRepo (test_repo.py).

## 4. Implement URL validator (SSRF L1)

- [x] T011 Implement url_validator.py with validate_target_url() using ipaddress module. Block localhost, loopback, private IPs, link-local, metadata, IPv6 ranges, userinfo, and enforce length, scheme, and ports.
- [x] T012 Write unit tests for URL validator (test_url_validator.py): test allowed URLs, blocked patterns, port and userinfo validation.

## 5. Implement rate limiter

- [x] T013 Implement rate_limiter.py with Redis DB 1, key prefix `f6:rate_limit:{user_id}:{project_id}`. Use INCR with EXPIRE on first creation.
- [x] T014 Write unit tests for rate limiter (test_rate_limiter.py): test INCR/EXPIRE, limit enforcement, TTL, fail closed on Redis unavailability.

## 6. Implement views and serializers

- [x] T015 Implement serializers/frontend_test_serializer.py with RunSerializer and ArtifactSerializer placeholder.
- [x] T016 Implement views/frontend_test_views.py: CreateRunView, ListRunsView, GetRunView, and GetArtifactView placeholder.
- [x] T017 Apply UpmJWTAuthentication to all views; use ensure_can_use_project on POST/list and stored run authorization on GET.
- [x] T018 Write API tests (test_api.py) for success, validation, ownership, mismatch, artifact, and authorization behavior.

## 7. Add F6 to shared files (additive only)

- [x] T019 Add additive F6 routes to Ai_project/core_ai/urls.py.
- [x] T020 Add additive F6 env and collection settings to Ai_project/Ai_project/settings.py.
- [x] T021 Update Ai_project/core_ai/tests/test_generation/test_boundaries.py with additive F6 seam allowlist and entry files.

## 8. Implement boundary tests

- [x] T022 Create tests/frontend_testing/test_boundaries.py and verify F6 import boundaries.
- [x] T023 Run boundary tests; result: pass.

## 9. Integration and acceptance

- [x] T024 Run unit, API, and boundary suites; result: 59 passed.
- [x] T025 Perform live HTTP, Redis DB 1, MongoDB, 401/404/429/503, and SSRF verification.
- [x] T026 Compile raw evidence in verification.md and add a Postman collection.

## T000 verification — complete

- Branch: `feature/UI-testing`
- Working branch: `feature/UI-testing`

## Task verification log — Gate C complete

- Automated test result: `59 passed, 2 warnings in 5.74s`
- Live create result: `202`
- Live list/get results: `200`
- Artifact placeholder: `404 artifact_not_found`
- Loopback/userinfo validation: `400 validation_error`
- Missing token/missing project: `401` / `404`
- 11th rate-limit request: `429 rate_limited`
- Redis outage: `503 service_unavailable`
- Mongo outage: `503 service_unavailable`
- Evidence: `specs/006-f6-01-api-foundation/verification.md`
