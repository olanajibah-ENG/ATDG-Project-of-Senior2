# F6 Spec 03 — Egress Proxy Contract

## Service Identity

| Attribute | Value |
|---|---|
| Image tag | `atdg-f6-proxy:1` |
| Build context | `./Ai_project/f6_egress_proxy/` |
| Container name | `f6_egress_proxy` |
| Label | `atdg.f6=1` |
| Network | `f6_runner` only |
| Listen port | `${F6_PROXY_LISTEN_PORT:-3128}` (TCP) |
| User | `proxyuser` (non-root) |

## Protocol

The proxy accepts plain TCP connections and handles exactly one HTTP/1.x request line per connection: an HTTP CONNECT request. All other HTTP methods are rejected with `405`. The proxy does not parse request headers beyond the first line.

### Request

```
CONNECT <host>:<port> HTTP/1.1\r\n
<optional headers, ignored>\r\n
\r\n
```

Where `<host>` is a DNS hostname or IP address literal, and `<port>` is a decimal integer.

### Responses

**Success (tunnel established)**

```
HTTP/1.1 200 Connection established\r\n
\r\n
```

After this response the proxy relays bytes bidirectionally between the client and the upstream TCP connection until either side closes.

**Blocked (any ACL check fails)**

```
HTTP/1.1 403 Forbidden\r\n
Content-Type: application/json\r\n
\r\n
{"error": {"code": "blocked_by_proxy", "message": "<human text>", "reason": "<reason_code>"}}
```

The connection is closed after the response. No upstream TCP connection is opened.

**Non-CONNECT method**

```
HTTP/1.1 405 Method Not Allowed\r\n
\r\n
```

The connection is closed after the response.

## ACL Decision Order

The proxy applies checks in this exact order. The first failing check produces an immediate 403 and no subsequent check runs.

1. **Method check** — if method is not `CONNECT`, return `405`.
2. **Parse check** — if `host:port` cannot be parsed from the CONNECT authority, return `403` with `reason=invalid_connect_line`.
3. **Port check** — if port is not `80` or `443`, return `403` with `reason=blocked_port`. DNS resolution is NOT attempted.
4. **Resolution check** — call `socket.getaddrinfo(host, port)`. If it raises `socket.gaierror` or returns an empty list, return `403` with `reason=resolution_failed`.
5. **IP range check** — for every resolved address, check against the blocked ranges below. If any address is blocked, return `403` with `reason=blocked_address`. No upstream connection is opened.
6. **Allow** — open TCP connection to upstream, return `200 Connection established`, relay bytes.

## Blocked IP Ranges

The proxy enforces the same blocked ranges as `frontend_runner/guard.py` `BLOCKED_RANGES`. Both lists must stay identical; `guard.py` is the canonical definition.

| CIDR | Description |
|---|---|
| `0.0.0.0/32` | Unspecified |
| `10.0.0.0/8` | Private (Class A) |
| `127.0.0.0/8` | Loopback |
| `169.254.0.0/16` | Link-local / AWS metadata |
| `172.16.0.0/12` | Private (Class B) — includes Docker bridge subnets |
| `192.168.0.0/16` | Private (Class C) |
| `100.64.0.0/10` | CGNAT |
| `224.0.0.0/4` | Multicast |
| `240.0.0.0/4` | Reserved |
| `255.255.255.255/32` | Broadcast |
| `::1/128` | IPv6 loopback |
| `fc00::/7` | IPv6 unique-local |
| `fe80::/10` | IPv6 link-local |
| `ff00::/8` | IPv6 multicast |
| `::/128` | IPv6 unspecified |
| `::ffff:0:0/96` | IPv4-mapped IPv6 |

## Reason Codes

| `reason` | Trigger | Upstream connection |
|---|---|---|
| `invalid_connect_line` | Could not parse `host:port` from the CONNECT authority | Never opened |
| `blocked_port` | Port is not `80` or `443` | Never opened (DNS skipped) |
| `resolution_failed` | `getaddrinfo` raised `socket.gaierror` or returned no results | Never opened |
| `blocked_address` | At least one resolved IP is in a blocked range | Never opened |

## Environment Variables

| Variable | Default | Rule |
|---|---|---|
| `F6_PROXY_LISTEN_PORT` | `3128` | Integer 1–65535. Process exits non-zero if invalid. |
| `F6_PROXY_MAX_CONN` | `100` | Positive integer. Connections beyond this limit are closed immediately without a response. |

## Access Log Format

One line per CONNECT request, written to stdout:

```
[ALLOW|BLOCK] <host>:<port> <resolved_addresses_csv> <reason_or_->
```

Examples:
```
ALLOW example.com:443 93.184.216.34 -
BLOCK 169.254.169.254:80 169.254.169.254 blocked_address
BLOCK internal.host:443 10.0.0.5,10.0.0.6 blocked_address
BLOCK badhost:80 - resolution_failed
BLOCK example.com:8080 - blocked_port
```

Log lines MUST NOT contain secrets, internal service hostnames not related to the request, or the client's HTTP request body.

## Network Contract

- The `f6_egress_proxy` container is attached to `f6_runner` only.
- It is NOT attached to `upm_network`, `f6_control`, or any other network.
- The `f6_runner` network has `internal: false`, giving the proxy an outbound route to public hosts.
- Runner containers launched on `f6_runner` reach the proxy at `f6_egress_proxy:3128` by Docker DNS.

## Runner Integration Contract

`frontend_runner/runner.py` enforces the following before any browser launch when `F6_EGRESS_PROXY` is non-empty:

1. Format check: `http` scheme, non-empty hostname, integer port.
   - Failure: write `result.json` with `error.code=invalid_proxy_config`, exit `2`.
2. TCP reachability check: `socket.create_connection((host, port), timeout=5)`.
   - Failure: write `result.json` with `error.code=proxy_unavailable`, exit `2`.
3. On success: `proxy={"server": F6_EGRESS_PROXY}` is passed to every `browser.new_context()`.

When `F6_EGRESS_PROXY` is not set or is an empty string, `proxy=None` is passed (Spec 02 compatibility). No validation runs and no error is produced.

## Isolation Model

| Layer | Where enforced | What is blocked |
|---|---|---|
| L1 — Network topology | Docker Compose network definitions | Runner containers are never on `upm_network`. `f6_control` is `internal: true`. |
| L2 — Runner guard | `frontend_runner/guard.py` (Spec 02) | Private/loopback/metadata/reserved URLs at Playwright navigation level. |
| L3 — Egress proxy | `f6_egress_proxy/proxy.py` (Spec 03) | Same ranges at TCP-tunnel level; independent DNS resolution. Ports other than 80/443 blocked without DNS. |

**Docker Desktop limitation**: Host-level iptables absolute bypass prevention is out of scope for Docker Desktop environments. All browser traffic from the runner is routed through the proxy via Playwright's `proxy` configuration; this is the approved isolation boundary for Spec 03.
