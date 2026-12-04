# F6 Spec 03 — Egress Proxy and Container/Network Isolation Quickstart

## Prerequisites

- Docker available; Docker Compose V2 (`docker compose`) available.
- Port `3128` is not already bound on the host (or override with `F6_PROXY_LISTEN_PORT`).
- `atdg-f6-runner:1` image already built from Spec 02, **or** rebuilt after the
  additive `runner.py` changes from Spec 03 are applied.
- A public smoke fixture reachable from the host (the proxy container routes traffic
  outbound; `internal: false` on `f6_runner` is required for this).
- A named Docker volume for `/out`.
- No Mongo, Redis, Celery, UPM, or Docker socket required for standalone Gate C
  verification.

---

## Build

### Proxy image

```powershell
docker build `
  -t atdg-f6-proxy:1 `
  ./f6_egress_proxy
```

The `Dockerfile` lives at `Ai_project/f6_egress_proxy/Dockerfile`. It produces the
`atdg-f6-proxy:1` image. No pip dependencies beyond the Python standard library are
required; the proxy is pure `asyncio`.

### Runner image (if `runner.py` changes are baked in)

```powershell
docker build `
  -t atdg-f6-runner:1 `
  frontend_runner
```

Skip this step if the runner image from Spec 02 is still current and `runner.py` is
mounted or already incorporates the additive Spec 03 proxy-wiring changes.

---

## Create networks

```powershell
docker network create `
  --driver bridge `
  --label atdg.f6=1 `
  f6_runner

docker network create `
  --driver bridge `
  --internal `
  --label atdg.f6=1 `
  f6_control
```

`f6_runner` is `internal: false` (default for bridge) — the proxy needs outbound
internet access to forward CONNECT tunnels.  
`f6_control` is `internal: true` — no container on this network alone can reach the
public internet.

If you are using `docker compose`, both networks are declared in the F6 Spec 03 block
of `docker-compose.yml` and are created automatically on `docker compose up`.

---

## Run the proxy service

```powershell
docker run --rm -d `
  --name f6_egress_proxy `
  --network f6_runner `
  --label atdg.f6=1 `
  --read-only `
  --cap-drop ALL `
  --security-opt no-new-privileges `
  -e F6_PROXY_LISTEN_PORT=3128 `
  -e F6_PROXY_MAX_CONN=100 `
  atdg-f6-proxy:1
```

Confirm it is listening before proceeding:

```powershell
docker exec f6_egress_proxy python -c `
  "import socket; s=socket.create_connection(('localhost',3128),timeout=2); s.close(); print('proxy ok')"
```

Expected output: `proxy ok`.

---

## Run a proxied smoke run

```powershell
docker volume create f6-runner-out

docker run --rm `
  --name f6_runner_smoke `
  --network f6_runner `
  --read-only `
  --tmpfs /tmp:rw,nosuid,nodev `
  --cap-drop ALL `
  --security-opt no-new-privileges `
  --pids-limit 256 `
  --memory 1g `
  --cpus 1 `
  --shm-size 512m `
  --mount type=volume,source=f6-runner-out,target=/out `
  -e F6_RUN_SPEC_B64="<base64-json>" `
  -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128 `
  atdg-f6-runner:1
```

The runner validates `F6_EGRESS_PROXY` URL format and TCP reachability before
launching the browser. All Playwright browser contexts receive
`proxy={"server": "http://f6_egress_proxy:3128"}`.

---

## Read results from the named volume

Copy `result.json` out of the volume using a minimal helper container:

```powershell
docker run --rm `
  --mount type=volume,source=f6-runner-out,target=/out,readonly `
  python:3.11-slim `
  python -c "import json,sys; d=json.load(open('/out/result.json')); print(json.dumps(d,indent=2))"
```

Expected for a successful smoke run:

- Exit `0` from the runner container.
- `result.json` schema `1`, mode `smoke`, `blocked=false`, `error=null`.
- Proxy stdout (via `docker logs f6_egress_proxy`) contains `ALLOW` CONNECT entries
  for the fixture domain.

---

## Failure checks

### Blocked URL — metadata IP (SC-004)

Send a raw CONNECT request directly to the proxy for the EC2 metadata endpoint:

```powershell
$tcp = [System.Net.Sockets.TcpClient]::new('127.0.0.1', 3128)
$stream = $tcp.GetStream()
$req = "CONNECT 169.254.169.254:80 HTTP/1.1`r`nHost: 169.254.169.254:80`r`n`r`n"
$bytes = [System.Text.Encoding]::ASCII.GetBytes($req)
$stream.Write($bytes, 0, $bytes.Length)
$buf = New-Object byte[] 512
$n = $stream.Read($buf, 0, 512)
[System.Text.Encoding]::ASCII.GetString($buf, 0, $n)
$tcp.Close()
```

Expected response begins with `HTTP/1.1 403 Forbidden`.  
The JSON body contains `"code": "blocked_by_proxy"` and `reason=blocked_address`.  
No upstream TCP connection to `169.254.169.254` is opened.  
Repeat with any hostname that resolves to a loopback, private, or link-local address
to verify those are blocked in the same way.

### Blocked URL — non-permitted port (SC-005)

```powershell
$tcp = [System.Net.Sockets.TcpClient]::new('127.0.0.1', 3128)
$stream = $tcp.GetStream()
$req = "CONNECT example.com:8080 HTTP/1.1`r`nHost: example.com:8080`r`n`r`n"
$bytes = [System.Text.Encoding]::ASCII.GetBytes($req)
$stream.Write($bytes, 0, $bytes.Length)
$buf = New-Object byte[] 512
$n = $stream.Read($buf, 0, 512)
[System.Text.Encoding]::ASCII.GetString($buf, 0, $n)
$tcp.Close()
```

Expected response begins with `HTTP/1.1 403 Forbidden` with `reason=blocked_port`.
No DNS resolution for `example.com` is attempted.

### Proxy unreachable — fail closed (SC-006)

Stop the proxy container, then run the runner with the proxy URL pointing to an
unreachable host:

```powershell
docker stop f6_egress_proxy

docker run --rm `
  --name f6_runner_failclosed `
  --network f6_runner `
  --read-only `
  --tmpfs /tmp:rw,nosuid,nodev `
  --cap-drop ALL `
  --security-opt no-new-privileges `
  --pids-limit 256 `
  --memory 1g `
  --cpus 1 `
  --shm-size 512m `
  --mount type=volume,source=f6-runner-out,target=/out `
  -e F6_RUN_SPEC_B64="<base64-json>" `
  -e F6_EGRESS_PROXY=http://10.0.0.1:3128 `
  atdg-f6-runner:1
echo "exit: $LASTEXITCODE"
```

Expected: exit code `2`, no browser launch, `result.json` contains
`error.code=proxy_unavailable`.

### Malformed proxy URL — fail closed (SC-007)

```powershell
docker run --rm `
  --name f6_runner_badurl `
  --network f6_runner `
  --read-only `
  --tmpfs /tmp:rw,nosuid,nodev `
  --cap-drop ALL `
  --security-opt no-new-privileges `
  --pids-limit 256 `
  --memory 1g `
  --cpus 1 `
  --shm-size 512m `
  --mount type=volume,source=f6-runner-out,target=/out `
  -e F6_RUN_SPEC_B64="<base64-json>" `
  -e F6_EGRESS_PROXY=not-a-url `
  atdg-f6-runner:1
echo "exit: $LASTEXITCODE"
```

Expected: exit code `2`, `result.json` contains `error.code=invalid_proxy_config`.

---

## Container policy checks

### Non-root user and UID

```powershell
docker run --rm atdg-f6-proxy:1 sh -c 'id -u; id -un'
```

Expected: UID is nonzero and user is non-root (e.g. `nobody` or a dedicated service
user defined in the proxy Dockerfile).

### Label check (SC-002)

```powershell
docker inspect f6_egress_proxy --format '{{json .Config.Labels}}'
```

Expected output includes `"atdg.f6":"1"`.

### Network attachment check (SC-002, User Story 4 — SC-4)

```powershell
docker inspect f6_egress_proxy `
  --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{"\n"}}{{end}}'
```

Expected: exactly one line — `f6_runner`. No `upm_network`, no `f6_control`, no
`bridge` default.

### Network internal flags (SC-001)

```powershell
docker network inspect f6_runner  --format '"Internal": {{.Internal}}, Labels: {{.Labels}}'
docker network inspect f6_control --format '"Internal": {{.Internal}}, Labels: {{.Labels}}'
```

Expected:

- `f6_runner`: `"Internal": false`, `Labels: map[atdg.f6:1]`
- `f6_control`: `"Internal": true`, `Labels: map[atdg.f6:1]`

---

## Isolation model

The three layers work independently and in sequence. All three must hold for a runner
container to be considered isolated.

| Layer | Mechanism | What it enforces |
|---|---|---|
| **L1 — Network topology** | `f6_control` is `internal: true`; runner containers are attached to `f6_runner` only, never to `upm_network` | Containers on `f6_control` alone have no outbound internet route. The Django/Celery stack has no reachable network path from a runner container. |
| **L2 — Runner guard** | `guard.py` `validate_url` / `validate_redirect_url` (Spec 02, unchanged) | Blocks private, loopback, link-local, and metadata targets at the Playwright navigation level, before the browser opens any TCP connection. |
| **L3 — Egress proxy** | `proxy.py` CONNECT handler + `ProxyDecision` ACL | Resolves `target_host` with `socket.getaddrinfo` and checks every returned IP against the same blocked ranges as `guard.py`. A target that passes the L2 DNS check but re-resolves to a blocked address at the proxy (DNS-rebinding window) is still blocked here. Ports other than 80 and 443 are rejected unconditionally. |

**Documented limitation**: On Docker Desktop, host-level iptables rules are not
available. The three software layers above are the approved isolation boundary
(OQ-5). Kernel-level absolute bypass prevention is out of scope for this spec.

---

## Gate C verification summary

| Check | Command / action | Expected |
|---|---|---|
| SC-001: network definitions | `docker network inspect f6_runner` and `f6_control` | `f6_runner` Internal false, `f6_control` Internal true, both labelled `atdg.f6=1` |
| SC-002: proxy label and network | `docker inspect f6_egress_proxy` labels + networks | Label `atdg.f6=1`, single network `f6_runner` |
| SC-003: proxy smoke run | Runner with `--network f6_runner -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128` | Exit 0, valid `result.json`, proxy log shows CONNECT entries |
| SC-004: metadata block | `CONNECT 169.254.169.254:80` to proxy | `403 Forbidden`, `blocked_by_proxy`, no upstream connection |
| SC-005: port block | `CONNECT example.com:8080` to proxy | `403 Forbidden`, `blocked_port` |
| SC-006: fail-closed (proxy stopped) | Runner with unreachable proxy URL | Exit `2`, `proxy_unavailable` |
| SC-007: fail-closed (bad URL) | Runner with `F6_EGRESS_PROXY=not-a-url` | Exit `2`, `invalid_proxy_config` |
| SC-008: no Feature 1 regression | `docker compose up` after additive changes | All Feature 1 services healthy, `upm_network` unaffected |
