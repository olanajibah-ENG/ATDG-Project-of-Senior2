# F5 Q3 — Implementation Plan

Implement the [approved Q3 specification](spec.md) using the existing user dashboard, administrator page, and Notification Service. The only new public endpoint is `GET /api/analysis/quota/me/`.

## 1. Usage snapshot and refusal details

Reuse Q2's UTC window helper, policy resolver, and Redis daily counters for enforced owners. Use the Q1 ledger for owners with no policy. Aggregate successful entries by owner and ledger `created_at` within the current UTC day. Count successful outbound attempts only, excluding cache hits, failures, and quota refusals. Use reported input and output totals and return null for a dimension if any counted entry lacks its total. Cached input is already included in input usage.

For enforced windows, show reserved capacity in the snapshot until settlement or refund. Reconcile finalized counters using the original Q2 reservation window and Q2's rules for missing usage. If a policy changes mid-day, the enforced snapshot represents requests that actually reserved capacity in that window. The unmetered view represents the day's recorded successful provider usage.

Resolve the authenticated owner through the existing UPM authentication. Capture the refusal snapshot for the original owner and denial window and retain it with a blocked job so later polling still describes the refusal. Add the same snapshot object under `error.quota` for synchronous 403 and blocked-job polling. If snapshot details are unavailable, preserve the original error code and status and return `error.quota: null`. A quota snapshot request with an unavailable dependency returns an availability error.

**Done when** · Snapshot accuracy, owner isolation, UTC behavior, unlimited values, and original and degraded refusal responses pass automated checks (T01–T02).

## 2. Finalized usage and notification delivery

Derive finalized usage as the daily counters minus active reservation amounts. Maintain pending totals atomically with the Q2 reserve and finalization scripts. For an existing window without pending totals, initialize from the Q2 recovery index on its first successful write. Legacy reservation hashes contribute to the totals but do not generate alerts because they lack the policy snapshot used for threshold evaluation. Evaluate alerts on successful settlement only. Use exact threshold comparisons for each finite, positive dimension. Emit one event for each newly reached threshold, including both events when one settlement reaches both. Capture the original reservation window, user ID, and the effective policy scope and limits used for that attempt.

Queue events for delivery outside the provider call. The settlement script appends events to the `quota:admission:alerts` Redis stream and records the enqueued threshold per owner, policy scope, and UTC window. The existing AI worker will consume the stream and retry transient delivery failures with bounded backoff. Pass the normalized user ID, effective policy scope, UTC window date, threshold, and reset time to the Notification Service. Use the existing notification creation route with a dedicated service-authenticated quota event type. Resolve the recipient from trusted UPM identity. Keep quota notifications visible only to their authenticated owner through the existing feed and protect quota records from unauthenticated or cross-user read and mutation operations.

Use a unique delivery receipt in the Notification Service keyed by user, scope type and value, UTC date, and threshold. Create the receipt and notification in one database transaction. A retried event returns success for the receipt already recorded. Retain the receipt independently of notification deletion so a replay cannot recreate the alert. Alerts are in-app only. Service-owner calls have no recipient.

The AI worker consumes the Redis stream in a consumer group and calls the existing `/api/notifications/custom/` route with type `QUOTA_THRESHOLD` and an `X-Quota-Service-Token` header. Set the same `QUOTA_NOTIFICATION_TOKEN` in AI and Notification Service, pass the UPM JWT signing key to Notification Service, and apply notification migration `0004_quota_alert_receipt`. Grant the existing AI reader SELECT on `auth_user.id` and `auth_user.is_active` for recipient checks. Failed or exhausted delivery events remain in the Redis `quota:admission:alerts:failed` stream for inspection.

**Done when** · Live Redis tests cover finalized-only thresholds and both thresholds in one settlement. Notification Service tests verify recipient protection and deduplication under concurrent delivery, retries, and dismissal. Delivery failures leave the provider call outcome intact (T03–T04).

## 3. Existing dashboard and admin page

Add a quota panel to the current user dashboard using the AI usage endpoint. Show all three dimensions, unlimited and unavailable states, and a clearly labeled reset time. Show the refusal snapshot through the existing job status view.

Add policy management and audit history to the existing administrator page. Reuse its authentication and the Q2 UPM routes. Surface API validation errors and pair policy disable with the existing UI's confirmation pattern.

**Done when** · The user can read usage and refusal details, and an administrator can manage policy and read audit history through the existing pages (T05–T06).

## 4. Regression and acceptance

Run the relevant Q1 and Q2 regression scope, Notification Service tests, and frontend verification. Map evidence to the four Q3 acceptance criteria. Leave Postman for manual verification after all Feature 5 work is implemented.

**Done when** · Acceptance evidence and automated verification results are recorded (T07).

See the [implementation tasks](tasks.md).
