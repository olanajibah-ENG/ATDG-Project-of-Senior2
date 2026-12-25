# F6 Spec 01 acceptance evidence

## Manual Postman/HTTP acceptance — complete

Live project: `4db18277-9c0c-4681-aa08-eee000271f21`
Live run IDs include `fr_c14e51d9b054` and `fr_f5a8ba6081b9`.

| Test | Observed result |
| --- | --- |
| 01 — Create run with valid data | 202 Accepted, `status: queued` |
| 02 — Create run with non-owner/missing project | 404 `not_found`, details.resource=`project` |
| 03 — Loopback URL | 400 `validation_error` |
| 04 — Private IP | 400 `validation_error` (covered unit and live loopback/userinfo) |
| 05 — Exceed rate limit | 429 `rate_limited` on 11th request |
| 06 — List runs | 200, project-scoped runs |
| 07 — Get specific run | 200 |
| 08 — Get run mismatch | 404 `not_found` (unit covered) |
| 09 — Artifact placeholder | 404 `artifact_not_found` |
| 10 — Fail closed | Redis 503; Mongo 503 |

## Test suite results — complete

- F6 unit/API/boundary suites plus shared boundary suite: **59 passed**, 2 dependency warnings.

## Verification.md — complete

Raw evidence is recorded in `verification.md`, with a Postman collection in `postman/f6-spec01.postman_collection.json`.
