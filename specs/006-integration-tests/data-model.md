# S6 Data Model — Integration Tests

**Status**: Approved for implementation

This model follows [spec.md](spec.md) and [research.md](research.md). Existing source version, record evidence, model attempt and coverage snapshot fields remain the basis for S6.

## Jobs and plans

| Field | Stored type and meaning |
| --- | --- |
| `plan.integration_groups` | Array of planned groups. New plans use an empty array when integration has no groups. |
| `plan.skipped[]` | Integration entries identify `level: "integration"`, `unit` (entry unit ID), `path` and `reason` using FR-002. |
| `plan.work_items_count`, `progress.total` | Number of unit work items plus edge work items plus planned integration groups. Retries reuse work item identities. |
| `idempotency_key`, `creation_request_hash` | Internal strings present only on keyed jobs. The hash identifies the normalized creation request described by FR-008a. |
| `cancel_requested_at` | Nullable UTC timestamp. Its first committed value is the cutoff for new work and worker outcomes. |

A group contains `group_id`, `entry_unit_id` and `member_unit_ids`. Store and return member IDs in deterministic breadth-first discovery order, entry first and neighbors traversed in unit-ID order. Derive `group_id` from the full lowercase SHA-256 digest of compact UTF-8 JSON `[entry_unit_id, sorted_member_unit_ids]`, with non-ASCII characters encoded directly. The hash uses a separately sorted copy of all member IDs. The filename's `group_key` is exactly `group_id`.

Store the optional key on the job document and enforce a unique partial index on `(user_id, idempotency_key)` for keyed jobs. Insert the key, request hash and job in one operation. On a uniqueness conflict, retrieve that caller's job and compare normalized request hashes after authorization. The key stays bound in every job state and is released when the job document is deleted or expired. Unkeyed and legacy jobs require no backfill.

## Test records and acceptance evidence

| Field | Stored type and meaning |
| --- | --- |
| `level` | `integration` for new group records. |
| `unit_id`, `entry_unit_id` | Both refer to the entry unit for a new integration record. The existing `file` points to the entry source path. |
| `group_id`, `member_unit_ids` | Copy group identity and ordered member IDs from the saved plan. Enforce one group record per `(job_id, group_id)` for records with a group ID. |
| `test_path` | Generated relative path `tests/generated/integration/test_<entry_stem>_<group_id>__integration.py`. |
| `covered_unit_ids` | Lexicographically ordered array of unique covered members. Initialize to `[]`. Publish it with ready evidence for the accepted per-record run. |
| `evidence` | Existing acceptance evidence tied to the run, pinned source version and exact test body hash. The integration evidence references the call-phase line report from that run. |
| `status`, `reason_code` | Add terminal record status `cancelled` and reason `job_cancelled` for interrupted work. Exhausted integration coverage checks use `test_failed / integration_coverage_missing`, with no acceptance evidence and an empty covered array. |

The call-phase report carries the run ID, source version, `test_sha256` and executed source lines by relative path. The acceptance gate checks those bindings before deriving coverage. Publish status, evidence and covered IDs together. When an accepted body is replaced or its acceptance is revoked, clear the record's previous acceptance evidence and covered IDs together.

Permit `records/?status=cancelled` alone or with the existing level filter. Progress counts these terminalized records in `done` and `by_status.cancelled`. Previously finalized records retain their outcome. A record still eligible for work when cancellation commits is unfinished, even if its latest provisional outcome is a failed attempt.

A cancelled job retains the stage stored at the cutoff. The cancellation finalizer preserves the original progress total and includes a `by_status.cancelled` counter, including zero when no record was cancelled.

Extend record status filtering and reason-code validation to accept the S6 values alongside historical values. Consumers of `progress.by_status` must tolerate additional status keys.

## Cancellation and outcome publication

Use the job document to serialize cancellation, final completion and worker outcome reservations on the deployed Mongo topology. The [implementation plan](plan.md#5-idempotency-and-cancellation) describes the worker and recovery paths.

| Stored field | Purpose |
| --- | --- |
| Job `publication_seq` | Internal monotonic counter, initially zero and incremented on each successful reservation. |
| Job `pending_outcome` | Nullable slot containing `operation_id` and its assigned sequence. At most one reservation is outstanding per job. |
| Staged outcome | Immutable payload keyed by unique `operation_id`, with owning job, target IDs and expected revisions, outcome updates and any immutable artifact references. Persist it before attempting reservation. |
| Publication target | Store its revision and the last applied publication sequence and operation ID with the outcome in the same write. Legacy targets start with revision and sequence zero. |

1. Reserve the slot and increment the sequence in one conditional job update. Require an active job, an empty slot and no `cancel_requested_at`. Only the reserved operation may publish.
2. Materialize the reserved payload using conditional writes at its targets. Match the expected revision and require a newer publication sequence. If the operation is already applied, treat replay as successful. A stale revision must never overwrite a newer outcome. Verify target revisions before the first visible write and keep publication of the record's status, evidence and covered IDs in one target update.
3. Clear the slot only after materialization or a confirmed stale no-op, matching the operation ID and sequence. A crash before reservation leaves an inert payload. A crash after reservation leaves replayable work. A crash after a target write leaves an applied marker that recovery uses to avoid writing it again.
4. Commit `cancel_requested_at` on an active job even if the slot is occupied. No new reservation may follow the cutoff. Drain the reserved operation before terminalizing unfinished records and the job. Final completion requires an empty slot and no cancellation timestamp. Keep staged payloads until the job is terminal and the slot is empty so cleanup cannot race with a reservation.

## Subset runs

Persist subset executions separately in `test_subset_runs`, with a unique `run_id` and lookup by `(job_id, run_id)`.

| Field | Stored type and meaning |
| --- | --- |
| `run_id`, `job_id`, `mode` | Public run ID, owning job ID and fixed value `subset`. |
| `record_ids`, `selection` | Distinct record IDs in submitted order. Persist the pinned version and each selected record's path and accepted test hash in the execution selection. |
| `status` | `queued`, `running`, `completed` or `failed`. |
| `results`, `error` | Nullable run-scoped outcomes and execution error. A completed run stores `results.records` in submitted order, each with `record_id`, `test_sha256`, `passed`, `failed`, `errors` and `skipped`. Infrastructure failure that prevents test outcomes sets `failed` and records an error. |
| `created_at`, `updated_at`, `finished_at` | UTC timestamps, with `finished_at` set on a terminal transition. |

Validate the entire selection against the owning job and ready record evidence before inserting the run. Independent submissions use different run IDs and may execute concurrently. A retry or redelivery of the same background run uses its existing run ID and must not overwrite a terminal result. At submission, copy the accepted `evidence.test_sha256` for each record into `selection[].test_sha256` with the accepted artifact reference. At execution, hash the exact artifact bytes that will be mounted and compare them to the persisted selection hash. The current record hash is not an execution-time authority. If an accepted body is unavailable at execution time or the hash is missing or differs from the selection, persist `failed / subset_artifact_unavailable` on the run. Later changes to original records leave terminal run results intact. The original records, coverage snapshot and bundle retain their original evidence.

Allow identical or overlapping selections on distinct runs. Claim execution per `run_id` with a conditional update and a lease token and deadline. A redelivery can reclaim an expired claim. Only the current token can commit a terminal outcome, and each claim uses an isolated workspace.

## Historical compatibility

Read older jobs and records with their saved plans and progress. Legacy integration placeholders have no group identity and stay readable as historical records. They cannot enter subset execution because they have no ready evidence. New jobs create integration records only from planned groups. Older records do not require new fields or a status rewrite.
