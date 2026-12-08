# F6 Specification: Spec 03 — Egress Proxy and Container/Network Isolation

**Feature Branch**: `feature/UI-testing`
**Feature Folder**: `specs/008-f6-03-egress-network`
**Created**: 2026-12-04
**Status**: Draft for Gate B review
**Gate**: B — specify, clarify, plan, tasks, and consistency check

**Input**: Approved Gate A research at `specs/008-f6-03-egress-network/research.md`,
`specs/008-f6-03-egress-network/data-model.md`, `docs/f6/F6_CHARTER.md`, and the
F6 reference documents. OQ-1 through OQ-7 from `research.md` are resolved below
in § Open Question Resolutions.

---

## 1. Purpose

Spec 03 wires the network isolation layer that every later F6 spec depends on.

Spec 02 delivered a standalone runner image (`atdg-f6-runner:1`) with an L2 browser
guard but with no network segmentation and no egress proxy. When `F6_EGRESS_PROXY` was
set it was silently passed through as `proxy=None` and ignored. That gap means any
runner container currently has an unrestricted default route to the internet via whatever
network Docker assigns.

Spec 03 closes that gap by delivering three things:

1. **`f6_egress_proxy` service** — a minimal custom Python CONNECT proxy. It is the
   sole permitted path from runner containers to the public internet. It enforces an
   independent L3 ACL: it resolves every CONNECT target hostname, checks all resolved
   addresses against the same blocked IP ranges as `guard.py`, and rejects any request
   where any resolved address falls in a blocked range or the requested port is not
   80 or 443.

2. **`f6_runner` Docker network** (`internal: false`) — the network that runner
   containers and `f6_egress_proxy` share. It provides outbound routing so the proxy
   can reach public hosts, while the runner container itself communicates with the
   internet only through the proxy.

3. **`f6_control` Docker network** (`internal: true`) — a separate network for internal
   F6 control-plane traffic. Its `internal: true` flag blocks all direct external egress
   from services attached to it only. This network is defined here and populated with
   services in Spec 04.

Together these three items implement the three-layer isolation model:
L1 (network topology), L2 (runner guard, existing), and L3 (proxy ACL, new).

Spec 03 does **not** add the Celery executor worker, the Docker socket proxy, run
enqueuing, artifact storage, or any new API routes. Those belong to Spec 04 and later.

---

## 2. Scope Boundaries

### In scope

- `Ai_project/f6_egress_proxy/` — new directory with `Dockerfile` and
  `proxy.py` (custom Python asyncio CONNECT proxy).
- Additive addition of `f6_egress_proxy` service to `docker-compose.yml` F6 block.
- Additive addition of `f6_runner` and `f6_control` network definitions to
  `docker-compose.yml` F6 block.
- Additive addition of `F6_EGRESS_PROXY_URL` setting to the `settings.py` F6 block.
- Additive changes to `frontend_runner/runner.py` to validate `F6_EGRESS_PROXY`,
  check proxy reachability before browser launch, and pass the proxy to every
  Playwright browser context.
- Three-layer isolation model specification and Gate C verification criteria.
- `ProxyRequest` and `ProxyDecision` data structures (in-process only; not persisted).
- Environment variables: `F6_EGRESS_PROXY`, `F6_PROXY_LISTEN_PORT`, `F6_PROXY_MAX_CONN`.

### Out of scope

- Celery executor worker (`f6_worker`), Docker socket proxy, and run enqueuing (Spec 04).
- Artifact storage, GridFS, and artifact retrieval (Spec 05).
- API route changes, new serializers, and new Celery tasks (Spec 04+).
- Host-level iptables rules to absolutely prevent runner container egress bypass on
  Docker Desktop (approved out-of-scope per OQ-5; isolation is enforced at the three
  software layers listed above).
- `start_cmd` and any arbitrary command field (permanently excluded, Charter § 1).
- Changes to `services/test_generation/**`, `models/testgen.py`, `UPM_Project/`,
  Redis DB 0, the default Celery queue, or any Feature 1 collection.
- Reformatting, reordering, or removing any existing line in a shared file.
- Attaching `f6_egress_proxy` to `upm_network` (approved isolated per OQ-6).

---

## 3. Open Question Resolutions

The following resolutions are binding for Gate B and govern all requirements below.

| ID | Question | Resolution |
|---|---|---|
| OQ-1 | Which proxy technology? | **Custom minimal Python proxy** (`asyncio`). Gives tight control over error responses, ACL logic, and Python IP-range checks that mirror `guard.py`. No external proxy binary dependency. |
| OQ-2 | Fail closed if `F6_EGRESS_PROXY` is set but unreachable? | **Yes, fail closed.** `runner.py` validates the URL format and verifies TCP reachability before browser launch. If either check fails the runner exits with `error.code=proxy_unavailable` and exit code `2`. No browser launch occurs. |
| OQ-3 | Does the proxy resolve CONNECT target hostnames and check resolved IPs? | **Yes.** The proxy resolves every CONNECT hostname with `getaddrinfo`, checks all resolved IPs against the full blocked-range list, and returns `403 Forbidden` if any resolved address falls in a blocked range. This provides DNS-rebinding protection independent of the L2 guard. |
| OQ-4 | Is `f6_runner` `internal: false`? | **Yes.** The proxy needs outbound internet access to forward CONNECT tunnels to public hosts. `f6_runner` must be `internal: false`. |
| OQ-5 | Approved isolation mechanism for runner containers? | **Three software layers** (L1 network topology, L2 runner guard, L3 proxy ACL). Host-level iptables absolute bypass prevention is out of scope for Docker Desktop environments. All browser traffic from the runner is routed through the proxy via Playwright's `proxy` configuration. Direct internet egress from the runner beyond the proxy is not architecturally prevented at the kernel level on Docker Desktop; the spec documents this limitation. |
| OQ-6 | Is `f6_egress_proxy` on `upm_network`? | **No.** The proxy is isolated on `f6_runner` only. It has no network path to Mongo, Redis, Django, or UPM services. |
| OQ-7 | What does Gate C verification prove about isolation strength? | Gate C verifies: (1) runner containers on `f6_runner` with the proxy configured exit 0 on a valid public smoke run; (2) the proxy returns 403 for a blocked target (metadata IP, loopback, private range); (3) `docker network inspect` confirms `f6_runner` and `f6_control` definitions; (4) `f6_egress_proxy` container label `atdg.f6=1` is present; (5) existing services on `upm_network` are unaffected. Gate C does **not** claim to prove kernel-level isolation on Docker Desktop. |

---

## 4. User Scenarios & Testing *(mandatory)*

### User Story 1 — Runner uses the egress proxy for all browser traffic (Priority: P1)

A test operator starts the Docker Compose stack. The `f6_egress_proxy` service starts
and passes its healthcheck. A runner container is launched on `f6_runner` with
`F6_EGRESS_PROXY=http://f6_egress_proxy:3128`. The runner validates the proxy URL and
reachability, then executes a smoke run. All Playwright HTTP/HTTPS connections are
routed through the proxy.

**Why this priority**: This is the core integration milestone for Spec 03. No future
spec can safely launch runner containers until proxy routing is confirmed end-to-end.

**Independent Test**: Build and start `f6_egress_proxy`, then run `atdg-f6-runner:1`
with `--network f6_runner -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128` against a
public fixture. Verify exit 0, valid `result.json`, and that the proxy access log
shows CONNECT entries for the fixture domain.

**Acceptance Scenarios**:

1. **Given** `f6_egress_proxy` is healthy and `F6_EGRESS_PROXY` is set to
   `http://f6_egress_proxy:3128`, **When** `runner.py` starts, **Then** it validates
   the proxy URL format, opens a TCP connection to `f6_egress_proxy:3128` to confirm
   reachability, and only then launches the browser.
2. **Given** a valid public smoke target, **When** Playwright opens a browser context,
   **Then** `proxy={"server": "http://f6_egress_proxy:3128"}` is passed to every
   `new_context()` call, so all browser traffic routes through the proxy.
3. **Given** the runner completes the smoke run, **When** `result.json` is written and
   the runner exits, **Then** exit code is `0`, the result is schema-1 compliant, and
   the proxy log contains CONNECT entries for the fixture domain.
4. **Given** `F6_EGRESS_PROXY` is not set (standalone Spec 02 mode), **When** the runner
   starts, **Then** `proxy=None` is passed to Playwright (no proxy) and the runner
   behaves exactly as it did in Spec 02 — no fail-closed check is triggered.

### User Story 2 — Proxy blocks forbidden targets (Priority: P1)

A runner or any HTTP client on `f6_runner` attempts to CONNECT through the proxy to a
target in a blocked IP range (loopback, private, link-local, metadata) or on a port
other than 80 or 443. The proxy resolves the hostname, detects the blocked address, and
returns a 403 Forbidden response. No TCP tunnel is opened to the blocked target.

**Why this priority**: The L3 proxy ACL is the independent backstop for DNS-rebinding
attacks that could bypass the L2 guard. Without this, an attacker who controls DNS could
route a "public" hostname to an internal IP after the guard check passes.

**Independent Test**: With the proxy running, send `CONNECT 169.254.169.254:80 HTTP/1.1`
directly to the proxy's port. Confirm the proxy returns `403 Forbidden` with
`{"error": {"code": "blocked_by_proxy", ...}}` and no tunnel is established.
Repeat for loopback, private ranges, and port 8080.

**Acceptance Scenarios**:

1. **Given** a CONNECT request whose hostname resolves only to a blocked IP range,
   **When** the proxy receives the request, **Then** it resolves the hostname, finds at
   least one blocked address, returns `403 Forbidden` with JSON body
   `{"error": {"code": "blocked_by_proxy", "message": "<reason>"}}`, and opens no
   upstream TCP connection.
2. **Given** a CONNECT request to port 8080 or any port other than 80 and 443,
   **When** the proxy parses the CONNECT line, **Then** it returns `403 Forbidden` with
   `reason=blocked_port` without attempting DNS resolution or upstream connection.
3. **Given** a CONNECT request whose hostname has at least one blocked resolved address
   among multiple resolved addresses, **When** the proxy resolves it, **Then** the
   entire request is blocked — the presence of one blocked address is sufficient for
   denial.
4. **Given** a CONNECT request whose hostname cannot be resolved (DNS failure or no
   results), **When** `getaddrinfo` fails, **Then** the proxy returns `403 Forbidden`
   with `reason=resolution_failed`.
5. **Given** a non-CONNECT HTTP method (GET, POST, etc.) sent to the proxy,
   **When** the proxy parses the first request line, **Then** it returns
   `405 Method Not Allowed` and closes the connection.

### User Story 3 — Runner fails closed when proxy is set but unavailable (Priority: P1)

The `F6_EGRESS_PROXY` environment variable is set in the runner container but the proxy
service is down, unreachable, or the URL is malformed. The runner must not launch the
browser and must exit with a clear error rather than silently running without L3
enforcement.

**Why this priority**: A runner that ignores a misconfigured proxy would operate without
the L3 ACL guard, which the Charter's "fail closed" rule prohibits.

**Independent Test**: Launch `atdg-f6-runner:1` with `F6_EGRESS_PROXY=http://10.0.0.1:3128`
(a valid URL but unreachable host) and verify exit code `2`, no browser launch, and
`error.code=proxy_unavailable` in `result.json`.

**Acceptance Scenarios**:

1. **Given** `F6_EGRESS_PROXY` is set to a syntactically invalid value (not a valid
   `http://host:port` URL), **When** `runner.py` starts, **Then** it writes
   `error.code=invalid_proxy_config` to `result.json`, prints the reason to stderr,
   and exits `2` without launching the browser.
2. **Given** `F6_EGRESS_PROXY` is a valid URL format but the proxy host is not
   reachable (connection refused or timeout), **When** `runner.py` performs its
   pre-launch TCP reachability check, **Then** it writes `error.code=proxy_unavailable`
   to `result.json` and exits `2`.
3. **Given** both format and reachability pass, **When** the browser launches and a
   CONNECT attempt returns a non-`200 Connection established` response, **Then**
   Playwright treats the tunnel as failed; `runner.py` records `root_unreachable` or
   `runner_internal_error` via the existing smoke pipeline and returns exit `4` or `70`
   as appropriate.

### User Story 4 — Docker networks are defined and labelled correctly (Priority: P2)

A DevOps engineer runs `docker compose up` on a fresh checkout. The `f6_runner` and
`f6_control` networks are created with the correct `internal` flags and `atdg.f6=1`
labels. The `f6_egress_proxy` service starts and passes its healthcheck. No existing
service is modified, and all Feature 1 services still reach `upm_network` normally.

**Why this priority**: Network definitions are a prerequisite for Spec 04 container
launch. Incorrect `internal` flags or missing labels will break isolation.

**Independent Test**: Run `docker compose up --build` on a clean environment.
Inspect `f6_runner` and `f6_control` with `docker network inspect`. Verify the
`f6_egress_proxy` container exists with label `atdg.f6=1`. Verify Feature 1 services
are unaffected.

**Acceptance Scenarios**:

1. **Given** a fresh `docker compose up --build`, **When** Compose resolves networks,
   **Then** `f6_runner` has `"Internal": false` and label `atdg.f6=1`, and `f6_control`
   has `"Internal": true` and label `atdg.f6=1`.
2. **Given** the proxy healthcheck command runs, **When** the proxy is listening on its
   configured port, **Then** the healthcheck passes (`healthy`) within the configured
   interval and `f6_egress_proxy` is in `running` state.
3. **Given** the additive compose changes, **When** `docker compose up` starts all
   services, **Then** no existing service definition is modified; `ai_web`,
   `celery_worker`, `testgen_sandbox_worker`, `redis`, `mongodb`, `api_gateway`, and
   `web` start and reach `upm_network` as before.
4. **Given** `f6_egress_proxy` is not on `upm_network`, **When** the proxy container
   is inspected, **Then** `docker inspect f6_egress_proxy` shows `f6_runner` as its
   only network attachment, with no entry for `upm_network`.

---

## 5. Edge Cases

- `F6_EGRESS_PROXY` is set to an `https://` or `socks5://` URL: reject immediately
  with `invalid_proxy_config`; only `http://` scheme is accepted.
- `F6_EGRESS_PROXY` is set to a URL with no port: use the scheme default (port 80 for
  http), which must still be reachable via TCP check.
- `F6_EGRESS_PROXY` is set but its value is an empty string: treat as unset; no
  proxy is configured and no fail-closed check runs.
- Proxy receives a CONNECT line with an IPv4 literal address (`CONNECT 10.0.0.5:443`):
  no DNS resolution is needed; the IP is checked directly against blocked ranges and
  rejected if blocked.
- Proxy receives a CONNECT line with an IPv6 literal (`CONNECT [::1]:80`): parsed and
  checked against IPv6 blocked ranges; rejected.
- Proxy receives a CONNECT target hostname that resolves to both a public IP and a
  private IP: blocked; a single blocked address in the resolved set is sufficient for
  denial.
- Proxy connection count reaches `F6_PROXY_MAX_CONN`: the proxy closes new incoming
  connections immediately (no response body) until a slot becomes available.
- `F6_PROXY_LISTEN_PORT` is not a valid TCP port number (< 1 or > 65535, or not an
  integer string): the proxy process fails to start and exits non-zero.
- Runner container is on `f6_runner` and `F6_EGRESS_PROXY` is not set: Playwright
  uses `proxy=None` (system default); no L3 ACL is applied. This is the Spec 02
  compatibility mode and is not a Gate C acceptance scenario — it is documented as
  an unsupported combination for production use.
- `f6_egress_proxy` container restarts between pre-launch reachability check and
  browser navigation: the CONNECT attempt fails; Playwright reports a navigation error
  that the runner records as `root_unreachable` or `runner_internal_error`.
- Proxy receives a valid CONNECT to an allowed public host but upstream TCP connect
  times out: the proxy closes the client connection; Playwright records the navigation
  as a timeout.
- `docker-compose.yml` F6 block comment markers are absent: the additive edit
  requirement is violated; Gate C rejects the diff.

---

## 6. Requirements *(mandatory)*

### Functional Requirements

**Egress proxy (`f6_egress_proxy`)**

- **FR-001**: `Ai_project/f6_egress_proxy/proxy.py` MUST implement a minimal asyncio
  TCP server that accepts inbound connections and handles HTTP CONNECT requests only.
  Any HTTP method other than `CONNECT` MUST be rejected with `405 Method Not Allowed`.

- **FR-002**: For every CONNECT request, the proxy MUST parse the target `host:port`
  from the CONNECT authority. If parsing fails, it MUST return `403 Forbidden` with
  JSON body `{"error": {"code": "blocked_by_proxy", "message": "..."}}` and
  `reason=invalid_connect_line`.

- **FR-003**: The proxy MUST reject any CONNECT request where the target port is not
  `80` or `443`, returning `403 Forbidden` with `reason=blocked_port`.

- **FR-004**: The proxy MUST resolve the target hostname using `socket.getaddrinfo`.
  If resolution fails or returns no results, the proxy MUST return `403 Forbidden`
  with `reason=resolution_failed`.

- **FR-005**: The proxy MUST check every resolved IP address against the blocked ranges
  defined in `data-model.md` § Blocked Ranges (identical to `guard.py`'s
  `BLOCKED_RANGES`). If any resolved address falls in a blocked range, the proxy MUST
  return `403 Forbidden` with `reason=blocked_address`. No upstream TCP connection
  is opened.

- **FR-006**: When all checks pass (`allowed=true`), the proxy MUST open a TCP
  connection to the first successfully connectable resolved address on the requested
  port and return `HTTP/1.1 200 Connection established\r\n\r\n` to the client, then
  relay bytes bidirectionally until either side closes the connection.

- **FR-007**: The proxy MUST enforce a maximum concurrent connection count configurable
  via `F6_PROXY_MAX_CONN` (default 100). Connections beyond this limit MUST be closed
  immediately without a response.

- **FR-008**: The proxy MUST read `F6_PROXY_LISTEN_PORT` (default `3128`) from the
  environment and bind to `0.0.0.0:<F6_PROXY_LISTEN_PORT>`. If the value is not a valid
  TCP port integer (1–65535), the process MUST exit non-zero before binding.

- **FR-009**: The proxy MUST write one structured log line per CONNECT request to
  stdout in the form `[ALLOW|BLOCK] host:port resolved_addresses reason_or_null`. Log
  lines MUST NOT contain secrets, internal service names, or the full client request
  body.

- **FR-010**: The `f6_egress_proxy` service MUST be built from
  `Ai_project/f6_egress_proxy/Dockerfile`, use the `atdg.f6=1` container label, run
  as a non-root user, and carry `restart: unless-stopped`.

- **FR-011**: The `f6_egress_proxy` service MUST include a Compose `healthcheck` that
  performs a TCP connect to `localhost:${F6_PROXY_LISTEN_PORT:-3128}`. The healthcheck
  interval MUST be short enough that the proxy is healthy before any dependent service
  starts.

**Docker networks**

- **FR-012**: `docker-compose.yml` MUST declare a `f6_runner` network with
  `driver: bridge`, `internal: false`, and `labels: {atdg.f6: "1"}` inside a clearly
  marked F6 comment block. No existing network definition or service entry MUST be
  modified.

- **FR-013**: `docker-compose.yml` MUST declare a `f6_control` network with
  `driver: bridge`, `internal: true`, and `labels: {atdg.f6: "1"}` inside the same
  F6 block.

- **FR-014**: The `f6_egress_proxy` compose service MUST be attached to `f6_runner`
  only. It MUST NOT be attached to `upm_network` or `f6_control`.

**Runner Playwright proxy wiring (`frontend_runner/runner.py`)**

- **FR-015**: At startup, `runner.py` MUST read `F6_EGRESS_PROXY` from the environment.
  If the value is non-empty, the runner MUST validate that it has an `http` scheme and
  a resolvable `host:port`. Validation failure MUST write `error.code=invalid_proxy_config`
  to `result.json` and exit `2`.

- **FR-016**: If `F6_EGRESS_PROXY` is non-empty and format-valid, `runner.py` MUST
  attempt a TCP connection to the proxy host and port with a timeout of 5 seconds.
  If the connection fails, it MUST write `error.code=proxy_unavailable` to `result.json`
  and exit `2`. No browser launch occurs.

- **FR-017**: When `F6_EGRESS_PROXY` passes both format and reachability checks,
  `runner.py` MUST pass `proxy={"server": <F6_EGRESS_PROXY value>}` to every
  `browser.new_context()` call. This applies to both the desktop and mobile browser
  contexts.

- **FR-018**: When `F6_EGRESS_PROXY` is not set or is an empty string, `runner.py`
  MUST pass `proxy=None` to `browser.new_context()` (the existing Spec 02 behaviour).
  No fail-closed check is triggered and no error is written.

- **FR-019**: The changes to `runner.py` MUST be additive only: no existing logic,
  variable, or function MUST be removed or structurally altered. The proxy validation
  block MUST run before browser launch and after run-spec validation.

**Settings and environment**

- **FR-020**: `Ai_project/Ai_project/settings.py` MUST include the following line
  inside a clearly marked `# --- F6 Spec 03: egress proxy ---` block:
  `F6_EGRESS_PROXY_URL = os.environ.get('F6_EGRESS_PROXY', '')`. No existing setting
  MUST be changed.

---

## 7. Key Entities

### ProxyRequest

An in-process, non-persisted record constructed by the proxy for every inbound TCP
connection that sends an HTTP CONNECT line.

| Field | Type | Rule |
|---|---|---|
| `method` | string | Must be `CONNECT`; any other method yields `405`. |
| `target_host` | string | Non-empty hostname or IP from the CONNECT authority. |
| `target_port` | integer | Must be `80` or `443`; any other port yields `403 blocked_port`. |
| `client_addr` | tuple(str, int) | IP and port of the connecting container; used only in log lines. |

### ProxyDecision

An in-process, non-persisted record computed immediately after `ProxyRequest` is validated.

| Field | Type | Values |
|---|---|---|
| `allowed` | boolean | `true` only when every resolved address passes all blocked-range checks and the port is `80` or `443`. |
| `resolved_addresses` | list[string] | All addresses returned by `getaddrinfo` for `target_host`. Empty list produces `allowed=false`. |
| `reason` | string/null | `null` when allowed; one of `resolution_failed`, `blocked_address`, `blocked_port`, `invalid_connect_line` when denied. |

### Docker Network — `f6_runner`

| Attribute | Value |
|---|---|
| Driver | bridge |
| `internal` | false |
| Label | `atdg.f6=1` |
| Participants (Spec 03) | `f6_egress_proxy` |
| Participants (Spec 04+) | ephemeral runner containers launched by `f6_worker` |
| Purpose | Carries browser traffic from runner containers through the proxy to the public internet. |

### Docker Network — `f6_control`

| Attribute | Value |
|---|---|
| Driver | bridge |
| `internal` | true |
| Label | `atdg.f6=1` |
| Participants (Spec 03) | none (network is defined but no service attached yet) |
| Participants (Spec 04+) | `f6_worker`, future Docker socket proxy, possibly `ai_web` for Celery broker |
| Purpose | Internal control-plane traffic only; no direct external egress. |

### Environment Variables

| Variable | Consumer | Default | Rule |
|---|---|---|---|
| `F6_EGRESS_PROXY` | `runner.py`, `settings.py` | `""` (unset = no proxy) | When non-empty: `http` scheme, valid `host:port`, TCP-reachable before browser launch. |
| `F6_PROXY_LISTEN_PORT` | `proxy.py` | `3128` | Must be a valid TCP port integer (1–65535). |
| `F6_PROXY_MAX_CONN` | `proxy.py` | `100` | Must be a positive integer. |

### Isolation Model

| Layer | Mechanism | What it enforces |
|---|---|---|
| L1 — Network topology | `f6_control` is `internal: true`; runner containers are never on `upm_network` | Containers on `f6_control` only cannot reach the public internet. The Django/Celery stack cannot be reached from a runner container. |
| L2 — Runner guard | `guard.py` `validate_url` / `validate_redirect_url` (Spec 02, unchanged) | Blocks private/loopback/metadata/reserved targets at the Playwright navigation level, before any TCP connection is made by the browser. |
| L3 — Egress proxy | `proxy.py` CONNECT handler + `ProxyDecision` | Resolves `target_host` and checks all resolved IPs at the TCP-tunnel level. A target that passes the L2 DNS check but resolves differently at the proxy (DNS rebinding window) is still blocked here. Ports other than 80/443 are rejected. |

---

## 8. Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: `docker compose up --build` creates both `f6_runner` (internal: false) and
  `f6_control` (internal: true) networks. `docker network inspect f6_runner` shows
  `"Internal": false` and `atdg.f6=1`; `docker network inspect f6_control` shows
  `"Internal": true` and `atdg.f6=1`.

- **SC-002**: `f6_egress_proxy` container starts, passes its TCP healthcheck, and
  carries label `atdg.f6=1`. `docker inspect f6_egress_proxy` shows `f6_runner` as its
  only network attachment with no entry for `upm_network`.

- **SC-003**: Running `atdg-f6-runner:1` with `--network f6_runner` and
  `F6_EGRESS_PROXY=http://f6_egress_proxy:3128` against a public fixture exits `0` and
  writes a schema-1 `result.json`. The proxy access log contains CONNECT entries for
  the fixture domain.

- **SC-004**: A direct `CONNECT 169.254.169.254:80 HTTP/1.1` to the proxy returns
  `403 Forbidden` with JSON body `{"error": {"code": "blocked_by_proxy", ...}}` and
  no upstream TCP connection is made. The same applies to any hostname resolving to a
  loopback, private, or link-local address.

- **SC-005**: A `CONNECT example.com:8080 HTTP/1.1` to the proxy returns
  `403 Forbidden` with `reason=blocked_port` without DNS resolution.

- **SC-006**: Running `atdg-f6-runner:1` with `F6_EGRESS_PROXY=http://10.0.0.1:3128`
  (unreachable) exits `2` and writes `error.code=proxy_unavailable` to `result.json`.
  No browser is launched.

- **SC-007**: Running `atdg-f6-runner:1` with `F6_EGRESS_PROXY=not-a-url` exits `2`
  and writes `error.code=invalid_proxy_config` to `result.json`. No browser is launched.

- **SC-008**: After the additive compose changes, all Feature 1 services (`ai_web`,
  `celery_worker`, `testgen_sandbox_worker`, `redis`, `mongodb`, `api_gateway`, `web`)
  start normally and reach `upm_network`. No Feature 1 test regressions are introduced.
  `docker compose config` contains no removed or reformatted pre-existing lines.

---

## 9. Assumptions

- `atdg-f6-runner:1` from Spec 02 is the base runner image. Spec 03 makes additive
  changes to `runner.py` only; no Dockerfile rebuild is required unless `runner.py`
  is baked into the image.
- Python 3.11+ is available in the `f6_egress_proxy` base image; `asyncio` is in
  the standard library.
- Port `3128` is not already bound on the host in the development environment. If it
  is, `F6_PROXY_LISTEN_PORT` overrides the default.
- Playwright 1.55.0 (pinned in Spec 02) supports `browser.new_context(proxy=...)` with
  an `http://` proxy server URL, which routes all HTTPS traffic through CONNECT tunnels.
- Docker Desktop is the development runtime. Host-level iptables enforcement is not
  available in Docker Desktop; the three-layer software model is the approved isolation
  boundary.
- `F6_EGRESS_PROXY_URL` in `settings.py` is read by the future `f6_worker` (Spec 04)
  when constructing the runner container's environment. It is not read by the Django
  request handler.

---

## 10. Implementation Notes (non-normative)

- The proxy `Dockerfile` can be as simple as `FROM python:3.11-slim` with `COPY proxy.py`
  and `CMD ["python", "proxy.py"]`. No pip dependencies beyond the standard library are
  needed if the proxy is pure asyncio.
- The `runner.py` proxy reachability check can use `socket.create_connection((host, port), timeout=5)`.
  If the connection is refused or times out, write the error and exit `2`.
- The `F6_EGRESS_PROXY` URL format check in `runner.py` should use `urllib.parse.urlparse`:
  verify `scheme == "http"`, `netloc` is non-empty, and `hostname` and `port` are present.
- The `f6_egress_proxy` compose service should use `depends_on` only from services that
  need the proxy to be healthy before they start. In Spec 03, no existing service depends
  on the proxy. The dependency chain `f6_runner_container → f6_egress_proxy` is
  established in Spec 04 when `f6_worker` launches runner containers.
- Compose `healthcheck` for the proxy: `test: ["CMD", "python", "-c", "import socket; s=socket.create_connection(('localhost', 3128), timeout=2)"]`.
  Interval `10s`, timeout `5s`, retries `3`.
- All `docker-compose.yml` additions MUST be wrapped in comment markers:
  `# ── F6 Spec 03: start ──` and `# ── F6 Spec 03: end ──`.
- The `settings.py` addition MUST be inside a `# --- F6 Spec 03: egress proxy ---`
  comment block.

---

## Accepted review decision

Gate B complete — consistency check passed 2026-12-04. Awaiting explicit Gate B approval before any implementation code or shared-file edits are authorized.
