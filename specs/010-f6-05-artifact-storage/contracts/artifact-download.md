# Contract — F6 Spec 05 Artifact Download API

Route (already registered in Spec 01, `name='f6-get-artifact'`):

```
GET /api/analysis/tests/projects/<uuid:project_id>/frontend-runs/<run_id>/artifacts/<artifact_id>/
Authorization: Bearer <UPM access JWT>
```

## Success — 200 OK (binary body)

Screenshot:

```
HTTP/1.1 200 OK
Content-Type: image/png
Content-Disposition: inline; filename="home_desktop.png"
Cache-Control: private, max-age=3600
X-Content-Type-Options: nosniff
```

Trace:

```
HTTP/1.1 200 OK
Content-Type: application/zip
Content-Disposition: attachment; filename="trace-fr_3f9a1c2b7d4e-mobile.zip"
X-Content-Type-Options: nosniff
```

Result payload:

```
HTTP/1.1 200 OK
Content-Type: application/json
Content-Disposition: attachment; filename="result-fr_3f9a1c2b7d4e.json"
X-Content-Type-Options: nosniff
```

## Errors (existing `{"error":{"code","message","details"}}` shape)

| Status | code | When |
|---|---|---|
| 401 | `unauthorized` | Missing/invalid JWT (`WWW-Authenticate: Bearer`) |
| 404 | `not_found` | Run missing, `run.user_id`/`run.project_id` mismatch, artifact_id unknown or belongs to another run; `details.resource` ∈ `run`, `artifact`, `project` |
| 410 | `artifacts_expired` | `run.artifacts_expired == true` (Spec 06 purge sets it; Spec 05 only reads) |
| 503 | `service_unavailable` | Mongo/GridFS unreachable (fail closed) |

## Run-document contract consumed by this endpoint

- `artifacts[]`: `[{id, type, viewport, page_url, content_type, size_bytes}]`
- `artifacts_expired`: bool (default false)
- `pages[].screenshot_artifact_id`: `fa_…` or null

## GridFS lookup

`frontend_artifacts.files` document matched on
`metadata.artifact_id == <artifact_id>` AND `metadata.run_id == <run_id>`;
blob via `fs.get(<files._id>)`. Bucket `frontend_artifacts` only — never `fs`.
