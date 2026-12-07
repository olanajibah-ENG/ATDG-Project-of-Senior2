# Feature Specification: F5 Q3 — Quota Visibility, Admin UI, and Notifications

**Status** · Approved  
**Depends on** · [Q1 gateway and usage ledger](../007-ai-quota-gateway-ledger/spec.md) and [Q2 policy enforcement](../008-ai-quota-enforcement/spec.md)  
**Source** · F5 AI Quota Full Specification, §§5–6 and 8–12

## User scenarios

1. A signed-in user opens their dashboard and sees how many requests, input tokens, and output tokens they have used, how much remains, and when the allowance resets.
2. A user whose request is refused sees the affected allowance and reset time through the existing synchronous error or test-job polling response.
3. An administrator uses the existing admin page to list, create, update, and disable policies and review their audit history.
4. A user receives an in-app notification at 80% and at 100% of a daily allowance. Repeated crossings, concurrent requests, and delivery retries do not duplicate a notification within that effective scope and daily window.

## Functional requirements

- **FR-001** · Add authenticated `GET /api/analysis/quota/me/` in AI. Resolve the owner from the existing trusted UPM authentication and return that owner's daily snapshot. Use the Q2 effective policy as a whole, with user, role, and global precedence. A global or role policy still supplies an individual allowance to each owner.
- **FR-002** · For an enforced owner, report the current Q2 Redis counters used for admission. Pending reservations may temporarily occupy capacity. Once attempts settle or refund, totals reflect Q2 accounting. Reconcile with Q1 ledger entries using the same window and accounting rules, including failed attempts, missing provider usage, and cached input tokens. A null limit gives null remaining capacity. Finite remaining capacity is floored at zero, even when actual usage exceeds a limit.
- **FR-003** · For an owner without an effective policy, return `effective_policy: null`, null limits and remaining capacity for all three dimensions, and recorded daily usage where available. UTC determines the actual daily reset. The UI may display that instant in the user's local timezone with a clear label. Unavailable usage must appear as unavailable, with the existing error handling for a dependency outage.
- **FR-004** · Use the same quota snapshot under `error.quota` in a synchronous HTTP 403 quota response and in the polling response for a job that ends in `blocked_quota`. Preserve the existing error code, terminal job status, and Q2 fallback behavior. A refused fallback after an earlier provider error still follows the existing provider-error path.
- **FR-005** · Add usage visibility to the existing user dashboard and a Quota Policies section to the existing administrator page. The admin section consumes only the existing Q2 UPM list/create/update/disable routes, shows policy audit history, and displays field errors returned by UPM. UPM remains responsible for authorization and enforcing the configured request ceiling. Q3 adds no admin endpoints.
- **FR-006** · Use the existing Notification Service to deliver 80% and 100% in-app alerts to the user who owns the allowance. Evaluate finite, positive limits using finalized quota usage so temporary reservations do not trigger alerts. If a single settlement crosses both thresholds, send two notifications, one per threshold with its own deduplication key. Deduplicate delivery by user, effective policy scope, UTC date, and threshold, across dimensions and retries. Internal service owners have no notification recipient. Notification delivery failures must preserve the outcome of model calls.

## HTTP surface

| Route | Owner | Access |
|---|---|---|
| `GET /api/analysis/quota/me/` | AI | Signed-in user, own data |
| `GET`, `POST /api/upm/quota/policies/` | UPM | Administrator |
| `PUT`, `DELETE /api/upm/quota/policies/{id}/` | UPM | Administrator |
| Quota threshold delivery | Notification Service | Internal service call |

Example response from AI, using the user ID format from Q2 and an explicit UTC reset.

```json
{
  "owner": "42",
  "window": {"type": "day", "resets_at": "2026-12-07T00:00:00Z"},
  "effective_policy": {"source": "user:42", "policy_id": 3},
  "limits": {"requests": 50, "input_tokens": 500000, "output_tokens": 150000},
  "used": {"requests": 37, "input_tokens": 214300, "output_tokens": 88120},
  "remaining": {"requests": 13, "input_tokens": 285700, "output_tokens": 61880}
}
```

Example pass-through response for an owner with recorded usage.

```json
{
  "owner": "42",
  "window": {"type": "day", "resets_at": "2026-12-07T00:00:00Z"},
  "effective_policy": null,
  "limits": {"requests": null, "input_tokens": null, "output_tokens": null},
  "used": {"requests": 3, "input_tokens": 8000, "output_tokens": 650},
  "remaining": {"requests": null, "input_tokens": null, "output_tokens": null}
}
```

Example synchronous HTTP 403 response. HTTP 200 job polling uses the same `error` object alongside the existing job fields, including `"status": "blocked_quota"`.

```json
{
  "error": {
    "code": "quota_blocked",
    "message": "Daily AI quota exceeded.",
    "quota": {
      "owner": "42",
      "window": {"type": "day", "resets_at": "2026-12-07T00:00:00Z"},
      "effective_policy": {"source": "user:42", "policy_id": 3},
      "limits": {"requests": 50, "input_tokens": null, "output_tokens": null},
      "used": {"requests": 50, "input_tokens": 214300, "output_tokens": 88120},
      "remaining": {"requests": 0, "input_tokens": null, "output_tokens": null}
    }
  }
}
```

## Acceptance criteria

1. A signed-in user's snapshot contains only their usage. A controlled sequence of successes, refunds, and cache hits reconciles the final snapshot with Q2 counters and Q1 ledger accounting. Test unlimited dimensions and the UTC reset.
2. Crossing 80% and 100% produces one notification for each threshold per user, effective scope, and UTC day. Repeated or concurrent deliveries do not create duplicates. The next daily window can generate new alerts.
3. A non-admin receives HTTP 403 when attempting to create, update, or disable a policy through UPM. An administrator can manage policies using the existing routes.
4. The administrator page displays current policies and audit history. The user dashboard shows usage and reset time, and quota refusal responses provide the same allowance details.

See the [implementation plan](plan.md) for snapshot timing, accounting, and notification delivery.

Manual Postman verification is deferred until the end of Feature 5.
