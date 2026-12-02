# S5 research — Edge tests

Decisions for the [implementation plan](plan.md), under the [frozen specification](spec.md). The checks below are acceptance obligations for implementation.

## 1. Complete one executable level at a time

Generate unit tests, run them, repair eligible failures and rerun repaired tests. Repeat for edge, then run the combined suite. This gives a failing unit test access to the shared request budget before edge generation starts.

On each worker delivery, read the persisted records. In registry order (unit, edge), select the first requested level with work the worker can perform: pending generation, a generated test awaiting execution, or an eligible repair. Scope every selector to that level. A pending record blocked by the request cap cannot keep the scheduler on that level. Drain runnable work, then finalize. Integration placeholders are outside the registry.

A stored active-level cursor would duplicate record state and could become stale after a crash. Deriving the level handles resumption; atomic claims on individual attempts handle competing workers. Test redelivery after a unit failure, after a repair and after exhaustion. Each must preserve the attempt history and resume the next actionable operation exactly once.

## 2. Account for model calls at job scope

Unit generation, edge generation and repairs share the configured limit (default 30). Cache hits spend zero. In the mixed fixture, 14 unit and 7 edge generations cost 21 calls without cache hits, leaving 9 available for repairs. This is a calculation, not a quota. If unit generation costs 14 and unit repairs cost 12, only 4 of the 7 edge generations can make a new call.

Both generation.py and repair.py must pass a stable attempt_id derived from (record_id, purpose, n) to llm_facade.py. S4 inserts the attempt after the response. S5 first persists a claim using a unique attempt_id index, then completes the same document. After checking the cache, claim the logical attempt and reserve a call immediately before dispatch. Use a conditional MongoDB update on the job with llm_requests below the configured limit and increment it using `$inc`. Tie the reservation to a stable attempt identity in the same atomic operation so duplicate delivery cannot charge it twice. Mirror conditional reservation under a lock in the in-memory repository. A read followed by a write of spent + 1 can lose an increment. An unconditional increment can exceed the limit. If a dispatch is still live, defer to its owner. At its persisted deadline, atomically close an unresolved dispatch as model_unavailable. Do not automatically resend that logical call.

In the reservation update, require the attempt ID to be absent from llm_reservations and append it atomically with the increment. On a conditional miss, reread the job. An ID already present resumes the same attempt without a second charge. An absent ID at the cap sets the exhaustion marker. Handle a missing job separately. A crash around dispatch can consume one unused slot per interrupted reservation. See the recovery states in [data-model.md](data-model.md).

After exhaustion, scan pending records in deterministic order for reusable answers. Skip a miss and continue through later hits in the same pass. Complete the cache scan before selecting another tier or finalizing. Check a miss followed by a hit and verify zero additional calls. The three-pending expectation below assumes no hits.

When a required call cannot be reserved because of the cap, persist `error.code=request_limit_reached`. Preserve it across every later pass, including a repeated generation pass and a finalizer invoked without a new stop reason. Use conditional updates so a stale worker cannot clear it. Spending exactly the last call while completing all work is a separate case.

**Checks.** Race two distinct attempts for the last slot and redeliver the winning attempt. Verify one reservation and at most one dispatch. In the 14 + 12 example verify exactly three edge records remain pending with no execution evidence, accepted results survive, and the terminal job reports completed_with_issues and request_limit_reached. Also set the marker during unit work and verify it survives edge scheduling and finalization.

## 3. Use one body-local eligibility rule

Apply S1 exclusions (including private units) first. Use the same FR-002 predicate to count planned work and create records. Inspect the stored body without executing user code. Any `while` or `match` in the target body qualifies, including a loop with a simple truth-value test. Exclude nested functions, lambdas and classes. A standalone boolean expression such as a and b supplies no qualifying construct by itself. Collect up to 12 qualifying hints in source order. For edge-only requests, record no_edge_conditions in plan.skipped for an ineligible body. A missing, unreadable or truncated body takes precedence with body_truncated. Neither skip creates a test record or contributes to work_items_count. In mixed requests, keep other applicable levels. An edge-only plan with zero records completes before installation or sandbox execution, with coverage unavailable/no_ready_tests.

At T000 verify the S4 close commit is reachable from the intended remote branch. Start a clean implementation branch there and retain exploratory edits separately. Registry wiring must pass the original 438 checks, including the mixed count of 42. Once eligibility lands, update only the approved mixed-count expectations: 14 unit + 7 eligible edge + 14 integration = 35. These checkpoints measure different changes.

## 4. Keep explicit examples narrow

For doctest-derived assertions, accept one direct call with supported literal arguments and a supported literal expected result. Skip compound examples, including an assignment followed by a method call on the same line. Parsing a stateful transcript would require setup and execution semantics outside this validator.

For Student.enroll, derive the capacity test from the documented limit of five distinct courses. Fill five slots and attempt a sixth distinct course so the duplicate check cannot mask the capacity check. The quickstart must reproduce SC-002 and SC-006 with scheduled FakeModel replies, in-memory repositories and a real DockerExecutor. Script model output only; capture coverage and failures from actual runs. On the correct fixture, compare the successful-enrollment baseline and accepted edge evidence on the same version and executor: both refusal lines move from missing to executed and covered branches increase. On the planted greater-than version, retain the failing expectation and report test_failed / suspected_code_bug.

## 5. Preserve edge identity during repair and final runs

Dispatch both generation and repair through the record's strategy. Edge repair rebuilds the edge context with target-body branch hints and failure evidence. Include the level in request identity for both operations, alongside the relevant prompt version and operation. Unit and edge completions for the same source unit must remain distinct.

Exercise an edge record that passes alone and fails with others in the combined run. Persist the fails_with_others cause, let the scheduler select the edge repair, rerun the repaired test in isolation and run the combined suite again before acceptance. Verify the repair request includes the level and hints, the attempt and run IDs reflect the sequence, and only the final accepted artifacts enter the bundle. Collect unit and edge for the same source unit together and check both __unit.py and __edge.py paths.

The validator already accepts a pytest.raises-only test. In repair comparisons preserve raises and warns expectations even when a replacement adds a plain assert. For a missing JUnit type, map pytest's DID NOT RAISE failure to error_type=Failed; an explicit JUnit type takes precedence. Regression cases must distinguish Failed: Timeout (Timeout) from Failed: DID NOT RAISE (Failed) when the JUnit type is absent.

## 6. Finalize mixed jobs from executable outcomes

| Scenario | Terminal status | Observable progress |
|---|---|---|
| 21 accepted executable records and 14 pending integration placeholders | completed | done=21, total=35, pending=14 |
| 20 accepted, one terminal test failure and the same 14 placeholders | completed_with_issues | done=21, total=35, pending=14, test_failed=1 |
| Integration only, with planned units | completed at stage planned | S4 planning counts, done=0, no records created or model requests |

Add a regression for each row. A client stops polling on terminal job status. Waiting for done to equal total in a mixed job would keep it polling after all executable work had finished.
