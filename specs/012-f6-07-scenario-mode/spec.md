# Spec 07 — Scenario Mode

**Feature**: F6 Frontend UI Testing (Playwright) — Phase 2, first spec.
**Branch**: `feature/UI-testing`. **Charter**: `docs/f6/F6_CHARTER.md`.
**Status**: Gate B draft — implementation not authorized until Gate C approval.

---

## 1. Purpose

Add user-defined deterministic scenario execution (`mode: "scenario"`) to the
F6 pipeline: validated `steps[]`, closed action set, secret injection with
zero leakage, per-step results, and failure screenshots — on top of the
unchanged queue/executor/artifact/status machinery proven in Specs 01–06.

Out of scope: Observe mode, form discovery, AI values, Vision (Specs
08–10). No new endpoints. No frontend code. No weakening of guard, proxy,
or network isolation.

## 2. Binding resolved decisions (Gate A OQ resolutions)

- **OQ-1 — Request schema**: the API accepts **both** shapes.
  - *Legacy smoke*: `{target_url, configuration{...}}` — unchanged.
  - *Flat/Spec-07 shape*: top-level `mode`, `steps`, `secrets`,
    `allow_submit`, `viewports`, `ownership_confirmed`, `crawl_depth`,
    `timeouts`, `user_agent`, `target_url`. Unknown top-level fields →
    400 `validation_error`. `ownership_confirmed` is **required `true`**
    for `mode: "scenario"` (and any request using flat scenario fields);
    it is optional/ignored for legacy `configuration{}` smoke requests to
    preserve back-compat with existing clients and the Spec 06 Postman
    collection.
  - Mode-specific field rules: `steps`, `secrets`, `allow_submit` are
    **scenario-only** → present with smoke/absent mode → 400. `crawl_depth`,
    `max_pages` are **smoke-only** → present with `mode:"scenario"` → 400.
    `timeouts`, `user_agent`, `viewports`, `target_url` are shared.
- **OQ-2 — Task dispatch**: the existing `f6.run_smoke` Celery task becomes
  **mode-aware**: it reads `run["mode"]` (default `"smoke"`) and builds the
  run spec accordingly. Task name, queue (`test_frontend`), retry/audit/
  artifact logic unchanged. No `f6.run_scenario` task.
- **OQ-3 — Secrets encryption**: `cryptography` (Fernet, `cryptography>=42`)
  added to `Ai_project/requirements.txt` (additive). Key from new setting
  `F6_SECRETS_KEY` (env; urlsafe-base64 32-byte key). `frontend_secrets`
  docs store `{run_id, user_id, secrets: {NAME: fernet_token},
  expires_at}` — plaintext never at rest. Missing/invalid key + secrets
  present → 503 `service_unavailable` (fail closed).
- **OQ-4 — Secret resolution**: Celery message carries `run_id` only.
  `f6.run_smoke` loads+decrypts secrets into memory, injects them into the
  runner container as env `F6_SECRETS_B64` (base64 JSON name→value), and
  the runner substitutes `${secret:NAME}` **only in `fill`/`select`
  `value`/`option` fields**. `docker inspect` exposure is accepted —
  socket access is already restricted to `f6_worker` via
  `f6_socket_proxy`. Secret docs are deleted after the terminal run-doc
  write (and on validation-failure paths), never before Celery retries
  exhaust.
- **OQ-5 — Trace/screenshot hygiene**: scenario contexts keep tracing
  (`screenshots=True, snapshots=True, sources=True`) for artifact
  parity. Before artifact ingestion the worker **redacts** every secret
  byte-string inside `trace-*.zip` entries (in-memory rewrite, bounded by
  the existing 20 MiB trace cap) and inside `result.json`-adjacent text —
  replaced with `***`. Screenshots are captured only on explicit
  `screenshot` steps or step failure (never auto-captured adjacent to a
  secret fill), and password-type inputs render masked by the browser.
  Live proof: secret value absent from trace zip, Mongo docs, Redis,
  worker logs.
- **OQ-6 — Live verification target**: public practice site
  `https://the-internet.herokuapp.com/login` (deterministic form:
  `#username`, `#password`, `button[type=submit]`, success → `/secure`).
  `fixture/server.py` gains `/login` + `/dashboard` pages for unit/CLI
  tests regardless (fixture is not publicly reachable — documented).
- **OQ-7 — Step semantics** (normative, see contracts):
  - Per-step timeout `F6_SCENARIO_STEP_TIMEOUT_MS` (default 10000, cap
    30000); overall run keeps the existing `timeouts.total_ms` ≤150 s
    internal budget and `F6_RUNNER_TIMEOUT_SECONDS` docker kill.
  - `goto.url`: relative URLs resolve against the current page URL; the
    resolved URL must be **same-origin** with `target_url` and pass
    `guard.validate_url` (public IP, port 80/443).
  - `target` selector forms: `{"role": "...", "name": "..."}`,
    `{"label": "..."}`, `{"text": "..."}`, `{"test_id": "..."}`,
    `{"css": "..."}` — exactly one key per target.
  - A **submit** is: `click` on `button[type=submit]`,
    `input[type=submit]`, `role=button` named submit-ish is NOT counted
    (only real submit controls), or `press` of `Enter` inside a form.
    With `allow_submit: false` the first submit → step `failed`
    (`submit_not_allowed`); with `true`, a second submit → step `failed`
    (`submit_limit`).
  - Steps execute **once per configured viewport** (same model as smoke);
    `steps[]` entries carry `viewport`.
  - On first failed step: record it, capture failure screenshot, mark
    remaining steps `skipped`, stop the scenario for that viewport.
- **OQ-8 — Mode field matrix**: as OQ-1. `viewports` for scenario =
  non-empty subset of `{desktop, mobile}`, default `["desktop"]`.
  Scenario ignores `crawl_depth`/`max_pages` (400 if sent).
- **OQ-9 — `steps[]` result schema**: each entry
  `{index, viewport, action, status, duration_ms, message,
  screenshot_artifact_id?}`; `status ∈ {passed, failed, skipped}`.
  Any `failed` step → run `completed_with_issues` (exit 0 path preserved);
  runner-internal errors keep existing exit-code mapping.
- **OQ-10 — Secrets lifecycle**: caps — ≤20 secrets/run, name
  `^[A-Z][A-Z0-9_]{0,63}$`, value ≤1024 chars, ≤16 KiB total;
  `F6_SECRETS_TTL_SECONDS` default 3600 (also enforced by `expires_at`
  query on read). Stored at POST time (before enqueue), resolved by the
  worker, deleted in a `finally` after the terminal update attempt —
  including Celery retry paths (delete only once terminal or retries
  exhausted/validation failed).

## 3. User stories

- **US1 — Scenario authoring & validation**: as an F6 API client I POST
  `mode:"scenario"` with `steps[]`; invalid actions/selectors/fields →
  400 `validation_error` before anything is queued; secrets stored
  encrypted, never echoed.
- **US2 — Deterministic execution**: the runner executes steps per
  viewport, records `steps[]` results, captures failure screenshots,
  emits usual artifacts; step failure → `completed_with_issues`.
- **US3 — Secret safety**: `${secret:NAME}` resolves only inside the
  runner; value never appears in Mongo, Redis, logs, result.json, or
  trace/screenshot artifacts.
- **US4 — Regression safety**: smoke mode and all Spec 01–06 behavior
  unchanged; boundary tests updated additively; isolation preserved.

## 4. Functional requirements

- **FR-001** `CreateRunSerializer` + view accept flat scenario fields;
  enforce mode-field matrix and `ownership_confirmed` rules; 400 on
  violations; legacy `configuration{}` smoke unchanged.
- **FR-002** `scenario_validator.py`: closed action set, selector schema,
  1–30 steps, secret-ref syntax, submit pre-checks (syntax level),
  sanitization (length caps, no control chars in names).
- **FR-003** `frontend_secret_repo.py` + `secrets.py`: Fernet encrypt/
  decrypt, TTL, caps, delete-by-run; best-effort audit (`secret_stored`?
  — no: audit stays to created/status_changed/artifact_dropped per
  Spec 06; secret lifecycle logged at debug only, never values).
- **FR-004** `frontend_tasks._build_run_spec`: mode-aware — scenario spec
  carries `steps` (with `${secret:NAME}` refs intact), `allow_submit`,
  `viewports`; smoke path byte-identical to today.
- **FR-005** `f6.run_smoke`: resolve+inject secrets env, run mode via
  registry, redact secrets from trace zip + result payload before
  artifact ingestion, persist `steps[]` on run doc, delete secret docs
  post-terminal.
- **FR-006** `runner.py`: accept `mode ∈ {smoke, scenario}` (observe still
  rejected), validate scenario fields, dispatch via `MODES`, emit spec
  `mode` in result.json.
- **FR-007** `modes/scenario.py`: step executor per OQ-7/OQ-9; reuses
  guard route-abort, tracing, screenshot naming; same-origin enforcement.
- **FR-008** `RunSerializer` gains `steps` (read-only list) and run doc
  stores `mode`.
- **FR-009** `fixture/server.py`: `/login` (form: username/password/
  submit → `/dashboard`), `/dashboard` — for unit/CLI tests.
- **FR-010** Postman collection extended with scenario requests; live
  verification on `the-internet.herokuapp.com/login` + fixture-backed
  unit tests.
- **FR-011** Boundary tests: allow `frontend_secret_repo`/`secrets.py`/
  `scenario_validator.py`; relax `test_runner_boundaries.py` markers for
  `scenario`/`secrets` (keep `start_cmd`, `observe` banned in runner
  until Spec 08).

## 5. Success criteria

- **SC-001**: valid scenario POST → 202; run completes with `steps[]`
  populated; failed `expect_url` → `completed_with_issues` + step index +
  `screenshot_artifact_id`.
- **SC-002**: `evaluate` action, 31 steps, cross-origin `goto`, secret
  value in `steps[].message`, duplicate secret name → 400.
- **SC-003**: secret value provably absent from `frontend_runs`,
  `frontend_secrets` (post-delete), `frontend_audit`, Redis DB1, worker
  logs, `result.json`, trace zip bytes, screenshots.
- **SC-004**: smoke regression — Spec 05/06 example.com run still
  `completed` with identical artifact set; 245+ tests green.
- **SC-005**: live scenario on the-internet.herokuapp.com/login passes
  end-to-end; fixture `/login` passes in runner unit tests.
- **SC-006**: zero residue (containers/volumes/secret docs) after runs;
  `docker compose config --quiet` clean.

## 6. Edge cases

- Secret referenced but undefined → step `failed` (`secret_not_found`)
  or 400 at validation? → **400 at validation** (names checked against
  provided `secrets` keys).
- `goto` before any page exists → resolves against `target_url`.
- `screenshot` step `name` sanitized like artifact filenames.
- Empty `steps: []` → 400 (min 1).
- Scenario + `allow_submit` absent → default false.
- Runner receives scenario spec but `MODES` lacks entry →
  `invalid_run_spec` exit 2 (defensive).
