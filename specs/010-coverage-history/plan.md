# F3 Coverage History — Backend Implementation Plan

**Status** · Backend implemented and accepted in local integration on 2026-12-08.

Implement the [approved F3 specification](spec.md) in the AI service. Deliver C1 history and detail first, followed by C2 comparison. All three endpoints read existing S4 snapshots.

## 1. Project authorization

Access policy confirmed on 2026-12-08. The owning Developer and any user holding the Reviewer role can read project coverage. Validate the caller with the existing AI UPM JWT authentication. UPM signs the `role_type` claim, which AI preserves in `request.user.claims`. For a Developer, verify project ownership through the existing UPM project detail route with the caller's token. It only returns the caller's own projects. The UPM project tree proxy demonstrates cross-project Reviewer read access and also permits Admin. F3 admits only the roles specified in FR-002.

Check access before reading snapshots. Return 401 for a rejected token, 403 for authenticated callers outside the allowed roles or ownership scope, and 503 when authorization cannot be verified. Snapshot lookups remain scoped to the requested project for both roles. Verify against real UPM accounts before acceptance.

**Done when** · The owning Developer and a Reviewer can read coverage, another Developer gets 403, an unavailable authorization check fails closed, and a Reviewer gets 404 for a snapshot queried under a different project.

## 2. C1 coverage repository, history, and detail

Add a read-only `coverage_repository.py` under `Ai_project/core_ai/services/coverage_history/` with Mongo and in-memory implementations. Use the existing Mongo connection and `TEST_COVERAGE_SNAPSHOTS_COLLECTION` setting. Query history by project, inclusive `created_at` bounds, and exact `source` when supplied. Sort by `created_at` then `snapshot_id`, both ascending. Project history fields in Mongo so the query skips file data. Fetch detail by both project ID and snapshot ID. Use the same scoped lookup for comparison. Repository construction performs no index creation or writes.

Add coverage views and serializers under `core_ai/views/` and `core_ai/serializers/`. Register the routes in `core_ai/urls.py`, with the static `history/` and `compare/` paths ahead of the snapshot detail path. Use the AI service's existing trailing slash convention. Accept ISO 8601 date-times with offsets for `from` and `to`, normalize them to UTC, and return 400 for invalid values or reversed bounds. Serialize stored `created_at` as UTC `timestamp`, `version_number` as `version`, and each stored file's `file` as `path`. Preserve null metrics. Omit `commit` when absent. An unknown source matches no snapshots and produces an empty history.

**Done when** · History filters and sorting match the spec, empty history returns 200 with `[]`, and detail returns 404 for missing and cross-project snapshots.

## 3. C2 comparison

Validate both query parameters, then load baseline `a` and target `b` through the same project-scoped repository lookup. Return 400 for missing or blank parameters and 404 when either snapshot is unavailable in the requested project. Match files by stored path and return the union in ascending path order. Subtract the baseline from the target in percentage points when both metrics are available. Added and removed paths have null deltas. For shared paths, use the first nonzero comparable delta in line-then-branch order to determine status. Count each status in the summary, including zero counts.

**Done when** · Comparison returns both deltas and the expected status for conflicting changes, branch fallback, unchanged metrics, missing metrics, and paths present in only one snapshot.

## 4. API examples

`GET /api/analysis/tests/projects/p1/coverage/history/?source=manual` · HTTP 200

```json
[
  {
    "snapshot_id": "s_2",
    "project_id": "p1",
    "version": 2,
    "timestamp": "2026-12-08T10:00:00Z",
    "line_pct": 80,
    "branch_pct": 60,
    "source": "manual",
    "partial": false
  }
]
```

`GET /api/analysis/tests/projects/p1/coverage/s_2/` · HTTP 200

```json
{
  "snapshot_id": "s_2",
  "project_id": "p1",
  "version": 2,
  "timestamp": "2026-12-08T10:00:00Z",
  "line_pct": 80,
  "branch_pct": 60,
  "source": "manual",
  "partial": false,
  "files": [{"path": "app.py", "line_pct": 80, "branch_pct": 60}]
}
```

`GET /api/analysis/tests/projects/p1/coverage/compare/?a=s_1&b=s_2` · HTTP 200

```json
{
  "a": "s_1",
  "b": "s_2",
  "summary": {"improved": 1, "regressed": 0, "unchanged": 0, "added": 0, "removed": 0},
  "files": [{"path": "app.py", "line_delta": 5, "branch_delta": -10, "status": "improved"}]
}
```

## 5. Verification

Exercise the three Django routes using an in-memory repository seeded with S4-shaped documents for two projects. Cover authorization and project isolation on every route, combined history filters and boundary timestamps, stable ordering, empty history, detail mapping, route precedence, and comparison status and summary. Check Mongo query shape and projections against the in-memory behavior. Run the existing S4 snapshot and job coverage regressions. Verify the three endpoints against a project with at least three stored snapshots and both authorized roles after T02 integrates UPM authorization.

**Done when** · Evidence covers SC-001 through SC-003 in the specification.
