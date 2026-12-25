# Spec 06 — Requirements Checklist

## Charter compliance

| Rule | Status | Notes |
|---|---|---|
| Smoke path only; no Scenario/AI/Vision | ✅ | Spec 06 is Phase-1 closeout |
| No mocks/canned results; InMemory only in unit tests | ✅ | Live evidence via real Mongo/Redis/Docker/network |
| F6 owns `services/frontend_testing/`, views, serializers, celery_tasks, tests | ✅ | All new modules F6-owned |
| Mongo collections `frontend_runs`/`frontend_audit`/`frontend_secrets`; GridFS `frontend_artifacts` | ✅ | Retention touches only these + audit |
| Redis DB 1, `f6:` prefix, queue `test_frontend`, tasks `f6.*` | ✅ | New tasks `f6.sweep_stuck_runs`, `f6.purge_retention` |
| Never touch Feature 1 / Redis DB 0 / `fs` bucket / UPM_Project | ✅ | Boundary tests enforce; Gate C proves |
| Shared files additive-only, marked F6 blocks | ✅ | `settings.py` F6 block only; no compose/urls changes planned |
| `upm_access.py` sole Feature-1 seam | ✅ | No new F1 imports anywhere |
| No `start_cmd`/arbitrary exec | ✅ | N/A |
| Fail closed: Redis/Mongo down → 503, nothing queued | ✅ | FR-001/003; verified live T030 |
| Secrets never logged/returned | ✅ | Audit `changes` restricted to codes/statuses |
| Evidence in `verification.md` | ✅ | T033 |

## OQ → requirement → task traceability

| OQ | Resolution | FR | Tasks |
|---|---|---|---|
| OQ-1 retention in Spec 06 | 30d artifact purge + 90d run delete | FR-008/009 | T016–T019, T027 |
| OQ-2 stuck-run sweeper | `f6.sweep_stuck_runs`, >10 min → env_error/timeout | FR-006/007 | T011–T015, T026 |
| OQ-3 worker_ready scheduling | no f6_beat, no compose change | FR-010 | T013, T017 |
| OQ-4 rate limits | 1 active + 20/day + 5/h/host, Retry-After, fail-closed | FR-001..003, FR-011 | T001–T005, T024, T030 |
| OQ-5 audit events | created/status_changed/artifact_dropped, non-blocking | FR-004/005 | T006–T010, T025 |
| OQ-6 abuse/isolation coverage | live suite, no weakening of guard/proxy/networks | FR-012, US4 | T023, T028, T029 |
| OQ-7 Postman deliverable | collection+env under `postman/` | FR-013 | T021, T032 |
| OQ-8 20-run + DB0/1 checks | cleanup test + queue isolation | SC-003 | T031 |
| OQ-9 safe outage verification | short docker stop/start windows | AC4.4 | T030 |
| OQ-10 verification.md runbook | full raw evidence | FR-014 | T032, T033 |

## Spec Kit Spec 06 checklist

- [x] SSRF regression through real API/network — T023
- [x] Abuse fixtures: memory, fork/process, redirect loop, large download, slow page — T028
  (live: slow page, redirect loop, redirect-to-private, large response; memory/fork-bomb
  covered by runner `mem_limit=1g`/`pids_limit=256` + unit tests — no public fixture,
  OQ-6 fallback; see verification.md §9/§16)
- [x] 20-run cleanup test — T031
- [x] Per-target-host limit Redis DB 1 — T002/T005
- [x] Audit log review — T010/T025
- [x] Structured logs with run_id — existing `[F6]` loggers carry run_id; verified T025/T033
- [x] Boundary tests — T020/T022
- [x] Documented Docker Desktop memory and `-c 1` — runbook T032
- [x] Postman collection end-to-end — T021/T032
- [x] Zero leftover containers/volumes/temp files after 20 runs — T031
- [x] Recorded-demo evidence → verification.md raw log (OQ-10) — T033
- [x] Re-run Specs 01–05 attack/cleanup checks — T023–T031
- [x] Mongo/Redis unreachable from runner — T029
- [x] Outage → 503, nothing queued — T030
- [x] Retention (deferred from Spec 05) — T016–T019, T027
- [x] Stuck-run sweeper (Spec Kit status table) — T011–T015, T026
