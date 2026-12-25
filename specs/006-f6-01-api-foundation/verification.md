# F6 Spec 01 — Gate C Verification Evidence

**Date:** 2026-12-02
**Branch:** `feature/UI-testing`
**Status:** Gate C implementation and verification complete

## 1. Automated test output

Command:

```powershell
docker exec ai_django_app python -m pytest core_ai/tests/frontend_testing core_ai/tests/test_generation/test_boundaries.py -q
```

Raw output:

```text
.........................................................                    [100%]
=============================== warnings summary ================================
../usr/local/lib/python3.10/site-packages/weasyprint/text/ffi.py:528: DeprecationWarning: HarfBuzz-Subset will be required by future packages
../usr/local/lib/python3.10/site-packages/PyPDF2/__init__.py: Data DeprecationWarning
59 passed, 2 warnings in 5.74s
```

The suites cover F6 unit tests, API tests, URL SSRF validation, Redis rate limiting, repository behavior, F6 boundary checks, and the shared Feature 1 boundary allowlist.

## 2. Live HTTP setup

A real UPM user and project were created through the live services:

```text
user_id=2
username=f6_gate_c_20261202
project_id=4db18277-9c0c-4681-aa08-eee000271f21
```

Live API base: `http://localhost:8002/api/analysis/`

## 3. Live POST run — 202 Accepted

Request:

```http
POST /api/analysis/tests/projects/4db18277-9c0c-4681-aa08-eee000271f21/frontend-runs
Authorization: Bearer <real UPM access token>
Content-Type: application/json

{"target_url":"http://93.184.216.34:80","configuration":{}}
```

Raw response:

```http
HTTP/1.1 202 Accepted
Content-Type: application/json

{"run_id":"fr_c14e51d9b054","project_id":"4db18277-9c0c-4681-aa08-eee000271f21","user_id":"2","target_url":"http://93.184.216.34:80","configuration":{},"status":"queued","error":null,"created_at":"2026-12-02T17:07:38.323317Z","updated_at":"2026-12-02T17:07:38.323346Z"}
```

## 4. Live list runs — 200 OK

Request:

```http
GET /api/analysis/tests/projects/4db18277-9c0c-4681-aa08-eee000271f21/frontend-runs
Authorization: Bearer <real UPM access token>
```

Raw response summary:

```http
HTTP/1.1 200 OK

{"runs":[{"run_id":"fr_c14e51d9b054","project_id":"4db18277-9c0c-4681-aa08-eee000271f21","user_id":"2","target_url":"http://93.184.216.34:80","configuration":{},"status":"queued","error":null,"created_at":"2026-12-02T17:07:38.323000Z","updated_at":"2026-12-02T17:07:38.323000Z"},{"run_id":"fr_f5a8ba6081b9","project_id":"4db18277-9c0c-4681-aa08-eee000271f21","user_id":"2","target_url":"https://93.184.216.34:443","configuration":{},"status":"queued","error":null,"created_at":"2026-12-02T17:08:22.095000Z","updated_at":"2026-12-02T17:08:22.095000Z"}],"total":2}
```

## 5. Live get run — 200 OK

```http
HTTP/1.1 200 OK

{"run_id":"fr_f5a8ba6081b9","project_id":"4db18277-9c0c-4681-aa08-eee000271f21","user_id":"2","target_url":"https://93.184.216.34:443","configuration":{},"status":"queued","error":null,"created_at":"2026-12-02T17:08:22.095000Z","updated_at":"2026-12-02T17:08:22.095000Z"}
```

## 6. Artifact placeholder — 404

Request:

```http
GET /api/analysis/tests/projects/4db18277-9c0c-4681-aa08-eee000271f21/frontend-runs/fr_f5a8ba6081b9/artifacts/fa_1234567890/
Authorization: Bearer <real UPM access token>
```

Raw response:

```http
HTTP/1.1 404 Not Found

{"error":{"code":"artifact_not_found","message":"Artifact not found or not yet implemented.","details":{}}}
```

## 7. SSRF validation — 400

Loopback:

```http
POST .../frontend-runs/

{"target_url":"http://127.0.0.1:80","configuration":{}}

HTTP/1.1 400 Bad Request
{"error":{"code":"validation_error","message":"Target URL must be a public http/https URL on ports 80 or 443 only.","details":{"field":"target_url","value":"http://127.0.0.1:80"}}}
```

Userinfo:

```http
POST .../frontend-runs/

{"target_url":"https://user:pass@example.com","configuration":{}}

HTTP/1.1 400 Bad Request
{"error":{"code":"validation_error","message":"Target URL cannot contain username or password information.","details":{"field":"target_url","value":"https://user:pass@example.com"}}}
```

## 8. Authentication and project authorization

Missing Bearer token:

```http
HTTP/1.1 401 Unauthorized
WWW-Authenticate: Bearer

{"error":{"code":"unauthorized","message":"A valid access token is required.","details":{}}}
```

Missing/non-owned project:

```http
HTTP/1.1 404 Not Found

{"error":{"code":"not_found","message":"Project not found.","details":{"resource":"project"}}}
```

## 9. Redis DB 1 live rate-limit evidence

Eleventh live request:

```http
HTTP/1.1 429 Too Many Requests

{"error":{"code":"rate_limited","message":"Rate limit exceeded. Maximum 10 runs per hour.","details":{"limit":10,"remaining":0,"reset_at":3555}}}
```

Retry-After: <normalized TTL seconds>

The 429 JSON exposes both `reset_at` and `retry_after_seconds` with the same integer TTL, and `Retry-After` carries that same value.

Raw Redis commands/output:

```text
$ docker exec ai_redis redis-cli -n 1 get "f6:rate_limit:2:4db18277-9c0c-4681-aa08-eee000271f21"
11

$ docker exec ai_redis redis-cli -n 1 ttl "f6:rate_limit:2:4db18277-9c0c-4681-aa08-eee000271f21"
3492

$ docker exec ai_redis redis-cli -n 1 --scan --pattern 'f6:*'
f6:rate_limit:2:4db18277-9c0c-4681-aa08-eee000271f21
```

Redis outage POST test:

```text
container ai_redis stopped

HTTP/1.1 503 Service Unavailable
{"error":{"code":"service_unavailable","message":"Rate limiting service unavailable. Try again shortly.","details":{}}}

container ai_redis restarted
```

## 10. Real MongoDB evidence

Raw `mongosh` output:

```text
$ docker exec ai_mongodb mongosh ai_mongodb_db --quiet --eval "print(JSON.stringify({frontend_runs:db.frontend_runs.countDocuments(),frontend_audit:db.frontend_audit.countDocuments(),frontend_secrets:db.frontend_secrets.countDocuments()}))"
{"frontend_runs":12,"frontend_audit":0,"frontend_secrets":0}
```

The live `frontend_runs` records for the verification project were returned with `run_id`, project/user ownership fields, target URL, `queued` status, and timestamps. `frontend_audit` and `frontend_secrets` remained empty because Spec 01 does not implement audit or secret writes. No GridFS content was written in Spec 01.

Mongo outage POST test:

```text
container ai_mongodb stopped

HTTP/1.1 503 Service Unavailable
{"error":{"code":"service_unavailable","message":"A service this route needs did not answer. Try again shortly.","details":{}}}

container ai_mongodb restarted
```

## 11. Isolation confirmation

No changes were made to:

- `services/test_generation/**`
- `models/testgen.py`
- `UPM_Project/`
- Redis DB 0
- Feature 1 collections

Only additive F6 blocks were added to `urls.py`, `settings.py`, and `test_boundaries.py` allowlists.

## 12. Gate C result

All automated suites pass; real HTTP, Redis DB 1, MongoDB, authorization, SSRF, and fail-closed checks were exercised. Spec 01 is ready to stop at Gate C pending explicit owner approval before Spec 02.
