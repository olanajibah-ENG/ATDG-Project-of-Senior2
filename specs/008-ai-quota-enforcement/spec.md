# Feature Specification: F5 Q2 — Quota Policies and Atomic Enforcement

**Status** · Approved / Ready for implementation
**Depends on** · [F5 Q1 — AI Gateway and Usage Ledger](../007-ai-quota-gateway-ledger/spec.md)
**Source** · F5 AI Quota Full Specification, §§1.3, 4, 6, 9–11

## User scenarios

1. A UPM administrator creates, lists, changes, or disables a daily quota policy and can review the audit history.
2. A user starts a test-generation job. Each outbound model attempt must fit within that user's remaining daily request, input-token, and output-token limits. When a limit blocks an attempt, the job reports `blocked_quota` and keeps the results already produced.
3. Two workers attempt to use the same owner's last available request. Exactly one can reserve it and contact the provider.

## Functional requirements

- **FR-001** · Resolve the first active policy in this order: user, role, global. One effective policy supplies all three limits. Each null limit leaves that dimension unlimited, even when a lower-priority policy sets a limit for it. Limits are never merged across policies. Calls with no applicable policy pass through. Owner identity and roles come from trusted context. A job uses its persisted owner, and an unattributed service call uses the Q1 owner format `service:<name>` (for example, `service:documentation` or `service:conflict_detection`). Service owners are eligible for the global policy and pass through when no active global policy applies. A global policy supplies a separate allowance to each owner. This model does not enforce an account-wide OpenRouter cap.
- **FR-002** · Store policies and an audit trail in MySQL. Keep one daily policy per scope, including a single global policy. Audit each successful create, update, and disable with the actor, timestamp, and before and after values. Policy and audit changes commit together. Effective-policy cache invalidation makes changes visible to subsequent reservations while allowing admitted attempts to settle normally.
- **FR-003** · Validate `max_requests` against a configurable maximum of 50 by default, as specified for the project's provider setup. Reject values above the configured maximum with a field-level error. A zero limit blocks use of that dimension and a null limit leaves it uncapped.
- **FR-004** · Use Redis Lua to check and reserve three increments atomically immediately before each outbound provider attempt: one request, estimated input tokens, and the maximum output budget. Count usage per owner in a fixed daily window, including where a role or global policy supplies the limits. The provider client keeps ownership of the retry and fallback loop and calls a gateway reservation hook immediately before each outbound HTTP attempt. Local response-cache hits require no reservation.
- **FR-005** · A rejected reservation leaves all three counters unchanged. Append a `quota_blocked` ledger entry, skip the denied dispatch, and stop the retry or fallback loop. Raise `QuotaExceeded` to the caller if no provider attempt has been dispatched for the call. If a fallback reservation is denied, the caller-visible outcome remains the earlier provider outcome. Record the refusal through the `quota_blocked` ledger entry and structured logs. The job follows the existing provider-error path. Redis unavailability on the enforcement path raises `GatewayUnavailable` and blocks dispatch, with bounded backoff for background processing. A pre-dispatch infrastructure failure creates no usage ledger entry.
- **FR-006** · After success, keep the request charge and settle tokens to actual provider usage. Count cache-read tokens within input and record them separately in the ledger. Refund unused tokens and charge actual usage in full even when it exceeds the estimate. On provider failure, refund all three reserved increments and append a `provider_error` ledger entry. Every fallback or repair dispatch requires its own reservation. Settlement, refund, and expiration must be safe to repeat and must update the original daily window. Recover abandoned reservations after the provider timeout plus a margin. The reservation carries its original window date and expiry, computed when it is created. If that window's keys have expired, settlement and refund complete without recreating them.
- **FR-007** · Keep the Q1 gateway signature and ledger contract. Record actual usage when reported and preserve the distinction between absent usage and zero. When successful usage is missing for a dimension, retain that dimension's full reservation and write a null actual value in the ledger. Settle any dimension whose actual usage was reported. A synchronous quota refusal returns HTTP 403. An asynchronous test-generation job reports `blocked_quota` through job status polling. Surface gateway outages separately from a quota refusal, using the existing environment-error path for jobs.

## HTTP surface

The routes below use the existing UPM prefix for the policy operations defined in §6 of the source specification. The administrator role comes from UPM. UPM hosts policy routes and writes policies and audit entries to MySQL. AI owns enforcement, Redis counters, and the usage ledger. AI reads policy data directly from the shared MySQL database with read-only access on a cache miss. After committing a policy change, UPM invalidates the affected effective-policy entries in shared Redis, including cached misses. A short cache TTL, initially 60 seconds, bounds staleness if invalidation is missed. See [API routes](contracts/api.md) for the service prefixes and the existing job polling route.

| Method and path | Access | Behavior |
|---|---|---|
| `GET /api/upm/quota/policies/` | UPM administrator | List policies and audit history. |
| `POST /api/upm/quota/policies/` | UPM administrator | Create a daily policy. |
| `PUT /api/upm/quota/policies/{id}/` | UPM administrator | Update the policy and record the change. |
| `DELETE /api/upm/quota/policies/{id}/` | UPM administrator | Disable the policy and retain its audit history. |

Q3 covers `GET /api/analysis/quota/me/`, the dashboard, the admin policy UI, and quota notifications.

## Acceptance criteria

1. At a 50-request daily limit, the 51st otherwise valid attempt returns `QuotaExceeded`. A provider spy shows zero outbound calls for that attempt. The ledger contains `quota_blocked`, a synchronous caller receives HTTP 403, and a background test-generation job reports `blocked_quota`.
2. With one request remaining, two parallel attempts by the same owner yield one reservation and one refusal. A separate owner retains their own allowance. A rejected token reservation leaves request and token counters unchanged.
3. With 3,400 input and 1,200 output tokens reserved, a response reporting 3,212 input and 341 output settles to 3,553 tokens and releases 1,047 (188 input and 859 output). The ledger records actual usage, including the cache-read detail when supplied. Separate cases verify settlement above the estimate and retention of the reserved amount when actual usage is missing.
4. A provider failure refunds the entire reservation and creates a `provider_error` entry. A fallback attempt obtains a fresh reservation. If the fallback is blocked, the provider spy sees only the first dispatch, and its `provider_error` ledger entry is preserved alongside the fallback's `quota_blocked` entry and a structured refusal log. The caller follows the existing provider-error path without receiving `QuotaExceeded`, and the job does not enter `blocked_quota`. A worker interruption followed by expiration neither leaks capacity nor refunds an already settled reservation.
5. Redis downtime on the enforcement path raises `GatewayUnavailable` and yields zero provider calls. The ledger has no `quota_blocked` entry for the outage. The job reports an environment error if bounded retries are exhausted.
6. Only a UPM administrator can manage policies. A successful edit is audited and applies to the next reservation. A disabled policy falls back from user to role to global where applicable. An unattributed service owner follows the global policy with its own counters and passes through when it is disabled.
7. A reservation made at 23:59 and settled at 00:01 adjusts only the prior day's counters while they exist. Once the prior day's keys expire, settlement and refund leave both days unchanged.

## Implementation notes

- UPM validates user and role scopes against existing UPM users and roles. Service owners are eligible through the global scope.
- The daily window resets at midnight UTC. In Q3, align the `quota/me` reset example with UTC or explicitly document conversion for display.
- The Q2 gate covers the six acceptance criteria from §4.8 plus AC7 for reservations that cross midnight.
