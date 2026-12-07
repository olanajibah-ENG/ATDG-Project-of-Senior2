# S6 Research — Integration Tests

**Status**: Approved as design notes

## Group discovery

Use the existing test-generation call graph. Build a deterministic adjacency list from resolved local `EXTRACTED` call edges and traverse from eligible public entries. This supports typed receiver calls across classes or modules and two-hop chains without treating imports as interactions. Apply the scope, depth, size and owner rules before building generation context. Keep the enrollment example and a two-hop same-class rejection as separate fixtures.

## Sandbox evidence for covered members

The Python adapter already requests branch coverage and writes aggregate coverage JSON to `/out/cov.json`. Keep that artifact for the existing coverage reports. For isolated integration record runs, add a sandbox-owned pytest hook and a separate call-phase line report. The hook should mark each generated test's call phase with a distinct coverage context, restore the previous context on exit, and keep collection, setup and teardown in separate contexts. Extract covered source files and line numbers for the call contexts only. Validate the hook with setup-only, teardown-only and failing-then-repaired fixtures before connecting it to acceptance.

Map the reported paths and lines to executable body lines in the exact pinned source version. Exclude nested units and definition and decorator lines. Bind the report to the isolated record run and test body hash before computing `covered_unit_ids`. Count evidence only from the accepted attempt. Keep the final combined run's aggregate coverage and subset run results separate from the record acceptance evidence.

## Strategy and ordering

Register integration as a third strategy in the existing registry. Give it its own group context and prompt while reusing the shared job budget, validation, execution and repair machinery. Only external I/O boundaries are candidates for mocks. The integration ceiling is two repairs per record. Unit and edge retain their existing rules. Complete the unit, edge and integration cycles in that order before the shared final run. Finish zero-work jobs at planning before preflight.

## Stable group identity

Use the full lowercase SHA-256 digest of the compact UTF-8 JSON array `[entry_unit_id, sorted_member_unit_ids]`, with non-ASCII characters encoded directly. This preserves identity across runs and member discovery order while distinguishing a change of entry or membership. Use the same digest for `group_id` and the filename group key.

## Cancellation and replay

Use a single atomic ordering point on the job document because the current Compose deployment does not declare a Mongo replica set. Stage the immutable outcome, then reserve the job's pending slot before publishing across collections. The reservation orders that outcome against cancellation. Apply it under target revision and publication-sequence guards and record its operation ID. The [data model](data-model.md#cancellation-and-outcome-publication) defines the stored fields and recovery checkpoints.

Commit the cancellation timestamp even when a reservation exists. Recovery drains that reservation before finalizing cancellation. Unreserved replies arriving after the cutoff cannot publish. Verify cancellation before reservation, cancellation with an occupied slot, and retries before and after the target write. Persist the idempotency key and normalized request identity atomically with the job to prevent concurrent replays from creating duplicate jobs.
