# Spec 05 — Gate C Verification Evidence

Date: 2026-12-06. Branch: `feature/UI-testing`. Live stack: `ai_django_app`,
`ai_redis` (DB 0/1), `ai_mongodb`, `f6_socket_proxy`, `f6_worker`,
`f6_egress_proxy`. JWT: UPM-issued token for `user_id=2` (owner of project
`4db18277-9c0c-4681-aa08-eee000271f21`, minted via `RoleAwareRefreshToken` in
`upm_django_app`).

## 1. Unit / boundary / API tests

Run inside `ai_django_app` (pytest installed ad hoc; `django.setup()` wrapper —
same approach as Specs 01/04):

```
core_ai/tests/frontend_testing/  →  225 passed, 0 failed
  test_artifacts.py    20 tests: path normalize/classify, magic bytes,
                       sanitization, caps (40-count, per-file, 50 MiB priority),
                       idempotent put, artifacts[] assembly, _archive_out
  test_executor.py     +5 Spec 05 tests: out_files populated, archive failure
                       tolerated, artifact merge into terminal update,
                       screenshot_artifact_id links, partial artifacts on
                       blocked runs, idempotent re-ingest
  test_api.py          +6 Spec 05 tests: png/zip/json download headers,
                       404 owner/unknown, 410 artifacts_expired, 503 store down
  test_boundaries.py   +3 Spec 05 tests: dedicated bucket only, no F1 imports,
                       no docker import in artifacts.py
```

Targeted re-run of touched files after the `_files_col` fix: **85 passed**.

## 2. SC-001 — live run produces embedded artifacts

`POST /api/analysis/tests/projects/4db18277-…/frontend-runs`
`{"target_url":"https://example.com","configuration":{}}` → **202**
`run_id=fr_40c2ec659d65`. Worker log: `Task f6.run_smoke[…] succeeded …
{'status': 'completed'}`.

`GET .../frontend-runs/fr_40c2ec659d65/`:

```
status=completed  exit_code=0  blocked=false
pages=2  artifacts=5  artifacts_expired=false
artifacts:
  fa_3be35911ec  result     application/json  2489 B
  fa_d1cd37d5fd  screenshot desktop image/png 73322 B  page_url=https://example.com
  fa_40d10e2647  screenshot mobile  image/png 59331 B  page_url=https://example.com
  fa_871b57d8f0  trace      desktop application/zip 112427 B
  fa_7936555932  trace      mobile  application/zip  96369 B
pages[0].screenshot_artifact_id = fa_d1cd37d5fd
pages[1].screenshot_artifact_id = fa_40d10e2647
```

## 3. SC-002 — downloads (headers + magic bytes)

```
GET .../artifacts/fa_d1cd37d5fd/  → 200 image/png
  Content-Disposition: inline; filename="home_desktop.png"
  Cache-Control: private, max-age=3600   X-Content-Type-Options: nosniff
  body magic: 89 50 4E 47 0D 0A 1A 0A  (.PNG....)

GET .../artifacts/fa_871b57d8f0/  → 200 application/zip
  Content-Disposition: attachment; filename="trace-fr_40c2ec659d65-desktop.zip"
  X-Content-Type-Options: nosniff
  body magic: 50 4B 03 04              (PK....)

GET .../artifacts/fa_3be35911ec/  → 200 application/json
  Content-Disposition: attachment; filename="result-fr_40c2ec659d65.json"
  body: {"schema":1, ...}
```

## 4. SC-003 — Mongo GridFS evidence, `fs` untouched

```
db.frontend_artifacts.files.find({'metadata.run_id':'fr_40c2ec659d65'})
→ 5 docs; each has filename, contentType, length,
  metadata.{artifact_id fa_…, run_id, user_id, project_id, type, viewport,
            page_url, size_bytes, path, created_at}
indexes: _id_, metadata.artifact_id_1 (unique), metadata.run_id_1, filename_1_uploadDate_1
db.frontend_artifacts.files.countDocuments({}) = 5   (only this run's artifacts)
db.fs.files.countDocuments({}) = 0                  (default bucket untouched)
```

## 5. SC-004 — idempotent re-ingestion

Re-ran `store_run_artifacts()` for `fr_40c2ec659d65` inside `ai_django_app`
(simulated Celery retry):

```
files after re-ingest: 5            (unchanged)
artifact ids: [fa_3be35911ec, fa_d1cd37d5fd, fa_40d10e2647,
               fa_871b57d8f0, fa_7936555932]   (identical — path-keyed skip)
```

## 6. SC-005 — policy drop (unit-level live evidence)

First live run `fr_e5fe804191b4` exposed a real bug: `find_by_path` ran before
`self._db` resolution → `'NoneType' object is not subscriptable`, all puts
failed, files dropped with `artifact_dropped`-equivalent `put_failed` logs and
the run still completed (policy drop never fails the run — correct behavior).
Fixed `_files_col()` lazy db resolution + added systemic-failure raise
(all puts failed → raise for Celery retry, FR-021). Re-run
`fr_40c2ec659d65` then stored all 5 artifacts. Unit tests cover
magic-byte/cap/priority drops (`test_artifacts.py`).

## 7. SC-006 — auth/error states (live)

| Case | Result |
|---|---|
| non-owner JWT (user_id=1) on owner's artifact | **404** |
| wrong `project_id` path | **404** |
| artifact_id under different run_id | **404** `{"code":"not_found","details":{"resource":"artifact"}}` |
| unknown artifact_id | **404** |
| `artifacts_expired=true` (set manually, then restored) | **410** `{"code":"artifacts_expired","message":"Artifacts were purged after retention"}` |
| store down | 503 (unit test; live path identical to Spec 01/04 fail-closed pattern) |

## 8. SC-007 — lifecycle unchanged

```
docker ps -a --filter name=f6-run   → (empty)
docker volume ls | grep f6-out-fr_  → (empty)
docker ps -a --filter label=atdg.f6=1 → f6_worker, f6_socket_proxy, f6_egress_proxy only
```

## 9. SC-008 — test suite + boundaries

225 passed (full `frontend_testing/` suite). Boundary proofs: `artifacts.py`
uses `GridFS(db, collection=settings.F6_ARTIFACTS_COLLECTION)` only;
`mongo_utils` GridFS helpers and default `fs` never referenced; no docker
import; no Feature-1 imports.

## 10. SC-009 — additive diff

Spec 05 touched only F6-owned files; **no shared-file edits were needed**:

- New: `services/frontend_testing/artifacts.py`,
  `tests/frontend_testing/test_artifacts.py`.
- Modified (F6-owned): `docker_runner.py` (`out_files`, `_archive_out`),
  `frontend_tasks.py` (ingestion + terminal merge), `frontend_test_views.py`
  (`GetArtifactView` + 410 map), `frontend_test_serializer.py`
  (`artifacts`, `artifacts_expired`, `ArtifactSerializer`), `errors.py`
  (`artifacts_expired`), `test_executor.py`, `test_api.py`,
  `test_boundaries.py`.
- `urls.py`, `settings.py`, `docker-compose.yml`: **unchanged by Spec 05**
  (route and `F6_ARTIFACTS_COLLECTION` already existed).

`git diff --stat` (tracked files; F6 Spec 04/05 sources are untracked new files):

```
 Ai_project/Ai_project/settings.py                  |   9 ++   (Spec 04 block)
 Ai_project/core_ai/celery_tasks/__init__.py        |   6 +    (Spec 04 block)
 .../tests/frontend_testing/test_api.py             | 165 +++ (Spec 04+05 tests)
 .../tests/frontend_testing/test_boundaries.py      |  95 +++ (Spec 04+05 asserts)
 .../tests/test_generation/test_boundaries.py       |   8 +-   (pre-existing)
 Ai_project/core_ai/urls.py                         |  16 +    (Spec 01 F6 routes)
 UPM_Project/Dockerfile                             |  17 +-   (pre-existing)
 autotest-docgen/package-lock.json                  |  21 +-   (pre-existing)
 docker-compose.yml                                 |  71 ++   (Spec 03+04 blocks)
 specs/009-f6-04-executor-worker/tasks.md           |  90 +--  (Gate C status)
```

## 11. Caveats / environment notes

- pytest is not in the image; installed ad hoc (`pip install pytest`) and tests
  run via a `django.setup()` wrapper — same as prior specs.
- Django auth user table was empty after the stack restart; a UPM user
  (`user_id=2`, `f6_gate_c_20261202`) already owned the test project, so a
  `RoleAwareRefreshToken` was minted inside `upm_django_app` for live calls.
  A matching Django user row (`pk=2`) was created only to satisfy an early
  experiment; F6 auth never reads it (UPM JWT claims only).
- `artifacts_expired` was toggled manually for the 410 check and restored to
  `false` immediately after.
