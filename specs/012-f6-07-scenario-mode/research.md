# Spec 07 — Gate A Research: Scenario Mode

Date: 2026-12-06. Branch: `feature/UI-testing`. Sources: `docs/f6/F6_CHARTER.md`,
`F6_Frontend_Testing_Final_Spec_Kit.pdf` (Spec 07 section, API contract pages
10–15, runner contract), existing Specs 01–06 code and `verification.md` files.

## 1. What Spec 07 requires (spec kit, verbatim scope)

- **In**: `mode: "scenario"` + `steps[]` (+ `secrets`, `allow_submit`).
- **Out**: `steps[]` results, failure screenshot, usual artifacts
  (result.json, screenshots, traces).
- **State**: unchanged — same `frontend_runs` doc, same status machine.
- **In scope**: `modes.py` registry; `scenario_validator.py`;
  `frontend_runner/modes/scenario.py`; `secrets.py`.
- **Closed actions**: `goto, click, fill, select, check, press, wait_for,
  expect_visible, expect_text, expect_url, screenshot`.
- **Selectors**: role, label, text, test id, plain CSS.
- **Out of scope**: AI, form discovery, login-state reuse.
- **Security**: no `evaluate`; max 30 steps; per-step timeout; same-origin
  `goto`; at most one submit; secrets as `${secret:NAME}` — encrypted in
  Mongo with TTL, only a reference travels through Celery, deleted after the
  run; no trace snapshots/screenshots around secret fills; password masking.
- **Verify**: Postman login-flow fixture passes; failing `expect_url` →
  `completed_with_issues` with step index + screenshot; `evaluate`, 31
  steps, cross-origin `goto` → 400; secret value absent from Mongo docs,
  Redis, logs, and trace.

## 2. What already exists (Specs 01–06)

| Component | State |
|---|---|
| Run doc / status machine / audit / rate limits / sweeper / retention | Complete, live-verified (Spec 06) |
| `frontend_runs` persistence, `RunSerializer` (no `steps` field yet) | Exists; `steps` must be added additively |
| Runner image `atdg-f6-runner:1`, `guard.py` L2 (URL/redirect validation, route abort), proxy wiring, `/out` archival | Complete |
| `modes/__init__.py` `MODES = {"smoke": run_smoke}` | Registry exists but **only smoke registered** |
| `runner.py` | **Hardcodes smoke**: `decode_spec()` rejects `mode != "smoke"` (line 118), `ALLOWED_FIELDS` lacks `steps`/`secrets`/`allow_submit`, every result payload hardcodes `"mode": "smoke"`, calls `run_smoke` directly (does not use `MODES`), `steps: []` already reserved in result.json |
| `smoke.py` | Per-viewport context, route guard, tracing, screenshots, 150 s total cap, `blocked`/`root_error` semantics — reusable patterns for scenario |
| `_build_run_spec()` in `frontend_tasks.py` | Hardcodes `"mode": "smoke"`, extracts `crawl_depth`/`max_pages`/`timeouts`/`user_agent` from `configuration` dict |
| View dispatch | `send_task("f6.run_smoke", ...)` hardcoded; `CreateRunSerializer` = `{target_url, configuration{}}` only |
| `F6_SECRETS_COLLECTION` setting | **Already defined** (Spec 01 foresight) — `frontend_secrets` collection name ready; no repo/code exists |
| Artifact pipeline | Path/type map covers `result.json`, `screenshots/*.png`, `trace-*.zip`; scenario step screenshots reuse `screenshots/` path → likely zero artifact-store changes |
| Fixture `server.py` | Fault pages only; **no login form / form controls** — Spec 07 "login-flow fixture" needs new fixture pages |

## 3. Gaps Spec 07 must fill

1. **API contract divergence (biggest issue)** — the spec kit defines a
   *flat* request schema: `mode`, `steps`, `allow_submit`, `secrets`,
   `viewports`, `ownership_confirmed`, `crawl_depth` as top-level fields
   with "unknown fields: 400" and "mode-specific field in wrong mode: 400".
   The shipped API (Specs 01–06) accepts only `{target_url, configuration{}}`
   and has **no `ownership_confirmed` field at all**. Spec 07 must decide:
   adopt the flat schema now (serializer + view + `_build_run_spec`
   rewrite, additive), or keep `configuration` nesting. The kit is explicit;
   charter errata does not override this. Likely needs flat fields added
   while keeping `configuration` for smoke back-compat — see OQ-1.
2. **Mode dispatch end-to-end** — serializer → run doc (`mode` field) →
   `_build_run_spec` → runner `decode_spec` → `MODES` registry →
   `run_scenario` → result `steps[]` → terminal update + audit. Currently
   every hop hardcodes smoke.
3. **`scenario_validator.py`** — new backend module: closed action set,
   selector schema, 1–30 steps, per-mode field rules, secret-reference
   syntax (`${secret:NAME}`), submit counting (≤1).
4. **`secrets.py` + `frontend_secrets` repo** — encrypted-at-rest store,
   TTL, write on POST, resolve `${secret:NAME}` for the runner, delete
   after run. **No encryption library exists in requirements** — decision
   needed (OQ-3).
5. **`frontend_runner/modes/scenario.py`** — deterministic step executor:
   locator resolution (role/label/text/testid/css), actions, per-step
   timeout, `steps[]` results with `screenshot_artifact_id` on failure.
6. **Runner `decode_spec`** — accept `mode: "scenario"`, validate
   `steps`/`secrets`/`allow_submit`, relax viewport rule (kit example uses
   `["desktop"]` subset; current code demands exactly desktop+mobile),
   dispatch via `MODES`, emit `"mode"` from spec in result payloads.
7. **Result → run-doc mapping** — persist `steps[]` (with
   `screenshot_artifact_id` links like `pages[]`), step-failure →
   `completed_with_issues`; serializer + repo passthrough.
8. **Trace/screenshot secret hygiene** — spec kit forbids trace
   snapshots/screenshots around secret fills and requires password masking
   and secret-absence proofs in trace/Mongo/Redis/logs. Playwright trace
   `snapshots=True` records DOM + actions; `fill` actions may capture
   values → needs mitigation (OQ-5).
9. **Boundary test update** — `test_runner_boundaries.py` currently
   **forbids the literal strings** `"scenario"`, `"observe"`, `"secrets"`
   anywhere under `frontend_runner/`. Spec 07 must relax this F6-owned test
   (additive/edited F6 test file — allowed) while keeping `start_cmd`
   banned.
10. **Fixture** — login-flow fixture for Postman/live verification. The
    fixture server is not publicly reachable (private-IP targets are
    blocked by design), same constraint hit in Spec 06. Options: extend
    `fixture/server.py` with `/login`, `/dashboard` etc. for unit/CLI
    tests + document live-verification approach (public practice site such
    as `the-internet.herokuapp.com/login`, or accept fixture-less live
    evidence) — OQ-6.

## 4. Boundary / isolation rules that apply

- `test_boundaries.py`: F6 modules may import only
  `core_ai.models.frontend_testing`,
  `core_ai.repository.frontend_{run,artifact,audit}_repo`,
  `core_ai.services.frontend_testing.*` internals; F1 imports forbidden.
  New modules (`scenario_validator.py`, `secrets.py`) live inside
  `services/frontend_testing/` → automatically in-scope. `frontend_secrets`
  repo likely belongs in `core_ai/repository/frontend_secret_repo.py`
  (canonical pattern) — additive F6-owned file.
- Runner side: `frontend_runner/` is outside `core_ai`; its boundary test
  forbids backend/F1 imports — scenario mode stays self-contained Python +
  Playwright, no new deps beyond what's in the image.
- Docker: only `docker_runner.py` may import docker; runner container
  limits/networks/proxy unchanged — scenario reuses the same container
  path, so isolation carries over. `evaluate` must be **absent** from
  scenario code (kit: "No evaluate") — note `smoke.py` already uses
  `page.evaluate`/`eval_on_selector_all` for checks; scenario steps must
  not expose it as a user action.
- Secrets never in: Celery message payloads (references only), run doc,
  logs, audit `changes`, artifacts metadata (URL sanitizer already strips
  secret-like params — `frontend_artifact_repo.py:42`).
- Redis DB 1 `f6:` prefix only; secrets TTL could live in Mongo doc
  `expires_at` rather than Redis.

## 5. Files Spec 07 would touch (later gates)

**New (F6-owned):**
- `core_ai/services/frontend_testing/scenario_validator.py`
- `core_ai/services/frontend_testing/secrets.py` (+ `core_ai/repository/frontend_secret_repo.py`)
- `Ai_project/frontend_runner/modes/scenario.py`
- tests: `test_scenario.py` (validator+executor unit), `test_secrets.py`,
  `test_scenario_api.py` additions, runner-side scenario tests
- `specs/012-f6-07-scenario-mode/postman/` additions

**Modified (F6-owned):**
- `frontend_runner/runner.py` — mode dispatch, spec fields, result mode
- `frontend_runner/modes/__init__.py` — register scenario
- `frontend_runner/fixture/server.py` — login-form pages
- `core_ai/serializers/frontend_test_serializer.py` — mode/steps/secrets/
  allow_submit/ownership_confirmed/viewports fields + `steps` on RunSerializer
- `core_ai/views/frontend_test_views.py` — validation wiring, secret
  ingestion, task dispatch by mode
- `core_ai/celery_tasks/frontend_tasks.py` — `_build_run_spec` mode branch,
  secret resolution, `steps[]` terminal mapping, secret cleanup
- `core_ai/repository/frontend_run_repo.py` — likely no change (doc is
  schemaless) unless steps query needed
- `core_ai/tests/frontend_testing/test_runner_boundaries.py` — relax
  scenario/secrets markers
- `test_boundaries.py` — possibly whitelist new repo module

**Shared files (additive F6 blocks only, if needed):**
- `settings.py` — `F6_SECRETS_TTL_SECONDS`, `F6_SCENARIO_*` limits,
  possibly `F6_SECRETS_KEY`
- `requirements.txt` — only if encryption lib added (OQ-3)
- `urls.py`/`docker-compose.yml` — expected **unchanged**

**Never touched:** Feature 1 paths, `UPM_Project/`, Redis DB 0, `fs` bucket,
runner networks/proxy/guard semantics.

## 6. Open questions for Gate B

- **OQ-1 Request schema**: adopt spec-kit flat fields
  (`mode/steps/secrets/allow_submit/ownership_confirmed/viewports`) at top
  level — and is `ownership_confirmed` (required, must be `true`) now
  mandatory for *all* modes including existing smoke clients/Postman
  collections? Back-compat strategy for `configuration{}`?
- **OQ-2 Task dispatch**: new `f6.run_scenario` task vs. mode-aware
  `f6.run_smoke`/generic `f6.run`? Spec kit implies unchanged queue/
  executor; a single task branching on `run.mode` is simplest.
- **OQ-3 Secrets encryption**: `cryptography` (Fernet) added to
  requirements + `F6_SECRETS_KEY` env? Or stdlib-only alternative
  (e.g., AES via `cryptography` is the only sane option — Django signing
  is not encryption)? Key management story for dev/prod.
- **OQ-4 Secret resolution point**: worker resolves `${secret:NAME}` →
  injects into container via env (`F6_SECRETS_B64`) or run-spec field —
  while keeping plaintext out of the Celery message. Confirm env-var
  injection is acceptable (env visible via `docker inspect` to anyone
  with socket access — but socket proxy already restricts that to
  `f6_worker`).
- **OQ-5 Trace hygiene**: Playwright `tracing.start(snapshots=True)`
  captures DOM snapshots + action params — a `fill` on a password field
  may leak the value into `trace-*.zip`. Options: (a) stop/start tracing
  around secret steps (loses trace continuity), (b) post-process trace
  zip to redact secret values before storage (extra work, trace already
  archived from `/out`), (c) fill via `press_sequentially`/JS-free typing
  so trace records keystrokes not value — still risky. Needs a decision +
  live proof "secret absent from trace".
- **OQ-6 Live fixture**: extend `fixture/server.py` with login pages
  (needed regardless for unit/CLI), but it can't be a public target.
  Live scenario verification likely needs a public practice site
  (`the-internet.herokuapp.com/login` — deterministic, designed for
  automation) or documented fixture-via-tunnel. Confirm acceptable.
- **OQ-7 Step semantics details**: per-step timeout value (reuse
  `navigation_ms`? separate `F6_STEP_TIMEOUT_MS`?), `goto` URL resolution
  (relative-to-current vs. must be absolute same-origin), what counts as
  "one submit" (click on `type=submit`/`button[type=submit]`? Enter key?),
  `select`/`check`/`press` argument shapes, `wait_for` selector+state,
  `expect_*` failure → step `failed` vs run `completed_with_issues`,
  whether steps run once or per-viewport (kit example shows single
  viewport; multi-viewport scenario = replay steps per viewport?).
- **OQ-8 Scenario + smoke fields interaction**: are `crawl_depth`/
  `max_pages`/`timeouts`/`user_agent` allowed with `mode: scenario`
  (timeouts yes, crawl fields presumably 400 "mode-specific field in
  wrong mode")? Time budget: 30 steps × per-step timeout can exceed the
  150 s `total_ms` cap — raise cap for scenario or keep (kit wall-clock
  is 180 s at docker level)?
- **OQ-9 `steps[]` result schema**: confirm fields
  `{index, action, status, duration_ms, message, screenshot_artifact_id}`
  and status enum (`passed`/`failed`/`skipped`?) — spec kit example only.
- **OQ-10 Secrets lifecycle**: TTL duration, deletion trigger (after
  terminal status write — synchronous in task?), behavior on run retry
  (secrets must survive Celery retry but be deleted on terminal), cap on
  number/size of secrets per run.
