# Spec 05 — Gate A Research: Artifact Storage (GridFS `frontend_artifacts`)

Date: 2026-12-06. Branch: `feature/UI-testing`. Research only — no code written.
Sources: `docs/f6/F6_CHARTER.md`, `docs/f6/F6_Frontend_Testing_Final_Spec_Kit.pdf`,
`docs/f6/F6_Frontend_Developer_Handoff.pdf` (text-extracted), Spec 01–04 spec/verification
artifacts, and the live codebase.

---

## 1. Current `/out` layout and what Spec 05 must persist

The runner writes everything under the per-run volume mounted at `/out`
(`f6-out-<run_id>`, created/removed by `F6DockerRunner.run()`).

From `frontend_runner/modes/smoke.py` + `runner.py` (verified in code):

| Path under `/out` | Producer | Content |
|---|---|---|
| `result.json` | `runner.py:write_result()` | Schema-1 payload: `mode`, `blocked`, `error`, `started_at`, `finished_at`, `pages[]` (each with `url`, `viewport`, `http_status`, `load_ms`, `screenshot` = relative path like `screenshots/home_desktop.png`, `checks[8]`), `steps: []`, `traces: {"desktop": "trace-desktop.zip", "mobile": "trace-mobile.zip"}` |
| `screenshots/<slug>_<viewport>.png` | `smoke.py:185-188` | One full-page PNG per visited page × viewport. Name = `_safe_slug(url)` (≤50 chars, `[a-zA-Z0-9_-]`) + `_<viewport>.png`. Written only when navigation succeeded (`screenshot=None` on nav failure). |
| `trace-<viewport>.zip` | `smoke.py:99,237` | `trace-desktop.zip`, `trace-mobile.zip` — Playwright `context.tracing` with screenshots+snapshots+sources. Written per viewport after context close. |

Naming is deterministic (Spec 02 FR: exactly `trace-desktop.zip`/`trace-mobile.zip`;
screenshots end `_desktop.png`/`_mobile.png`). Max possible files per run:
`1 result.json + 2 traces + up to 20 screenshots` (10 pages × 2 viewports).

Spec 04 currently reads **only** `result.json` via `_read_result_json()`
(`container.get_archive("/out/result.json")`, in-memory tar parse). Screenshots and
traces are produced but **discarded** when the volume is force-removed in `finally`.
Spec 05 must archive the whole `/out` tree before that cleanup.

## 2. Spec Kit / Handoff contract for artifacts (exact values found)

From `F6_Frontend_Developer_Handoff.pdf` §12b/12c and Spec Kit API Contract:

- **GridFS bucket**: `frontend_artifacts` — a *separate* bucket, NOT the default `fs`.
  Spec Kit explicitly notes `get_gridfs()` returns the default `fs` bucket, so F6 must
  build its own `GridFS(get_mongo_db(), collection="frontend_artifacts")`.
- **GridFS `files` fields**: `_id` (ObjectId), `filename`, `length`, `chunkSize`,
  `uploadDate`, plus `contentType` (`image/png` or `application/zip`) and
  `metadata.*`: `artifact_id` (`fa_<hex>`, unique), `run_id`, `user_id`, `type`
  (`screenshot | trace`), `viewport`, `page_url`, `size_bytes` (= length).
- **Run document embeds** `artifacts: [{id, type, viewport, page_url, content_type,
  size_bytes}]`; `pages[]` entries carry `screenshot_artifact_id` (`fa_<hex>` or null);
  top-level `artifacts_expired` bool (default false).
- **Caps** (exact, from handoff): **40 screenshots, 5 MB each; trace 20 MB;
  50 MB total per run**. Artifact policy = "names, magic bytes, caps" — any artifact
  failing policy is **dropped and logged; the run still finishes**. Audit event
  `artifact_dropped` exists in `frontend_audit`.
- **Retention**: GridFS files purged at **30 days**, then run doc gets
  `artifacts_expired=true`; `GET artifact` then returns **410 `artifacts_expired`**.
  Run documents deleted at 90 days. "GridFS files are purged first, then the run is
  marked, so no orphan chunks remain."
- **Download response**: binary body, `Content-Type: image/png` / `application/zip`,
  `Cache-Control: private, max-age=3600` (screenshot), `Content-Disposition: attachment;
  filename="trace-<run_id>-<viewport>.zip"` (trace), `X-Content-Type-Options: nosniff`.
  Errors: 401, 404 (`resource` = artifact|run), 410 `artifacts_expired`.
- **Auth**: download "reads the stored run (user_id + project_id); no UPM call" —
  same as `GetRunView` today.
- **Pipeline position** (Spec Kit diagram): step 10 "Collect — `get_archive` of `/out`,
  container removed in `finally`" → step 11 "Store — Validate, cap, GridFS →
  `frontend_artifacts`" → step 12 "Finish — classify.py: final status; parsed report
  saved".

## 3. Existing Mongo/GridFS patterns in the repo

- `core_ai/mongo_utils.py`: `get_mongo_db()` (allowed via `upm_access.py` seam),
  `get_gridfs()`/`save_to_gridfs()`/`read_from_gridfs()`/`delete_from_gridfs()` —
  **all use the default `fs` bucket and are Feature-1-owned**; F6 must not call them
  for artifacts (Charter §4: default `fs` is off-limits). Pattern to mirror: build
  `GridFS(db, collection="frontend_artifacts")` directly.
- `services/frontend_testing/repo.py`: `FrontendRunRepo` ABC + `MongoFrontendRunRepo`
  (indexes on `run_id` unique, `(project_id,user_id)`; `create/get/list_by_project/
  update`) + `InMemoryFrontendRunRepo` + `get_run_repo()`/`set_run_repo()`. An
  `ArtifactRepo`/artifact-store should mirror this shape (interface + Mongo + InMemory
  + accessor) per Charter §6 "mirror, never import".
- `services/frontend_testing/models.py`: `new_run_id()` = `fr_`+12hex,
  **`new_artifact_id()` = `fa_`+10hex already exists** (Spec 01 placeholder).
- `services/frontend_testing/statuses.py`: `RunStatus` incl. `ENVIRONMENT_ERROR`.
- `services/frontend_testing/errors.py`: `ApiError` with `to_response(status)`;
  helpers `validation_error/unauthorized/not_found/service_unavailable/rate_limited`.
  **No `artifacts_expired` helper yet** — and no 410 mapping in `F6APIView.handle_exception`
  status_map (needs an additive entry later).
- `views/frontend_test_views.py`: `GetArtifactView.get()` already exists as a stub —
  authorizes run ownership (`run.user_id` + `project_id` vs JWT/path, 404 on mismatch)
  then raises `ApiError("artifact_not_found", ..., {})` → 404. Spec 05 replaces the tail.
- `urls.py`: routes already registered —
  `.../frontend-runs/<str:run_id>/artifacts/<str:artifact_id>/` → `GetArtifactView`
  (`f6-get-artifact`). **No list-artifacts route exists**; the handoff/Spec Kit embed
  the artifact list inside `GET run` (`artifacts[]`), so a separate
  `GET .../artifacts/` list endpoint is *not* in the reference contract (see OQ-1).
- `serializers/frontend_test_serializer.py`: `ArtifactSerializer` placeholder exists
  (`artifact_id, run_id, artifact_type, filename, created_at`) — field names differ
  from the handoff (`id, type, viewport, page_url, content_type, size_bytes`);
  reconcile in Gate B.
- Settings already has `F6_ARTIFACTS_COLLECTION = 'frontend_artifacts'`
  (settings.py:284) — intended as the GridFS bucket/collection name.
- `celery_tasks/frontend_tasks.py::run_smoke`: terminal `repo.update()` writes
  `status/error/finished_at/pages/exit_code/blocked`. Artifact ingestion must extend
  this update (or precede it) with `artifacts[]`, `artifacts_expired:false`, and
  `screenshot_artifact_id` per page.
- `docker_runner.py`: `_read_result_json(container)` shows the `get_archive` →
  tar-stream → bytes pattern to reuse for whole-`/out` archival. `run()`'s `finally`
  removes container + volume — **the archive read must complete before `finally`**.

## 4. Proposed metadata schema + ID helper

GridFS file document (bucket `frontend_artifacts`):

```
filename:        home_desktop.png | trace-desktop.zip | result.json (if stored — see OQ-3)
contentType:     image/png | application/zip | application/json
length:          bytes (GridFS-managed)
metadata: {
  artifact_id:   "fa_" + 10 hex   (new_artifact_id(), unique index)
  run_id:        "fr_..."
  user_id:       run.user_id     (denormalized for owner checks/purge)
  project_id:    run.project_id  (denormalized for purge scoping)
  type:          "screenshot" | "trace" | "result" | "other"
  viewport:      "desktop" | "mobile" | null
  page_url:      page URL for screenshots; null for traces
  size_bytes:    == length
  kind/path:     original /out-relative path (for traceability)
  created_at:    UTC datetime
}
```

Run document additions: `artifacts: [...]` (public shape: `id, type, viewport,
page_url, content_type, size_bytes`), `artifacts_expired: false`, and per-page
`screenshot_artifact_id`. Indexes: `metadata.artifact_id` unique,
`metadata.run_id`, `(metadata.project_id, metadata.user_id)` for purge.

## 5. Exact ingestion insertion point in the Spec 04 lifecycle

Inside `f6.run_smoke` (`frontend_tasks.py`), between `F6DockerRunner().run()`
returning and the terminal `repo.update()` — but the `/out` bytes must be captured
**inside** `F6DockerRunner.run()` before its `finally` deletes container+volume.

Recommended split (all Docker calls stay in `docker_runner.py`):

1. `docker_runner.py`: add e.g. `RunResult.out_files: dict[str, bytes]` (or
   `archive_out(container) -> dict`) populated in `run()` after `wait()`/`reload()`,
   before `finally` — `container.get_archive("/out")` returns a tar stream;
   unpack in memory like `_read_result_json`. Bounded by caps (see §2) — enforce a
   hard ceiling while reading to avoid unbounded memory (50 MB/run cap ⇒ ~50 MB max;
   still stream-check per file).
2. New F6 module `services/frontend_testing/artifacts.py` (pure functions + store):
   validate name/magic-bytes/size caps → `GridFS(db, collection=F6_ARTIFACTS_COLLECTION)`
   put → build `artifacts[]` metadata + `screenshot_artifact_id` page links → drop
   (log + `frontend_audit` `artifact_dropped`) on policy failure.
3. `run_smoke`: after `run_result` returns, call artifact store with
   `run_result.out_files` + parsed `result_json`; merge artifact metadata into the
   terminal `repo.update()` payload so `artifacts[]`/`pages[].screenshot_artifact_id`/
   `artifacts_expired` land atomically with the terminal status. Ordering matters:
   GridFS puts happen first; if the terminal Mongo write then fails and Celery retries,
   re-ingestion must be idempotent (see OQ-4).

Edge cases: `environment_error` runs may still have partial `/out` (e.g. exit 3/4 write
result.json + some screenshots) — Spec Kit says "Partial pages and artifacts may still
be present"; store whatever passes policy regardless of final status. Timeout-killed
(124)/OOM (137) containers may have a partial tar — treat archive failure as
non-fatal (log, continue with `result_json=None` path already handled).

## 6. API contract sketch

```
GET /api/analysis/tests/projects/<uuid:project_id>/frontend-runs/<run_id>/artifacts/<artifact_id>/
  auth: UpmJWTAuthentication; run lookup by run_id; owner check
        run.user_id == JWT user AND run.project_id == path project_id → else 404 not_found
  artifact lookup: GridFS files metadata.artifact_id == artifact_id AND run_id matches
  states:
    run.artifacts_expired == true            → 410 artifacts_expired
    artifact missing / wrong run / wrong user → 404 not_found (details.resource="artifact"|"run")
    mongo/gridfs down                        → 503 service_unavailable
  200: HttpResponse/StreamingHttpResponse(bytes), headers:
    Content-Type: image/png | application/zip | application/json
    Content-Disposition: attachment; filename="<safe name>" (trace: trace-<run_id>-<viewport>.zip)
    Cache-Control: private, max-age=3600   (screenshots; decide for zip)
    X-Content-Type-Options: nosniff
```

`GetArtifactView` stub already performs the run-owner check; replace the trailing
`artifact_not_found` raise with the lookup+stream. `F6APIView.handle_exception`
status_map needs `"artifacts_expired": 410` added (additive). List endpoint: spec kit
embeds `artifacts[]` in `GET run` — likely no separate list route (OQ-1); if Gate B
wants `GET .../artifacts/`, it is a new additive route.

## 7. Shared files Spec 05 would touch later (list only — no edits in Gate A)

- `Ai_project/core_ai/views/frontend_test_views.py` — implement `GetArtifactView`, maybe add list view.
- `Ai_project/core_ai/urls.py` — possibly add `GET .../artifacts/` list route (additive block).
- `Ai_project/core_ai/serializers/frontend_test_serializer.py` — real `ArtifactSerializer` fields.
- `Ai_project/core_ai/services/frontend_testing/errors.py` — `artifacts_expired()` helper (F6-owned).
- `Ai_project/core_ai/services/frontend_testing/artifacts.py` — **new** F6 module (store, caps, magic bytes).
- `Ai_project/core_ai/services/frontend_testing/docker_runner.py` — `/out` archive capture (F6-owned).
- `Ai_project/core_ai/celery_tasks/frontend_tasks.py` — ingestion call + terminal payload (F6-owned).
- `Ai_project/core_ai/tests/frontend_testing/` — new `test_artifacts.py` etc. (F6-owned).
- `Ai_project/Ai_project/settings.py` — only if new `F6_*` settings needed (e.g. caps/retention days), additive block.
- `docker-compose.yml` — **likely no changes** (GridFS is in existing Mongo; no new service).
- Retention purge (30-day) likely belongs to Spec 06 hardening/beat — confirm scope (OQ-5).

## 8. Open questions that block Gate B

- **OQ-1 — List endpoint**: Spec Kit embeds `artifacts[]` inside `GET run`; the user's
  scope lists `GET .../artifacts` (list) + `GET .../artifacts/<id>`. Does Spec 05 add a
  dedicated list route (additive urls.py edit), or is the embedded array sufficient?
- **OQ-2 — `result.json` as an artifact?** User scope says kinds `screenshot|trace|
  result|other`, but Spec Kit `metadata.type` enum is only `screenshot | trace` and the
  parsed report is "saved" as the run document itself (step 12). Store `result.json`
  blob too, or treat run doc as the report?
- **OQ-3 — Metadata home**: handoff puts artifact metadata in GridFS `files.metadata`
  + embedded `runs.artifacts[]`. Do we also need a separate `frontend_artifacts`
  *metadata* collection, or is GridFS metadata + run-embedded array authoritative?
  (Charter lists `frontend_artifacts` as the GridFS collection — consistent with
  bucket-only.)
- **OQ-4 — Retry idempotency**: if GridFS puts succeed but terminal `repo.update()`
  fails → Celery retry re-runs ingestion. Re-`put` creates duplicate blobs. Options:
  deterministic check (query `metadata.run_id`+path before put) or accept duplicates
  and dedupe at read. Needs a decision.
- **OQ-5 — Retention scope**: 30-day purge + `artifacts_expired` + 410 is specified,
  but purge machinery (beat task) may be Spec 06 hardening. Does Spec 05 implement
  only the flag/check (return 410 when set) and defer the purge job?
- **OQ-6 — Size enforcement point**: caps are per-artifact (5 MB png / 20 MB zip) and
  50 MB/run. Enforce during `/out` archive read (memory bound) or post-read before
  GridFS put? Both? What happens to `result.json` if total exceeds 50 MB — drop
  largest-first or drop traces?
- **OQ-7 — `artifacts_expired` on non-terminal/partial runs**: flag default false;
  set true only by purge. Confirm no other writer.
- **OQ-8 — `other` kind**: user scope allows `other`; runner only produces
  screenshot/trace (+result.json?). Confirm whether `other` is future-proofing only.
- **OQ-9 — Content-Disposition for screenshots**: handoff shows `attachment` for trace;
  screenshots "render in the response viewer" (inline?). Confirm `inline` vs
  `attachment` per type.
- **OQ-10 — Secret redaction**: scope says "no secret values persisted; redact if
  present in filenames/logs only as already required". `page_url`/`filename` derive
  from target URLs which could embed credentials in userinfo/query — confirm whether
  Spec 05 must sanitize `page_url`/filename before storing (guard.py/validate_url
  may already strip; verify in Gate B).
