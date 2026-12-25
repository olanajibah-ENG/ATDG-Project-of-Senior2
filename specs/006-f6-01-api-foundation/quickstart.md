# F6 Spec 01 quickstart — Verify API Foundation

Use this guide after implementation. Record observed values alongside the expectations below.

## 1. Verify the implementation baseline

At T000, record the working branch (feature/UI-testing). Verify the branch exists and is checked out.

Run the test suite from the AI project environment:

```powershell
docker exec ai_django_app python -m pytest core_ai/tests/frontend_testing -q
```

Record the result (expected all tests pass).

## 2. Try the API manually in Postman

1. Obtain a valid Bearer token from UPM for a user who owns a project. Save the token.
2. Save a valid project_id (UUID) for a project the user owns.
3. Set Bearer authentication on the Postman collection.

### Test 1: Create a run with valid data

**Request**:
```
POST /api/analysis/tests/projects/{{project_id}}/frontend-runs
Authorization: Bearer {{token}}
Content-Type: application/json

{
  "target_url": "https://example.com",
  "configuration": {}
}
```

**Expected response (202 Accepted)**:
```json
{
  "run_id": "fr_{{12_hex_chars}}",
  "project_id": "{{project_id}}",
  "user_id": "{{user_id_from_token}}",
  "target_url": "https://example.com",
  "configuration": {},
  "status": "queued",
  "error": null,
  "created_at": "{{timestamp}}",
  "updated_at": "{{timestamp}}"
}
```

**Verify**: run_id starts with `fr_`, status is `queued`, user_id matches token.

### Test 2: Create a run with non-owner project

**Request**: Same as Test 1, but use a project_id the user does not own (or a non-existent project).

**Expected response (404)**:
```json
{
  "error": {
    "code": "not_found",
    "message": "Project not found.",
    "details": {
      "resource": "project"
    }
  }
}
```

### Test 3: Create a run with localhost URL

**Request**: Same as Test 1, but use `"target_url": "http://localhost:8080"`.

**Expected response (400)**:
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

### Test 4: Create a run with private IP

**Request**: Same as Test 1, but use `"target_url": "http://192.168.1.1:80"`.

**Expected response (400)**: Same as Test 3.

### Test 5: Exceed rate limit

Create 10 runs in quick succession (within 1 hour). The 11th request should fail.

**Expected response (429)**:
```json
{
  "error": {
    "code": "rate_limited",
    "message": "Rate limit exceeded. Maximum 10 runs per hour.",
    "details": {
      "limit": 10,
      "remaining": 0,
      "reset_at": "{{timestamp}}"
    }
  }
}
```

### Test 6: List runs for a project

**Request**:
```
GET /api/analysis/tests/projects/{{project_id}}/frontend-runs
Authorization: Bearer {{token}}
```

**Expected response (200)**:
```json
{
  "runs": [
    {
      "run_id": "fr_{{12_hex_chars}}",
      "project_id": "{{project_id}}",
      "user_id": "{{user_id}}",
      "target_url": "https://example.com",
      "status": "queued",
      "created_at": "{{timestamp}}",
      "updated_at": "{{timestamp}}"
    }
  ],
  "total": 1
}
```

**Verify**: Only runs for the specified project are returned.

### Test 7: Get a specific run

**Request**:
```
GET /api/analysis/tests/projects/{{project_id}}/frontend-runs/{{run_id}}
Authorization: Bearer {{token}}
```

**Expected response (200)**: Full run details as in Test 1.

### Test 8: Get run with user mismatch

Use a token from a different user (not the run creator).

**Expected response (404)**:
```json
{
  "error": {
    "code": "not_found",
    "message": "Run not found.",
    "details": {}
  }
}
```

### Test 9: Get artifact (placeholder)

**Request**:
```
GET /api/analysis/tests/projects/{{project_id}}/frontend-runs/{{run_id}}/artifacts/{{artifact_id}}
Authorization: Bearer {{token}}
```

**Expected response (404)**:
```json
{
  "error": {
    "code": "artifact_not_found",
    "message": "Artifact not found or not yet implemented.",
    "details": {}
  }
}
```

### Test 10: Fail closed (Redis/Mongo unavailable)

Stop the Redis or MongoDB container, then attempt any API call.

**Expected response (503)**:
```json
{
  "error": {
    "code": "service_unavailable",
    "message": "A service this route needs did not answer. Try again shortly.",
    "details": {}
  }
}
```

## 3. Verify boundary tests

Run the boundary test suite:

```powershell
docker exec ai_django_app python -m pytest core_ai/tests/test_generation/test_boundaries.py -q
```

**Expected**: All tests pass, including new F6 allowlist checks.

## 4. Record evidence

For each test, record:
- Request method and URL
- Request headers and body
- Response status code
- Response body
- Timestamp

Compile these into verification.md per the charter.
