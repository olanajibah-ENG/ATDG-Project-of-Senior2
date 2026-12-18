# Feature Specification: S5 — Edge Tests for Boundaries, Branches and Exceptions

**Feature Branch**: `005-edge-tests`

**Created**: 2026-11-27

**Status**: Frozen after user review (2026-11-27)

**Input**: Feature 1, slice S5 in features_and_slices_spec2.pdf. Generate Python edge tests for eligible units and verify their contribution to branch coverage. The project acceptance example is `Student.enroll` from `demo_versions/s5_cases/registration.py`.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Plan an edge-only or mixed job (Priority: P1)

A developer requests edge tests for selected Python files. The plan identifies work for functions and methods whose own bodies contain a branch, a comparison, a boundary operation such as min/max, or an explicit raise.

**Why this priority**: Planning determines which records consume the model-request budget.

**Independent Test**: Plan a file containing a straight-line constructor, a comparison and a method that raises. Inspect the plan and record list before generation.

**Acceptance Scenarios**:

1. **Given** an edge-only request, **When** planning finishes, **Then** each eligible unit has one edge work item and the straight-line constructor has none.
2. **Given** a request for unit and edge, **When** the user inspects the plan, **Then** its count equals the requested unit records plus the eligible edge records.
3. **Given** a file with zero eligible units, **When** an edge-only job finishes planning, **Then** it ends `completed` with zero work items and zero model requests. It skips preflight installation and sandbox execution. Coverage reports `unavailable / no_ready_tests`.

### User Story 2 - Exercise meaningful boundaries (Priority: P1)

A developer wants evidence that enrollment behaves correctly at capacity and when the same course is submitted twice.

**Why this priority**: A successful ordinary enrollment can leave both rejection paths untested.

**Independent Test**: Run the ordinary enrollment case on the registration fixture, then run accepted edge tests against the same source version. Compare the executed branches inside Student.enroll.

**Acceptance Scenarios**:

1. **Given** four distinct enrolled courses, **When** a fifth distinct course is submitted, **Then** the test expects successful enrollment.
2. **Given** five enrolled courses, **When** a sixth distinct course is submitted, **Then** the test expects refusal and the enrollment count stays at five.
3. **Given** spare capacity, **When** an already enrolled course is submitted, **Then** the test expects refusal and the course list keeps its original length.
4. **Given** a unit with an explicit exception and a documented triggering input, **When** its edge test runs, **Then** the test checks the expected exception type for that input.

### User Story 3 - Review trusted edge results (Priority: P2)

The developer can inspect an edge record, its attempts, the executed tests and its coverage, and download the accepted tests with the existing bundle.

**Why this priority**: A generated boundary assertion only becomes usable as run evidence after validation and isolated execution.

**Independent Test**: Run a mixed job with an accepted unit record and a failing edge record. Inspect the level filter, repair history, final coverage and bundle.

**Acceptance Scenarios**:

1. **Given** an edge test that passes the S4 gates, **When** the user opens its record, **Then** it is ready with evidence tied to the tested version.
2. **Given** a repairable edge test, **When** repair succeeds, **Then** its level and test path are preserved and its evidence identifies the successful attempt.
3. **Given** a confirmed run failure or an unstable result, **When** the job finishes, **Then** the record retains the applicable S4 failure reason and only accepted tests contribute to the final bundle.

### Edge Cases

- Multiple qualifying expressions within one unit produce one edge record with relevant hints.
- A condition inside a nested function belongs to that nested scope.
- A missing or unreadable stored body must not produce invented branch hints or interrupt planning for other units.
- An ordinary suite may already cover a boundary. Report the measured overlap and use the controlled ordinary-case baseline for the acceptance comparison.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The existing job API MUST accept edge alone and in combination with unit.
- **FR-001a**: The API retains S4 handling of `integration`, including existing planning placeholders. S5 generates tests for the supported levels `unit` and `edge`; integration generation belongs to S6.
- **FR-002**: Planning and record creation MUST apply one rule in the same deterministic order. Inspect only the target unit's own body, excluding callees and nested functions and classes. A qualifying construct is an `if`/`elif`, a conditional expression, a `while`, a `match`, a comparison (`<`, `<=`, `>`, `>=`, `==`, `!=`, `in`, `not in`, `is`), an explicit `raise`, or a call to `min` or `max`. A comparison may qualify outside a branch. A bare `for`, `assert`, `try/except` or assignment alone does not qualify. Any `while` or `match` in the target body qualifies, including a loop with a simple truth-value test. Multiple qualifying expressions produce one edge record.
- **FR-002a**: When no requested level applies, list the unit as skipped with reason `no_edge_conditions`. For a missing, unreadable or truncated stored body, omit its edge record and use `body_truncated` in precedence to `no_edge_conditions`. In an edge-only request, report these units in `plan.skipped` and create zero test records for them. Skip entries do not contribute to `work_items_count`. In a mixed request, preserve work for every other applicable level. When a unit still has planned work, store its edge exclusion in the internal plan's level diagnostics. The public plan adds no new fields, and the exclusion does not count as a skipped unit. Continue planning other units.
- **FR-003**: Strategy selection MUST support unit and edge through the level registry, with unit processed first when both are requested.
- **FR-003a**: The registry-only change MUST preserve unit generation, naming, validation and acceptance. Record selection, path building, validation, execution, repair, final-run filtering, bundling and API level filters MUST use the record level and its strategy.
- **FR-004**: Edge context MUST include the existing unit context and branch predicates, comparisons, membership conditions, boundary expressions and explicit raises found in the target body, as applicable.
- **FR-004a**: Derive hints only from the stored target body. Include predicate text or a short normalized comparison, membership test, boundary expression or raise target. Keep up to the first 12 relevant hints in source order. A missing body contributes zero hints.
- **FR-005**: The edge prompt MUST ask for applicable empty, None, zero and negative inputs, threshold neighbors, alternative branch outcomes and documented exceptions. Expected results must respect the available contract.
- **FR-006**: Unit generation precedes edge generation. Unit, edge and repair share the configured per-job model-request limit (default 30). When the limit prevents another request, ungenerated records stay `pending`. Preserve accepted records and finish with `completed_with_issues / request_limit_reached`.
- **FR-006a**: Include level and prompt version in request identity. For the same source unit, edge uses `edge-v3` and a request key distinct from unit, including on cache lookup.
- **FR-007**: Edge records MUST use the S4 validation, collection, sandbox run, repair, stability and acceptance rules. Accepted edge files use tests/generated/edge/test_*__edge.py.
- **FR-008**: Job status, record filters, per-record evidence, final coverage and the bundle MUST represent the requested levels consistently.
- **FR-009**: A zero-work job MUST finish as specified in US1 scenario 3.
- **FR-010**: Edge files use `tests/generated/edge/test_<unit>__edge.py` and functions use `test_<unit>__edge_<n>`.

### Key Entities

- **Planned unit**: Source path, unit identity and the expressions that qualify it for edge testing.
- **Edge record**: One unit at the edge level on the requested project version, with its test path, attempts, reason and execution evidence.
- **Coverage result**: Executed branches attributable to a run, compared on the same source version.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For the mixed planning fixture, planned count equals created records and no ineligible unit receives an edge record.
- **SC-002**: On the same version of registration.py, run one hand-written ordinary successful enrollment through the same executor as the accepted edge tests. Both rejection lines in `Student.enroll` MUST appear in the baseline's `missing_lines`, then in the edge run's `executed_lines`. The file's `branches_covered` MUST increase. Record both run identifiers, source version, lines and before/after branch counts in the acceptance note. Use existing coverage reduction.
- **SC-003**: An edge-only job completes through the normal API and an accepted record can be traced from the job to its run evidence and bundled test.
- **SC-004**: Run the whole S4 suite (438 passed at S4 close) with its original assertions at the registry-only checkpoint. Record the result; unit-only naming, validation and acceptance MUST remain stable throughout S5. After edge eligibility is enabled, only mixed-level count assertions affected by FR-002 may change.
- **SC-005**: Automated tests MUST make zero real model calls. Test edge generation with `FakeModel` and exercise job transitions with `FakeSandboxExecutor`. Collect SC-002 execution evidence separately using the actual executor.
- **SC-006**: The planted capacity bug is an S5 acceptance gate. Run the sixth-enrollment edge assertion against fixture version two with controlled model responses and record the observed failure, the retained assertion and the final reason `suspected_code_bug`. A live-model demonstration is optional.

## Assumptions

- S1–S4 supply stored Python analysis, job APIs, isolated execution and coverage.
- S5 covers the edge level. Integration groups, subset runs and related S6 deliverables are deferred.
- The live Postman acceptance run follows implementation.

- S4 must be committed and pushed before starting approved S5 implementation. Verify this prerequisite against the remote at implementation time.
- The first S5 commit introduces the unit registry alone. Edge behavior follows after the registry regression check.

## Scope Boundaries

**In scope (S5)**: Python edge alone or with unit, a shared strategy registry, deterministic eligibility and hints, separate generation identity, the S4 run and repair lifecycle, accepted edge files, and branch evidence for Student.enroll.

**Deferred**: Integration groups, subset runs, covered_unit_ids and integration depth/size policy (S6), other languages and new public UI.

## Acceptance fixture

Proposed reference source for `demo_versions/s5_cases/registration.py`:

```python
class Student:
    MAX_COURSES = 5

    def __init__(self, name):
        self.name = name
        self.courses = []

    def enroll(self, course):
        """Enroll in at most five distinct courses.

        Return True on enrollment and False for a duplicate or full schedule.

        >>> s = Student("a"); s.enroll("m")
        True
        """
        if course in self.courses:
            return False
        if len(self.courses) >= self.MAX_COURSES:
            return False
        self.courses.append(course)
        return True
```

For the second version change only the capacity comparison to `>`. Keep the expected sixth enrollment result `False`. Acceptance requires `test_failed / suspected_code_bug` with the failing assertion retained.

## Implementation Notes (non-normative)

- Map levels to strategies and select pending records in unit-then-edge order.
- Suggested touch points are strategies/edge.py, prompts/edge.py and context.build_edge_context (unit context plus hints).
- Share eligibility between planning and record creation. Route edge through the existing S4 validator, sandbox and repair pipeline.

Verify the registry-only checkpoint first, introduce eligibility and planning counts, then add edge context, prompt and generation. Run SC-002 and SC-006 on the registration fixtures and verify the final suite against the approved count expectations.

## Accepted review decision

**Mixed-count decision: Approve**

On 2026-11-27 the user agreed to proceed with the two checkpoints. First, the registry-only change must pass all 438 original S4 tests. The mixed fixture still expects 42 at that checkpoint. Once FR-002 is enabled, its expected count becomes 35 (14 unit, seven edge, 14 integration placeholders). Only directly affected mixed-level count assertions may change. All unit-only assertions remain unchanged.
