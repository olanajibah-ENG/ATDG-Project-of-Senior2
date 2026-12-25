# Spec 08 — Consistency Check (Gate B self-review)

Cross-artifact check: spec.md ↔ plan.md ↔ tasks.md ↔ data-model.md ↔
contracts/api-ai-assist.md ↔ checklists/requirements.md ↔ research.md ↔
F6_CHARTER.md Phase 3 Errata.

## Route/path consistency

- Contract and spec use the **actual mount**: `core_ai.urls` is included
  at `api/analysis/` (`Ai_project/urls.py:32`), so the new pattern
  `tests/projects/<uuid:project_id>/ai-scenario-suggestions/` resolves to
  `/api/analysis/tests/projects/<uuid>/ai-scenario-suggestions/` — same
  namespace as `frontend-runs`. The request's `/api/core_ai/...` shorthand
  maps to this mount; flagged here so Gate C verification uses the real
  path.

## OQ coverage

| OQ | Resolved in | Verified against code |
|---|---|---|
| OQ-1 route/200/no-run | spec §2, contract §1/§3, plan §2 | `F6APIView` + `_ensure_project` + `ApiError` mapping reused; `CreateRunView` untouched |
| OQ-2 context opt-in | spec §2, plan §4, data-model §4 | `validate_target_url` performs DNS+private-IP L1 checks (`url_validator.py`); fetch is stdlib+`requests` only |
| OQ-3 contract | contract §1 | Field set disjoint from `CreateRunSerializer`; no `mode`/`steps`/`secrets` accepted |
| OQ-4 invalid → 502 | spec §2, contract §2 | `validate_steps` signature `(raw_steps, secret_names, max_steps)` matches `scenario_validator.py:150` |
| OQ-5 seam | spec §2, plan §5 | `LLMGateway.call_model_ex` signature verified (`gateway.py:30`): `feature/purpose/job_id/record_id/attempt/owner_id/model/messages/estimate_input_tokens/max_output_tokens`; `job_id`/`record_id` accept `None`; `ai_engine.estimation.estimate_input_tokens` exists |
| OQ-6 caps/fallback | spec §2/§6, data-model §3/§5 | Gateway raises `QuotaExceeded`/`GatewayUnavailable`/`ModelUnavailable`/`AdmissionUnavailable` (`ai_engine/errors.py`); Redis DB 1 = `F6_REDIS_DB` default (`settings.py:290`) |
| OQ-7 audit | spec §2, data-model §2 | `record_audit(action, actor, run_id, changes)` — `run_id=None` writes null; `AUDIT_ACTIONS` needs additive `"ai_suggestion"` (FR-007) |
| OQ-8 viewports | spec §2 | `viewports` absent from `AISuggestSerializer` → 400 if sent |
| OQ-9 verification | spec §2, tasks Phase 4 | Fake client injected at seam (test-only); live path uses real `OPENROUTER_API_KEY` |

## FR ↔ task coverage

FR-001→T005/T006 · FR-002→T005 · FR-003→T002/T003 · FR-004→T003 ·
FR-005→T001 · FR-006→T002 · FR-007→T008 · FR-008→T010 · FR-009→T004 ·
FR-010→T007 · FR-011→T015. No orphan FRs; no tasks without an FR.

## Boundary/isolation audit

- New F6 modules: `llm_access.py`, `ai_assist.py`, `page_context.py` —
  all inside `services/frontend_testing/` (charter §4 F6-owned).
- `llm_access.py` is the **only** planned `core_ai.ai_engine` importer;
  `test_boundaries.py` additions are additive allowlist entries in the
  F6-owned test file (charter §5 pattern, same as Spec 01/07 seams).
- No edits to: `services/test_generation/**`, `models/testgen.py`,
  `frontend_runner/**`, `frontend_tasks.py`, `docker_runner.py`,
  `docker-compose.yml`, `UPM_Project/`, runner guard/proxy/networks.
- `page_context.py` uses `validate_target_url` (L1) — public http/https
  :80/:443 only; no credentials; text extraction excludes
  script/style/`value` attributes.
- `ai_assist` response passes `validate_steps` before 200 → draft is
  guaranteed Spec-07-executable shape; `${secret:NAME}` confined to
  `fill.value`/`select.option` for declared names only.
- Assist path performs **zero** writes to `frontend_runs`,
  `frontend_secrets`, GridFS, or the Celery broker — only audit +
  gateway ledger + Redis daily counter.

## Known accepted residuals (documented, not blockers)

- DNS TOCTOU between L1 resolution and context `requests.get` — same
  trust class as existing L1 usage; context carries no credentials.
- Provider HTTP timeout is fixed at 120 s inside `ai_engine` (not
  modified); sync endpoint worst case documented; daily cap + error
  mapping bound the impact.
- `record_audit(run_id=None)` relies on schemaless doc — verified the
  writer stores the field as given.

## Result

Gate B artifacts are mutually consistent; all nine research OQs resolved
with traceable FR/task/contract coverage. Ready for owner approval →
Gate C (implementation) on explicit go-ahead.

## Gate C addendum (post-implementation)

- Implementation matches contracts: `AISuggestSerializer` field set
  disjoint from run creation; `AiScenarioSuggestView` returns 200 draft,
  writes `frontend_audit` `ai_suggestion` (`run_id:null`), creates no
  `frontend_runs` doc and enqueues nothing (verified live: mongo count
  72→72).
- Live evidence in `../verification.md`: 400/429/503 paths exercised
  against the real stack; 200 path blocked solely by invalid
  `OPENROUTER_API_KEY` (provider 401 → fail-closed 503), T012 open.
- tasks.md statuses updated; T001–T011, T013–T016 done; T012 blocked on
  credential, not code.
