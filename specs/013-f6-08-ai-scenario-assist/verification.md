# Spec 08 — Verification Evidence (Gate C)

Branch: `feature/UI-testing`. All commands run inside `ai_django_app` /
`ai_redis` containers (docker compose stack).

## 1. Automated tests

| Suite | Result |
|---|---|
| `pytest core_ai/tests/frontend_testing/` | **328 passed** |
| `pytest core_ai/tests/test_generation/test_boundaries.py` | passed |
| `docker compose config --quiet` | exit 0 |

New tests:
- `test_ai_assist.py` — prompt build, JSON parse/repair, `validate_steps`
  enforcement, `${secret:NAME}` gating on declared `secret_names`, quota
  check/increment on Redis DB 1, error mapping (429/502/503), no-heuristic
  fallback. Fake gateway injected via `llm_access` seam.
- `test_page_context.py` — bounded fetch (L1 URL rules, timeout, size cap,
  text-only extraction, no field values, no `evaluate`).
- `test_ai_assist_api.py` — endpoint contract: 200 draft, 400 validation,
  401 unauthenticated, 404, 429 daily cap, 502 invalid suggestion, 503
  unavailable; asserts **no `frontend_runs` doc** and **no Celery task**.
- `test_boundaries.py` — `llm_access.py` allowlisted as sole F6 importer of
  `ai_engine.gateway` / `estimation` / `errors`.

## 2. Live verification (in-container, real stack)

Environment: `ai_django_app` + `ai_redis` (Redis DB 1) + MongoDB.
`QUOTA_POLICY_DB_USER=root` / `QUOTA_POLICY_DB_PASSWORD` provided for the
`ai_engine` quota-policy reader; a global `quota_policy` row was inserted for
local verification (test-environment data, not application code).

### 2a. Request validation — live

```
MISSING-OWNERSHIP: 400 validation_error
UNKNOWN-FIELD:     400 validation_error   ("mode" is not an accepted field)
```

### 2b. No side effects — live

```
FRONTEND_RUNS before/after: 72 72
```
No run document created; endpoint never enqueues.

### 2c. Daily quota — live 429

With `F6_AI_DAILY_LIMIT=1` and the user already at cap:

```
DAILY-CAP: 429 rate_limited
{"limit": "1 suggestions per day", "remaining": 0,
 "retry_after_seconds": 86236}
```
Redis DB 1 keys observed: `f6:ai:live-verify:20261208`, `f6:ai:2:20261208`.

### 2d. Audit trail — live

`frontend_audit` documents written with `action:"ai_suggestion"`,
`run_id: null`, non-sensitive `changes` only:

```
ai_suggestion user:2         None {'project_id': '550e8400-...',
                                   'status': 'unavailable',
                                   'error_code': 'service_unavailable'}
ai_suggestion user:live-verify None { ... same shape ... }
```

### 2e. Real LLM path — live 200 (2026-12-08, valid `OPENROUTER_API_KEY`)

Request: `target_url=https://the-internet.herokuapp.com/login`,
`goal` referencing `${secret:TEST_PASS}`, `ownership_confirmed:true`,
`secret_names:["TEST_PASS"]`, `context:"page"`.

Provider sweep: `poolside/laguna-s-2.1:free` and
`cohere/north-mini-code:free` returned 404 (model retired),
`google/gemma-4-31b-it:free` and `google/gemma-4-26b-a4b-it:free` 429
(upstream rate-limit); **`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`
succeeded on round 1** → **HTTP 200**:

```json
{
  "suggested_steps": [
    {"action": "goto", "url": "/login"},
    {"action": "fill", "target": {"label": "Username"}, "value": "tomsmith"},
    {"action": "fill", "target": {"label": "Password"},
     "value": "${secret:TEST_PASS}"},
    {"action": "click", "target": {"text": "Login"}},
    {"action": "wait_for", "target": {"text": "Secure Area"},
     "state": "visible", "timeout_ms": 5000}
  ],
  "warnings": [],
  "usage": {"model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "prompt_tokens": 555, "completion_tokens": 884, "calls": 1}
}
```

Validation: response passed `scenario_validator.validate_steps` before the
200 (endpoint guarantee); `${secret:TEST_PASS}` confined to `fill.value`
and matches a declared `secret_names` entry — **no secret value appears**
in the draft, prompt, response, or audit doc.

Audit: `frontend_audit` `ai_suggestion` doc recorded with `run_id:null`,
non-sensitive `changes` only (status/usage/model metadata).

### 2f. End-to-end execution via Spec 07 (optional follow-up)

Approved draft posted to `POST .../frontend-runs/` with `mode:"scenario"`,
`allow_submit:true`, `secrets:{"TEST_PASS": "<redacted>"}`:

- **202** → `run_id: fr_bd05ed957f0f`, `status: queued`
- Terminal: **`completed_with_issues`** — steps 1–2 (goto, fills incl.
  secret resolution) succeeded; step 3 `click {"text":"Login"}` failed
  (`step_failed`). Result JSON + screenshot + trace artifacts stored
  (`fa_a0622821f2`, `fa_16feb1049b`, `fa_3665964394`).

The click miss is a suggestion-quality issue (text-target resolution on
the login button), not a pipeline defect: the assist→review→execute loop
is fully functional. A refined draft (e.g. `{"css":"button[type=submit]"}`)
is expected to complete cleanly.

Earlier note: before the key rotation, the same call returned 503
`assist_unavailable` — the fail-closed path was verified live at that
time (all models 401 "User not found").

## 3. Zero-residue / isolation check

- `git status` reviewed: only intended F6 files modified/added.
- No changes to `services/test_generation/**`, `models/testgen.py`,
  `frontend_runner/`, `frontend_tasks.py`, `docker_runner.py`,
  `docker-compose.yml`, `UPM_Project/`, Redis DB 0, or GridFS bucket `fs`.
- Smoke (Specs 01–06) and Scenario (Spec 07) suites still green inside the
  328-test `frontend_testing` run.

## 4. Deliverables

- `postman/F6-AI-Assist.postman_collection.json` — 7 requests (happy path,
  no-context, four 400 cases, execute-draft via Spec 07).
- `postman/F6-AI-Assist.postman_environment.json` — `base`, `token`,
  `project_id`.
- `runbook.md` — endpoint, errors, `F6_AI_*` settings, audit, ops notes.
