# F6 Spec 01 Research — API Foundation

Research for the implementation plan, under the frozen specification in docs/f6/. The checks below are acceptance obligations for implementation.

## a) Route registration style and F6 additive mount point

**File:** `Ai_project/core_ai/urls.py` (lines 1-121)

- Uses Django `path()` with view classes and `include(router.urls)` for ViewSets
- Routes organized in commented sections (Analysis, Export, Conflict Detection, Stats, Evaluation, Project Analysis, Test Generation)
- Feature 1 routes are at lines 112-119 under comment "# ── Test Generation (Feature 1)"
- F6 will add its own section: "# ── Frontend UI Testing (F6)" with additive paths
- No URL prefix is used at this level; paths are relative to the AI service's base URL

**F6 additive mount point:** Add a new section after line 119 with F6-specific paths, e.g.:
```python
# ── Frontend UI Testing (F6) ───────────────────────────────────────────────
path('frontend-tests/', ...),
```

## b) UpmJWTAuthentication, ensure_can_use_project, get_mongo_db

**UpmJWTAuthentication**
- **File:** `Ai_project/core_ai/services/test_generation/auth.py` (lines 31-63)
- **Signature:** `authenticate(self, request) -> (TokenUser, claims)`
- **Env var:** Reads `TESTGEN_JWT_SIGNING_KEY` from Django settings (line 45)
- **Behavior:** Extracts Bearer token, validates with HS256 using UPM's signing key, returns TokenUser with claims
- **Error handling:** Returns 401 for malformed/invalid tokens via AuthenticationFailed

**ensure_can_use_project**
- **File:** `Ai_project/core_ai/services/test_generation/project_access.py` (lines 60-69)
- **Signature:** `ensure_can_use_project(project_id, token) -> None`
- **Env var:** Reads `UPM_INTERNAL_URL` from settings (line 28, default: `http://web:8000`)
- **Behavior:** Calls UPM's project detail route with caller's token, follows mapping:
  - 200 → allowed (no exception)
  - 403/404 → raises `errors.not_found()` (404)
  - 401 → raises `errors.unauthorized()` (401)
  - None/other → raises `errors.service_unavailable()` (503)
- **Errata application:** Per F6 Charter Section 7, this mapping is already correct in the code

**get_mongo_db**
- **File:** `Ai_project/core_ai/mongo_utils.py` (lines 26-31)
- **Signature:** `get_mongo_db() -> Database or None`
- **Env vars:** Reads `MONGO_HOST`, `MONGO_PORT`, `MONGO_DB_NAME` from settings
- **Behavior:** Returns MongoClient[DB_NAME] or None if connection fails
- **Error handling:** ConnectionFailure logged, returns None (caller must check)

**F6 seam module:** `services/frontend_testing/upm_access.py` will:
- Import `UpmJWTAuthentication` from `core_ai.services.test_generation.auth`
- Import `ensure_can_use_project` from `core_ai.services.test_generation.project_access`
- Import `get_mongo_db` from `core_ai.mongo_utils`
- Re-export them for F6 use
- This is the ONLY F6 file allowed to import from Feature 1

## c) Error response shape and statuses.py style to mirror

**Error shape**
- **File:** `Ai_project/core_ai/services/test_generation/errors.py` (lines 1-59)
- **Shape:** `{"error": {"code": <string>, "message": <string>, "details": <dict>}}` (line 13)
- **Helper functions:** `validation_error()`, `unauthorized()`, `forbidden()`, `not_found()`, `service_unavailable()`, etc.
- **HTTP status:** Stored in ApiError.http_status, converted via `to_response()` (lines 52-58)
- **401 handling:** Adds `WWW-Authenticate: Bearer` header (line 57)

**Statuses.py style**
- **File:** `Ai_project/core_ai/services/test_generation/statuses.py` (lines 1-169)
- **Pattern:** Plain string constants in classes, e.g.:
  ```python
  class JobStatus:
      PENDING = "pending"
      RUNNING = "running"
      COMPLETED = "completed"
  ```
- **Storage:** Stored as-is in MongoDB (no enum translation)
- **Transitions:** Dictionary-based transition table with allowed actors (lines 141-155)

**F6 mirroring:** Create `services/frontend_testing/errors.py` with identical shape and `services/frontend_testing/statuses.py` with same constant-class pattern. F6-specific error codes (e.g., `test_not_found`, `artifact_not_found`) and statuses (e.g., `RunStatus.QUEUED`, `RunStatus.RUNNING`).

## d) Repository pattern and ID generation to mirror

**Repository pattern**
- **File:** `Ai_project/core_ai/services/test_generation/repo.py` (lines 1-133)
- **Interface:** Two implementations of same interface:
  - `InMemoryJobRepo` (lines 15-57) - for tests, uses RLock
  - `MongoJobRepo` (lines 60-116) - for production, uses MongoDB
- **Methods:** `create()`, `get()`, `update()`, plus domain-specific (`reserve()`, `release_rejected()`)
- **Index creation:** In `_col()` method, creates unique index on id field (line 75)
- **Global accessor:** `get_job_repo()` and `set_job_repo()` for dependency injection (lines 122-132)

**ID generation**
- **File:** `Ai_project/core_ai/models/testgen.py` (lines 13-15)
- **Pattern:** `new_job_id()` returns `"job_" + uuid.uuid4().hex[:12]`
- **Usage:** IDs stored as strings, used in URLs and responses
- **Other IDs:** `new_record()` uses `"t_" + uuid.uuid4().hex[:10]` (line 45)

**F6 mirroring:**
- Create `services/frontend_testing/repo.py` with `InMemoryFrontendRunRepo` and `MongoFrontendRunRepo`
- Implement `create()`, `get()`, `update()` interface
- Create index on `run_id` in MongoDB implementation
- Create `services/frontend_testing/models.py` with:
  - `new_run_id()` returning `"fr_" + uuid.uuid4().hex[:12]`
  - `new_artifact_id()` returning `"fa_" + uuid.uuid4().hex[:10]`
- Add `get_run_repo()` / `set_run_repo()` global functions

## e) Redis dependency, DB 1 reachability

**Current Redis setup**
- **Dependency:** `celery[redis]` (implied by celery usage)
- **Env vars in settings.py** (lines 263-265):
  - `REDIS_HOST` (default: `localhost`)
  - `CELERY_BROKER_URL = redis://{REDIS_HOST}:6379/0`
  - `CELERY_RESULT_BACKEND = redis://{REDIS_HOST}:6379/0`
- **Docker service:** `redis` (container_name: `ai_redis`) on port 6379 (docker-compose.yml lines 124-136)
- **Current DB:** Feature 1 uses DB 0 (see `/0` in URLs)

**F6 DB 1 requirement:**
- Charter Section 4 specifies: "Redis DB 1, key prefix `f6:`"
- Need to add F6-specific env vars in settings.py:
  - `F6_REDIS_DB = 1` (or read from env)
  - `F6_REDIS_PREFIX = "f6:"`
- F6 code will construct URLs as `redis://{REDIS_HOST}:6379/1`
- Reachability: Same `ai_redis` service, different DB number

## f) DRF view/serializer conventions, test layout, test_boundaries.py rules

**DRF conventions**
- **Views:** Located in `core_ai/views/`, inherit from `APIView` or `ViewSet`
- **Serializers:** Located in `core_ai/serializers/`, use DRF serializers
- **Feature 1 example:** `views/testgen_views.py` uses `APIView` classes with `@method_decorator(csrf_exempt)`
- **Authentication:** Uses `UpmJWTAuthentication` (custom class, not DRF's JWTAuthentication)

**Test layout**
- **Directory:** `Ai_project/core_ai/tests/test_generation/`
- **Files:** `test_api.py`, `test_auth.py`, `test_boundaries.py`, plus conftest.py fixtures
- **Pattern:** pytest with fixtures, use InMemory repos for unit tests

**test_boundaries.py rules**
- **File:** `Ai_project/core_ai/tests/test_generation/test_boundaries.py` (lines 1-109)
- **Purpose:** Enforces feature isolation by checking imports
- **Key checks:**
  1. Only `llm_facade.py` imports LLM client (lines 63-73)
  2. Package uses only shared parts of core_ai (lines 76-80)
  3. Only entry files import the package (lines 83-93)
  4. Planning runs with LLM blocked (lines 96-108)
- **SHARED_ALLOWED tuple** (lines 28-30): Lists allowed imports from core_ai
- **ENTRY_FILES set** (lines 31-35): Lists files allowed to import the feature package

**F6 interaction:**
- Add `services/frontend_testing/upm_access.py` to SHARED_ALLOWED in test_boundaries.py
- Add F6 entry files to ENTRY_FILES set:
  - `core_ai/views/frontend_test_views.py`
  - `core_ai/serializers/frontend_test_serializer.py`
  - `core_ai/celery_tasks/frontend_tasks.py`
- Create `tests/frontend_testing/test_boundaries.py` with similar checks for F6 package

## g) docker-compose.yml services, celery_app.py structure

**Docker services**
- **File:** `docker-compose.yml` (lines 1-350)
- **Relevant services:**
  - `mongodb` (lines 62-77): container_name `ai_mongodb`, port 27017
  - `redis` (lines 124-136): container_name `ai_redis`, port 6379
  - `ai_web` (lines 82-122): container_name `ai_django_app`, Django web server
  - `celery_worker` (lines 141-169): container_name `ai_celery_worker`, Celery worker
  - `testgen_sandbox_worker` (lines 179-203): Feature 1 sandbox worker with Docker socket
- **Networks:** All on `upm_network` (line 349)
- **Labels:** No existing `atdg.f6=1` label; F6 will add to its containers

**Celery app structure**
- **File:** `Ai_project/Ai_project/celery_app.py` (lines 1-15)
- **Pattern:** Standard Celery app with Django settings autodiscovery
- **Task registration:** Tasks imported in `core_ai/celery_tasks/__init__.py` (lines 1-10)
- **Feature 1 task:** `testgen_advance_job` imported from `testgen_tasks.py`

**F6 additions:**
- Add F6-specific services to docker-compose.yml with `f6_*` naming and `atdg.f6=1` label
- Add F6 task import to `core_ai/celery_tasks/__init__.py`
- Configure Celery queue `test_frontend` for F6 tasks via `CELERY_TASK_ROUTES`

## h) UPM project-list route and Spec 01 mapping

**UPM project routes**
- **File:** `UPM_Project/core_upm/urls.py` (lines 35-40)
- **Routes:**
  - `GET /api/upm/projects/` - list projects (ProjectListCreateAPIView)
  - `GET /api/upm/projects/<uuid:project_id>/` - project detail (ProjectRetrieveUpdateDestroyAPIView)
- **UUID converter:** Uses `<uuid:project_id>` in URL patterns (line 38)
- **View:** `ProjectRetrieveUpdateDestroyAPIView` in `core_upm/views/project_views.py`

**Spec 01 mapping:**
- F6 Spec 01 requires listing projects that the authenticated user owns
- UPM's `/api/upm/projects/` returns user's projects (filtered by ownership)
- F6 will proxy this route or call it internally with user's token
- Per Charter Errata: `project_id` is UUID, stored as string in F6 collections

## i) Conflicts or discrepancies

**Charter vs PDFs:**
- PDF files could not be read (binary encoding error)
- Relying on Charter as authoritative source per Section 1
- Charter Errata Section 7 provides corrections to PDF assumptions

**Charter vs code:**
- `ensure_can_use_project` mapping (403/404 → 404, 401 → 401, other → 503) matches Charter Errata
- UUID converter in UPM routes matches Charter requirement
- No existing conflicts found

**Open questions:**
1. **Redis DB 1 setup:** Need to verify if `ai_redis` service supports multiple DBs (standard Redis does)
2. **F6 service naming:** Charter specifies `f6_*` service names - need to confirm no naming conflicts
3. **GridFS bucket:** Charter specifies `frontend_artifacts` GridFS collection - need to verify this is a separate bucket, not the default `fs`
4. **Celery queue isolation:** Charter specifies queue `test_frontend` - need to add to CELERY_TASK_ROUTES

**No blocking conflicts identified.** Proceed to Gate B.
