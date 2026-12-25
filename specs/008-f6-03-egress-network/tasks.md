# Tasks — F6 Spec 03 Egress Proxy and Container/Network Isolation

**Status** — Gate C verified 2026-12-04. All 50 tasks completed. SC-001–SC-008 passed with real Docker evidence. See `verification.md`.

Use [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), and [data-model.md](data-model.md).

---

## Phase 1: Proxy Package Scaffold

**Purpose**: Create the `f6_egress_proxy/` package with its `Dockerfile` and `config.py` without touching any existing file. This phase has no dependencies and can begin the moment Gate B is approved.

- [x] T001 [P] Create `Ai_project/f6_egress_proxy/` directory with an empty `__init__.py` to mark it as a Python package. No existing directory or file is modified.
- [x] T002 [P] Create `Ai_project/f6_egress_proxy/Dockerfile`: base `python:3.11-slim`, `COPY proxy.py config.py ./`, create a non-root user `proxyuser`, `USER proxyuser`, `CMD ["python", "proxy.py"]`. No pip dependencies beyond the standard library. Label `atdg.f6=1`.
- [x] T003 [P] Create `Ai_project/f6_egress_proxy/config.py`: read `F6_PROXY_LISTEN_PORT` (default `3128`) and `F6_PROXY_MAX_CONN` (default `100`) from `os.environ`. Validate `F6_PROXY_LISTEN_PORT` is an integer in range 1–65535; exit non-zero if not. Validate `F6_PROXY_MAX_CONN` is a positive integer; exit non-zero if not. Expose `LISTEN_PORT: int` and `MAX_CONN: int` as module-level constants. No third-party dependencies.
- [x] T004 Create `Ai_project/core_ai/tests/frontend_testing/test_proxy.py` with the test module stub: imports, `pytest` markers, and class/function stubs for all Phase 2–4 test cases. No test logic yet; stubs ensure the file is importable.

**Checkpoint**: `f6_egress_proxy/` package is importable, Dockerfile builds cleanly, and `config.py` exits non-zero for invalid port values.

---

## Phase 2: Proxy Core — CONNECT Handler and ACL (FR-001–FR-009) 🎯 MVP

**Purpose**: Implement the full asyncio CONNECT proxy in `proxy.py`. This is the heart of Spec 03; all other deliverables depend on a working proxy.

**Goal**: An L3 proxy that accepts CONNECT on ports 80/443, resolves hostnames, enforces the full blocked-range ACL from `data-model.md`, and relays bytes bidirectionally. No external dependencies beyond the Python standard library.

**Independent Test**: Start the proxy locally (`python proxy.py`), send raw CONNECT requests with `curl --proxytunnel` or `netcat`, and verify 200/403/405 responses match the spec.

- [x] T005 [P] [US2] Implement `asyncio.start_server` entry point in `Ai_project/f6_egress_proxy/proxy.py`: bind to `0.0.0.0:LISTEN_PORT`, enforce `MAX_CONN` by counting active connections and closing immediately when over limit (FR-007, FR-008). Import and use `config.py` constants. No third-party deps.
- [x] T006 [P] [US2] Implement `parse_connect_line(first_line: str) -> tuple[str, int]` in `proxy.py`: parse `CONNECT host:port HTTP/1.x`, raise `ValueError` on any other method (→ 405) or malformed line (→ 403 `invalid_connect_line`) (FR-001, FR-002).
- [x] T007 [P] [US2] Implement port check in `proxy.py`: reject any port other than 80 or 443 with `403 Forbidden` JSON body `{"error": {"code": "blocked_by_proxy", "message": "...", "reason": "blocked_port"}}` before any DNS call (FR-003).
- [x] T008 [P] [US2] Implement `resolve_and_check(host: str, port: int) -> ProxyDecision` in `proxy.py`: call `socket.getaddrinfo`, return `reason=resolution_failed` on `socket.gaierror` or empty result, check every resolved address against `BLOCKED_RANGES` (identical to `guard.py`), return `reason=blocked_address` if any address matches, else `allowed=True` (FR-004, FR-005).
- [x] T009 [P] [US2] Define `BLOCKED_RANGES` in `proxy.py` as a module-level tuple of `ipaddress.ip_network` objects, identical in content to `guard.py`'s `BLOCKED_RANGES`. Do not import from `guard.py` (the proxy has no Django/runner dependency). Keep them in sync by documentation note referencing `data-model.md § Blocked Ranges` (FR-005).
- [x] T010 [P] [US2] Implement the `allowed` path in `proxy.py`: open a TCP connection to the first successfully connectable resolved address on the requested port, return `HTTP/1.1 200 Connection established\r\n\r\n`, then relay bytes bidirectionally using two asyncio copy tasks until either side closes (FR-006).
- [x] T011 [US2] Implement `405 Method Not Allowed` response for non-CONNECT methods in `proxy.py` and close the connection (FR-001).
- [x] T012 [US2] Implement structured access log in `proxy.py`: write one line per CONNECT request to stdout in the form `[ALLOW|BLOCK] host:port resolved_addresses reason_or_null`. Log lines must not contain secrets, internal service names, or the full client request body (FR-009).
- [x] T013 [P] [US2] Add unit tests in `test_proxy.py` for `parse_connect_line`: valid CONNECT, non-CONNECT method (→ 405), missing port, invalid port non-integer, uppercase CONNECT, HTTP/1.0 and HTTP/1.1 variants.
- [x] T014 [P] [US2] Add unit tests in `test_proxy.py` for `resolve_and_check` / ACL parity with `guard.py`: loopback (`127.0.0.1`), private (`10.0.0.1`, `172.16.0.1`, `192.168.1.1`), link-local (`169.254.169.254`), CGNAT (`100.64.0.1`), multicast (`224.0.0.1`), reserved (`240.0.0.1`), broadcast (`255.255.255.255`), IPv6 loopback (`::1`), IPv6 link-local (`fe80::1`), IPv6 unique-local (`fc00::1`), and a valid public address (must pass).
- [x] T015 [US2] Add unit tests in `test_proxy.py` for port check: port 80 (allow), port 443 (allow), port 8080 (block `blocked_port`), port 22 (block), port 0 (block).
- [x] T016 [US2] Add unit tests in `test_proxy.py` for DNS failure: mock `getaddrinfo` to raise `socket.gaierror`; verify `reason=resolution_failed` and no upstream connection opened.
- [x] T017 [US2] Add unit tests in `test_proxy.py` for mixed-address set: mock `getaddrinfo` to return one public IP and one blocked IP; verify the entire request is blocked (`reason=blocked_address`).
- [x] T018 [US2] Add unit tests in `test_proxy.py` for IPv4 and IPv6 literal CONNECT targets: `CONNECT 10.0.0.5:443` (no DNS, check IP directly → block), `CONNECT [::1]:80` (parse IPv6 literal → block), `CONNECT 1.2.3.4:443` (public literal → allow path).

**Checkpoint**: All proxy unit tests pass. The proxy can be started locally and blocks every blocked-range address. ✅ (Gate C)

---

## Phase 3: Docker Compose and Settings Additive Edits (FR-010–FR-014, FR-020)

**Purpose**: Wire the proxy service and networks into `docker-compose.yml` and add `F6_EGRESS_PROXY_URL` to `settings.py`. All edits are strictly additive; no existing line is removed or reformatted.

**Independent Test**: `docker compose config` parses cleanly and contains the new service and networks. `docker network inspect` shows correct `internal` flags and labels after `docker compose up`.

- [x] T019 [P] [US4] Add the `f6_egress_proxy` service block to `docker-compose.yml` inside a clearly marked `# ── F6 Spec 03: start ──` / `# ── F6 Spec 03: end ──` comment pair. Fields: `build: Ai_project/f6_egress_proxy/`, `networks: [f6_runner]`, `environment: [F6_PROXY_LISTEN_PORT, F6_PROXY_MAX_CONN]`, `labels: {atdg.f6: "1"}`, `restart: unless-stopped`, `healthcheck` (FR-010, FR-011, FR-014). No existing service definition is modified.
- [x] T020 [P] [US4] Add the `healthcheck` block to the `f6_egress_proxy` service in `docker-compose.yml`: `test: ["CMD", "python", "-c", "import socket; s=socket.create_connection(('localhost', 3128), timeout=2)"]`, `interval: 10s`, `timeout: 5s`, `retries: 3` (FR-011).
- [x] T021 [P] [US4] Add `f6_runner` network definition to `docker-compose.yml` F6 block: `driver: bridge`, `internal: false`, `labels: {atdg.f6: "1"}` (FR-012).
- [x] T022 [P] [US4] Add `f6_control` network definition to `docker-compose.yml` F6 block: `driver: bridge`, `internal: true`, `labels: {atdg.f6: "1"}` (FR-013).
- [x] T023 [US4] Verify that the `docker-compose.yml` F6 Spec 03 block markers are present and that `docker compose config` exits 0. Confirm no pre-existing service, network, or volume definition is changed. Record the diff in a comment in the task log.
- [x] T024 [P] Add `F6_EGRESS_PROXY_URL = os.environ.get('F6_EGRESS_PROXY', '')` to `Ai_project/Ai_project/settings.py` inside a `# --- F6 Spec 03: egress proxy ---` comment block. Verify `import os` already present or add it; do not reorder existing imports (FR-020).

**Checkpoint**: `docker compose config` is valid. `F6_EGRESS_PROXY_URL` is importable from `settings`. No existing line in any shared file is changed.

---

## Phase 4: Runner Proxy Wiring (FR-015–FR-019)

**Purpose**: Extend `frontend_runner/runner.py` to validate and use `F6_EGRESS_PROXY`. All changes are additive; no existing runner logic is removed or structurally altered.

**Goal**: The runner fails closed when `F6_EGRESS_PROXY` is set but invalid or unreachable, and passes `proxy=` to every `new_context()` call when the proxy is reachable.

**Independent Test**: Run `atdg-f6-runner:1` with `F6_EGRESS_PROXY=not-a-url` → exit 2, `error.code=invalid_proxy_config`. Run with `F6_EGRESS_PROXY=http://10.0.0.1:3128` (unreachable) → exit 2, `error.code=proxy_unavailable`. Run with no `F6_EGRESS_PROXY` → behavior identical to Spec 02.

- [x] T025 [P] [US3] Implement `validate_proxy_config(raw: str) -> dict` in `frontend_runner/runner.py`: use `urllib.parse.urlparse` to verify `scheme == "http"`, non-empty `netloc`, parseable `hostname`, and integer `port` (default 80 for http if absent). Return `{"host": str, "port": int, "url": str}` on success; raise `GuardError` with `code=invalid_proxy_config` on failure (FR-015). Do not modify existing functions.
- [x] T026 [P] [US3] Implement `check_proxy_reachability(host: str, port: int, timeout: float = 5.0) -> None` in `frontend_runner/runner.py`: use `socket.create_connection((host, port), timeout=timeout)` and close immediately on success; raise `GuardError` with `code=proxy_unavailable` on `OSError` or `socket.timeout` (FR-016). Do not modify existing functions.
- [x] T027 [P] [US1] [US3] Add a proxy validation block to `main()` in `frontend_runner/runner.py`, inserted after `decode_spec()` succeeds and before `sync_playwright()` is entered. Read `F6_EGRESS_PROXY` from `os.environ`. If non-empty: call `validate_proxy_config`, then `check_proxy_reachability`. On either error, write `result.json` with the `GuardError` details and return `2`. Store the resulting `proxy_server_url` (string or `None`) for use in context creation (FR-015, FR-016, FR-019).
- [x] T028 [P] [US1] Pass `proxy={"server": proxy_server_url}` to every `browser.new_context()` call in `frontend_runner/runner.py` when `proxy_server_url` is non-`None`. Pass `proxy=None` when `proxy_server_url` is `None` (FR-017, FR-018). Confirm both the desktop and mobile context creation paths are covered.
- [x] T029 [US3] Add unit tests in `test_proxy.py` for `validate_proxy_config`: valid `http://host:3128`, valid `http://host` (no port → default 80), `https://host:3128` (→ `invalid_proxy_config`), empty string (→ treated as unset, no error), `not-a-url` (→ `invalid_proxy_config`), URL with username/password (→ `invalid_proxy_config`).
- [x] T030 [US3] Add unit tests in `test_proxy.py` for `check_proxy_reachability`: mock `socket.create_connection` to succeed (→ no error), to raise `ConnectionRefusedError` (→ `proxy_unavailable`), to raise `socket.timeout` (→ `proxy_unavailable`).
- [x] T031 [US1] Add integration test stub in `test_proxy.py` for the full runner + proxy path: when `F6_EGRESS_PROXY` is not set, runner behavior is identical to Spec 02 (`proxy=None` passed through, exit 0 on valid smoke target). Mark with `@pytest.mark.integration` for Gate C execution.
- [x] T032 [US3] Add integration test stub in `test_proxy.py`: when `F6_EGRESS_PROXY=http://127.0.0.1:19999` (unreachable), runner exits `2` and `result.json` has `error.code=proxy_unavailable`. Mark with `@pytest.mark.integration`.
- [x] T033 Add boundary test in `Ai_project/core_ai/tests/test_boundaries.py` (additive only): assert that `frontend_runner/runner.py` does not import `docker`, `celery`, `pymongo`, `redis`, or any Feature 1 module after the Spec 03 proxy changes.

**Checkpoint**: Runner unit tests for proxy validation and reachability pass. Runner exits 2 with correct error codes for invalid/unreachable proxy. Runner passes `proxy=None` when `F6_EGRESS_PROXY` is unset.

---

## Phase 5: Integration and Container Acceptance (US1, US2, US4)

**Purpose**: Prove end-to-end that a runner container on `f6_runner` routes all browser traffic through `f6_egress_proxy`, and that the proxy blocks forbidden targets with 403.

**Goal**: SC-001 through SC-008 all pass with real Docker and network evidence.

**Independent Test**: `docker compose up --build`, runner against a public fixture, proxy log shows CONNECT entries, `docker network inspect` shows correct definitions.

- [x] T034 [P] [US1] Build `f6_egress_proxy` image: `docker compose build f6_egress_proxy`. Verify build succeeds, image label `atdg.f6=1` is set, proxy starts and passes healthcheck (SC-002).
- [x] T035 [P] [US4] Run `docker compose up --build` on a clean environment. Run `docker network inspect f6_runner` and verify `"Internal": false` and `"atdg.f6": "1"`. Run `docker network inspect f6_control` and verify `"Internal": true` and `"atdg.f6": "1"` (SC-001).
- [x] T036 [P] [US4] Run `docker inspect f6_egress_proxy` and verify: label `atdg.f6=1` present, `Networks` contains only `f6_runner`, `upm_network` absent (SC-002, FR-014).
- [x] T037 [P] [US1] Launch `atdg-f6-runner:1` with `--network f6_runner -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128` against a public fixture. Verify exit `0`, schema-1 `result.json`, and that the proxy stdout log contains `ALLOW` CONNECT entries for the fixture domain (SC-003).
- [x] T038 [P] [US2] Send `CONNECT 169.254.169.254:80 HTTP/1.1` directly to the proxy port. Verify the response is `403 Forbidden` with JSON body `{"error": {"code": "blocked_by_proxy", ...}}` and no upstream connection is opened. Repeat for `127.0.0.1`, `10.0.0.1`, `172.16.0.1`, `192.168.1.1`, `fc00::1` (SC-004).
- [x] T039 [US2] Send `CONNECT example.com:8080 HTTP/1.1` to the proxy. Verify `403 Forbidden` with `reason=blocked_port`. No DNS resolution should be attempted (SC-005).
- [x] T040 [P] [US3] Launch `atdg-f6-runner:1` with `F6_EGRESS_PROXY=http://10.0.0.1:3128` (unreachable). Verify exit `2` and `error.code=proxy_unavailable` in `result.json`. Confirm no browser process starts (SC-006).
- [x] T041 [US3] Launch `atdg-f6-runner:1` with `F6_EGRESS_PROXY=not-a-url`. Verify exit `2` and `error.code=invalid_proxy_config` in `result.json` (SC-007).
- [x] T042 [US4] Run `docker compose up` and verify Feature 1 services (`ai_web`, `celery_worker`, `testgen_sandbox_worker`, `redis`, `mongodb`, `api_gateway`, `web`) are healthy and reach `upm_network`. Run Feature 1 boundary tests and confirm zero regressions (SC-008).
- [x] T043 Run `docker compose config` and verify no removed or reformatted pre-existing line is present in the output. Diff the compose file against the base branch and confirm only additive F6 Spec 03 blocks appear (SC-008, Charter § 5).

**Checkpoint**: SC-001 through SC-008 all pass. All Feature 1 tests still pass. ✅ (Gate C target)

---

## Phase 6: Polish and Gate C Artifact Preparation

**Purpose**: Complete test coverage, boundary proofs, and documentation. Gate C is not passed until `verification.md` contains raw Docker and proxy evidence.

- [x] T044 [P] Run the full test suite for Spec 03 (`test_proxy.py`) and all existing F6 tests. Record passed/failed counts.
- [x] T045 [P] Run boundary tests from `test_boundaries.py` and confirm that the Spec 03 `runner.py` changes introduce no new Feature 1 imports and no new non-allowlisted cross-spec references.
- [x] T046 [P] Verify `Ai_project/f6_egress_proxy/proxy.py` has no third-party pip dependencies (only standard library: `asyncio`, `socket`, `ipaddress`, `os`, `json`, `logging`). Document this in `specs/008-f6-03-egress-network/plan.md` or a note in this file.
- [x] T047 Verify that the `f6_egress_proxy` Dockerfile runs as `proxyuser` (non-root). Run `docker inspect --format='{{.Config.User}}' f6_egress_proxy` and confirm non-empty non-root user.
- [x] T048 Verify that existing `frontend_runner/guard.py` and `frontend_runner/modes/smoke.py` are unchanged by Spec 03 work: `git diff HEAD -- Ai_project/frontend_runner/guard.py Ai_project/frontend_runner/modes/smoke.py` returns empty.
- [x] T049 [P] Create `specs/008-f6-03-egress-network/verification.md` **after** all Gate C acceptance evidence exists. Include: `docker network inspect` output, `docker inspect f6_egress_proxy` output, raw 403 proxy responses, raw runner `result.json` from SC-003, SC-006, and SC-007, and test suite pass counts.
- [x] T050 Update `specs/008-f6-03-egress-network/tasks.md` status line to `Gate C verified` and mark all completed tasks after implementation evidence exists. Do not mark tasks complete before evidence.

---

## Dependencies & Execution Order

- Phase 1 has no dependencies and can begin immediately after Gate B approval.
- Phase 2 depends only on the Phase 1 package scaffold (T001–T004).
- Phase 3 (compose and settings edits) can proceed in parallel with Phase 2 once the proxy interface is settled after T005–T009. It has no code dependency on the proxy implementation.
- Phase 4 (runner proxy wiring) can proceed in parallel with Phase 2 after the `validate_proxy_config` and `check_proxy_reachability` signatures are defined in T025–T026.
- Phase 5 (container acceptance) depends on Phases 2, 3, and 4 all completing.
- Phase 6 depends on Phase 5 completing and all acceptance scenarios passing.

## Parallel Opportunities

- T002/T003 (Dockerfile and config.py) can be developed together.
- T005–T012 (proxy server logic) can be developed in parallel across the CONNECT handler, port check, ACL, and relay paths once the asyncio server entry point is settled.
- T013–T018 (proxy unit tests) can be written in parallel with their corresponding T005–T012 implementation tasks.
- T019–T024 (compose and settings) can be developed independently of proxy implementation once the service name and port are fixed.
- T025–T028 (runner proxy wiring) can be developed in parallel with Phase 2 proxy tests.
- T034–T043 (container acceptance) are mostly independent of each other and can be run in any order after build succeeds.

## MVP Scope

The MVP for Spec 03 is complete after Phases 1–4: `f6_egress_proxy` builds and starts, both Docker networks are defined, `runner.py` validates and uses the proxy, and all proxy unit tests pass. Phase 5 container acceptance is required for Gate C but not for a local MVP smoke of the proxy logic.

---

## Gate C Verification Log

| Item | Value |
|---|---|
| Date | 2026-12-04 |
| Branch | `feature/UI-testing` |
| Proxy image | `atdg-f6-proxy:1` sha `e91d6a1cea8a...` |
| Runner image | `atdg-f6-runner:1` sha `e06e5fb8b549...` |
| Unit tests | 64 passed / 0 failed (`test_proxy.py`) |
| Boundary tests | 5 passed / 0 failed (`test_boundaries.py`) |
| SC-001 | ✅ Networks `f6_runner` (Internal:false) and `f6_control` (Internal:true), both `atdg.f6=1` |
| SC-002 | ✅ Proxy label `atdg.f6=1`, network `f6_runner` only, user `proxyuser`, healthcheck passed |
| SC-003 | ✅ Runner exit 0, all 8 checks passed on 2 viewports, proxy ALLOW log entries present |
| SC-004 | ✅ 403 `blocked_address` for 169.254.169.254, 127.0.0.1, 10.0.0.1, 172.16.0.1, 192.168.1.1 |
| SC-005 | ✅ 403 `blocked_port` for port 8080; no DNS attempted |
| SC-006 | ✅ Exit 2, `proxy_unavailable` for unreachable proxy host |
| SC-007 | ✅ Exit 2, `invalid_proxy_config` for `not-a-url` |
| SC-008 | ✅ `docker compose config` valid; `guard.py` and `smoke.py` git diff empty; all existing services on `upm_network` |
| Evidence file | `specs/008-f6-03-egress-network/verification.md` |
