# Spec 08 — Checklist: Requirements Quality & Compliance

## Charter compliance

- [x] Backend only; Postman/CLI/automated verification — no frontend code
- [x] Advisory `suggest_only` flow; execution stays on existing Spec 07
  `frontend-runs` path — charter §7 Phase 3 Errata satisfied
- [x] No standalone `observe` mode, no `forms[]`/`suggested_steps[]`
  run-report fields, no `frontend_runner/modes/observe.py`
- [x] Page context is internal-only, bounded, text-only, under existing
  L1/L2 rules; no `evaluate` anywhere in the design
- [x] Vision / AI-values deferred — nothing in scope implements them
- [x] Smoke (Specs 01–06) and Scenario (Spec 07) runtime unchanged —
  no edits to `frontend_runner/`, `frontend_tasks.py`, run doc schema,
  secrets lifecycle, or status machine
- [x] F6-owned paths only + additive F6 blocks in `urls.py`,
  `settings.py`, `frontend_test_serializer.py`,
  `frontend_test_views.py`, `frontend_audit_repo.py`,
  `test_boundaries.py`
- [x] Redis DB 1 `f6:` prefix only; Mongo collections unchanged;
  GridFS `frontend_artifacts` untouched; `fs` bucket untouched
- [x] `docker-compose.yml`, `UPM_Project/`, Feature 1
  (`services/test_generation/**`, `models/testgen.py`, ai_engine
  behavior) untouched — `ai_engine` is *called* via the seam, never
  modified
- [x] Secrets: values never sent to the model, never stored by the
  assist path, never logged — charter §8 satisfied by construction
- [x] Fail closed: Redis/Mongo down → 503; missing `OPENROUTER_API_KEY`
  → 503; invalid model output → 502 (no heuristic fallback)

## OQ → FR → task traceability

| OQ | Decision | FR | Tasks |
|---|---|---|---|
| OQ-1 route `ai-scenario-suggestions` → 200 draft, no run/task | spec §2, contract §1/§3 | FR-001/006/007 | T005–T007, T012–T013 |
| OQ-2 context `"page"` opt-in, server-side bounded fetch | spec §2, plan §4, data-model §4 | FR-003/004 | T003, T009, T014 |
| OQ-3 request/response contract | contract §1 | FR-002/005 | T005, T006, T009 |
| OQ-4 invalid output → 502 `assist_invalid`, no repair | spec §2, contract §2 | FR-003 | T002, T009, T013 |
| OQ-5 `llm_access.py` seam, `feature="f6"`, `purpose="scenario_assist"` | spec §2, plan §5 | FR-005/008 | T001, T010 |
| OQ-6 1 call, token/daily/timeout caps, clean-error fallback | spec §2/§6, data-model §3/§5 | FR-002/006 | T002, T004, T009 |
| OQ-7 audit action `ai_scenario`→`"ai_suggestion"`, non-sensitive fields | spec §2, data-model §2 | FR-007 | T008, T009, T014 |
| OQ-8 viewport-agnostic steps | spec §2, contract §1 | FR-002 | T005 (field absent), T009 |
| OQ-9 fake-client unit tests + live Gate C evidence | spec §2 | FR-009/010/011 | T009–T011, T012–T015 |

## Spec Kit / charter checklist

- [ ] `POST .../ai-scenario-suggestions/` → 200 draft — T006/T007/T012
- [ ] No `frontend_runs` doc, no Celery task from assist call — T009/T014
- [ ] Draft → `frontend-runs` `mode:"scenario"` → 202 executes — T012
- [ ] `secret_names` names-only; `${secret:NAME}` validation parity —
  T002/T005/T009
- [ ] Secret values never in prompt/response/audit/logs — T014 proof
- [ ] `llm_access.py` sole `ai_engine` importer; boundary tests —
  T001/T010
- [ ] 1 call/request; `F6_AI_*` caps; 429/503/502 mapping — T002/T004/T009
- [ ] `context:"page"` bounded text-only pack, no evaluate, no values —
  T003/T009/T010
- [ ] Audit `ai_suggestion` non-sensitive — T008/T014
- [ ] No observe/vision/ai-values artifacts — contract + boundary scan
- [ ] Smoke/Scenario regression green — T011/T012
- [ ] Postman + runbook + verification.md — T015
