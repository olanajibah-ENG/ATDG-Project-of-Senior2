# Spec 04 — Gate C Verification Evidence

Date: 2026-12-04. Branch: `feature/UI-testing`. All evidence collected live on the
docker-compose stack (`ai_django_app`, `ai_redis` DB 0/1, `ai_mongodb`, `f6_socket_proxy`,
`f6_worker`, `f6_egress_proxy`).

## 1. Unit test suite

`pytest` inside `ai_django_app` (installed ad hoc, same as Spec 01):

```
200 passed  (core_ai/tests/frontend_testing/ + boundaries)
  test_executor.py        ~40 tests: run() happy path, all error paths, reap_expired,
                          _read_result_json, _build_run_spec clamping (bool/float),
                          _map_result, f6.run_smoke task body, duplicate-run guard,
                          terminal-status early exit
  test_api.py             POST /runs + GET /runs/<id> incl. new dispatch-failure test
  test_boundaries.py      docker_runner sole docker importer; no forbidden network strings
```

Two initial failures in `_build_run_spec` bool/float coercion (`True`→1, `3.5`→3) were
fixed by rejecting non-`int` types before clamping; suite re-ran green.

## 2. SC-001 — dispatch → completed run with pages

`POST /api/analysis/tests/projects/4db18277-9c0c-4681-aa08-eee000271f21/frontend-runs`
with JWT (user_id=2) → **202** `{"run_id": "fr_002a6687a037"}`.

Worker log (`docker logs f6_worker`):

```
[2026-12-04 17:xx] Task f6.run_smoke[...] received
[2026-12-04 18:03:24] Task f6.run_smoke[4b1b4ddb-...] succeeded in 22.17s:
    {'run_id': 'fr_daeee86e6f2f', 'done': True, 'status': 'completed'}
```

Mongo terminal records (three independent successful runs):

```
fr_002a6687a037 | completed               | exit=0 | err=null      | pages=2
fr_daeee86e6f2f | completed               | exit=0 | err=null      | pages=2
fr_914428e18a3a | completed               | exit=0 | err=null      | pages=2
```

## 3. SC-002 — no lingering containers or volumes

```
$ docker ps -a --filter label=atdg.f6=1
f6_worker Up 42 minutes
f6_socket_proxy Up 3 minutes
f6_egress_proxy Up 42 minutes (healthy)
(no f6-run-* containers)

$ docker volume ls --filter name=f6-out-fr_
(no run volumes lingering)
```

(`f6-out-<test-name>` volumes listed by `docker volume ls` are Spec 02/03 manual-test
artifacts, not `f6-out-<run_id>` volumes created by `F6DockerRunner.run()`.)

## 4. SC-003/SC-004 — worker Docker access and networks

```
$ docker inspect f6_worker --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -E "DOCKER_HOST|BROKER"
CELERY_BROKER_URL=redis://ai_redis:6379/1
DOCKER_HOST=tcp://f6_socket_proxy:2375
F6_WORKER_BROKER_URL=redis://ai_redis:6379/1

$ docker inspect f6_worker networks
atdg-project-of-senior2_upm_network, f6_control   (no f6_runner)
```

## 5. SC-005 — runner container networks

Live `docker inspect` of `f6-run-fr_914428e18a3a` during execution:

```
networks=f6_runner  image=atdg-f6-runner:1
```

Not attached to `upm_network` or `f6_control`. Also asserted by unit test T012.

## 6. SC-006 — guard-blocked target

```
fr_eb07e740fa53 | completed_with_issues | exit=3 | err={"code":"blocked_by_guard",
  "message":"Target URL was blocked by the L2 guard."} | blocked=true
```

## 7. SC-007 — socket proxy down → environment_error

`fr_6739e414fc03` was dispatched while `f6_socket_proxy` was being recreated:

```
fr_6739e414fc03 | environment_error | exit=null | err={"code":"container_start_failed",
  "message":"Error while fetching server API version: ... Failed to resolve
  'f6_socket_proxy' ..."} | blocked=false
```

No lingering container/volume afterwards (SC-002 re-checked). Note: intermittent
`proxy_unavailable` / DNS flakes were observed during the session
(`Temporary failure in name resolution`); they are environment flakiness of the local
Docker DNS, not a code defect — subsequent runs completed cleanly.

## 8. SC-008 — Redis DB isolation

```
$ docker exec ai_redis redis-cli -n 0 LLEN test_frontend
0
$ docker exec ai_redis redis-cli -n 1 LLEN test_frontend
0   (after all runs drained)
```

Dispatch path: `CreateRunView.post()` → `_f6_broker_connection()` →
`current_app.send_task("f6.run_smoke", queue="test_frontend", connection=redis://ai_redis:6379/1)`.
`ai_web`'s own Celery config (DB 0) is untouched; DB 0 `test_frontend` length stays 0.

## 9. SC-009 — additive compose, existing services unaffected

```
$ docker compose config --quiet
exit 0
```

`docker ps` after `docker compose up`: all pre-existing services up/healthy
(`ai_django_app`, `ai_mongodb`, `ai_redis`, `ai_celery_worker`, `upm_*`,
`notification_*`, `shared_redis`, `task_db`, `ai_testgen_sandbox_worker`) plus new
`f6_socket_proxy` (Up), `f6_worker` (Up), `f6_egress_proxy` (healthy).

## 10. US4 — reaper

Stopped container `f6-reap-test` labelled `f6.runner.expires=1000000000` (past):

```
[17:54:42] Task f6.reap_expired[...] received
[17:54:42] [F6] reaped expired runner container f6-reap-test
[17:54:42] Task f6.reap_expired[...] succeeded: 1
```

`docker ps -a --filter name=f6-reap-test` → empty.
Graceful degradation verified: at 17:59 the proxy was briefly unresolvable and the task
logged `reap_expired: could not list containers` and returned 0 without raising.

## 11. Additive shared-file diff verification

`git diff` on the three shared files shows only additions inside F6 markers:

- `docker-compose.yml`: +71 lines — `f6_socket_proxy`, `f6_worker` services,
  `name: f6_runner`/`name: f6_control` on the two network definitions (required so the
  runner's `f6_runner` attachment resolves to the same network the egress proxy lives
  on; previously two unprefixed standalone networks shadowed the compose ones).
- `Ai_project/Ai_project/settings.py`: +9 lines — `F6_RUNNER_IMAGE`,
  `F6_RUNNER_TIMEOUT_SECONDS`, `F6_WORKER_BROKER_URL`, `F6_WORKER_RESULT_BACKEND`,
  guarded `CELERY_TASK_ROUTES.update({'f6.run_smoke': {'queue': 'test_frontend'}})`.
- `Ai_project/core_ai/celery_tasks/__init__.py`: +6 lines — additive F6 import block.

## 12. Isolation checks

- `git diff services/test_generation/` → only the pre-existing `test_boundaries.py`
  change from an earlier spec (predates Spec 04).
- `git diff UPM_Project/` → pre-existing changes only (`Dockerfile`,
  `staticfiles/drf-yasg/...` CRLF), not touched by this spec.
- `frontend_runner/guard.py`, `frontend_runner/modes/smoke.py`, `models/testgen.py`,
  Feature 1 collections, Redis DB 0: untouched.
- `docker_runner.py` is the sole F6 module importing `docker` (boundary test).
