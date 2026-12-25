# F6 Spec 02 — Runner Image and Playwright CLI

**Feature Branch**: `feature/UI-testing`  
**Feature Folder**: `specs/007-f6-02-runner`  
**Created**: 2026-12-02  
**Status**: Draft for Gate B review  
**Gate**: B — specify, clarify, plan, tasks, and consistency check  

**Input**: Approved Gate A research at `specs/007-f6-02-runner/research.md`, `docs/f6/F6_CHARTER.md`, and the F6 reference documents.

## 1. Purpose

Build a standalone Docker runner image that accepts one smoke-run specification through `F6_RUN_SPEC_B64`, launches Playwright with Chromium in one container, exercises a public HTTP/HTTPS target, and writes structured evidence under `/out`.

Spec 02 is a runner-and-report contract only. It does not enqueue work, start Docker containers, call MongoDB or Redis, modify API routes, execute scenario/observe modes, store artifacts, or add egress networks/proxies.

## 2. Scope boundaries

### In scope

- `frontend_runner/Dockerfile`, `frontend_runner/runner.py`, `frontend_runner/guard.py`, and `frontend_runner/modes/smoke.py`.
- Base64 JSON decoding and strict smoke-run-spec validation.
- Browser launch, navigation, same-origin crawl, screenshots, traces, and smoke checks.
- Browser guard L2 for URLs and redirects.
- `/out/result.json`, `/out/screenshots/*.png`, and `/out/trace-<viewport>.zip` output.
- Container hardening and deterministic CLI exit codes.
- Smoke fixture and runner unit/CLI/container verification for Spec 02.

### Out of scope

- Docker SDK, socket-proxy integration, Celery tasks, Celery workers, or Beat scheduling.
- API route or serializer changes and run enqueueing.
- `F6_RUN_SPEC_B64` generation by an API or worker.
- `Spec 03` egress proxy, `f6_egress_proxy`, `f6_runner`, or `f6_control` network wiring.
- Scenario mode, observe mode, AI values, secrets, artifact storage, GridFS, Mongo updates, Redis updates, and status transitions.
- `start_cmd`, arbitrary shell commands, scripts in run fields, or user-supplied executable paths.
- Any change to `UPM_Project/`, `services/test_generation/**`, `models/testgen.py`, Redis DB 0, Feature 1 collections, or the default/test-sandbox Celery queue.

## User Scenarios & Testing *(mandatory)*

### User Story 1 — Run a valid smoke check (Priority: P1)

A test runner operator supplies one valid smoke run specification for a public target. The runner validates it, visits the target in desktop and mobile viewports, executes the eight smoke checks, and writes machine-readable evidence.

**Why this priority**: This is the standalone runner MVP and proves that the image executes real Playwright work and emits the required evidence format.

**Independent Test**: Run the image against the public smoke fixture with a valid spec and inspect `/out/result.json`, screenshots, traces, pages, checks, and exit code.

**Acceptance Scenarios**:

1. **Given** a valid base64 smoke spec, **When** the runner starts, **Then** it validates the schema and executes mode `smoke` with exactly the desktop `1280x800` and mobile `375x667` viewports unless the spec's viewport list is absent, in which case it defaults to those two exact viewports.
2. **Given** a reachable HTML root, **When** crawling completes, **Then** `result.json` contains one page entry per visited viewport/page pair, up to the configured 10-page cap, with `http_status`, `load_ms`, screenshot path, and eight check entries.
3. **Given** planted passed and failed checks, **When** smoke execution finishes, **Then** the output includes each named check exactly once per page and status values are only `passed`, `failed`, or `skipped`.
4. **Given** a completed run, **When** the runner exits normally, **Then** it exits `0` whether smoke checks pass or fail, provided `result.json` was successfully written.

### User Story 2 — Prevent unsafe browser navigation (Priority: P1)

A runner receives a public-looking URL or browser redirect that resolves or points to a blocked destination. The runner must fail closed before content is loaded.

**Why this priority**: Browser-level L2 SSRF protection is mandatory and is separate from future API L1 and proxy L3 controls.

**Independent Test**: Run CLI cases for localhost, loopback, private IP, link-local, metadata, IPv6, `file://`, userinfo, invalid ports, blocked redirects, downloads, popups, and WebRTC-sensitive pages.

**Acceptance Scenarios**:

1. **Given** a target or redirect resolving only to loopback, private, link-local, metadata, `0.0.0.0`, or IPv6 blocked ranges, **When** navigation is attempted, **Then** the request is aborted before response body processing and the result is `blocked: true` with `error.code=blocked_by_guard`.
2. **Given** a target using `ftp://`, `file://`, userinfo, non-80/443 port, or a hostname that ends in `.localhost`, **When** input or navigation is validated, **Then** the request is rejected with structured validation or guard failure and no browser navigation occurs.
3. **Given** a page with a download, popup, or WebRTC behavior, **When** the run executes, **Then** downloads are disabled, popups are closed, and WebRTC traffic is restricted or disabled.

### User Story 3 — Produce bounded artifacts and traces (Priority: P1)

An operator needs deterministic artifact names and one trace per viewport while resource and crawl limits are enforced.

**Why this priority**: Spec 04 and Spec 05 must consume stable relative paths and know that runner resource usage was bounded.

**Independent Test**: Run against a fixture with more than ten links and multiple screenshots, then inspect output names and container resource behavior.

**Acceptance Cases**:

1. **Given** crawl depth `1`, **When** a page contains same-origin links, **Then** the runner crawls links in deterministic first-seen URL order, does not follow cross-origin links, and visits no more than 10 normalized URLs.
2. **Given** desktop and mobile runs, **When** traces are written, **Then** the output contains exactly `trace-desktop.zip` and `trace-mobile.zip` for successful browser contexts.
3. **Given** screenshots are generated, **When** files are named, **Then** desktop names end in `_desktop.png` and mobile names end in `_mobile.png`, and each name is relative to `/out`.
4. **Given** a 50-link fixture, **When** crawl depth `1` runs, **Then** no more than 10 normalized pages are visited and the crawl stops deterministically.

### User Story 4 — Report runner-level failures (Priority: P2)

An operator needs clear, stable result and process-exit behavior for invalid input, blocked navigation, unreachable roots, timeouts, and unexpected failures.

**Why this priority**: Spec 04 will classify runner output and container exit codes into queued/running terminal states.

**Independent Test**: Execute CLI cases for malformed base64, malformed JSON, invalid schema, root navigation failure, non-HTML response, guard block, wall timeout, and unexpected internal error.

**Acceptance Scenarios**:

1. **Given** missing or malformed `F6_RUN_SPEC_B64`, **When** decoding or validation fails, **Then** no browser starts, stderr identifies the validation cause, no `result.json` is required, and process exit code is `2`.
2. **Given** an HTML root that cannot be loaded because network/navigation fails, **When** navigation returns no usable page, **Then** `result.json` records `error.code=root_unreachable`, `blocked=false`, and exit code `4`.
3. **Given** a successfully loaded root with a non-HTML content type or no HTML document, **When** the runner detects it, **Then** `result.json` records `error.code=non_html_root`, `blocked=false`, and exit code `4`.
4. **Given** the runner reaches its 150-second internal total timeout or is externally killed by wall-clock enforcement, **When** an output can be finalized, **Then** `error.code=runner_timeout` is written and exit code is `124`; external forced SIGKILL/OOM may exit `137` and need no valid result.
5. **Given** an unexpected internal exception after input validation, **When** no dedicated guard or timeout state applies, **Then** `result.json` may record `error.code=runner_internal_error` and exit code `70`.

## Edge Cases

- Root URL resolves to a public IP in DNS but later redirects to a private or metadata address: abort the redirect and report `blocked_by_guard`.
- DNS returns both public and private addresses: reject the whole hostname because any resolved address is blocked policy-wise.
- Target is a decimal, integer, octal, hexadecimal, or alternate-notation IPv4 form: normalize/reject as invalid public target rather than allowing browser resolution.
- A URL has username/password, fragment-only navigation, or nondefault port: reject userinfo and ports except `80` and `443`.
- URL length exceeds 2048 characters: reject before launch.
- Crawl page returns 3xx beyond the allowed redirect chain: treat as navigation failure or guard block according to the final target.
- A page has no title, blank body, broken image, overflow, failed request, or JS error: record the relevant check as failed without stopping remaining checks/pages.
- A page is more than 10 links deep or has duplicate normalized URLs: crawl breadth-first and stop after 10 unique normalized URLs.
- A popup or download starts: close/abort it and continue the smoke context.
- Browser launch or Chromium sandbox fails: report runner internal/environment failure and do not fabricate a smoke result.
- `/out` is read-only or cannot be written: exit `70` where no dedicated timeout/guard state applies.
- `F6_EGRESS_PROXY` is present: Spec 02 ignores it completely because standalone runner routing and Spec 03 proxy integration are outside this spec.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The runner MUST accept exactly one run specification through `F6_RUN_SPEC_B64` and no `start_cmd` or arbitrary command field.
- **FR-002**: The runner MUST accept only `schema=1`, `mode=smoke`, and the declared smoke fields; unknown fields MUST be rejected for Spec 02 input validation.
- **FR-003**: The runner MUST enforce target URL length at most 2048 characters, HTTP/HTTPS scheme only, ports `80` or `443` only, no username/password userinfo, and public resolved addresses only.
- **FR-004**: The runner MUST block localhost names, loopback `127.0.0.0/8`, IPv6 `::1`, private ranges `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`, link-local `169.254.0.0/16`, `fe80::/10`, `0.0.0.0`, multicast/reserved ranges, IPv4-mapped IPv6, CGNAT, and metadata `169.254.169.254`.
- **FR-005**: The runner MUST revalidate the initial URL and every redirect target before navigation and must abort any DNS result containing a blocked address.
- **FR-006**: The runner MUST use desktop `1280x800` and mobile `375x667` viewports, create exactly one browser trace for each viewport, and write one screenshot per visited viewport/page.
- **FR-007**: The runner MUST execute crawl depth `0` or `1` and MUST visit no more than 10 normalized, unique, same-origin pages.
- **FR-008**: The runner MUST evaluate these eight checks on each visited page: `page_loads`, `not_blank`, `title_present`, `no_js_errors`, `no_failed_requests`, `no_broken_images`, `no_horizontal_overflow`, `broken_links`; each result MUST be `passed`, `failed`, or `skipped`.
- **FR-009**: `not_blank` MUST fail for a document body whose normalized visible text is empty and which has no meaningful visible element; `title_present` MUST fail for an empty trimmed document title.
- **FR-010**: `no_horizontal_overflow` MUST fail when `documentElement.scrollWidth > documentElement.clientWidth + 1` CSS pixels.
- **FR-011**: `no_failed_requests` MUST fail when the page records a request failure or an HTTP `4xx`/`5xx` response for same-origin document/subresource requests relevant to the page.
- **FR-012**: `no_broken_images` MUST fail when an `img` element is visible and does not finish loaded with `naturalWidth > 0`; `broken_links` MUST evaluate same-origin `href` links observed on the visited page and fail for unresolved/HTTP 4xx/5xx targets.
- **FR-013**: The runner MUST close popups, reject downloads, and configure Chromium so WebRTC does not expose or transmit through unexpected network interfaces.
- **FR-014**: The runner MUST run as non-root `pwuser`, use a read-only root filesystem, mount `tmpfs /tmp`, use no bind mounts, drop all capabilities, set `no-new-privileges`, and use process/memory/CPU/shared-memory limits.
- **FR-015**: The runner MUST write only runner-generated artifacts and result JSON under `/out`; it MUST not write required state outside `/out` or `/tmp`.
- **FR-016**: The runner MUST write `/out/result.json` with `schema=1`, `mode`, `blocked`, `error`, UTC timestamps, `pages`, `steps=[]`, and one trace path per viewport.
- **FR-017**: The runner MUST support the pinned Playwright/Chromium runtime chosen in the implementation plan and must report a Chromium sandbox-launch failure as a runner internal/environment failure.
- **FR-018**: The runner MUST enforce a navigation timeout of 30 seconds per navigation and an internal total timeout of 150 seconds by default, while being externally bounded at 180 seconds in Spec 04/container execution.
- **FR-019**: The runner MUST return exit `0` for a valid completed run regardless of smoke-check pass/fail status, `2` for input/validation failure, `3` for browser guard policy block, `4` for root unreachable/non-HTML, `124` for runner timeout, `137` for external OOM/SIGKILL, and `70` for unexpected/internal or output failure.
- **FR-020**: The runner MUST not call MongoDB, Redis, UPM, Celery, the Docker API, or GridFS in Spec 02.
- **FR-021**: The runner MUST not accept or implement `scenario`, `observe`, `secrets`, `start_cmd`, or any arbitrary executable field.

### Key Entities

- **Run Spec**: Base64-decoded JSON input for one smoke run, including schema, run ID, target URL, crawl depth, max pages, viewports, timeouts, and user agent.
- **Smoke Page Result**: Visited URL, viewport, HTTP status, load time, screenshot path, and eight named check results.
- **Smoke Check**: One named check with status `passed`, `failed`, or `skipped` and optional message.
- **Runner Result**: Schema 1 JSON containing mode, blocked state, error, timestamps, pages, steps, and trace paths.
- **Runner Guard Decision**: Initial URL or redirect outcome, blocked reason, resolved addresses, and navigation abort result.
- **Runner Artifact**: Screenshot or trace file under `/out` with a stable relative path.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A valid fixture run writes one schema-1 `result.json`, desktop/mobile screenshots, desktop/mobile traces, and exits `0`.
- **SC-002**: The fixture result records exactly eight smoke check entries for every visited page/viewport pair and no extra/unknown check names.
- **SC-003**: A 50-link fixture at depth `1` produces no more than 10 normalized unique same-origin page URLs and stops in deterministic first-seen URL order; both desktop and mobile produce entries for each visited URL.
- **SC-004**: Loopback, private, link-local, metadata, userinfo, alternate-IP notation, invalid port, and blocked redirect cases are rejected or blocked before HTML content is loaded.
- **SC-005**: A real non-root/container run proves `pwuser`, read-only root, `tmpfs /tmp`, `cap_drop ALL`, `no-new-privileges`, no bind mounts, and the configured memory/PID/CPU/shared-memory limits.
- **SC-006**: A memory-bomb or externally wall-killed container yields OOM/SIGKILL or timeout-class behavior consistent with exit `137` or `124`, with no false passed smoke result.
- **SC-007**: Invalid input exits `2`; blocked navigation exits `3`; root unreachable/non-HTML exits `4`; internal/output failure exits `70`; timeout/SIGKILL cases exit `124`/`137` as defined.
- **SC-008**: Automated runner tests use the real Playwright/Chromium fixture or contract-level browser double only where browser execution is not the measured behavior; they do not use canned runner results in product code.

## Assumptions

- The standalone runner is the CLI image; Docker container orchestration and network isolation are deferred to later specs.
- Spec 02 acceptance may run against a public fixture or a separately accessible fixture, as long as real HTTP/Playwright evidence is used.
- Playwright is pinned to Python package `1.55.0` with Chromium provided by exact base image `mcr.microsoft.com/playwright/python:v1.55.0-noble` in the implementation plan.
- Navigation and total timeout values come from the run spec when valid but are clamped to no more than 30 seconds navigation and 150 seconds total in Spec 02.
- `/out` is exposed by a Docker named volume or post-run archive mechanism, not a host bind mount.
- Playwright trace, screenshot, and JSON output are the only required artifacts for Spec 02.

## Accepted review decision

Pending Gate B approval. No implementation code or shared-file edits are authorized by this specification.
