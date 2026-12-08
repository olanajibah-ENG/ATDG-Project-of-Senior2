# F3 Coverage History — Backend Implementation Tasks

**Status** · Backend acceptance complete in the local AI and UPM environment. Ready for frontend integration.

Follow the [approved specification](spec.md) and [implementation plan](plan.md). Review one file at a time before proceeding to the next.

## UPM membership

- [x] **T01 — Confirm the UPM access policy.** Confirmed 2026-12-08. Any Reviewer can read coverage across projects. A Developer can read coverage for projects they own. UPM issues the signed `role_type` claim and provides an owner-scoped project detail endpoint. The project tree proxy shows existing cross-project Reviewer read access.
- [x] **T02 — Integrate the project access check.** Reviewer access uses the signed UPM role claim. Developer access forwards the original Bearer token to the owner-only UPM project detail check. Other roles are denied. Four routed tests passed for allowed and denied roles, UPM 401 and outage responses, and zero Mongo access on denial or verification failure. The temporary local verifier was removed. Role changes take effect for F3 when the caller uses a token with the updated role claim.

## C1 — History and detail

- [x] **T03 — Add the read-only coverage repository.** Implement Mongo and in-memory lookups against the S4 shape. History applies project, inclusive date bounds, and exact source filters, projects summary fields, and sorts by timestamp then snapshot ID. Detail matches both project ID and snapshot ID. Verify backend parity and confirm that construction and requests issue no write or index creation operations.
- [x] **T04 — Check Mongo indexes and query plans.** Depends on T03. List indexes on a representative Mongo environment and run `explain` for unfiltered history and history filtered by date or source. The S4 code declares `(project_id, version_number, source, created_at)`, so verify whether a separate `(project_id, created_at)` index is deployed and which plan actually serves history. If query evidence calls for an index change, record it as an S4 or operations follow-up.
- [x] **T05 — Add history and snapshot detail APIs.** Local development depends on T03 and uses an injected membership fake. Production acceptance also depends on T02. Add serializers, views, and routes, with the reserved history and compare segments ahead of snapshot detail as each route is introduced. Validate filters, serialize timestamps as UTC, and map S4 field names to the API contract. Map Mongo availability failures during repository setup and reads to 503. Verify 200 with an empty list for unknown sources or no matching snapshots, combined filters, tied timestamps, invalid dates, detail with all file metrics, and 404 for missing and cross-project snapshots.

## C2 — Compare

- [x] **T06 — Add the comparison API.** Depends on T05. Require both IDs and use project-scoped lookups. Return the IDs as `a` and `b`, a status count summary, and one result per path in ascending path order. Verify both signed deltas, line-then-branch priority, branch fallback for null or zero line deltas, unchanged metrics, added and removed paths, 400 for missing inputs, and 404 for missing or cross-project snapshots. Check that the compare route resolves independently of snapshot detail.

## Acceptance evidence

### T04 Mongo verification

Verified on 2026-12-08 against local Docker Mongo, collection `ai_mongodb_db.test_coverage_snapshots` (52 snapshots). Loaded `TEST_COVERAGE_SNAPSHOTS_COLLECTION` from the AI settings source and verified that `CoverageRepository.from_settings()` opened that collection on live Mongo.

| Field | BSON type | Snapshots checked |
|---|---|---:|
| `project_id` | string | 52 |
| `snapshot_id` | string | 52 |
| `created_at` | date | 52 |

On project `062d3382-3f12-4417-9277-fa9f64b5fcd8`, Mongo and InMemory returned the same three points in the same order with no filters, with inclusive date bounds, and with the exact source filter added to those bounds.

Both explain plans used `project_id_1_version_number_1_source_1_created_at_1`, with ascending keys `(project_id, version_number, source, created_at)` and a separate blocking `SORT` stage. The collection also had `_id_` and `job_id_1`. No dedicated history index was present.

| History query | Keys examined | Documents examined | Returned |
|---|---:|---:|---:|
| Project only | 3 | 3 | 3 |
| Project, inclusive dates, and exact source | 4 | 3 | 3 |

- S4/operations follow-up: evaluate `(project_id, created_at, snapshot_id)`, all ascending, on a larger project. The final key supports the secondary sort for tied timestamps. Compare `executionTimeMillis`, `totalDocsExamined`, and the presence of a blocking `SORT` before and after.
- Verification was read-only. No indexes were created or modified. F3 uses the shared Mongo helper.
- At the time of this Mongo check, T02 was pending the access policy. T01 subsequently confirmed the rule.

### T05 and T06 local verification

- T05 and T06 passed locally through the actual Django URLconf in the AI Docker container, with an injected membership verifier and an in-memory repository. T07 verified the integrated UPM verifier with real accounts.
- T05 verified combined exact-source and inclusive date filters, ascending snapshot ID for tied timestamps, invalid dates and reversed ranges returning 400, repository setup and read failures returning 503, complete per-file metrics, and missing or cross-project snapshots returning 404.
- T06 verified route precedence, missing comparison parameters, missing and cross-project snapshots, sorted file results, all five statuses, and branch fallback for both null and zero line deltas.
- A local Postman run with a test verifier validates API behavior only. Production authorization evidence requires the UPM membership implementation.

### T07 acceptance verification

- On 2026-12-08, `test_s4_pipeline.py` and `test_api.py` ran in the AI Docker container: 73 passed, with six deprecation warnings.
- The HTTP smoke test used a temporary loopback-only Django listener, the local test verifier, and the three real Mongo snapshots for project `062d3382-3f12-4417-9277-fa9f64b5fcd8`. History, detail, and comparison returned 200. The same run verified empty history for an unknown source and HTTP 400, 401, 403, 404, and 503. The listener stopped after the test. The shared AI service configuration was unchanged.
- On 2026-12-08, manual Postman requests against the running AI and UPM services verified history, detail, and comparison. The owning Developer and Reviewer received 200. The Admin and other Developer were denied with 403. The unauthenticated automated HTTP probe returned 401 on all three routes.
- History returned three snapshots in ascending timestamp order. Detail showed 100% line and branch coverage for `demo7/enrollment.py`. Comparing the first two snapshots returned zero deltas for that file and an unchanged count of one. The Reviewer saw the same results as the owner.
- With the Reviewer token, querying a snapshot under a different project returned 404, an unknown source returned 200 with an empty list, and comparison without `b` returned 400.
- During the local UPM outage, owner history returned 503 and Reviewer history returned 200 with three snapshots. After UPM restarted, owner history returned 200 with the same three snapshots.

| Criterion | Verification |
|---|---|
| SC-001 | T04–T05 verified history filters and order. T07 confirmed ordering and detail against three stored snapshots. |
| SC-002 | T06 verified path union, deltas, all statuses, and counts. T07 confirmed zero deltas and one unchanged file on live data. |
| SC-003 | T02 verified zero Mongo reads on authorization failure. T05–T07 verified authorization, project isolation, empty history, and fail-closed behavior and recovery. |

- [x] **T07 — Run regression and integration checks.** Routed tests, S4 regression tests, and live Postman acceptance were recorded above for SC-001 through SC-003.

## Separate pre-release security task

- [ ] Verify gateway and endpoint authorization for AI explanations, Reviewer AI tasks, and conflict history. Their AI view declarations currently use `AllowAny`. If an unauthenticated request can reach the data, enforce the intended authentication and access policy and verify anonymous denial before deployment. Track this separately from F3 acceptance.
