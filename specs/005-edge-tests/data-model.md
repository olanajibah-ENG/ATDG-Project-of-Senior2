# S5 data model — Edge tests

This design follows the [research decisions](research.md) and [implementation plan](plan.md). Field names below describe persistence. Job and record responses continue to use their existing serializers.

## Job and request reservations (§1–2)

| Field | Meaning and compatibility |
|---|---|
| llm_reservations | New internal array of distinct attempt ID strings. Start empty. Maximum length equals the job request limit (default 30). Retain entries through job completion. |
| llm_requests | Existing integer. Counts charged dispatch slots, including a slot whose dispatch outcome became uncertain. Preserve the historical count when an S4 job has no reservation array. |
| error | Existing nullable object, e.g. `{"code":"request_limit_reached","message":"Model request limit reached."}` (illustrative message). Both fields are strings. Once request_limit_reached is recorded, later passes preserve it through finalization. Cache hits and local execution can still advance records. |

Mongo reserves a slot in one job update: match job_id, a counter below the limit (missing means zero), and absence of the attempt ID. Apply $inc to llm_requests and $addToSet to llm_reservations in the same update. The in-memory implementation checks and updates both under one lock. On a miss, reread the job. A listed ID resumes recovery even when the counter is full. An unlisted ID at the limit records exhaustion. Report a missing job separately. New jobs have one list entry per charge; historical charges can make the counter greater than the list length.

## Attempt identity and recovery (§2, §5)

Keep the existing test_attempts collection. For new attempts, derive attempt_id as a_ followed by the full SHA-256 hex digest of the UTF-8 compact JSON array [record_id, purpose, n] (ASCII escaping, no spaces). Use the one-based logical history position for n and reuse it on redelivery. Preserve historical IDs and repair_of links. Keep the request_hash lookup index for reusable completions and add a unique index on attempt_id. Confirm legacy IDs are present and unique before index creation.

| Internal attempt_state (new string) | Writer and recovery rule |
|---|---|
| claimed | Insert or retrieve the unique attempt before calling the provider. A completed cache hit fills the same document with the existing answered/reused result for zero cost. A cache miss requires a job reservation. |
| dispatching | After reservation, one worker wins the conditional transition from claimed. Only that winner can send the request. Other deliveries resume from the stored result or defer while the dispatch is live. |
| finished | The facade updates the existing attempt on reply or provider error. Append record history once per attempt ID. A replay can finish validation and history publication from a stored answer. |

Keep outcome absent or null during claimed and dispatching. Set attempt_state=finished and the terminal provider outcome (answered or model_unavailable) in one update. Treat historical attempts with a terminal outcome and no attempt_state as finished. Set dispatch_deadline_at (UTC timestamp) atomically on entry to dispatching so another worker can identify an expired claim. Sandbox results and repair decisions remain in record attempt history. Only a completed answer with nonempty answer_text is reusable. A claim denied by the cap leaves its record pending and creates no execution evidence. Continue scanning the tier for cache hits after a miss. Recheck the claim state on each transition so a concurrent worker cannot overwrite a completed attempt.

A crash after reservation but before the dispatch transition can resume using the same reservation. A crash after the dispatch transition, including immediately before the send, leaves delivery uncertain. After the worker's dispatch deadline, atomically close a still-unresolved attempt as model_unavailable with an explanatory error. Never resend that logical call blindly. The conservative cost is at most one slot for that interrupted attempt. Late replies cannot overwrite a terminal outcome.

## Plan, records and acceptance (§1, §3–6)

Existing test_records fields used by S5:

| Field | Stored type | Edge example or meaning |
|---|---|---|
| level | string | edge, as selected in the request |
| unit_id | string | registration.py::Student.enroll, the target shared by distinct level records |
| test_path | nullable string | Relative generated path ending in __edge.py under tests/generated/edge/ once assembled |

- Apply S1 selection first. Record no_edge_conditions in plan.skipped when no requested level applies; use body_truncated for an unavailable body. Excluded edge work creates no test record. Derive up to 12 source-ordered hints from the stored body for generation and repair.
- Each executable record carries its own level, unit_id and test_path. Scope completion identity to level, operation and prompt version. Use record status and remaining repair eligibility to derive the active level on delivery.
- In mixed jobs integration placeholders remain pending. For 21 terminal executable records plus 14 placeholders, progress is 21/35. All accepted gives completed; one terminal failure gives completed_with_issues.
- Reuse existing run, evidence, snapshot and bundle structures. Link accepted edge evidence to its actual run and test hash. A final-run failure returns an eligible edge record to repair with its original level and hints.

- On suspected_code_bug, keep the original failing test and run, preserve changed_assertions in attempt history and explanation on the record. Status remains test_failed and acceptance evidence stays empty. SC-002 and SC-006 refer to the existing runs and records without creating duplicate measurements.
