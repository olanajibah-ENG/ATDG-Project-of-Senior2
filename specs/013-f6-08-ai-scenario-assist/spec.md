# Spec 08 — AI Scenario Assist

**Feature**: F6 Frontend UI Testing (Playwright) — Phase 3, re-scoped per
Charter §7 Phase 3 Errata (2026-12-08).
**Branch**: `feature/UI-testing`. **Charter**: `docs/f6/F6_CHARTER.md`.
**Status**: Gate B draft — implementation not authorized until Gate C approval.
**Supersedes**: Spec Kit Spec 08 (Observe) — cancelled; Spec 09 (AI values) —
deferred; Spec 10 (Vision) — deferred.

---

## 1. Purpose

Add an **advisory** AI endpoint that turns a natural-language `goal` plus
`target_url` into a draft `steps[]` scenario the user can review, edit,
and then execute through the **unchanged** Spec 07 pipeline
(`POST .../frontend-runs`, `mode:"scenario"` → 202).

The assist endpoint:

- never creates a `frontend_runs` doc, never enqueues a Celery task,
  never touches the runner, docker, proxy, or networks;
- never sees plaintext secret values — only optional `secret_names`
  (names only) so the model may emit `${secret:NAME}` placeholders;
- treats `goal` and any page context as untrusted input; output is
  re-validated through `scenario_validator.validate_steps` before return;
- fails cleanly (429 quota / 503 unavailable / 502 invalid suggestion)
  with **no heuristic fallback** — there is no degraded draft mode.

Out of scope: observe mode, form models, `suggested_steps`/`forms`
report fields, vision, AI input values, autonomous execution, any
change to Smoke (Specs 01–06) or Scenario (Spec 07) runtime behavior.

## 2. Binding resolved decisions (Gate A OQ resolutions)

- **OQ-1 — Route**: `POST /api/analysis/tests/projects/<uuid:project_id>/
  ai-scenario-suggestions/` (the `core_ai` urlconf is mounted at
  `api/analysis/`; the new pattern `tests/projects/<uuid>/
  ai-scenario-suggestions/` is added inside it). Response **200** with a
  draft payload. No run doc, no Celery dispatch, no rate-limit run
  counters — assist has its own daily quota (§OQ-6). Execution remains
  exclusively via `POST .../frontend-runs/` (`mode:"scenario"` → 202).
- **OQ-2 — Page context**: optional, **off by default**
  (`context:"none"`). `context:"page"` triggers a bounded server-side
  fetch in `ai_web`: single GET of `target_url` after
  `validate_target_url` (L1: public IP, http/https, :80/:443 only),
  timeout ≤10 s, body ≤512 KiB, `text/html` only, visible-text
  extraction capped at `F6_AI_CONTEXT_MAX_CHARS` (default 16000). The
  pack contains **text + structural hints only** (title, headings, link
  texts, form field labels/types/required — never values, never scripts,
  never `evaluate`). It is untrusted prompt input. Residual DNS-rebinding
  TOCTOU between L1 resolution and `requests` fetch is documented and
  accepted (same trust class as all L1 checks; L3 egress proxy does not
  cover `ai_web` — noted in plan risks).
- **OQ-3 — Request/response contract**: see `contracts/api-ai-assist.md`.
  Request fields: `target_url` (required), `goal` (required, ≤2000
  chars), `ownership_confirmed` (must be `true`), `secret_names`
  (optional list ≤20, `^[A-Z][A-Z0-9_]{0,63}$` each), `context`
  (`"none"|"page"`, default `"none"`). No `secrets` value map, no
  `steps`, no `viewports`, no `mode` — unknown fields → 400.
  Response 200: `{suggested_steps, warnings, usage{model,
  prompt_tokens, completion_tokens, calls}}`. Secret placeholders may
  appear only where Spec 07 allows them (`fill.value`,
  `select.option`) and only for names present in `secret_names`.
- **OQ-4 — Invalid model output**: parse failure, schema violation, or
  `validate_steps` rejection → **502 `assist_invalid`**. No repair call,
  no partial draft, no model text echoed in the error.
- **OQ-5 — LLM seam**: new F6-owned
  `core_ai/services/frontend_testing/llm_access.py` — the **sole** F6
  module importing `core_ai.ai_engine.{gateway,estimation,errors}`.
  It exposes one function `suggest_steps(goal, target_url, context_pack,
  secret_names, owner_id) -> dict` that calls
  `LLMGateway().call_model_ex(feature="f6", purpose="scenario_assist",
  job_id=None, record_id=None, attempt=1, owner_id=str(user_id),
  model=settings.F6_AI_MODEL or None, messages=prompt_messages(...),
  estimate_input_tokens=estimate_input_tokens(messages, model),
  max_output_tokens=settings.F6_AI_MAX_OUTPUT_TOKENS)`. Input estimate
  uses `ai_engine.estimation.estimate_input_tokens`. All quota/ledger/
  error semantics (`QuotaExceeded`, `GatewayUnavailable`,
  `ModelUnavailable`, `AdmissionUnavailable`) come from the gateway
  unchanged.
- **OQ-6 — Caps & fallback**: exactly **1** model call per request (no
  retry inside the request). `F6_AI_MAX_OUTPUT_TOKENS` default 3000;
  `F6_AI_DAILY_LIMIT` default 20 suggestions/user/day enforced by a Redis
  DB 1 `f6:` counter (`INCR` + `EXPIRE`, fail closed on Redis outage →
  503); context pack ≤16000 chars; per-request wall-clock bounded by the
  provider timeout (120 s, `ai_engine` unchanged — documented). Mapping:
  `QuotaExceeded`/daily-cap hit → 429 `rate_limited`; `GatewayUnavailable`
  /`ModelUnavailable`/`OPENROUTER_API_KEY` missing → 503
  `service_unavailable` (`assist_unavailable` detail code);
  validation failures → 400; invalid model output → 502 `assist_invalid`.
- **OQ-7 — Audit**: `frontend_audit` gains additive action
  `"ai_suggestion"`; one doc per request outcome with `run_id: null`,
  `actor: "user:{id}"`, `changes` limited to
  `{project_id, status: "completed"|"failed"|"quota_blocked"|"unavailable",
  steps_count, model, prompt_tokens, completion_tokens, error_code}` —
  **never** the goal text, prompt, page context, or secret names.
- **OQ-8 — Viewports**: suggestions are viewport-agnostic `steps[]`;
  `viewports` is not an accepted field (execution replays per viewport
  per Spec 07). A mobile-specific hint belongs in `goal` free text.
- **OQ-9 — Verification**: unit tests inject a fake `call_model_ex`
  client through `llm_access` (test-only fake, no product mocks); Gate C
  live evidence uses the real `OPENROUTER_API_KEY` when available, else
  documented manual/Postman evidence — same evidence rules as Spec 07.

## 3. User stories

- **US1 — Draft generation**: as an F6 API client I POST a goal +
  target_url (+ optional page context) and receive a 200 response with
  `suggested_steps[]` already in Spec 07 step shape; invalid requests →
  400 before any model call.
- **US2 — Safe secrets**: the model can reference `${secret:NAME}` only
  for names I declare in `secret_names`; values are supplied later at
  `frontend-runs` POST and never transit the assist path.
- **US3 — Bounded cost**: quota gateway + daily cap + token cap bound
  spend; quota exhaustion → clean 429, provider failure → clean 503.
- **US4 — Zero regression**: Smoke and Scenario runtime, runner,
  docker-compose, Feature 1, UPM, Redis DB 0, `fs` bucket all untouched;
  boundary tests prove the seam is the only `ai_engine` importer.

## 4. Functional requirements

- **FR-001** New route + view `AiScenarioSuggestView(F6APIView)` in
  `views/frontend_test_views.py` (or sibling F6 view module — decided:
  same file, additive block): auth, `_ensure_project`, request
  validation via new `AISuggestSerializer`, audit, error mapping.
- **FR-002** `AISuggestSerializer` (additive in
  `frontend_test_serializer.py`): fields per OQ-3; strict unknown-field
  rejection (DRF default); `ownership_confirmed is True` required.
- **FR-003** `services/frontend_testing/ai_assist.py` (new, F6-owned):
  orchestrates validate_target_url → optional `page_context` fetch →
  prompt build → `llm_access.suggest_steps` → JSON parse →
  `validate_steps(..., secret_names=...)` → normalized response.
  Prompt-injection defenses: system prompt fixes output contract; all
  output re-validated; no model text echoed on failure.
- **FR-004** `services/frontend_testing/page_context.py` (new,
  F6-owned): bounded fetch+extract per OQ-2; returns text pack or
  `None`; fetch failure degrades to `context:"none"` behavior with a
  `warnings[]` entry (context is best-effort; the suggestion still
  proceeds — decided: yes, warn-not-fail, since context is optional
  enrichment, not correctness).
- **FR-005** `services/frontend_testing/llm_access.py` (new, F6-owned
  seam): sole importer of `core_ai.ai_engine.{gateway,estimation,errors}`;
  wraps `LLMGateway.call_model_ex` with `feature="f6"`,
  `purpose="scenario_assist"`; maps gateway exceptions to F6 errors.
- **FR-006** Daily quota: `F6_AI_DAILY_LIMIT` Redis DB 1 `f6:` counter,
  checked before the model call, incremented on dispatch; fail closed.
- **FR-007** Audit action `"ai_suggestion"` added to `AUDIT_ACTIONS`
  (additive edit in `frontend_audit_repo.py`, F6-owned).
- **FR-008** Boundary tests: `tests/frontend_testing/test_boundaries.py`
  allowlists `llm_access.py` as the sole `ai_engine` importer (additive);
  new test asserts no other F6 file imports `core_ai.ai_engine` and that
  `ai_assist`/`page_context` contain no `evaluate` usage (source scan).
- **FR-009** `settings.py` additive F6 block: `F6_AI_MODEL` (default
  `""` → gateway default sweep), `F6_AI_MAX_OUTPUT_TOKENS` (3000),
  `F6_AI_DAILY_LIMIT` (20), `F6_AI_CONTEXT_MAX_CHARS` (16000),
  `F6_AI_FETCH_TIMEOUT_SECONDS` (10), `F6_AI_MAX_CONTEXT_BYTES` (524288).
- **FR-010** `urls.py` additive F6 block: one new `path(...)` line.
- **FR-011** Postman collection additions under
  `specs/013-f6-08-ai-scenario-assist/postman/` (new folder) covering
  200 draft, 400 matrix, 429/503/502 paths.

## 5. Success criteria

- **SC-001**: valid POST → 200 with `suggested_steps[]` passing
  `validate_steps`; steps contain only closed actions/selectors;
  `${secret:NAME}` refs limited to declared `secret_names`.
- **SC-002**: draft posts unchanged to `frontend-runs` → 202 → run
  executes via existing Spec 07 path (live Gate C evidence on
  the-internet.herokuapp.com/login).
- **SC-003**: no `frontend_runs` doc, no Celery message, no Redis run
  counters created by the assist call (verified via mongo/redis dumps).
- **SC-004**: secret value never appears in prompt, response, audit doc,
  or logs — proof via grep across Mongo/Redis/log capture in Gate C.
- **SC-005**: quota paths — daily cap → 429; gateway `QuotaExceeded` →
  429; provider down → 503; malformed model JSON → 502; all without
  heuristic output.
- **SC-006**: boundary tests green; `docker compose config --quiet`
  clean; zero diff outside F6-owned/additive-F6 files.

## 6. Edge cases

- `secret_names` contains a name the model didn't use → fine (names are
  advisory only).
- Model emits `${secret:NAME}` for undeclared name → 502
  `assist_invalid` (post-validation rejection).
- `context:"page"` target unreachable/blocked → warning + proceed without
  context (never fail the suggestion on context fetch alone).
- Empty/whitespace `goal` → 400. `goal` >2000 chars → 400.
- `ownership_confirmed` absent/false → 400 (same bar as scenario runs —
  assist can fetch page context, so it inherits the ownership attestation).
- Duplicate/blank `secret_names` entries → dedupe; invalid name → 400.
- Model returns valid JSON but zero steps → 502 `assist_invalid`.
- Redis down during daily-cap check → 503 `service_unavailable`
  (fail closed, charter §8).
