# F6 Spec 03 — Egress Proxy and Network Isolation Data Model

Spec 03 adds no new Mongo collections, no new Redis keys, and no new Celery tasks.
Its data consists of in-process proxy structures, environment variables, Docker network
definitions, and compose service fields.

---

## ProxyRequest

A `ProxyRequest` is constructed by the proxy server for every inbound TCP connection
that sends an HTTP `CONNECT` line. It is not persisted; it exists only for the duration
of one connection.

| Field | Type | Source | Rule |
|---|---|---|---|
| `method` | string | First line of the HTTP request | Must be exactly `CONNECT`; any other method is rejected with `405 Method Not Allowed`. |
| `target_host` | string | `Host:Port` authority from the CONNECT line | Non-empty; must not be a bare IP literal that falls in a blocked range (checked after resolution). |
| `target_port` | integer | Parsed from the CONNECT authority | Must be `80` or `443`; any other port is rejected with `403 Forbidden`. |
| `client_addr` | tuple(str, int) | `asyncio` transport `get_extra_info('peername')` | IP and port of the connecting container; used only for structured log lines. |

---

## ProxyDecision

A `ProxyDecision` is computed immediately after `ProxyRequest` is validated.
It is not persisted.

| Field | Type | Values | Rule |
|---|---|---|---|
| `allowed` | boolean | `true` / `false` | `true` only when every resolved address passes all blocked-range checks and the port is `80` or `443`. |
| `resolved_addresses` | list[string] | IPv4/IPv6 strings | All addresses returned by `getaddrinfo` for `target_host`. An empty list (resolution failure) produces `allowed=false`. |
| `reason` | string/null | See codes below | `null` when `allowed=true`; a short machine-readable code when `allowed=false`. |

### ProxyDecision reason codes

| Code | Condition |
|---|---|
| `resolution_failed` | `getaddrinfo` raised `socket.gaierror` or returned no results. |
| `blocked_address` | At least one resolved IP falls in the blocked ranges (see § Blocked Ranges). |
| `blocked_port` | `target_port` is not `80` or `443`. |
| `invalid_connect_line` | The first request line could not be parsed as a valid `CONNECT host:port` line. |

### Blocked Ranges

The proxy checks every resolved IP against the same set used by `guard.py`
(`Ai_project/frontend_runner/guard.py`, `BLOCKED_RANGES`):

| Range | Category |
|---|---|
| `0.0.0.0/32` | Unspecified |
| `10.0.0.0/8` | Private (RFC 1918) |
| `127.0.0.0/8` | Loopback |
| `169.254.0.0/16` | Link-local |
| `172.16.0.0/12` | Private (RFC 1918) |
| `192.168.0.0/16` | Private (RFC 1918) |
| `100.64.0.0/10` | CGNAT / shared address space |
| `224.0.0.0/4` | Multicast |
| `240.0.0.0/4` | Reserved |
| `255.255.255.255/32` | Broadcast |
| `::1/128` | IPv6 loopback |
| `fc00::/7` | IPv6 unique-local |
| `fe80::/10` | IPv6 link-local |
| `ff00::/8` | IPv6 multicast |
| `::/128` | IPv6 unspecified |
| `::ffff:0:0/96` | IPv4-mapped IPv6 |

A single resolved address in any of these ranges causes the entire request to be blocked,
regardless of the other resolved addresses.

### Blocked response body

When `allowed=false`, the proxy returns HTTP `403 Forbidden` with
`Content-Type: application/json` and the body:

```json
{"error": {"code": "blocked_by_proxy", "message": "<human-readable reason>"}}
```

---

## Environment Variables

Environment variables are read at process start. Changes require a container restart.

| Variable | Setting key | Type | Default | Rule |
|---|---|---|---|---|
| `F6_EGRESS_PROXY` | `F6_EGRESS_PROXY_URL` | string | `""` (empty = no proxy) | When non-empty, must be a valid URL with scheme `http` and a reachable TCP host:port; `runner.py` validates format and connectivity before browser launch and fails closed if either check fails. Passed to Playwright as `browser.new_context(proxy={"server": value})`. |
| `F6_PROXY_LISTEN_PORT` | — | integer string | `3128` | Port on which `f6_egress_proxy` listens. Must parse to a valid TCP port (1–65535). Used only by the proxy process; not exposed to `f6_runner`. |
| `F6_PROXY_MAX_CONN` | — | integer string | `100` | Maximum concurrent CONNECT tunnels the proxy accepts. New connections beyond this limit are closed immediately without a response. Must parse to a positive integer. |

`F6_EGRESS_PROXY_URL` is added to `settings.py` as:

```python
# --- F6 Spec 03: egress proxy ---
F6_EGRESS_PROXY_URL = os.environ.get('F6_EGRESS_PROXY', '')
```

`F6_PROXY_LISTEN_PORT` and `F6_PROXY_MAX_CONN` are consumed directly by the
proxy process and are not surfaced in `settings.py`.

---

## Docker Network Definitions

Two networks are introduced. Both are added to `docker-compose.yml` under the top-level
`networks:` key (additive edit only, inside a clearly marked F6 block).

| Network name | `internal` | Purpose |
|---|---|---|
| `f6_runner` | `false` | Carries traffic from `f6_runner` containers to `f6_egress_proxy` and from `f6_egress_proxy` to the external internet. Setting `internal: false` is required for the proxy's outbound connections to reach public hosts. |
| `f6_control` | `true` | Carries traffic between Django/Celery worker and `f6_runner` / `f6_egress_proxy` for control-plane messages (run dispatch, result upload, health checks). Setting `internal: true` blocks all direct external access from containers attached only to this network. |

Network driver: `bridge` (Docker default). No custom IPAM is specified in Spec 03.

---

## Compose Service Fields — `f6_egress_proxy`

The service is added to `docker-compose.yml` under `services:` (additive edit).
No existing service definition is modified.

| Field | Value | Rule |
|---|---|---|
| `image` / `build` | Build from `Ai_project/f6_egress_proxy/` | The proxy is a custom Python image; no public proxy image is used (OQ-1). |
| `networks` | `f6_runner` only | Attached to `f6_runner` only (FR-014, OQ-6). The proxy is not attached to `f6_control` or `upm_network`. Runner containers reach it at `f6_egress_proxy:3128` via Docker DNS on `f6_runner`. |
| `ports` | Not published to host | The proxy is reachable only from within Docker networks; no host-level port binding. |
| `environment` | `F6_PROXY_LISTEN_PORT`, `F6_PROXY_MAX_CONN` | Both have defaults; override via `.env`. |
| `labels` | `atdg.f6=1` | F6 ownership marker; consistent with charter § 4. |
| `restart` | `unless-stopped` | Keeps the proxy available between runner container launches. |
| `healthcheck` | TCP connect to `localhost:${F6_PROXY_LISTEN_PORT}` | Compose waits for the proxy to pass its healthcheck before `f6_runner` containers start. |

**Note (Spec 03 scope boundary):** There is no `f6_runner` Compose *service* in Spec 03. Runner containers are ephemeral containers launched by `f6_worker` in Spec 04 with `--network f6_runner -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128`. The `F6_EGRESS_PROXY` env var, `depends_on`, and runner-network attachment are Spec 04 concerns and are documented here for reference only.

---

## Isolation Model

Each layer enforces a distinct part of the egress security boundary.
No single layer is sufficient alone; all three must be in place.

| Layer | Mechanism | What it enforces |
|---|---|---|
| L1 — Network topology | `f6_control` network is `internal: true` | Containers on `f6_control` only have no route to external hosts. The Django/Celery stack cannot reach the internet directly from this network. |
| L2 — Runner guard | `guard.py` `validate_url` / `validate_redirect_url` | Blocks private/loopback/metadata/reserved targets at the Playwright navigation level, before any TCP connection is made. This is the existing guard introduced in Spec 02. |
| L3 — Egress proxy | `f6_egress_proxy` CONNECT handler + `ProxyDecision` | Resolves `target_host` and checks all resolved IPs at the TCP-tunnel level. A target that passes DNS-based checks in guard.py but resolves differently at the proxy (DNS rebinding) is still blocked here. Ports other than 80/443 are rejected. The proxy is the only path from `f6_runner` to the external internet. |

Fail-closed behaviour:

- If the proxy is unreachable when `runner.py` starts, the runner exits with an error; no browser launch occurs.
- If the proxy returns a non-`200 Connection established` to a CONNECT request, Playwright treats the tunnel as failed; the page navigation fails and is recorded as `root_unreachable` or `runner_internal_error`.
- If `F6_EGRESS_PROXY` is set but its value is not a valid URL, `runner.py` exits before browser launch.
