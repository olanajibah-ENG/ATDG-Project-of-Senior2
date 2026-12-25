# Data Model — F6 Spec 05 Artifact Storage

## 1. `/out` → artifact type map (runner output, read-only contract)

| `/out`-relative path | type | content_type | viewport | page_url source |
|---|---|---|---|---|
| `result.json` | `result` | `application/json` | `null` | `null` |
| `screenshots/<slug>_<viewport>.png` | `screenshot` | `image/png` | from filename suffix `_desktop`/`_mobile` | `result_json.pages[]` entry whose `screenshot` == this path |
| `trace-desktop.zip` / `trace-mobile.zip` | `trace` | `application/zip` | `desktop`/`mobile` (from `result_json.traces` keys) | `null` |
| anything else | dropped | — | — | — |

`type=other` exists in the schema for future modes but the Spec 05 store never
emits it (OQ-8).

## 2. GridFS file document — bucket `frontend_artifacts` (`frontend_artifacts.files`)

Standard GridFS fields plus:

| Field | Type | Meaning |
|---|---|---|
| `filename` | string | Safe stored name: `result-<run_id>.json`, `trace-<run_id>-<viewport>.zip`, or the screenshot's safe slug name |
| `contentType` | string | `image/png` \| `application/zip` \| `application/json` |
| `length` | int | Byte length (GridFS-managed; mirrored in `metadata.size_bytes`) |
| `metadata.artifact_id` | string | `fa_` + 10 hex via `new_artifact_id()`; **unique index** |
| `metadata.run_id` | string | Owning run (`fr_…`); index |
| `metadata.user_id` | string | Denormalized from run doc (owner checks/purge) |
| `metadata.project_id` | string | Denormalized from run doc |
| `metadata.type` | string | `screenshot` \| `trace` \| `result` \| `other` |
| `metadata.viewport` | string \| null | `desktop` \| `mobile` \| `null` |
| `metadata.page_url` | string \| null | Sanitized URL (OQ-10) for screenshots; `null` otherwise |
| `metadata.size_bytes` | int | == `length` |
| `metadata.path` | string | Original `/out`-relative path — idempotency key with `run_id` |
| `metadata.created_at` | datetime | UTC |

Indexes: `metadata.artifact_id` unique; `metadata.run_id`; `metadata.path` (within
run queries). No separate metadata collection (OQ-3).

## 3. Run document additions (`frontend_runs`)

```json
{
  "artifacts": [
    {"id": "fa_a1f0c9d2", "type": "screenshot", "viewport": "mobile",
     "page_url": "https://example.com/", "content_type": "image/png",
     "size_bytes": 183422}
  ],
  "artifacts_expired": false,
  "pages": [
    {"url": "...", "viewport": "desktop", "http_status": 200,
     "screenshot": "screenshots/home_desktop.png",
     "screenshot_artifact_id": "fa_1a2b3c4d5e", "checks": [...]}
  ]
}
```

- `artifacts[]` entry fields (public): `id, type, viewport, page_url,
  content_type, size_bytes` — matches Spec Kit/Handoff.
- `pages[].screenshot_artifact_id`: `fa_…` when stored, else `null`.
- `artifacts_expired`: bool, default `false`; only the future purge job sets `true`.

## 4. `frontend_audit` event — `artifact_dropped`

| Field | Value |
|---|---|
| `run_id`, `project_id`, `user_id` | from run doc |
| `event_type` | `artifact_dropped` |
| `created_at` | UTC |
| detail | path + reason (cap/magic/name/size) if the audit writer supports extra fields; otherwise log-only — confirm audit collection write helper during implementation (Spec 01 audit pattern). |

## 5. Caps (binding, OQ-6)

| Limit | Value |
|---|---|
| Screenshots per run | 40 |
| Per screenshot | 5 MiB |
| Per trace | 20 MiB |
| Total per run | 50 MiB |
| Overflow priority | `result.json` → screenshots (path order) → traces |

Policy failure ⇒ drop + `artifact_dropped` + log; run unaffected.

## 6. Sanitization rules (OQ-10)

- Strip URL userinfo (`scheme://user:pass@host` → `scheme://host`).
- Drop query params whose name matches (case-insensitive): `token`, `key`,
  `secret`, `password`, `passwd`, `sig`, `signature`, `auth`, `apikey`, `api_key`.
- Filenames: runner-generated safe slugs only; re-validate `^[A-Za-z0-9._/-]+$`,
  reject `..`/absolute paths.
