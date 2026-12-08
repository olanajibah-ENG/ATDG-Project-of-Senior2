# Spec 07 — Implementation Plan

## Component design

### 1. API layer (`serializers/frontend_test_serializer.py`, `views/frontend_test_views.py`)

- `CreateRunSerializer` gains optional flat fields: `mode`
  (choice smoke|scenario), `steps` (ListField of DictField), `secrets`
  (DictField str→str), `allow_submit` (Boolean), `viewports`
  (ListField str), `ownership_confirmed` (Boolean), `crawl_depth`,
  `max_pages`, `timeouts` (DictField), `user_agent` (CharField).
  `configuration` DictField retained.
- View normalizes into a single internal `run_config`:
  - flat fields win; `configuration{}` keys map to the same knobs.
  - mode-field matrix enforced (FR-001) → `validation_error` 400.
  - `ownership_confirmed is True` required when `mode=="scenario"` or any
    scenario-only field present.
- `mode` stored on the run doc (`"smoke"` default). `scenario` payload
  stored as `run["scenario"]` (validated steps with `${secret:NAME}` refs,
  `allow_submit`, resolved viewports).
- Secrets: view calls `secrets.store_for_run(run_id, user_id, secrets)`
  **after** `repo.create` and **before** `send_task`; failure →
  `service_unavailable` and the just-created run is marked
  `environment_error`/`secret_store_failed`? — decided: delete is
  best-effort; simpler: store secrets BEFORE create? run_id unknown.
  Order: create run (queued) → store secrets → send_task; if secret
  store fails, update run to `environment_error` and return 503.
- Audit `created` gains `changes.secret_count` when >0.

### 2. `scenario_validator.py` (new, `services/frontend_testing/`)

Pure functions, no I/O:

- `ACTIONS = {goto, click, fill, select, check, press, wait_for,
  expect_visible, expect_text, expect_url, screenshot}`
- `validate_steps(raw_steps, secrets_keys, allow_submit) ->
  (normalized_steps, error_dict|None)`:
  - list, 1..`F6_SCENARIO_MAX_STEPS`; each item dict with `action` in set;
    unknown fields per action → error.
  - per-action arg validation (see contracts/api-scenario.md).
  - `target` schema: exactly one of `role`(+optional `name`), `label`,
    `text`, `test_id`, `css`; strings ≤500 chars, no `\x00`.
  - `value`/`text`/`contains`/`name` ≤2048 chars; secret refs
    `${secret:NAME}` allowed ONLY in `fill.value`, `select.option`,
    `press.key`? — decided: `fill.value` and `select.option` only;
    NAME must be in `secrets` keys and match `^[A-Z][A-Z0-9_]{0,63}$`.
  - literal secret values are NOT detectable client-side — the runner
    treats any string equal to a resolved secret as sensitive for
    redaction (worker-side redaction covers result/log paths).
  - submit pre-check is runtime (OQ-7); validator only enforces shape.
- `validate_mode_fields(mode, fields_present) -> error|None` — the
  mode-field matrix (FR-001), shared by view and tests.

### 3. Secrets (`services/frontend_testing/secrets.py` +
`core_ai/repository/frontend_secret_repo.py`)

- `frontend_secret_repo.py`: `SecretRepo` ABC + `MongoSecretRepo` +
  `InMemorySecretRepo` + `get/set_secret_repo()` — canonical unified
  repository pattern. Methods: `put(run_id, user_id, enc_secrets,
  expires_at)`, `get_for_run(run_id)` (returns None if expired/missing),
  `delete(run_id)`, `delete_expired()`.
- `secrets.py`: `encrypt_secrets(dict) -> dict[name→token]`,
  `decrypt_secrets(dict) -> dict[name→value]` via Fernet(
  `settings.F6_SECRETS_KEY`); `store_for_run`, `resolve_for_run`,
  `delete_for_run`; caps/constants; `contains_secret_ref(s)` /
  `SUBSTITUTE_RE = re.compile(r"\$\{secret:([A-Z][A-Z0-9_]{0,63})\}")`.
- Key handling: `F6_SECRETS_KEY` empty → secrets features fail closed
  (503 on POST with secrets; scenario without secrets unaffected).

### 4. Task layer (`celery_tasks/frontend_tasks.py`)

- `_build_run_spec(run)`: branch on `run.get("mode","smoke")`.
  - smoke: identical output to today.
  - scenario: `{schema, run_id, mode:"scenario", target_url, viewports
    (subset), timeouts, user_agent, steps (refs intact), allow_submit}`.
- `run_smoke` task:
  1. After `repo.update(RUNNING)`: if mode scenario →
     `secrets.resolve_for_run(run_id)` → `secret_env =
     base64(json.dumps(values))` passed into `F6DockerRunner().run({...,
     "secrets_b64": secret_env})`.
  2. `docker_runner.run()` accepts optional `secrets_b64` → adds env
     `F6_SECRETS_B64` to container create (additive param, default None).
  3. After `run_result`: if secrets were used → `redact_secrets(
     result_json, out_files trace bytes, secret_values)` — implemented in
     `secrets.py` (`redact_bytes`, `redact_json_strings`); trace zip
     rewritten in memory before `store_run_artifacts`.
  4. Terminal update gains `"mode"` passthrough is implicit (doc field
     already set at create) + `"steps": result_json.get("steps")` with
     `screenshot_artifact_id` linking identical to `pages[]`.
  5. `finally`-style: after terminal `repo.update` attempt (success or
     retry-exhausted path), `secrets.delete_for_run(run_id)`; on Celery
     `self.retry` the delete is skipped (secrets needed for retry).
     Implement via try/except around terminal update: delete only when
     update succeeded or when giving up.
- `f6.purge_retention`: also `secret_repo.delete_expired()` (TTL index
  backstop anyway).

### 5. Runner (`frontend_runner/`)

- `runner.py`:
  - `ALLOWED_FIELDS` += `steps`, `allow_submit` (+ `secrets` never in spec).
  - `decode_spec`: `mode ∈ {"smoke","scenario"}` (`observe` still →
    invalid_run_spec); smoke-only fields (`crawl_depth`,`max_pages`)
    rejected for scenario; scenario-only fields rejected for smoke;
    scenario `viewports` = non-empty subset of VIEWPORTS (default
    `["desktop"]`); `steps`/`allow_submit` validated structurally
    (action set, count, target shape, secret-ref syntax — full semantic
    validation already done backend-side; runner re-validates defensively
    and exits 2 `invalid_run_spec` on violation).
  - Dispatch: `MODES[spec["mode"]](browser, spec, out_dir)`; result
    payloads use `spec["mode"]` instead of hardcoded `"smoke"`.
- `modes/__init__.py`: register `"scenario": run_scenario`.
- `modes/scenario.py` (new ~300 lines):
  - Per viewport: new context (same guards: route abort via
    `validate_redirect_url`, `accept_downloads=False`, tracing on).
  - `goto`: resolve relative → absolute vs current page; enforce
    same-origin vs `target_url` origin; `guard.validate_url`; record
    navigation failures as step `failed`.
  - Locators: `role`→`get_by_role(role, name=...)`, `label`→
    `get_by_label`, `text`→`get_by_text`, `test_id`→`get_by_test_id`,
    `css`→`locator`. Exactly-one-key enforced.
  - Actions with `step_timeout_ms`; `fill`/`select` substitute
    `${secret:NAME}` from `F6_SECRETS_B64` env (missing → step failed
    `secret_not_found`). Secret values never written to result/log.
  - Submit accounting per OQ-7 (submit-control detection + Enter-in-form).
  - `expect_*` evaluate page state via locators/text (no user-facing
    `evaluate` action; internal Playwright APIs allowed — same as smoke).
  - `screenshot` action → `screenshots/{slug}_{viewport}_{name}.png`,
    recorded in a step-local artifact map returned for worker linking.
  - On step failure: `page.screenshot` to `screenshots/step-{i}-fail-
    {viewport}.png`, mark remaining steps `skipped`, break viewport loop.
  - Returns `{pages: [], steps: [...], traces: {viewport: name},
    blocked, root_error}` — root unreachable on initial `goto` →
    `root_error` (exit 4 path) so status mapping stays consistent.
- `fixture/server.py`: add `/login` (GET form: `username`, `password`,
  `type=submit` → POST/GET `/dashboard`), `/dashboard` page, `/login-fail`
  variant; keep existing fault pages.

### 6. Artifact store (`frontend_artifact_repo.py`)

- Path/type map already covers `screenshots/*.png` + `trace-*.zip` +
  `result.json` — **no change** expected; verify step-failure screenshot
  filenames match the `screenshots/` prefix rule (they do).
- Worker links `steps[].screenshot_artifact_id` using the same
  `screenshot_ids` map mechanism as `pages[]` — the artifact store
  returns per-path ids; worker maps step screenshot paths → ids.

### 7. Docker runner (`docker_runner.py`)

- `run()` signature += optional `secrets_b64: str|None`; when set adds
  `environment["F6_SECRETS_B64"] = secrets_b64` to `containers.create`.
  No other change; cleanup/isolation untouched.

### 8. Tests

- `test_scenario_validator.py` (new): action set, selector schema,
  step-count bounds, secret-ref syntax/undefined-name, mode-field matrix,
  sanitization.
- `test_secrets.py` (new): Fernet roundtrip, caps, TTL expiry, repo CRUD
  (InMemory + mongomock Mongo), redact functions (json + zip bytes).
- `test_scenario.py` runner-side (new, under `tests/frontend_testing/`
  importing `frontend_runner.modes.scenario` like existing runner tests):
  step execution against fixture HTML via Playwright? — runner tests
  currently unit-test pure functions; scenario executor gets pure-helper
  tests (locator-spec→Playwright call mapping mocked) + integration via
  live Docker Gate C.
- `test_api.py` additions: flat scenario POST → 202 + run doc `mode`/
  `scenario`; mode-field matrix 400s; `ownership_confirmed` missing → 400;
  secrets never in response; smoke back-compat regression.
- `test_executor.py` additions: scenario spec build, secrets env inject,
  trace redaction, steps[] terminal mapping, secret cleanup on terminal +
  retry paths.
- `test_boundaries.py`: whitelist `frontend_secret_repo` in unified
  modules; `test_runner_boundaries.py`: allow `scenario`/`secrets`
  strings, keep `start_cmd`/`observe` banned.

### 9. Postman + docs

- `postman/F6-Smoke.postman_collection.json`: add scenario folder
  (create scenario run on the-internet.herokuapp.com/login, poll, list
  steps, download failure-screenshot artifact).
- `runbook.md` (spec folder): secrets key setup (`F6_SECRETS_KEY`
  generation), scenario request examples, troubleshooting.

## Risks

- **R1 Trace leakage**: DOM snapshots may embed filled values → mitigated
  by byte-level redaction of all resolved secret strings across every
  zip entry + result.json; live grep-proof in Gate C. Residual risk:
  secret split across snapshot tokens — accepted, documented.
- **R2 `press_sequentially`/typing secrets**: we use `fill` (single
  action); trace records the call — covered by redaction.
- **R3 Submit detection false-negatives** (JS-driven submits): runtime
  counting is best-effort heuristic on submit controls + Enter; a
  `click` on a `<div>` that submits via JS won't be counted — documented
  limitation; `allow_submit:false` still blocks all *recognized* submits.
- **R4 Fernet key management**: dev default empty → secrets disabled;
  runbook documents `F6_SECRETS_KEY` generation; rotation = new key +
  re-run (secrets are per-run ephemeral anyway).
- **R5 150 s budget vs 30 steps**: worst-case 30×10s=300s > cap → run
  ends `runner_timeout`/`completed_with_issues` gracefully; spec
  documents sizing guidance (keep scenarios ≤ ~12 steps or raise
  `timeouts.total_ms` within the 150 s cap / docker timeout).
- **R6 requirements.txt change**: `cryptography` addition is additive and
  allowed; pin `cryptography>=42,<46`.
