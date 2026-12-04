# Tasks — F6 Spec 04 Executor Worker and Container Lifecycle

**Status** — Gate B complete 2026-12-04. All checkboxes unchecked; no implementation authorized until Gate B is approved.

Use [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), and [data-model.md](data-model.md).

---

## Phase 1: `RunStatus` and `docker_runner.py` Scaffold

**Purpose**: Add `ENVIRONMENT_ERROR` to `RunStatus` and create the `docker_runner.py`
skeleton. No shared files touched, no task logic yet. No dependencies.

- [ ] T001 [P] Add `ENVIRONMENT_ERROR = "environment_error"` to `RunStatus` in
  `Ai_project/core_ai/services/frontend_testing/statuses.py`, immediately after
  `FAILED = "failed"`. Update `__all__` in `services/frontend_testing/__init__.py`
  to export it. No other change. (FR-006)

- [ ] T002 [P] Create `Ai_project/core_ai/services/frontend_testing/docker_runner.py`:
  module docstring, all imports (`dataclasses`, `io`, `json`, `logging`, `os`, `tarfile`,
  `time`; `docker` is the only third-party import), `RunResult` dataclass with all
  fields from `data-model.md`, and a stub `F6DockerRunner` class with
  `__init__(self, docker_client=None)` that stores `self._client = docker_client`.
  No method implementations yet. Add module-level logger. (FR-001, FR-002)

- [ ] T003 [P] Create stub `Ai_project/core_ai/tests/frontend_testing/test_executor.py`:
  imports, `pytest` fixtures, and class/function stubs for all Phase 2–3 tests.
  No test logic yet; ensures the file is importable. (T013+ prerequisite)

**Checkpoint**: `docker_runner.py` is importable; `RunStatus.ENVIRONMENT_ERROR` is accessible.

---

## Phase 2: `F6DockerRunner` Core — Volume, Container, Result, Cleanup (FR-002–FR-005) 🎯 MVP

**Purpose**: Implement `F6DockerRunner.run()` and `reap_expired()`. This is the heart
of Spec 04; all task logic depends on a working runner.

**Goal**: A runner that creates a named volume, launches `atdg-f6-runner:1` on
`f6_runner` with `F6_EGRESS_PROXY`, reads `/out/result.json`, and cleans up.

- [ ] T004 [P] [US1] Implement `F6DockerRunner.client` property in `docker_runner.py`:
  lazy instantiation via `docker.DockerClient(base_url=os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock"))`.
  Return `self._client` if already set. (FR-002)

- [ ] T005 [P] [US1] Implement `_read_result_json(container) -> dict | None` module-level
  helper in `docker_runner.py`: call `container.get_archive("/out/result.json")`,
  concatenate generator bytes, unpack tar in memory, JSON-parse and return; return
  `None` on any exception (see plan.md § Result Collection). (FR-003g)

- [ ] T006 [P] [US1] Implement `F6DockerRunner.run(run_spec: dict) -> RunResult` in
  `docker_runner.py`. Full flow per FR-003 and plan.md § Flow Description steps 12–20:
  - Create named volume `f6-out-<run_id>` with labels `atdg.f6=1`, `f6.run_id=<run_id>`.
  - Build `RunnerContainerSpec` arguments exactly as in `data-model.md`.
  - `client.containers.create(...)` and `container.start()`.
  - `container.wait(timeout=timeout_s+15)` — capture `StatusCode`.
  - On timeout exception: `container.kill()`, set `timed_out=True`, `exit_code=124`.
  - `container.reload()` → check `OOMKilled`.
  - Call `_read_result_json(container)`.
  - `finally`: `container.remove(force=True)`, then `client.volumes.get(...).remove(force=True)`;
    suppress exceptions in finally, log warnings.
  - Return populated `RunResult`.
  Container must NOT be on `upm_network` or `f6_control` — `network` hardcoded to `f6_runner`. (FR-003, FR-016, FR-017)

- [ ] T007 [P] [US4] Implement `F6DockerRunner.reap_expired() -> int` in `docker_runner.py`:
  list containers with label filter `atdg.f6=1`, check `f6.runner.expires` label value
  against `time.time()`, call `container.remove(force=True)` for expired ones, return count,
  log each removal. Never raise on individual failure. (FR-004)

- [ ] T008 [P] [US1] Add unit test in `test_executor.py` for `F6DockerRunner.run()` happy path:
  mock Docker client returning exit code 0 and a valid `result.json` tar archive. Assert
  `RunResult.started=True`, `exit_code=0`, `result_json` is a dict, volume created and
  removed, container created and removed.

- [ ] T009 [P] [US2] Add unit tests in `test_executor.py` for `run()` error paths:
  - Container start raises `docker.errors.APIError` → `RunResult(started=False, start_error=...)`.
  - `container.wait()` times out → `timed_out=True`, `exit_code=124`.
  - `container.attrs["State"]["OOMKilled"]` true → `oom_killed=True`, `exit_code=137`.
  - `get_archive` raises → `result_json=None`.
  - In all error cases: container and volume cleanup executes (mock `.remove()` called).

- [ ] T010 [US4] Add unit test in `test_executor.py` for `reap_expired()`:
  mock client returning two containers with expired labels and one not yet expired;
  assert two removes called, one not, return value = 2.

- [ ] T011 [P] Add unit tests in `test_executor.py` for `_read_result_json()`:
  valid tar with valid JSON → dict returned; tar with invalid JSON → None; empty tar → None;
  exception from `get_archive` → None.

- [ ] T012 [US1] Add unit test in `test_executor.py` asserting that the container
  created by `run()` has `network=f6_runner` in its creation args. Assert `upm_network`
  and `f6_control` are absent from the container spec. (FR-016, FR-017)

**Checkpoint**: `docker_runner.py` unit tests all pass. The runner module works
standalone with a mocked Docker client. ✅ (Gate C target)

---

## Phase 3: Status Module and Task Registration (FR-006–FR-010)

**Purpose**: Implement `frontend_tasks.py` with both tasks, the `worker_ready`
scheduler, and the `RunResult`-to-`RunStatus` mapping.

- [ ] T013 [P] [US1] Implement `f6.run_smoke` task body in
  `Ai_project/core_ai/celery_tasks/frontend_tasks.py`:
  - Remove placeholder comment.
  - Import `F6DockerRunner` from `docker_runner`, `get_run_repo`, `RunStatus` from
    `services/frontend_testing`.
  - `@shared_task(bind=True, name="f6.run_smoke", queue="test_frontend", max_retries=3,
    default_retry_delay=30)`.
  - Implement load/guard/running/build-spec/run/map/update flow per FR-008 and
    plan.md § Flow steps 6–22.
  - Use the exit-code table in `data-model.md` for the `RunResult`-to-status mapping.
  (FR-007, FR-008, FR-010)

- [ ] T014 [P] [US1] Implement `_build_run_spec(run: dict) -> str` helper in
  `frontend_tasks.py`: extract `crawl_depth` (default 0, clamp 0–1), `max_pages`
  (default 1, clamp 1–10), `timeouts` (default `{"navigation_ms": 30000, "total_ms": 150000}`),
  `user_agent` (default `"ATDG-FrontendTester/1.0"`) from `run["configuration"]`.
  Encode the spec dict as strict Base64 UTF-8 JSON. (OQ-2, FR-008 step 4)

- [ ] T015 [P] [US1] Implement `_map_result(run_result: RunResult) -> tuple[str, dict | None]`
  helper in `frontend_tasks.py`: return `(RunStatus value, error dict or None)` using
  the full exit-code table in `data-model.md`. (FR-008 step 6)

- [ ] T016 [P] [US4] Implement `f6.reap_expired` task in `frontend_tasks.py`:
  `@shared_task(name="f6.reap_expired", queue="test_frontend", ignore_result=True)`,
  calls `F6DockerRunner().reap_expired()`. (FR-009)

- [ ] T017 [P] [US4] Add `worker_ready` signal handler in `frontend_tasks.py` to
  schedule `f6.reap_expired` every 300 seconds if the worker is consuming
  `test_frontend` queue — following the `reap_expired_sandboxes` pattern in
  `testgen_tasks.py`. (FR-009)

- [ ] T018 [P] [US1] Add unit tests in `test_executor.py` for `_build_run_spec()`:
  valid config → correct JSON fields; `crawl_depth` out of range → clamped to 0;
  `max_pages` out of range → clamped to 1; missing config keys → safe defaults applied.

- [ ] T019 [P] [US1] [US2] Add unit tests in `test_executor.py` for `_map_result()`:
  all exit codes in the mapping table (exit 0 clean, exit 0 blocked, exit 2, 3, 4, 70,
  124, 137), `started=False`, `result_json=None` after exit 0. Assert correct status
  and error.code for each case. (13 test cases minimum)

- [ ] T020 [US1] Add unit test in `test_executor.py` for `f6.run_smoke` task:
  mock `get_run_repo()` returning a `queued` run; mock `F6DockerRunner.run()` returning
  exit 0 + valid result_json; assert `repo.update()` called twice (once with `running`,
  once with `completed`). (FR-008)

- [ ] T021 [US2] Add unit test for the duplicate-run guard: run is already in `running`
  with `started_at` more than `F6_RUNNER_TIMEOUT_SECONDS + 60` seconds ago; assert task
  returns early without calling `F6DockerRunner.run()`. (FR-008 step 2)

- [ ] T022 [US2] Add unit test for task early-exit when run is in a terminal status:
  mock run with `status=completed`; assert no Docker calls made.

**Checkpoint**: All task unit tests pass. `f6.run_smoke` and `f6.reap_expired` are
registered as Celery tasks. ✅ (Gate C target)

---

## Phase 4: View Dispatch and Additive Shared-File Edits (FR-011–FR-018)

**Purpose**: Wire the task dispatch in the view, add settings, compose services, and
`__init__.py` import. All shared-file edits are additive only.

- [ ] T023 [P] [US1] Add `_f6_broker_connection()` helper and task dispatch to
  `Ai_project/core_ai/views/frontend_test_views.py`:
  - Add `import kombu` and `from celery import current_app` at the top of the F6 import
    block (additive).
  - Add `_f6_broker_connection()` function: `return kombu.Connection(settings.F6_WORKER_BROKER_URL)`.
  - After `created = get_run_repo().create(run)`, add:
    ```python
    try:
        current_app.send_task(
            "f6.run_smoke",
            args=[created["run_id"]],
            queue="test_frontend",
            connection=_f6_broker_connection(),
        )
    except Exception as exc:
        logger.error("[F6] Task dispatch failed: %s", exc)
        raise service_unavailable("Task queue unavailable. Try again shortly.")
    ```
  No existing code is removed or reordered. (FR-011, FR-012)

- [ ] T024 [P] [US5] Add `F6_RUNNER_IMAGE`, `F6_RUNNER_TIMEOUT_SECONDS`,
  `F6_WORKER_BROKER_URL`, `F6_WORKER_RESULT_BACKEND`, and
  `CELERY_TASK_ROUTES.update({'f6.run_smoke': {'queue': 'test_frontend'}})` to
  `Ai_project/Ai_project/settings.py` inside a clearly marked
  `# --- F6 Spec 04: executor worker ---` block, after the F6 Spec 03 block.
  Verify `CELERY_TASK_ROUTES` is a dict (not a string) before the `.update()` call.
  No existing line is modified. (FR-013)

- [ ] T025 [P] [US5] Add `f6_socket_proxy` service and `f6_worker` service to
  `docker-compose.yml` inside `# ── F6 Spec 04: start ──` / `# ── F6 Spec 04: end ──`
  markers, appended after the F6 Spec 03 service end marker.
  `f6_socket_proxy`: fields per `data-model.md § Compose Service Fields`.
  `f6_worker`: fields per `data-model.md § Compose Service Fields`.
  Verify `f6_worker` is NOT on `f6_runner`. No existing line modified. (FR-014, FR-015)

- [ ] T026 [P] [US5] Add additive import block to
  `Ai_project/core_ai/celery_tasks/__init__.py` inside a clearly marked
  `# --- F6 Spec 04: executor worker ---` block:
  ```python
  from .frontend_tasks import run_smoke as f6_run_smoke, reap_expired_runners
  ```
  Add both names to `__all__`. No existing line modified. (FR-018)

- [ ] T027 [US5] Run `docker compose config --quiet` and verify exit 0. Confirm no
  pre-existing service, network, or volume definition is changed. Record the diff
  output in a task log comment.

- [ ] T028 Add boundary assertion to
  `Ai_project/core_ai/tests/frontend_testing/test_boundaries.py` (additive):
  assert that only `docker_runner.py` imports `docker`; assert that no other F6
  file (services, tasks, views) contains `import docker` or `from docker`. (FR-001,
  FR-005)

**Checkpoint**: `docker compose config` valid. Settings importable. Task registered
in `__init__.py`. Boundary assertion added. ✅ (Gate C target)

---

## Phase 5: Integration and Container Acceptance (US1–US5)

**Purpose**: Prove SC-001 through SC-009 with real Docker evidence.

- [ ] T029 [P] [US1] Pull `tecnativa/docker-socket-proxy:latest`; run
  `docker compose up --build f6_socket_proxy f6_worker`; verify both reach
  `running` state.

- [ ] T030 [P] [US5] `docker inspect f6_worker` → verify networks are `upm_network`
  and `f6_control` only (SC-004). `docker exec f6_worker env | grep DOCKER_HOST` →
  verify `tcp://f6_socket_proxy:2375` (SC-003).

- [ ] T031 [P] [US1] End-to-end run: `POST /api/f6/projects/<uuid>/runs/` with valid
  token and `target_url=https://example.com` → 202. Poll `GET /runs/<run_id>/` until
  terminal; assert `status=completed`, `pages` non-empty, `error=null` (SC-001).

- [ ] T032 [P] [US1] After run: `docker ps -a --filter label=atdg.f6=1` → no `f6-run-*`
  containers (SC-002). `docker volume ls --filter label=atdg.f6=1` → no `f6-out-*`
  volumes (SC-002).

- [ ] T033 [P] [US3] Run against a URL that resolves to a blocked private IP (use a
  domain that maps to `10.x.x.x` via `/etc/hosts` override in the runner container, or
  test with a real target that returns blocked status) → assert
  `status=completed_with_issues` (SC-006).

- [ ] T034 [P] [US2] Stop `f6_socket_proxy`, trigger a run → assert `status=environment_error`,
  `error.code=container_start_failed`; restart proxy (SC-007).

- [ ] T035 [P] Redis DB isolation: `redis-cli -n 0 LLEN test_frontend` = 0;
  `redis-cli -n 1 LLEN test_frontend` = 0 after all runs complete. `redis-cli -n 0`
  Feature 1 queues unaffected (SC-008).

- [ ] T036 [US5] `docker compose up` with all services; verify SC-009: existing services
  (`ai_web`, `celery_worker`, `testgen_sandbox_worker`, `redis`, `mongodb`, `api_gateway`,
  `web`) healthy on `upm_network`; `docker compose config` exits 0.

- [ ] T037 [US4] Trigger reaper: label a stopped container with expired
  `f6.runner.expires`; wait for reaper cycle; verify container removed.

**Checkpoint**: SC-001 through SC-009 all pass. ✅ (Gate C target)

---

## Phase 6: Polish and Gate C Artifact Preparation

- [ ] T038 [P] Run full test suite: `test_executor.py`, `test_boundaries.py`, and all
  existing F6 tests. Record passed/failed counts.

- [ ] T039 [P] Confirm `git diff HEAD -- Ai_project/core_ai/services/test_generation/`
  is empty (no Feature 1 file touched).

- [ ] T040 [P] Confirm `git diff HEAD -- UPM_Project/` is empty.

- [ ] T041 [P] Confirm `docker_runner.py` does not import from `services/test_generation/**`.
  Run `python -c "from core_ai.services.frontend_testing.docker_runner import F6DockerRunner"` and
  verify no `ImportError` and no Feature 1 module loaded.

- [ ] T042 [P] Confirm runner container spec in `docker_runner.py` does not contain
  `upm_network` or `f6_control`. Code review / grep: `grep -n "upm_network\|f6_control"
  Ai_project/core_ai/services/frontend_testing/docker_runner.py` → empty.

- [ ] T043 [P] Create `specs/009-f6-04-executor-worker/verification.md` with raw
  evidence: `POST /runs/` + polling output, `docker ps -a` output, `docker volume ls`
  output, `redis-cli -n 0/1 LLEN test_frontend` output, `docker inspect f6_worker`
  network section, `docker compose config` diff, test suite pass counts.

- [ ] T044 Update `specs/009-f6-04-executor-worker/tasks.md` status line to
  `Gate C verified` and mark all completed tasks after implementation evidence exists.
  Do not mark tasks complete before evidence.

---

## Dependencies & Execution Order

- Phase 1 has no dependencies; begin immediately after Gate B approval.
- Phase 2 depends only on Phase 1 (T001–T003).
- Phase 3 depends on Phase 2 (needs `RunResult` dataclass and `F6DockerRunner` interface).
- Phase 4 depends on Phase 3 (settings and compose need task name `f6.run_smoke` finalised;
  T023 needs `F6_WORKER_BROKER_URL` from T024).
- Phase 5 depends on Phases 2–4 all complete.
- Phase 6 depends on Phase 5.

## Parallel Opportunities

- T002 (docker_runner.py scaffold) and T003 (test file stub) can be developed together.
- T004–T007 (docker_runner.py methods) can be written in parallel.
- T008–T012 (docker_runner unit tests) can be written in parallel with T004–T007.
- T013–T017 (task implementation) can proceed in parallel with T025 (compose edits)
  once the task name and queue are finalised.
- T018–T022 (task unit tests) can be written in parallel with T013–T017.
- T029–T037 (container acceptance) can mostly run in any order after build succeeds.

## MVP Scope

MVP is Phases 1–3: `docker_runner.py` works with a mocked Docker client, `f6.run_smoke`
task logic is correct (all unit tests pass), and `RunStatus.ENVIRONMENT_ERROR` is defined.
Phase 4 (compose + settings) and Phase 5 (live Docker) are required for Gate C.
