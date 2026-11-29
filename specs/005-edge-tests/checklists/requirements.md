# Specification Quality Checklist: S5 - Edge Tests for Boundaries, Branches and Exceptions

**Purpose**: Review the quality of the frozen specification before planning.
**Created**: 2026-11-27
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] US1-US3 each identify a user outcome, priority, independent test and acceptance scenarios.
- [x] Mandatory requirements, success criteria and assumptions are present.
- [x] Implementation suggestions are identified as non-normative.

## Requirement Completeness

- [x] FR-001/001a cover edge-only and mixed unit/edge requests and preserve S4 integration handling.
- [x] FR-002/002a define eligibility, nested scopes, skip reasons and zero records for an ineligible edge-only unit.
- [x] FR-003/003a and SC-004 specify unit-first registry ordering and a registry-only checkpoint preserving unit behavior.
- [x] FR-004a specifies hint provenance, source order and a maximum of 12 hints.
- [x] FR-006/006a specify the shared request limit, processing order, cache identity and behavior at exhaustion.
- [x] FR-007 through FR-010 cover acceptance evidence, level-specific names, result filters and empty jobs.
- [x] Scope and dependencies identify Python, S4 behavior and integration placeholders through S5.
- [x] The mixed-count decision is **Approve**. SC-004 keeps the original assertions at the registry-only checkpoint. Once FR-002 applies, only affected mixed-level count assertions may change. All unit-only assertions are preserved.

## Feature Readiness

- [x] The registration.py fixture defines Student.enroll for SC-002 and a second version with a capacity defect for SC-006.
- [x] SC-002 defines the same-version baseline, both refusal lines and an increase in covered branches.
- [x] SC-006 identifies the planted defect and the expected retained failure.
- [x] SC-003 and SC-005 distinguish execution evidence from repeatable model-independent checks.

## Notes

The ticks document review of the requirements. Runtime measurements and test results belong to implementation acceptance. Verify the S4 remote prerequisite before implementation.

After approval, verify the registry-only checkpoint (SC-004), implement eligibility and planning, then edge generation and execution. Verify SC-002 and SC-006 on the registration fixtures.
