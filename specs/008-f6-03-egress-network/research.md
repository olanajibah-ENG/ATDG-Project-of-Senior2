# F6 Spec 03 Research — Egress Proxy and Container/Network Isolation

**Feature:** Egress proxy, `f6_runner` network, `f6_control` network, and F6 container isolation  
**Folder:** `specs/008-f6-03-egress-network`  
**Branch:** `feature/UI-testing`  
**Gate:** A — research only  
**Status:** Research complete. No Gate B artifacts, plans, or implementation work has been started.  
**Authoritative source:** `docs/f6/F6_CHARTER.md`. Charter Errata overrides all PDFs.

---

## 1. What Spec 03 must deliver

The charter defines:

> Compose services and networks named `f6_*`, container label `atdg.f6=1`, env vars `F6_*`.

Spec 02 built and verified the standalone runner image (`atdg-f6-runner:1`) in isolation, with no Compose wiring, no egress proxy, and no Docker network segmentation. Spec 03 adds the networking layer that every later spec depends on:

1. **`f6_egress_proxy`** — an HTTP/HTTPS forward proxy (CONNECT-capable) through which the runner's browser traffic exits. It enforces the L3 URL/IP ACL as a third independent layer on top of the runner's L2 guard.
2. **`f6_runner` network** — a Docker network that connects the runner container to the egress proxy and isolates it from the internal application services (Mongo, Redis, the AI Django app, UPM).
3. **`f6_control` network** — a separate Docker network for internal F6 control-plane traffic (e.g. the future `f6_worker` → Docker socket proxy; Celery results path). The runner is NOT on this network.
4. **Compose service definitions** — `f6_egress_proxy` service, plus the network blocks, with proper `atdg.f6=1` labels.
5. **Settings and env-var additions** — `F6_EGRESS_PROXY` URL env var readable by the runner and the future worker.

Spec 03 does **not** add the Celery executor worker, the Docker socket proxy, run enqueuing, artifact storage, or any new API routes. Those belong to Spec 04 and later.

---

## 2. Current docker-compose.yml state

**Confirmed facts from the live file:**

| Service | Container name | Network | Purpose |
|---|---|---|---|
| `ai_web` | `ai_django_app` | `upm_network` | Django AI app |
| `celery_worker` | `ai_celery_worker` | `upm_network` | Feature 1 + F6 future general tasks |
| `testgen_sandbox_worker` | `ai_testgen_sandbox_worker` | `upm_network` | Feature 1 sandbox (Docker socket) |
| `redis` | `ai_redis` | `upm_network` | Redis DB 0 (Feature 1 + AI broker) |
| `mongodb` | `ai_mongodb` | `upm_network` | Mongo for AI service |
| `api_gateway` | `upm_api_gateway` | `upm_network` | Nginx reverse proxy |
| `web` | `upm_django_app` | `upm_network` | UPM Django app |

**All existing services share one flat network: `upm_network` (bridge driver).**

There are currently **no** `f6_*` services, no `f6_runner` or `f6_control` networks, no egress proxy service, and no `atdg.f6=1` labels anywhere in the file.

The `testgen_sandbox_worker` holds the Docker socket (`/var/run/docker.sock`). F6 must not reuse that socket. Spec 03 does not add socket access — that is Spec 04's concern.

---

## 3. Egress proxy: technology options

The runner needs an HTTP/HTTPS forward proxy that:
- Supports HTTP CONNECT tunneling (required for HTTPS targets).
- Enforces an IP/hostname ACL (the L3 guard layer).
- Runs as a minimal Docker service.
- Has no dependency on the internal application services.

**Research findings:**

| Option | CONNECT support | ACL capability | Image size | Maintenance |
|---|---|---|---|---|
| **Squid** | ✅ native | ✅ `http_access` ACLs | ~70 MB | High; large config surface |
| **Tinyproxy** | ✅ via `ConnectPort` | ✅ `Allow`/`Deny` rules | ~5 MB | Minimal; simple config |
| **mitmproxy** | ✅ | ✅ scripted | ~200 MB | Python-based; large |
| **custom Python (aiohttp/asyncio)** | ✅ buildable | ✅ full control | ~20 MB | Custom; needs maintenance |
| **Dante (SOCKS5)** | SOCKS only | ✅ | ~5 MB | No HTTP CONNECT |

**Recommendation for Gate B consideration:** Tinyproxy or a custom minimal Python proxy. Tinyproxy is well-understood, has a small image, and its `Allow`/`Deny` and `ConnectPort` directives are sufficient for the L3 ACL. A custom Python proxy gives tighter control over error responses and ACL logic (matching the guard's existing Python IP-range checks) but requires more implementation work.

The key L3 ACL requirement is: **deny all requests to private/loopback/link-local/metadata IP ranges and unrecognised hostnames**, consistent with the L2 guard in `guard.py`. The proxy should enforce this independently so that even if the browser guard is bypassed, the network-level proxy stops the traffic.

**Open question OQ-1:** Which proxy implementation is approved? This determines the `f6_egress_proxy` Dockerfile and config.

---

## 4. Network topology design

### 4.1 Required networks

**`f6_runner` network**
- Purpose: connects the runner container to the egress proxy only. The runner has no route to `upm_network` services.
- Participants: `f6_egress_proxy`, runner containers (ephemeral, started by the future `f6_worker`).
- Driver: `bridge` (internal: false — the proxy needs to reach the public internet).
- Security note: the runner must NOT be attached to `upm_network`. If it were, a compromised runner could reach Mongo, Redis, and internal services directly.

**`f6_control` network**  
- Purpose: internal control-plane traffic — future `f6_worker` ↔ Docker socket proxy, Celery task communication, and any future `f6_beat` scheduler.
- Participants: `ai_web` (Celery broker shared via `ai_redis`), the future `f6_worker`, the future Docker socket proxy.
- Driver: `bridge` (internal: true preferred — no direct internet egress needed).
- Note: Spec 03 defines this network. Spec 04 attaches `f6_worker` to it.

### 4.2 Service attachment matrix

| Service | `upm_network` | `f6_runner` | `f6_control` |
|---|---|---|---|
| `ai_web` | ✅ existing | — | ✅ (Spec 04) |
| `celery_worker` | ✅ existing | — | — |
| `f6_egress_proxy` | — | ✅ Spec 03 | — |
| `f6_worker` (future, Spec 04) | ✅ | — | ✅ |
| Runner containers (ephemeral) | — | ✅ (at launch) | — |

The runner container is started by `f6_worker` (Spec 04) with `--network f6_runner` and `--env F6_EGRESS_PROXY=http://f6_egress_proxy:3128`. It has no route to `upm_network`.

### 4.3 `F6_EGRESS_PROXY` env var

The runner's `runner.py` already references `F6_EGRESS_PROXY` in the Spec 02 research but ignores it (Spec 02 scope excluded egress). Spec 03 makes the env var real: `f6_egress_proxy` listens on port 3128 (conventional HTTP proxy port), and the runner is launched with:

```
-e F6_EGRESS_PROXY=http://f6_egress_proxy:3128
```

Playwright must be configured to use this proxy. The Playwright `browser.new_context()` or `browser.launch()` call accepts a `proxy` argument: `{"server": "http://f6_egress_proxy:3128"}`. This is a one-line addition to `runner.py` gated on the env var being set.

**Open question OQ-2:** Should the runner fail closed if `F6_EGRESS_PROXY` is set but unreachable at startup? Or should it launch Playwright and let the proxy connection failure surface as a navigation error? The charter says "fail closed" for security checks. A missing proxy on a network-restricted runner would silently succeed without L3 enforcement if we don't check.

---

## 5. Egress proxy ACL design

The L3 proxy ACL must be independent of the runner's L2 guard. It enforces:

**Deny list (must match the guard's `BLOCKED_RANGES`):**
- `127.0.0.0/8` (loopback)
- `10.0.0.0/8` (private)
- `172.16.0.0/12` (private — includes Docker bridge networks)
- `192.168.0.0/16` (private)
- `169.254.0.0/16` (link-local / AWS metadata)
- `100.64.0.0/10` (CGNAT)
- `0.0.0.0/32`
- `::1/128`, `fc00::/7`, `fe80::/10` (IPv6 equivalents)
- `224.0.0.0/4`, `240.0.0.0/4` (multicast/reserved)
- Hostname `169.254.169.254` by name (metadata endpoint)

**Allow list:**
- HTTP/HTTPS only (ports 80 and 443).
- Public routable IPs that do not fall in any deny range.

**Key design question OQ-3:** The proxy sees the hostname in the HTTP CONNECT request, not the resolved IP. If a hostile DNS response points a hostname at a private IP, the proxy must resolve and check the IP before connecting. This is the same DNS rebinding concern as in the L2 guard. The implementation must resolve the CONNECT target and check all resolved IPs.

---

## 6. Additive compose changes required

The following additions to `docker-compose.yml` are in scope for Spec 03. All are purely additive (Charter Section 5):

```yaml
# ── F6: Spec 03 — Egress proxy ───────────────────────────────────────────
services:
  f6_egress_proxy:
    build: ./f6_egress_proxy          # new Dockerfile under a new top-level folder
    container_name: f6_egress_proxy
    restart: unless-stopped
    labels:
      atdg.f6: "1"
    networks:
      - f6_runner
    # (intentionally not on upm_network)
    ports: []                          # no host-exposed port; internal only
    # environment for ACL config (F6_PROXY_* vars)

networks:
  # ── F6: Spec 03 ─────────────────────────────────────────────────────────
  f6_runner:
    driver: bridge
    labels:
      atdg.f6: "1"
  f6_control:
    driver: bridge
    internal: true
    labels:
      atdg.f6: "1"
```

**Existing `networks:` block at the bottom of `docker-compose.yml`** currently only declares `upm_network`. Spec 03 appends `f6_runner` and `f6_control` below it without changing the existing block.

**Open question OQ-4:** Should `f6_runner` also be declared `internal: true`? If internal, the proxy itself cannot reach the public internet. The proxy needs outbound internet access to forward traffic, so `f6_runner` must NOT be internal. The runner container can only escape `f6_runner` through the proxy because it has no default route to external hosts without the proxy — but Docker bridge networking does give containers a default route unless explicitly removed. This needs explicit investigation: does `internal: false` on `f6_runner` give runner containers unrestricted internet access, defeating the proxy requirement?

**Finding:** Yes, `internal: false` on a Docker bridge network gives all containers on that network a default route to the internet. To force all runner egress through the proxy, the runner container needs `--network f6_runner` PLUS an iptables/nftables drop rule or a network policy that blocks direct outbound traffic from runner containers. Alternatively, the runner's Playwright must be configured with the proxy AND the runner image should have no route to the internet except through the proxy. This is enforced at the Playwright level (`proxy={"server": ...}`) and at the guard level (which denies non-proxy targets), but a compromised runner could still bypass Playwright. Full enforcement requires either:
  - Using `network_mode: none` for the runner and routing only through the proxy via the proxy's container IP, OR
  - An iptables FORWARD rule on the host that only allows `f6_runner` ↔ `f6_egress_proxy` traffic.

**Open question OQ-5 (blocking):** What is the approved network-enforcement mechanism for runner container isolation? This is a security design decision that must be settled in Gate B before implementation.

---

## 7. Settings and env var additions (Spec 03 scope)

Spec 03 requires one new `settings.py` F6 block entry (additive, Charter Section 5):

```python
# ── F6: Spec 03 — Egress and networks ────────────────────────────────────
F6_EGRESS_PROXY_URL = os.environ.get('F6_EGRESS_PROXY', '')
```

This is read by the future `f6_worker` (Spec 04) when building the runner's env, and also read by `runner.py` to configure Playwright's proxy setting.

The runner's `runner.py` change (additive, two lines in `main()`):

```python
proxy_url = os.environ.get("F6_EGRESS_PROXY", "")
proxy_arg = {"server": proxy_url} if proxy_url else None
# ... in browser.launch() context:
context = browser.new_context(..., proxy=proxy_arg)
```

This is an additive change to `frontend_runner/runner.py`, which is a Spec 03-owned file (not a shared file). No shared-file edit beyond `docker-compose.yml` and `settings.py` F6 block is needed.

---

## 8. Feature 1 sandbox pattern — lessons for F6 runner isolation

The Feature 1 sandbox (`docker_executor.py`) provides the precedent for the F6 container isolation approach:

| Concern | Feature 1 sandbox | F6 runner |
|---|---|---|
| Network | `network_mode: "none"` for test runs | `f6_runner` network with egress proxy |
| Docker socket access | In `testgen_sandbox_worker` only | In `f6_worker` (Spec 04); Spec 03 defines the network |
| Socket protection | Raw `/var/run/docker.sock` volume | Needs socket proxy (Spec 04) |
| Container user | `10001:10001` (non-root) | `pwuser` (UID 1001) |
| Root FS | Read-only | Read-only |
| Output | Named volumes (`_out`) | Named volumes (`f6-runner-out-<run_id>`) |
| Label | `autotest.sandbox: "1"` | `atdg.f6: "1"` |
| Cleanup | `docker_executor._clean()` | Spec 04 responsibility |

**Key difference:** Feature 1 sandbox uses `network_mode: none` (no network at all) because it only runs Python tests. The F6 runner needs internet access to fetch the target URL. This is precisely why the egress proxy and network isolation are needed — to give the runner *controlled* internet access, not none.

**Open question OQ-6:** Should `f6_egress_proxy` itself run on `upm_network` as well, so the future `f6_worker` can reach it for health checks or monitoring? Or should the proxy be entirely isolated on `f6_runner`? The proxy doesn't need to be reachable from `upm_network` for Spec 03's purposes.

---

## 9. `runner.py` Playwright proxy integration

The Playwright Python API (v1.55.0, as pinned in Spec 02) supports proxy configuration at both the browser launch level and the browser context level:

```python
# Option A: at launch (affects all contexts)
browser = pw.chromium.launch(proxy={"server": proxy_url})

# Option B: at context (per-context override)
context = browser.new_context(proxy={"server": proxy_url})
```

Option B (per-context) is preferred because it allows future multi-context smoke runs with different proxy configurations. The `proxy` argument accepts `{"server": url, "bypass": "...", "username": ..., "password": ...}`.

When `F6_EGRESS_PROXY` is not set (standalone verification without proxy), `proxy=None` leaves Playwright using the system default — which in a hardened container is effectively no proxy (no system proxy configured). This is the Spec 02 acceptance mode. When set, the proxy is enforced for all browser contexts.

**No change to guard.py is needed for proxy integration.** The guard's URL validation runs before browser launch and is independent of proxy routing.

---

## 10. Shared-file additive edits

Per Charter Section 5, the following shared files need additive F6 blocks in Spec 03:

| File | Required addition | Justification |
|---|---|---|
| `docker-compose.yml` | `f6_egress_proxy` service, `f6_runner` and `f6_control` networks | Spec 03 scope |
| `Ai_project/Ai_project/settings.py` | `F6_EGRESS_PROXY_URL` setting | Runner and future worker need it |

No other shared files need changes. `urls.py`, `celery_tasks/__init__.py`, and `test_boundaries.py` do not need Spec 03 additions — those are Spec 04 concerns.

---

## 11. Verification approach for Gate C

Gate C verification for Spec 03 requires real Docker evidence (Charter Section 9):

1. **Proxy starts and listens:** `docker compose up f6_egress_proxy` succeeds; `curl -x http://localhost:<mapped-port> http://example.com` returns 200.
2. **Runner uses proxy:** Run `atdg-f6-runner:1` with `--network f6_runner -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128` and verify that a public smoke run still exits 0 and produces `result.json`.
3. **Proxy blocks private/metadata targets:** With the proxy running, attempt to reach `http://169.254.169.254/` via the proxy; confirm the proxy returns a 403/deny response rather than connecting.
4. **Runner has no direct internet:** Verify that a runner container on `f6_runner` without the proxy env var set (or with the proxy stopped) cannot reach the public internet directly — confirming the network isolation enforcement.
5. **Networks exist:** `docker network inspect f6_runner` and `docker network inspect f6_control` both return valid network definitions.
6. **Labels present:** `docker inspect f6_egress_proxy` shows `atdg.f6: "1"` label.
7. **`upm_network` unaffected:** Existing services still start and pass their health checks; no Feature 1 test regressions.

**Open question OQ-7:** Verification item 4 (no direct internet from runner) is the hardest to prove. If Docker bridge networking gives all containers a default route, the network isolation claim is only as strong as Playwright's proxy configuration, not an OS-level guarantee. The Gate B spec must state the approved isolation strength and what the verification command actually proves.

---

## 12. Isolation invariants — what Spec 03 must NOT do

Per Charter Sections 1, 4, and 5:

- No changes to `services/test_generation/**`, `models/testgen.py`, `UPM_Project/`, Redis DB 0, or Feature 1 collections.
- No new URL routes, no new Celery tasks, no new API serializers.
- No `start_cmd` or arbitrary command field.
- No `testgen_sandbox_worker` or Feature 1 sandbox code touched.
- No existing `docker-compose.yml` lines reformatted, reordered, or removed.
- The `upm_network` and all existing services remain unchanged.
- The `f6_egress_proxy` service must not be attached to `upm_network` (would give it access to Mongo, Redis, and UPM internals).

---

## 13. Open questions for Gate B

| ID | Question | Blocking? |
|---|---|---|
| OQ-1 | Which proxy technology: Tinyproxy, custom Python, or other? | Yes — determines the `f6_egress_proxy` Dockerfile and config |
| OQ-2 | Should the runner fail closed if `F6_EGRESS_PROXY` is set but the proxy is unreachable at startup? | Yes — security design |
| OQ-3 | Does the proxy resolve CONNECT target hostnames and check resolved IPs against the deny list? | Yes — L3 guard completeness |
| OQ-4 | Is `f6_runner` declared `internal: false`? (Must be false for the proxy to have internet egress.) | Yes |
| OQ-5 | What is the approved mechanism to prevent runner containers from bypassing the proxy? (iptables, `network_mode: none` + proxy-only route, or Playwright-only enforcement?) | Yes — security design |
| OQ-6 | Is `f6_egress_proxy` on `upm_network` for monitoring, or entirely isolated on `f6_runner`? | No — can default to isolated |
| OQ-7 | What exactly does Gate C verification prove about runner network isolation strength? | No — documentation scope |

---

## 14. Gate A recommendation

Proceed to Gate B only after resolving OQ-1, OQ-2, OQ-3, OQ-4, and OQ-5. These are the five blocking design questions. OQ-6 and OQ-7 can be settled during Gate B spec writing.

No shared files, no implementation code, no docker-compose changes, and no runner code changes should be made until Gate B is approved and Gate C implementation begins.
