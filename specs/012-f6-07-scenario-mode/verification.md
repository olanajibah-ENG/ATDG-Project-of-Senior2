# Spec 07 — Gate C Verification Evidence

Date: 2026-12-07. Branch: `feature/UI-testing`. Live stack: `ai_django_app`,
`ai_redis` (DB 0/1), `ai_mongodb`, `f6_socket_proxy`, `f6_egress_proxy`,
`f6_worker`, runner image `atdg-f6-runner:1` (rebuilt with
`modes/scenario.py`). JWT: UPM-issued token for `user_id=2` (owner of
project `4db18277-9c0c-4681-aa08-eee000271f21`).

## 1. Unit / API / boundary tests

Run inside `ai_django_app`:

```
pytest core_ai/tests/frontend_testing/  →  299 passed, 0 failed
```

New/updated suites:

- `test_scenario_validator.py` — action set, selector schemas, per-action
  arg rules, `${secret:NAME}` restricted to `fill.value`/`select.option`,
  undefined-ref rejection, 1–30 step bound, mode-field matrix.
- `test_secrets.py` — Fernet roundtrip, fail-closed missing key, caps,
  TTL expiry, `redact_bytes`/`redact_json_strings` (incl. binary zip
  entries).
- `test_runner_scenario.py` — spec decode (mode field rules, viewport
  subset, allowed-field filtering), `modes/scenario.py` executor with
  mocked Playwright: locator mapping, submit accounting, secret
  substitution from `F6_SECRETS_B64`, step result shape,
  skipped-on-failure, per-viewport screenshot filenames.
- `test_executor.py` — scenario `_build_run_spec`, `secrets_b64` env
  injection, result/trace redaction, `steps[]` persistence with
  `screenshot_artifact_id`, `frontend_secrets` cleanup on terminal and
  retry paths.
- `test_api.py` — scenario POST 202 + doc fields (`mode`, `scenario`,
  `steps`), all 400 matrix cases, secret non-leakage in response,
  smoke back-compat, `steps[]` in GET run.
- `test_boundaries.py` — `frontend_secret_repo` whitelisted.
- `test_runner_boundaries.py` — `scenario`/`secrets` markers permitted;
  `start_cmd`/`observe` still banned.

## 2. Live scenario runs

### 2a. Success — login flow with secret (the-internet.herokuapp.com)

`fr_583722b7a80b` — `mode: scenario`, `status: completed`, exit 0.
Request: flat spec-kit shape, `viewports:["desktop"]`, `allow_submit:true`,
`secrets:{LOGIN_PW:"SuperSecretPassword!"}`, 7 steps
(goto /login → fill username → fill password `${secret:LOGIN_PW}` →
click Login → expect_url `/secure` → expect_text "Welcome" → screenshot).

Mongo run doc:

```
steps: goto:passed | fill:passed | fill:passed | click:passed
       | expect_url:passed | expect_text:passed | screenshot:passed
artifacts: result:fa_b0ec81c1b8, screenshot:fa_ecb10ef93c, trace:fa_3565e6c341
configuration: {}   (scenario fields stripped — no plaintext persisted)
```

### 2b. Failing scenario → `completed_with_issues`

`fr_7ec4f0340089` — `completed_with_issues`,
`error.code=step_failed` ("Scenario step 1 (expect_url) failed",
`details.step=1, action=expect_url`); failure screenshot artifact linked
via `steps[i].screenshot_artifact_id`; remaining steps `skipped`.

`fr_35847ced6e42` — `allow_submit:false`, click on Login →
`step_failed`/`submit_not_allowed`, `completed_with_issues`.

### 2c. Multi-viewport

`fr_29db02e47857` (quotes.toscrape.com, `viewports:["desktop","mobile"]`) —
`completed`; steps recorded per viewport; artifacts include
`home-desktop_home.png` and `home-mobile_home.png` (distinct — per-viewport
screenshot filename fix verified) + per-viewport traces.

Also `fr_84ec9db7727c` — `completed`.

## 3. Validation 400 battery (all `validation_error`)

| Case | Result |
|---|---|
| scenario without `ownership_confirmed` | 400 |
| scenario without `steps` | 400 |
| unknown action (`evaluate`) | 400 |
| `${secret:B}` not in `secrets` | 400 |
| `secrets`/`steps` on smoke request | 400 |
| scenario + `crawl_depth` | 400 |
| 31 steps (> `F6_SCENARIO_MAX_STEPS`) | 400 |
| `${secret:…}` literal in `goto.url` | 400 |

## 4. Secret-leakage proof

Secret value `SuperSecretPassword!` used in `fr_583722b7a80b` /
`fr_35847ced6e42`:

- **Mongo `frontend_runs`**: contains only `${secret:LOGIN_PW}` reference
  in steps; `configuration:{}` — zero plaintext.
- **Mongo `frontend_secrets`**: `countDocuments({}) = 0` post-terminal
  (doc created encrypted, deleted after run).
- **Audit**: `created` event records `secret_count: 1` only.
- **Redis DB 1**: `f6:*` scan — zero secret hits.
- **Trace zip** (`fa_3565e6c341`): all 33 entries scanned — zero hits;
  DOM snapshots show `***` masking. (Found + fixed during verification:
  binary `.dat` resource entries previously skipped byte-level
  redaction; `redact_zip_bytes` now replaces on raw bytes per entry.)
- **Screenshots/result.json/logs**: no secret strings.

## 5. Smoke regression

`fr_8002b0edd836` (example.com, legacy `configuration{}` shape) —
`completed`, exit 0, identical 5-artifact profile as Spec 06. Backward
compat preserved.

## 6. Rate limits still enforced

Observed live during verification: active-run 429 (`rate_limited`),
per-host 5/h 429 on repeat runs against example.com — unchanged from
Spec 06.

## 7. Infrastructure notes

- `cryptography` pip-installed into running containers and pinned in
  `requirements.txt` (`cryptography>=42,<46`); `F6_SECRETS_KEY` (Fernet)
  added to `.env` and present in `ai_django_app`/`f6_worker`.
- `atdg-f6-runner:1` rebuilt; runner spec gains `mode`, `steps`,
  `allow_submit`, `step_timeout_ms`; `MODES` registry dispatches.
- `docker-compose.yml` and `urls.py` untouched; zero Feature-1 edits.
- Host memory pressure (Docker Desktop ~3.7 GiB) caused a transient
  `OSError: Cannot allocate memory`; resolved by pausing idle celery
  workers, then `docker unpause`/`docker start` restored
  `ai_celery_worker`, `upm_celery_worker`, `notification_worker`.
