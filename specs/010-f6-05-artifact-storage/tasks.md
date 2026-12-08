# Tasks — F6 Spec 05 Artifact Storage

**Status** — Gate C verified 2026-12-06. All tasks T001–T032 complete; evidence in verification.md.

Use [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), and
[data-model.md](data-model.md). All OQ resolutions in spec.md § 3 are binding.

---

## Phase 1: Artifact Store Module (policy, sanitization, idempotent GridFS)

**Purpose**: `services/frontend_testing/artifacts.py` — pure policy + storage,
no Docker, no task wiring. Foundation for everything else.

- [X] T001 [P] Create `Ai_project/core_ai/services/frontend_testing/artifacts.py`:
  module docstring, imports (stdlib + `gridfs.GridFS`, `django.conf.settings`,
  `core_ai.mongo_utils.get_mongo_db` via `upm_access` seam or direct — verify seam
  rules; F6-owned file), constants for caps (40 screenshots, 5 MiB png, 20 MiB zip,
  50 MiB/run), `ArtifactDrop` dataclass/namedtuple (path, reason), logger.
  (FR-010, FR-013)

- [X] T002 [P] Implement path/type classification helpers in `artifacts.py`:
  `/out`-relative POSIX path normalization (reject `..`, absolute, backslash
  escapes, non-regular entries), type map (`result.json`→result,
  `screenshots/*.png`→screenshot, `trace-*.zip`→trace, else drop), content_type
  map, viewport/page_url derivation hooks (join against `result_json.pages[]` and
  `result_json.traces`). (FR-012, FR-016)

- [X] T003 [P] Implement magic-byte + JSON validation in `artifacts.py`:
  PNG `89 50 4E 47`, ZIP `50 4B`, `result.json` must `json.loads` to a dict.
  Return drop reason on failure. (FR-012)

- [X] T004 [P] Implement sanitization in `artifacts.py`: strip userinfo from
  URLs; drop secret-like query params (`token,key,secret,password,passwd,sig,
  signature,auth,apikey,api_key`, case-insensitive); re-validate stored
  filenames against safe-slug pattern. (FR-014, OQ-10)

- [X] T005 [P] Implement cap enforcement in `artifacts.py`: per-file caps,
  40-screenshot cap, 50 MiB/run ceiling with priority order
  `result.json → screenshots (path order) → traces`; produce drop list.
  (FR-013, OQ-6)

- [X] T006 [P] Implement idempotent GridFS put in `artifacts.py`:
  `GridFS(get_mongo_db(), collection=settings.F6_ARTIFACTS_COLLECTION)`;
  pre-check `frontend_artifacts.files` for `metadata.run_id`+`metadata.path`;
  reuse `artifact_id` on hit; unique-index-safe `put` with
  `filename`, `contentType`, `metadata` per data-model.md § 2; create indexes
  (`metadata.artifact_id` unique, `metadata.run_id`). Never touch default `fs`.
  (FR-011, FR-015, OQ-3/OQ-4)

- [X] T007 [P] Implement store entry point in `artifacts.py`:
  `store_run_artifacts(run, result_json, out_files) -> (artifacts_list,
  pages_with_screenshot_ids, drops)` — orchestrates classify → policy →
  sanitize → idempotent put → assemble public `artifacts[]` entries and
  `pages[].screenshot_artifact_id` links; `artifacts_expired=False` marker for
  caller. Audit `artifact_dropped` per drop via minimal `insert_one` into
  `F6_AUDIT_COLLECTION` (no existing audit writer — verified; audit failure is
  log-only, never fails ingestion). (FR-016, FR-017, FR-018)

- [X] T008 [P] Implement `get_artifact_store()`/`set_artifact_store()` accessors
  + `InMemoryArtifactStore` twin for unit tests (mirrors `repo.py` pattern).
  (FR-010, Charter § 6)

**Checkpoint**: `artifacts.py` importable; policy functions unit-testable without
Docker or Mongo (InMemory store).

---

## Phase 2: `/out` Archival in `docker_runner.py` (FR-001–FR-004)

**Purpose**: Capture whole `/out` before container/volume cleanup. Depends on
Phase 1 constants only for the byte ceiling (may use module constant directly).

- [X] T009 [P] Add `out_files: dict` field (default empty) to `RunResult`
  dataclass in `docker_runner.py`. (FR-001)

- [X] T010 Implement `_archive_out(container, ceiling_bytes) -> dict` helper in
  `docker_runner.py`: `container.get_archive("/out")` → stream tar → per regular
  file store `relpath → bytes`, skipping directories; stop at ceiling; return
  partial map on any error (log warning, never raise). Normalize member names to
  `/out`-relative POSIX paths. (FR-002, FR-003)

- [X] T011 Wire `_archive_out` into `F6DockerRunner.run()`: call after
  `_read_result_json(container)`, before `finally`; assign to
  `result.out_files`. Confirm `finally` cleanup order unchanged. (FR-002–FR-004)

**Checkpoint**: `run()` returns `out_files` populated on happy path; cleanup still
verified by existing T012-equivalent tests.

---

## Phase 3: Task Ingestion Wiring (`frontend_tasks.py`, FR-020–FR-022)

**Purpose**: Connect store to `f6.run_smoke` terminal write. Depends on Phase 1.

- [X] T012 [US1] In `run_smoke`, after `run_result` obtained and `_map_result`
  computed, call `get_artifact_store().store_run_artifacts(run, result_json,
  run_result.out_files)`; catch per-file drops internally (store never raises for
  policy), let catastrophic store errors propagate for Celery retry. (FR-020,
  FR-021)

- [X] T013 [US1] Merge artifact outputs into the terminal `repo.update()`:
  `artifacts` list, `artifacts_expired: False`, and `pages` entries with
  `screenshot_artifact_id` populated (preserving existing page fields). Single
  atomic write — no second `repo.update` for artifacts. (FR-020, OQ-3)

- [X] T014 [US2] Ensure partial-artifact behavior on non-zero exits: ingestion
  runs for `completed_with_issues`/`environment_error` too (whatever is in
  `out_files` and passes policy). (FR-022)

- [X] T015 Verify duplicate-run guard / terminal early-exit paths skip ingestion
  (no store call when run is terminal or stale-running). Add regression test.
  (edge case)

**Checkpoint**: `run_smoke` stores artifacts and writes them atomically with
status; retries are idempotent.

---

## Phase 4: Download API (`errors.py`, views, serializers, FR-030–FR-034)

**Purpose**: `GetArtifactView` real implementation + 410 path + serializer
fields. Depends on Phase 1 (lookup by `metadata.artifact_id`).

- [X] T016 [P] Add `artifacts_expired()` helper to `errors.py`:
  `ApiError("artifacts_expired", "Artifacts were purged after retention", {})`.
  (FR-032)

- [X] T017 [P] Add `"artifacts_expired": 410` to `F6APIView.handle_exception`
  status map in `frontend_test_views.py`. (FR-032)

- [X] T018 [US3] Implement `GetArtifactView.get()`: keep existing run load +
  owner check (404 on missing/mismatch); add `run.artifacts_expired` → 410;
  query `frontend_artifacts.files` by `metadata.artifact_id`+`metadata.run_id`
  → 404 `not_found` if absent; `fs.get(file_id)` → stream bytes. Infrastructure
  failure → 503. (FR-030)

- [X] T019 [US3] Set response headers per OQ-9: `Content-Type` from stored
  `contentType`; `Content-Disposition` inline for `image/png`, attachment with
  `trace-<run_id>-<viewport>.zip` / `result-<run_id>.json` / screenshot filename
  otherwise; `X-Content-Type-Options: nosniff`; `Cache-Control: private,
  max-age=3600` for screenshots. (FR-031)

- [X] T020 [US1] Update `RunSerializer`: add read-only `artifacts` (ListField)
  and `artifacts_expired` (BooleanField, required=False, allow_null/default
  false). Update `ArtifactSerializer` to public shape (`id, type, viewport,
  page_url, content_type, size_bytes`). (FR-033)

**Checkpoint**: `GET .../artifacts/<id>/` streams correct bytes/headers for owner;
all error states return correct codes.

---

## Phase 5: Tests (FR coverage → test files)

- [X] T021 [P] Create `test_artifacts.py`: path normalization/rejection,
  type map, magic bytes (valid/invalid png/zip/json), caps (per-file, 40-count,
  50 MiB priority order), sanitization (userinfo, secret params), idempotent
  skip, `artifacts[]`+`screenshot_artifact_id` assembly, drop audit events.
  Use InMemory store + tmp files; no Docker/Mongo needed. (US1–US4 unit)

- [X] T022 [P] Add `test_executor.py` cases: `run()` populates `out_files`;
  archive failure → empty map, exit semantics unchanged; `finally` cleanup
  still removes container+volume (mock docker client). (FR-001–FR-004)

- [X] T023 [P] Add `test_executor.py` task cases: `run_smoke` merges artifacts
  into single terminal update; retry path does not duplicate GridFS puts;
  terminal/stale runs skip ingestion. (FR-020–FR-022)

- [X] T024 [P] Add `test_api.py` cases: artifact download 200 (png/zip/json
  headers+disposition), 404 non-owner/wrong project/unknown id, 410
  `artifacts_expired`, 503 on store failure; run serializer exposes
  `artifacts`/`artifacts_expired`. Mock store/GridFS. (FR-030–FR-033)

- [X] T025 [P] Additive `test_boundaries.py` assertions: `artifacts.py` uses
  `frontend_artifacts` collection only (no `fs` bucket, no
  `save_to_gridfs`/`get_gridfs` imports from `mongo_utils` in F6 artifact code);
  no new Feature-1 imports outside `upm_access.py`. (FR-040, FR-041)

**Checkpoint**: `pytest core_ai/tests/frontend_testing/` green.

---

## Phase 6: Gate C Verification Prep (evidence plan — executes at Gate C)

- [X] T026 Live run `POST /frontend-runs` → completed; `GET run` shows
  `artifacts[]` + `pages[].screenshot_artifact_id` + `artifacts_expired=false`.
- [X] T027 `GET .../artifacts/<id>/` curl checks for screenshot (inline png),
  trace (attachment zip), result (attachment json) with JWT.
- [X] T028 Mongo evidence: `frontend_artifacts.files.find({"metadata.run_id":…})`
  docs + indexes; confirm default `fs` bucket untouched.
- [X] T029 Idempotency evidence: re-run ingestion for same run → file count
  unchanged.
- [X] T030 Negative auth: non-owner JWT → 404; set `artifacts_expired=true`
  manually → 410; restore flag.
- [X] T031 `docker ps -a`/`volume ls` no lingering `f6-run-*`/`f6-out-fr_*`;
  `docker compose config` exit 0; additive `git diff` proof on shared files.
- [X] T032 Write `verification.md` with raw evidence; update `tasks.md` status
  to `Gate C verified`.

---

## Dependencies & Execution Order

- Phase 1 (store) first — everything depends on it.
- Phase 2 (archival) independent of Phase 1 internals; can parallel Phase 1 after
  constants are agreed.
- Phase 3 depends on Phase 1 (+ Phase 2 for real `out_files`, but mockable).
- Phase 4 depends on Phase 1 (metadata lookup contract).
- Phase 5 tests land with their phases; run full suite before Gate C.
- Phase 6 is Gate C only.

## Notes

- No `docker-compose.yml`/`settings.py`/`urls.py` changes expected; if Gate C
  requires one, it must be an additive F6 Spec 05 marked block with justification.
- `frontend_runner/**`, `f6_egress_proxy`, networks, Spec 03/04 topology: frozen.
