# F5 Q2 — Implementation Tasks

**Status** · Approved / Ready for implementation

Implementation and automated acceptance verification are complete. Postman verification remains manual.

## Policy management

- [x] **T01 — Add MySQL policy and audit migrations.** MySQL 8.0.45 accepted the migration, rejected duplicate user, role, and global daily scopes, and rolled back create, update, and disable when audit writes failed.
- [x] **T02 — Add the UPM admin routes.** Depends on T01. Done when permission tests cover all verbs, validation rejects nonexistent users or roles and service IDs in those scopes, and tests cover the configurable request maximum and soft disable.
- [x] **T03 — Resolve effective policies and invalidate the cache.** Depends on T01–T02. Live MySQL and Redis verified read-only policy access and invalidation of a cached policy and a cached miss after UPM committed. Automated tests cover precedence, no merge, the 60-second TTL fallback, and an in-flight fill racing with invalidation (AC6).

## Redis enforcement

- [x] **T04 — Implement and verify atomic Lua admission.** Parallel contenders for the last request yielded exactly one admission on live Redis. Owner isolation and rejection without counter or reservation changes passed for each dimension (AC2).
- [x] **T05 — Implement Lua settlement, refund, and expiration.** Depends on T04. Live Redis tests covered lower and higher actual usage, missing usage, zero usage, full refunds, and a settle–expire race with exactly one terminal transition (AC3–AC4).
- [x] **T10 — Add the reservation recovery sweeper.** Depends on T05. Live Redis tests verified recovery after the deadline, one refund under concurrent sweeps, preservation of settled and unexpired reservations, and no recreation of expired counters. The scheduler test verified dispatch every 30 seconds to the default AI worker queue (AC4, AC7).
- [x] **T06 — Verify UTC rollover.** Depends on T05 and T10. Frozen-clock tests on live Redis verified the 23:59 and 00:01 admissions, the prior day's TTL through at least midnight plus the recovery horizon, and settlement or refund against only the original window. After Redis expired the old keys, late and repeated operations left both windows unchanged. An admission that crossed midnight between the time read and Lua execution retried against the new day (AC7).

## Gateway integration

- [x] **T07 — Add the per-attempt reservation hook.** Depends on T03–T05. The provider client still owns retry and fallback. HTTP spies verified one reservation per dispatch, zero policy lookups and dispatches on local cache hits, full refund after provider failure, and settlement with actual usage after success. A live Redis integration test verified the counter and ledger outcomes across a failed primary and successful fallback.
- [x] **T08 — Handle refusals and infrastructure errors.** Depends on T07. Three focused tests verified synchronous 403 and terminal job polling with zero dispatches, preservation of the first provider error after a denied fallback, and fail-closed Redis outage handling with no refusal entry. Safe pre-dispatch failures retry after 2, 4, and 8 seconds before entering the job environment-error path (AC1, AC4–AC5).
- [x] **T09 — Run the regression suite and record acceptance evidence.** Depends on T01–T08 and T10. Evidence for the six source criteria and AC7 is recorded below. The full Linux regression passed 636 tests in the same scope as the 605-test Q1 baseline.

## Acceptance evidence

| Criterion | Verification |
|---|---|
| AC1 | `test_fifty_first_request_is_blocked_before_provider_dispatch` used live Redis and verified zero provider calls, a `quota_blocked` ledger entry, and unchanged counters at the 50-request limit. `test_initial_quota_refusal_blocks_job_and_returns_synchronous_403` verified the synchronous 403 and HTTP 200 job polling with terminal `blocked_quota`. |
| AC2 | `test_only_one_parallel_attempt_can_reserve_last_request` and `test_rejected_dimension_does_not_change_any_state` used live Redis to verify concurrent admission, owner isolation, and rejection without counter or reservation changes. |
| AC3 | `test_gateway_refunds_fallback_and_settles_actual_usage_on_redis` reconciled 4,600 reserved tokens with 3,553 actual tokens and verified ledger cache-read data. `test_settlement_charges_actual_usage_and_retains_missing_dimensions` covers usage above the estimate and missing or zero usage. |
| AC4 | The live Redis gateway test verified full refund followed by a fresh reservation. `test_fallback_quota_refusal_keeps_provider_error_without_blocking_job` verified one provider call and both ledger entries. `test_settle_and_expire_race_has_one_winner` and the sweeper tests verified abandoned-reservation recovery and concurrent cleanup. |
| AC5 | `test_redis_outage_fails_closed_and_exhausts_job_backoff` injected a Redis connection failure and verified zero provider calls, no ledger entry, retry delays of 2, 4, and 8 seconds, and a final `environment_error`. |
| AC6 | The four UPM API tests passed on SQLite and covered all admin verbs, audit, validation, and disable. An isolated live MySQL 8.0.45 and Redis smoke test verified UPM's after-commit generation change, read-only AI lookup, no merge, and refresh of both a cached policy and a cached miss. The TTL and in-flight fill tests used a simulated cache. |
| AC7 | `test_utc_rollover_preserves_original_window_until_its_counters_expire` and `test_admission_retries_if_redis_passes_midnight_after_window_read` ran on live Redis with a frozen clock. They verified old/new windows, counter retention, finalization before and after original keys expire, and the admission race at midnight. |

### Regression and environment

- **Linux Feature 1 and Q1** · 636 passed, eight warnings, zero failures or skips. The [Q1 Linux baseline](../007-ai-quota-gateway-ledger/t15-evidence.md) was 605 passed in the same collection scope. The planning boundary test passed on Linux, following a missing-fixture error in the earlier scoped Windows run.
- **Collection scope** · `core_ai/tests/test_generation`, `core_ai/tests/test_llm_client_ex.py`, `core_ai/tests/test_doc_semantic_analyzer.py`, and `core_ai/tests/test_behavior_analyzer.py`. Redis integration tests ran with `TEST_QUOTA_REDIS_URL=redis://shared_redis:6379/3` and isolated key prefixes.
- **Deployment** · The read-only account used for live verification was temporary. Configure the AI deployment with its own reader credentials as described in the [plan](plan.md).
- **Manual Postman** · Reserved for the project owner. No collection was executed.
