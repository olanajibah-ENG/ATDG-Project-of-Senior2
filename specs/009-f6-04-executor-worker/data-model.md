# F6 Spec 04 — Executor Worker Data Model

Spec 04 adds no new Mongo collections and no new Redis key patterns beyond those
already established by Specs 01–03. It adds fields to the existing run document,
adds `ENVIRONMENT_ERROR` to `RunStatus`, and introduces the `RunResult` in-process
dataclass.

---

## Run Document — Added Fields (Spec 04)

The run document lives in Mongo collection `frontend_runs` (defined in Spec 01).
Spec 04 writes these additional fields via `repo.update()`.

| Field | Type | Written at | Rule |
|---|---|---|---|
| `status` | string | On every status transition | One of the `RunStatus` values |
| `started_at` | ISO-8601 string | When task sets `running` | UTC; set once |
| `finished_at` | ISO-8601 string | When task sets terminal status | UTC; set once |
| `pages` | list | On terminal write | From `result_json["pages"]`; `[]` if unavailable |
| `exit_code` | int \| null | On terminal write | Container exit code; `null` if container never started |
| `blocked` | bool | On terminal write | From `result_json["blocked"]`; `false` if unavailable |
| `error` | dict \| null | On terminal write | `{"code": str, "message": str, "details": dict}` or `null` |

Spec 01 creates the document with `status=queued` and `error=null`. Spec 04
transitions are:

```
queued → running  (task starts)
running → completed | completed_with_issues | failed | environment_error  (task ends)
```

---

## `RunStatus` — All Values (after Spec 04)

Defined in `Ai_project/core_ai/services/frontend_testing/statuses.py`.

| Constant | String value | Added by |
|---|---|---|
| `QUEUED` | `"queued"` | Spec 01 |
| `RUNNING` | `"running"` | Spec 01 (defined, first used in Spec 04) |
| `COMPLETED` | `"completed"` | Spec 01 (defined, first used in Spec 04) |
| `COMPLETED_WITH_ISSUES` | `"completed_with_issues"` | Spec 01 (defined, first used in Spec 04) |
| `FAILED` | `"failed"` | Spec 01 (not used by Spec 04) |
| `CANCELLED` | `"cancelled"` | Spec 01 (not used by Spec 04) |
| `ENVIRONMENT_ERROR` | `"environment_error"` | **Spec 04 (new)** |

`ENVIRONMENT_ERROR` is for infrastructure/timeout/OOM/runner-crash failures — the
runner executed but the environment prevented a valid test result.

---

## `RunResult` Dataclass (in-process only)

Returned by `F6DockerRunner.run()`. Never persisted.

| Field | Type | Description |
|---|---|---|
| `run_id` | str | The run identifier. |
| `started` | bool | `True` if the container started successfully. |
| `exit_code` | int \| None | Container exit code; `None` if not started or unreadable. |
| `result_json` | dict \| None | Parsed `/out/result.json`; `None` if absent or invalid JSON. |
| `start_error` | str \| None | Error string when `started=False`. |
| `timed_out` | bool | `True` if `container.wait()` raised a timeout exception. |
| `oom_killed` | bool | `True` if `container.attrs["State"]["OOMKilled"]` is truthy. |
| `duration_s` | float | Elapsed seconds from container start to end of cleanup. |

---

## `RunnerContainerSpec` — Container Creation Arguments

Fixed arguments for every runner container. Only `run_id`, `run_spec_b64`, and the
timeout-derived expiry label vary per run.

| Docker argument | Value |
|---|---|
| `name` | `f6-run-<run_id>` |
| `image` | `settings.F6_RUNNER_IMAGE` (default `atdg-f6-runner:1`) |
| `network` | `f6_runner` (hardcoded) |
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
| `environment.F6_RUN_SPEC_B64` | Base64-encoded JSON run spec |
| `environment.F6_EGRESS_PROXY` | `http://f6_egress_proxy:3128` |
| `labels.atdg.f6` | `"1"` |
| `labels.f6.run_id` | `<run_id>` |
| `labels.f6.runner.expires` | `str(int(time.time()) + timeout_s + 600)` |
| `detach` | `True` |

---

## `F6_RUN_SPEC_B64` Construction

The task builds the spec JSON from the run document and encodes it as strict Base64:

```json
{
  "schema": 1,
  "run_id": "<run_id>",
  "mode": "smoke",
  "target_url": "<run.target_url>",
  "crawl_depth": <configuration.crawl_depth, clamped 0–1, default 0>,
  "max_pages": <configuration.max_pages, clamped 1–10, default 1>
}
```

Optional fields (included only if present in `configuration`):

```json
{
  "timeouts": {"navigation_ms": <int, default 30000>, "total_ms": <int, default 150000>},
  "user_agent": "<string, default 'ATDG-FrontendTester/1.0'>"
}
```

---

## Environment Variables (Spec 04 additions)

| Variable | Consumer | Default | Rule |
|---|---|---|---|
| `F6_RUNNER_IMAGE` | `docker_runner.py` | `atdg-f6-runner:1` | Runner image tag |
| `F6_RUNNER_TIMEOUT_SECONDS` | `docker_runner.py` | `180` | Total task-level timeout. `container.wait(timeout=value+15)`. |
| `F6_WORKER_BROKER_URL` | `frontend_test_views.py` | `redis://localhost:6379/1` | Kombu connection for F6 task dispatch from `ai_web`. |
| `F6_WORKER_RESULT_BACKEND` | `f6_worker` compose env | `redis://localhost:6379/1` | Celery result backend for `f6_worker`. |
| `DOCKER_HOST` | `docker_runner.py` / Docker SDK | (unset = unix socket) | In Compose: `tcp://f6_socket_proxy:2375`. |

---

## Docker Network Topology (Post Spec 04)

| Service | `upm_network` | `f6_runner` | `f6_control` |
|---|---|---|---|
| `ai_web`, `celery_worker`, Feature 1 | ✅ | — | — |
| `f6_egress_proxy` | — | ✅ | — |
| `f6_socket_proxy` (new) | — | — | ✅ |
| `f6_worker` (new) | ✅ | — | ✅ |
| Ephemeral runner containers | — | ✅ | — |

Runner containers must NOT be on `upm_network` or `f6_control`.
`f6_worker` must NOT be on `f6_runner`.

---

## Compose Service Fields — `f6_socket_proxy`

| Field | Value |
|---|---|
| `image` | `tecnativa/docker-socket-proxy:latest` |
| `container_name` | `f6_socket_proxy` |
| `restart` | `unless-stopped` |
| `labels.atdg.f6` | `"1"` |
| `volumes` | `/var/run/docker.sock:/var/run/docker.sock:ro` |
| `environment.CONTAINERS` | `1` |
| `environment.VOLUMES` | `1` |
| `environment.PING` | `1` |
| `environment.INFO` | `1` |
| `environment.NETWORKS` | `0` (default deny — explicit for clarity) |
| `environment.EXEC` | `0` |
| `environment.BUILD` | `0` |
| `networks` | `f6_control` only |

## Compose Service Fields — `f6_worker`

| Field | Value |
|---|---|
| `build` | `Ai_project/` |
| `container_name` | `f6_worker` |
| `restart` | `unless-stopped` |
| `labels.atdg.f6` | `"1"` |
| `command` | `celery -A Ai_project.celery_app worker -Q test_frontend --concurrency 1 -n f6worker@%h -l INFO` |
| `volumes` | `./Ai_project:/app` |
| `env_file` | `.env` |
| `CELERY_BROKER_URL` | `redis://ai_redis:6379/1` |
| `CELERY_RESULT_BACKEND` | `redis://ai_redis:6379/1` |
| `DOCKER_HOST` | `tcp://f6_socket_proxy:2375` |
| `F6_RUNNER_IMAGE` | `${F6_RUNNER_IMAGE:-atdg-f6-runner:1}` |
| `F6_RUNNER_TIMEOUT_SECONDS` | `${F6_RUNNER_TIMEOUT_SECONDS:-180}` |
| `F6_EGRESS_PROXY` | `http://f6_egress_proxy:3128` |
| `networks` | `upm_network`, `f6_control` (NOT `f6_runner`) |
| `depends_on` | `f6_socket_proxy` (service_started), `f6_egress_proxy` (service_healthy), `redis` (service_started), `mongodb` (service_healthy) |
