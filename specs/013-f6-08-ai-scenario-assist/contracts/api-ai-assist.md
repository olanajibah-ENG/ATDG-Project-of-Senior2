# Spec 08 — Contract: AI Scenario Suggestions API

Base path (existing `core_ai` mount): `{{base}}/api/analysis/tests/projects/{{project_id}}`.
Auth/headers unchanged (`Authorization: Bearer {{token}}`).

This endpoint is **advisory only**: it returns a draft and persists
nothing except one `frontend_audit` doc. Execution is a separate,
existing call to `POST .../frontend-runs/` with `mode:"scenario"`.

## 1. Suggest endpoint

```
POST /api/analysis/tests/projects/<uuid:project_id>/ai-scenario-suggestions/
```

### Request

```json
{
  "target_url": "https://the-internet.herokuapp.com/login",
  "goal": "Log in with the test user and verify the secure area loads",
  "ownership_confirmed": true,
  "secret_names": ["TEST_PASS"],
  "context": "page"
}
```

| Field | Required | Rules |
|---|---|---|
| `target_url` | yes | public http/https :80/:443 (L1 `validate_target_url`) |
| `goal` | yes | string, 1–2000 chars |
| `ownership_confirmed` | yes | must be `true` |
| `secret_names` | no | ≤20 unique names, `^[A-Z][A-Z0-9_]{0,63}$` |
| `context` | no | `"none"` (default) or `"page"` |

Any other top-level field → 400. There is deliberately **no** `mode`,
`steps`, `secrets` (values), `viewports`, or `configuration` field.

### Response 200

```json
{
  "suggested_steps": [ { "action": "goto", "url": "/login" }, ... ],
  "warnings": [],
  "usage": {"model": "...", "prompt_tokens": 1234,
            "completion_tokens": 210, "calls": 1}
}
```

`suggested_steps` is a valid Spec 07 `steps[]` array (closed actions,
selector schema, `${secret:NAME}` refs only for declared
`secret_names`, only in `fill.value`/`select.option`). The client may
edit it, then execute:

```
POST /api/analysis/tests/projects/<uuid>/frontend-runs/
{"target_url": "...", "mode": "scenario", "ownership_confirmed": true,
 "allow_submit": true, "secrets": {"TEST_PASS": "..."},
 "steps": <suggested_steps, possibly edited>}
→ 202 + run doc   (existing Spec 07 contract — unchanged)
```

## 2. Errors

All errors use the existing envelope `{"error":{"code","message","details"}}`.

| HTTP | code | When |
|---|---|---|
| 400 | `validation_error` | serializer failure, bad `secret_names`, `ownership_confirmed` not true, `validate_target_url` rejection, unknown fields |
| 401 | `unauthorized` | missing/invalid UPM JWT (existing) |
| 404 | `not_found` | project missing/forbidden (`resource:"project"`), same as run routes |
| 429 | `rate_limited` | `F6_AI_DAILY_LIMIT` reached or gateway `QuotaExceeded` |
| 502 | `assist_invalid` | model output unparseable or fails `validate_steps`; details carry step index/field only — never model text |
| 503 | `service_unavailable` | Mongo/Redis down (fail closed), `GatewayUnavailable`, `ModelUnavailable`, missing `OPENROUTER_API_KEY`, `AdmissionUnavailable` |

No 5xx leaks provider messages; `assist_unavailable` may appear in
`details.code` for 503s originating in the LLM path.

## 3. Side effects (complete list)

- One `frontend_audit` doc, `action:"ai_suggestion"`, `run_id:null`
  (counts/model/tokens/status only).
- One ai_engine usage-ledger entry (`feature="f6"`,
  `purpose="scenario_assist"`) + quota reserve/settle/refund — standard
  gateway accounting.
- One Redis DB 1 counter increment `f6:ai:<user>:<date>`.
- **Nothing else**: no `frontend_runs` doc, no `frontend_secrets` doc,
  no Celery message, no runner container, no artifact.

## 4. Security contract

- Secret **values** never appear in the request, prompt, response,
  audit doc, or logs. `secret_names` carries names only; values are
  supplied later via `frontend-runs` → `frontend_secrets` (Spec 07).
- `${secret:NAME}` may appear in `suggested_steps` only for declared
  names and only in `fill.value`/`select.option`; post-validation by
  `scenario_validator.validate_steps` enforces this before the 200.
- Page context (`context:"page"`) is text-only, ≤16 000 chars, fetched
  once server-side under L1 rules; scripts, field values, and secrets
  are never collected; the pack is never returned to the client.
- `goal` and context are untrusted prompt input; the model cannot emit
  actions outside the closed set, cannot emit URLs for `goto` other
  than what step validation + the runner's same-origin/guard checks
  allow, and cannot trigger execution — the endpoint cannot create or
  dispatch runs by construction.
- Exactly 1 model call per request; no retries, no repair pass.
