# Spec 08 — AI Scenario Assist Runbook

Scope: advisory `suggest_only` endpoint. It never creates a `frontend_runs`
document and never enqueues work. Execution stays on the Spec 07 pipeline
(`POST .../frontend-runs/` with `mode:"scenario"`).

## 1. Endpoint

```
POST /api/analysis/tests/projects/<uuid:project_id>/ai-scenario-suggestions/
Authorization: Bearer <token>
Content-Type: application/json
```

Request body (all fields per `contracts/api-ai-assist.md`):

| Field | Required | Notes |
|---|---|---|
| `target_url` | yes | http(s), no userinfo; SSRF-checked (L1). |
| `goal` | yes | natural-language goal, ≤ 2000 chars. |
| `ownership_confirmed` | yes | must be `true` (literal). |
| `secret_names` | no | list of `[A-Za-z_][A-Za-z0-9_]{0,63}` names only — never values. |
| `context` | no | `"page"` collects a bounded server-side text context pack; omit for none. |

Response `200`:

```json
{
  "suggested_steps": [ { "action": "goto", "url": "/login" }, ... ],
  "assumptions": ["..."],
  "warnings": ["..."],
  "model": "...",
  "usage": { "prompt_tokens": 0, "completion_tokens": 0 }
}
```

`suggested_steps` is **already validated** through `scenario_validator` and
contains only `${secret:NAME}` placeholders for declared `secret_names`. The
user reviews/edits, then executes via `POST .../frontend-runs/` with
`mode:"scenario"`, `secrets:{...}`, `allow_submit` as needed.

## 2. Error contract

| Status | `error.code` | Cause |
|---|---|---|
| 400 | `validation_error` | malformed body, unknown field, bad `secret_names`, `ownership_confirmed` missing/false, SSRF-blocked URL. |
| 401 | — | unauthenticated. |
| 404 | `not_found` | project missing or not accessible. |
| 429 | `rate_limited` | daily suggestion cap (`F6_AI_DAILY_LIMIT`, default 20/user/day). `details.retry_after_seconds` until midnight UTC. |
| 502 | `invalid_suggestion` | model returned steps that failed `scenario_validator` after one repair attempt. |
| 503 | `assist_unavailable` | LLM provider down / invalid key / quota exhausted at provider level. Fail-closed — no heuristic fallback. |

## 3. Configuration (`F6_AI_*` settings, env-overridable)

| Setting | Default | Meaning |
|---|---|---|
| `F6_AI_ENABLED` | `true` | master switch; `false` → 503 `assist_unavailable`. |
| `F6_AI_MODEL` | provider default | optional model pin. |
| `F6_AI_MAX_OUTPUT_TOKENS` | `3000` | completion cap sent to gateway. |
| `F6_AI_TIMEOUT_SECONDS` | `60` | per-call timeout. |
| `F6_AI_DAILY_LIMIT` | `20` | suggestions per user per UTC day (Redis DB 1, key `f6:ai:<user_id>:<yyyymmdd>`). |
| `F6_AI_MAX_STEPS` | `25` | hard cap on suggested steps (validator also applies). |

Quota is checked **before** the model call and incremented on every attempt
that reaches the LLM layer (success and failure both count — prevents abuse
via forced errors).

## 4. Audit

Every call writes one `frontend_audit` doc with `action:"ai_suggestion"`,
`run_id:null`, and non-sensitive `changes`:
`{project_id, status, error_code?, model?, usage?}`. Goal text, target URL,
and step content are **not** stored.

## 5. Operations / troubleshooting

- **503 `assist_unavailable` with provider 401**: the configured
  `OPENROUTER_API_KEY` is invalid or the account is gone — rotate the key.
  Verify with any OpenRouter call; check container logs for
  `frontend_testing.llm_access` lines.
- **429 `rate_limited`**: expected under `F6_AI_DAILY_LIMIT`; counter lives in
  Redis DB 1 (`ai_redis` service) — inspect `redis-cli -n 1 keys 'f6:ai:*'`.
- **502 `invalid_suggestion`**: model produced un-runnable steps twice.
  Tighten `goal`, or lower `F6_AI_MAX_OUTPUT_TOKENS` if output is truncated.
- **Context fetch issues**: `context:"page"` adds up to ~16K chars of
  text-only page metadata fetched server-side under L1 URL rules (10s, 512KB,
  no `evaluate`, no field values). If the site blocks fetches, omit `context`
  — suggestions still work from `goal` alone.

## 6. Security invariants (do not regress)

- Only `llm_access.py` may import `ai_engine.*`; boundary tests enforce it.
- Secret **values** never leave the server to the model; only placeholder
  strings in the returned steps.
- The endpoint performs no browser/runner work and touches only Redis DB 1
  and `frontend_audit` — never `frontend_runs`, never Celery, never Redis DB 0.
