# F5 Q2 — Data Model

**Status** · Approved / Ready for implementation

## MySQL · UPM writes, AI reads policies

| Entity | Fields and constraints |
|---|---|
| `quota_policy` | `id`, `scope_type` (`user`, `role`, `global`), `scope_value` stored as an empty string for global, three nullable limits, `window_type` (`day`), `active`, `created_by`, `created_at`, `updated_at`. Enforce uniqueness per scope and window, including global. |
| `quota_audit` | Audit ID, policy ID, acting UPM user ID, action, before and after snapshots, timestamp. Append the audit event in the same transaction as the policy mutation. |

Store an empty string for the global scope in MySQL and expose it as null in API snapshots. A nullable column alone would allow multiple global rows under a MySQL unique constraint. At the write boundary, require a valid UPM user or role for non-global scopes. Disable a policy by updating `active` and retaining the original identity.

## Redis · Daily counters, reservations, and policy cache

| State | Identity and contents |
|---|---|
| Daily counters | Owner and UTC window date. Counts for requests, input tokens, and output tokens. Expire no earlier than the window boundary plus the recovery horizon (provider timeout plus margin). This allows settlement or refund within the recovery deadline to adjust the original window. Never recreate expired window keys. |
| Pending reservation | Unique reservation ID, owner, original UTC window date and reservation expiry, three reserved increments, and recovery deadline. |
| Recovery index | Pending reservation IDs scored by deadline. Keep recovery metadata available until the recovery operation can resolve the reservation. |
| Effective policy cache | Shared generation and trusted lookup identity. Stores the selected policy and limits or a cached miss. TTL is 60 seconds. UPM advances the generation after commit. |

Admission uses the Redis hash `quota:admission:day:<owner>:<UTC-date>` for the three counters and the hash `quota:admission:pending:<reservation-id>` for each pending reservation. The sorted set `quota:admission:recovery` indexes pending keys by their recovery deadline in Unix milliseconds. Pending hashes and index entries remain available to recovery after the deadline.

The Lua reserve operation takes those three keys and arguments for the UTC window bounds, recovery horizon, requested tokens, three limits, window date, and owner. It uses Redis time to validate the window. It checks every projected counter before writing the hash and pending index. Empty limit arguments represent unlimited dimensions. A denied reservation leaves all three keys unchanged.

Reservations move from pending to settled, refunded, or expired through an atomic operation. A reservation that has already left pending cannot adjust the counters again. Cleanup of an abandoned reservation refunds the original window while its keys exist. If those keys have expired, cleanup removes pending state without writing daily counters.

The finalization script uses the original counter key stored on the reservation. It keeps the request charge on settlement, replaces each reported token dimension with actual usage, and retains the reserved amount for any missing dimension. Refund and expiry release all three dimensions, and expiry requires the Redis clock to reach the recovery deadline. A terminal transition removes the recovery index entry and gives the terminal reservation hash a TTL equal to the recovery horizon. Missing and already-terminal reservations are both safe no-ops.

The default AI worker queue runs a recovery sweep every 30 seconds. Each sweep reads up to 100 due index entries using Redis time and delegates their state changes to the same finalization script. Multiple workers can sweep the same deadline safely.

## MongoDB · Q1 usage ledger

Keep the [Q1 ledger schema](../007-ai-quota-gateway-ledger/data-model.md). Add the `quota_blocked` outcome for a denied reservation, including one denied during fallback. Preserve the earlier `provider_error` row for a dispatched attempt. Leave missing provider totals null even when the Redis counters retain the reserved amounts.
