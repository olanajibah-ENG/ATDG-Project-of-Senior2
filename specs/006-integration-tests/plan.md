# S6 Implementation Plan — Integration Tests

**Status**: Approved for implementation

Implement the approved [specification](spec.md), [research](research.md), [data model](data-model.md) and [API contract](contracts/api.md). Work through the checkpoints in order and record the actual regression counts and acceptance evidence at each applicable checkpoint.

| Checkpoint | Record during execution |
| --- | --- |
| CP0 | S4/S5 regression counts and mixed counts after placeholder removal, before enabling groups. |
| CP1 | Regression counts and mixed planning counts with groups enabled, before integration generation. |
| Final | S4/S5 regression counts, SC-001 through SC-008 results and Postman acceptance. |

## 1. Baseline and planning

- Record the verified S5 baseline and the mixed fixture's unit, edge and placeholder counts. Remove per-unit integration placeholders for new jobs. At the removal checkpoint, verify the remaining unit and edge counts before enabling real groups. Keep historical plans and progress readable.
- Add bounded group discovery to the existing graph queries. Apply eligibility and the breadth-first caps before evaluating skip reasons. Resolve duplicates only after evaluating candidate eligibility. Feed executable groups to the existing work-item and record creation path, with stable identity on redelivery.
- Assert the mixed progress total from actual unit items, edge items and integration groups. Complete empty plans before preflight. Cover typed cross-file calls, a same-owner two-hop rejection, missing bodies, unmockable dependencies and skip precedence.

## 2. Strategy and execution

- Register `IntegrationStrategy` with its own context, prompt version and output naming. Build complete group context with the approved line and byte caps before spending model requests. Include patch targets for external I/O and reject generated mocks of group members. Use the full group digest in persisted IDs and paths.
- Route generation, validation, execution, repair and stability checks through the existing pipeline. Finish unit, edge and integration cycles in that order. Integration uses one generation plus up to two repair writes and the shared request budget. Run the existing combined final check and package accepted integration files under the integration bundle path.
- Enable integration `ready` transitions only after the call-phase evidence path in section 3 is wired and verified.
- Verify the controlled enrollment acceptance case and the external mock case with networking disabled. Include an entry-only execution case that exercises `integration_coverage_missing` after the applicable repair path.

## 3. Sandbox call-phase coverage

- Package a repository-owned pytest plugin in the sandbox image, for example `testgen_call_coverage.py`. Load it explicitly for isolated full integration record runs. Keep normal collection, unit, edge and aggregate coverage paths on their current reporting behavior.
- Wrap `pytest_runtest_call` to enter a reserved coverage context for each generated test and leave it in a finally block. Use a single context owner for those runs. Add a sandbox smoke check proving the pinned pytest and coverage stack records setup, teardown and collection separately before wiring acceptance.
- Write `/out/integration-call-lines.json` with a schema version, run ID, source version, `test_sha256` and executed line numbers by relative source path for the generated call contexts. The sandbox runner supplies run and version identity and hashes the mounted test body. The executor reads the artifact from that run's output and the acceptance gate verifies all bindings against the prepared record attempt.
- Intersect verified line evidence with each member's own executable body lines. Exclude definition and decorator lines and nested units. Publish sorted covered IDs and ready evidence together. A missing or malformed report supplies no coverage evidence. Verify separate attempts, setup-only and teardown-only execution, and association with the exact accepted body hash.

## 4. Subset runs

- Add the contracted submit and detail routes. Authorize the owning job, validate the entire selection, and persist the accepted test paths and hashes before scheduling execution. Each run uses its own isolated workspace and result document. Repeated delivery of one run must preserve a committed terminal result.
- Allow identical selections on separate run IDs. Conditionally claim each run with a lease token and deadline. Keep the claim current during execution, allow redelivery to reclaim an expired claim, and fence terminal writes with the current token. Isolate workspaces by run and claim. A stale worker cannot overwrite the winning result.
- Verify source and accepted artifacts against the pinned selection at execution. Persist outcomes per record, including failed tests in completed executions. Use failed status for unavailable artifacts or execution failures without outcomes. Verify concurrent submissions and that later original record changes leave completed subset responses intact.

## 5. Idempotency and cancellation

- Add the partial unique job-key index and normalize creation options after authorization and validation. Insert keyed jobs atomically and reuse the stored job on matching replay. Exercise concurrent creation and release of the key on job deletion or expiry. Keep the existing response shape and status codes in the contract.
- The Compose Mongo service currently declares no replica set. Use a single-document ordering point on the job for cancellation and worker outcome publication. Add an internal monotonic publication sequence and one bounded pending outcome slot. Store the immutable outcome payload in a separate staged document keyed by operation ID before offering the slot. The payload identifies the exact record revision, the output reference and the conditional updates to apply.
- Atomically reserve the slot only for an active job whose cancellation timestamp is absent and whose slot is empty. This reservation is the committed ordering point for the outcome. Workers materialize a reserved outcome to the target record using a revision comparison and persist the operation ID with the record update. For updates to other collections, use operation-ID deduplication and a conditional write at each target. Clear the slot with a compare-and-set after all required writes complete. Route worker publication through this guard, including acceptance, repair outcomes and final artifacts.
- Atomically set `cancel_requested_at` on an active job even when a slot is occupied. No new outcome can reserve the slot after this cutoff. Recover and drain the already reserved operation before marking unfinished records cancelled. A worker crash before reservation leaves only inert staged data. A crash after reservation is recovered by replay. A crash after materialization but before clearing the slot is recovered by detecting the applied operation ID. Cleanup may remove only staged payloads that can no longer be reserved or replayed.
- Preserve the job stage at cutoff through cancellation finalization. Recompute terminal progress from retained and cancelled outcomes while preserving the original total.
- Final job completion requires an empty slot and no cancellation timestamp in its conditional update. If completion wins, cancellation returns the API conflict. If cancellation wins, worker completion cannot publish a later state. Apply the same cutoff in work claims and the dispatch paths, including model-request reservations. In-flight work may finish locally, and its uncommitted outcome cannot publish after the cutoff.
- Add deterministic race and recovery checks on the supported Mongo topology. Cover cancellation before reservation, cancellation with a reserved outcome, late replies, repeated cancellation and crashes at the three publication checkpoints. Validate the existing clients and status filter against the additive `cancelled` status and reason values.

## 6. Acceptance and closeout

Run the S4/S5 regressions and S6 checks against SC-001 through SC-008. Capture baseline and final counts, controlled sandbox evidence and Postman request/response evidence for integration, zero work, subset, replay and cancellation. Record any environment limitations alongside the results. Translate these checkpoints into numbered work items in `tasks.md` after plan review.
