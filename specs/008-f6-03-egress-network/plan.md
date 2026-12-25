# Implementation Plan: F6 Spec 03 — Egress Proxy and Container/Network Isolation

**Feature**: [Frozen specification](spec.md) | **Date**: 2026-12-04 | **Status**: Approved for Gate B (2026-12-04)

## Summary

Build the L3 egress layer that all later F6 specs depend on. Spec 03 delivers five
deliverables: a custom asyncio CONNECT proxy (`f6_egress_proxy/`), two new Docker
networks (`f6_runner`, `f6_control`), one additive `docker-compose.yml` service block,
one additive `settings.py` line, and additive changes to `frontend_runner/runner.py`
that validate the proxy and wire it into every Playwright browser context. No new API
routes, Celery tasks, or Mongo/Redis structures are introduced. Runs remain in `queued`
state; execution is deferred to Spec 04.

Spec 02 delivered the runner image with an L2 browser guard but left `F6_EGRESS_PROXY`
silently unused. Any runner container running today has an unrestricted default route to
the internet. Spec 03 closes that gap by making the proxy the sole permitted egress path
and failing closed when it is misconfigured.

## Technical Context

- **Proxy**: pure Python `asyncio` TCP server (`asyncio.start_server`). Standard library
  only — `asyncio`, `socket`, `ipaddress`, `re`. No pip dependencies.
- **ACL**: the proxy's blocked-range set is identical to `guard.py`'s `BLOCKED_RANGES`
  (16 CIDR ranges, IPv4 and IPv6). The two sets must stay in sync; `guard.py` is the
  canonical definition.
- **Runner wiring**: `runner.py` already imports `os`. The proxy validation block is
  inserted after `decode_spec()` succeeds and before `sync_playwright()` / `browser.launch()`.
  It uses `urllib.parse.urlparse` for format checking and `socket.create_connection`
  with a 5-second timeout for reachability.
- **Playwright proxy**: `browser.new_context(proxy={"server": url})` routes all browser
  HTTPS traffic through CONNECT tunnels. Applied to both viewport contexts (desktop,
  mobile). When `F6_EGRESS_PROXY` is unset or empty, `proxy=None` preserves Spec 02
  behaviour exactly.
- **Docker networks**: `f6_runner` (`internal: false`) carries browser-to-proxy and
  proxy-to-internet traffic. `f6_control` (`internal: true`) carries future control-plane
  traffic; no service is attached to it in Spec 03.
- **Settings line**: `F6_EGRESS_PROXY_URL` is read by the future `f6_worker` (Spec 04)
  when constructing the runner container's environment. It is not read by the Django
  request handler.

## Constitution Check

- **Charter § 4**: `f6_egress_proxy/` is a new F6-owned directory. Compose services,
  networks, and env vars are all prefixed `f6_` / `F6_` with label `atdg.f6=1`. No
  Feature 1 service, collection, queue, or Redis DB is touched.
- **Charter § 5**: `docker-compose.yml` and `settings.py` are shared files. Changes are
  purely additive, wrapped in clearly marked F6 blocks
  (`# ── F6 Spec 03: start ──` / `# ── F6 Spec 03: end ──` for Compose;
  `# --- F6 Spec 03: egress proxy ---` for settings). No existing line is reformatted,
  reordered, or removed. `frontend_runner/runner.py` changes are additive only; no
  existing function or variable is altered.
- **Charter § 6**: No new imports from Feature 1. `runner.py` does not import from
  `services/frontend_testing/upm_access.py`; that seam is not needed here.
- **Charter § 8**: Fail closed. If `F6_EGRESS_PROXY` is set and fails format or TCP
  check, the runner exits `2` with `error.code` = `invalid_proxy_config` or
  `proxy_unavailable`. No browser launch occurs.
- **OQ-5 isolation note**: Three software layers (L1 network topology, L2 runner guard,
  L3 proxy ACL) are the approved isolation boundary. Host-level iptables enforcement is
  out of scope for Docker Desktop. This limitation is documented in the spec and is
  accepted.
- **No Feature 1 touches**: `services/test_generation/**`, `models/testgen.py`,
  `specs/001`–`005`, `UPM_Project/`, Redis DB 0, default Celery queue, and collections
  `test_jobs` / `test_records` / `test_attempts` are not modified.

## Project Structure

Paths below are relative to the repository root.

| Area | Planned change |
|---|---|
| `Ai_project/f6_egress_proxy/proxy.py` | New: asyncio TCP server, CONNECT-only, blocks BLOCKED_RANGES and ports ≠ 80/443, DNS rebinding protection, 403+JSON on block, structured stdout log line per request |
| `Ai_project/f6_egress_proxy/config.py` | New: reads `F6_PROXY_LISTEN_PORT` (default `3128`) and `F6_PROXY_MAX_CONN` (default `100`) from env; validates both on import |
| `Ai_project/f6_egress_proxy/requirements.txt` | New: stdlib only — `asyncio`, `socket`, `ipaddress`, `re` (documents no pip install required) |
| `Ai_project/f6_egress_proxy/Dockerfile` | New: `FROM python:3.11-slim`, `COPY proxy.py config.py`, non-root user, `CMD ["python", "proxy.py"]` |
| `docker-compose.yml` | Additive F6 block: `f6_egress_proxy` service (build, label, networks, restart, healthcheck, env); `f6_runner` network (bridge, internal: false, label); `f6_control` network (bridge, internal: true, label). Appended after existing `upm_network` block at line 350. |
| `Ai_project/Ai_project/settings.py` | Additive F6 block: `F6_EGRESS_PROXY_URL = os.environ.get('F6_EGRESS_PROXY', '')` |
| `Ai_project/frontend_runner/runner.py` | Additive: proxy format validation + TCP reachability check after `decode_spec()`, before `sync_playwright()`; `proxy={"server": url}` passed to both `browser.new_context()` calls; `proxy=None` when unset |
| `Ai_project/core_ai/tests/frontend_testing/test_proxy.py` | New: unit tests for proxy ACL logic using asyncio test client, guard-parity tests for all BLOCKED_RANGES and allowed ports |
| `Ai_project/core_ai/tests/frontend_testing/test_proxy_integration.py` | New (optional): integration tests that start the proxy subprocess and send real CONNECT requests |

## Flow Description

### Proxy startup

1. `config.py` reads `F6_PROXY_LISTEN_PORT` and `F6_PROXY_MAX_CONN` from the
   environment. If `F6_PROXY_LISTEN_PORT` is not an integer in range 1–65535, the
   process exits non-zero before binding.
2. `proxy.py` calls `asyncio.start_server(handle_client, "0.0.0.0", port, limit=max_conn)`.
3. Compose healthcheck runs `python -c "import socket; socket.create_connection(('localhost', 3128), 2)"`.
   The proxy is `healthy` before any dependent service is considered started.

### Per-connection handling

4. Client opens a TCP connection. The proxy reads the first line.
5. If the method is not `CONNECT`: return `405 Method Not Allowed`, close.
6. Parse `host:port` from the CONNECT authority. If parsing fails: return `403 Forbidden`
   with `{"error": {"code": "blocked_by_proxy", "message": "..."}}` and
   `reason=invalid_connect_line`.
7. If port is not `80` or `443`: return `403` with `reason=blocked_port`. No DNS
   resolution attempted.
8. Call `socket.getaddrinfo(host, port, type=SOCK_STREAM)`. If it raises `gaierror`
   or returns no results: return `403` with `reason=resolution_failed`.
9. For every resolved address, call `is_blocked_ip(address)` using the same
   `BLOCKED_RANGES` as `guard.py`. If any address is blocked: return `403` with
   `reason=blocked_address`. No upstream connection is opened.
10. All checks pass: open TCP connection to the first successfully connectable resolved
    address on the target port. Send `HTTP/1.1 200 Connection established\r\n\r\n`.
11. Relay bytes bidirectionally (`asyncio` reader/writer pair) until either side closes.
12. Write one structured log line to stdout: `[ALLOW|BLOCK] host:port resolved_addresses reason_or_null`.

### Runner proxy validation (additive block in `runner.py`)

13. After `decode_spec()` returns a valid spec, the runner reads `F6_EGRESS_PROXY = os.environ.get("F6_EGRESS_PROXY", "")`.
14. If the value is empty: set `proxy_config = None` and proceed to browser launch with
    `proxy=None` (Spec 02 compatibility mode, no fail-closed check).
15. If the value is non-empty: parse with `urlparse`. Verify `scheme == "http"`,
    `netloc` is non-empty, and `hostname` and `port` are present and valid. If any
    check fails: write `result.json` with `error.code=invalid_proxy_config`, print to
    stderr, exit `2`.
16. Attempt `socket.create_connection((hostname, port), timeout=5)`. If the connection
    is refused or times out: write `result.json` with `error.code=proxy_unavailable`,
    print to stderr, exit `2`.
17. Set `proxy_config = {"server": proxy_url}`.
18. Browser launches normally. Each `browser.new_context(...)` call receives
    `proxy=proxy_config`. This applies to both the desktop and mobile viewport contexts.

### Docker network topology (Spec 03 state)

| Container | Networks | External egress |
|---|---|---|
| `f6_egress_proxy` | `f6_runner` only | Via `f6_runner` (internal: false) to public internet |
| `ai_web`, `celery_worker`, Feature 1 services | `upm_network` only | Unchanged |
| `f6_control` network | No services attached yet | `internal: true` — no external egress |
| Ephemeral runner containers (Spec 04) | `f6_runner`, `f6_control` | Only via proxy on `f6_runner` |

## Security Layers

The three-layer isolation model, as documented in `data-model.md` § Isolation Model and
accepted per OQ-5:

| Layer | Mechanism | What it enforces |
|---|---|---|
| L1 — Network topology | `f6_control` is `internal: true`; runner containers are never attached to `upm_network` | Containers on `f6_control` only cannot reach the public internet. The Django/Celery stack is not reachable from a runner container. |
| L2 — Runner guard | `guard.py` `validate_url` / `validate_redirect_url` (Spec 02, unchanged) | Blocks private/loopback/metadata/reserved targets at the Playwright navigation level, before any TCP connection is made by the browser. |
| L3 — Egress proxy | `proxy.py` CONNECT handler + `ProxyDecision` ACL | Resolves `target_host` with `getaddrinfo` and checks all resolved IPs at the TCP-tunnel level. A target that passes the L2 DNS check but resolves to a blocked IP at proxy time (DNS rebinding window) is still blocked here. Ports other than 80/443 are rejected without DNS resolution. |

**Fail-closed rule**: if `F6_EGRESS_PROXY` is set and either format or TCP reachability
fails, the runner writes a structured error to `result.json` and exits `2`. No browser
launch occurs. This satisfies Charter § 8 and OQ-2.

**Limitations documented per OQ-5**: Host-level iptables rules that absolutely prevent
runner container egress bypass are not in scope for Docker Desktop. A runner container on
`f6_runner` with `proxy={"server": url}` relies on Playwright routing all traffic through
the proxy; direct kernel-level blocking of non-proxy egress is not enforced at the Docker
Desktop layer. This is an accepted limitation for the development environment.

**Proxy network isolation**: `f6_egress_proxy` is attached to `f6_runner` only. It has
no network path to Mongo, Redis, Django, or UPM services (not on `upm_network`). It
cannot receive or initiate control-plane traffic from `f6_control` (not attached). This
satisfies OQ-6.

## Implementation Audit and Handoff to Tasks

The tasks document (tasks.md) is the single source of truth for all implementation tasks.
See tasks.md for the complete task list. High-level groupings for task authoring:

**Group A — Proxy package**
- Baseline verification: confirm `guard.py` `BLOCKED_RANGES` matches `data-model.md` § Blocked Ranges exactly (all 16 CIDRs).
- `config.py`: read and validate `F6_PROXY_LISTEN_PORT` (1–65535) and `F6_PROXY_MAX_CONN` (> 0).
- `proxy.py`: asyncio server skeleton, `handle_client` coroutine, CONNECT parser,
  port check, `getaddrinfo` call, blocked-range check (copy `BLOCKED_RANGES` from
  `guard.py` verbatim — do not import from it, the proxy is a standalone image),
  upstream relay, structured log line, connection count limiter.
- `Dockerfile`: `FROM python:3.11-slim`, non-root user (`RUN useradd -m proxy && USER proxy`),
  `COPY proxy.py config.py`, `CMD ["python", "proxy.py"]`.
- `requirements.txt`: document that only stdlib is used.

**Group B — Compose and settings additive edits**
- `docker-compose.yml`: append F6 block after `upm_network` definition. Add
  `f6_egress_proxy` service with `build: ./Ai_project/f6_egress_proxy`, `networks: [f6_runner]`,
  `labels: {atdg.f6: "1"}`, `restart: unless-stopped`, `healthcheck` (TCP connect,
  interval 10s, timeout 5s, retries 3), `environment: [F6_PROXY_LISTEN_PORT, F6_PROXY_MAX_CONN]`.
  Add `f6_runner` and `f6_control` network definitions. Use comment markers
  `# ── F6 Spec 03: start ──` and `# ── F6 Spec 03: end ──`.
- `settings.py`: append `# --- F6 Spec 03: egress proxy ---` block with
  `F6_EGRESS_PROXY_URL = os.environ.get('F6_EGRESS_PROXY', '')`.

**Group C — Runner additive changes**
- Insert proxy validation block in `runner.py` between `decode_spec()` and
  `sync_playwright()`. Read `F6_EGRESS_PROXY`; if empty set `proxy_config = None`.
  If non-empty: validate `http` scheme and `host:port` with `urlparse`; on failure
  write `result.json` error block (`invalid_proxy_config`) and `return 2`. TCP
  reachability check with 5-second timeout via `socket.create_connection`; on failure
  write `result.json` error block (`proxy_unavailable`) and `return 2`.
- Thread `proxy_config` into both `browser.new_context()` calls (`proxy=proxy_config`).
- Confirm no existing variable, function, or logic path is removed or restructured.

**Group D — Tests**
- `test_proxy.py`: unit tests using `asyncio` test client against a locally started proxy
  coroutine. Cover: CONNECT to allowed public host (mocked `getaddrinfo`), CONNECT to
  each of the 16 blocked CIDR ranges (IP literals, no DNS needed), CONNECT to port 8080
  (`blocked_port`), `GET` method (`405`), DNS failure (`resolution_failed`), multi-address
  resolution with one blocked address (blocked), connection count at max (closed).
- `test_proxy_integration.py` (optional): start proxy subprocess, send real `CONNECT`
  requests over a loopback TCP connection, assert HTTP response codes and JSON bodies.
- Guard-parity assertion: a test that imports `BLOCKED_RANGES` from the proxy module and
  asserts it is equal to `guard.py`'s `BLOCKED_RANGES`.

**Group E — Acceptance and Gate C**
- Build `f6_egress_proxy` image: `docker build -t atdg-f6-egress-proxy:1 ./Ai_project/f6_egress_proxy`.
- `docker compose up --build`: inspect both networks, verify labels and `internal` flags.
- Send direct CONNECT to `169.254.169.254:80` via proxy; assert 403.
- Send direct CONNECT to `example.com:8080`; assert 403 `blocked_port`.
- Run `atdg-f6-runner:1` with valid proxy and public fixture; assert exit 0 and proxy log.
- Run `atdg-f6-runner:1` with `F6_EGRESS_PROXY=http://10.0.0.1:3128`; assert exit 2, `proxy_unavailable`.
- Run `atdg-f6-runner:1` with `F6_EGRESS_PROXY=not-a-url`; assert exit 2, `invalid_proxy_config`.
- Verify no Feature 1 service regressions: `docker compose config` shows no reformatted or removed pre-existing lines.
- Record all evidence in `verification.md`.

## Additional Task and Test Requirements

- **BLOCKED_RANGES parity**: the proxy's internal copy of `BLOCKED_RANGES` must be
  verified identical to `guard.py` by a dedicated test. If `guard.py` is ever updated,
  the proxy must be updated in the same commit.
- **Non-root user**: the `Dockerfile` must add and switch to a non-root user before
  `CMD`. Gate C verifies `docker inspect f6_egress_proxy` shows a non-zero UID.
- **No host port binding**: `f6_egress_proxy` compose service must have no `ports:`
  entry. The proxy is reachable only within Docker networks.
- **Additive diff**: the `runner.py` diff for Gate C must contain only insertions. Any
  deletion beyond whitespace is a Gate C rejection criterion.
- **Comment markers**: all compose additions must be wrapped in the exact markers
  specified in `spec.md` § 10. Absence of markers is a Gate C rejection criterion.

## Acceptance Evidence

Record in `verification.md`:

- `docker network inspect f6_runner` output showing `"Internal": false` and `atdg.f6=1`.
- `docker network inspect f6_control` output showing `"Internal": true` and `atdg.f6=1`.
- `docker inspect f6_egress_proxy` showing `f6_runner` as the only network, label `atdg.f6=1`, and non-root UID.
- Raw HTTP exchange: `CONNECT 169.254.169.254:80 HTTP/1.1` → `HTTP/1.1 403 Forbidden` with JSON body.
- Raw HTTP exchange: `CONNECT example.com:8080 HTTP/1.1` → `HTTP/1.1 403 Forbidden` with `blocked_port`.
- Runner exit-2 runs: `result.json` for `invalid_proxy_config` and `proxy_unavailable`.
- Runner exit-0 run: `result.json` with schema-1 structure and proxy access log snippet.
- `docker compose config` diff showing zero removed or reformatted pre-existing lines.
- `pytest` output for `test_proxy.py` and (if present) `test_proxy_integration.py`.

## Complexity Tracking

Spec 03 is narrow but security-critical. The proxy implementation is small (< 200 lines
of stdlib Python) but must be verified against 16 IP ranges and multiple edge cases
(IPv4 literals, IPv6 literals, multi-address DNS, DNS rebinding scenario). The runner
changes are three to four insertions — straightforward but fail-closed, so test coverage
of the error exit paths is mandatory. The compose and settings edits are purely additive.
No concurrency risks beyond the proxy's connection counter. No new Mongo, Redis, or
Celery structures.
