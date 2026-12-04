# F6 Spec 04 Research — Executor Worker and Container Lifecycle

**Feature:** `f6_worker` Celery executor, Docker socket proxy, ephemeral runner lifecycle, status transitions  
**Folder:** `specs/009-f6-04-executor-worker`  
**Branch:** `feature/UI-testing`  
**Gate:** A — research only  
**Status:** Research complete. No Gate B artifacts, plans, or implementation work has been started.  
**Authoritative source:** `docs/f6/F6_CHARTER.md`. Charter Errata overrides all PDFs.

---

## 1. What Spec 04 Must Deliver

Spec 03 built the networking layer: `f6_egress_proxy`, `f6_runner` and `f6_control` Docker networks.
Runs created via the POST `/runs` API (`CreateRunView`) remain in `status=queued` forever — no task
is ever dispatched. Spec 04 closes that gap:

1. **`f6_worker` Celery worker** — a new Compose service consuming the `test_frontend` queue at
   concurrency 1. It is the only F6 component allowed to call the Docker daemon.

2. **`f6_socket_proxy` service** — a Tecnativa `docker-socket-proxy` (or equivalent minimal HTTP
   proxy) that sits between `f6_worker` and the Docker socket. `f6_worker` talks to this proxy via
   `DOCKER_HOST`; it never sees `/var/run/docker.sock` directly.

3. **`f6.run_smoke` Celery task** (`frontend_tasks.py`) — the task that:
   - Transitions the run from `queued → running` in Mongo.
   - Launches an ephemeral runner container (`atdg-f6-runner:1`) on `f6_runner` with
     `F6_EGRESS_PROXY=http://f6_egress_proxy:3128`.
   - Waits for the container to exit (with timeout).
   - Reads `/out/result.json` from a named Docker volume.
   - Maps the runner's exit code and `result.json` content to a terminal status.
   - Writes the final status and summary fields to Mongo.
   - Removes the container and named output volume.

4. **Task registration** — `frontend_tasks.py` wired into `celery_tasks/__init__.py` (additive
   import) and `CELERY_TASK_ROUTES` in `settings.py` routing `f6.run_smoke` to `test_frontend`.

5. **Status transition wiring** — `CreateRunView.post()` dispatches `f6.run_smoke.delay(run_id)`
   after the run document is created.

6. **`F6_RUNNER_TIMEOUT_SECONDS` and `F6_RUNNER_IMAGE` settings** in `settings.py` (F6 block).

Spec 04 does **not** implement GridFS artifact storage (Spec 05), new API routes beyond the
task-dispatch hook in `CreateRunView`, or any hardening (Spec 06).

---

## 2. Current State — Confirmed Facts

### 2.1 Celery Application

**File:** `Ai_project/Ai_project/celery_app.py`

```python
app = Celery('Ai_project')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()
```

`app.autodiscover_tasks()` scans all installed apps. Because `CELERY_TASK_ROUTES` is in `settings.py`,
routing the `f6.run_smoke` task to `test_frontend` requires only an additive entry in that dict.

### 2.2 Existing Task Registration Pattern

**File:** `Ai_project/core_ai/celery_tasks/__init__.py`

```python
from .analyze_task import analyze_code_file_task, reanalyze_code_file_task
from .exp_task import generate_ai_explanation_task
from .testgen_tasks import advance_job as testgen_advance_job
```

**File:** `Ai_project/core_ai/celery_tasks/frontend_tasks.py`

```python
# Placeholder for Spec 02: runner and worker tasks will be added here
```

This file exists but contains only a comment. Spec 04 must replace the comment with the
`f6.run_smoke` task implementation, then add an additive import to `__init__.py`.

### 2.3 `CELERY_TASK_ROUTES` — Current State

**File:** `Ai_project/Ai_project/settings.py` (line ~290):

```python
CELERY_TASK_ROUTES = {'core_ai.testgen.sandbox_pass': {'queue': 'test_sandbox'}}
```

This is a **shared file** (Charter § 5). Spec 04 must add `'f6.run_smoke': {'queue': 'test_frontend'}`
additively — not by reformatting or replacing the existing dict. The only valid approach is to
add a second key to this dict inside a clearly marked F6 block comment, or convert the assignment
to an update pattern. The simplest additive edit is:

```python
CELERY_TASK_ROUTES = {'core_ai.testgen.sandbox_pass': {'queue': 'test_sandbox'}}
# --- F6 Spec 04: task routing ---
CELERY_TASK_ROUTES['f6.run_smoke'] = {'queue': 'test_frontend'}
# --------------------------------
```

This is additive (no existing line removed), consistent with Charter § 5.

### 2.4 Run Status Constants — Current State

**File:** `Ai_project/core_ai/services/frontend_testing/statuses.py`

```python
class RunStatus:
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ISSUES = "completed_with_issues"
    FAILED = "failed"
    CANCELLED = "cancelled"
```

`ENVIRONMENT_ERROR` is not defined. The runner can exit with codes that indicate infrastructure
failure (exit 2 = proxy config error, exit 70 = internal runner crash, exit 137 = OOM/SIGKILL).
These do not map cleanly to `failed` (which implies test results exist).

**Open question OQ-1:** Should `ENVIRONMENT_ERROR = "environment_error"` be added to `RunStatus`
in Spec 04, or should exit codes 2/70/124/137 map to the existing `FAILED` status?

### 2.5 Docker Socket Access — Feature 1 Pattern

**File:** `Ai_project/core_ai/services/test_generation/sandbox/docker_executor.py`

Feature 1's `testgen_sandbox_worker` mounts the raw Docker socket:

```yaml
# docker-compose.yml (testgen_sandbox_worker)
volumes:
  - /var/run/docker.sock:/var/run/docker.sock
```

The `DockerSandboxExecutor` calls `docker.from_env()` which connects to this socket. There is
**no socket proxy** in the current codebase.

For F6, the charter and the Spec 04 scope instructions prohibit raw socket mounting on `f6_worker`.
F6 must use a **Docker socket proxy** (Tecnativa `docker-socket-proxy` or equivalent) so the
worker's Docker client talks to a filtered HTTP proxy rather than the raw UNIX socket.

### 2.6 Compose Network Topology (Post Spec 03)

| Service | Networks | Purpose |
|---|---|---|
| All existing services | `upm_network` | Unchanged |
| `f6_egress_proxy` | `f6_runner` | L3 proxy — public internet access |
| `f6_socket_proxy` (new) | `f6_control` | Filtered Docker socket access for `f6_worker` |
| `f6_worker` (new) | `upm_network`, `f6_control` | Celery consumer; calls socket proxy; dispatches runners |
| Ephemeral runner containers | `f6_runner` | Browser automation; internet via proxy |

`f6_runner` is `internal: false` (proxy needs outbound internet).  
`f6_control` is `internal: true` (control-plane only; no direct external egress).

The runner containers must NOT be attached to `upm_network` or `f6_control`.
`f6_worker` must NOT be attached to `f6_runner` directly — it launches runners onto `f6_runner`
through the Docker daemon, but it has no data-plane path to the runner.

### 2.7 F6 Run Document and Repo — Current State

**File:** `Ai_project/core_ai/services/frontend_testing/repo.py`

The repo's `update(run_id, fields)` method is already implemented:

```python
def update(self, run_id: str, fields: Dict) -> None:
    # Mongo: $set fields + updated_at; InMemory: direct update
```

Spec 04 will call `repo.update()` to transition statuses and write result fields.

**Current run document schema** (from `CreateRunView.post()`):

```python
{
    "project_id": str,
    "user_id": str,
    "target_url": str,
    "configuration": dict,
    "status": "queued",
    "error": None,
    # run_id, created_at, updated_at added by repo.create()
}
```

Spec 04 adds these fields (via `repo.update()`) at the end of a run:

```python
{
    "status": "completed" | "completed_with_issues" | "failed" | "environment_error",
    "error": None | {"code": str, "message": str, "details": dict},
    "started_at": ISO-8601 datetime,
    "finished_at": ISO-8601 datetime,
    "pages": list,            # from result.json
    "exit_code": int,         # runner container exit code
}
```

The `configuration` field (populated at create time) will carry the run spec parameters
(`crawl_depth`, `max_pages`, `timeouts`, `user_agent`) that `f6.run_smoke` will read to build
`F6_RUN_SPEC_B64`. Spec 04 must define the exact fields `configuration` accepts.

**Open question OQ-2:** Does `configuration` currently have a defined schema (from
`CreateRunSerializer`)? Its exact fields determine what `f6.run_smoke` can read when building the
runner spec. Spec 04 must specify whether `configuration` is free-form or structured.

---

## 3. Docker Socket Proxy — Technology Research

### 3.1 Why a Socket Proxy?

A raw `/var/run/docker.sock` bind-mount gives the container full Docker daemon access — equivalent
to root on the host. The F6 worker only needs three Docker operations:
- `containers.create()` / `containers.start()` — start runner
- `containers.get(id).wait()` — block until runner exits
- `volumes.get(name).get_archive("/out/result.json")` — read result file (or volumes API)
- `containers.get(id).remove(force=True)` — cleanup
- `volumes.get(name).remove()` — cleanup

A socket proxy limits the allowed API surface to these verbs and blocks everything else
(e.g. `exec`, `build`, privileged container creation, host network, `bind` mount creation).

### 3.2 Tecnativa `docker-socket-proxy`

**Image:** `tecnativa/docker-socket-proxy:latest` (or pinned digest)  
**How it works:** Runs `HAProxy` on port 2375 (HTTP, no TLS). The worker connects to
`http://f6_socket_proxy:2375` via `DOCKER_HOST=tcp://f6_socket_proxy:2375`. Environment
variables control which API endpoints are allowed; everything defaults to `0` (deny).

**Relevant permission env vars:**

| Variable | Needed? | Reason |
|---|---|---|
| `CONTAINERS=1` | Yes | `create`, `start`, `wait`, `inspect`, `remove` |
| `VOLUMES=1` | Yes | `create`, `inspect`, `remove` |
| `IMAGES=0` | No | `f6_worker` does not build or pull images at runtime |
| `NETWORKS=0` | No | Networks already exist from Spec 03 |
| `EXEC=0` | No | Never exec into containers |
| `BUILD=0` | No | No build operations |
| `INFO=1` | Optional | `docker info` / `docker.from_env()` ping on startup |
| `PING=1` | Recommended | Healthcheck for the socket proxy |

The worker's Docker SDK client is configured via:

```python
import docker
client = docker.DockerClient(base_url=os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock"))
```

When `DOCKER_HOST=tcp://f6_socket_proxy:2375`, all SDK calls go through the proxy.

### 3.3 Network Placement

`f6_socket_proxy` must hold the raw socket (requires host socket bind-mount — this is unavoidable
for a socket proxy) but its network is restricted to `f6_control` only. The proxy must NOT be
attached to `upm_network` or `f6_runner`, limiting its exposure.

**Open question OQ-3:** Is `tecnativa/docker-socket-proxy` an approved dependency, or should a
minimal custom Python socket proxy be used (similar to Spec 03's proxy.py)? The Tecnativa image
is widely used and well-maintained. A custom Python proxy would require implementing an HTTP-to-socket
relay with endpoint filtering, which is significantly more complex than the CONNECT proxy. The
Tecnativa proxy is the simpler option; the custom path is available if the team prefers no
external images.

---

## 4. `f6_worker` Compose Service Design

### 4.1 Compose Service Shape

```yaml
# ── F6 Spec 04: start ────────────────────────────────────────────────────────
  f6_socket_proxy:
    image: tecnativa/docker-socket-proxy:latest
    container_name: f6_socket_proxy
    restart: unless-stopped
    labels:
      atdg.f6: "1"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
    environment:
      - CONTAINERS=1
      - VOLUMES=1
      - PING=1
      - INFO=1
    networks:
      - f6_control

  f6_worker:
    build: Ai_project/
    container_name: f6_worker
    restart: unless-stopped
    labels:
      atdg.f6: "1"
    command: >
      celery -A Ai_project.celery_app worker
      -Q test_frontend --concurrency 1 -n f6worker@%h -l INFO
    volumes:
      - ./Ai_project:/app
    env_file:
      - .env
    environment:
      - DJANGO_SETTINGS_MODULE=Ai_project.settings
      - MONGO_HOST=mongodb
      - MONGO_PORT=27017
      - MONGO_DB_NAME=${MONGO_DB_NAME:-ai_mongodb_db}
      - SECRET_KEY=${AI_DJANGO_SECRET_KEY}
      - REDIS_HOST=ai_redis
      - CELERY_BROKER_URL=redis://ai_redis:6379/1
      - CELERY_RESULT_BACKEND=redis://ai_redis:6379/1
      - DOCKER_HOST=tcp://f6_socket_proxy:2375
      - F6_RUNNER_IMAGE=${F6_RUNNER_IMAGE:-atdg-f6-runner:1}
      - F6_RUNNER_TIMEOUT_SECONDS=${F6_RUNNER_TIMEOUT_SECONDS:-180}
      - F6_EGRESS_PROXY=http://f6_egress_proxy:3128
    depends_on:
      f6_socket_proxy:
        condition: service_started
      f6_egress_proxy:
        condition: service_healthy
      redis:
        condition: service_started
      mongodb:
        condition: service_healthy
    networks:
      - upm_network
      - f6_control
# ── F6 Spec 04: end ──────────────────────────────────────────────────────────
```

**Key notes:**
- `f6_worker` is NOT on `f6_runner` — it has no data-plane path to runner containers.
- Concurrency is 1: one runner container at a time, keeping state transitions simple.
- `CELERY_BROKER_URL` uses Redis DB **1** (F6's Redis DB per Charter § 4). The existing
  `celery_worker` and `ai_web` use DB 0. This keeps F6 task queues isolated.
- `DOCKER_HOST=tcp://f6_socket_proxy:2375` replaces the raw socket.
- `F6_EGRESS_PROXY` is set here and injected into every runner container at launch time.

**Open question OQ-4:** The existing `ai_web` service and `celery_worker` both use
`CELERY_BROKER_URL=redis://ai_redis:6379/0` (DB 0). The charter says F6 uses Redis DB 1.
If `f6_worker` uses DB 1, its broker must also use DB 1 — which means `ai_web` must dispatch
`f6.run_smoke` to a broker on DB 1, or `f6_worker` and `ai_web` share the same broker DB.
The resolution options are:
  - **Option A**: `f6_worker` uses DB 1 for both broker and result backend. `ai_web` dispatches
    `f6.run_smoke` via its own broker (DB 0); if the task routes across DBs, Celery routing must
    be configured carefully or the task is dispatched via `send_task()` with `queue='test_frontend'`
    on a client that knows about DB 1.
  - **Option B**: Both `f6_worker` and `ai_web` use the same broker DB (DB 0) for the broker;
    DB 1 is used only for key-value data (rate limiting, run cache), not as a Celery broker.
  - **Option C**: A separate Redis instance for F6 task brokering (most isolated, most complex).

This is a blocking question for Gate B.

---

## 5. Exact Runner `docker run` Shape

The task calls the Docker SDK (not the CLI) through `f6_socket_proxy`. The equivalent
`docker run` arguments:

```
docker run --rm \
  --name f6-run-<run_id> \
  --network f6_runner \
  --read-only \
  --tmpfs /tmp:rw,nosuid,nodev,size=128m \
  --cap-drop ALL \
  --security-opt no-new-privileges \
  --pids-limit 256 \
  --memory 1g \
  --memswap-limit 1g \
  --cpus 1 \
  --shm-size 512m \
  --label atdg.f6=1 \
  --label f6.run_id=<run_id> \
  --mount type=volume,source=f6-out-<run_id>,target=/out \
  -e F6_RUN_SPEC_B64=<base64-encoded-json> \
  -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128 \
  atdg-f6-runner:1
```

**Volume naming:** `f6-out-<run_id>` — a Docker named volume. Created before the container is
started, removed after result.json is read.

**Volume content collection:** After the container exits, the task calls
`client.volumes.get("f6-out-<run_id>")` or more practically uses a short-lived helper container
to `get_archive("/out/result.json")`. The Feature 1 pattern uses `container.get_archive()` on the
*stopped container* (before `remove()`), which does not require reading from the volume at all.
F6 can adopt the same approach: read result.json via `get_archive()` on the stopped runner
container, then remove it.

**F6_RUN_SPEC_B64 construction:** The task reads `run["target_url"]`, `run["configuration"]`,
and `run["run_id"]` from Mongo, assembles the spec JSON, and base64-encodes it:

```json
{
  "schema": 1,
  "run_id": "<run_id>",
  "mode": "smoke",
  "target_url": "<run.target_url>",
  "crawl_depth": <run.configuration.crawl_depth | 0>,
  "max_pages": <run.configuration.max_pages | 1>
}
```

**Timeout:** The task calls `container.wait(timeout=F6_RUNNER_TIMEOUT_SECONDS + 15)` (a 15-second
grace period above the runner's own 150-second wall-clock cap). If `container.wait()` raises
(timeout), the task calls `container.kill()` and treats it as exit code 124.

---

## 6. Status Transition Table and Exit-Code Mapping

### 6.1 State Machine

```
queued ──(task dispatched)──► running ──(container exits or times out)──► terminal
```

Terminal states (Charter § 4, `statuses.py`):

| `RunStatus` value | Meaning |
|---|---|
| `completed` | Runner exit 0; `result.json` schema valid; `error=null` |
| `completed_with_issues` | Runner exit 3 (blocked by guard) or exit 4 (root unreachable); result.json present |
| `failed` | Runner exit 2 (invalid spec) or any exit with blocked=true; result.json has error |
| `environment_error` | Runner exit 70, 124, 137; or container did not start; or result.json missing/unreadable |

**Open question OQ-1 (repeated):** `environment_error` is not a current `RunStatus` value. It
must be added to `statuses.py` in Spec 04, or the mapping must use `FAILED` for all infrastructure
failures. The charter does not prescribe this explicitly; using a distinct `ENVIRONMENT_ERROR`
status improves observability.

### 6.2 Exit-Code Mapping Table

| Exit code | Runner meaning (Spec 02/03) | Proposed `RunStatus` |
|---|---|---|
| `0` | Smoke run succeeded; `error=null` | `completed` |
| `2` | Invalid run spec **or** proxy config error **or** proxy unavailable | `failed` |
| `3` | URL blocked by L2 guard | `completed_with_issues` |
| `4` | Root URL unreachable or non-HTML | `completed_with_issues` |
| `70` | Runner internal error (unexpected exception) | `environment_error` |
| `124` | Runner total-timeout killed (or task-level timeout) | `environment_error` |
| `137` | OOM kill (SIGKILL) | `environment_error` |
| other | Unexpected | `environment_error` |

Exit code 2 warrants special note: it covers both "bad spec" (operator error) and "proxy
unavailable" (infrastructure error). Since the task constructs the spec itself, exit 2 at
task level almost certainly means proxy failure — it should map to `environment_error`, not
`failed`. Gate B should resolve the exact mapping.

**Open question OQ-5:** Should exit code 2 (proxy unavailable / spec error) map to `failed` or
`environment_error`? In practice, the task will always build a valid spec, so exit 2 from a
launched container will almost always be `proxy_unavailable`. Mapping to `environment_error`
is more accurate.

### 6.3 Fields Written on Terminal Transition

```python
repo.update(run_id, {
    "status": <terminal RunStatus>,
    "error": <dict or None>,        # from result.json["error"] or synthesized
    "started_at": <ISO>,            # task start time
    "finished_at": <ISO>,           # task completion time
    "pages": <list or []>,          # from result.json["pages"]
    "exit_code": <int>,             # container exit code
    "blocked": <bool>,              # from result.json["blocked"]
})
```

---

## 7. Ephemeral Container Lifecycle and Cleanup

### 7.1 Normal Path

```
1. repo.update(run_id, {"status": RUNNING, "started_at": now})
2. volume = client.volumes.create("f6-out-<run_id>", labels={...})
3. container = client.containers.create(...)
4. container.start()
5. status = container.wait(timeout=F6_RUNNER_TIMEOUT_SECONDS + 15)["StatusCode"]
6. result_json = _read_archive(container, "/out/result.json")  # via get_archive
7. container.remove(force=True)
8. volume.remove(force=True)
9. repo.update(run_id, {<terminal fields>})
```

Steps 7 and 8 (cleanup) must be in a `finally` block so they execute even if step 6 fails.

### 7.2 Timeout Path

If `container.wait()` raises (most likely `requests.exceptions.ReadTimeout`):
- Call `container.kill()` (suppress errors if already stopped).
- Treat as exit code 124.
- Proceed to cleanup.

### 7.3 OOM Path

After `container.wait()` returns:
- Call `container.reload()` to fetch current state.
- Check `container.attrs["State"]["OOMKilled"]`.
- If true, override exit code with 137.

### 7.4 Failed Container Start

If `container.create()` or `container.start()` raises:
- Do not transition to `running` (or transition then immediately to `environment_error`).
- Skip `container.wait()`.
- Attempt to `container.remove(force=True)` and `volume.remove()` in finally block.
- Write `environment_error` with `error.code=container_start_failed`.

### 7.5 Reaper

The Feature 1 sandbox uses a periodic Celery beat task to reap expired containers
(label-based TTL). F6 must do the same:

```python
@shared_task(name="f6.reap_expired", queue="test_frontend", ignore_result=True)
def reap_expired_runners():
    ...
```

The expiry label `f6.runner.expires = now + timeout_s + 600` is set on every runner container.
The reaper runs every 5 minutes (via `worker_ready` or Celery beat) and removes containers past
their expiry. This covers tasks that crashed before cleanup could run.

---

## 8. `f6.run_smoke` Task Design

### 8.1 Task Registration

**File:** `Ai_project/core_ai/celery_tasks/frontend_tasks.py` (currently a placeholder)

```python
@shared_task(name="f6.run_smoke", queue="test_frontend")
def run_smoke(run_id: str) -> dict:
    ...
```

**File:** `Ai_project/core_ai/celery_tasks/__init__.py` (additive import):

```python
from .frontend_tasks import run_smoke as f6_run_smoke
```

**File:** `Ai_project/Ai_project/settings.py` (additive line in F6 block):

```python
CELERY_TASK_ROUTES['f6.run_smoke'] = {'queue': 'test_frontend'}
```

**File:** `Ai_project/core_ai/views/frontend_test_views.py` (additive dispatch in `CreateRunView.post()`):

```python
from core_ai.celery_tasks.frontend_tasks import run_smoke as f6_run_smoke
...
created = get_run_repo().create(run)
f6_run_smoke.delay(created["run_id"])   # <-- additive
return Response(RunSerializer(created).data, status=status.HTTP_202_ACCEPTED)
```

This is an additive line in a file that is not listed as a "shared file" under Charter § 5
(it is F6-owned under Charter § 4). The import, however, must stay within F6-owned code or go
through the allowed seam.

**Open question OQ-6:** `frontend_test_views.py` currently does not import anything from
`celery_tasks`. Adding `from core_ai.celery_tasks.frontend_tasks import run_smoke` is an
F6-internal import (the view, the task, and the service are all F6-owned). Is this allowed
directly, or does the import need to be mediated? The charter allows F6 to import from its own
packages freely; it restricts cross-feature imports only. This should be allowed.

### 8.2 `F6_RUN_SPEC_B64` Construction

The task reads from `run["configuration"]` to build the runner spec. The `CreateRunSerializer`
currently does not define the `configuration` schema; it accepts any dict. Spec 04 must either:
- Define a strict `configuration` sub-schema in `CreateRunSerializer`, or
- Read only specific keys with safe defaults from `configuration` in the task.

The safe defaults approach is simpler for Spec 04:
```python
config = run.get("configuration", {})
spec = {
    "schema": 1,
    "run_id": run_id,
    "mode": "smoke",
    "target_url": run["target_url"],
    "crawl_depth": int(config.get("crawl_depth", 0)),
    "max_pages": int(config.get("max_pages", 1)),
}
```

### 8.3 Docker SDK — F6 Executor Module

Spec 04 will introduce `Ai_project/core_ai/services/frontend_testing/docker_runner.py` as the
F6 counterpart to Feature 1's `docker_executor.py`. It is the only F6 module that imports
`docker`. The boundary test will assert that only this file imports `docker`.

---

## 9. Shared Files That Spec 04 Will Touch (Gate C Only)

| File | Required additive change | Charter rule |
|---|---|---|
| `docker-compose.yml` | `f6_socket_proxy` service, `f6_worker` service (inside `# ── F6 Spec 04: start ──` markers) | § 5 — additive only |
| `Ai_project/Ai_project/settings.py` | `F6_RUNNER_IMAGE`, `F6_RUNNER_TIMEOUT_SECONDS`, `CELERY_TASK_ROUTES` F6 route addition | § 5 — additive only |
| `Ai_project/core_ai/celery_tasks/__init__.py` | `from .frontend_tasks import run_smoke as f6_run_smoke` | § 5 — additive only |

**F6-owned files modified (not shared):**

| File | Change |
|---|---|
| `Ai_project/core_ai/celery_tasks/frontend_tasks.py` | Replace placeholder comment with `f6.run_smoke` task (and `f6.reap_expired`) |
| `Ai_project/core_ai/services/frontend_testing/statuses.py` | Add `ENVIRONMENT_ERROR` (if OQ-1 resolved to add it) |
| `Ai_project/core_ai/services/frontend_testing/docker_runner.py` | New file: Docker SDK runner |
| `Ai_project/core_ai/views/frontend_test_views.py` | Additive line: dispatch `f6_run_smoke.delay()` after `repo.create()` |

---

## 10. Lessons from Feature 1 Sandbox (Do Not Copy)

| Concern | Feature 1 approach | F6 approach |
|---|---|---|
| Docker socket | Raw `/var/run/docker.sock` bind-mount — **not allowed for F6** | `docker-socket-proxy` on `f6_control` only |
| Network | `network_mode: "none"` — no internet needed | `--network f6_runner` + `F6_EGRESS_PROXY` for internet |
| Volume fill | Loader container + `put_archive()` | Not needed — runner gets its spec via env var, writes to named volume |
| Result collection | `container.get_archive("/out/junit.xml")` before remove | `container.get_archive("/out/result.json")` before remove |
| OOM detection | `container.reload()` → `State.OOMKilled` | Same pattern |
| Timeout | `container.wait(timeout=…)` + `container.kill()` on exception | Same pattern |
| Reaper | Label TTL + periodic beat task | Same pattern with `atdg.f6=1` and `f6.runner.expires` label |
| Task queue | `test_sandbox` — separate queue, separate worker | `test_frontend` — `f6_worker` only |
| Concurrency | 2 (`--concurrency 2`) | 1 (`--concurrency 1`) |

**Key difference from Feature 1:** The F6 runner container needs internet access (via proxy),
so `network_mode: none` cannot be used. Instead, the container is on `f6_runner` with the
proxy as the gated egress.

**Another key difference:** Feature 1 uses named volumes to pass code into the container
(via a loader). F6 passes the entire run spec via a single environment variable
(`F6_RUN_SPEC_B64`). No loader container is needed. The output volume (`f6-out-<run_id>`) is
the only named volume, and its content is read via `container.get_archive()`.

---

## 11. Verification Approach for Gate C

Gate C verification for Spec 04 requires:

1. **End-to-end run:** `POST /api/f6/projects/<uuid>/runs/` with a valid token and
   `target_url: https://example.com` → 202 with `status=queued`, `run_id` present.
2. **Status polling:** `GET /api/f6/projects/<uuid>/runs/<run_id>/` eventually returns
   `status=completed` (or a terminal status) and a populated `pages` array.
3. **Worker log:** `docker logs f6_worker` shows the task executing, container name, exit code, and status.
4. **Container cleanup:** After the run, `docker ps -a --filter label=atdg.f6=1` shows no
   lingering runner containers.
5. **Volume cleanup:** `docker volume ls --filter label=atdg.f6=1` shows no lingering `f6-out-*` volumes.
6. **Fail-closed proxy:** A run with `target_url` resolving to a blocked IP returns `status=completed_with_issues`.
7. **Socket proxy:** `docker exec f6_worker docker info` succeeds (via `f6_socket_proxy:2375`).
8. **Non-regression:** All existing services still reach `upm_network`; Feature 1 runs still work.
9. **Redis DB isolation:** `redis-cli -n 1 LLEN test_frontend` shows 0 after all runs complete;
   DB 0 Celery queues are unaffected.

---

## 12. Open Questions for Gate B

| ID | Question | Blocking? |
|---|---|---|
| OQ-1 | Add `ENVIRONMENT_ERROR = "environment_error"` to `RunStatus`, or map infrastructure failures to `FAILED`? | Yes — determines status schema for all Gate C tests |
| OQ-2 | Does `configuration` have a defined schema (crawl_depth, max_pages, timeouts, user_agent)? Or does Spec 04 just extract known keys with defaults? | Yes — determines F6_RUN_SPEC_B64 construction and serializer changes |
| OQ-3 | Use `tecnativa/docker-socket-proxy` or build a custom Python socket proxy? | Yes — determines Dockerfile and compose service |
| OQ-4 | Redis DB for `f6_worker` Celery broker: DB 0 (share with `ai_web`) or DB 1 (F6-isolated)? | Yes — determines `CELERY_BROKER_URL` for `f6_worker` and how `ai_web` dispatches the task |
| OQ-5 | Runner exit code 2 (proxy_unavailable / invalid_spec): map to `failed` or `environment_error`? | No — can default to `environment_error` as most precise |
| OQ-6 | Is `from core_ai.celery_tasks.frontend_tasks import run_smoke` in `frontend_test_views.py` an allowed intra-F6 import, or must it be mediated? | No — clearly intra-F6; allowed per charter |
