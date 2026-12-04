# Implementation Plan: F6 Spec 04 — Executor Worker and Container Lifecycle

**Feature**: [Frozen specification](spec.md) | **Date**: 2026-12-04 | **Status**: Gate B draft

## Summary

Spec 04 is the execution engine for F6. It wires the gap between "run created in Mongo
(`queued`)" and "run result available in Mongo (`completed` / `completed_with_issues` /
`environment_error`)". The deliverables are:

1. `F6DockerRunner` — Docker SDK wrapper (`docker_runner.py`); only F6 file that imports `docker`.
2. `f6.run_smoke` Celery task (`frontend_tasks.py`) — full container lifecycle.
3. `f6.reap_expired` Celery task — container TTL cleanup.
4. `RunStatus.ENVIRONMENT_ERROR` addition (`statuses.py`).
5. Task dispatch from `CreateRunView.post()`.
6. Two new Compose services (`f6_socket_proxy`, `f6_worker`) in an additive block.
7. Additive settings and `__init__.py` additions.
8. Unit tests and boundary proofs.

## Technical Context

### Broker Isolation (OQ-4)

`f6_worker` uses Redis DB 1 as both its broker and result backend:
- `CELERY_BROKER_URL=redis://ai_redis:6379/1`
- `CELERY_RESULT_BACKEND=redis://ai_redis:6379/1`

`ai_web` keeps its main broker on DB 0. The view dispatches F6 tasks via a temporary
Kombu connection to `F6_WORKER_BROKER_URL=redis://ai_redis:6379/1`:

```python
import kombu
from django.conf import settings
from celery import current_app

def _f6_broker_connection():
    return kombu.Connection(settings.F6_WORKER_BROKER_URL)

# In CreateRunView.post():
current_app.send_task(
    "f6.run_smoke",
    args=[created["run_id"]],
    queue="test_frontend",
    connection=_f6_broker_connection(),
)
```

This keeps Feature 1 traffic on DB 0 and F6 traffic on DB 1 with no cross-contamination.
Celery's `send_task()` with an explicit `connection` kwarg directs the publish to the
supplied broker regardless of the app's main broker setting.

### Docker Socket Proxy

`f6_socket_proxy` holds the raw Docker socket. `f6_worker` talks to it via TCP at
`DOCKER_HOST=tcp://f6_socket_proxy:2375`. The Tecnativa proxy restricts access to:
`CONTAINERS=1`, `VOLUMES=1`, `PING=1`, `INFO=1`. All other verbs (`EXEC`, `BUILD`,
`NETWORKS`, etc.) default to `0`.

Both services are on `f6_control` only. `f6_worker` is also on `upm_network` for
Mongo/Redis access. Neither is on `f6_runner` — `f6_worker` launches runner containers
*onto* `f6_runner` via the Docker daemon; it has no direct data-plane path to them.

### Result Collection

After `container.wait()` returns, the task calls `container.get_archive("/out/result.json")`.
This returns a `(generator, stat)` tuple. The generator yields bytes; the task
concatenates them and unpacks the tar archive in memory to read `result.json`. This
avoids needing to mount the volume into another container.

```python
import io, tarfile, json

def _read_result_json(container):
    try:
        stream, _ = container.get_archive("/out/result.json")
        data = b"".join(stream)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            member = tar.next()
            if member is None:
                return None
            handle = tar.extractfile(member)
            if handle is None:
                return None
            return json.loads(handle.read().decode("utf-8"))
    except Exception:
        return None
```

### Concurrency and Idempotency

`f6_worker` runs with `--concurrency 1`: one task at a time. This keeps the state
machine simple — no two tasks can hold the same run simultaneously. The duplicate-run
guard in the task (FR-008 step 2) handles the rare case of a Celery retry after a
crash.

## Constitution Check

- **Charter § 4**: `f6_socket_proxy` and `f6_worker` are prefixed `f6_`, labelled
  `atdg.f6=1`, and use env vars `F6_*`. Task name `f6.run_smoke`, queue `test_frontend`.
  Redis DB 1, key prefix `f6:` (unchanged from Spec 01).
- **Charter § 5**: `docker-compose.yml`, `settings.py`, `celery_tasks/__init__.py` are
  shared files. All additions are strictly additive inside clearly marked F6 Spec 04
  blocks. No existing line is reformatted, reordered, or removed.
- **Charter § 6**: `docker_runner.py` does not import from Feature 1. The only allowed
  cross-spec imports remain through `upm_access.py`. `frontend_tasks.py` imports only
  from F6's own package.
- **Charter § 1**: No `start_cmd`, no arbitrary command execution. The runner image,
  network, and all env vars are fixed by the task — no user-controlled command injection.
- **Charter § 8**: Fail closed. If the socket proxy is unavailable, `containers.create()`
  raises; the task writes `environment_error` and cleans up.

## Project Structure

| Path | Change |
|---|---|
| `Ai_project/core_ai/services/frontend_testing/docker_runner.py` | New: `F6DockerRunner`, `RunResult` dataclass, `_read_result_json` |
| `Ai_project/core_ai/services/frontend_testing/statuses.py` | Add `ENVIRONMENT_ERROR` after `FAILED` |
| `Ai_project/core_ai/celery_tasks/frontend_tasks.py` | Replace placeholder with `f6.run_smoke` + `f6.reap_expired` |
| `Ai_project/core_ai/views/frontend_test_views.py` | Additive dispatch: `current_app.send_task(...)` after `repo.create()` |
| `Ai_project/core_ai/tests/frontend_testing/test_executor.py` | New: unit tests for `docker_runner.py` and `frontend_tasks.py` |
| `Ai_project/core_ai/tests/frontend_testing/test_boundaries.py` | Additive: docker_runner.py import boundary assertion |
| `docker-compose.yml` | Additive F6 Spec 04 block: `f6_socket_proxy` + `f6_worker` |
| `Ai_project/Ai_project/settings.py` | Additive F6 Spec 04 block: 5 new settings |
| `Ai_project/core_ai/celery_tasks/__init__.py` | Additive F6 Spec 04 block: import `f6_run_smoke`, `reap_expired_runners` |

## Flow Description

### Task enqueue (view layer)

1. `CreateRunView.post()` validates the request, creates the run document
   (`status=queued`).
2. Opens a Kombu connection to `F6_WORKER_BROKER_URL` (Redis DB 1).
3. Calls `current_app.send_task("f6.run_smoke", args=[run_id], queue="test_frontend", connection=...)`.
4. If dispatch raises, returns 503.
5. Otherwise returns 202.

### Task execution (`f6.run_smoke`)

6. Load run document. If terminal or missing: return early.
7. Duplicate-run guard: if `running` and `started_at` stale: return early.
8. `repo.update(run_id, {status: RUNNING, started_at: now})`.
9. Build `F6_RUN_SPEC_B64` from `run["target_url"]` and `run["configuration"]`.
10. Instantiate `F6DockerRunner()` (creates Docker client via `DOCKER_HOST`).
11. Call `runner.run({run_id, spec_b64, timeout_s})` — this encapsulates steps 12–21.
12. Create named volume `f6-out-<run_id>`.
13. `containers.create(...)` with `RunnerContainerSpec`.
14. `container.start()`.
15. `container.wait(timeout=timeout_s+15)` — blocks until exit.
16. On timeout exception: `container.kill()`, `timed_out=True`.
17. `container.reload()` → check `OOMKilled`.
18. `_read_result_json(container)` → parse `/out/result.json`.
19. **finally**: `container.remove(force=True)`, `volume.remove(force=True)`.
20. Return `RunResult`.
21. Task maps `RunResult` to `(status, error_dict)` using the exit-code table.
22. `repo.update(run_id, {status, error, finished_at, pages, exit_code, blocked})`.

### Reaper (`f6.reap_expired`)

23. List all containers with label `atdg.f6=1`.
24. For each with `f6.runner.expires < time.time()`: `container.remove(force=True)`.
25. Scheduled every 300 seconds via `worker_ready` signal.

## Group Work Breakdown (for tasks.md reference)

**Group A — `docker_runner.py`**  
`F6DockerRunner` class, `RunResult` dataclass, `_read_result_json`, `run()` method,
`reap_expired()` method. All Docker SDK calls here, nowhere else.

**Group B — `statuses.py`**  
Single-line addition: `ENVIRONMENT_ERROR = "environment_error"`.

**Group C — `frontend_tasks.py`**  
`f6.run_smoke` task body (run-spec construction, `F6DockerRunner.run()` call,
exit-code mapping, `repo.update()`), `f6.reap_expired` task, `worker_ready` scheduling.

**Group D — View dispatch**  
`_f6_broker_connection()` helper, `current_app.send_task(...)` dispatch line,
503 on dispatch failure.

**Group E — Compose + settings + __init__**  
`f6_socket_proxy` service, `f6_worker` service, settings F6 Spec 04 block,
`__init__.py` import addition.

**Group F — Tests**  
`test_executor.py`: unit tests for `docker_runner.py` (mocked Docker client),
task logic tests (mocked runner), boundary assertion.

## Acceptance Evidence (Gate C)

- Full end-to-end run via `POST /runs/` → `GET /runs/<run_id>/` returns `completed`.
- `docker ps -a --filter label=atdg.f6=1` empty after run.
- `docker volume ls --filter label=atdg.f6=1` empty after run.
- `redis-cli -n 0 LLEN test_frontend` = 0.
- `redis-cli -n 1 LLEN test_frontend` = 0 (all tasks consumed).
- SC-001 through SC-009 all pass.
- All `test_executor.py` unit tests pass.
- All `test_boundaries.py` assertions pass.
- Raw evidence in `verification.md`.
