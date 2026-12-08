# F6 Specification: Spec 05 — Artifact Storage (GridFS `frontend_artifacts`)

**Feature Branch**: `feature/UI-testing`
**Feature Folder**: `specs/010-f6-05-artifact-storage`
**Created**: 2026-12-06
**Status**: Gate B — awaiting approval
**Gate**: B — specify, clarify, plan, tasks, consistency check

**Input**: Approved Gate A research at `specs/010-f6-05-artifact-storage/research.md`,
`docs/f6/F6_CHARTER.md`, Spec Kit / Handoff PDFs, and running code from Specs 01–04.
All OQ-1 through OQ-10 from `research.md` are resolved by the owner and encoded
below in § 3 — they are binding.

---

## 1. Purpose

Spec 04 executes runs end-to-end: `f6.run_smoke` launches an ephemeral
`atdg-f6-runner:1` container, waits for exit, reads `/out/result.json`, maps the
exit code to a terminal status, and deletes the container and `f6-out-<run_id>`
volume. Everything else the runner wrote under `/out` — per-page screenshots
(`screenshots/*.png`) and Playwright traces (`trace-<viewport>.zip`) — is discarded
with the volume.

Spec 05 persists those artifacts:

1. **`/out` archival inside `F6DockerRunner.run()`** — after `container.wait()` and
   `reload()`, before the `finally` cleanup, the whole `/out` directory is read via
   `container.get_archive("/out")` into a bounded in-memory `path → bytes` map on
   `RunResult` (50 MB ceiling while reading).

2. **`services/frontend_testing/artifacts.py`** (new F6 module) — pure policy +
   storage: filename/magic-byte/size validation, per-run and per-file caps,
   credential/secret sanitization of stored metadata, idempotent GridFS puts into
   bucket `frontend_artifacts` (never the default `fs`), and assembly of the
   run-document `artifacts[]` array plus `pages[].screenshot_artifact_id` links.

3. **Ingestion in `f6.run_smoke`** — after `F6DockerRunner().run()` returns and
   before/with the terminal `repo.update()`, artifacts are stored and their
   metadata is merged into the same terminal write, so status and artifacts land
   atomically. Ingestion is idempotent across Celery retries.

4. **Artifact download API** — `GetArtifactView` (route already registered in
   Spec 01) streams a single artifact as binary with owner-only authorization,
   `410 artifacts_expired` when the run's flag is set, `404` on any mismatch,
   `503` on infrastructure failure. The artifact list stays embedded in
   `GET run` (`artifacts[]`); no separate list endpoint is added.

5. **Run document additions** — `artifacts[]`, `artifacts_expired` (default
   `false`), `pages[].screenshot_artifact_id`. `RunSerializer` exposes the new
   fields.

Spec 05 does **not** implement the scheduled 30-day retention purge (Spec 06),
`start_cmd`, scenario/observe modes, or any change to the Spec 02 runner,
Spec 03 proxy/networks, or Spec 04 executor lifecycle ordering.

---

## 2. Scope Boundaries

### In scope

- `Ai_project/core_ai/services/frontend_testing/artifacts.py` — **new** F6 module:
  artifact policy (names, magic bytes, caps, sanitization), GridFS store
  (`GridFS(get_mongo_db(), collection=F6_ARTIFACTS_COLLECTION)`), idempotency
  lookup, audit `artifact_dropped` events, run-document artifact assembly.
- `Ai_project/core_ai/services/frontend_testing/docker_runner.py` — additive:
  `RunResult.out_files` field; whole-`/out` `get_archive` capture bounded by the
  per-run byte ceiling; existing `result.json` read unchanged.
- `Ai_project/core_ai/celery_tasks/frontend_tasks.py` — additive: call the
  artifact store after `run()` returns; merge `artifacts`,
  `artifacts_expired`, `pages[].screenshot_artifact_id` into the terminal
  `repo.update()` payload.
- `Ai_project/core_ai/services/frontend_testing/errors.py` — additive:
  `artifacts_expired()` helper producing `ApiError("artifacts_expired", ...)`.
- `Ai_project/core_ai/views/frontend_test_views.py` — implement `GetArtifactView`
  (replace the `artifact_not_found` stub tail); add `"artifacts_expired": 410` to
  the `handle_exception` status map.
- `Ai_project/core_ai/serializers/frontend_test_serializer.py` — additive fields
  on `RunSerializer` (`artifacts`, `artifacts_expired`) and real
  `ArtifactSerializer` fields per `data-model.md`.
- `Ai_project/core_ai/tests/frontend_testing/test_artifacts.py` — **new** unit
  tests; additive cases in `test_executor.py` for `/out` archival and ingestion;
  additive cases in `test_api.py` for download states.
- `Ai_project/core_ai/tests/frontend_testing/test_boundaries.py` — additive
  assertions (bucket name never `fs`, no new Feature-1 imports).

### Out of scope

- Scheduled retention purge / `artifacts_expired` setter job (Spec 06). Spec 05
  implements only the field, the `410` read path, and the default `false`.
- A separate `GET .../artifacts/` list endpoint — artifact listing is the
  run-embedded `artifacts[]` array (OQ-1).
- Scenario/observe modes, AI values, vision (Specs 07–10).
- Any change to `frontend_runner/**` (guard.py, smoke.py, runner.py),
  `f6_egress_proxy`, networks, `docker-compose.yml` topology, or the Spec 04
  container lifecycle ordering (archive happens inside the existing
  wait→read→finally window).
- `services/test_generation/**`, `models/testgen.py`, `UPM_Project/`, Redis DB 0,
  default GridFS bucket `fs`, Feature 1 collections.
- `start_cmd` or arbitrary command execution (permanently excluded, Charter § 1).
- Reformatting, reordering, or removing any existing line in a shared file.

---

## 3. Open Question Resolutions (binding)

| ID | Question | Resolution |
|---|---|---|
| OQ-1 | Separate artifact list endpoint? | **No.** `artifacts[]` stays embedded on the run document via `GET run`. `GetArtifactView` implements single-artifact download only. No new route. |
| OQ-2/OQ-3 | Which files persist, where, what metadata? | **Persist `result.json`, screenshots, and traces** as downloadable artifacts in GridFS bucket `frontend_artifacts` (never `fs`). IDs `fa_`+10hex via existing `new_artifact_id()`. `files.metadata` holds `artifact_id, run_id, user_id, project_id, type (screenshot\|trace\|result\|other), viewport, page_url, size_bytes, path, created_at`. Run doc embeds `artifacts[]` (`id, type, viewport, page_url, content_type, size_bytes`), `pages[].screenshot_artifact_id`, `artifacts_expired`. **No separate metadata collection.** |
| OQ-4 | Celery-retry idempotency | **Required.** Before each GridFS `put`, query `frontend_artifacts.files` for `metadata.run_id == <run>` and the same relative `path`; if found, reuse the existing `artifact_id`/file and skip the put. Re-ingestion after a failed terminal write produces no duplicate blobs. |
| OQ-5/OQ-7 | Retention scope | Spec 05 sets `artifacts_expired=false` on terminal runs and returns `410 artifacts_expired` when the flag is true. The scheduled 30-day purge job is **deferred to Spec 06**. |
| OQ-6/OQ-8 | Caps and drop policy | Enforce without failing the run: **≤40 screenshots, ≤5 MB/screenshot, ≤20 MB/trace, ≤50 MB total per run**. On policy failure: drop the artifact, log + `frontend_audit` event `artifact_dropped`, continue. When the 50 MB/run ceiling would be exceeded: keep `result.json` first, then screenshots in order, then traces; drop the rest. `type=other` is a future-compatible kind only — the runner never produces it today. |
| OQ-9 | Content-Disposition | Screenshots (`image/png`): `inline`, `Cache-Control: private, max-age=3600`. Traces (`application/zip`) and `result.json` (`application/json`): `attachment; filename="..."`. Always `X-Content-Type-Options: nosniff`. |
| OQ-10 | Secret sanitization | Sanitize `page_url` and stored filenames before persist: strip userinfo/credentials and secret-like query params; never store secret values. Applies to metadata only — blob bytes are stored as produced. |

Lifecycle insertion (binding):

1. `F6DockerRunner.run()`: after `wait()`/`reload()`, before `finally` — archive
   whole `/out` via `get_archive` into a bounded `path → bytes` map on
   `RunResult.out_files` (50 MB ceiling while reading).
2. `artifacts.py`: validate name/magic-bytes/size → idempotent GridFS put →
   build `artifacts[]` + `screenshot_artifact_id` links.
3. `f6.run_smoke`: after `RunResult` returns, call the artifact store; merge
   artifact metadata into the **same** terminal `repo.update()` as
   status/pages/exit_code so status and artifacts land together.

---

## 4. User Scenarios & Testing *(mandatory)*

### User Story 1 — Screenshots, traces, and result are retrievable after a run (Priority: P1)

A user POSTs a run against a public target; the run completes. `GET run` shows
`artifacts[]` entries for the result payload, both viewport traces, and one
screenshot per visited page×viewport, each with `id` (`fa_…`), `type`,
`content_type`, and `size_bytes`. `GET .../artifacts/<artifact_id>/` streams the
bytes with the correct `Content-Type` and disposition.

**Why P1**: This is the entire feature — evidence produced by the runner becomes
persistent, downloadable product data.

**Acceptance Scenarios:**

1. **Given** a completed run, **When** `GET run` is called, **Then**
   `artifacts[]` contains one `result` artifact, one `trace` per viewport present
   in `result.json.traces`, and one `screenshot` per `pages[]` entry whose
   `screenshot` path is non-null; each entry has `id`, `type`, `viewport`,
   `page_url`, `content_type`, `size_bytes`.
2. **Given** a `screenshot` artifact id, **When** `GET .../artifacts/<id>/` is
   called by the owner, **Then** the response is 200 `image/png`,
   `Content-Disposition: inline`, `X-Content-Type-Options: nosniff`,
   `Cache-Control: private, max-age=3600`, and the body is a valid PNG
   (magic bytes `89 50 4E 47`).
3. **Given** a `trace` artifact id, **When** downloaded by the owner, **Then** the
   response is 200 `application/zip`, `Content-Disposition: attachment;
   filename="trace-<run_id>-<viewport>.zip"`, and the body starts with `PK`.
4. **Given** the `result` artifact id, **When** downloaded, **Then** the response
   is 200 `application/json`, `Content-Disposition: attachment`, and the body
   parses as the schema-1 result document.
5. **Given** `pages[]` entries, **When** the run document is written, **Then**
   each page with a stored screenshot has `screenshot_artifact_id` set to its
   `fa_…` id and `artifacts_expired` is `false`.

### User Story 2 — Artifact policy drops bad files without failing the run (Priority: P1)

An artifact that fails name/magic-byte/size policy, exceeds a per-file cap, or
would push the run over 50 MB is dropped; the run still reaches its terminal
status, the drop is logged and audited (`artifact_dropped`), and surviving
artifacts remain downloadable.

**Why P1**: Charter fail-safe rule — "any artifact failing policy: dropped and
logged, run still finishes."

**Acceptance Scenarios:**

1. **Given** a file under `/out` whose bytes fail magic-byte validation for its
   declared type, **When** ingestion runs, **Then** that artifact is not stored,
   an `artifact_dropped` audit event is written, and the run completes normally.
2. **Given** a screenshot larger than 5 MB or a trace larger than 20 MB, **When**
   ingestion runs, **Then** the oversized file is dropped and the rest are stored.
3. **Given** total artifact bytes would exceed 50 MB, **When** the cap is applied,
   **Then** `result.json` is kept first, then screenshots in order, then traces;
   the remainder are dropped with audit events.
4. **Given** more than 40 screenshot candidates, **When** ingestion runs, **Then**
   at most 40 screenshots are stored.
5. **Given** a Celery retry after a failed terminal write, **When** ingestion runs
   again, **Then** no duplicate GridFS objects are created for the same
   `run_id`+path (idempotent skip) and the terminal document is consistent.

### User Story 3 — Owner-only download with correct error states (Priority: P1)

Only the run owner can download artifacts. Non-owners, wrong `project_id`,
missing runs/artifacts, and purged artifacts get precise error responses.

**Acceptance Scenarios:**

1. **Given** a valid owner JWT and matching `project_id`/`run_id`/`artifact_id`,
   **When** `GET .../artifacts/<id>/` is called, **Then** 200 binary per US1.
2. **Given** a different user's JWT, or a `project_id`/`run_id` mismatch, **When**
   the endpoint is called, **Then** 404 `not_found` (`details.resource` names the
   missing/mismatched resource) — no existence leak.
3. **Given** `run.artifacts_expired == true`, **When** any artifact of that run is
   requested, **Then** 410 `artifacts_expired`.
4. **Given** Mongo/GridFS unreachable, **When** the endpoint is called, **Then**
   503 `service_unavailable` (fail closed, Charter § 8).
5. **Given** an unknown `artifact_id`, **When** requested on an owned run, **Then**
   404 `not_found`.

### User Story 4 — Metadata hygiene (Priority: P2)

Stored artifact metadata never contains credentials or secret values; URLs are
sanitized before persistence.

**Acceptance Scenarios:**

1. **Given** a page URL containing userinfo (`https://user:pass@host/`) or
   secret-like query params, **When** artifact metadata is built, **Then** the
   stored `page_url` has userinfo stripped and sensitive params removed/redacted.
2. **Given** artifact filenames derived from URLs, **When** stored, **Then** no
   credential material appears in `filename` or GridFS `filename`.

---

## 5. Edge Cases

- Runner exits non-zero but still wrote partial `/out` (exit 3 blocked, exit 4
  root unreachable): partial artifacts that pass policy **are** stored — Spec Kit:
  "Partial pages and artifacts may still be present."
- Timeout-kill (124) or OOM (137): container state may be partial; `get_archive`
  of `/out` may fail or return a truncated tar. Archive failure is non-fatal —
  log, leave `out_files` empty/partial, proceed with existing `result_json`
  handling.
- `result.json` absent/unparseable: no `result` artifact; screenshots/traces that
  exist on disk may still be stored under `type` inferred from path
  (`other` fallback only if truly unclassifiable — today only png/zip/json exist).
- A file under `/out` not matching known patterns (future modes): stored as
  `type=other` only if it passes generic policy; otherwise dropped.
- `screenshots/` directory entry itself appears in the tar listing: directories
  are skipped, only regular files are candidates.
- Duplicate `/out` paths (shouldn't happen): last wins in the bounded map.
- GridFS unavailable mid-ingestion: raise → Celery retry (max_retries=3); idempotent
  puts make the retry safe. If Mongo terminal write also fails, run stays `running`
  until the stale-running guard skips it — same semantics as Spec 04.
- `artifact_id` collision (uuid4 hex — negligible): treated as put failure, dropped.
- Artifact referenced by `screenshot_artifact_id` was dropped by policy: the page
  entry keeps `screenshot_artifact_id=null` (or field absent) — never a dangling id.
- `artifacts_expired` can only be set by the future purge job; Spec 05 code never
  sets it `true`.
- Very large `result.json` (>50 MB run ceiling interaction): `result.json` is
  prioritized first in the cap ordering, so it is the last thing dropped; if it
  alone exceeds remaining budget it is still kept (it is the report of record) —
  Gate B decision: `result.json` is exempt from the 50 MB run cap but still subject
  to a sane absolute bound (it is already fully in memory via `_read_result_json`).

---

## 6. Requirements *(mandatory)*

### Functional Requirements — `/out` archival (`docker_runner.py`)

- **FR-001**: `RunResult` gains `out_files: dict[str, bytes]` (default empty),
  mapping `/out`-relative POSIX paths to file bytes.
- **FR-002**: After `container.wait()`/`reload()` and the existing
  `_read_result_json()` call, and **before** the `finally` cleanup,
  `run()` calls `container.get_archive("/out")`, streams the tar, and stores each
  regular file (except `result.json` handling unchanged — it may appear in
  `out_files` too; dedupe by path) into `out_files`.
- **FR-003**: Archival is bounded: stop reading once accumulated bytes exceed the
  configured ceiling (default 50 MiB, env-overridable via a new `F6_*` setting only
  if needed — prefer constant). Partial map is still returned. Archive errors are
  caught, logged, and never change `RunResult`'s exit/error semantics.
- **FR-004**: `finally` cleanup order and behavior are unchanged: container
  `remove(force=True)`, then volume `remove(force=True)`.

### Functional Requirements — artifact store (`artifacts.py`, new)

- **FR-010**: Module `services/frontend_testing/artifacts.py` exposes a store
  interface mirroring the repo pattern: `ArtifactStore` (or functions) with
  `store_run_artifacts(run, result_json, out_files) -> (artifacts_list,
  pages_with_links, audit_events)`; Mongo implementation + InMemory twin for
  tests; `get_artifact_store()`/`set_artifact_store()` accessors.
- **FR-011**: GridFS bucket is `GridFS(get_mongo_db(),
  collection=settings.F6_ARTIFACTS_COLLECTION)` = `frontend_artifacts`. The
  default `fs` bucket and `mongo_utils.get_gridfs()`/`save_to_gridfs()` are
  **never** used.
- **FR-012**: Policy per file — allowed extensions `.png`, `.zip`, `.json`
  (result.json only at root); filename must be a safe relative path (no `..`,
  no absolute, no backslash tricks); magic bytes: PNG `89 50 4E 47`, ZIP `50 4B`,
  JSON must `json.loads` successfully. Type mapping: `screenshots/*.png` →
  `screenshot`; `trace-*.zip` → `trace`; `result.json` → `result`; anything else
  → dropped (not `other` — `other` reserved, see OQ-8).
- **FR-013**: Caps — ≤40 screenshots/run, ≤5 MiB/screenshot, ≤20 MiB/trace,
  ≤50 MiB total/run. Priority on overflow: `result.json` → screenshots (path
  order) → traces. Dropped files produce `artifact_dropped` entries for
  `frontend_audit` and a log warning; ingestion continues.
- **FR-014**: Sanitization — `page_url` stored in metadata and `artifacts[]` has
  userinfo stripped and secret-like query params removed (e.g. `token`,
  `key`, `secret`, `password`, `sig`, `signature`, `auth` — case-insensitive,
  value replaced or param dropped); filenames are already runner-generated safe
  slugs but are re-validated. No secret values are persisted anywhere.
- **FR-015**: Idempotency — before `put`, search `frontend_artifacts.files` for
  `{"metadata.run_id": run_id, "metadata.path": rel_path}`; if found, reuse its
  `metadata.artifact_id` and skip the put. Unique index on
  `metadata.artifact_id`; index on `metadata.run_id`.
- **FR-016**: Each stored file gets `metadata` exactly per `data-model.md` and a
  public `artifacts[]` entry `{id, type, viewport, page_url, content_type,
  size_bytes}`. `viewport`/`page_url` are derived by joining `result_json.pages[]`
  (screenshot path → page) and `result_json.traces` (trace name → viewport).
- **FR-017**: `pages[].screenshot_artifact_id` is set to the `fa_…` id when the
  page's screenshot was stored, else `null`/absent. `artifacts_expired=false` is
  written on the run document.
- **FR-018**: `frontend_audit` gets an `artifact_dropped` event per dropped file
  (`run_id, project_id, user_id, event_type, created_at`, plus path/reason in an
  allowed detail field if the audit schema supports it — otherwise log-only;
  see data-model.md).

### Functional Requirements — task wiring (`frontend_tasks.py`)

- **FR-020**: `run_smoke` calls the artifact store after `run_result` is obtained
  and **before** building the terminal update; artifact metadata is merged into
  the same `repo.update(run_id, terminal)` call (single write).
- **FR-021**: Artifact-store failure policy: per-file failures never raise;
  a catastrophic store failure (Mongo/GridFS down) raises so Celery retries —
  consistent with fail-closed § 8 — but only **before** the terminal status is
  committed; once `repo.update` succeeds the task returns.
- **FR-022**: On `environment_error`/`completed_with_issues` runs, whatever
  passed policy in `/out` is still stored (partial artifacts allowed).

### Functional Requirements — API (`views`, `errors`, `serializers`)

- **FR-030**: `GetArtifactView.get()` flow: load run → 404 if missing or
  `user_id`/`project_id` mismatch → 410 `artifacts_expired` if flag true →
  lookup GridFS file by `metadata.artifact_id == artifact_id` and
  `metadata.run_id == run_id` → 404 `not_found` if absent → stream bytes with
  headers per OQ-9.
- **FR-031**: Response headers — `Content-Type` from stored `contentType`;
  `Content-Disposition: inline` for `image/png`, `attachment; filename="<name>"`
  for zip/json (trace filename `trace-<run_id>-<viewport>.zip`, result
  `result-<run_id>.json`, screenshot keeps stored filename); always
  `X-Content-Type-Options: nosniff`; `Cache-Control: private, max-age=3600` for
  screenshots.
- **FR-032**: `errors.py` gains `artifacts_expired()` → `ApiError(
  "artifacts_expired", "Artifacts were purged after retention", {})`;
  `F6APIView.handle_exception` status map gains `"artifacts_expired": 410`.
- **FR-033**: `RunSerializer` gains read-only `artifacts` (list) and
  `artifacts_expired` (bool, default false); `ArtifactSerializer` fields updated
  to the public shape (`id, type, viewport, page_url, content_type, size_bytes`).
- **FR-034**: No new URL route. Existing `f6-get-artifact` route is unchanged.

### Non-functional

- **FR-040**: No Feature-1 imports added; `upm_access.py` remains the only seam
  (Spec 05 needs no new seam imports — `get_mongo_db` already re-exported).
- **FR-041**: All new settings (if any) are `F6_*` prefixed, additive, in a marked
  `# --- F6 Spec 05 ---` block; prefer module constants over new settings.
- **FR-042**: Memory bound: `/out` archival + GridFS puts must not hold more than
  ~50 MiB + one file in memory at once (caps guarantee this).

---

## 7. Key Entities *(include if feature involves data)*

See `data-model.md` for full schemas: GridFS `frontend_artifacts.files` document,
run-document `artifacts[]`/`artifacts_expired`/`pages[].screenshot_artifact_id`,
`frontend_audit` `artifact_dropped` event, and the `/out` → artifact type map.

---

## 8. Success Criteria *(mandatory)*

- **SC-001**: Live run against `https://example.com` completes; `GET run` returns
  `status=completed` with non-empty `artifacts[]` containing `result`, two `trace`
  entries, and screenshot entries; `artifacts_expired=false`.
- **SC-002**: `GET .../artifacts/<screenshot_id>/` as owner returns 200
  `image/png` `inline` + `nosniff`; trace returns 200 `application/zip`
  `attachment` with `trace-<run_id>-<viewport>.zip` filename; result returns
  200 `application/json`.
- **SC-003**: Mongo evidence: `db.getSiblingDB('ai_mongodb_db').frontend_artifacts.files.find({"metadata.run_id": "<run>"})`
  shows one file per stored artifact with correct `metadata.*`; no files in the
  default `fs` bucket for F6 runs.
- **SC-004**: Idempotency: re-invoking ingestion for the same run (simulated retry)
  creates zero new GridFS files.
- **SC-005**: Policy: a planted oversized/corrupt file under `/out` (unit-level or
  fixture) is dropped with `artifact_dropped` audit while valid artifacts store.
- **SC-006**: Auth: non-owner/wrong project → 404; `artifacts_expired=true` → 410;
  mongo down → 503 (unit + live where feasible).
- **SC-007**: `docker ps -a`/`volume ls` after runs still show no lingering
  `f6-run-*`/`f6-out-*` (Spec 04 lifecycle unchanged).
- **SC-008**: `pytest` suite green incl. new `test_artifacts.py`; boundary tests
  prove bucket `frontend_artifacts` only and no new F1 imports.
- **SC-009**: `git diff` on shared files shows only additive F6 Spec 05 blocks;
  `docker-compose.yml` unchanged if no service changes are needed.

---

## 9. Assumptions

- `atdg-f6-runner:1` still writes the Spec 02 `/out` layout; Spec 05 does not
  modify the runner image.
- `frontend_artifacts` GridFS bucket lives in the same Mongo database
  (`ai_mongodb_db`) as `frontend_runs`.
- `get_mongo_db()` (via `upm_access.py`) is the only Mongo entry point; it returns
  `None`/raises on outage → mapped to 503 by existing view/task patterns.
- The 30-day purge job and `artifacts_expired=true` writer arrive in Spec 06;
  until then the flag is always `false` in practice.
