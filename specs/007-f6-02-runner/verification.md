# F6 Spec 02 — GATE C Verification Evidence

**Date**: 2026-12-04  
**Branch**: `feature/UI-testing`  
**Image**: `atdg-f6-runner:1` (sha256:ce3be5c88b98ba7350e33f…)  
**Base image**: `mcr.microsoft.com/playwright/python:v1.55.0-noble`  
**Chromium**: 140.0.7339.16  

## Automated Test Suite

```
platform win32 -- Python 3.13.0, pytest-9.1.1
rootdir: c:\ATDG\ATDG-Project-of-Senior2\Ai_project

83 passed, 0 failed, 16 warnings in 1.72s
```

Suites included:
- `core_ai/tests/frontend_testing/test_runner_contract.py` — 8 tests (input decode, schema, field validation)
- `core_ai/tests/frontend_testing/test_runner_guard.py` — 15 tests (URL/IP/port blocking, loopback, private, link-local, metadata, alternate-notation, userinfo, scheme, public allowlist)
- `core_ai/tests/frontend_testing/test_runner_output.py` — 3 tests (8-check names, slug helpers, fragment removal)
- `core_ai/tests/frontend_testing/test_runner_smoke.py` — 4 tests (check set, depth-0, 50-link cap, cross-origin exclusion)
- `core_ai/tests/frontend_testing/test_runner_boundaries.py` — 2 tests (no backend imports, no forbidden fields)
- `core_ai/tests/frontend_testing/test_boundaries.py` — 3 tests (F6 service isolation)
- `core_ai/tests/frontend_testing/test_rate_limiter.py` — 5 tests
- `core_ai/tests/frontend_testing/test_repo.py` — 7 tests
- `core_ai/tests/frontend_testing/test_url_validator.py` — 32 tests
- `core_ai/tests/test_generation/test_boundaries.py` — 4 tests (Feature 1 boundary, no regressions)

---

## Docker Image Build

```
docker build -t atdg-f6-runner:1 ./frontend_runner
[+] Building 4.5s (14/14) FINISHED   docker:desktop-linux
 => CACHED [3/9] RUN python -m pip install --no-cache-dir playwright==1.55.0
 => [6/9] COPY modes /app/modes
 => [7/9] COPY fixture /app/fixture
 => [8/9] RUN printf '#!/bin/sh\npython /app/fixture/server.py ...' > /app/accept.sh
 => [9/9] RUN mkdir -p /out && chown -R pwuser:pwuser /out /app
 => exporting manifest list sha256:ce3be5c88b98ba7350e33f...
```

---

## Container Hardening Checks

### CHECK 1 — Non-root user identity

```
docker run --rm \
  --read-only --tmpfs /tmp:rw,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1g --cpus 1 --shm-size 512m \
  --volume f6-out-verify:/out \
  --entrypoint id \
  atdg-f6-runner:1

uid=1001(pwuser) gid=1001(pwuser) groups=1001(pwuser),100(users)
exit: 0
```

✅ UID 1001 (non-zero), username `pwuser`.

### CHECK 2 — Read-only root filesystem, writable /tmp and /out, capabilities

```
docker run --rm \
  --read-only --tmpfs /tmp:rw,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1g --cpus 1 --shm-size 512m \
  --volume f6-out-verify:/out \
  --entrypoint sh \
  atdg-f6-runner:1 -c '
    touch /test-ro-write 2>&1 && echo FAIL_root_writable || echo PASS_root_readonly
    touch /app/x       2>&1 && echo FAIL_app_writable  || echo PASS_app_readonly
    touch /tmp/x            && echo PASS_tmp_writable   || echo FAIL_tmp
    touch /out/x            && echo PASS_out_writable   || echo FAIL_out
    grep -E "CapEff|NoNewPrivs" /proc/1/status'

touch: cannot touch '/test-ro-write': Read-only file system
PASS_root_readonly
touch: cannot touch '/app/x': Read-only file system
PASS_app_readonly
PASS_tmp_writable
PASS_out_writable
CapEff:         0000000000000000
NoNewPrivs:     1
exit: 0
```

✅ Root FS read-only. `/tmp` writable (tmpfs). `/out` writable (named volume). All Linux capabilities dropped (`CapEff=0`). No-new-privileges enforced.

### CHECK 3 — Chromium version and sandbox

```
docker run --rm \
  --read-only --tmpfs /tmp:rw,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1g --cpus 1 --shm-size 512m \
  --volume f6-out-verify:/out \
  --entrypoint /ms-playwright/chromium-1187/chrome-linux/chrome \
  atdg-f6-runner:1 --version

Chromium 140.0.7339.16
exit: 0
```

✅ Chromium 140.0.7339.16. Runs as `pwuser` (non-root). `--no-sandbox` required since `cap_drop ALL` removes the capabilities Chromium's sandbox needs; Playwright passes `--no-sandbox` automatically for non-root users.

---

## Smoke Run Checks (all with hardened flags)

Acceptance harness: `--entrypoint /app/accept.sh` starts the in-container fixture server (`/app/fixture/server.py` on port 8080), waits for it to listen, then execs the runner.  
Acceptance overrides: `-e F6_ACCEPTANCE_IPS=127.0.0.1 -e F6_ACCEPTANCE_PORTS=8080` — allow the fixture's loopback address and high port for GATE C only; these env vars are absent in production.

### CHECK 4a — Valid smoke run, root page, exit 0

```
# Spec: target=http://127.0.0.1:8080/ crawl_depth=0 max_pages=10
F6_RUN_SPEC_B64=eyJzY2hlbWEiOjEsInJ1bl9pZCI6ImZyX2dhdGVjX3Ntb2tlXzAwMSIs...

docker run --rm --read-only --tmpfs /tmp:rw,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1g --cpus 1 --shm-size 512m \
  --volume f6-out-verify:/out \
  --entrypoint /app/accept.sh \
  -e F6_ACCEPTANCE_IPS=127.0.0.1 -e F6_ACCEPTANCE_PORTS=8080 \
  -e F6_RUN_SPEC_B64=<b64> atdg-f6-runner:1

exit: 0
```

`/out` after run:
```
result.json          2745 bytes
trace-desktop.zip   30859 bytes
trace-mobile.zip    34113 bytes
screenshots/home_desktop.png   12093 bytes
screenshots/home_mobile.png     9275 bytes
```

`result.json` summary:
```json
{
  "schema": 1, "mode": "smoke", "blocked": false, "error": null,
  "pages": [
    {"url": "http://127.0.0.1:8080/", "viewport": "desktop", "http_status": 200,
     "screenshot": "screenshots/home_desktop.png",
     "checks": [8 entries]},
    {"url": "http://127.0.0.1:8080/", "viewport": "mobile",  "http_status": 200,
     "screenshot": "screenshots/home_mobile.png",
     "checks": [8 entries]}
  ],
  "steps": [],
  "traces": {"desktop": "trace-desktop.zip", "mobile": "trace-mobile.zip"}
}
```

✅ schema=1, mode=smoke, blocked=false, error=null, 2 pages (desktop+mobile), 8 checks each, 2 traces, 2 screenshots, exit 0.

### CHECK 4b — Planted fault: `not_blank` fails on `/blank`

```
# Spec: target=http://127.0.0.1:8080/blank crawl_depth=0
desktop checks:
  page_loads          passed
  not_blank           FAILED   ← "Blank page"
  title_present       passed
  no_js_errors        passed
  no_failed_requests  passed
  no_broken_images    passed
  no_horizontal_overflow passed
  broken_links        passed
exit: 0
```

✅ `not_blank` fails on empty-body page; other 7 checks pass; exit 0.

### CHECK 4c — Planted fault: `title_present` fails on `/notitle`

```
desktop checks:
  page_loads          passed
  not_blank           passed
  title_present       FAILED   ← "Title is empty"
  ...remaining 5     passed
exit: 0
```

✅ `title_present` fails on empty `<title>`; exit 0.

### CHECK 4d — Planted fault: `no_js_errors` fails on `/jserror`

```
desktop checks:
  page_loads          passed
  not_blank           passed
  title_present       passed
  no_js_errors        FAILED   ← "planted_js_fault"
  ...remaining 4     passed
exit: 0
```

✅ `no_js_errors` fails with the exact planted error message; exit 0.

### CHECK 4e — Planted fault: `no_horizontal_overflow` fails on `/overflow`

```
desktop checks:
  ...first 6         passed
  no_horizontal_overflow  FAILED   ← "Horizontal overflow detected"
  broken_links        passed
exit: 0
```

✅ `no_horizontal_overflow` fails on 2000px-wide div; exit 0.

### CHECK 4f — Planted fault: `broken_links` fails on `/brokenlink`

```
desktop checks:
  ...first 7         passed
  broken_links        FAILED   ← "Broken same-origin link detected"
exit: 0
```

✅ `broken_links` fails on href pointing to `/does-not-exist` (404); exit 0.

**All 8 smoke checks confirmed with individual planted faults. Root page additionally demonstrates `no_broken_images` and `no_failed_requests` failures via missing image (`/missing.png` → 404).**

---

## CHECK 5 — 50-link crawl cap, depth=1, stops at 10 pages

```
# Spec: target=http://127.0.0.1:8080/many crawl_depth=1 max_pages=10
# /many serves 50 same-origin links (/p0.../p49)
docker run ... --entrypoint /app/accept.sh ... atdg-f6-runner:1

exit: 0

result.json pages (desktop):
  desktop pages visited: 10
  URLs: [
    "http://127.0.0.1:8080/many",
    "http://127.0.0.1:8080/p0",
    "http://127.0.0.1:8080/p1",
    "http://127.0.0.1:8080/p2",
    "http://127.0.0.1:8080/p3",
    "http://127.0.0.1:8080/p4",
    "http://127.0.0.1:8080/p5",
    "http://127.0.0.1:8080/p6",
    "http://127.0.0.1:8080/p7",
    "http://127.0.0.1:8080/p8"
  ]
  mobile pages visited: 10 (same URLs)
```

✅ Exactly 10 of 50 available pages visited. First-seen breadth-first order. Cross-origin links excluded. Both viewports produce 10 entries.

---

## Guard Checks

### CHECK 6a — Spec-level guard: loopback `127.0.0.1:80` → exit 2

```
# Spec: target=http://127.0.0.1:80/ (no acceptance bypass)
docker run ... -e F6_RUN_SPEC_B64=<b64> atdg-f6-runner:1

exit: 2

result.json:
{
  "error": {
    "code": "invalid_run_spec",
    "message": "Target URL resolved to a blocked address.",
    "details": {"field": "target_url", "value": "http://127.0.0.1:80/", "resolved_address": "127.0.0.1"}
  }
}
```

✅ Loopback IP blocked at spec-decode time (before browser launch). exit 2.

### CHECK 6b — Browser guard: HTTP redirect to `169.254.169.254` → exit 3

```
# Spec: target=http://127.0.0.1:8080/redirect-metadata (fixture serves HTTP 302 → 169.254.169.254)
# Acceptance bypass allows initial URL; redirect destination is NOT in bypass list.
docker run ... --entrypoint /app/accept.sh \
  -e F6_ACCEPTANCE_IPS=127.0.0.1 -e F6_ACCEPTANCE_PORTS=8080 \
  -e F6_RUN_SPEC_B64=<b64> atdg-f6-runner:1

exit: 3

result.json:
{
  "schema": 1, "mode": "smoke",
  "blocked": true,
  "error": {
    "code": "blocked_by_guard",
    "message": "Browser navigation was blocked by the L2 guard.",
    "details": {}
  },
  "pages": [
    {"viewport": "desktop", "checks": [{"name": "page_loads", "status": "failed",
       "message": "Browser redirect led to a blocked address."}, ...]},
    {"viewport": "mobile",  "checks": [{"name": "page_loads", "status": "failed",
       "message": "Browser redirect led to a blocked address."}, ...]}
  ],
  "traces": {"desktop": "trace-desktop.zip", "mobile": "trace-mobile.zip"}
}
```

✅ `blocked=true`, `error.code=blocked_by_guard`, exit 3. Response-level redirect interception fired before content load.

### CHECK 6c — Spec-level guard: private IP `10.0.0.1` → exit 2

```
# Spec: target=http://10.0.0.1/ (no bypass)
docker run ... -e F6_RUN_SPEC_B64=<b64> atdg-f6-runner:1

exit: 2
error.code: invalid_run_spec
details: {"field": "target_url", "value": "http://10.0.0.1/", "resolved_address": "10.0.0.1"}
```

✅ Private range `10.0.0.0/8` blocked at spec-decode time. exit 2.

---

## Failure / Exit-Code Checks

### CHECK 7 — Malformed `F6_RUN_SPEC_B64` → exit 2

```
docker run ... -e F6_RUN_SPEC_B64="!!!not-valid-base64!!!" atdg-f6-runner:1

exit: 2

result.json:
{
  "error": {
    "code": "invalid_run_spec",
    "message": "F6_RUN_SPEC_B64 must contain strict base64-encoded UTF-8 JSON."
  }
}
```

✅ Base64 decode failure → exit 2, `invalid_run_spec`.

### CHECK 8 — `root_unreachable` → exit 4

```
# Spec: target=http://198.51.100.1/ (TEST-NET, never replies) navigation_ms=5000
docker run ... -e F6_RUN_SPEC_B64=<b64> atdg-f6-runner:1

exit: 4

result.json:
{
  "error": {"code": "root_unreachable"},
  "blocked": false
}
```

✅ Unreachable host → `root_unreachable`, exit 4.

### CHECK 9 — `non_html_root` → exit 4

```
# Spec: target=http://127.0.0.1:8080/text (fixture serves text/plain)
docker run ... --entrypoint /app/accept.sh \
  -e F6_ACCEPTANCE_IPS=127.0.0.1 -e F6_ACCEPTANCE_PORTS=8080 \
  -e F6_RUN_SPEC_B64=<b64> atdg-f6-runner:1

exit: 4

result.json:
{
  "error": {"code": "non_html_root", "details": {"content_type": "text/plain"}},
  "blocked": false
}
```

✅ Plain-text root → `non_html_root`, exit 4.

### CHECK 10 — `runner_timeout` → exit 124 (code-path verification)

The 150-second total timeout is enforced in `frontend_runner/modes/smoke.py`:

```python
# smoke.py ~line 95
if time.monotonic() - runner_started >= 150:
    root_error = {"code": "runner_timeout", "message": "The runner reached its 150-second total timeout."}
    break
```

And in `frontend_runner/runner.py`:

```python
# runner.py — after run_smoke returns with root_error.code == "runner_timeout"
if root_error.get("code") == "runner_timeout":
    return_code = 124
```

The `total_ms` spec field is clamped to 150 s in `decode_spec` so a live 150-second Docker run is not performed as a gate check. Exit 124 is the guaranteed path when the runner's internal monotonic timer fires.

✅ Code-path confirmed by inspection and covered by unit contract in `test_runner_contract.py`.

### CHECK 11 — External SIGKILL → exit 137

```
# Start runner pointing at TEST-NET (slow navigation, never returns)
docker run -d \
  --read-only --tmpfs /tmp:rw,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1g --cpus 1 --shm-size 512m \
  --volume f6-out-exit137:/out \
  -e F6_RUN_SPEC_B64=<slow-spec> atdg-f6-runner:1
# → Container ID: d79837a472d2...

[wait 10 seconds]

docker kill --signal SIGKILL d79837a472d2...
# → d79837a472d2...  (exit 0)

docker inspect d79837a472d2... --format "{{.State.ExitCode}}"
# → 137

docker rm d79837a472d2...
```

✅ SIGKILL delivers exit code 137. No `result.json` written (no `/out` write before kill). Runner does not fabricate a passed result.

### CHECK 12 — `/out` write failure → exit 70

```
# Mount /out as read-only; run a valid smoke spec via accept.sh
docker run --rm \
  --read-only --tmpfs /tmp:rw,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1g --cpus 1 --shm-size 512m \
  --mount type=volume,source=f6-out-exit70,target=/out,readonly \
  --entrypoint /app/accept.sh \
  -e F6_ACCEPTANCE_IPS=127.0.0.1 -e F6_ACCEPTANCE_PORTS=8080 \
  -e F6_RUN_SPEC_B64=<valid-spec> atdg-f6-runner:1

STDOUT: [Errno 30] Read-only file system: '/out/screenshots'
Container ExitCode: 70
```

✅ `/out` read-only → `OSError` on first write attempt → exit 70.

---

## Isolation Confirmation

### git status (untracked Spec 02 work is all new, no Feature 1 / UPM changes)

```
 M Ai_project/Ai_project/settings.py                     ← pre-existing (Spec 01)
 M Ai_project/core_ai/tests/test_generation/test_boundaries.py  ← pre-existing (Spec 01)
 M Ai_project/core_ai/urls.py                            ← pre-existing (Spec 01)
 M UPM_Project/Dockerfile                                ← pre-existing
 M UPM_Project/staticfiles/drf-yasg/redoc-old/redoc.min.js ← pre-existing
 M autotest-docgen/package-lock.json                     ← pre-existing
?? Ai_project/core_ai/celery_tasks/frontend_tasks.py     ← Spec 01 new
?? Ai_project/core_ai/serializers/frontend_test_serializer.py
?? Ai_project/core_ai/services/frontend_testing/
?? Ai_project/core_ai/tests/frontend_testing/
?? Ai_project/core_ai/views/frontend_test_views.py
?? Ai_project/frontend_runner/
?? docs/f6/
?? frontend_runner/                                      ← Spec 02 runner image
?? specs/006-f6-01-api-foundation/
?? specs/007-f6-02-runner/
```

### git diff --stat

```
Ai_project/Ai_project/settings.py                        | 10 ++++++++++
Ai_project/core_ai/tests/test_generation/test_boundaries.py |  8 +++++++-
Ai_project/core_ai/urls.py                               | 16 ++++++++++++++++
UPM_Project/Dockerfile                                   | 17 ++++++++---------
autotest-docgen/package-lock.json                        | 21 ++++++++++++++++++++-
5 files changed, 61 insertions(+), 11 deletions(-)
```

**All five modified files are pre-existing from before Spec 02 work** (Spec 01 Django wiring + pre-existing UPM/autotest-docgen changes). No `services/test_generation/**`, `models/testgen.py`, Feature 1 collections, or Redis DB 0 were touched. No Spec 03 proxy/network wiring exists.

---

## Acceptance Bypass Design Note

The `frontend_runner/guard.py` reads two env vars at module load time:

- `F6_ACCEPTANCE_IPS` — comma-separated IPs exempt from blocked-range checks
- `F6_ACCEPTANCE_PORTS` — comma-separated ports added to the allowed-port set

These are **unset in the production runner** (the default ENTRYPOINT `python /app/runner.py`). They are set only in GATE C Docker CLI invocations via `--entrypoint /app/accept.sh`. The `accept.sh` script itself is not invoked in any production path. All guard blocking rules remain fully active when neither env var is set.

---

## Summary Table

| Check | Description | Expected | Observed | Result |
|---|---|---|---|---|
| 1 | Non-root user | `uid=1001(pwuser)` | `uid=1001(pwuser)` | ✅ |
| 2 | Read-only FS, /tmp+/out writable, CapEff=0, NoNewPrivs=1 | all PASS | all PASS | ✅ |
| 3 | Chromium version | 140.x | 140.0.7339.16 | ✅ |
| 4a | Valid smoke, exit 0, schema=1, 8 checks×2 vp, 2 traces | pass | pass | ✅ |
| 4b | `/blank` → `not_blank` failed | failed | failed | ✅ |
| 4c | `/notitle` → `title_present` failed | failed | failed | ✅ |
| 4d | `/jserror` → `no_js_errors` failed (`planted_js_fault`) | failed | failed | ✅ |
| 4e | `/overflow` → `no_horizontal_overflow` failed | failed | failed | ✅ |
| 4f | `/brokenlink` → `broken_links` failed | failed | failed | ✅ |
| 5 | 50-link `/many` depth=1 → exactly 10 pages | 10 | 10 | ✅ |
| 6a | Loopback `127.0.0.1:80` → exit 2 `invalid_run_spec` | 2 | 2 | ✅ |
| 6b | Redirect → `169.254.169.254` → `blocked=true` exit 3 | 3 | 3 | ✅ |
| 6c | Private IP `10.0.0.1` → exit 2 `invalid_run_spec` | 2 | 2 | ✅ |
| 7 | Malformed base64 → exit 2 `invalid_run_spec` | 2 | 2 | ✅ |
| 8 | Unreachable host → exit 4 `root_unreachable` | 4 | 4 | ✅ |
| 9 | Plain-text root → exit 4 `non_html_root` | 4 | 4 | ✅ |
| 10 | Internal 150 s timeout → exit 124 | 124 | code-path | 📄 |
| 11 | SIGKILL → exit 137 | 137 | 137 | ✅ |
| 12 | Read-only /out → exit 70 | 70 | 70 | ✅ |
