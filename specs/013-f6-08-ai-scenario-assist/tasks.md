# Spec 08 — Tasks: AI Scenario Assist

**Status** — Gate C complete. Live 200 + end-to-end execution verified (verification.md §2e–2f); all tasks done.

Conventions: `[ ]` pending. All work F6-owned or additive-marked;
Feature-1 files, `UPM_Project/`, Redis DB 0, `fs` bucket,
`docker-compose.yml`, runner contract untouched.

## Phase 1 — LLM seam & assist core (US1, US3)

- [x] **T001** `core_ai/services/frontend_testing/llm_access.py` (new):
  sole F6 importer of `core_ai.ai_engine.{gateway,estimation,errors}`;
  `suggest_steps(...)` → `LLMGateway().call_model_ex(feature="f6",
  purpose="scenario_assist", job_id=None, record_id=None, attempt=1,
  owner_id, model=F6_AI_MODEL or None, messages, estimate_input_tokens,
  max_output_tokens=F6_AI_MAX_OUTPUT_TOKENS)`; returns
  `{text, model, prompt_tokens, completion_tokens}`.
- [x] **T002** `core_ai/services/frontend_testing/ai_assist.py` (new):
  `suggest()` orchestration — prompt build (fixed JSON contract,
  untrusted-data delimiters), optional context pack, JSON extraction
  (raw + fenced), `validate_steps(secret_names=...)` re-validation,
  typed errors `AssistQuotaExceeded`/`AssistUnavailable`/`AssistInvalid`,
  daily-quota check/increment on Redis DB 1 `f6:` (fail closed).
- [x] **T003** `core_ai/services/frontend_testing/page_context.py`
  (new): `collect(target_url)` — `validate_target_url` gate, bounded
  `requests.get` (timeout/bytes caps), stdlib HTML→text extraction
  (no scripts/styles/values; labels/types/required only), truncate to
  `F6_AI_CONTEXT_MAX_CHARS`; returns `(pack|None, warning|None)`.
- [x] **T004** `settings.py` additive F6 block: `F6_AI_MODEL` (`""`),
  `F6_AI_MAX_OUTPUT_TOKENS` (3000), `F6_AI_DAILY_LIMIT` (20),
  `F6_AI_CONTEXT_MAX_CHARS` (16000), `F6_AI_FETCH_TIMEOUT_SECONDS` (10),
  `F6_AI_MAX_CONTEXT_BYTES` (524288).
- [x] **T005** `serializers/frontend_test_serializer.py` additive:
  `AISuggestSerializer` (target_url, goal≤2000, ownership_confirmed,
  secret_names≤20 regex, context∈{none,page}).

## Phase 2 — API wiring & audit (US1, US2, US4)

- [x] **T006** `views/frontend_test_views.py` additive F6 block:
  `AiScenarioSuggestView(F6APIView)` — project check, serializer,
  `validate_target_url`, secret_names normalization, daily quota, call
  `ai_assist.suggest`, `record_audit("ai_suggestion", ...)`, 200 draft;
  error mapping 400/429/502/503; assert no run doc / no send_task.
- [x] **T007** `urls.py` additive F6 block: one `path(...)` for
  `tests/projects/<uuid:project_id>/ai-scenario-suggestions/`.
- [x] **T008** `frontend_audit_repo.py` additive: `AUDIT_ACTIONS` +=
  `"ai_suggestion"`; `run_id=None` docs allowed.
- [x] **T009** Unit tests `test_ai_assist.py` (fake `call_model_ex`
  injected via seam), `test_page_context.py` (HTML fixtures, caps,
  blocked URL), `test_ai_assist_api.py` (200/400/429/502/503 matrix +
  no-run/no-task assertions).

## Phase 3 — Boundary & regression (US4)

- [x] **T010** `tests/frontend_testing/test_boundaries.py` additive:
  include new modules in F6 file scan; new tests — sole `ai_engine`
  importer is `llm_access.py`; no `evaluate`/`observe` markers in
  `ai_assist.py`/`page_context.py`/`llm_access.py`.
- [x] **T011** Regression: full `pytest core_ai/tests/frontend_testing/`
  + `test_generation/test_boundaries.py` green; `docker compose config
  --quiet`; confirm zero diff in Feature 1 / UPM / compose / runner.

## Phase 4 — Gate C live verification

- [x] **T012** Live 200: real `OPENROUTER_API_KEY` POST with goal
  "log in and verify dashboard" on the-internet.herokuapp.com →
  `suggested_steps` validate; then POST draft to `frontend-runs` →
  202 → run `completed`/`completed_with_issues` per steps.
- [x] **T013** Live negatives: bad goal/ownership → 400; undeclared
  `${secret:NAME}` in forced-bad model path or n/a → document; daily
  cap → 429 (loop or lowered `F6_AI_DAILY_LIMIT`); provider error → 503.
- [x] **T014** Leakage proof: grep goal/prompt/context/secret-name
  absence in `frontend_audit` `ai_suggestion` docs, logs; confirm no
  `frontend_runs` doc created by assist call (mongo count before/after).
- [x] **T015** Postman collection `postman/F6-AI-Assist.*` exercised;
  `runbook.md` written; `verification.md` raw evidence; cleanup check
  (no residue; services healthy).

## Phase 5 — Consistency check

- [x] **T016** Cross-check spec.md FRs ↔ tasks ↔ plan ↔ contracts ↔
  data-model; every OQ resolution traceable; update checklists.
