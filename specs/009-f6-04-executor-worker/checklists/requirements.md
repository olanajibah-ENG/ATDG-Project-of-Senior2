# F6 Spec 04 — Requirements Consistency Checklist

**Gate**: B — to be re-verified at Gate C with implementation evidence.
**Date**: 2026-12-04
**Branch**: `feature/UI-testing`

---

## Charter Compliance

| Check | Rule | Status |
|---|---|---|
| Spec folder name | `specs/009-f6-04-executor-worker` per charter table | ✅ |
| New services prefixed `f6_` | Charter § 4 | ✅ `f6_socket_proxy`, `f6_worker` |
| Container label `atdg.f6=1` | Charter § 4 | ✅ both services |
| Env vars prefixed `F6_` | Charter § 4 | ✅ `F6_RUNNER_IMAGE`, `F6_RUNNER_TIMEOUT_SECONDS`, `F6_WORKER_BROKER_URL`, `F6_WORKER_RESULT_BACKEND` |
| Task queue `test_frontend`, task names `f6.*` | Charter § 4 | ✅ `f6.run_smoke`, `f6.reap_expired` |
| Redis: DB 1 and `f6:` prefix only | Charter § 4 | ✅ `f6_worker` broker/backend on DB 1; F6 key prefix `f6:` unchanged |
| Mongo: `frontend_runs` collection only | Charter § 4 | ✅ `repo.update()` on `frontend_runs` |
| `docker-compose.yml` edit additive only | Charter § 5 | ✅ F6 Spec 04 block markers; no existing line changed |
| `settings.py` edit additive only | Charter § 5 | ✅ F6 Spec 04 block; `CELERY_TASK_ROUTES.update()` is additive |
| `celery_tasks/__init__.py` edit additive only | Charter § 5 | ✅ F6 Spec 04 block; existing imports unchanged |
| No Feature 1 imports in F6 code | Charter § 6 | ✅ `docker_runner.py` and `frontend_tasks.py` import only F6 and stdlib/docker |
| `upm_access.py` is the only allowed F1 import seam | Charter § 6 | ✅ not needed in Spec 04 |
| No `start_cmd` or arbitrary command | Charter § 1 | ✅ runner image, network, all env vars fixed by task |
| No mocks in product code | Charter § 1 | ✅ `InMemoryFrontendRunRepo` test-only only |
| `UPM_Project/` not modified | Charter § 4 | ✅ |
| `services/test_generation/**` not modified | Charter § 4 | ✅ |
| `models/testgen.py` not modified | Charter § 4 | ✅ |
| Redis DB 0 not modified | Charter § 4 | ✅ Feature 1 broker unchanged |
| Feature 1 collections not modified | Charter § 4 | ✅ |
| No reformatting of existing shared-file lines | Charter § 5 | ✅ — to be verified at Gate C with git diff |

---

## OQ Resolution Encoding

| OQ | Resolution | Encoded in |
|---|---|---|
| OQ-1 — `ENVIRONMENT_ERROR` added to `RunStatus` | ✅ | `spec.md FR-006`, `data-model.md § RunStatus`, `tasks.md T001` |
| OQ-2 — Extract config keys with defaults | ✅ | `spec.md FR-008 step 4`, `data-model.md § F6_RUN_SPEC_B64`, `tasks.md T014` |
| OQ-3 — Tecnativa socket proxy | ✅ | `spec.md FR-003`, `FR-014`, `data-model.md § f6_socket_proxy`, `tasks.md T025` |
| OQ-4 — F6 isolated to Redis DB 1; dispatch via Kombu connection | ✅ | `spec.md § 7 Redis Broker Configuration`, `FR-011`, `plan.md § Broker Isolation`, `data-model.md § Environment Variables`, `tasks.md T023–T024` |
| OQ-5 — Exit 2 → `environment_error` | ✅ | `data-model.md § Exit-Code Mapping`, `spec.md § 7 Exit-Code Table`, `tasks.md T015` |
| OQ-6 — Intra-F6 import allowed | ✅ | `spec.md § 3 OQ-6`, `plan.md § Constitution Check` |

---

## Internal Consistency Checks

| Check | Expected | Status |
|---|---|---|
| `docker_runner.py` is the only F6 file importing `docker` | FR-001, FR-005, T028 | ✅ spec requires; boundary test enforces |
| Runner containers hardcoded to `f6_runner` | FR-016 | ✅ `data-model.md RunnerContainerSpec` and `tasks.md T006, T012` |
| Runner containers excluded from `upm_network` and `f6_control` | FR-017 | ✅ spec.md § 2 scope boundary + FR-017 + T012 + T042 |
| `f6_worker` NOT on `f6_runner` | spec.md § 2 | ✅ `data-model.md § network topology table`, `tasks.md T025` |
| `f6_socket_proxy` NOT on `upm_network` | FR-014 | ✅ `data-model.md § f6_socket_proxy` |
| Redis DB 1 for both `f6_worker` broker and result backend | OQ-4 | ✅ `data-model.md § f6_worker`, `FR-015` |
| `ai_web` main broker stays on DB 0 | OQ-4 | ✅ only `F6_WORKER_BROKER_URL` is DB 1; `ai_web` CELERY_BROKER_URL unchanged |
| `CELERY_TASK_ROUTES.update(...)` is additive | Charter § 5 | ✅ `.update()` on existing dict; no assignment replacement |
| Task name `f6.run_smoke` consistent across tasks.py, settings, __init__ | FR-007, FR-013, FR-018 | ✅ |
| `F6_RUNNER_TIMEOUT_SECONDS` default 180 consistent across settings, docker_runner, compose | FR-013, FR-015 | ✅ |
| Cleanup in `finally` block even on exception | FR-003j | ✅ `plan.md § Flow step 19`, `tasks.md T006, T009` |
| Mongo retry (max_retries=3) does not retry Docker cleanup | FR-010 | ✅ spec.md FR-010 and FR-008 step 8 — cleanup is inside `run()` not in retry path |
| `result.json` schema check: `schema: 1` required for valid result | spec.md § 5 edge case | ✅ `_read_result_json` returns dict; task checks `result_json` for None; spec § 5 edge case documented |

---

## FR ↔ Task Coverage

| Requirement | Tasks |
|---|---|
| FR-001 (`docker_runner.py` only imports `docker`) | T002, T028 |
| FR-002 (`F6DockerRunner.__init__`, `client` property) | T002, T004 |
| FR-003 (`run()` method full flow) | T006, T008, T009, T011, T012 |
| FR-004 (`reap_expired()`) | T007, T010 |
| FR-005 (no Feature 1 imports) | T028, T039, T041 |
| FR-006 (`ENVIRONMENT_ERROR`) | T001 |
| FR-007 (`f6.run_smoke` task declaration) | T013 |
| FR-008 (task body full flow) | T013, T014, T015, T020, T021, T022 |
| FR-009 (`f6.reap_expired`, `worker_ready`) | T016, T017, T037 |
| FR-010 (task retries on Mongo failure) | T013 |
| FR-011 (dispatch via `send_task` + Kombu) | T023, T031 |
| FR-012 (503 on dispatch failure) | T023 |
| FR-013 (settings additive block) | T024 |
| FR-014 (`f6_socket_proxy` compose service) | T025, T029, T030 |
| FR-015 (`f6_worker` compose service) | T025, T029, T030 |
| FR-016 (runner on `f6_runner`) | T006, T012, T033 |
| FR-017 (runner NOT on `upm_network`/`f6_control`) | T006, T012, T042 |
| FR-018 (`__init__.py` additive import) | T026 |

---

## SC ↔ Task Coverage

| Success criterion | Tasks |
|---|---|
| SC-001 (end-to-end run to `completed`) | T031 |
| SC-002 (no lingering containers/volumes) | T032 |
| SC-003 (`DOCKER_HOST` via socket proxy) | T030 |
| SC-004 (`f6_worker` on `upm_network`+`f6_control` only) | T030 |
| SC-005 (runner on `f6_runner` only) | T012, T033 |
| SC-006 (blocked run → `completed_with_issues`) | T033 |
| SC-007 (proxy down → `environment_error`) | T034 |
| SC-008 (Redis DB isolation) | T035 |
| SC-009 (existing services unaffected) | T036 |

---

## Open Issues and Risks

| ID | Issue | Severity | Mitigation |
|---|---|---|---|
| R-01 | `atdg-f6-runner:1` image must be on the Docker host before `f6_worker` starts. | Low | Assumption 1 in `spec.md § 9`; Gate C verifies image presence. |
| R-02 | Celery's `send_task()` with explicit `connection` kwarg support — verify it pushes to the right Redis DB. | Medium | T031 + T035 verify Redis DB isolation. `plan.md § Broker Isolation` documents the pattern. |
| R-03 | `container.get_archive()` on a stopped container may fail if the container was forcibly killed before `/out/result.json` was written. | Low | `_read_result_json()` returns `None` on any exception → `missing_result` → `environment_error`. |
| R-04 | `tecnativa/docker-socket-proxy:latest` may require pulling from Docker Hub. | Low | Gate C verifies the image pull succeeds before the service starts. |
| R-05 | `CELERY_TASK_ROUTES.update()` requires `CELERY_TASK_ROUTES` to be a dict at the time of the additive call. It is set on the line above as `{'core_ai.testgen.sandbox_pass': ...}`, so it is always a dict. | Low | Noted in FR-013 and T024. |

---

## Files Changed in Spec 04 (Gate C will confirm all are additive for shared files)

| File | Type of change |
|---|---|
| `Ai_project/core_ai/services/frontend_testing/docker_runner.py` | New file |
| `Ai_project/core_ai/services/frontend_testing/statuses.py` | Additive — one constant |
| `Ai_project/core_ai/services/frontend_testing/__init__.py` | Additive — export `ENVIRONMENT_ERROR` |
| `Ai_project/core_ai/celery_tasks/frontend_tasks.py` | Replace placeholder with full implementation |
| `Ai_project/core_ai/views/frontend_test_views.py` | Additive — dispatch line + helper |
| `Ai_project/core_ai/tests/frontend_testing/test_executor.py` | New file |
| `Ai_project/core_ai/tests/frontend_testing/test_boundaries.py` | Additive — boundary assertion |
| `docker-compose.yml` | Additive — F6 Spec 04 block |
| `Ai_project/Ai_project/settings.py` | Additive — F6 Spec 04 block |
| `Ai_project/core_ai/celery_tasks/__init__.py` | Additive — F6 Spec 04 block |
| `specs/009-f6-04-executor-worker/verification.md` | New file (Gate C only) |

**Files that MUST NOT change:**

- `frontend_runner/guard.py`
- `frontend_runner/modes/smoke.py`
- `Ai_project/core_ai/services/test_generation/**`
- `Ai_project/core_ai/models/testgen.py`
- `UPM_Project/**`
- Any pre-existing line in `docker-compose.yml`, `settings.py`, or `celery_tasks/__init__.py`

---

## Gate B Consistency Check — 2026-12-04

| Check | Outcome |
|---|---|
| OQ-1 through OQ-6 all encoded in normative artifacts | ✅ |
| `docker_runner.py` sole `docker` importer: FR-001, FR-005, T028, T041 | ✅ |
| Runner network isolation: FR-016, FR-017, `data-model.md` topology table, T012, T042 | ✅ |
| `f6_worker` off `f6_runner`: spec § 2, FR-015, `data-model.md`, T025 | ✅ |
| Redis DB isolation: OQ-4, `spec.md § 7`, `plan.md`, FR-013, FR-015, T024, T035 | ✅ |
| `CELERY_TASK_ROUTES.update()` additive (not replacement): FR-013, T024 | ✅ |
| Cleanup always in `finally`: FR-003j, FR-010, plan step 19, T006, T009 | ✅ |
| Charter § 5 additive-only shared files: all additions inside F6 Spec 04 comment markers | ✅ |
| No Feature 1 imports: FR-005, T028, T039, T041 | ✅ |
| SC-001 through SC-009 each covered by at least one task | ✅ |
| FR-001 through FR-018 each covered by at least one task | ✅ |
| All 44 tasks unchecked — no implementation authorized until Gate B is approved | ✅ |
