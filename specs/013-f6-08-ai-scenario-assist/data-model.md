# Spec 08 — Data Model

All state stays in existing F6 stores. **No new collections, no new
indexes, no `frontend_runs` writes** from the assist path.

## 1. Request → response (stateless; nothing persisted except audit)

### Request (`POST .../ai-scenario-suggestions/`)

```json
{
  "target_url": "https://the-internet.herokuapp.com/login",
  "goal": "Log in with the test user and verify the secure page loads",
  "ownership_confirmed": true,
  "secret_names": ["TEST_PASS"],
  "context": "page"
}
```

| Field | Type | Rules |
|---|---|---|
| `target_url` | string | required; `validate_target_url` L1 rules |
| `goal` | string | required, 1–2000 chars, no NUL |
| `ownership_confirmed` | bool | required, must be `true` |
| `secret_names` | string[] | optional, ≤20, deduped, `^[A-Z][A-Z0-9_]{0,63}$` |
| `context` | string | `"none"` (default) or `"page"` |

### Response 200

```json
{
  "suggested_steps": [
    {"action": "goto", "url": "/login"},
    {"action": "fill", "target": {"css": "#username"}, "value": "tomsmith"},
    {"action": "fill", "target": {"css": "#password"},
     "value": "${secret:TEST_PASS}"},
    {"action": "click", "target": {"css": "button[type=submit]"}},
    {"action": "expect_url", "contains": "/secure"}
  ],
  "warnings": [],
  "usage": {"model": "...", "prompt_tokens": 0, "completion_tokens": 0,
            "calls": 1}
}
```

- `suggested_steps` — normalized output of
  `scenario_validator.validate_steps`; identical shape to what
  `frontend-runs` accepts (user may edit before posting).
- `warnings` — non-fatal notes, e.g. `"page_context_unavailable"` when
  `context:"page"` fetch failed and the suggestion proceeded without it.
- `usage` — gateway-reported token counts + resolved model; `calls` is
  always `1`.

The draft is **not stored**. The user supplies `secrets` values later at
`frontend-runs` POST; `${secret:NAME}` refs in the draft are validated
against that run's `secrets` keys exactly as in Spec 07.

## 2. `frontend_audit` — additive action

`AUDIT_ACTIONS` gains `"ai_suggestion"`. One document per assist request:

```json
{
  "audit_id": ObjectId,
  "run_id": null,
  "action": "ai_suggestion",
  "actor": "user:2",
  "changes": {
    "project_id": "<uuid>",
    "status": "completed",
    "steps_count": 5,
    "model": "...",
    "prompt_tokens": 1234,
    "completion_tokens": 210,
    "error_code": null
  },
  "timestamp": "ISO-8601"
}
```

`status ∈ {completed, failed, quota_blocked, unavailable}`;
`error_code` carries the API error code on failure. **Never** stored:
goal text, prompt, page context, secret names, model raw output.

## 3. Redis DB 1 usage (prefix `f6:`)

New key pattern (daily quota only — no new DB, no DB 0):

```
f6:ai:<user_id>:<YYYYMMDD>   INCR + EXPIRE 86400   (limit F6_AI_DAILY_LIMIT)
```

Checked before the model call; incremented only when a call is actually
dispatched (post-validation). Redis unavailable → 503 (fail closed).

The ai_engine quota ledger/counters (MySQL policies + its own Redis)
additionally record the call under `feature="f6"`,
`purpose="scenario_assist"`, `owner_id=<user_id>` — unchanged gateway
behavior.

## 4. Page context pack (in-memory only)

Transient string ≤ `F6_AI_CONTEXT_MAX_CHARS` (16000): page title,
headings, link texts, form field metadata (label/type/required — never
`value`). Never persisted, never logged, never returned to the client;
exists only inside the prompt for the duration of the request.

## 5. New/changed settings (additive F6 block)

| Setting | Env | Default |
|---|---|---|
| `F6_AI_MODEL` | `F6_AI_MODEL` | `""` (gateway default model sweep) |
| `F6_AI_MAX_OUTPUT_TOKENS` | `F6_AI_MAX_OUTPUT_TOKENS` | `3000` |
| `F6_AI_DAILY_LIMIT` | `F6_AI_DAILY_LIMIT` | `20` |
| `F6_AI_CONTEXT_MAX_CHARS` | `F6_AI_CONTEXT_MAX_CHARS` | `16000` |
| `F6_AI_FETCH_TIMEOUT_SECONDS` | `F6_AI_FETCH_TIMEOUT_SECONDS` | `10` |
| `F6_AI_MAX_CONTEXT_BYTES` | `F6_AI_MAX_CONTEXT_BYTES` | `524288` |

## 6. Indexes / collections

None added. `frontend_runs`, `frontend_secrets`, `frontend_audit`,
`frontend_artifacts` schemas unchanged except the audit `action` enum
addition above.
