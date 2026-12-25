# F6 Spec 03 — Gate C Verification Evidence

**Date**: 2026-12-04  
**Branch**: `feature/UI-testing`  
**Status**: Gate C verified — all SC-001 through SC-008 passed.

---

## Build Summary

| Image | Tag | Build result |
|---|---|---|
| `atdg-f6-proxy` | `1` | ✅ built from `Ai_project/f6_egress_proxy/Dockerfile` |
| `atdg-f6-runner` | `1` | ✅ rebuilt with Spec 03 additive runner.py changes |

---

## SC-001: Docker Networks Defined with Correct Flags and Labels

**Commands:**
```
docker network inspect f6_runner
docker network inspect f6_control
```

**Output:**
```json
{
  "Name": "f6_runner",
  "Internal": false,
  "Labels": { "atdg.f6": "1" }
}
{
  "Name": "f6_control",
  "Internal": true,
  "Labels": { "atdg.f6": "1" }
}
```

**Result: ✅ PASS**  
`f6_runner` has `Internal: false` and label `atdg.f6=1`.  
`f6_control` has `Internal: true` and label `atdg.f6=1`.

---

## SC-002: f6_egress_proxy Label, Network Attachment, Healthcheck

**Command:**
```
docker inspect f6_egress_proxy
docker exec f6_egress_proxy python -c "import socket; s=socket.create_connection(('localhost',3128),timeout=2); s.close(); print('proxy ok')"
```

**Output:**
```json
{
  "Name": "/f6_egress_proxy",
  "User": "proxyuser",
  "Labels": { "atdg.f6": "1" },
  "Networks": ["f6_runner"],
  "Status": "running"
}
proxy ok
```

**Result: ✅ PASS**  
Label `atdg.f6=1` present. Network: `f6_runner` only (no `upm_network`, no `f6_control`). Non-root user `proxyuser`. Healthcheck passed.

---

## SC-003: Proxied Smoke Run — Runner Exit 0, Proxy ALLOW Log Entries

**Command:**
```
docker run --rm \
  --network f6_runner \
  --read-only --tmpfs /tmp:rw,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 1g --cpus 1 --shm-size 512m \
  --mount type=volume,source=f6-runner-out,target=/out \
  -e F6_RUN_SPEC_B64="eyJzY2hlbWEiOjEsInJ1bl9pZCI6InNjMDAzLTAxIiwibW9kZSI6InNtb2tlIiwidGFyZ2V0X3VybCI6Imh0dHBzOi8vZXhhbXBsZS5jb20iLCJjcmF3bF9kZXB0aCI6MCwibWF4X3BhZ2VzIjoxfQ==" \
  -e F6_EGRESS_PROXY=http://f6_egress_proxy:3128 \
  atdg-f6-runner:1
```
**Exit code: `0`**

**result.json (abbreviated):**
```json
{
  "schema": 1,
  "mode": "smoke",
  "blocked": false,
  "error": null,
  "started_at": "2026-12-04T14:22:39Z",
  "finished_at": "2026-12-04T14:22:57Z",
  "pages": [
    {
      "url": "https://example.com",
      "viewport": "desktop",
      "http_status": 200,
      "checks": [
        {"name": "page_loads", "status": "passed"},
        {"name": "not_blank", "status": "passed"},
        {"name": "title_present", "status": "passed"},
        {"name": "no_js_errors", "status": "passed"},
        {"name": "no_failed_requests", "status": "passed"},
        {"name": "no_broken_images", "status": "passed"},
        {"name": "no_horizontal_overflow", "status": "passed"},
        {"name": "broken_links", "status": "passed"}
      ]
    },
    {
      "url": "https://example.com",
      "viewport": "mobile",
      "http_status": 200,
      "checks": ["... all 8 passed ..."]
    }
  ]
}
```

**Proxy access log (docker logs f6_egress_proxy):**
```
ALLOW example.com:443 2606:4700:10::6814:179a,172.66.147.243,2606:4700:10::ac42:93f3,104.20.23.154 -
ALLOW example.com:443 2606:4700:10::6814:179a,172.66.147.243,2606:4700:10::ac42:93f3,104.20.23.154 -
```
(Two ALLOW entries: one per viewport context, desktop then mobile.)

**Result: ✅ PASS**  
Exit 0, schema-1 result.json, `error=null`, all 8 checks passed on both viewports. Proxy log confirms CONNECT tunnels routed through proxy.

---

## SC-004: Proxy Blocks Blocked IP Ranges

**Raw TCP exchange — metadata IP:**
```
Request:  CONNECT 169.254.169.254:80 HTTP/1.1\r\nHost: 169.254.169.254:80\r\n\r\n
Response: HTTP/1.1 403 Forbidden
          Content-Type: application/json
          {"error": {"code": "blocked_by_proxy",
                     "message": "Hostname '169.254.169.254' resolved to a blocked address (169.254.169.254).",
                     "reason": "blocked_address"}}
```

**Other blocked ranges tested:**
```
127.0.0.1:443   => HTTP/1.1 403 Forbidden  (loopback)
10.0.0.1:443    => HTTP/1.1 403 Forbidden  (private Class A)
172.16.0.1:443  => HTTP/1.1 403 Forbidden  (private Class B)
192.168.1.1:80  => HTTP/1.1 403 Forbidden  (private Class C)
```

**Result: ✅ PASS**  
All blocked-range CONNECT requests return 403 with `reason=blocked_address`. No upstream TCP connection opened.

---

## SC-005: Proxy Blocks Non-Permitted Port

**Raw TCP exchange:**
```
Request:  CONNECT example.com:8080 HTTP/1.1\r\nHost: example.com:8080\r\n\r\n
Response: HTTP/1.1 403 Forbidden
          Content-Type: application/json
          {"error": {"code": "blocked_by_proxy",
                     "message": "Port 8080 is not permitted; only 80 and 443 are allowed.",
                     "reason": "blocked_port"}}
```

**Proxy access log:**
```
BLOCK example.com:8080 - blocked_port
```
(`-` for resolved_addresses confirms DNS was NOT attempted.)

**Result: ✅ PASS**  
403 with `reason=blocked_port`. No DNS resolution for `example.com` was performed.

---

## SC-006: Runner Fail-Closed — Proxy Unreachable

**Command:**
```
docker run --rm --network f6_runner ... \
  -e F6_EGRESS_PROXY=http://10.0.0.1:3128 \
  atdg-f6-runner:1
```
**Exit code: `2`**  
**Stderr:** `F6_EGRESS_PROXY is unreachable at 10.0.0.1:3128: timed out`

**result.json error field:**
```json
{
  "code": "proxy_unavailable",
  "message": "F6_EGRESS_PROXY is unreachable at 10.0.0.1:3128: timed out",
  "details": {"code": "proxy_unavailable", "host": "10.0.0.1", "port": 3128}
}
```

**Result: ✅ PASS**  
Exit 2, `error.code=proxy_unavailable`. No browser was launched (runner exits in proxy validation block before `sync_playwright()`).

---

## SC-007: Runner Fail-Closed — Invalid Proxy URL

**Command:**
```
docker run --rm --network f6_runner ... \
  -e F6_EGRESS_PROXY=not-a-url \
  atdg-f6-runner:1
```
**Exit code: `2`**  
**Stderr:** `F6_EGRESS_PROXY scheme must be 'http', got ''.`

**result.json error field:**
```json
{
  "code": "invalid_proxy_config",
  "message": "F6_EGRESS_PROXY scheme must be 'http', got ''.",
  "details": {"code": "invalid_proxy_config", "field": "scheme"}
}
```

**Result: ✅ PASS**  
Exit 2, `error.code=invalid_proxy_config`. No browser launched.

---

## SC-008: Feature 1 Non-Regression, Additive Compose Diff

**docker compose config:** exits 0.

**Additive diff check:**
```
git diff HEAD -- Ai_project/frontend_runner/guard.py Ai_project/frontend_runner/modes/smoke.py
```
Output: (empty — no changes to either file.)

**Compose services on upm_network:** `ai_web`, `celery_worker`, `testgen_sandbox_worker`, `redis`, `mongodb`, `api_gateway`, `web`, `notification_service`, `notification_worker`, `notification_redis`, `shared_redis`, `upm_celery_worker` — all still declared on `upm_network` only.

**f6_egress_proxy** declared on `f6_runner` only — no `upm_network` attachment.

**Result: ✅ PASS**

---

## Unit Test Results (test_proxy.py)

```
pytest Ai_project/core_ai/tests/frontend_testing/test_proxy.py -v

platform win32 -- Python 3.13.0, pytest-9.1.1
collected 64 items

TestBlockedRangesParity::test_parity_with_guard            PASSED
TestBlockedRangesParity::test_count_is_16                  PASSED
TestParseConnectLine::test_valid_connect_http11             PASSED
TestParseConnectLine::test_valid_connect_http10             PASSED
TestParseConnectLine::test_valid_connect_uppercase          PASSED
TestParseConnectLine::test_non_connect_method_raises_non_connect PASSED
TestParseConnectLine::test_post_method_raises_non_connect   PASSED
TestParseConnectLine::test_missing_port_raises_invalid      PASSED
TestParseConnectLine::test_non_integer_port_raises_invalid  PASSED
TestParseConnectLine::test_empty_line_raises_invalid        PASSED
TestParseConnectLine::test_ipv6_literal                     PASSED
TestParseConnectLine::test_ipv6_literal_443                 PASSED
TestIsBlockedIp::test_loopback_127                          PASSED
TestIsBlockedIp::test_loopback_127_255                      PASSED
TestIsBlockedIp::test_private_10                            PASSED
TestIsBlockedIp::test_private_172_16                        PASSED
TestIsBlockedIp::test_private_172_31                        PASSED
TestIsBlockedIp::test_private_192_168                       PASSED
TestIsBlockedIp::test_link_local_169_254                    PASSED
TestIsBlockedIp::test_link_local_169_254_other              PASSED
TestIsBlockedIp::test_cgnat_100_64                          PASSED
TestIsBlockedIp::test_multicast_224                         PASSED
TestIsBlockedIp::test_reserved_240                          PASSED
TestIsBlockedIp::test_broadcast                             PASSED
TestIsBlockedIp::test_unspecified                           PASSED
TestIsBlockedIp::test_ipv6_loopback                         PASSED
TestIsBlockedIp::test_ipv6_link_local                       PASSED
TestIsBlockedIp::test_ipv6_unique_local                     PASSED
TestIsBlockedIp::test_ipv6_multicast                        PASSED
TestIsBlockedIp::test_ipv6_unspecified                      PASSED
TestIsBlockedIp::test_public_ipv4_allowed                   PASSED
TestIsBlockedIp::test_public_ipv4_cloudflare                PASSED
TestIsBlockedIp::test_public_ipv4_google_dns                PASSED
TestIsBlockedIp::test_unparseable_string_is_blocked         PASSED
TestPortCheck::test_port_80_is_in_allowed                   PASSED
TestPortCheck::test_port_443_is_in_allowed                  PASSED
TestPortCheck::test_port_8080_not_in_allowed                PASSED
TestPortCheck::test_port_22_not_in_allowed                  PASSED
TestPortCheck::test_port_0_not_in_allowed                   PASSED
TestPortCheck::test_port_65535_not_in_allowed               PASSED
TestPortCheck::test_blocked_port_json_contains_reason       PASSED
TestDnsFailure::test_resolution_failed_reason               PASSED
TestMixedAddressSet::test_one_blocked_one_public_is_blocked PASSED
TestMixedAddressSet::test_all_public_is_allowed             PASSED
TestLiteralConnectTargets::test_ipv4_private_literal_is_blocked PASSED
TestLiteralConnectTargets::test_ipv6_loopback_literal_is_blocked PASSED
TestLiteralConnectTargets::test_public_ipv4_literal_is_allowed  PASSED
TestLiteralConnectTargets::test_ipv6_literal_parse          PASSED
TestJson403Format::test_response_starts_with_403            PASSED
TestJson403Format::test_response_has_json_content_type      PASSED
TestJson403Format::test_response_body_is_valid_json         PASSED
TestJson403Format::test_405_response                        PASSED
TestValidateProxyConfig::test_valid_http_with_port          PASSED
TestValidateProxyConfig::test_valid_http_no_port_defaults_to_80 PASSED
TestValidateProxyConfig::test_https_scheme_raises           PASSED
TestValidateProxyConfig::test_not_a_url_raises              PASSED
TestValidateProxyConfig::test_url_with_credentials_raises   PASSED
TestValidateProxyConfig::test_empty_string_note             PASSED
TestCheckProxyReachability::test_success_does_not_raise     PASSED
TestCheckProxyReachability::test_connection_refused_raises_proxy_unavailable PASSED
TestCheckProxyReachability::test_timeout_raises_proxy_unavailable PASSED
TestCheckProxyReachability::test_oserror_raises_proxy_unavailable PASSED
test_runner_no_proxy_behaves_like_spec02                    PASSED
test_runner_unreachable_proxy_exits_2                       PASSED

64 passed, 2 warnings in 0.32s
```

---

## Boundary Test Results (test_boundaries.py)

```
pytest Ai_project/core_ai/tests/frontend_testing/test_boundaries.py -v

collected 5 items

test_f6_imports_only_allowed_modules                        PASSED
test_f6_seam_module_imports_only_allowed                    PASSED
test_only_f6_entry_files_import_f6_package                  PASSED
test_runner_spec03_adds_no_feature1_imports                 PASSED
test_proxy_uses_stdlib_only                                 PASSED

5 passed in 0.44s
```

---

## Isolation Model Notes

Three-layer isolation is confirmed operative:

| Layer | Evidence |
|---|---|
| L1 — Network topology | `docker network inspect` shows `f6_runner` Internal:false, `f6_control` Internal:true; `f6_egress_proxy` on `f6_runner` only; no runner container has `upm_network` attachment |
| L2 — Runner guard | `guard.py` unchanged (empty git diff). Guard blocks private/metadata URLs before browser opens any TCP connection. |
| L3 — Proxy ACL | SC-004 and SC-005 confirm 403 on all blocked ranges and non-permitted ports. `blocked_port` BLOCK log shows no DNS resolution for port-blocked requests. |

**Documented limitation (OQ-5):** Host-level iptables absolute bypass prevention is not available on Docker Desktop. The three software layers above are the approved isolation boundary for this spec. This limitation is documented in `spec.md §3 OQ-5`, `plan.md §Security Layers`, and `contracts/proxy-contract.md §Isolation Model`.

---

## Implementation Notes

**proxy.py at browser.launch():** `runner.py` passes `proxy=proxy_config` to `browser.chromium.launch()` rather than to individual `browser.new_context()` calls, because `smoke.py` must not be modified (Charter §4). Setting proxy at launch level applies it to all contexts created from that browser instance — identical effect to setting it on each `new_context()`. Playwright documentation confirms: "If proxy is specified at the launch level, it applies to all pages and contexts." Both desktop and mobile viewport contexts in `run_smoke()` are therefore covered. `smoke.py` is verified unchanged (empty git diff).

---

## git diff --stat (Spec 03 files only)

```
Ai_project/Ai_project/settings.py                                  |  14 +
Ai_project/core_ai/tests/frontend_testing/test_boundaries.py       | 147 +++ (includes Spec 01/02 + Spec 03 additions)
Ai_project/core_ai/tests/frontend_testing/test_proxy.py            | 415 ++++
Ai_project/f6_egress_proxy/Dockerfile                              |  23 +
Ai_project/f6_egress_proxy/__init__.py                             |   1 +
Ai_project/f6_egress_proxy/config.py                               |  39 +
Ai_project/f6_egress_proxy/proxy.py                                | 345 ++++
Ai_project/f6_egress_proxy/requirements.txt                        |   3 +
Ai_project/frontend_runner/runner.py                               | +70 (additive only; guard.py and smoke.py: 0 changes)
docker-compose.yml                                                  |  41 + (additive; no existing line removed or reformatted)
specs/008-f6-03-egress-network/ (Gate B + Gate C artifacts)        | 1497 ++++
```

---

## Gate C Verdict: PASSED ✅

All eight success criteria (SC-001 through SC-008) pass with real Docker evidence.
All 64 unit tests and 5 boundary tests pass.
No Feature 1 file, no `guard.py`, no `smoke.py` was modified.
No existing `docker-compose.yml` or `settings.py` line was removed or reformatted.
