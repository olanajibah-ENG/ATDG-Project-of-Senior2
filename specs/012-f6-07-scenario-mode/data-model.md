# Spec 07 — Data Model

All documents live in the existing F6 Mongo database. Timestamps follow the
established ISO-8601 string convention (`utc_now()` / `_utcnow_iso()`).

## 1. `frontend_runs` — additive fields

Existing doc unchanged; two fields added:

| Field | Type | Notes |
|---|---|---|
| `mode` | string | `"smoke"` (default, back-filled on read) or `"scenario"`. Written at create time. |
| `steps` | array | Scenario only. Terminal writes store the `steps[]` result array (below). Absent/empty for smoke. |

`configuration` continues to hold legacy smoke knobs; flat scenario fields
are normalized into `configuration`-equivalent keys **or** stored under a
new `scenario` sub-document — decided in plan: store validated scenario
payload as `run["scenario"] = {"steps": [...], "allow_submit": bool,
"secrets_ref": true}` so `configuration` stays smoke-shaped. `steps` in
the API request are **not** persisted verbatim beyond this validated form;
`${secret:NAME}` references persist (values never do).

### `steps[]` result entry (run doc + result.json)

```json
{"index": 3, "viewport": "desktop", "action": "click",
 "status": "failed", "duration_ms": 812,
 "message": "locator.click: Timeout 10000ms exceeded",
 "screenshot_artifact_id": "fa_c44e19a0"}
```

- `index` — 0-based step index within the submitted `steps[]`.
- `viewport` — `"desktop"`/`"mobile"`.
- `action` — the action name executed.
- `status` — `passed` | `failed` | `skipped`.
- `duration_ms` — int.
- `message` — sanitized string or null; **never contains secret values**
  (worker + runner redact; validator rejects secret literals in
  non-value fields).
- `screenshot_artifact_id` — present only on `failed` steps (and explicit
  `screenshot` actions store their artifact under `artifacts[]`; the step
  entry references it when captured).

## 2. `frontend_secrets` — new collection

```json
{
  "_id": ObjectId,
  "run_id": "fr_…",
  "user_id": "2",
  "secrets": {"TEST_PASS": "gAAAAAB…"},   // Fernet tokens, never plaintext
  "expires_at": ISODate("…+1h"),
  "created_at": "ISO-8601 string"
}
```

- Unique index on `run_id` (one doc per run; upsert on create).
- TTL enforced in code (`expires_at` checked on read + `f6.purge_retention`
  extended to delete expired docs — or Mongo TTL index on `expires_at`;
  decided: **Mongo TTL index** `expireAfterSeconds: 0` on a real
  `expires_at` Date field is simplest and self-cleaning; the doc stores
  `expires_at` as `datetime` for the TTL index AND the repo treats it as
  authoritative).
- Deleted explicitly by `f6.run_smoke` after terminal write; TTL index is
  the safety net for crashed runs.
- Caps enforced at validation: ≤20 entries, name `^[A-Z][A-Z0-9_]{0,63}$`,
  value ≤1024 chars, serialized ≤16 KiB.

## 3. Run spec (env `F6_RUN_SPEC_B64` → runner)

Scenario spec adds (all inside the same base64 JSON, `ALLOWED_FIELDS`
extended):

```json
{
  "schema": 1, "run_id": "fr_…", "mode": "scenario",
  "target_url": "https://…", "viewports": [...],
  "timeouts": {"navigation_ms": 30000, "total_ms": 150000},
  "user_agent": "…",
  "steps": [ {"action": "goto", "url": "/login"}, … ],
  "allow_submit": false
}
```

- `steps` entries contain `${secret:NAME}` **references**, never values.
- Secrets travel separately via env `F6_SECRETS_B64`
  (`{"NAME": "plaintext"}`) injected by `docker_runner`/worker — not in
  the spec JSON.
- Smoke spec is byte-identical to Spec 06 output.

## 4. `result.json` (runner → worker)

Same envelope; `"mode"` now echoes the spec mode; `"steps"` populated for
scenario:

```json
{"schema":1,"mode":"scenario","blocked":false,"error":null,
 "started_at":"…","finished_at":"…","pages":[],"steps":[…],"traces":{…}}
```

`pages[]` stays `[]` for scenario (no crawl checks); step failure
screenshots land in `screenshots/` and are linked via
`screenshot_artifact_id` by the worker exactly like `pages[]` today.

## 5. Audit (`frontend_audit`)

Unchanged event types (`created`, `status_changed`, `artifact_dropped`,
`updated`). Secret storage/deletion is **not** audited with values;
optionally `changes.secret_count` (integer only) on the `created` event —
decided: include `secret_count` (no names/values) for traceability.

## 6. New/changed settings (additive F6 block)

| Setting | Env | Default |
|---|---|---|
| `F6_SECRETS_KEY` | `F6_SECRETS_KEY` | `""` (required when secrets used) |
| `F6_SECRETS_TTL_SECONDS` | `F6_SECRETS_TTL_SECONDS` | `3600` |
| `F6_SCENARIO_MAX_STEPS` | `F6_SCENARIO_MAX_STEPS` | `30` |
| `F6_SCENARIO_STEP_TIMEOUT_MS` | `F6_SCENARIO_STEP_TIMEOUT_MS` | `10000` |
| `F6_SECRETS_MAX_PER_RUN` | `F6_SECRETS_MAX_PER_RUN` | `20` |

## 7. Indexes

- `frontend_secrets`: unique `run_id`; TTL `expires_at`.
- `frontend_runs`: unchanged (existing Spec 06 indexes cover queries).
