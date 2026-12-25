# Spec 07 — Checklist: Requirements Quality & Compliance

## Charter compliance

- [x] Backend only; Postman/CLI/automated verification — no frontend code
- [x] Targets remain public http/https :80/:443; SSRF L1+L2+L3 unchanged
- [x] No `start_cmd`/arbitrary command execution; `evaluate` excluded from
  the closed action set
- [x] No mocks/canned results in product code; InMemory repos tests-only
- [x] F6-owned paths only: `services/frontend_testing/`,
  `views/frontend_test_views.py`, `serializers/frontend_test_serializer.py`,
  `celery_tasks/frontend_tasks.py`, `tests/frontend_testing/`,
  `frontend_runner/`, `core_ai/{models,repository}/frontend_*` F6 files
- [x] Mongo `frontend_secrets` is charter-listed F6 state; GridFS stays
  `frontend_artifacts`; Redis DB1 `f6:` only; queue `test_frontend`
- [x] Shared files (`settings.py`, `requirements.txt`) additive F6 blocks
  only; `urls.py`/`docker-compose.yml` expected untouched
- [x] UPM seam unchanged (`upm_access.py` sole importer)
- [x] Secrets: encrypted at rest (`frontend_secrets`), never logged or
  returned — charter §8 satisfied by design + SC-003 proof
- [x] Fail closed: missing `F6_SECRETS_KEY` with secrets → 503

## OQ → FR → task traceability

| OQ | Decision | FR | Tasks |
|---|---|---|---|
| OQ-1 flat+legacy schema, mode-field matrix, ownership_confirmed | spec §2, contract §1–2 | FR-001 | T007, T008, T021, T026 |
| OQ-2 mode-aware `f6.run_smoke` | spec §2 | FR-004 | T010, T012 |
| OQ-3 Fernet + `F6_SECRETS_KEY` | spec §2, data-model §2/§6 | FR-003 | T003, T004, T006, T009 |
| OQ-4 env `F6_SECRETS_B64` injection, ref-only Celery | spec §2, plan §4 | FR-004/005/011 | T011, T012 |
| OQ-5 trace redaction + selective screenshots | spec §2, plan §5/§8 | FR-005/007 | T012, T017, T027 |
| OQ-6 the-internet.herokuapp.com/login live target | spec §2 | FR-010 | T018, T024–T025 |
| OQ-7 step semantics (timeouts, goto, submit, per-viewport, skip-on-fail) | spec §2, contract §3 | FR-007 | T001, T017, T019 |
| OQ-8 mode-field matrix + viewport subset | spec §2, contract §2 | FR-001/006 | T001, T008, T015 |
| OQ-9 steps[] schema + status mapping | data-model §1, contract §5–6 | FR-005/008 | T012, T021 |
| OQ-10 secrets lifecycle (caps, TTL, delete post-terminal) | spec §2, data-model §2 | FR-003/005 | T002, T003, T012, T013 |

## Spec Kit Spec 07 checklist

- [ ] `modes.py` registry + `scenario_validator.py` + `secrets.py` — T001–T003
- [ ] `frontend_runner/modes/scenario.py` — T015–T017
- [ ] Closed actions (11) — T001/T017
- [ ] Selectors role/label/text/testid/css — T001/T017
- [ ] Fill-only unless allow_submit; ≤1 submit — T001/T017
- [ ] No evaluate — T001 (rejected) + boundary test T020
- [ ] Max 30 steps; per-step timeout — T001/T004/T017
- [ ] Same-origin goto — T017
- [ ] Secrets `${secret:NAME}` encrypted Mongo+TTL, ref-only Celery,
  deleted after run — T002/T003/T010–T013
- [ ] No trace snapshots/screenshots around secret fills; password
  masking — T012/T017 (design) + T027 (proof)
- [ ] steps[] results + failure screenshot — T012/T017/T021
- [ ] Failing expect_url → completed_with_issues + step index +
  screenshot — T024/T025
- [ ] evaluate/31-steps/cross-origin goto → 400 — T026
- [ ] Secret absent from Mongo/Redis/logs/trace — T027
- [ ] Boundary tests updated — T020
- [ ] Postman collection — T029
- [ ] verification.md + runbook — T031
