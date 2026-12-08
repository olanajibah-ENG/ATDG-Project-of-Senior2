# Spec 07 — Contract: Scenario API & Runner

Base path unchanged: `{{base}}/api/analysis/tests/projects/{{project_id}}/frontend-runs`.
Auth/headers unchanged (`Authorization: Bearer {{token}}`).

## 1. Create run — scenario (flat shape)

```json
POST /frontend-runs
{
  "target_url": "https://the-internet.herokuapp.com/login",
  "mode": "scenario",
  "ownership_confirmed": true,
  "allow_submit": true,
  "viewports": ["desktop"],
  "secrets": {"TEST_PASS": "SuperSecretPassword!"},
  "steps": [
    {"action": "goto", "url": "/login"},
    {"action": "fill", "target": {"css": "#username"}, "value": "tomsmith"},
    {"action": "fill", "target": {"css": "#password"}, "value": "${secret:TEST_PASS}"},
    {"action": "click", "target": {"css": "button[type=submit]"}},
    {"action": "expect_url", "contains": "/secure"},
    {"action": "screenshot", "name": "dashboard"}
  ]
}
```

→ `202` + run doc (`mode:"scenario"`, `status:"queued"`). `secrets` is
never echoed in any response.

## 2. Accepted flat fields

| Field | scenario | smoke | Notes |
|---|---|---|---|
| `target_url` | required | required | existing SSRF rules |
| `mode` | `"scenario"` | `"smoke"`/absent | unknown mode → 400 |
| `steps` | required 1–30 | forbidden → 400 | closed action set |
| `secrets` | optional | forbidden → 400 | NAME→value map |
| `allow_submit` | optional, default false | forbidden → 400 | ≤1 submit |
| `viewports` | subset of {desktop,mobile}, default [desktop] | existing rule | |
| `ownership_confirmed` | **must be true** | optional (legacy) | |
| `crawl_depth`,`max_pages` | forbidden → 400 | allowed | |
| `timeouts`,`user_agent` | allowed | allowed | existing caps |
| `configuration{}` | ignored when flat fields used | legacy path | |

Legacy smoke `{target_url, configuration{...}}` unchanged → 202.

## 3. Step schema (request)

Common: `{"action": <name>, ...}` — unknown fields → 400.

| action | required args | optional |
|---|---|---|
| `goto` | `url` (str ≤2048) | — |
| `click` | `target` | — |
| `fill` | `target`, `value` | — |
| `select` | `target`, `option` (value or label) | — |
| `check` | `target` | `checked` (bool, default true) |
| `press` | `key` (str ≤64) | `target` |
| `wait_for` | `target` | `state` (visible/hidden/attached, default visible), `timeout_ms` (≤ step timeout) |
| `expect_visible` | `target` | — |
| `expect_text` | `target`?, `text` | `contains` (bool, default false) |
| `expect_url` | `contains` or `equals` | — |
| `screenshot` | `name` (slug ≤64) | — |

`target` = exactly one of: `{"role": str, "name"?: str}`,
`{"label": str}`, `{"text": str}`, `{"test_id": str}`, `{"css": str}`.

Secret refs `${secret:NAME}` permitted only in `fill.value` and
`select.option`; NAME ∈ provided `secrets` keys. Any other placement → 400.

## 4. Validation errors (all → 400 `validation_error`)

- unknown top-level field; `mode` not in {smoke, scenario, observe→rejected}
- mode-field matrix violation; `ownership_confirmed` missing/not true
  for scenario; `steps` absent/empty/>30/not-a-list; bad action; bad
  target; secret ref to undefined NAME; secret name regex violation;
  too many secrets (>20), value >1024 chars, total >16 KiB
- `evaluate`/`evaluate_handle` or any JS-eval action → 400 (not in set)

## 5. Report additions (GET run)

Run doc gains `mode` and `steps`:

```json
"mode": "scenario",
"steps": [
  {"index":0,"viewport":"desktop","action":"goto","status":"passed",
   "duration_ms":1210,"message":null},
  {"index":4,"viewport":"desktop","action":"expect_url","status":"failed",
   "duration_ms":850,"message":"url did not contain '/secure'",
   "screenshot_artifact_id":"fa_…"}
]
```

Steps after a failure are `"status":"skipped"`. Run status:
all passed → `completed`; any failed step → `completed_with_issues`;
root unreachable on first goto → `failed`/`environment_error` per existing
exit-code table (unchanged).

## 6. Runner contract (`F6_RUN_SPEC_B64`)

Scenario spec = smoke fields minus crawl fields plus:
`"mode":"scenario"`, `"steps":[…refs…]`, `"allow_submit":bool`,
`"viewports":[subset]`. Env `F6_SECRETS_B64` = base64 JSON
`{NAME: plaintext}` injected only when secrets exist. Runner result.json:
`"mode":"scenario"`, `"steps":[…results…]`, `"pages":[]`,
`"traces":{"desktop":"trace-desktop.zip",…}`, `"blocked"`, `"error"`.

Exit codes unchanged: 0 ok / step failures inside result (still 0 →
`completed_with_issues` via steps check), 2 invalid spec/proxy,
3 blocked, 4 root unreachable, 70 internal, 124 timeout, 137 OOM.

**Status-mapping addition**: exit 0 + any `steps[].status=="failed"` →
`completed_with_issues` (error `{code:"step_failed", message, details:
{step:index}}`).
