# Feature Specification: F3 Coverage History Frontend

**Created**: 2026-12-08

**Status**: Draft for review

Source: the approved F3 backend specification and the F3 two-person work split.

## User Scenarios

### US1 - See coverage over time (P1)
As the project's owning Developer or as a Reviewer, I open Coverage History on the project page and see line and branch coverage over time.

1. With snapshots, a chart shows `line_pct` and `branch_pct` in the order returned by the API.
2. Each point shows its version, local time, `source`, `partial`, and `commit` when present.
3. With no snapshots, an empty state says there are no coverage snapshots yet.

### US2 - Inspect one snapshot (P1)
1. Selecting a point shows its totals and a table of `path`, `line_pct`, `branch_pct`.

### US3 - Compare two snapshots (P2)
1. I choose a baseline (`a`) and a target (`b`) and see the summary counts and a per-file table with both deltas and status.

## Requirements

- **FR-001** Coverage History is a section of the project page.
- **FR-002** The owning Developer and any Reviewer have read-only access. Reviewer access applies across projects. The section provides no run, recompute, edit, or delete actions.
- **FR-003** A null metric or delta displays as "—", never as 0. The chart leaves a gap.
- **FR-004** `commit` may be absent from the response. Hide it then.
- **FR-005** `timestamp` is UTC (`Z`) and displays in the user's local time.
- **FR-006** Show the status returned by the API. Do not recompute it. A file can be `improved` while its branch delta is negative.
- **FR-007** Deltas are signed percentage points (target minus baseline).
- **FR-008** Statuses are readable as text, not by color alone.
- **FR-009** Loading, empty, and error states are distinct.

## Responses

| Code | Meaning | UI behavior |
|---|---|---|
| 200 | Success; history may be `[]` | Data or empty state |
| 400 | Invalid dates, reversed range, or missing `a`/`b` | Ask the user to fix the input |
| 401 | Authentication failed | Use the app's existing sign-in handling |
| 403 | The caller is neither the owning Developer nor a Reviewer | No-access message, no data |
| 404 | Snapshot not available in this project | Not-found message; allow another choice |
| 503 | Access verification or coverage database unavailable | Temporary error with Retry |

## Success Criteria

- **SC-001** A project with at least three snapshots shows each point once, with working detail.
- **SC-002** Comparison shows every returned file with deltas, status, and summary counts.
- **SC-003** The empty state and every response code above are handled.
- **SC-004** A Reviewer can read coverage across projects and sees no modifying controls. A snapshot requested under a different project returns 404.

## Out of Scope
Running tests, recomputing coverage, and creating, changing, or deleting snapshots.
