# Implementation Plan: S5 — Edge Tests for Boundaries, Branches and Exceptions

**Feature**: [Frozen specification](spec.md) | **Date**: 2026-11-27 | **Status**: Approved for implementation (2026-11-27)

## Summary

Extend the existing Python test-generation pipeline with an edge strategy. Complete generation, isolated execution and repair for each requested executable level before advancing to the next. Combine accepted records in the existing final run. The frozen specification controls eligibility, acceptance and observable API results.

## Technical Context

Python and pytest, Django job and record APIs, Celery passes, MongoDB repositories and the existing Docker executor. Use the stored unit body for eligibility and hints. Retain S4 validation, collection, repair guards, evidence, stability checks, coverage snapshots and bundle construction.

## Constitution Check

- T000 is an implementation prerequisite: identify the S4 close commit and verify it is reachable from the intended remote branch. Verified S4 baseline: origin/feature/testing-v3 at d92f4f4d89e1fd313fe77879002c26b84abbd418. Local worktree state alone cannot establish this gate.
- First implementation checkpoint: registry wiring alone, all 438 original S4 checks passing with their original assertions. Update mixed-count assertions only after enabling FR-002. Preserve unit-only behavior.
- Preserve sandbox isolation and the acceptance gate. Use scripted model replies for automated tests. Obtain measured coverage from the actual executor.

## Project Structure

### Documentation (this feature)

Review sequence: spec.md and checklists/requirements.md, then this plan, research.md, data-model.md, contracts/api.md, quickstart.md and tasks.md. Carry the tier scheduling and doctest decisions below into research.md at its review step.

### Source Code (repository root)

Paths below are relative to Ai_project/core_ai/services/test_generation unless noted.

| Area | Planned change |
|---|---|
| strategies/, prompts/edge.py, context.py, languages/python_hints.py | Level dispatch, versioned edge prompt, body-local hints and context |
| planner.py, runner.py, preflight.py | Shared eligibility/count rule, zero-work exit, one environment preflight for executable work |
| repo.py (Mongo and in-memory jobs), records.py (attempt claims), llm_facade.py, generation.py, repair.py, run_stage.py | Explicit active level in selection and phase handover, consistent request accounting |
| validation/validator.py, validation/examples.py, assembler.py | Preserve record level in validation, naming and repaired files; retain limited doctest syntax |
| core_ai/celery_tasks/testgen_tasks.py, serializers, bundle.py | Resume the correct phase, report independent level results, package accepted records |
| core_ai/tests/test_generation/ | Unit-only regression, mixed/edge-only flow, budget, skip, selector and acceptance tests |

### Flow of one job

1. Plan once. S1 filters private units before S5 edge eligibility. Count only applicable work items using the same rule used for record creation. The mixed fixture becomes 14 unit + 7 edge + 14 integration placeholders = 35.
2. An edge-only plan with zero applicable items finishes completed immediately: skip reasons in the plan, zero records, zero model requests, no install or sandbox invocation, coverage unavailable/no_ready_tests. Preserve S4 behavior for integration-only requests.
3. Preflight once when executable work exists. Select the first requested level present in the registry. Integration placeholders stay pending; they neither start nor block a tier.
4. For the active level: generate its pending records, collect and run generated tests, repair eligible failures, and run repaired tests again before advancing. With both levels requested the order is unit generation → unit run/repair → edge generation → edge run/repair → combined final run. Preserve S4 handling of failures discovered in that combined run.
5. Derive the active level afresh on every pass from persisted record states, in registry order. Select the first requested level with actionable pending generation, generated tests awaiting execution, or eligible repairs. Persist no active-level field. Once a budget stop has been recorded, pending work requiring a new request cannot keep selecting the exhausted tier. Drain runnable work and apply S4 repair-exhaustion handling. When no registered level has actionable work, proceed to finalization. Check for remaining runnable or repairable records in that level before handing off. Re-delivery must not reset the budget or recreate records. Final stability, coverage and bundle use accepted records across executable levels.

### Budget and repair priority (FR-006)

Use one configured counter, default 30, for real unit, edge and repair requests. At 14 unit and 7 edge generations without cache reuse, 21 generation requests leave 9 for repair. This is arithmetic, not a reserved quota. For example, if unit generation uses 14 calls and unit repair uses 12, edge generation has 4 calls left. With no cache hits the last 3 edge records remain pending. Drain work that can run without another request, keep accepted evidence and finish completed_with_issues with request_limit_reached when generation is blocked by the cap. Continue to apply the S4 per-record repair limit.

### Eligibility and documented examples

- Apply FR-002 to the target body. Any `while` or `match` in the target body qualifies, including a loop with a simple truth-value test. A lambda counts as a nested function. A standalone Boolean expression such as `a and b` does not qualify by itself. In `if a and b`, the enclosing conditional qualifies. Preserve source order and the 12-hint cap.
- For doctest-derived assertions, retain the supported single direct call with literal inputs and a supported literal expected result. Ignore compound examples such as `s = Student("a"); s.enroll("m")`. The method's prose contract, “at most 5 distinct courses,” supplies the capacity expectation. Check a sixth distinct enrollment returns False on the correct fixture and exposes the planted comparison defect on version two.

### Implementation audit and handoff to tasks

The worktree already contains exploratory S5 edits. At T000 create a clean implementation worktree and branch from the verified remote-reachable S4 commit. Retain the exploratory worktree as a separate reference; bring in reviewed changes only after the registry-only checkpoint. Record the baseline SHA, registry-only SHA and suite result. Current generation iterates registered levels for pending work; that can consume edge requests before unit repairs. The generated and repairable selectors currently take a job ID without an active-tier parameter. Some validation and assembly calls already take the record level. Test each entry point independently before deciding which calls need edits.

The tasks document must include T000, the isolated registry checkpoint, planner/record count agreement, the zero-work early return, pending integration placeholders and a dedicated level-propagation task. That task must cover next_pending, next_generated and next_repairable in both repository implementations, initial and repaired validation, both file paths, the final-run filter, bundle paths and the records API level filter. Add a scheduling test where a unit repair consumes budget before the first edge request.

### Additional task and test requirements

- **Re-delivery**: Re-enter the scheduler after a persisted unit failure, after a successful repair, and after budget exhaustion. Verify level selection from the current records, preservation of attempt history and budget, and termination with blocked records still pending. Derived selection alone does not provide locking; check duplicate delivery at the record-transition boundary.
- **Budget visibility**: In the 14 + 12 example above, verify the terminal job exposes `error.code=request_limit_reached` and `records/?level=edge&status=pending` lists exactly the three ungenerated records by ID. They must have no failed execution or acceptance evidence.
- **Integration compatibility**: An integration-only request with planned units ends `completed / planned`, creates no records, and spends zero model calls. S4 planning progress counts planned placeholders in total and pending, with done=0. In a mixed job, instantiated integration placeholders remain pending. With 21 completed executable records and 14 placeholders the S4 calculation gives done=21, total=35. Test both responses. Polling terminates on the job's terminal status; the worker must not wait for done==total or select placeholders.
- **Naming**: Schedule unit and edge for the same unit. Verify both files (suffixes `__unit.py` and `__edge.py`) and their respective function names are distinct, collected together in the final run, and present under separate paths in the accepted bundle.
- **Exception result (RE-FR-46)**: Preserve explicit JUnit exception types. When the type is absent and pytest reports `Failed: DID NOT RAISE` in the failure message or traceback, report `error_type=Failed`. Test both input locations, precedence of a supplied type, and an unrelated failure message. The expected exception in the message was never raised.
- **Repair guards**: The current checker already counts assertions and calls ending in `.raises`; it omits `pytest.warns`. Treat assert, pytest.raises and pytest.warns as checks. Reject a repair that removes an exception or warning expectation from a retained test even if an ordinary assertion is added in its place. Test removal of each kind and a setup-only repair that retains the expectation.

### Acceptance evidence

Record the ordinary and accepted edge runs on the same version of `demo_versions/s5_cases/registration.py` and executor. Capture run identifiers, both refusal lines moving from missing to executed and the increase in branches covered (SC-002). Record the retained failing assertion and suspected_code_bug on the planted `>` version of that file (SC-006). Review the live Postman response separately after implementation.

## Complexity Tracking

The level registry and tier scheduler reuse the S4 pipeline. Concurrent deliveries also require a bounded per-job reservation list, a unique attempt index and a recoverable pre-dispatch claim shared by generation and repair. Each implementation task must cite its research section, including §2 for accounting and §6 for terminal states. Integration scheduling and a separate repair budget are outside this plan.
