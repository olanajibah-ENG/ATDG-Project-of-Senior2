# Implementation Plan: F6 Spec 02 — Runner Image and Playwright CLI

**Branch**: `feature/UI-testing` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Approved Spec 02 research and frozen Gate B specification at `specs/007-f6-02-runner/spec.md`.

## Summary

Implement a standalone Linux Docker image that decodes and validates `F6_RUN_SPEC_B64`, launches pinned Playwright/Python Chromium contexts for desktop and mobile, applies browser-level SSRF and interaction guards, performs same-origin smoke crawling and eight named checks, writes `/out/result.json`, screenshots, and traces, and exits with deterministic status codes. This slice produces the runner/CLI only and excludes Docker orchestration, Celery, API changes, egress proxy/network wiring, scenario/observe modes, secrets, artifacts, Mongo, Redis, and Feature 1 execution code.

## Technical Context

**Language/Version**: Python 3.11 in the runner image.

**Primary Dependencies**: Python 3.11, pinned `playwright==1.55.0`, and matching base image `mcr.microsoft.com/playwright/python:v1.55.0-noble`, Python standard library JSON/base64/ipaddress/socket, pytest for automated runner tests.

**Storage**: `/out/result.json`, `/out/screenshots/*.png`, and `/out/trace-<viewport>.zip`; no database or GridFS access. Spec 02 may use an ephemeral named Docker volume for output, never a host bind mount.

**Testing**: pytest unit/contract tests in `Ai_project/core_ai/tests/frontend_testing/` or runner-local tests; real public fixture Docker CLI verification; no mocked runner results in product code.

**Target Platform**: Linux Docker container, non-root `pwuser`, Playwright Chromium.

**Project Type**: standalone CLI/container image plus one smoke strategy module.

**Performance Goals**:

- Navigation timeout: 30 seconds per navigation.
- Internal total timeout: 150 seconds.
- External/container wall-clock kill: 180 seconds.
- Maximum 10 normalized unique same-origin pages.
- Exactly one desktop trace and one mobile trace per successful browser context.

**Constraints**:

- HTTP/HTTPS only, ports `80`/`443`, no userinfo, URL length ≤ 2048.
- Reject loopback/private/link-local/metadata/reserved/multicast/CGNAT/IPv4-mapped/alternate IPv4 ranges.
- Desktop `1280x800`; mobile `375x667`.
- Crawl depth `0` or `1`.
- Read-only root, `tmpfs /tmp`, `pwuser`, `cap_drop ALL`, `no-new-privileges`, no bind mounts.
- Resource ceiling: memory `1g`, PIDs `256`, CPU `1`, shared memory `512m`.
- No `start_cmd`, shell field, or arbitrary executable content.

## Constitution Check

- F6 Charter, not the Feature 1-only constitution's Playwright-out-of-scope line, is the governing Spec 02 authority.
- No Feature 1 logic or package is imported or modified.
- No mock executors or canned results enter runner product code.
- Unit tests may use process/parser fixtures, but acceptance evidence uses real Playwright and a real public fixture.
- F6 owns `frontend_runner/` for this standalone runner slice; later worker/API integration remains out of scope.
- No shared file edit is required for the Gate B artifact step.

## Project Structure

### Documentation (this feature)

```text
specs/007-f6-02-runner/
├── research.md
├── spec.md
├── plan.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── runner-contract.md
├── checklists/
│   └── requirements.md
└── tasks.md
```

### Planned Source Code (implementation deferred to Gate C)

```text
frontend_runner/
├── Dockerfile
├── runner.py
├── guard.py
└── modes/
    └── smoke.py

Ai_project/core_ai/tests/frontend_testing/
├── test_runner_contract.py
├── test_runner_guard.py
├── test_smoke_mode.py
└── test_runner_output.py

specs/007-f6-02-runner/fixture/  (only if the fixture is committed; resolved in Gate B as acceptance fixture)
```

## Architecture Decisions

### 1. Input and validation

- Decode `F6_RUN_SPEC_B64` with strict standard Base64 validation and UTF-8 JSON parsing.
- Accept no unknown fields.
- Enforce `schema=1`, `mode=smoke`, `run_id` opaque `fr_` prefix, public URL policy, crawl depth `0/1`, `max_pages<=10`, fixed viewport dimensions, timeout caps, and fixed user agent if supplied.
- Return exit `2` for missing/malformed/unknown/unsafe input. Do not launch Chromium.

### 2. Browser guard L2

- Validate initial URL and every redirect before and after resolution.
- Resolve A and AAAA records; reject if any address belongs to a blocked range.
- Abort blocked scheme, userinfo, port, IP, hostname, DNS, redirect, WebSocket, download, and popup behavior.
- Close popup pages and reject downloads.
- Add Chromium WebRTC restrictions and disable unexpected UDP/WebRTC paths.
- Browser guards are independent of future Spec 03 proxy ACL and no proxy URL is required for standalone Spec 02 execution.

### 3. Smoke pipeline

- Launch two browser contexts: desktop and mobile.
- For each viewport, start the trace, visit the root, and perform the eight checks.
- At depth `1`, discover same-origin links in DOM/first-seen order, normalize fragments and duplicate URLs, then breadth-first visit up to 10 unique normalized URLs.
- Check definitions:
  - `page_loads`: root/crawled page reached document load successfully within timeout.
  - `not_blank`: body normalized visible text or meaningful visible element exists.
  - `title_present`: trimmed title is nonempty.
  - `no_js_errors`: no uncaught page errors and no console error events.
  - `no_failed_requests`: no Playwright request failure or same-origin 4xx/5xx page/subresource response.
  - `no_broken_images`: visible loaded `img` elements have `naturalWidth>0`.
  - `no_horizontal_overflow`: `scrollWidth <= clientWidth + 1`.
  - `broken_links`: same-origin observed links are probed and no 4xx/5xx/unresolvable link is reported.
- Store check status and optional short plain-text message.

### 4. Output contract

- Write `/out/result.json` in JSON with `schema=1`, mode, `blocked`, UTC `started_at`/`finished_at`, `error`, `pages`, `steps=[]`, and `traces` keyed by viewport name.
- Screenshot paths are relative to `/out`, in `screenshots/<page_slug>_<viewport>.png` form.
- Traces are `trace-desktop.zip` and `trace-mobile.zip`.
- Paths use only `fr_`/`fa_` opaque IDs externally; runner `run_id` is not interpreted as an executable name.

### 5. Failure and exit mapping

- `0`: valid run completed and result JSON was written; smoke check failures do not change process success.
- `2`: input/base64/schema/validation failure; Chromium never starts.
- `3`: browser guard blocked initial URL or redirect; write `blocked=true`, `error.code=blocked_by_guard` if result can be written.
- `4`: root unreachable or non-HTML; write the dedicated error code and no false pass.
- `124`: internal navigation/total timeout.
- `137`: externally observed OOM/SIGKILL wall failure.
- `70`: unexpected internal or `/out` write failure.

### 6. Container hardening

- Runtime image pins Python 3.11 and `playwright==1.55.0` against a matching pinned Playwright Chromium base.
- Runs as `pwuser`.
- Docker flags in acceptance: read-only root, `tmpfs /tmp`, `cap_drop ALL`, `no-new-privileges`, `pids-limit 256`, memory `1g`, CPU `1`, `shm-size 512m`, no bind mounts.
- Use a named volume for `/out` or retrieve archive through container mechanisms without a host bind mount.

## Project Structure Decision

Spec 02 is a standalone image plus smoke-mode package. Implement only `frontend_runner/` and runner-focused tests under `Ai_project/core_ai/tests/frontend_testing/`. Do not touch F6 shared Django, Celery, API, Mongo, or Redis code in this slice.

## Complexity Tracking

No constitution violation is justified: F6 has a separate charter and explicitly supersedes the older Feature 1 constitution for browser-test scope. The runner is intentionally isolated from Django/Celery to satisfy Spec 02 and has no shared-file edit requirement.
