# F6 Spec 01 data model — API Foundation

This design follows the [research decisions](research.md) and [implementation plan](plan.md). Field names below describe persistence.

## Frontend run document (frontend_runs collection)

| Field | Type | Meaning and constraints |
|---|---|---|
| run_id | string | Primary key, format `fr_` + 12 hex characters (e.g., `fr_1a2b3c4d5e6f`). Unique index. |
| project_id | string | UUID of the UPM project, stored as string. Matches UPM route `<uuid:project_id>`. |
| user_id | string | User ID from JWT token claims. Used for authorization on GET. |
| target_url | string | Public http/https URL on ports 80 or 443 only. Validated via SSRF L1 check. |
| configuration | object | Test configuration (browser, viewport, etc.). Schema defined in Spec 02. Nullable in Spec 01. |
| status | string | Run status. Spec 01: always `queued`. Future specs: `running`, `completed`, `failed`, etc. |
| error | object | Nullable. Error details if run failed. Shape: `{"code": <string>, "message": <string>, "details": <dict>}`. |
| created_at | datetime | UTC timestamp of run creation. |
| updated_at | datetime | UTC timestamp of last update. |

**Indexes**:
- Unique index on `run_id`
- Compound index on `project_id` + `user_id` for efficient listing

**Example document**:
```json
{
  "run_id": "fr_1a2b3c4d5e6f",
  "project_id": "550e8400-e29b-41d4-a716-446655440000",
  "user_id": "123",
  "target_url": "https://example.com",
  "configuration": null,
  "status": "queued",
  "error": null,
  "created_at": "2026-12-02T12:00:00Z",
  "updated_at": "2026-12-02T12:00:00Z"
}
```

## Artifact document (frontend_artifacts GridFS collection)

| Field | Type | Meaning and constraints |
|---|---|---|
| artifact_id | string | Primary key, format `fa_` + 10 hex characters (e.g., `fa_1a2b3c4d5e`). Stored as GridFS file ID. |
| run_id | string | Foreign key to frontend_runs.run_id. |
| artifact_type | string | Type of artifact: `report`, `screenshot`, `video`, `trace`. |
| filename | string | Original filename (e.g., `report.html`, `screenshot.png`). |
| content | binary | Binary content stored in GridFS. |
| metadata | object | Additional metadata (size, created_at, etc.). |
| created_at | datetime | UTC timestamp of artifact creation. |

**Note**: GridFS `frontend_artifacts` is a separate bucket, not the default `fs`. Spec 01 declares the route shape but does not implement storage.

**Example metadata**:
```json
{
  "artifact_id": "fa_1a2b3c4d5e",
  "run_id": "fr_1a2b3c4d5e6f",
  "artifact_type": "report",
  "filename": "report.html",
  "created_at": "2026-12-02T12:05:00Z"
}
```

## Audit document (frontend_audit collection)

| Field | Type | Meaning and constraints |
|---|---|---|
| audit_id | string | Primary key, auto-generated ObjectId. |
| run_id | string | Foreign key to frontend_runs.run_id. |
| action | string | Action performed: `created`, `updated`, `deleted`, `status_changed`. |
| actor | string | Who performed the action: `user:{user_id}`, `system`, `worker`. |
| changes | object | Delta of changes (before/after). Nullable for create/delete. |
| timestamp | datetime | UTC timestamp of audit entry. |

**Indexes**:
- Compound index on `run_id` + `timestamp` for audit trail queries

**Example document**:
```json
{
  "audit_id": ObjectId("..."),
  "run_id": "fr_1a2b3c4d5e6f",
  "action": "created",
  "actor": "user:123",
  "changes": null,
  "timestamp": "2026-12-02T12:00:00Z"
}
```

## Secrets document (frontend_secrets collection)

| Field | Type | Meaning and constraints |
|---|---|---|
| secret_id | string | Primary key, auto-generated ObjectId. |
| run_id | string | Foreign key to frontend_runs.run_id. |
| secret_type | string | Type of secret: `auth_token`, `api_key`, `cookie`. |
| encrypted_value | string | Encrypted secret value. |
| ttl_seconds | int | Time-to-live in seconds. Auto-expired after TTL. |
| created_at | datetime | UTC timestamp of secret creation. |
| expires_at | datetime | UTC timestamp when secret expires. |

**Note**: Secrets are never logged or returned in API responses. Spec 01 declares the collection but does not implement encryption logic.

**Indexes**:
- Compound index on `run_id` + `expires_at` for cleanup queries
- TTL index on `expires_at` for automatic expiration

## Redis keys (DB 1, prefix `f6:`)

| Key pattern | Type | TTL | Purpose |
|---|---|---|---|
| `f6:run:{run_id}` | hash | None | Run metadata cache (optional, for performance). |
| `f6:rate_limit:{user_id}:{project_id}` | string | 3600s | Rate limit counter (runs per hour). |
| `f6:lock:{run_id}` | string | 60s | Distributed lock for run updates (Spec 02+). |

**Rate limit implementation**:
- Key: `f6:rate_limit:{user_id}:{project_id}`
- Value: Integer count of runs created in the current hour window
- TTL: 3600 seconds (1 hour)
- Operation: INCR with EXPIRE on first creation
- Limit: Configurable via `F6_RATE_LIMIT_RUNS_PER_HOUR` (default: 10)

## ID generation

**Run ID** (`services/frontend_testing/models.py`):
```python
def new_run_id():
    """`fr_` + 12 hexadecimal characters."""
    return "fr_" + uuid.uuid4().hex[:12]
```

**Artifact ID** (`services/frontend_testing/models.py`):
```python
def new_artifact_id():
    """`fa_` + 10 hexadecimal characters."""
    return "fa_" + uuid.uuid4().hex[:10]
```

## Repository interface

**FrontendRunRepo interface** (`services/frontend_testing/repo.py`):
```python
class FrontendRunRepo:
    def create(self, run: dict) -> dict:
        """Create a new run. Returns the run with run_id."""
        pass

    def get(self, run_id: str) -> dict | None:
        """Get a run by run_id. Returns None if not found."""
        pass

    def list_by_project(self, project_id: str, user_id: str) -> list[dict]:
        """List all runs for a project owned by a user."""
        pass

    def update(self, run_id: str, fields: dict) -> None:
        """Update run fields."""
        pass
```

**Implementations**:
- `InMemoryFrontendRunRepo`: For unit tests, uses dict + RLock
- `MongoFrontendRunRepo`: For production, uses MongoDB with indexes

**Global helpers**:
```python
def get_run_repo() -> FrontendRunRepo:
    """Get the current run repo (Mongo by default)."""
    pass

def set_run_repo(repo: FrontendRunRepo | None) -> None:
    """Set the run repo (for tests). None resets to Mongo."""
    pass
```

## SSRF L1 URL validation

**Allowed patterns**:
- Scheme: `http` or `https` only
- Host: Public IP addresses only (no private ranges)
- Port: 80 or 443 only

**Blocked patterns** (return 400 `validation_error`):
- `localhost`, `127.0.0.0/8`
- Private IPv4: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`
- Link-local: `169.254.0.0/16`
- Metadata: `169.254.169.254`
- Ports other than 80 or 443

**Implementation**: Use Python `ipaddress` module to parse and validate host.
