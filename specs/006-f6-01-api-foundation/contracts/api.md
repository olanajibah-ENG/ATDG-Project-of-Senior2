# F6 Spec 01 API contract — API Foundation

Expected behavior for the [frozen spec](../spec.md). Routes are relative to `/api/analysis/`.

## Create a frontend test run

POST `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs` with a Bearer token and a JSON body.

**Request body**:
```json
{
  "target_url": "https://example.com",
  "configuration": {}
}
```

**Response (202 Accepted)**:
```json
{
  "run_id": "fr_1a2b3c4d5e6f",
  "project_id": "550e8400-e29b-41d4-a716-446655440000",
  "user_id": "123",
  "target_url": "https://example.com",
  "configuration": {},
  "status": "queued",
  "error": null,
  "created_at": "2026-12-02T12:00:00Z",
  "updated_at": "2026-12-02T12:00:00Z"
}
```

**Error responses**:
- 401 `unauthorized`: Missing or invalid Bearer token
- 400 `validation_error`: Invalid project_id (not UUID), missing target_url, invalid URL (SSRF L1 violation)
- 404 `not_found`: Project not found or user not owner (details.resource = "project")
- 429 `rate_limited`: Rate limit exceeded (details.limit, details.remaining)
- 503 `service_unavailable`: Redis or MongoDB unavailable

## List frontend test runs for a project

GET `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs` with a Bearer token.

**Response (200 OK)**:
```json
{
  "runs": [
    {
      "run_id": "fr_1a2b3c4d5e6f",
      "project_id": "550e8400-e29b-41d4-a716-446655440000",
      "user_id": "123",
      "target_url": "https://example.com",
      "status": "queued",
      "created_at": "2026-12-02T12:00:00Z",
      "updated_at": "2026-12-02T12:00:00Z"
    }
  ],
  "total": 1
}
```

**Error responses**:
- 401 `unauthorized`: Missing or invalid Bearer token
- 404 `not_found`: Project not found or user not owner (details.resource = "project")
- 503 `service_unavailable`: Redis or MongoDB unavailable

## Retrieve a specific frontend test run

GET `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs/<run_id>` with a Bearer token.

**Response (200 OK)**:
```json
{
  "run_id": "fr_1a2b3c4d5e6f",
  "project_id": "550e8400-e29b-41d4-a716-446655440000",
  "user_id": "123",
  "target_url": "https://example.com",
  "configuration": {},
  "status": "queued",
  "error": null,
  "created_at": "2026-12-02T12:00:00Z",
  "updated_at": "2026-12-02T12:00:00Z"
}
```

**Error responses**:
- 401 `unauthorized`: Missing or invalid Bearer token
- 404 `not_found`: Run not found, user mismatch, or project_id mismatch
- 503 `service_unavailable`: Redis or MongoDB unavailable

**Authorization rule**: Compare stored `run.user_id` with token user_id AND verify `run.project_id` matches path project_id. Either mismatch returns 404 (not 403).

## Retrieve an artifact (placeholder)

GET `/api/analysis/tests/projects/<uuid:project_id>/frontend-runs/<run_id>/artifacts/<artifact_id>` with a Bearer token.

**Response (Spec 01)**: Always returns 404 `not_found` with code `artifact_not_found`.

**Error response (404)**:
```json
{
  "error": {
    "code": "artifact_not_found",
    "message": "Artifact not found or not yet implemented.",
    "details": {}
  }
}
```

**Note**: Spec 05 will implement actual artifact storage and retrieval. This route exists for API contract stability.

## URL validation (SSRF L1)

**Allowed URLs**:
- `https://example.com` (port 443)
- `http://example.com` (port 80)

**Blocked URLs** (400 `validation_error`):
- `http://localhost:8080` (localhost)
- `http://127.0.0.1:80` (loopback)
- `http://10.0.0.1:80` (private IP)
- `http://172.16.0.1:80` (private IP)
- `http://192.168.1.1:80` (private IP)
- `http://169.254.169.254` (metadata)
- `https://example.com:8443` (port not 80/443)

**Error response (400)**:
```json
{
  "error": {
    "code": "validation_error",
    "message": "Target URL must be a public http/https URL on ports 80 or 443 only.",
    "details": {
      "field": "target_url",
      "value": "http://localhost:8080"
    }
  }
}
```

## Rate limiting

**Default**: 10 runs per hour per user per project.

**Error response (429)**:
```json
{
  "error": {
    "code": "rate_limited",
    "message": "Rate limit exceeded. Maximum 10 runs per hour.",
    "details": {
      "limit": 10,
      "remaining": 0,
      "reset_at": "2026-12-02T13:00:00Z"
    }
  }
}
```

**Configuration**: Env var `F6_RATE_LIMIT_RUNS_PER_HOUR` (default: 10).

## Error response shape

All errors follow the Feature 1 shape:

```json
{
  "error": {
    "code": "<string>",
    "message": "<string>",
    "details": <object>
  }
}
```

**Common error codes**:
- `validation_error`: 400
- `unauthorized`: 401
- `not_found`: 404
- `service_unavailable`: 503

## Authentication

All routes require Bearer token authentication via `UpmJWTAuthentication`.

**Header**: `Authorization: Bearer <token>`

**Token validation**:
- HS256 signature with `TESTGEN_JWT_SIGNING_KEY`
- Must be access token type
- Must contain user_id claim
- Expired/invalid tokens return 401 `unauthorized`
