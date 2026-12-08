# F3 Coverage History — Frontend Implementation Plan

**Status** · Draft for review. Follows [spec.md](spec.md).

Use the frontend's existing framework, routing, API client, authentication, components, and chart library. Add a chart library only if none exists.

## 1. API contract

Base: `/api/analysis/tests/projects/{project_id}/coverage/` on the AI service. Send the caller's Bearer token. Keep the trailing slashes. The owning Developer and any Reviewer have read access. Every snapshot lookup remains scoped to the requested project.

| Request | Returns |
|---|---|
| `GET history/?from=&to=&source=` | Array of points |
| `GET {snapshot_id}/` | One point plus `files[]` |
| `GET compare/?a={id}&b={id}` | `a`, `b`, `summary`, `files[]` |

Filters are optional; omit empty ones. `from` and `to` are inclusive ISO 8601 date-times with an offset. Build the query with `URLSearchParams` so `+` in an offset is encoded. `source` matches exactly; `manual` is the current default.

History point:

```json
{"snapshot_id": "s_2", "project_id": "p1", "version": 2,
 "timestamp": "2026-12-08T10:00:00Z", "line_pct": 80, "branch_pct": 60,
 "source": "manual", "partial": false}
```

Detail adds:

```json
{"files": [{"path": "app.py", "line_pct": 80, "branch_pct": 60}]}
```

Compare:

```json
{"a": "s_1", "b": "s_2",
 "summary": {"improved": 1, "regressed": 0, "unchanged": 0, "added": 0, "removed": 0},
 "files": [{"path": "app.py", "line_delta": 5, "branch_delta": -10, "status": "improved"}]}
```

`line_pct` and `branch_pct` can be null. `commit` is optional. Added and removed files have null deltas. Branch on the HTTP status, not on error message text.

## 2. Build order
1. API layer with a mock implementation shaped like the examples (at least three points, plus null and empty cases).
2. Section, chart, empty, loading, and error states on mock data.
3. Snapshot detail.
4. Comparison selection, summary, and table.
5. Switch to the live API, then verify.

## 3. State
Clear data when the project changes. Ignore late responses from an earlier project, snapshot, or comparison.

## 4. Dependencies
As of 2026-12-08, the backend has passed local acceptance for all three registered routes, with live Mongo snapshots and UPM accounts. The owning Developer and any Reviewer can read coverage. A different Developer and an Admin receive HTTP 403. The owner check uses UPM. During the verified UPM outage, owner requests returned HTTP 503 while Reviewer requests returned HTTP 200. Frontend integration can use the live AI API. Mocks remain available for UI state testing.
