# S6 Tasks — Integration Tests

**Status**: Approved for implementation

Follow the [approved plan](plan.md), [specification](spec.md), [data model](data-model.md) and [API contract](contracts/api.md). Run each checkpoint before moving to the next phase. Record the revision, command, test count, fixture counts and any failures in the acceptance evidence.

## Baseline and placeholder removal

- [x] T000 — Record the starting revision and working-tree state. Run the S4/S5 generation suite and record the actual counts. Capture the mixed fixture's unit, edge and integration placeholder counts.
- [x] T001 (after T000) — Remove integration placeholders from planning and record creation for new jobs. Verify previously stored plans, progress and records remain readable.
- [x] T002 (after T001) — Verify unit, edge, mixed and integration-only accounting without placeholders. Confirm that work items and progress agree.
- [x] T003 (after T002) — Record CP0. Run the S4/S5 regression suite before enabling groups and document any expectation changes caused by removing placeholders.

## Group discovery and planning

- [x] T004 (after T003) — Implement eligible entry selection and deterministic breadth-first traversal. Test cycles, depth two, maximum four members, typed cross-file edges and same-class rejection.
- [x] T005 (after T004) — Implement ordered skip evaluation and deterministic group deduplication. Test overlapping reasons, duplicates, strict subsets and edges beyond the traversal caps.
- [x] T006 (after T005) — Persist planned groups and work items with stable group IDs. Verify repeated delivery produces a single record per job and group.
- [x] T007 (after T006) — Complete empty plans at `planned` without creating records or invoking preflight, the model or the sandbox. Verify mixed jobs with other work still proceed.
- [x] T008 (after T007) — Record CP1 with grouping enabled and integration generation disabled. Verify SC-001 planning cases and SC-005 mixed counts.

## Strategy and sandbox evidence

- [x] T009 (after T008) — Add `IntegrationStrategy` to the existing registry. Verify level routing, prompt version and integration work-item identity.
- [x] T010 (after T009) — Build group context with complete bodies, edges and external patch targets. Verify the 120-line and 24 KiB caps before model dispatch.
- [ ] T011 (after T010) — Add prompt rules and validation for observable interactions. Verify local group members cannot be mocked and external I/O boundaries can be patched.
- [x] T012 (after T009) — Apply the approved digest and naming conventions. Verify stable names across runs and distinct paths for different groups.
- [ ] T013 (after T008) — Package the sandbox-owned pytest plugin and load it for isolated full integration record runs. Smoke-test call-phase separation on the pinned image.
- [ ] T014 (after T013) — Emit and read `/out/integration-call-lines.json` with run ID, source version, test SHA-256 and executed lines. Verify collection, setup and teardown are excluded.
- [ ] T015 (after T014) — Map verified lines to members' own executable lines. Test incorrect version, body hash or run identity, nested definitions and unrelated record evidence.
- [ ] T016 (after T015) — Publish sorted `covered_unit_ids` with ready evidence. Verify entry-only execution cannot be ready and exhausted repair ends with `integration_coverage_missing`.

## Integration generation and acceptance

- [ ] T017 (after T010–T012 and T016) — Enable integration generation and repair through the shared pipeline. Verify level ordering, two repairs after generation at most, and shared budget exhaustion (SC-006).
- [ ] T018 (after T017) — Run the enrollment sandbox fixture. Verify both observable effects, both covered IDs, record filtering and integration bundle naming (SC-002).
- [ ] T019 (after T017) — Verify a mockable external dependency with networking disabled and an unmockable group skipped before generation (SC-003).
- [ ] T020 (after T018–T019) — Check the mixed final run and bundle. Exercise repaired and entry-only integration evidence through the normal acceptance path (SC-008).

## Subset API

- [x] T021 (after T016) — Add subset persistence, selection validation and authenticated submission. Check both eligible job statuses, invalid selections, and 409 precedence over invalid selections on ineligible jobs.
- [ ] T022 (after T021) — Add execution and detail lookup. Check identical concurrent selections with distinct run IDs, same-run lease token and deadline recovery and stale-worker fencing. Verify failed and skipped test counts within completed results and missing artifacts, missing pinned hashes and hash mismatches producing `failed / subset_artifact_unavailable`.
- [ ] T023 (after T020 and T022) — Verify selected records only, isolated outputs and preservation of original records, coverage and bundle (SC-004).

## Idempotency and cancellation

- [x] T024 (after T003) — Add the keyed-job partial unique index and normalized replay. Check concurrent replay, conflicting payloads and key release when the stored job is deleted or expires.
- [ ] T025 (after T020) — Implement the Mongo publication guard and recovery. Verify replay at all publication checkpoints, stale revision protection and preservation of reserved outcomes.
- [ ] T026 (after T025) — Add cancellation cutoff, guarded dispatch and record finalization. Verify stage retention, progress counts including zero `by_status.cancelled`, cancelled filtering, repeated cancellation with the original timestamp and other terminal state conflicts.
- [ ] T027 (after T024 and T026) — Verify SC-007 on supported Mongo. Exercise cancellation before reservation, with an occupied slot and against completion. Confirm late outcomes cannot publish.

## Final acceptance

- [x] T028 (after T023 and T027) — Run the complete S4/S5 regression suite and S6 checks. Record final counts and reconcile SC-005 with CP0 and CP1.
- [x] T029 (after T028) — Record Postman acceptance for integration-only enrollment ready, zero-work, subset, idempotent POST and cancellation. Include `GET plan/` and `GET records/?level=integration&status=ready`. Capture request and response evidence plus applicable job, record and run IDs.
- [x] T030 (after T029) — Reconcile SC-001 through SC-008 with regression, controlled sandbox, Mongo race and Postman evidence. Record outstanding limitations before declaring S6 complete.

## T000 baseline evidence — 2026-12-02

- Revision `4b0f18a`, with local changes already present in backend settings and three generation test files, plus frontend and documentation work. The baseline uses the working tree at this revision.
- Command from the mounted AI project: `python -m pytest -p no:cacheprovider core_ai/tests/test_generation -q`. Ran in the local AI Docker image with pytest dependencies from the S4 sandbox image, network disabled and source and docs mounted read-only. Result: **520 passed**, 7 deprecation warnings, 13.79 seconds.
- The `game.py` planner fixture passed with 14 unit-only items, 21 unit-and-edge items and 35 mixed items. The mixed baseline therefore contains **14 unit, 7 edge and 14 integration placeholders**. CP0 will measure the plan after removing those placeholders.

## CP0 evidence — 2026-12-02

- Working tree based on `4b0f18a` with T001–T002 applied. Same Docker command and read-only mounts as T000. Result: **521 passed**, 7 deprecation warnings, 16.53 seconds.
- The mixed `game.py` fixture now plans and creates **21 work items**: 14 unit and 7 edge. Integration-only planning has zero work items and creates zero records at this checkpoint.
- A regression test verifies a saved legacy plan, progress and integration placeholder remain readable through the API. CP1 will add actual integration groups.

## Integration planning progress — 2026-12-02

- The mixed `game.py` fixture now plans and persists 24 work items: 14 unit, 7 edge and 3 integration groups. Integration-only planning creates three group records on that fixture. A separate no-group fixture finishes at planning.
- The Docker regression command from T000 passed **526 tests**, with 7 warnings. This records the partial planning result. CP1 remains open pending external mock-target checks, the complete context-size gate and the remaining planning acceptance cases.
- Follow-up Docker regression: **528 passed**, 7 warnings, 12.38 seconds. Planning validates known external I/O patch targets and checks 120 lines per member and 24 KiB of compact UTF-8 context JSON. Added regressions for import aliases, skip precedence and multibyte context size. Integration generation is still disabled.

## CP1 evidence — 2026-12-02

- Working tree based on `4b0f18a` with T004–T007 applied. The T000 Docker command passed **530 tests**, with 7 warnings in 13.15 seconds.
- The mixed fixture still yields 14 unit records, 7 edge records and 3 integration group records. Integration generation was disabled at this checkpoint.
- Verified duplicate elimination before strict-subset removal and stable group record identity on redelivery. The redelivery regression uses the in-memory repository. The Mongo path uses an upsert on the deterministic record ID as the Mongo document ID.

## Integration strategy progress — 2026-12-02

- T009, T010 and T012: registered the strategy, rebuilt the bounded group context from planned metadata and scoped analyses, and verified the stable group-specific function and file names. Integration dispatch remains disabled pending the call-phase evidence gate. T011 still needs enforcement for mocks of local members.
- The T000 Docker command passed **531 tests**, with 7 warnings in 15.24 seconds.

## Sandbox evidence progress — 2026-12-02

- The repository-owned pytest plugin exports call-phase line evidence using pytest-cov test contexts. A smoke run on the pinned S4 sandbox image loaded the plugin read-only, with networking disabled. One test passed. The report contained the call line only, excluded fixture setup and teardown lines, and matched the generated file hash.
- The worker retrieves the report for isolated integration runs, verifies its run ID, source version and test hash, and maps executed lines to member bodies. The acceptance gate checks for the entry and another member and writes covered IDs together with ready evidence.
- The T000 Docker command passed **533 tests**, with 7 warnings in 17.20 seconds. The acceptance gate was tested directly. Live integration generation remains disabled. The updated image still needs a build and an end-to-end enrollment run through the worker before handoff.

## Integration dispatch and replay progress — 2026-12-02

- Enabled dispatch for planned integration groups and kept legacy placeholder-only plans outside integration dispatch. Explicit patch calls must match planned external targets. A regression covers a permitted external patch and a rejected local member patch.
- The controlled pipeline test reached ready with both enrollment member IDs using a scripted model and sandbox. Separately, a real Docker sandbox check passed both enrollment assertions and reported lines 3, 6 and 7 with the matching test hash. The local check image was built by adding the plugin to the pinned S4 image after the offline base rebuild could not download dependencies.
- Implemented keyed creation with a partial unique Mongo index and tested normalized replay, conflicts, key reuse after deletion and concurrent requests using the in-memory API test repository.
- The full T000 Docker regression command passed **537 tests**, with 7 warnings in 35.93 seconds. Live Mongo race acceptance and the worker-level enrollment and bundle acceptance are still pending.

## Subset execution progress — 2026-12-02

- Implemented authenticated subset submission, run ID lookup and sandbox worker dispatch. Ineligible job status is checked before selection validation. Acceptance hashes are pinned at submission and checked against the exact test content before execution.
- Automated API and worker tests verified selected paths only, separate results for identical submissions, passed/failed/skipped counts and hash mismatch reporting. The job document and original records were unchanged. Live sandbox-worker and bundle acceptance remain open.
- An isolated temporary Mongo container verified concurrent keyed creation, reuse after deletion, independent run claims, recovery after lease expiry and rejection of late writes from an old claim. No project data was mounted for the Mongo check.
- The full T000 Docker regression command passed **546 tests**, with 8 warnings in 31.45 seconds.

## Cancellation and Postman handoff — 2026-12-02

- Added the authenticated cancellation route, cutoff-aware worker dispatch and a staged outcome guard for standalone Mongo. The isolated Mongo check verified cutoff before reservation, replay after slot reservation, replay after target application and monotonic publication sequencing. The API regression verified stage retention, record filtering, progress including zero cancelled records, repeated cancellation with the original timestamp, and terminal conflict.
- A controlled enrollment job used real Mongo and DockerSandboxExecutor with a scripted model. It reached `completed`, produced a ready integration record with both covered members, and exported its test file in the ZIP. The temporary job was `job_7d1053f760d2`, and the final execution was `sbx_job_7d1053f760d2_final_1`.
- The T000 Docker regression command passed **548 tests**, with 8 warnings in 38.49 seconds.
- The [Postman quickstart](quickstart.md) links the fixtures and collection. Manual acceptance remains with the project owner. Leave T029 and T030 open until its results are recorded.
- Local handoff: reloaded the AI API and both Celery workers after confirming zero active, reserved and scheduled tasks. The local sandbox tag now contains the coverage plugin. Reloaded nginx after it retained the old upstream address. Both S6 POST routes returned the expected 401 without a token via `http://localhost`, and Celery reported both new task names registered. Authenticated Postman acceptance is still pending.
## Manual Postman acceptance

| Scenario | Observed evidence |
| --- | --- |
| Enrollment | Job `job_b826107c8c40`, version 1, completed with one ready record. Plan grouped `Student.enroll` with `Course.add_student`. Record `t_b4c2e557ba8bc923aa2929f5f3a73fa185d58ea65a4f01e10fed4a16e974f0c8` covered both members and passed two tests for mutual enrollment and duplicate rejection. The downloaded ZIP included the integration file, JUnit and coverage. |
| Subset | `sub_d4a392d48bf44a539c11c42ab944de89` and `sub_a92e99c3e9d0402797ee6538a0f8e554` each passed both tests with the original accepted hash. Coverage stayed at 100% for lines and branches and referenced `sbx_job_b826107c8c40_final_1`. |
| Idempotency | Replay returned HTTP 200 for `job_1a4f4371c7ae`. Changing levels with the same key returned HTTP 409 and `idempotency_key_conflict`. |
| Cancellation | Cancellation returned HTTP 202 for `job_cf6b355c75bd`. The terminal job retained stage `sandbox_run`. The repeat returned the same cutoff timestamp, and the cancelled record filter returned one record with `job_cancelled`. Cancelling already completed job `job_f74d560596f0` returned HTTP 409. |
| Zero work | Job `job_aa4257c185b0` completed at `planned` with zero work items, zero model requests and no preflight. Coverage returned `available: false / no_ready_tests`. |

## SC-001–SC-008 evidence reconciliation

Manual request numbers refer to the [full Postman transcript](../../docs/postman/S6_Postman_Requests_and_Responses_AR.md). Automated identifiers below are pytest node IDs relative to `Ai_project/core_ai/tests/test_generation/`.

| Criterion | Manual evidence | Automated and controlled evidence | Status |
| --- | --- | --- | --- |
| SC-001 | Requests 03 and 21–23 verify enrollment grouping and zero work. | `test_graphify_resolver.py::test_integration_candidates_respect_scope_confidence_and_breadth_first_caps`, `test_planner.py::test_integration_planning_rejects_same_owner_two_hop_chain`, `test_planner.py::test_integration_planning_deduplicates_before_removing_strict_subsets`, `test_generation.py::test_integration_only_job_with_no_groups_finishes_at_planning`. | Covered. |
| SC-002 | Requests 02–06 verify both enrollment assertions, covered member IDs, the ready filter and exact integration path in the ZIP. | `test_integration_strategy.py::test_enrollment_group_reaches_ready_with_bound_call_evidence`, `test_integration_evidence.py::test_acceptance_gate_requires_entry_and_another_member_and_publishes_sorted_evidence`. Real sandbox evidence is recorded above. | Covered. |
| SC-003 | Controlled sandbox check SC003-REQ-01 below. | `test_planner.py::test_integration_context_maps_import_alias_and_rejects_unbound_io` checks the Requests alias and `external_unmockable`. `test_integration_strategy.py::test_integration_patches_a_planned_external_but_cannot_replace_a_local_member` checks patch policy. | Covered. |
| SC-004 | Requests 07–11 show two independent subset runs and the original final coverage run. | `test_subset_runs.py::test_identical_selections_have_independent_results` compares the original snapshot and ZIP manifest before and after the runs. `test_subset_runs.py::test_ineligible_job_takes_precedence_over_invalid_selection`, `test_subset_runs.py::test_invalid_selection_is_atomic`, `test_subset_runs.py::test_changed_accepted_test_is_a_run_failure`. | Covered. The ZIP comparison is automated. |
| SC-005 | Requests 02–04 verify the integration-only path. | `test_api.py::test_plan_shape`, `test_api.py::test_status_after_planning`, `test_generation.py::test_planning_hands_over_to_generation`, `test_request_reservations.py::test_mixed_terminal_counts`, `test_api_records.py::test_legacy_integration_placeholder_remains_readable`. Mixed count: T000 had 14 unit + 7 edge + 14 placeholders = 35, CP0 had 14 + 7 = 21, and CP1 has 14 + 7 + 3 real groups = 24. | Mixed accounting covered. See the final regression result below. |
| SC-006 | Automated evidence applies to the budget and oversize cases. | `test_planner.py::test_integration_context_measures_utf8_bytes_and_preserves_skip_precedence`, `test_request_reservations.py::test_mixed_job_at_request_limit_dispatches_neither_generation_nor_repair`, `test_request_reservations.py::test_resume_after_reservation_and_exact_budget`. The mixed test confirms no provider calls, the original charged count, and `request_limit_reached`. | Covered. |
| SC-007 | Requests 12–18 and 19 verify replay, conflicts, cutoff, stage retention, replay of cancellation and the cancelled record filter. | `test_api.py::test_concurrent_idempotency_replay_enqueues_once`, `test_api.py::test_idempotency_replays_normalized_requests_and_releases_deleted_jobs`, `test_cancellation.py::test_cancel_preserves_ready_record_stage_and_original_timestamp`, `test_cancellation.py::test_cancel_zero_records_and_terminal_conflict`. Isolated Mongo cutoff and replay evidence is recorded above. | Covered. |
| SC-008 | Pinned Docker smoke report above excludes setup and teardown. | `test_integration_evidence.py::test_call_report_is_bound_to_attempt_and_ignores_nested_bodies`, `test_integration_strategy.py::test_enrollment_group_reaches_ready_with_bound_call_evidence[entry-only]`. The latter runs through the generation, sandbox and repair stages and verifies two repairs, terminal `test_failed / integration_coverage_missing` and empty acceptance evidence. | Covered. |

### SC003-REQ-01 — Requests in a network-disabled sandbox

Ran [s6_requests_acceptance.py](../../docs/sandbox_check/s6_requests_acceptance.py) in the local `autotest-sandbox:py3.10-s4` image with Docker `--network none` and pytest `--disable-socket`. Requests and its dependencies were copied from the local AI image into the disposable container. The test patched `registry.requests.get`, called the real enrollment entry and directory member, and checked the response and mock arguments. **1 passed**. Run `sc003-requests` reported `registry.py` call lines `[5, 6, 10]` with test SHA-256 `143aa72e1ff92bf5fe3111bdf7a0f30dbaccc94ec70cbe3cb1e48e273a38b6ff`.

### Final Docker regression — 2026-12-03

- Working tree based on `4b0f18a`. Ran `python -m pytest -p no:cacheprovider core_ai/tests/test_generation -q` in the local AI image with the sandbox pytest dependencies, network disabled and source and docs mounted read-only. **550 passed, 0 failed, 8 warnings in 32.11 seconds**. The Requests sandbox check is separate from the 550-test count.
- SC-005 mixed count is **24 work items = 14 unit + 7 edge + 3 real integration groups**. The automated test confirms progress totals and pending group counts, and the historical-read test confirms saved placeholder records remain readable.
- Manual Postman acceptance was integration-only. The mixed count and subset ZIP comparison are automated. The record-detail view still displays the original `NOT RUN YET` comment in the generated source even for a ready record. Structured run evidence reports the accepted status, and the bundle renders the accepted header.

