# F6 Spec 02 — Runner Research

**Feature:** Runner image and Playwright runner (CLI)  
**Branch:** `feature/UI-testing`  
**Gate:** A — research only  
**Status:** Research complete; no Gate B artifacts or implementation work has been started.

This research follows `docs/f6/F6_CHARTER.md`. The charter is authoritative. The PDF handoff/spec-kit is corroborating reference material, with the charter Errata overriding the PDFs.

## 1. Spec 02 scope and boundary

Spec 02 introduces the standalone runner image and CLI only. It does **not** introduce Docker SDK orchestration, the Celery worker, API enqueue wiring, the egress proxy, scenario execution, observe mode, AI values, artifacts storage, or final-run Mongo status transitions.

The confirmed Spec 02 inputs and outputs are:

- Input: environment variable `F6_RUN_SPEC_B64`, containing base64-encoded JSON.
- Input addendum: `F6_EGRESS_PROXY=http://f6_egress_proxy:3128` is supplied by the runner environment when egress is available in later compose wiring.
- Output: `/out/result.json` with `schema: 1`.
- Output: screenshot files under `/out/screenshots/*.png`.
- Output: one Playwright trace per viewport under `/out/trace-<viewport>.zip`.
- Mode in scope: `smoke` only.
- The runner is invoked against a public fixture site and produces real evidence, not canned product results.

The PDF spec-kit places Spec 02 between API foundation and egress/network isolation:

- Spec 02 out of scope: Docker SDK, Celery, API changes, scenario, observe.
- Spec 03 will add `f6_runner`, `f6_control`, and `f6_egress_proxy` networks/services.
- Spec 04 will add Docker executor and `f6_worker` orchestration.

## 2. Required runner package shape

The charter-owned code remains under `Ai_project/core_ai/services/frontend_testing/`, with runner-owned container code expected under a new top-level `frontend_runner/` package. The PDF/research identifies:

```text
frontend_runner/
  Dockerfile
  runner.py
  guard.py
  modes/
    smoke.py
```

Additional Spec 02 files may be needed for:

- Playwright/browser launch configuration.
- Base64 JSON decoding and input validation.
- `/out` result serialization.
- Screenshot and trace collection.
- Smoke-check implementation and deterministic result classification.
- Fixture-specific smoke acceptance support.

No implementation files or shared-file edits belong to Gate A.

## 3. Runner input contract

The runner input is a JSON object encoded as base64 in `F6_RUN_SPEC_B64`. The confirmed schema example is:

```json
{
  "schema": 1,
  "run_id": "fr_3f9a1c2b7d4e",
  "mode": "smoke",
  "target_url": "https://example.com/",
  "crawl_depth": 1,
  "max_pages": 10,
  "viewports": [
    {"name": "desktop", "width": 1280, "height": 800, "mobile": false},
    {"name": "mobile", "width": 375, "height": 667, "mobile": true}
  ],
  "timeouts": {
    "navigation_ms": 30000,
    "total_ms": 150000
  },
  "user_agent": "ATDG-FrontendTester/1.0"
}
```

Research observations:

- `run_id` is opaque and prefixed `fr_` in the API model.
- `mode` must be selected from the F6 mode registry; Spec 02 only implements smoke.
- `target_url` must have already passed API/SSRF policy in future API integration, but the runner also needs defense-in-depth validation.
- `crawl_depth` is smoke-only and is expected to be `0` or `1`.
- `max_pages` is capped at 10 for smoke crawling.
- Desktop and mobile viewport dimensions are fixed by the contract unless the spec is clarified otherwise.
- Absolute wall-clock and navigation timeouts must be represented in the runner, even though final container timeout/orchestration belongs to Spec 04.

Open question: whether runner-side schema validation returns a structured result or raises an input error. Spec 04 will need a stable mapping; this should be resolved in Spec 02 Gate B decisions.

## 4. Runner output contract

The confirmed result shape is:

```json
{
  "schema": 1,
  "mode": "smoke",
  "blocked": false,
  "error": null,
  "started_at": "...",
  "finished_at": "...",
  "pages": [
    {
      "url": "https://example.com/",
      "viewport": "desktop",
      "http_status": 200,
      "load_ms": 700,
      "screenshot": "screenshots/home_desktop.png",
      "checks": [
        {"name": "no_js_errors", "status": "passed", "message": null}
      ]
    }
  ],
  "steps": [],
  "traces": {
    "desktop": "trace-desktop.zip",
    "mobile": "trace-mobile.zip"
  }
}
```

The runner should return paths relative to `/out`, so Spec 04 can package/archive them later. The result parser in Spec 04 will parse this file once and map statuses.

Open questions:

- Exact JSON representation for root URL failure/not-HTML versus Playwright navigation failure.
- Exact `blocked` payload fields for browser/egress policy aborts.
- Exact page ordering and crawl ordering when depth 1 discovers more than ten links.
- Whether `trace-*` files are written per viewport, as the contract indicates, and whether missing traces require a structured error.

## 5. Smoke checks and behavior

The reference handoff identifies eight smoke checks:

1. `page_loads`
2. `not_blank`
3. `title_present`
4. `no_js_errors`
5. `no_failed_requests`
6. `no_broken_images`
7. `no_horizontal_overflow`
8. `broken_links`

The reference handoff also defines:

- `crawl_depth`: `0` = home page only; `1` = home and same-origin linked pages.
- Maximum smoke crawl size: 10 pages.
- Desktop viewport: `1280x800`, `mobile`: `375x667`.
- Exactly one trace per viewport.
- The smoke report is to contain planted known faults against a public fixture site.
- Check statuses are `passed`, `failed`, or `skipped`.

Open question: the exact method and thresholds for `not_blank`, `no_horizontal_overflow`, and broken-link classification should be frozen in Gate B. The PDF’s handoff examples provide some `no_horizontal_overflow` wording but no complete threshold contract.

## 6. Browser guard / L2 policy

The runner must enforce browser-level defense in depth before navigation and during browsing:

- Allow HTTP/HTTPS navigation only.
- Abort private and reserved IP literal targets.
- Abort loopback, link-local, metadata, and cloud ranges.
- Do not allow localhost-style hostnames.
- Downloads disabled.
- Popups closed.
- WebRTC restricted or disabled.
- Same-origin crawl behavior for depth 1.
- Redirects must be checked after resolution, not only for the initial URL.

The API SSRF layer (L1) and Spec 03 proxy ACL (L3) are separate layers. Spec 02 should implement only browser guard (L2) plus local validation needed to run the CLI safely. It must not assume the proxy is already available.

Open questions:

- Whether DNS rebinding defense uses a fresh lookup immediately before every navigation or only validates the browser request URL.
- Exact handling of Playwright browser requests that redirect to a private IP.
- Whether WebRTC is disabled via Chromium flags, browser context configuration, or both.
- Which browser downloads and popup events require explicit abort hooks.

## 7. Container hardening for runner

The Spec 02 reference contract requires a hardened container image and runtime posture:

- User: `pwuser`, non-root.
- Read-only root filesystem.
- `tmpfs /tmp`.
- `cap_drop ALL`.
- `no-new-privileges`.
- `pids 256`.
- memory `1g`.
- CPUs `1`.
- shared memory `512m`.
- no bind mounts.
- Playwright/Chromium pinned in image.
- Chromium sandbox status must be verified under the selected seccomp profile.

Spec 02 will not add Docker orchestration; container flags are assertions for future Spec 04 or for direct CLI verification.

Open questions:

- Exact Playwright Python/Node runtime and package version.
- Exact Chromium/Playwright base image tag.
- Exact seccomp profile in local Docker verification.
- Whether `/out` is mounted or generated inside the container and archived by the Spec 04 executor.

## 8. Existing codebase conventions relevant to runner work

### 8.1 Celery conventions

`Ai_project/Ai_project/celery_app.py` creates a Celery app named `Ai_project`, loads Django settings under the `CELERY` namespace, and calls `app.autodiscover_tasks()`.

`Ai_project/core_ai/celery_tasks/testgen_tasks.py` demonstrates:

- `from celery import shared_task`.
- Named tasks.
- Queue-specific routing.
- Redelivery/re-enqueue behavior.
- Keeping heavy work inside Celery tasks.

Spec 02 must not modify Celery code. Spec 04 will add F6 tasks to `celery_tasks/frontend_tasks.py` and `celery_tasks/__init__.py`.

### 8.2 Queue conventions

The existing Feature 1 task route is:

```python
CELERY_TASK_ROUTES = {'core_ai.testgen.sandbox_pass': {'queue': 'test_sandbox'}}
```

The existing `testgen_sandbox_worker` consumes `test_sandbox` with a single dedicated worker and Docker socket access.

For F6, the charter mandates:

- Redis DB 1, not DB 0.
- Key prefix `f6:`.
- Task names `f6.*`.
- Queue `test_frontend`.
- Default worker must not consume F6 tasks.

These queue additions are out of scope for Spec 02 implementation but are directly relevant to later runner integration planning.

### 8.3 Feature 1 Docker isolation

The existing sandbox worker uses:

- dedicated `testgen_sandbox_worker` container.
- Docker socket volume.
- queue `test_sandbox`.
- a dedicated sandbox image.
- Mongo and Redis environment variables.

F6 runner must not reuse or import Feature 1 execution code. It should be a separate image and network model:

- `frontend_runner/` image for Playwright.
- `f6_worker` as the future executor owner.
- `f6_socket_proxy` for Docker API control.
- `f6_runner` for browser/network isolation.
- `f6_control` for internal task/control traffic.

No Feature 1 sandbox code is to be called or modified in Spec 02.

### 8.4 F6 code and repository state after Spec 01

Spec 01 provides:

- `core_ai/services/frontend_testing/` package.
- `MongoFrontendRunRepo` and `InMemoryFrontendRunRepo` repository implementations.
- `new_run_id()` and status constants.
- Redis DB 1 rate limiter.
- Hardened SSRF URL validator.
- `views/frontend_test_views.py`, serializer, placeholder task module.
- F6 routes and settings blocks.

Spec 02 does not need Mongo or Redis directly. It should consume a fully built run specification and write a result file only. Spec 04 will own reading, execution, parsing, and persistence.

## 9. Docker and network facts

Current `docker-compose.yml` has:

- `ai_web`, `ai_django_app`.
- `redis`, container `ai_redis`, Redis broker/result usage on DB 0.
- `mongodb`, container `ai_mongodb`.
- `celery_worker` on the default Redis/configuration.
- `testgen_sandbox_worker` on `test_sandbox`.

There is currently no:

- `frontend_runner/` image build.
- `f6_worker` service.
- `f6_beat` service.
- `f6_socket_proxy` service.
- `f6_egress_proxy` service.
- `f6_runner` or `f6_control` network.
- `atdg.f6=1` compose label.

Spec 02 will add a buildable runner image only. It is not a Spec 03 compose network phase.

Open question: whether Spec 02 acceptance should create a throwaway local container using host networking and direct public fixture access before Spec 03 builds the isolated `f6_runner` network. The PDF says CLI verification runs `docker run` against the fixture, while network isolation is Spec 03.

## 10. Security and isolation findings

Spec 02 must preserve the following prohibitions:

- No `start_cmd` or arbitrary command fields.
- No arbitrary shell execution from the run spec.
- No secrets in Spec 02 smoke input/output.
- No direct Mongo, Redis, MySQL, UPM, Docker daemon, or application-service reachability should be available to the runner.
- No bind mounts in the runner container.
- No privileged mode or Docker socket volume.
- No product mocks or canned run results.
- No changes to Redis DB 0 or Feature 1 collections.
- No changes to `UPM_Project/`.
- No changes to `services/test_generation/**` or `models/testgen.py`.

Spec 02 should fail closed for invalid input and blocked navigation. It should never fall back to a fake successful result.

## 11. Acceptance evidence research

Spec 02 acceptance from the reference spec-kit should use real CLI/container execution against a public fixture site and produce:

- A complete `result.json`.
- Exactly the planted smoke faults in fixture verification.
- Desktop and mobile screenshots.
- Desktop and mobile traces.
- A non-root process ID and non-root user result.
- Proof that writing outside `/out` fails.
- Proof that a 50-link page stops the crawl at 10 pages.
- Proof that a memory bomb is killed or contained by resource limits.
- Proof that a non-HTML root response returns a root-unreachable failure.
- Proof that navigation to `169.254.169.254` is aborted by the browser guard.

Open question: fixture implementation and hosting location. It could be a public fixture endpoint, a local HTTP/HTTPS fixture, or a dedicated F6 fixture package. This must be clarified in Gate B because public-only policy and the later egress proxy interact with fixture reachability.

## 12. Open questions for Gate B

1. **Smoke fixture:** What exact public fixture URL/page set and expected planted faults are approved for acceptance? 
2. **Fixture deployment:** Is the fixture committed under the repository, external/public, or both for CLI and later Docker-network verification?
3. **Root failure schema:** How should `root_unreachable`, non-HTML, navigation timeout, and Playwright launch failure appear in `result.json` and `error`?
4. **Blocked page result:** Which fields accompany `blocked: true`, and does it become `result.error` or a page/check-level result in Spec 02 CLI output?
5. **Exact check semantics:** Should gate thresholds and broken-link semantics be frozen per the handoff or left implementation-defined?
6. **Crawl determinism:** What ordering, URL normalization, fragment stripping, and same-origin rules apply when depth is 1?
7. **Trace output:** Should trace files be relative paths only, and is one trace per viewport mandatory even for navigation failure?
8. **Input validation:** Which invalid run-spec fields are fatal versus returned in a structured runner error?
9. **Playwright runtime:** Which Playwright API/package, browser, and image tag are pinned for reproducibility?
10. **Container test mode:** Should Spec 02 acceptance first run the image with host egress and no proxy, or require `F6_EGRESS_PROXY` and `f6_egress_proxy` fixtures only from Spec 03?
11. **Artifact naming:** Exact screenshot and trace filenames must match future Spec 04 parser expectations.
12. **Exit status:** What runner process exit code corresponds to completed, failed browser run, invalid input, and environment failure?
13. **Wall-clock behavior:** What runner-level timeout is responsible for 150 seconds, and when should the container be externally killed at 180 seconds?
14. **Memory/process checks:** Exact Docker flags and verification commands for OOM, PIDs, no bind mount, read-only root, and non-root execution.
15. **Mode registry:** Is `modes/smoke.py` the only implementation in Spec 02, and should it expose a mode strategy interface reused by Specs 07 and 08?

## 13. Gate A recommendation

Proceed to Gate B only after approving the scope and resolving at least questions 1–4 and 10–13. No shared files, implementation code, API route changes, Celery code, or Docker compose modifications should be made until Gate B approval and then Gate C implementation.
