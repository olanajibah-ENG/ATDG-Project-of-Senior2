# F6 Spec 05 — Requirements Consistency Checklist

**Gate**: B — to be re-verified at Gate C with implementation evidence.
**Date**: 2026-12-06
**Branch**: `feature/UI-testing`

---

## Charter Compliance

| Check | Rule | Status |
|---|---|---|
| Spec folder name | `specs/010-f6-05-artifact-storage` per charter § 3 table | ✅ |
| GridFS collection `frontend_artifacts` | Charter § 4 | ✅ bucket-only; default `fs` never used (boundary test T025) |
| ID prefix `fa_` + 10 hex | Charter § 6 | ✅ existing `new_artifact_id()` reused |
| `upm_access.py` only F1 seam | Charter § 6 | ✅ no new seam imports needed (`get_mongo_db` already re-exported) |
| Error shape mirrored | Charter § 6 | ✅ `ApiError`/`artifacts_expired` helper |
| Repository pattern mirrored | Charter § 6 | ✅ `get/set_artifact_store()` + InMemory twin |
| Owner-only auth on GET artifact | Charter § 7 errata | ✅ stored `user_id`+`project_id`, 404 on mismatch |
| Fail closed 503 | Charter § 8 | ✅ mongo/gridfs down → 503 |
| No secrets persisted | Charter § 8 + OQ-10 | ✅ sanitization FR-014 |
| No `start_cmd`/arbitrary exec | Charter § 1 | ✅ N/A — read-only artifact path |
| No mocks in product code | Charter § 1 | ✅ InMemory store test-only |
| Feature 1 files untouched | Charter § 4 | ✅ `services/test_generation/**`, `models/testgen.py`, `UPM_Project/`, Redis DB 0, `fs` bucket — all excluded |
| `frontend_runner/**`, `f6_egress_proxy`, Spec 03/04 topology frozen | Owner constraint | ✅ out of scope § 2 |
| Shared-file edits additive-only, F6-marked | Charter § 5 | ✅ planned additive blocks only; `urls.py`/`settings.py`/`docker-compose.yml` expected unchanged |
| Spec 04 lifecycle is source of truth for cleanup | Owner constraint | ✅ archive inserted inside existing wait→finally window; `finally` order unchanged (FR-004) |

## OQ Resolution Coverage

| OQ | Resolution encoded in | Tasks |
|---|---|---|
| OQ-1 no list endpoint | spec § 3, contracts | — (no route added) |
| OQ-2/3 persist result+shots+traces, metadata schema, no meta collection | spec § 3, data-model § 2–3 | T006, T007, T013 |
| OQ-4 idempotent ingestion | spec § 3, plan § Idempotency | T006, T023 |
| OQ-5/7 flag + 410 only, purge deferred | spec § 3, FR-030/FR-032 | T016–T018, T030 |
| OQ-6/8 caps + drop policy + priority | spec § 3/§ 5, data-model § 5 | T005, T013 |
| OQ-9 disposition/headers | spec § 3, contract | T019 |
| OQ-10 sanitization | spec § 3, data-model § 6 | T004 |

## Requirement → Task traceability (spot check)

| FR | Tasks |
|---|---|
| FR-001–004 (`out_files`, archive) | T009–T011, T022 |
| FR-010–018 (store, policy, caps, idempotency, audit) | T001–T008, T021 |
| FR-020–022 (task wiring, atomic update, partial) | T012–T015, T023 |
| FR-030–034 (API, headers, 410, serializers) | T016–T020, T024 |
| FR-040–042 (isolation, additive settings, memory) | T025, T031 |

## Open risks carried into Gate C

- `frontend_audit` has no existing writer — `artifacts.py` adds a minimal
  `insert_one` for `artifact_dropped`; verified no Spec 01 helper exists.
- `get_archive("/out")` member-name prefix normalization — verify empirically.
- `result.json` 50 MB-cap exemption edge (spec § 5) — implement as: result kept
  first regardless, still bounded by archival ceiling.
