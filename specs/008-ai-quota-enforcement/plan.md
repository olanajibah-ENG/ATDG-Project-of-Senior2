# F5 Q2 — Implementation Plan

**Status** · Approved / Ready for implementation

Implement the [approved Q2 specification](spec.md) on top of the Q1 gateway and ledger. Use midnight UTC for the daily reset.

## 1. Policy administration and lookup

Add MySQL migrations for policies and audit history in UPM. Expose the four admin routes in the specification. Validate real users and roles, the singleton global scope, and the configurable request ceiling. Commit policy and audit writes in one transaction. Disable policies by ID while retaining their rows and history.

Give AI read-only access to the policy table. On a Redis cache miss, resolve the owner's effective policy from MySQL using trusted owner and role context. Cache positive and negative results for up to 60 seconds. After commit, UPM invalidates affected entries, including misses. Use a shared policy cache generation so a concurrent lookup cannot repopulate the namespace invalidated by an edit. Existing reservations remain bound to their original window.

Set `QUOTA_POLICY_DB_USER` and `QUOTA_POLICY_DB_PASSWORD` for the AI web service and worker using a dedicated MySQL account. Grant SELECT on `quota_policy` and read access to the role lookup columns in `core_upm_userprofile` (`user_id`, `role_id`) and `core_upm_role` (`role_id`, `role_type`). Both services use the same `QUOTA_POLICY_REDIS_URL`, which defaults to database 3 on shared Redis in Compose.

**Done when** · Admin routes and atomic audit writes pass verification, and policy lookup and invalidation satisfy AC6 (T01–T03).

## 2. Atomic counters and reservation recovery

Implement Redis Lua operations for reserve, settle, refund, and expire. Admission checks all three projected counters before mutating any of them. Use a reservation identifier and atomic terminal transitions to make duplicate completion and cleanup safe. Store the window date and provider deadline plus margin on the reservation. At midnight UTC, admission switches to the new day's keys. Retain the prior day's counters until at least midnight plus the recovery horizon (provider timeout plus margin). Use a deadline index and recovery task to refund abandoned pending reservations while the original counters exist. Expired window keys stay expired.

**Done when** · Atomic admission, settlement, refund, expiration, worker recovery, and UTC rollover pass Redis verification (T04–T06 and T10).

## 3. Provider and job integration

Add the gateway's `reserve_attempt` hook at the provider client's outbound HTTP boundary. The client owns the retry and fallback loop. Local response-cache hits bypass admission. Settle successful usage per dimension, keep the reserved amount for missing totals, and refund provider failures. Use Q1's provider-attempt observer for outcome accounting.

Map an initial quota refusal to `QuotaExceeded`, HTTP 403 for synchronous calls, and `blocked_quota` for jobs. For fallback refusal after a provider failure, stop the loop, preserve the existing caller-visible provider error, and record the refusal in the ledger and structured logs. Route pre-dispatch infrastructure errors through `GatewayUnavailable` and bounded job backoff, without a ledger entry for the failed admission.

**Done when** · Provider dispatch and job polling pass the refusal, fallback, and outage cases (T07–T08).

## 4. Verification and release gate

Verify admin authorization and transactional auditing. Exercise the Lua scripts on Redis with simultaneous reservations and check the provider boundary with a spy. Verify regression behavior across existing generation and repair entry points. Record evidence for the six criteria from §4.8 plus AC7 for midnight rollover. Carry the UTC reset format forward to Q3.

**Done when** · The existing Q1 and Feature 1 regressions are checked and AC1–AC7 have evidence (T09).

See the [implementation tasks](tasks.md), [data model](data-model.md), and [API routes](contracts/api.md).
