# F6 Specification: Spec 01 — API Foundation

**Feature Branch**: `feature/UI-testing`

**Created**: 2026-12-02

**Status**: Frozen after Gate B approval

**Input**: F6_Frontend_Testing_Final_Spec_Kit.pdf, F6_Frontend_Developer_Handoff.pdf, and F6_CHARTER.md. Build the foundational API, persistence, and security layer for frontend UI testing with Playwright. Spec 01 covers API endpoints, MongoDB collections, Redis integration, SSRF L1 protection, and rate limiting. Runs remain in `queued` state; execution is deferred to Spec 02.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Create a frontend test run (Priority: P1)

A developer creates a frontend test run for a project they own, specifying a target URL and test configuration. The system validates the request, checks project ownership via UPM, and persists the run with a unique ID.

**Why this priority**: This is the entry point for all frontend testing operations.

**Independent Test**: Create a run with valid project_id, target_url, and configuration. Verify the run is persisted with `fr_` ID, status `queued`, and user_id from token.

**Acceptance Scenarios**:

1. **Given** an authenticated user who owns the project, **When** they POST to create a run, **Then** the system returns 202 Accepted with run_id, status `queued`, and stored user_id.
2. **Given** a non-owner or missing project, **When** they POST to create a run, **Then** the system returns 404 `not_found` with `details.resource = "project"`.
3. **Given** an invalid target URL (non-public, localhost, private IP), **When** they POST to create a run, **Then** the system returns 400 `validation_error` with details about the URL restriction.

### User Story 2 - List frontend test runs for a project (Priority: P1)

A developer views all frontend test runs for a project they own, to track progress and history.

**Why this priority**: Visibility into testing status is essential for workflow.

**Independent Test**: Create multiple runs for a project, then list them. Verify only runs for that project are returned and ownership is enforced.

**Acceptance Scenarios**:

1. **Given** an authenticated user who owns the project, **When** they GET the runs list, **Then** the system returns 200 with an array of runs for that project.
2. **Given** a non-owner or missing project, **When** they GET the runs list, **Then** the system returns 404 `not_found` with `details.resource = "project"`.

### User Story 3 - Retrieve a specific frontend test run (Priority: P1)

A developer retrieves details of a specific run, including configuration and current status.

**Why this priority**: Individual run inspection is needed for debugging and monitoring.

**Independent Test**: Create a run, then retrieve it by run_id. Verify the response matches the stored data and authorization is enforced.

**Acceptance Scenarios**:

1. **Given** the run creator, **When** they GET the run by run_id, **Then** the system returns 200 with full run details.
2. **Given** a different user, **When** they GET the run by run_id, **Then** the system returns 404 `not_found` (not 403, per Charter Errata).
3. **Given** a mismatch between stored run.user_id and path project_id, **When** they GET the run, **Then** the system returns 404 `not_found`.

### User Story 4 - Retrieve an artifact (placeholder for Spec 05) (Priority: P2)

A developer retrieves an artifact associated with a run (e.g., test report, screenshot). In Spec 01, this route exists but returns 404 until Spec 05 implements storage.

**Why this priority**: Route shape must be declared early for API contract stability.

**Independent Test**: Attempt to retrieve an artifact. Verify the route exists and returns 404 with appropriate error code.

**Acceptance Scenarios**:

1. **Given** any authenticated user, **When** they GET an artifact, **Then** the system returns 404 `not_found` with code `artifact_not_found` (Spec 01 implementation returns this; Spec 05 will implement actual retrieval).

### Edge Cases

- Redis or MongoDB unavailable → 503 `service_unavailable` (fail closed)
- Invalid UUID in project_id → 400 `validation_error`
- Missing required fields → 400 `validation_error`
- Rate limit exceeded → 429 `rate_limited` with details

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: POST `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs` MUST create a new frontend test run with unique `fr_` ID, status `queued`, and store user_id from JWT token. Returns 202 Accepted.
- **FR-001a**: The request MUST validate project ownership via `ensure_can_use_project` before creation. UPM 403/404 maps to 404 `not_found`; 401 maps to 401 `unauthorized`; other failures map to 503 `service_unavailable`.
- **FR-002**: GET `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs` MUST return an array of runs for the specified project, enforcing ownership via `ensure_can_use_project`.
- **FR-003**: GET `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs/<run_id>` MUST return a single run, authorizing by comparing stored `run.user_id` with token user_id and verifying `run.project_id` matches path project_id. Mismatch returns 404 `not_found`.
- **FR-004**: GET `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs/<run_id>/artifacts/<artifact_id>` MUST return 404 `not_found` with code `artifact_not_found` in Spec 01 (route shape only; implementation in Spec 05).
- **FR-005**: Target URLs MUST be validated as public http/https on ports 80 or 443 only. Localhost, private IPs (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 127.0.0.0/8), link-local (169.254.0.0/16), and metadata (169.254.169.254) are permanently rejected with 400 `validation_error`.
- **FR-006**: Rate limiting MUST be enforced per user per project. Default: 10 runs per hour. Configurable via env var `F6_RATE_LIMIT_RUNS_PER_HOUR`. Returns 429 with error code `rate_limited` when limit exceeded.
- **FR-007**: MongoDB collections MUST be `frontend_runs`, `frontend_audit`, `frontend_secrets`. GridFS collection MUST be `frontend_artifacts` (separate from default `fs`).
- **FR-008**: Redis MUST use DB 1 with key prefix `f6:`. Keys follow pattern `f6:run:{run_id}`, `f6:rate_limit:{user_id}:{project_id}`.
- **FR-009**: Error responses MUST mirror Feature 1 shape: `{"error": {"code": <string>, "message": <string>, "details": <dict>}}`.
- **FR-010**: Repository pattern MUST use interface + Mongo + InMemory implementations with `get_run_repo()` / `set_run_repo()` helpers.

### Key Entities

- **Frontend run**: A test run with `fr_` ID, project_id (UUID as string), user_id, target_url, configuration, status (`queued` in Spec 01), created_at, updated_at.
- **Artifact**: A file associated with a run (report, screenshot, video) with `fa_` ID. Stored in GridFS `frontend_artifacts`. Placeholder in Spec 01.
- **Rate limit entry**: Redis key tracking run creation rate per user per project.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: POST run with valid project_id and public URL returns 202 Accepted with `fr_` ID and status `queued`.
- **SC-002**: POST run with non-owner project returns 404 `not_found` with `details.resource = "project"`.
- **SC-003**: POST run with localhost/private URL returns 400 `validation_error` with details about URL restriction.
- **SC-004**: GET runs list returns only runs for the specified project and owned by the authenticated user.
- **SC-005**: GET run by run_id returns 404 when run.user_id != token user_id or project_id mismatch.
- **SC-006**: Rate limit enforced: exceeding limit returns 429 with error code `rate_limited`.
- **SC-007**: Redis/Mongo unavailability returns 503 `service_unavailable`.
- **SC-008**: All error responses follow Feature 1 shape.
- **SC-009**: InMemory repository passes unit tests; Mongo repository passes integration tests.
- **SC-010**: Boundary test (test_boundaries.py) passes, confirming F6 imports only allowed modules.

## Assumptions

- UPM JWT signing key is available via `TESTGEN_JWT_SIGNING_KEY` (reused from Feature 1).
- UPM internal URL is available via `UPM_INTERNAL_URL` (reused from Feature 1).
- MongoDB is available via `MONGO_HOST`, `MONGO_PORT`, `MONGO_DB_NAME` (reused from Feature 1).
- Redis `ai_redis` service supports multiple DBs (DB 0 for Feature 1, DB 1 for F6).
- Docker executor and runner are deferred to Spec 02.
- Artifact storage/download is deferred to Spec 05.

## Scope Boundaries

**In scope (Spec 01)**: API endpoints (POST run, list runs, GET run, GET artifact placeholder), MongoDB collections, Redis DB 1 integration, SSRF L1 URL validation, rate limiting, error handling, repository pattern, InMemory/Mongo repositories, boundary tests.

**Deferred**: Docker executor, runner, beat scheduler, artifact storage/download, secrets encryption, actual test execution, scenario support, observability, AI values, vision features.

## Acceptance fixture

No source code fixture for Spec 01. Acceptance uses Postman/CLI tests against real API endpoints with valid project_id (UUID) and public URLs.

## Implementation Notes (non-normative)

- Add F6 routes to `Ai_project/core_ai/urls.py` in a new section after Feature 1.
- Add `services/frontend_testing/upm_access.py` to import and re-export `UpmJWTAuthentication`, `ensure_can_use_project`, `get_mongo_db`.
- Add F6 entry files to `test_boundaries.py` ENTRY_FILES set.
- Use `ipaddress` module for URL validation (SSRF L1).
- Use Redis INCR with EXPIRE for rate limiting.
- Fail closed: check Redis/Mongo connectivity on each request, return 503 if unavailable.

## Accepted review decision

**Gate B decision: Approve**

On 2026-12-02 the user approved Gate B with locked decisions:
1. Routes: POST/GET runs, GET run, GET artifact (placeholder)
2. Auth: ensure_can_use_project on POST/list; GET by stored user_id + project_id
3. Scope: API + persistence + SSRF L1 + rate limits only; runs stay queued
4. IDs: `fr_` + 12 hex, `fa_` + 10 hex
5. Error shape: mirror Feature 1
6. Repository: interface + Mongo + InMemory + get/set helpers
7. Redis: DB 1, prefix `f6:`, fail closed → 503
8. GridFS: `frontend_artifacts` bucket (Spec 05 implementation)
9. Shared files: urls.py (additive), test_boundaries.py (allowlist)
