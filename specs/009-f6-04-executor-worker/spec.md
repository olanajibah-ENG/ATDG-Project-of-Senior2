# F6 Specification: Spec 04 — Executor Worker and Container Lifecycle

**Feature Branch**: `feature/UI-testing`
**Feature Folder**: `specs/009-f6-04-executor-worker`
**Created**: 2026-12-04
**Status**: Gate B — awaiting approval
**Gate**: B — specify, clarify, plan, tasks, consistency check

**Input**: Approved Gate A research at `specs/009-f6-04-executor-worker/research.md`,
`docs/f6/F6_CHARTER.md`, running code from Specs 01–03.
OQ-1 through OQ-6 from `research.md` are resolved below in § 3.

---

## 1. Purpose

Spec 03 delivered network isolation: `f6_egress_proxy`, `f6_runner`, and `f6_control`.
Runs created via `POST /runs` remain in `status=queued` forever — no task is ever
dispatched. Spec 04 closes that gap by delivering:

1. **`f6_socket_proxy` service** — a Tecnativa `docker-socket-proxy` on `f6_control`,
   with only the Docker API endpoints required by `f6_worker` allowed
   (`CONTAINERS`, `VOLUMES`, `PING`, `INFO`). `f6_worker` communicates with the Docker
   daemon exclusively through this proxy via `DOCKER_HOST`.

2. **`f6_worker` Celery service** — a new Compose service consuming the `test_frontend`
   queue at `--concurrency 1`. It is the only F6 component that talks to Docker. It is
   attached to `upm_network` (Mongo, Redis access) and `f6_control` (socket proxy
   access). It is NOT on `f6_runner`.

3. **`f6.run_smoke` Celery task** (`frontend_tasks.py`) — the task that:
   - Transitions the run `queued → running` in Mongo.
   - Launches an ephemeral `atdg-f6-runner:1` container on `f6_runner` with
     `F6_EGRESS_PROXY=http://f6_egress_proxy:3128`.
   - Waits for the container to exit (with timeout and OOM detection).
   - Reads `/out/result.json` via `container.get_archive()`.
   - Maps the exit code and `result.json` content to a terminal `RunStatus`.
   - Writes the terminal status and summary fields to Mongo.
   - Removes the runner container and its named output volume.

4. **`f6.reap_expired` Celery task** — periodic cleanup of containers past their
   `f6.runner.expires` label TTL.

5. **`RunStatus.ENVIRONMENT_ERROR`** — new constant added to `statuses.py`.

6. **Task dispatch hook** in `CreateRunView.post()` — dispatches `f6.run_smoke.delay()`
   after `repo.create()` returns.

7. **Additive shared-file edits** (Gate C only) — `docker-compose.yml`, `settings.py`,
   `celery_tasks/__init__.py`, each inside clearly marked F6 Spec 04 blocks.

Spec 04 does **not** implement GridFS artifact storage (Spec 05), new API GET routes
beyond the existing `GetRunView`, or any hardening (Spec 06).

---

## 2. Scope Boundaries

### In scope

- `Ai_project/core_ai/services/frontend_testing/docker_runner.py` — new file: the
  only F6 module that imports `docker`. Encapsulates all Docker SDK calls.
- `Ai_project/core_ai/celery_tasks/frontend_tasks.py` — replace placeholder comment
  with `f6.run_smoke` and `f6.reap_expired` tasks.
- `Ai_project/core_ai/services/frontend_testing/statuses.py` — add
  `ENVIRONMENT_ERROR = "environment_error"` (F6-owned file).
- `Ai_project/core_ai/views/frontend_test_views.py` — additive dispatch line in
  `CreateRunView.post()` (F6-owned file).
- Additive additions to `docker-compose.yml` (F6 Spec 04 block):
  `f6_socket_proxy` service, `f6_worker` service.
- Additive addition to `settings.py` F6 Spec 04 block:
  `F6_RUNNER_IMAGE`, `F6_RUNNER_TIMEOUT_SECONDS`, `F6_WORKER_BROKER_URL`,
  `F6_WORKER_RESULT_BACKEND`, and `CELERY_TASK_ROUTES` F6 route.
- Additive import in `celery_tasks/__init__.py` F6 Spec 04 block.
- Unit tests for `docker_runner.py` and `frontend_tasks.py`
  (`Ai_project/core_ai/tests/frontend_testing/test_executor.py`).
- Boundary test assertions (additive to `test_boundaries.py`).

### Out of scope

- GridFS artifact storage, trace file retrieval, screenshot delivery (Spec 05).
- New API GET routes or GET artifact endpoint implementation (Spec 05).
- Hardening: rate-limit overrides, circuit breakers, replay protection (Spec 06).
- `start_cmd` or any arbitrary command field (permanently excluded, Charter § 1).
- Modifying `services/test_generation/**`, `models/testgen.py`, `UPM_Project/`.
- Redis DB 0, the default Celery queue, Feature 1 collections.
- Reformatting, reordering, or removing any existing line in a shared file.
- Attaching `f6_worker` to `f6_runner` or runner containers to `upm_network`/`f6_control`.

---

## 3. Open Question Resolutions

All resolutions are binding for Gate B.

| ID | Question | Resolution |
|---|---|---|
| OQ-1 | Add `ENVIRONMENT_ERROR` to `RunStatus`? | **Yes.** `ENVIRONMENT_ERROR = "environment_error"` is added to `statuses.py`. Used for exit 2, 70, 124, 137, container start failure, missing result.json. |
| OQ-2 | Structured `configuration` or extract-with-defaults? | **Extract-with-defaults.** The task reads `crawl_depth` (default 0), `max_pages` (default 1), `timeouts` (default `{"navigation_ms": 30000, "total_ms": 150000}`), `user_agent` (default `"ATDG-FrontendTester/1.0"`) from `run["configuration"]` with safe defaults. `CreateRunSerializer` remains unchanged. |
| OQ-3 | Tecnativa socket proxy or custom? | **Tecnativa `docker-socket-proxy:latest`.** Restricted to `CONTAINERS=1`, `VOLUMES=1`, `PING=1`, `INFO=1`. All other verbs default to `0` (deny). |
| OQ-4 | Redis DB for `f6_worker` broker? | **F6-isolated: DB 1 for both broker and result backend.** `f6_worker` env: `CELERY_BROKER_URL=redis://ai_redis:6379/1`, `CELERY_RESULT_BACKEND=redis://ai_redis:6379/1`. `ai_web` and `celery_worker` remain on DB 0. The `CreateRunView.post()` dispatches the task via a `celery.current_app.send_task()` call directed at queue `test_frontend` using `F6_WORKER_BROKER_URL` as the connection — OR, more simply: `ai_web` has `F6_WORKER_BROKER_URL=redis://ai_redis:6379/1` in its env, and the dispatch in `frontend_test_views.py` creates a temporary Celery producer on DB 1 to push the task to `test_frontend`. See § 7 for the exact wiring. |
| OQ-5 | Exit code 2 → `failed` or `environment_error`? | **`environment_error`.** The task constructs the spec; exit 2 from the launched container means proxy failure, not a user spec error. |
| OQ-6 | Direct intra-F6 import of `frontend_tasks` in `frontend_test_views.py`? | **Allowed.** Both files are F6-owned under Charter § 4. The import stays within F6's own package boundary. |

---

## 4. User Scenarios & Testing *(mandatory)*

### User Story 1 — Run transitions from queued to completed via proxied smoke (Priority: P1)

A user POSTs a valid run. The API returns 202 `status=queued`. The `f6_worker` picks up
the task, starts an `atdg-f6-runner:1` container on `f6_runner` with the egress proxy,
waits for it to exit 0, reads `result.json`, and transitions the run to `completed`.
A subsequent GET of the run returns `status=completed` with a populated `pages` array.

**Why P1**: This is the core execution path. Without it, F6 produces no test results.

**Acceptance Scenarios:**

1. **Given** a valid POST to `/runs/`, **When** the view creates the run document,
   **Then** `f6.run_smoke` is dispatched on queue `test_frontend` with the `run_id`,
   and the response is 202 with `status=queued`.
2. **Given** `f6_worker` picks up the task, **When** the task starts, **Then** the run
   is immediately updated to `status=running` and `started_at` is set.
3. **Given** the runner exits 0, **When** the task reads `result.json`, **Then** the
   run is updated to `status=completed`, `error=null`, `pages` is a non-empty list,
   `finished_at` is set, and `exit_code=0`.
4. **Given** `GET /runs/<run_id>/`, **When** the run is `completed`, **Then** the
   response includes `status`, `pages`, `started_at`, `finished_at`, and `exit_code`.

### User Story 2 — Run transitions to environment_error on infrastructure failure (Priority: P1)

The runner container fails to start (image not found, Docker unreachable), exits with
code 70/124/137, or exits with code 2 (proxy unavailable). The run transitions to
`environment_error` with an appropriate `error.code`.

**Why P1**: Fail-closed behaviour is a charter requirement (§ 8). Silent failure is
not acceptable.

**Acceptance Scenarios:**

1. **Given** the runner container cannot start (e.g., socket proxy refuses), **When**
   `containers.create()` or `containers.start()` raises, **Then** the run is set to
   `environment_error` with `error.code=container_start_failed`.
2. **Given** the runner exits 70 (internal error), **When** the task reads the exit
   code, **Then** the run is set to `environment_error` with
   `error.code=runner_internal_error`.
3. **Given** the runner exits 124 (timeout) or the task-level wait times out, **When**
   the task handles the timeout, **Then** the run is set to `environment_error` with
   `error.code=runner_timeout`.
4. **Given** the runner exits 137 (OOM kill), **When** `container.attrs["State"]["OOMKilled"]`
   is true, **Then** the run is set to `environment_error` with `error.code=runner_oom`.
5. **Given** the runner exits 2 (proxy config error), **When** the task reads the exit
   code, **Then** the run is set to `environment_error` with `error.code=proxy_unavailable`.
6. **Given** `result.json` is missing or unreadable after the container exits 0, **When**
   the task cannot parse the archive, **Then** the run is set to `environment_error`
   with `error.code=missing_result`.
7. **In all error cases**, cleanup (container remove + volume remove) must execute in
   the `finally` block regardless of which step raised.

### User Story 3 — Run transitions to completed_with_issues when runner blocks (Priority: P1)

The runner exits 3 (URL blocked by L2 guard) or 4 (root unreachable / non-HTML).
The run transitions to `completed_with_issues`.

**Why P1**: These are expected outcomes for restricted or broken target URLs; they must
be surfaced to the user, not silently swallowed.

**Acceptance Scenarios:**

1. **Given** the runner exits 3 (blocked_by_guard), **When** the task reads exit code,
   **Then** `status=completed_with_issues` and `error.code=blocked_by_guard`.
2. **Given** the runner exits 4 (root unreachable), **When** the task reads exit code,
   **Then** `status=completed_with_issues` and `error.code=root_unreachable`.

### User Story 4 — Expired runner containers are reaped (Priority: P2)

A runner container whose `f6.runner.expires` TTL has passed is removed by the
`f6.reap_expired` task, even if the originating task crashed before cleanup.

**Acceptance Scenarios:**

1. **Given** a runner container exists with an expired `f6.runner.expires` label,
   **When** `f6.reap_expired` runs, **Then** the container is removed.
2. **Given** no expired runner containers exist, **When** `f6.reap_expired` runs,
   **Then** no error is raised and no containers are removed.

### User Story 5 — Docker socket proxy restricts access (Priority: P2)

`f6_worker` can create/start/wait/remove containers and volumes but cannot exec,
build images, or access the Docker daemon at a privileged level.

**Acceptance Scenarios:**

1. **Given** `f6_socket_proxy` is running, **When** `docker exec f6_worker docker
   info` is run with `DOCKER_HOST=tcp://f6_socket_proxy:2375`, **Then** it succeeds.
2. **Given** `f6_socket_proxy` is running, **When** an attempt is made to call the
   `/exec` endpoint via the proxy, **Then** a 403 or connection-refused response is
   returned.

---

## 5. Edge Cases

- Task is retried by Celery after a worker crash: the run may be stuck in `running`.
  The task checks on startup if the run is already in a terminal status or `running`
  for more than `F6_RUNNER_TIMEOUT_SECONDS + 60` seconds and skips if so. This avoids
  double-execution.
- `f6_worker` starts before `f6_socket_proxy` is healthy: the `depends_on:
  condition: service_started` check in Compose prevents this for Compose-based
  deployments. The task retries on `docker.errors.DockerException`.
- The runner container's named volume `f6-out-<run_id>` already exists (from a
  previous crashed run): the task creates the volume with `get_or_create` semantics
  — `client.volumes.create()` returns the existing volume without error if it already
  exists (Docker API behaviour). The old data is overwritten by the new container.
- `result.json` is valid JSON but fails schema validation (e.g., missing `schema: 1`):
  the task treats this as `missing_result` and sets `environment_error`.
- Runner exits 0 but `result.json` has `blocked=true`: treated as `completed_with_issues`
  with `error.code=blocked_by_guard`.
- `crawl_depth` in `configuration` is not `0` or `1`: clamped to `0`.
- `max_pages` in `configuration` is not an integer or is outside 1–10: clamped to `1`.
- `F6_RUNNER_TIMEOUT_SECONDS` is unset or not a positive integer: `docker_runner.py`
  defaults to `180` and logs a warning.
- The `f6_egress_proxy` container is down when the runner starts: the runner exits 2
  (`proxy_unavailable`); the task sets `environment_error`.
- Mongo is unavailable when the task tries to write the terminal status: the task
  raises, Celery will retry (default: 3 retries with exponential back-off). The
  container and volume are cleaned up in the `finally` block regardless.
- `F6_WORKER_BROKER_URL` is unset in `ai_web`: the view falls back to the main
  `CELERY_BROKER_URL` (DB 0) for dispatch. The task is routed to `test_frontend`
  regardless; `f6_worker` will pick it up from DB 1 only if the broker matches. Gate
  B documents the exact required configuration; Gate C verifies it.
- An unknown exit code is treated as `environment_error` with
  `error.code=runner_internal_error`.

---

## 6. Requirements *(mandatory)*

### Functional Requirements — `docker_runner.py`

- **FR-001**: `Ai_project/core_ai/services/frontend_testing/docker_runner.py` MUST be
  the only F6 file that imports the `docker` package. All Docker SDK calls MUST be
  encapsulated in this module.

- **FR-002**: `docker_runner.py` MUST expose a `F6DockerRunner` class with an
  `__init__(self, docker_client=None)` constructor. When `docker_client` is `None`,
  it MUST call `docker.DockerClient(base_url=os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock"))`.

- **FR-003**: `F6DockerRunner.run(run_spec: dict) -> RunResult` MUST:
  a. Create a named Docker volume `f6-out-<run_id>` labelled `atdg.f6=1` and
     `f6.run_id=<run_id>`.
  b. Create the runner container with the arguments in § 7 `RunnerContainerSpec`.
  c. Start the container.
  d. Call `container.wait(timeout=timeout_s + 15)` to block until exit.
  e. On timeout exception: call `container.kill()`; set `exit_code=124`.
  f. After `container.wait()` returns: call `container.reload()` and check
     `container.attrs["State"]["OOMKilled"]`; if true, override `exit_code=137`.
  g. Read `result.json` via `container.get_archive("/out/result.json")`.
  h. Remove the container with `container.remove(force=True)`.
  i. Remove the volume with `client.volumes.get("f6-out-<run_id>").remove(force=True)`.
  j. Steps h and i MUST execute in a `finally` block.
  k. Return a `RunResult` dataclass (see § 7).

- **FR-004**: `F6DockerRunner.reap_expired() -> int` MUST list all containers with
  label `atdg.f6=1` and label key `f6.runner.expires`, compare the integer label value
  to `time.time()`, and call `container.remove(force=True)` for all expired containers.
  It MUST return the count of containers removed. It MUST NOT raise on individual
  remove failures (log and continue).

- **FR-005**: `docker_runner.py` MUST NOT import from `services/test_generation/**`,
  `models/testgen.py`, or any Feature 1 module.

### Functional Requirements — `statuses.py`

- **FR-006**: `Ai_project/core_ai/services/frontend_testing/statuses.py` MUST have
  `ENVIRONMENT_ERROR = "environment_error"` added to `RunStatus`, immediately after
  the existing `FAILED = "failed"` constant.

### Functional Requirements — `frontend_tasks.py`

- **FR-007**: `Ai_project/core_ai/celery_tasks/frontend_tasks.py` MUST implement
  `f6.run_smoke` as a `@shared_task(name="f6.run_smoke", queue="test_frontend")`.

- **FR-008**: The `f6.run_smoke` task MUST, in order:
  1. Load the run document from `get_run_repo()`. If not found or already in a
     terminal status, return early without error.
  2. If the run is already `running` and `started_at` is older than
     `F6_RUNNER_TIMEOUT_SECONDS + 60` seconds, skip execution (duplicate-run guard).
  3. Call `repo.update(run_id, {"status": RUNNING, "started_at": utcnow()})`.
  4. Build `F6_RUN_SPEC_B64` from run fields (OQ-2: extract-with-defaults).
  5. Call `F6DockerRunner().run(run_spec)`.
  6. Map the `RunResult` to a terminal `RunStatus` and `error` dict (see § 7 exit-code table).
  7. Call `repo.update(run_id, {<terminal fields>})`.
  8. The `F6DockerRunner().run()` call and status update MUST be wrapped so that a
     Mongo write failure (step 7) does not prevent container/volume cleanup (which
     happens inside `run()` in a `finally` block).

- **FR-009**: `frontend_tasks.py` MUST implement `f6.reap_expired` as:
  `@shared_task(name="f6.reap_expired", queue="test_frontend", ignore_result=True)`.
  It MUST call `F6DockerRunner().reap_expired()` and MUST be scheduled on `worker_ready`
  to run every 300 seconds (following the Feature 1 `reap_expired_sandboxes` pattern).

- **FR-010**: The `f6.run_smoke` task MUST accept a `max_retries=3` and
  `default_retry_delay=30` to handle transient Mongo failures on the status-update
  write (step 7). Container cleanup MUST NOT be retried.

### Functional Requirements — `frontend_test_views.py`

- **FR-011**: `CreateRunView.post()` MUST dispatch `f6.run_smoke` after `repo.create()`
  succeeds by calling:
  ```python
  from celery import current_app
  current_app.send_task(
      "f6.run_smoke",
      args=[created["run_id"]],
      queue="test_frontend",
      connection=_f6_broker_connection(),
  )
  ```
  where `_f6_broker_connection()` returns a Kombu connection to `F6_WORKER_BROKER_URL`.

- **FR-012**: If the task dispatch fails (Kombu/Redis connection error), the run
  document MUST remain in `queued` status (not removed) and the view MUST return 503
  `service_unavailable` with `error.code=task_dispatch_failed`.

### Functional Requirements — `settings.py` (additive)

- **FR-013**: `settings.py` MUST include the following inside a clearly marked
  `# --- F6 Spec 04: executor worker ---` block:
  ```python
  F6_RUNNER_IMAGE = os.environ.get('F6_RUNNER_IMAGE', 'atdg-f6-runner:1')
  F6_RUNNER_TIMEOUT_SECONDS = int(os.environ.get('F6_RUNNER_TIMEOUT_SECONDS', '180'))
  F6_WORKER_BROKER_URL = os.environ.get('F6_WORKER_BROKER_URL', 'redis://localhost:6379/1')
  F6_WORKER_RESULT_BACKEND = os.environ.get('F6_WORKER_RESULT_BACKEND', 'redis://localhost:6379/1')
  CELERY_TASK_ROUTES.update({'f6.run_smoke': {'queue': 'test_frontend'}})
  ```

### Functional Requirements — `docker-compose.yml` (additive)

- **FR-014**: A `f6_socket_proxy` service MUST be added inside the F6 Spec 04 block:
  `image: tecnativa/docker-socket-proxy:latest`, `container_name: f6_socket_proxy`,
  `networks: [f6_control]`, `volumes: [/var/run/docker.sock:/var/run/docker.sock:ro]`,
  `environment: [CONTAINERS=1, VOLUMES=1, PING=1, INFO=1]`, `restart: unless-stopped`,
  `labels: {atdg.f6: "1"}`.

- **FR-015**: A `f6_worker` service MUST be added inside the F6 Spec 04 block with:
  `build: Ai_project/`, `container_name: f6_worker`,
  `command: celery -A Ai_project.celery_app worker -Q test_frontend --concurrency 1 -n f6worker@%h -l INFO`,
  `networks: [upm_network, f6_control]` (NOT `f6_runner`),
  environment including `CELERY_BROKER_URL=redis://ai_redis:6379/1`,
  `CELERY_RESULT_BACKEND=redis://ai_redis:6379/1`,
  `DOCKER_HOST=tcp://f6_socket_proxy:2375`,
  `F6_RUNNER_IMAGE`, `F6_RUNNER_TIMEOUT_SECONDS`, `F6_EGRESS_PROXY`,
  `depends_on: [f6_socket_proxy, f6_egress_proxy, redis, mongodb]`.

- **FR-016**: Runner containers launched by `f6_worker` MUST use `--network f6_runner`.
  This is enforced in `docker_runner.py` as a hardcoded value, not an env var.

- **FR-017**: Runner containers MUST NOT be attached to `upm_network` or `f6_control`.

### Functional Requirements — `celery_tasks/__init__.py` (additive)

- **FR-018**: `celery_tasks/__init__.py` MUST include the following inside a clearly
  marked `# --- F6 Spec 04: executor worker ---` block:
  ```python
  from .frontend_tasks import run_smoke as f6_run_smoke, reap_expired_runners
  ```
  and add both to `__all__`.

---

## 7. Key Entities

### `RunnerContainerSpec`

The exact Docker container creation arguments for every runner container launched by
`F6DockerRunner.run()`. All fields are fixed except `run_id` and `run_spec_b64`.

| Field | Value |
|---|---|
| `name` | `f6-run-<run_id>` |
| `image` | `settings.F6_RUNNER_IMAGE` (default `atdg-f6-runner:1`) |
| `network` | `f6_runner` (hardcoded; FR-016) |
| `read_only` | `True` |
| `tmpfs` | `{"/tmp": "rw,nosuid,nodev,size=128m"}` |
| `cap_drop` | `["ALL"]` |
| `security_opt` | `["no-new-privileges"]` |
| `pids_limit` | `256` |
| `mem_limit` | `1g` |
| `memswap_limit` | `1g` |
| `nano_cpus` | `1_000_000_000` (1 CPU) |
| `shm_size` | `512m` |
| `volumes` | `{"f6-out-<run_id>": {"bind": "/out", "mode": "rw"}}` |
| `environment` | `{"F6_RUN_SPEC_B64": <b64>, "F6_EGRESS_PROXY": "http://f6_egress_proxy:3128"}` |
| `labels` | `{"atdg.f6": "1", "f6.run_id": run_id, "f6.runner.expires": str(int(time.time()) + timeout_s + 600)}` |
| `detach` | `True` |

### `RunResult` (dataclass)

Returned by `F6DockerRunner.run()`. Not persisted; used only within the task.

| Field | Type | Description |
|---|---|---|
| `run_id` | str | The run identifier. |
| `started` | bool | `True` if the container started; `False` if `create/start` raised. |
| `exit_code` | int \| None | Container exit code; `None` if not started or unreadable. |
| `result_json` | dict \| None | Parsed `/out/result.json`; `None` if unreadable or absent. |
| `start_error` | str \| None | Error message if `started=False`. |
| `timed_out` | bool | `True` if `container.wait()` raised a timeout. |
| `oom_killed` | bool | `True` if `container.attrs["State"]["OOMKilled"]` is true. |
| `duration_s` | float | Elapsed seconds from container start to cleanup. |

### Exit-Code to `RunStatus` Mapping

| Exit code | Condition | `RunStatus` | `error.code` |
|---|---|---|---|
| `0` and `result_json.blocked=false` and `result_json.error=null` | Success | `completed` | `null` |
| `0` and `result_json.blocked=true` | Guard block | `completed_with_issues` | `blocked_by_guard` |
| `0` and `result_json.error` present | Runner-reported error | `completed_with_issues` | from `result_json.error.code` |
| `2` | Proxy config / spec error | `environment_error` | `proxy_unavailable` |
| `3` | Blocked by L2 guard | `completed_with_issues` | `blocked_by_guard` |
| `4` | Root unreachable / non-HTML | `completed_with_issues` | `root_unreachable` |
| `70` | Runner internal crash | `environment_error` | `runner_internal_error` |
| `124` or `timed_out=True` | Timeout | `environment_error` | `runner_timeout` |
| `137` or `oom_killed=True` | OOM kill | `environment_error` | `runner_oom` |
| `started=False` | Container start failure | `environment_error` | `container_start_failed` |
| `result_json=None` after exit 0 | Missing result | `environment_error` | `missing_result` |
| Any other code | Unexpected | `environment_error` | `runner_internal_error` |

### Terminal Run Document Fields (written by `f6.run_smoke`)

| Field | Type | Rule |
|---|---|---|
| `status` | string | One of the terminal `RunStatus` values. |
| `error` | dict \| null | `{"code": str, "message": str, "details": dict}` or `null`. |
| `started_at` | ISO-8601 string | Set when task transitions run to `running`. |
| `finished_at` | ISO-8601 string | Set when terminal status is written. |
| `pages` | list | From `result_json["pages"]`; empty list if unavailable. |
| `exit_code` | int \| null | Container exit code; `null` if not started. |
| `blocked` | bool | From `result_json["blocked"]`; `false` if unavailable. |

### Redis Broker Configuration

| Component | `CELERY_BROKER_URL` | Purpose |
|---|---|---|
| `ai_web` | `redis://ai_redis:6379/0` | Dispatches Feature 1 tasks (unchanged) |
| `celery_worker` | `redis://ai_redis:6379/0` | Consumes Feature 1 queues (unchanged) |
| `f6_worker` | `redis://ai_redis:6379/1` | Produces + consumes `test_frontend` queue |
| `ai_web` → F6 task dispatch | Uses `F6_WORKER_BROKER_URL=redis://ai_redis:6379/1` | Pushes to `test_frontend` on DB 1 via a dedicated connection |

`ai_web` does **not** change its main broker URL. The `CreateRunView` creates a
temporary Kombu connection to `F6_WORKER_BROKER_URL` only for dispatching F6 tasks.
Feature 1 traffic is unaffected.

---

## 8. Success Criteria *(mandatory)*

- **SC-001**: `POST /runs/` returns 202 and the run_id; `docker logs f6_worker` shows
  the task picked up; `GET /runs/<run_id>/` eventually returns `status=completed`
  (or a terminal status) with a populated `pages` array for a valid public target.

- **SC-002**: After the run completes, `docker ps -a --filter label=atdg.f6=1` shows no
  lingering `f6-run-*` containers; `docker volume ls --filter label=atdg.f6=1` shows
  no lingering `f6-out-*` volumes.

- **SC-003**: `docker exec f6_worker env | grep DOCKER_HOST` shows
  `DOCKER_HOST=tcp://f6_socket_proxy:2375`; the Docker client in `f6_worker` connects
  through `f6_socket_proxy` only.

- **SC-004**: `f6_worker` container's network attachment is `upm_network` and
  `f6_control` only. `docker inspect f6_worker` shows no `f6_runner` network entry.

- **SC-005**: Runner containers have `network=f6_runner` only. They are not attached
  to `upm_network` or `f6_control`.

- **SC-006**: A run against a URL that the proxy blocks (resolved to a private IP)
  returns `status=completed_with_issues` with `error.code=blocked_by_guard`.

- **SC-007**: A run where the socket proxy is stopped returns `status=environment_error`
  with `error.code=container_start_failed`; cleanup is complete.

- **SC-008**: `redis-cli -n 0 LLEN test_frontend` returns 0 (F6 queue is not on DB 0);
  `redis-cli -n 1 LLEN test_frontend` returns 0 after all runs complete (task was consumed).

- **SC-009**: After the additive compose changes, all existing services on `upm_network`
  are unaffected; `docker compose config` exits 0.

---

## 9. Assumptions

- `atdg-f6-runner:1` image is present on the Docker host (built in Spec 02/03).
- `f6_egress_proxy` is running and healthy before `f6_worker` starts (enforced by
  `depends_on` in Compose).
- `tecnativa/docker-socket-proxy:latest` is pullable from Docker Hub.
- The `docker` Python SDK (`docker>=7.0`) is in `Ai_project/requirements.txt`.
- Celery's `send_task()` with an explicit `connection` kwarg supports Kombu connections
  targeting a different Redis DB than the main broker.
- `container.get_archive()` on a stopped container returns a tar stream that can be
  unpacked to read `result.json` without requiring the volume to be mounted.

---

## 10. Implementation Notes (non-normative)

- `_f6_broker_connection()` in `frontend_test_views.py` can be a one-liner:
  `return kombu.Connection(settings.F6_WORKER_BROKER_URL)`. Kombu is already a
  Celery transitive dependency.
- The `container.get_archive("/out/result.json")` call returns a tuple
  `(generator, stat)`. The generator yields bytes; they must be concatenated and
  unpacked as a tar archive in memory before JSON-parsing.
- The `f6.run_smoke` task should use `bind=True` for Celery self-reference if retries
  are needed: `@shared_task(bind=True, name="f6.run_smoke", ...)`.
- `F6DockerRunner` can be a thin class or a module-level function set; the class form
  is preferred so the Docker client is injectable for tests.
- All comment markers for shared-file additions:
  `# ── F6 Spec 04: start ──` / `# ── F6 Spec 04: end ──` for `docker-compose.yml`;
  `# --- F6 Spec 04: executor worker ---` for `settings.py` and `__init__.py`.

---

**Status**: Gate B complete — consistency check passed 2026-12-04. Awaiting Gate B approval.

## Accepted Review Decision

Gate B complete — awaiting explicit approval before Gate C implementation.
