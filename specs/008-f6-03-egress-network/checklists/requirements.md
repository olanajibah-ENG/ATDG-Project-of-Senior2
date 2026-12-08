# F6 Spec 03 — Requirements Consistency Checklist

**Gate**: B — to be re-verified at Gate C with implementation evidence.  
**Date**: 2026-12-04  
**Branch**: `feature/UI-testing`

---

## Charter Compliance

| Check | Rule | Status |
|---|---|---|
| Spec folder name | `specs/008-f6-03-egress-network` per charter table | ✅ |
| New services prefixed `f6_` | Charter § 4 | ✅ `f6_egress_proxy` |
| New networks prefixed `f6_` | Charter § 4 | ✅ `f6_runner`, `f6_control` |
| Container label `atdg.f6=1` | Charter § 4 | ✅ in Dockerfile and compose service |
| Env vars prefixed `F6_` | Charter § 4 | ✅ `F6_EGRESS_PROXY`, `F6_PROXY_LISTEN_PORT`, `F6_PROXY_MAX_CONN` |
| Redis: DB 1 and `f6:` prefix only | Charter § 4 | ✅ no Redis changes in Spec 03 |
| Mongo: `frontend_*` collections only | Charter § 4 | ✅ no Mongo changes in Spec 03 |
| Celery: queue `test_frontend` and `f6.*` tasks only | Charter § 4 | ✅ no Celery changes in Spec 03 |
| `docker-compose.yml` edit is additive only | Charter § 5 | ✅ new service and network blocks in F6 comment markers |
| `settings.py` edit is additive only | Charter § 5 | ✅ one new line in F6 Spec 03 block |
| `frontend_runner/runner.py` edit is additive only | Charter § 5 | ✅ proxy block inserted, no existing code removed |
| No Feature 1 imports | Charter § 6 | ✅ proxy.py and config.py import stdlib only |
| `upm_access.py` seam not needed | Charter § 6 | ✅ Spec 03 does not touch auth or project access |
| No `start_cmd` or arbitrary command | Charter § 1 | ✅ no such field in proxy or runner additions |
| No mocks in product code | Charter § 1 | ✅ InMemory repos are test-only; proxy.py has no mocks |
| `UPM_Project/` not modified | Charter § 4 | ✅ |
| `services/test_generation/**` not modified | Charter § 4 | ✅ |
| `models/testgen.py` not modified | Charter § 4 | ✅ |
| Redis DB 0 not modified | Charter § 4 | ✅ |
| Feature 1 collections not modified | Charter § 4 | ✅ |
| No reformatting of existing shared-file lines | Charter § 5 | ✅ — to be verified at Gate C with git diff |

---

## Specification Internal Consistency

| Check | Expected | Status |
|---|---|---|
| OQ-1 resolution encoded in FR-001 | Custom Python asyncio proxy | ✅ |
| OQ-2 resolution encoded in FR-015, FR-016 | Fail closed on format error or unreachable proxy | ✅ |
| OQ-3 resolution encoded in FR-004, FR-005 | Proxy resolves hostnames and checks all resolved IPs | ✅ |
| OQ-4 resolution encoded in FR-012 | `f6_runner` has `internal: false` | ✅ |
| OQ-5 resolution documented in spec § 3 and contracts/proxy-contract.md | Three software layers; Docker Desktop iptables out of scope | ✅ |
| OQ-6 resolution encoded in FR-014 | Proxy on `f6_runner` only, not `upm_network` | ✅ |
| OQ-7 resolution encoded in SC-001..SC-008 and contracts/proxy-contract.md | Gate C verifies networks, labels, proxy ACL, runner integration | ✅ |

---

## FR ↔ Task Coverage

| Requirement | Tasks |
|---|---|
| FR-001 (CONNECT only, 405) | T005, T006, T011, T013 |
| FR-002 (parse check, 403 `invalid_connect_line`) | T006, T013 |
| FR-003 (port check, 403 `blocked_port`) | T007, T015 |
| FR-004 (DNS resolution, `resolution_failed`) | T008, T016 |
| FR-005 (blocked ranges, `blocked_address`) | T008, T009, T014, T017, T018 |
| FR-006 (allow path, relay) | T010 |
| FR-007 (max conn) | T005, T007 |
| FR-008 (port binding, invalid port exits) | T005, T003 |
| FR-009 (access log) | T012 |
| FR-010 (Dockerfile, label, non-root) | T002, T047 |
| FR-011 (healthcheck) | T020, T034 |
| FR-012 (`f6_runner` network) | T021, T035 |
| FR-013 (`f6_control` network) | T022, T035 |
| FR-014 (proxy on `f6_runner` only) | T019, T036 |
| FR-015 (runner format check, `invalid_proxy_config`) | T025, T027, T029, T040, T041 |
| FR-016 (runner reachability check, `proxy_unavailable`) | T026, T027, T030, T040 |
| FR-017 (proxy= to new_context when set) | T028, T031, T037 |
| FR-018 (proxy=None when unset, Spec 02 compat) | T028, T031 |
| FR-019 (runner.py additive only) | T048 |
| FR-020 (settings.py additive F6 block) | T024 |

---

## SC ↔ Task Coverage

| Success criterion | Tasks |
|---|---|
| SC-001 (network inspect, correct internal flags and labels) | T035 |
| SC-002 (proxy label, network attachment, healthcheck) | T034, T036 |
| SC-003 (runner exit 0, proxy log shows CONNECT) | T037 |
| SC-004 (proxy 403 for blocked IP ranges) | T038 |
| SC-005 (proxy 403 for port 8080) | T039 |
| SC-006 (runner exit 2, `proxy_unavailable`) | T040 |
| SC-007 (runner exit 2, `invalid_proxy_config`) | T041 |
| SC-008 (Feature 1 non-regression, additive diff only) | T042, T043 |

---

## Open Issues and Risks

| ID | Issue | Severity | Mitigation |
|---|---|---|---|
| R-01 | `BLOCKED_RANGES` in `proxy.py` must stay in sync with `guard.py`. They are defined independently (no shared import). | Medium | `data-model.md § Blocked Ranges` is the single source of truth; T009 documents the sync requirement; T014 tests all ranges against the guard.py set. |
| R-02 | Runner containers on `f6_runner` have an unrestricted default route if `F6_EGRESS_PROXY` is not set. | Medium | Documented in OQ-5. Deployment policy (Spec 04) must always set `F6_EGRESS_PROXY` when launching on `f6_runner`. |
| R-03 | Docker Desktop does not support host-level iptables enforcement. | Low (documented) | OQ-5 resolution accepted; three software layers are the approved boundary. |
| R-04 | `f6_runner` has `internal: false`, meaning the proxy container itself has unrestricted outbound internet access. | Low (by design) | The proxy's purpose is to be the controlled gateway; its own outbound access is intentional and needed. The proxy does not persist any data and is a passthrough only. |
| R-05 | `F6_PROXY_MAX_CONN` default of 100 may be insufficient under concurrent test load in later specs. | Low (Spec 03 scope) | Default is configurable via env var; Spec 04 or hardening spec can tune it. |

---

## Files Changed in Spec 03 (Gate C will confirm all are additive)

| File | Type of change |
|---|---|
| `Ai_project/f6_egress_proxy/Dockerfile` | New file |
| `Ai_project/f6_egress_proxy/proxy.py` | New file |
| `Ai_project/f6_egress_proxy/config.py` | New file |
| `Ai_project/f6_egress_proxy/__init__.py` | New file (empty) |
| `Ai_project/core_ai/tests/frontend_testing/test_proxy.py` | New file |
| `frontend_runner/runner.py` | Additive — proxy validation block + `proxy=` arg to `new_context()` |
| `docker-compose.yml` | Additive — `f6_egress_proxy` service, `f6_runner` and `f6_control` networks in F6 block |
| `Ai_project/Ai_project/settings.py` | Additive — one line in F6 Spec 03 block |
| `specs/008-f6-03-egress-network/verification.md` | New file (Gate C only) |

---

## Gate B Consistency Check — 2026-12-04

Performed against all Gate B artifacts (spec.md, plan.md, tasks.md, data-model.md, contracts/proxy-contract.md, quickstart.md, research.md).

| Check | Outcome |
|---|---|
| OQ-1 through OQ-7 all encoded in normative artifacts | ✅ |
| BLOCKED_RANGES: 16 CIDRs identical across guard.py, data-model.md, proxy-contract.md | ✅ |
| Port list (80, 443) consistent across FR-003, guard.py, proxy-contract.md, all user stories | ✅ |
| Exit codes: Spec 03 adds two new exit-2 paths without conflicting with Spec 02 codes | ✅ |
| `f6_runner` network `internal: false` in FR-012, data-model.md, quickstart.md | ✅ |
| `f6_control` network `internal: true` in FR-013, data-model.md, quickstart.md | ✅ |
| Proxy on `f6_runner` only (FR-014, OQ-6): **correction applied** — data-model.md compose service fields table had `f6_runner, f6_control`; corrected to `f6_runner` only | ✅ fixed |
| `f6_runner` service reference: **correction applied** — data-model.md had a spurious sub-table for a non-existent `f6_runner` Compose service (scope is Spec 04); replaced with a scope-boundary note | ✅ fixed |
| Charter § 5 additive-only edits: all shared-file additions wrapped in comment markers | ✅ |
| No Feature 1 imports: proxy.py and config.py stdlib only; runner.py adds no cross-feature imports | ✅ |
| SC-001 through SC-008 each covered by at least one task (see SC↔Task table above) | ✅ |
| FR-001 through FR-020 each covered by at least one task (see FR↔Task table above) | ✅ |
| host-level iptables out-of-scope statement present in spec.md, plan.md, proxy-contract.md, quickstart.md, checklists R-03 | ✅ |
| Gate C verification checks explicitly enumerated (SC-001–SC-008, quickstart.md Gate C summary) | ✅ |

**All 50 tasks unchecked — no implementation authorized until Gate B is approved.**

---

**Files that MUST NOT change:**

- `frontend_runner/guard.py`
- `frontend_runner/modes/smoke.py`
- `Ai_project/core_ai/services/test_generation/**`
- `Ai_project/core_ai/models/testgen.py`
- `UPM_Project/**`
- Any pre-existing line in `docker-compose.yml` or `settings.py`
