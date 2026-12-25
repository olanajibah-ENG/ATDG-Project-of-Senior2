# Spec 08 — Gate A Research: AI Scenario Assist

Date: 2026-12-08. Branch: `feature/UI-testing`. Sources: `docs/f6/F6_CHARTER.md`
(§7 Phase 3 Errata — authoritative re-scope of the Spec Kit's Spec 08/09/10),
`F6_Frontend_Testing_Final_Spec_Kit.pdf` (Specs 08–10 sections, API contract
pages 15–16), `F6_Frontend_Developer_Handoff.pdf` (Mode C), and the shipped
Specs 01–07 code.

## 1. What Spec 08 requires (charter errata, verbatim scope)

- **In**: an assist endpoint that suggests `steps[]` drafts from
  `goal` + `target_url` + `ownership_confirmed` + optional bounded internal
  page context. Default flow is `suggest_only`: return a draft → user
  reviews/edits → user posts approved steps to the **existing** Spec 07
  pipeline (`POST .../frontend-runs`, `mode: "scenario"`, 202).
- **Out**: standalone user-facing `observe` mode (cancelled — no
  `mode:"observe"`, no `forms[]`/`suggested_steps[]` run-report fields, no
  `frontend_runner/modes/observe.py`); `vision`/visual regression
  (deferred); old Spec 09 AI input values (deferred); autonomous execution
  of AI plans (execution stays user-initiated through Spec 07).
- **Page context**: limited collection survives only as an internal
  helper/context pack inside existing security/network boundaries —
  same L1/L2 URL rules, no private/metadata targets, **no `evaluate`**.
- **Unchanged**: Smoke (Specs 01–06) and Scenario (Spec 07) runtime
  behavior; no changes to run execution, runner contract, secrets
  lifecycle, docker-compose, urls.py semantics beyond additive routes.

## 2. What already exists (Specs 01–07)

| Component | State relevant to Spec 08 |
|---|---|
| `POST .../tests/projects/<uuid>/frontend-runs/` (`CreateRunView`) | 202 path complete: serializer → `_normalize_run_config` → rate limit → run doc → `frontend_secrets` store → `f6.run_smoke` dispatch. This is the **execution** endpoint the assist flow feeds; unchanged. |
| `scenario_validator.py` | Closed action set, selector schema, `${secret:NAME}` refs allowed **only** in `fill.value`/`select.option`, 1–30 steps, per-mode field matrix. An AI draft must pass this same validator before the user can run it — the assist response should already be in normalized step shape. |
| `secrets.py` + `frontend_secrets` | Fernet-encrypted store; only `${secret:NAME}` references travel through run docs/Celery/run spec; `F6_SECRETS_B64` env injection; `redact_*` before artifact ingestion; delete after terminal. |
| `frontend_test_views.py` | `F6APIView` (UpmJWTAuthentication), `_ensure_project`, `RateLimiter` (Redis DB 1 `f6:`), `ApiError`→HTTP mapping, audit via `record_audit`. New assist view should reuse all of these. |
| `frontend_test_serializer.py` | `CreateRunSerializer` flat+legacy shapes; a sibling `AIAssistSerializer` (or extension) is additive. |
| `ai_engine/gateway.py` `LLMGateway` | Quota-aware call path already exists: `call_model_ex(feature, purpose, job_id, record_id, attempt, owner_id, model, messages, estimate_input_tokens, max_output_tokens)` — reserves quota via `EffectivePolicyResolver`+`QuotaCounters` (MySQL quota policies, Redis counters), settles/refunds, appends every attempt to the ledger; `call_text` is the simpler legacy wrapper. Errors: `QuotaExceeded`, `GatewayUnavailable`, `ModelUnavailable`, `AdmissionUnavailable`. |
| `ai_engine/llm_client.py` | OpenRouter client; `timeout=120` s per HTTP call; `OPENROUTER_API_KEY` required; `TESTGEN_LLM_MODEL` convention exists (F1). |
| `test_generation/llm_facade.py` `LLMFacade` | F1's attempt-recording facade — **not reusable by F6** (see §4). |

## 3. How the two endpoints connect (target design)

```
POST /api/core_ai/tests/projects/<uuid>/ai-scenario-suggestions/   → 200 draft
POST /api/core_ai/tests/projects/<uuid>/frontend-runs/            → 202 run
```

1. Assist request: `{target_url, goal, ownership_confirmed:true,
   context?: "auto"|"none", secret_names?: [...], viewports?}` —
   authenticated, project-checked, rate-limited exactly like run creation.
2. Backend builds a bounded prompt: system rules (closed action set,
   selector schema, same-origin `goto`, ≤1 submit, secrets only as
   `${secret:NAME}` placeholders) + user payload (goal, sanitized page
   context if requested, allowed secret **names** — never values).
3. One (or bounded N) `LLMGateway.call_model_ex(feature="f6",
   purpose="scenario_assist", owner_id=<user>)` call; response parsed as
   JSON, then **re-validated through `scenario_validator.validate_steps`**
   before returning. Anything invalid → 502/422-style `assist_invalid`
   error or a sanitized partial — decision in Gate B (OQ-4).
4. 200 response: `{suggested_steps: [...], warnings: [...],
   ai_values: {status, calls, model}}`-style metadata (exact shape is a
   Gate B decision). No run doc, no Celery task, no Mongo `frontend_runs`
   write, no secrets stored.
5. User reviews/edits and posts the steps to `frontend-runs` with
   `mode:"scenario"` — the existing Spec 07 path stores secrets,
   dispatches `f6.run_smoke`, executes deterministically. The runner never
   knows AI was involved.

This satisfies "AI proposes, deterministic engine executes" and keeps the
Spec 07 security posture (guards, budgets, secret hygiene) fully intact —
the assist endpoint is advisory-only.

## 4. Boundary constraints discovered (must shape the design)

- **F6 cannot import `ai_engine` today.** `tests/frontend_testing/
  test_boundaries.py` `F6_SHARED_ALLOWED` lists only mongo_utils, the
  `upm_access` seam targets, F6 unified modules, and the F6 package.
  `core_ai.ai_engine.*` and `core_ai.services.test_generation.llm_facade`
  are both forbidden imports for `services/frontend_testing/`.
- **F1's `LLMFacade` is unusable**: it lives inside
  `services/test_generation` (forbidden to F6 except the two auth/project
  functions re-exported by `upm_access.py`) and is coupled to F1 attempt
  repos (`test_attempts`), job ids, and record ids that have no meaning
  for an F6 assist call.
- **Required additive change (Gate B scope)**: a new F6 seam module,
  e.g. `services/frontend_testing/llm_access.py`, mirroring the
  `upm_access.py` pattern — the *only* F6 file allowed to import
  `core_ai.ai_engine.gateway` (+ `estimation`, `errors`), re-exporting a
  narrow `suggest_steps(...)` function. Plus additive allowlist lines in
  the F6-owned `test_boundaries.py` (F6 test file — editable) naming that
  one file, exactly like the Spec 01 seam precedent. `test_boundaries.py`
  (F1's) already tolerates the F6 seam via `SHARED_ALLOWED` additions made
  in Spec 07 — same pattern applies if the seam is imported by view code.
- **Quota/ledger**: `call_model_ex` already enforces per-owner token
  quotas and writes usage ledger entries with `feature="f6"`,
  `purpose="scenario_assist"` — no new quota plumbing needed, but the
  feature/purpose strings and any F6-specific daily cap are Gate B
  decisions.

## 5. Secrets handling for AI suggestions (no leakage)

- Secret **values never reach the model**. The assist request may carry
  `secret_names` (names only, matching `^[A-Z][A-Z0-9_]{0,63}$`) so the
  model can emit `${secret:NAME}` placeholders that will validate at run
  POST time; or the user simply adds secrets later — placeholders in a
  draft for undefined names already fail `validate_steps` at execution,
  which is correct fail-closed behavior.
- The suggestion **response** contains only `${secret:NAME}` reference
  strings — identical to what Spec 07 already accepts in `fill.value` /
  `select.option`. `scenario_validator` rejects secret refs everywhere
  else, so the draft is constrained by construction.
- Assist endpoint must **not** accept a `secrets` value map (that stays
  exclusive to `frontend-runs` POST → `frontend_secrets`); if it did,
  plaintext would transit a second path with no TTL store. Open question
  OQ-3 confirms this split.
- Prompt construction must treat `goal` and page context as untrusted
  text (prompt-injection surface): the system prompt fixes the output
  contract; output is schema-validated and step-validated regardless of
  what the model says. Kit Spec 09 rule carries over: "AI cannot output
  selectors-as-code, URLs, or actions" — here it means output must be
  plain scenario JSON within the closed action set; `goto` URLs are
  re-checked same-origin by the runner guard anyway.

## 6. Caps, timeouts, fallback (proposed defaults → Gate B)

- **Calls**: 1 model call per suggestion request (no retry loop inside
  the request); optional bounded second call only if Gate B wants a
  repair pass — kit precedent was ≤3 calls/run for observe+AI.
- **Tokens**: `max_output_tokens` bounded (e.g. `F6_AI_MAX_OUTPUT_TOKENS`,
  default ~2000–4000); input estimate via
  `ai_engine.estimation.estimate_input_tokens`; context pack hard-capped
  (chars/pages) before prompting.
- **Timeouts**: provider HTTP timeout is 120 s (`llm_client`) — too long
  for a synchronous API; Gate B decides request-level budget
  (`F6_AI_TIMEOUT_SECONDS`, suggestion: 20–30 s) and whether the endpoint
  is sync (simplest, matches 200-draft contract) or queued.
- **Rate limits**: reuse `RateLimiter` per-user/project/host rules on
  Redis DB 1 `f6:` + a dedicated per-user daily assist counter
  (`F6_AI_DAILY_LIMIT`, kit precedent: per-user daily cap).
- **Fallback**: on `QuotaExceeded` → 429-style `rate_limited`/`quota`
  error; `GatewayUnavailable`/`ModelUnavailable`/timeout → 503
  `service_unavailable` with a stable code (e.g. `assist_unavailable`).
  **No heuristic fallback** — the cancelled observe heuristics do not
  exist, and silently returning a degraded draft would violate
  suggest-only transparency. (Kit's "AI failure never changes status"
  applied to observe runs; here there is no run at all, so a clean error
  is the honest fallback.) Audit every attempt via `record_audit` +
  gateway ledger (`feature="f6"`).

## 7. Page-context helper (internal only)

- Optional, off by default (`context:"none"` default or explicit opt-in).
- Candidate implementations for Gate B:
  - (a) **Server-side fetch** in `ai_web`: GET the target URL with the
    same L1 validation (`validate_target_url`) + private-IP/metadata
    blocklist, size-capped HTML→text extraction. Cheap, synchronous, but
    only sees raw HTML — no JS-rendered DOM.
  - (b) **Runner context-pack mode**: a bounded Playwright pass inside
    the existing `atdg-f6-runner` container producing a sanitized
    text/DOM-outline pack. Sees rendered DOM, reuses guard/proxy/networks
    for free, but adds latency + a new runner mode (must not be
    user-facing `observe`).
- Either way: output is **text only** (visible text, link texts, form
  field labels/types — no `evaluate`, no scripts, no secrets), size-capped,
  and treated as untrusted prompt input. Password/payment/file/captcha
  field *values* are never collected; field metadata only.
- Whatever is chosen must keep the L1/L2 boundary: the context fetcher is
  subject to the same URL rules as run targets (public http/https :80/:443
  only), and must not become a general-purpose fetch proxy.

## 8. Open questions for Gate B

- **OQ-1 Route shape**: exact path
  (`tests/projects/<uuid>/ai-scenario-suggestions/` vs
  `frontend-runs/assist/`), HTTP method (POST, since `goal` is a body),
  and whether it lives in `frontend_test_views.py` or a new F6 view
  module (boundary test allowlist implications).
- **OQ-2 Context mechanism**: server-side fetch (a) vs runner context
  pack (b) vs both-behind-flag; default on/off; size caps; whether
  `ownership_confirmed` gates context collection too.
- **OQ-3 Request/response contract**: exact fields (`goal` required?
  max length; `secret_names` allowed? `viewports` relevance — steps are
  viewport-agnostic until execution); response envelope and error codes
  (`assist_invalid`, `assist_unavailable`, `quota_exceeded`?).
- **OQ-4 Invalid-model-output policy**: hard 502 on validation failure vs.
  best-effort sanitized subset vs. one bounded repair call. Must the
  response include per-step validation warnings?
- **OQ-5 LLM seam**: confirm `llm_access.py` seam + allowlist edits;
  `feature`/`purpose` strings; model selection (`TESTGEN_LLM_MODEL` reuse
  vs new `F6_AI_MODEL`); strict-model behavior.
- **OQ-6 Caps**: exact defaults for calls/request, daily per-user cap,
  output tokens, context size, request timeout; sync vs async response.
- **OQ-7 Audit/ledger**: what lands in `frontend_audit` (suggestion
  requested/completed/failed — never the prompt or page content?) and
  reliance on `ai_engine` usage ledger entries.
- **OQ-8 Multi-viewport**: suggestions are viewport-agnostic `steps[]`;
  confirm no viewport-specific generation (execution replays per
  viewport per Spec 07).
- **OQ-9 Fixture/verification**: no live AI key in CI — verification
  strategy (real OpenRouter call with `OPENROUTER_API_KEY`, or documented
  manual evidence; boundary/unit tests with fake client allowed only in
  tests per charter §1).

## 9. Files Spec 08 would touch (later gates — not now)

**New (F6-owned):**
- `core_ai/services/frontend_testing/ai_assist.py` (or `scenario_assist.py`)
- `core_ai/services/frontend_testing/llm_access.py` (seam)
- optional `core_ai/services/frontend_testing/page_context.py`
- `core_ai/tests/frontend_testing/test_ai_assist*.py`
- `specs/013-f6-08-ai-scenario-assist/postman/` additions

**Modified (F6-owned / additive):**
- `core_ai/views/frontend_test_views.py` or new view + `urls.py` (additive
  F6 block), `frontend_test_serializer.py` (additive fields/serializer)
- `core_ai/tests/frontend_testing/test_boundaries.py` — allowlist the
  `llm_access` seam file
- `Ai_project/Ai_project/settings.py` — `F6_AI_*` settings (additive block)

**Shared files:** `urls.py`, `settings.py`, possibly `requirements.txt`
(only if a new dep is truly needed — `cryptography`/`requests` already
present). `docker-compose.yml` expected **unchanged** unless the runner
context-pack option (OQ-2b) is chosen.

**Never touched:** Feature 1 paths, `UPM_Project/`, Redis DB 0, `fs`
GridFS bucket, `frontend_runner` runtime contract, Spec 07 scenario
semantics, guard/proxy/network isolation.
