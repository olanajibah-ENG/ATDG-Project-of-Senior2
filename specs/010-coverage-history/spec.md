# Feature Specification: F3 Coverage History Backend

**Created**: 2026-12-08

**Status**: Approved

**Access policy confirmed**: 2026-12-08

## User Scenarios & Testing

### User Story 1 - Read coverage history (P1)

As a project developer or reviewer, I want to see how line and branch coverage changed over time.

**Independent test**: Seed snapshots for two projects and request history for one project with and without filters.

1. Given snapshots for my project, when I request history, then I receive the project's points in chronological order.
2. Given optional `from`, `to`, or `source` filters, when I request history, then every returned point matches all supplied filters.
3. Given no matching snapshots, when I request history as an authorized user, then I receive HTTP 200 with an empty list.

### User Story 2 - Inspect one snapshot (P1)

As a project developer or reviewer, I want to inspect coverage for each file in a selected snapshot.

**Independent test**: Request a known snapshot and verify its metadata and all saved file entries.

1. Given a snapshot in my project, when I request its details, then I receive the history fields and per-file coverage.
2. Given a missing snapshot or one belonging to a different project, when I request it from my project, then I receive HTTP 404.

### User Story 3 - Compare two snapshots (P2)

As a project developer or reviewer, I want to compare two saved snapshots so I can identify coverage changes by file.

**Independent test**: Compare two snapshots with shared, added, and removed paths and verify the summary and each file result.

1. Given two snapshots in my project, when I compare baseline `a` with target `b`, then I receive a summary and one result per path across the two snapshots.
2. Given a missing comparison parameter, when I request a comparison, then I receive HTTP 400. A supplied ID that cannot be found in my project returns HTTP 404.
3. Given a shared file whose line coverage rose and branch coverage fell, when I compare the snapshots, then its status is `improved` and both signed deltas are returned.

### Edge Cases

- A stored metric can be unavailable. The response preserves it as null, and a delta requires a value on both sides.
- Malformed date filters and reversed date ranges return HTTP 400.

## Requirements

- **FR-001** The AI service exposes three GET endpoints under `/api/analysis/tests/projects/{project_id}/coverage/`: `history`, `{snapshot_id}`, and `compare`.
- **FR-002** All three endpoints allow the project's owning Developer, and any user holding the Reviewer role (read access to all projects). Other authenticated users receive HTTP 403. If access cannot be verified, return HTTP 503. Every snapshot lookup is scoped to the requested project.
- **FR-003** History points expose `snapshot_id`, `project_id`, `version`, optional `commit`, `timestamp`, `line_pct`, `branch_pct`, `source`, and `partial`. History sorts by ascending timestamp, then ascending snapshot ID for equal timestamps. `manual` is the current S4 default. The optional `source` filter matches the stored value exactly, including values introduced later. Detail also exposes `files` with `path`, `line_pct`, and `branch_pct`.
- **FR-004** Comparison requires `a` and `b` and returns both snapshot references, a summary, and file results with `path`, `line_delta`, `branch_delta`, and status. Status values are `improved`, `regressed`, `unchanged`, `added`, and `removed`. Comparable deltas use target minus baseline in percentage points.
  - Paths present only in `b` are `added`. Paths present only in `a` are `removed`.
  - For shared paths, use the first nonzero delta in line-then-branch order, skipping nulls. A positive delta means `improved` and a negative delta means `regressed`. Use `unchanged` when neither metric has a comparable nonzero delta.
- **FR-005** F3 reads the snapshots already saved by S4 in `test_coverage_snapshots`. Serving these endpoints performs zero snapshot writes, test runs, or coverage recomputations.

### Key Entities

- **Coverage snapshot** represents the recorded coverage for one project version and includes totals, source, partial status, and per-file metrics.
- **File comparison** represents the change across two snapshots for one path, with metric deltas where available.

## Success Criteria

- **SC-001** A project with at least three snapshots returns each applicable point once, in chronological order, with the expected detail for each point.
- **SC-002** Comparison returns every path from either snapshot once and reports the expected deltas and statuses.
- **SC-003** Backend tests with in-memory data verify the owning Developer's access and a Reviewer's read access across projects, HTTP 403 for another Developer and HTTP 404 for a snapshot outside the requested project, HTTP 200 for empty history, and project isolation across all three endpoints.

## Assumptions

- Existing snapshots store `version_number` and `created_at`; the API exposes these as `version` and `timestamp`. Commit is optional because the existing S4 writer does not persist it.
- History uses inclusive time bounds.
