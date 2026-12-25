# Spec 07 — Tasks: Scenario Mode

**Status** — Gate C complete (2026-12-07). T001–T032 verified; evidence in
`verification.md`.

Conventions: `[X]` done, `[ ]` pending. All work F6-owned or additive-marked;
Feature-1 files untouched.

## Phase 1 — Validation & secrets backend (US1)

- [X] **T001** `core_ai/services/frontend_testing/scenario_validator.py`
  (new): `ACTIONS`, selector/target schema, per-action arg rules,
  `${secret:NAME}` syntax (fill.value/select.option only, NAME must be a
  provided secret key), 1–`F6_SCENARIO_MAX_STEPS` bound, string caps,
  `validate_mode_fields()` matrix (scenario-only vs smoke-only fields).
- [X] **T002** `core_ai/repository/frontend_secret_repo.py` (new):
  `SecretRepo` ABC + `MongoSecretRepo` + `InMemorySecretRepo` +
  `get/set_secret_repo()`; `put/get_for_run/delete/delete_expired`;
  unique index `run_id`, TTL index `expires_at`.
- [X] **T003** `core_ai/services/frontend_testing/secrets.py` (new):
  Fernet encrypt/decrypt via `settings.F6_SECRETS_KEY` (fail closed when
  secrets used and key missing), caps constants, `SUBSTITUTE_RE`,
  `store_for_run/resolve_for_run/delete_for_run`, `redact_bytes`/
  `redact_json_strings` (replace secret values with `***`).
- [X] **T004** `settings.py` additive F6 block: `F6_SECRETS_KEY`,
  `F6_SECRETS_TTL_SECONDS` (3600), `F6_SCENARIO_MAX_STEPS` (30),
  `F6_SCENARIO_STEP_TIMEOUT_MS` (10000), `F6_SECRETS_MAX_PER_RUN` (20).
- [X] **T006** `requirements.txt` additive: `cryptography>=42,<46`.
- [X] **T007** `serializers/frontend_test_serializer.py`: flat fields
  (`mode`, `steps`, `secrets`, `allow_submit`, `viewports`,
  `ownership_confirmed`, `crawl_depth`, `max_pages`, `timeouts`,
  `user_agent`) + `steps` read-only on `RunSerializer`.
- [X] **T008** `views/frontend_test_views.py`: normalize flat+configuration
  → run config; mode-field matrix + `ownership_confirmed` enforcement;
  store `mode`/`scenario` on run doc; `secrets.store_for_run` between
  create and dispatch (failure → run `environment_error` + 503);
  `secret_count` in `created` audit.
- [X] **T009** Tests `test_scenario_validator.py` + `test_secrets.py`
  (new): full matrix, crypto roundtrip, caps, TTL, redact functions.

## Phase 2 — Task/executor wiring (US2, US3)

- [X] **T010** `frontend_tasks._build_run_spec`: mode branch — scenario
  spec (`steps` refs intact, `allow_submit`, viewport subset) vs smoke
  byte-identical.
- [X] **T011** `docker_runner.run()`: optional `secrets_b64` → env
  `F6_SECRETS_B64` on container create.
- [X] **T012** `frontend_tasks.run_smoke`: resolve secrets → pass
  `secrets_b64`; post-run redact secrets from `result_json` + trace zip
  bytes before `store_run_artifacts`; persist `steps[]` with
  `screenshot_artifact_id` linking; `secrets.delete_for_run` after
  terminal update (skip on retry).
- [X] **T013** `f6.purge_retention`: `secret_repo.delete_expired()`.
- [X] **T014** Tests `test_executor.py` additions: scenario spec build,
  env injection, redaction applied, steps[] mapping, secret cleanup
  terminal/retry paths.

## Phase 3 — Runner scenario mode (US2)

- [X] **T015** `frontend_runner/runner.py`: `ALLOWED_FIELDS` += steps/
  allow_submit; `decode_spec` mode ∈ {smoke,scenario} + per-mode field
  rules + viewport subset for scenario; dispatch via `MODES`; result
  `mode` from spec.
- [X] **T016** `frontend_runner/modes/__init__.py`: register scenario.
- [X] **T017** `frontend_runner/modes/scenario.py` (new): per-viewport
  executor — goto (relative resolution, same-origin, guard), locators
  (role/label/text/test_id/css), 11 actions, per-step timeout, secret
  substitution from `F6_SECRETS_B64`, submit accounting, expect_*
  checks, screenshot action + failure screenshot, steps[] results,
  skipped-on-failure, blocked/root_error semantics.
- [X] **T018** `fixture/server.py`: `/login` form + `/dashboard` +
  `/login-fail`.
- [X] **T019** Runner unit tests: spec decode scenario cases, locator
  mapping, submit detection, secret substitution (env), step result
  shape — mocked Playwright where needed.

## Phase 4 — Boundary tests & API tests (US4)

- [X] **T020** `test_boundaries.py`: whitelist `frontend_secret_repo`;
  `test_runner_boundaries.py`: permit `scenario`/`secrets` markers, keep
  `start_cmd`/`observe` banned.
- [X] **T021** `test_api.py` additions: scenario POST 202 + doc fields;
  all 400 matrix cases; secret non-leakage in response; smoke
  back-compat; steps[] in GET run.
- [X] **T022** Full `pytest core_ai/tests/frontend_testing/` green;
  `docker compose config --quiet`.

## Phase 5 — Gate C live verification

- [X] **T023** Rebuild `atdg-f6-runner:1` image (new scenario.py) —
  document build command; verify image contains mode.
- [X] **T024** Live scenario on `https://the-internet.herokuapp.com/login`:
  goto→fill username→fill password (`${secret:TEST_PASS}`)→click Sign in
  (`allow_submit:true`)→expect_url `/secure`→screenshot; GET run shows
  `steps[]` all passed + artifacts.
- [X] **T025** Live negative: failing `expect_url` →
  `completed_with_issues` + step index + `screenshot_artifact_id`
  download works.
- [X] **T026** Live 400 matrix via API: `evaluate` action, 31 steps,
  cross-origin goto, secret-ref to undefined name, scenario+`crawl_depth`,
  smoke+`steps`, missing `ownership_confirmed`.
- [X] **T027** Secret-leakage proof: run with secrets → grep secret value
  across `frontend_runs`, `frontend_audit`, `frontend_secrets` (post-run:
  doc deleted), Redis DB1 `f6:*`, worker logs, downloaded trace zip +
  result.json + screenshots → zero hits.
- [X] **T028** Smoke regression live: example.com run `completed` with
  artifacts; runner unit/CLI scenario against fixture `/login`.
- [X] **T029** Postman collection: scenario folder exercised end-to-end
  (scripted equivalent); collection + environment updated.
- [X] **T030** Cleanup: zero `f6-run-*`/`f6-out-fr_*` residue, zero
  `frontend_secrets` docs post-run, `docker compose config --quiet`,
  service health.
- [X] **T031** `verification.md` raw evidence; `tasks.md` → Gate C
  verified; `git diff --stat` + additive-diff proof; Feature-1 isolation.

## Phase 6 — Consistency check

- [X] **T032** Cross-check spec.md FRs ↔ tasks ↔ plan ↔ contracts;
  confirm every OQ resolution traceable; checklist update.
