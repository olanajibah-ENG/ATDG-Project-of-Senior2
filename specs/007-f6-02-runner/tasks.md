# Tasks — F6 Spec 02 Runner Image and Playwright CLI

**Status** — Gate C verified, 2026-12-04. All Phase 1–8 tasks completed and verified with real Docker CLI evidence.

Use [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/runner-contract.md](contracts/runner-contract.md), and [quickstart.md](quickstart.md).

## Phase 1: Runner Package Setup

**Purpose**: Establish the standalone runner image and test layout without touching Django, Celery, API, Mongo, Redis, or Docker orchestration code.

- [x] T001 Create `frontend_runner/` package structure with `Dockerfile`, `runner.py`, `guard.py`, and `frontend_runner/modes/smoke.py` per plan.md.
- [x] T002 [P] Pin Python 3.11, `playwright==1.55.0`, and exact base `mcr.microsoft.com/playwright/python:v1.55.0-noble` in `frontend_runner/Dockerfile`.
- [x] T003 [P] Configure runner container user `pwuser`, read-only root, `tmpfs /tmp`, named-volume `/out`, `cap_drop ALL`, `no-new-privileges`, PIDs 256, memory 1g, CPU 1, and `/dev/shm` 512m in the runner acceptance setup.
- [x] T004 [P] Add runner contract unit-test files under `Ai_project/core_ai/tests/frontend_testing/` for input, output, guard, smoke, and exit-code behavior.

## Phase 2: Foundational Run Spec and Output Contracts

**Purpose**: Block all stories until strict input and output formats are implemented.

- [x] T005 Implement strict base64/UTF-8/JSON decoding for `F6_RUN_SPEC_B64` in `frontend_runner/runner.py`; reject missing or malformed values with exit `2`.
- [x] T006 Implement unknown-field rejection and schema validation for `schema=1`, `mode=smoke`, `run_id`, `target_url`, `crawl_depth=0|1`, `max_pages=1..10`, fixed viewports, timeout clamps, and user agent in `frontend_runner/runner.py`.
- [x] T007 Implement result writing for `schema=1`, `mode`, `blocked`, `error`, ISO-8601 UTC timestamps, `pages`, `steps=[]`, and `traces` in `frontend_runner/runner.py`.
- [x] T008 Implement runner error serialization for `invalid_run_spec`, `blocked_by_guard`, `root_unreachable`, `non_html_root`, `runner_timeout`, and `runner_internal_error` in `frontend_runner/runner.py`.
- [x] T009 Implement deterministic relative screenshot and trace paths in `frontend_runner/runner.py`, including `trace-desktop.zip`, `trace-mobile.zip`, and `screenshots/<slug>_<viewport>.png`.
- [x] T010 [P] Add contract tests in `Ai_project/core_ai/tests/frontend_testing/test_runner_contract.py` for input unknown fields, URL limits, viewport values, output shape, and trace/screenshot names.

**Checkpoint**: Strict input/output foundation is ready and independently testable. ✅

## Phase 3: User Story 1 — Valid Smoke Run (Priority: P1) 🎯 MVP

**Goal**: Execute a real smoke run and write desktop/mobile evidence for a public fixture.

**Independent Test**: Run a valid smoke spec against a real public fixture and verify exit `0`, `result.json`, exactly eight check names per visited page/viewport pair, and desktop/mobile artifacts.

- [x] T011 [P] [US1] Implement desktop `1280x800` and mobile `375x667` Playwright context setup in `frontend_runner/runner.py`.
- [x] T012 [P] [US1] Implement the smoke-mode registry entry and pipeline in `frontend_runner/modes/smoke.py`.
- [x] T013 [US1] Implement root navigation, HTML load detection, navigation timeout, and load-time measurement in `frontend_runner/modes/smoke.py`.
- [x] T014 [US1] Implement smoke page screenshots and desktop/mobile trace capture in `frontend_runner/modes/smoke.py`.
- [x] T015 [US1] Implement deterministic first-seen same-origin crawl for depth `0/1`, normalization, duplicate removal, breadth-first order, and the 10-page cap in `frontend_runner/modes/smoke.py`.
- [x] T016 [US1] Implement `page_loads`, `not_blank`, and `title_present` in `frontend_runner/modes/smoke.py`.
- [x] T017 [US1] Implement `no_js_errors` and `no_failed_requests` in `frontend_runner/modes/smoke.py`.
- [x] T018 [US1] Implement `no_broken_images` and `no_horizontal_overflow` in `frontend_runner/modes/smoke.py`.
- [x] T019 [US1] Implement same-origin `broken_links` probing and plain-text failure messages in `frontend_runner/modes/smoke.py`.
- [x] T020 [US1] Produce exactly the eight check names once per visited page/viewport pair in `frontend_runner/modes/smoke.py`.
- [x] T021 [US1] Add smoke fixture/CLI integration coverage in `Ai_project/core_ai/tests/frontend_testing/test_runner_smoke.py` using real HTTP/Playwright evidence for passed and planted-failure pages.

**Checkpoint**: A valid smoke run returns exit `0` and complete evidence regardless of smoke check pass/fail status. ✅

## Phase 4: User Story 2 — Browser L2 SSRF and Interaction Guards (Priority: P1)

**Goal**: Fail closed for blocked URLs, redirects, downloads, popups, and WebRTC behavior.

**Independent Test**: Run guard cases for localhost, loopback, private, link-local, metadata, invalid ports, userinfo, alternate IP notation, DNS mixes, redirects, download, popup, and WebRTC.

- [x] T022 [P] [US2] Implement URL scheme, length, userinfo, port, and hostname validation in `frontend_runner/guard.py`.
- [x] T023 [P] [US2] Implement resolved-address validation for IPv4/IPv6 including loopback/private/link-local/metadata/reserved/multicast/CGNAT/IPv4-mapped ranges in `frontend_runner/guard.py`.
- [x] T024 [US2] Implement redirect and browser-request revalidation in `frontend_runner/guard.py` and `frontend_runner/runner.py`.
- [x] T025 [US2] Reject any DNS answer set containing one or more blocked addresses in `frontend_runner/guard.py`.
- [x] T026 [US2] Reject alternate IPv4 notations and decimal/octet forms before browser launch in `frontend_runner/guard.py`.
- [x] T027 [US2] Disable downloads and close/abort popups in `frontend_runner/runner.py`.
- [x] T028 [US2] Restrict or disable WebRTC network exposure using Playwright context and Chromium launch flags in `frontend_runner/runner.py`.
- [x] T029 [US2] Return `blocked=true`, `error.code=blocked_by_guard`, and exit `3` for blocked initial navigation or redirect in `frontend_runner/runner.py`.
- [x] T030 [US2] Add guard unit/fixture tests in `Ai_project/core_ai/tests/frontend_testing/test_runner_guard.py`.

**Checkpoint**: Unsafe content is blocked before HTML body processing and all guard cases are reproducible. ✅

## Phase 5: User Story 3 — Bounded Artifacts and Traces (Priority: P1)

**Goal**: Produce deterministic screenshots/traces and enforce the 10-page resource boundary.

**Independent Test**: Run a 50-link fixture and inspect artifact names, exactly two traces, screenshot count, and capped crawl.

- [x] T031 [P] [US3] Implement screenshot filename generation under `screenshots/` ending `_desktop.png` or `_mobile.png` in `frontend_runner/modes/smoke.py`.
- [x] T032 [P] [US3] Implement trace start/save/write for exactly `trace-desktop.zip` and `trace-mobile.zip` in `frontend_runner/runner.py`.
- [x] T033 [US3] Enforce one screenshot per visited page/viewport pair and one trace per successful viewport context in `frontend_runner/modes/smoke.py`.
- [x] T034 [US3] Add 50-link fixture coverage proving depth `1` visits no more than 10 normalized unique same-origin pages in `Ai_project/core_ai/tests/frontend_testing/test_runner_smoke.py`.
- [x] T035 [US3] Add output artifact contract tests in `Ai_project/core_ai/tests/frontend_testing/test_runner_output.py`.

**Checkpoint**: Output names and 10-page crawl behavior are stable and contract-testable. ✅

## Phase 6: User Story 4 — Failure and Exit Mapping (Priority: P2)

**Goal**: Make invalid input, root failure, timeout, internal failure, OOM/SIGKILL, and output failure deterministic.

**Independent Test**: Execute the CLI against malformed input and each dedicated failure fixture or timeout/kill harness.

- [x] T036 [P] [US4] Implement exit `2` handling for missing/malformed base64, JSON, schema, fields, and unknown fields in `frontend_runner/runner.py`.
- [x] T037 [P] [US4] Implement exit `4` and `root_unreachable`/`non_html_root` result handling in `frontend_runner/runner.py`.
- [x] T038 [US4] Implement navigation timeout 30 seconds and internal total timeout 150 seconds in `frontend_runner/runner.py` and `frontend_runner/modes/smoke.py`.
- [x] T039 [US4] Implement exit `124` with `runner_timeout` result when output can be finalized in `frontend_runner/runner.py`.
- [x] T040 [US4] Preserve external SIGKILL/OOM exit `137` behavior and avoid fabricated success in `frontend_runner/runner.py`.
- [x] T041 [US4] Implement exit `70` and `runner_internal_error` handling for unexpected exceptions and `/out` write failures in `frontend_runner/runner.py`.
- [x] T042 [US4] Add exit-code tests in `Ai_project/core_ai/tests/frontend_testing/test_runner_contract.py`.

**Checkpoint**: Every runner failure mode has a stable process status and dedicated output behavior. ✅

## Phase 7: Container Hardening and Real CLI Acceptance

**Purpose**: Verify the standalone runner image with real Docker and fixture evidence.

- [x] T043 [P] Add final non-root `pwuser` container setup and sandbox verification to `frontend_runner/Dockerfile`.
- [x] T044 [P] Configure read-only root and `tmpfs /tmp` in the runner acceptance quickstart and container commands.
- [x] T045 [P] Configure named-volume `/out` acceptance with no host bind mount in `specs/007-f6-02-runner/quickstart.md`.
- [x] T046 Configure and document memory `1g`, PIDs `256`, CPU `1`, shared memory `512m`, `cap_drop ALL`, and `no-new-privileges` acceptance commands.
- [x] T047 Run the real fixture CLI and verify exact planted smoke faults, 10-page cap, screenshots, traces, and exit `0`.
- [x] T048 Run real metadata/redirect, loopback/private, non-HTML, timeout, and 50-link acceptance cases; record raw output in `specs/007-f6-02-runner/verification.md`.
- [x] T049 Run write-outside-policy, non-root, read-only-root, memory/OOM, and Chromium sandbox checks; record raw Docker output in verification evidence.
- [x] T050 Update `specs/007-f6-02-runner/tasks.md` verification log and mark only completed Gate C tasks after implementation evidence exists.

## Phase 8: Polish and Gate C Artifact Preparation

**Purpose**: Finish documentation and preserve strict Spec 02 isolation.

- [x] T051 [P] Review `specs/007-f6-02-runner/contracts/runner-contract.md`, `data-model.md`, and `quickstart.md` against the implementation and update only evidence discrepancies.
- [x] T052 [P] Add boundary tests proving no import or call of Docker SDK, Celery, Redis, Mongo, UPM, or Feature 1 sandbox code from `frontend_runner/`.
- [x] T053 [P] Prove no `start_cmd`, scenario, observe, secrets, artifact storage, or API route code exists in Spec 02 runner scope.
- [x] T054 Create `specs/007-f6-02-runner/verification.md` only after real CLI/container verification, with raw command/output evidence.
- [x] T055 Run the complete runner test suite and all boundary checks; do not proceed to Spec 03 or implementation of its networks/proxy.

## Gate C Verification Log

**Date**: 2026-12-04  
**Branch**: `feature/UI-testing`  
**Image**: `atdg-f6-runner:1` (sha256:ce3be5c88b98...)  
**Test suite**: 83 passed, 0 failed (Spec 02 runner + Spec 01 F6 + Feature 1 boundary)  
**Docker CLI evidence**: see `verification.md`

## Dependencies & Execution Order

- Phase 1 must precede all implementation stories.
- Phase 2 is foundational and blocks all smoke/guard/artifact stories.
- US1, US2, US3, and US4 depend on the Phase 2 contract foundation.
- US1 and US2 may be implemented in parallel after foundational contracts exist.
- US3 depends on the smoke page/result model and artifact naming decisions in US1.
- US4 can proceed independently after runner result/error serialization exists.
- Container acceptance depends on all user-story implementation.

## Parallel Opportunities

- T002/T003/T004 can be prepared in parallel.
- T011/T022/T031/T036 may proceed in parallel after contracts exist.
- US1 smoke check tasks T016–T019 can be developed in parallel if they share only one page context interface.
- US2 guard DNS/URL/redirect tasks can be developed in parallel after guard API shape is fixed.
- Output documentation and boundary tests can be prepared alongside container acceptance.

## MVP Scope

The MVP is complete after Phases 1–3: a real smoke runner image accepts a valid spec, crawls a public fixture safely, writes eight checks and two traces/screenshots, and exits `0`. ✅ Achieved.
