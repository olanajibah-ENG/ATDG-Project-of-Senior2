# Tasks — S5 edge tests

**Status** — Approved for implementation, 2026-11-27. Check a task only after recording its result.
Use the [specification](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), [API contract](contracts/api.md) and [quickstart](quickstart.md). Section numbers below refer to research.md. Service paths refer to Ai_project/core_ai/services/test_generation. Put regression checks in Ai_project/core_ai/tests/test_generation. Use FakeModel and FakeSandboxExecutor in the automated suite. The controlled acceptance runs use Docker.

## 1. Verify the baseline and isolate the registry

- [x] T000 (§3) Verify the S4 close SHA is reachable from the intended remote branch and includes the package-local required_imports fix and regression. Record the branch and SHA. Create a clean 005-edge-tests implementation branch from that commit; keep exploratory edits in their original worktree.
- [x] T001 (after T000, §1, §3) Wire the level registry to the existing unit strategy. At this commit run all 438 original checks with their original assertions, including the mixed expectation of 42. Record the command, SHA and result before introducing eligibility or edge generation (SC-004).

## 2. Plan edge work (US1)

- [x] T002 (after T001, §3) Implement one stored-body AST rule for FR-002 and hint extraction. Cover every qualifying construct, including simple while and match, nested scope exclusions, bare for/assert/try and standalone Boolean expressions. With at least 13 distinct hints, assert exactly the first 12 survive in source order. Verify one edge item per eligible unit and no execution of source code.
- [x] T003 (after T002, §3, §6) Use the rule in planner.py and record creation after S1 exclusions. Test edge-only and mixed requests, no_edge_conditions for a readable ineligible body and body_truncated taking precedence for missing, unreadable or cut-off bodies. Verify both reasons in plan.skipped and preservation of other applicable levels. Verify 14 unit + 7 edge + 14 integration = 35 created records. Update only affected mixed-count expectations (SC-001).
- [x] T004 (after T003, §3, §6) Short-circuit zero-work edge-only planning. Verify completed, zero records, zero calls, no install or sandbox, and unavailable coverage with no_ready_tests. Separately verify integration-only retains completed/planned, zero records and the S4 planning counters.

## 3. Generate and execute edge tests (US2, US3)

- [x] T005 (after T003, §3–5) Implement EdgeStrategy, branch hints in context, edge-v1 and level-specific request identity. Test direct literal doctest calls and skipped compound examples. Script boundary and explicit-exception tests, including a raises-only test. Verify unit and edge cannot reuse each other's replies.
- [x] T006 (after T005, §1, §5) Pass the record level through validation, assembly, isolated execution, repair context and cache identity, combined final selection, bundle and records API filters. Test initial and repaired paths. Collect both __unit.py and __edge.py for the same unit in one run and check both accepted bundle paths.
- [x] T007 (after T006, §1, §6) In both repositories require an active level in next_pending, next_generated and next_repairable. Derive it on each pass from actionable records in registry order. Test interleaved unit, edge and pending integration records against each selector. Verify a unit repair runs before the first edge generation, and an edge-only job starts directly at edge.
- [x] T008 (after T007, §5) Guard pytest.raises and pytest.warns during repair. Removing either expectation must be rejected even if replaced by a plain assert; a setup-only repair must pass the guard. Test explicit JUnit type precedence and fallback parsing for DID NOT RAISE (Failed), Failed: Timeout (Timeout), and unrelated messages.
- [x] T009 (after T008, §1, §5) Force an edge test to pass alone and fail in the combined run (fails_with_others). Verify selection for edge repair, branch hints and level in the repair request, a new isolated run, and a second combined run before acceptance. Exercise stability, evidence and snapshot paths.

## 4. Bound requests and resume work (US1–US3)

- [x] T010 (after T009, §2, §5) In records.py and llm_facade.py implement stable attempt IDs and the unique index after checking legacy IDs. Generation and repair must claim the same logical attempt on redelivery before reserving or dispatching. Test legacy terminal reads, reuse and idempotent history publication.
- [x] T011 (after T010, §2) Implement conditional reservation in repo.py for Mongo and in-memory jobs. Charge and record the ID together with a guarded $inc and $addToSet or the in-memory lock. Reread after a conditional miss to distinguish prior reservation, cap and missing job. Preserve historical counts. Race two attempts for one slot and duplicate deliveries for one ID. Verify counter, reservation list and provider dispatch count.
- [x] T012 (after T011, §2) Wire both call paths to claim, check reusable results, reserve on a miss, then conditionally enter dispatching before the provider call. Persist the deadline and finish atomically. Test crash before dispatch transition, live dispatch redelivery, expired ambiguous dispatch, and a late reply. Verify at most one charge and dispatch per logical attempt.
- [x] T013 (after T012, §1–2) Preserve request_limit_reached across generation, repair, redelivery and finalization. Scan pending records for cache hits even after an earlier miss; drain runnable work. With 14 unit generations and 12 unit repairs, verify exactly three of seven edge records stay pending when there are no hits. Separately test a later cache hit and exact-budget completion with no blocked request.
- [x] T014 (after T013 and T004, §1, §6) Test terminal status independently of done == total. With 14 pending integration placeholders, verify completed at 21/35 for 21 accepted records and completed_with_issues at 21/35 for one terminal failure. Assert workers stop scheduling and never select placeholders.

## 5. Measure acceptance and close (US2, US3)

- [x] T015 (after T014, §4–5) Prepare both registration.py fixture versions and the controlled acceptance harness. Use scripted FakeModel replies, in-memory stores and a real DockerExecutor. SC-002: run one hand-written successful enrollment and the accepted edge tests on the same correct version. Record both run IDs, both refusal lines moving from missing to executed, and the increase in branches_covered.
- [x] T016 (after T015, §4–5) SC-006: run the same sixth-course expectation on the planted > version. Capture the failing assertion, run, attempt history and explanation. Verify test_failed / suspected_code_bug and absence of acceptance evidence. Also verify fifth enrollment succeeds and a duplicate is refused with spare capacity on the correct version.
- [x] T017 (after T016, §1–6) Run the complete regression suite. Record the final SHA and result beside the registry checkpoint. Confirm automated tests use fakes, unit-only assertions and paths still pass, and the mixed-count changes are limited to the approved expectations.
- [x] T018 (after T017, §2–6) Manual Postman acceptance by the project owner using quickstart.md. Capture project/version, job and record IDs, plan, terminal status, level filters, record evidence, coverage and accepted bundle paths. Record actual outcomes separately from the controlled Docker measurements.
- [x] T019 (after T018, §1–6) Compile the acceptance report against SC-001 through SC-006 with checkpoint SHAs, commands, counts, run evidence, manual observations and outstanding failures. Mark S5 complete when all gates have recorded passing evidence.

## T000 verification — 2026-11-27

- Remote S4 baseline after fetch: origin/feature/testing-v3 at d92f4f4d89e1fd313fe77879002c26b84abbd418 (Initial commit).
- The committed required_imports implementation in Ai_project/core_ai/services/test_generation/preflight.py resolves package-local modules. The committed test_preflight_propagates_missing_import in Ai_project/core_ai/tests/test_generation/test_s4_pipeline.py checks relative import resolution and transitive external dependencies.
- Clean implementation worktree: C:/Users/kamar aldiab/Desktop/Senior-project1ATDG-S5. Branch 005-edge-tests created at the S4 SHA, retained locally. The remote S5 branch was deleted on request.
- Exploratory worktree retained at C:/Users/kamar aldiab/.codex/worktrees/dfbd/Senior-project1ATDG. Registry-only regression run belongs to T001.

## T001 verification — 2026-11-27

Local registry checkpoint: 6f8c646b94fc194d574eff85b1df365fadd92cd1. Only generation.py and strategies/__init__.py changed from T000. The original planner, runner and API mixed-count assertions all expect 42.

Regression command from the mounted Ai_project directory: `python -m pytest -p no:cacheprovider core_ai/tests/test_generation -q`. Ran in the local ai_web image with the S4 sandbox pytest dependencies, networking disabled, and the branch's Ai_project and docs mounted read-only at /app and /docs. Result: 438 passed, 7 dependency deprecation warnings in 15.66 seconds.

## Planning and strategy verification

- T002–T004, local commit bbafb63. Full suite: 462 passed, 7 warnings. Mixed planning produced 35 items (14 unit, 7 edge, 14 integration). Edge-only produced seven records on the fixture; zero-work edge finished at planning with no records or calls. Integration-only retained S4 behavior.
- T005, local commit 29b017c. Full suite: 465 passed, 7 warnings. Checked branch context, prompt naming/version, distinct request hashes, literal versus compound examples and exception-only validation. End-to-end dispatch and repair remain in the following tasks.

## Shared execution verification — 2026-11-28

Local commit 3748600. Full automated suite: 480 passed, 7 warnings in 21.34s. The mixed-level pipeline test recorded unit generation and repair before edge generation and repair. It checked the edge failure in the combined run, isolated rerun, subsequent combined run, evidence and both bundle paths. Selector tests cover in-memory selection and Mongo query filters. The executor and model were scripted. Real Docker acceptance and manual Postman verification are tracked separately in T015–T018.

Final regression in the primary checkout: 520 passed, 7 warnings with TESTGEN_UNIT_PROMPT=unit-v4. The local commit containing this note identifies the verified revision.
