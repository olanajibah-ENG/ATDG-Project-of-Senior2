# F5 Q2 — API Routes

**Status** · Approved / Ready for implementation

The paths below use the existing Django API prefixes. UPM implements the four policy routes in Q2.

| Method | Path | Service | Access | Behavior |
|---|---|---|---|---|
| GET | `/api/upm/quota/policies/` | UPM | Administrator | List policies and audit history. |
| POST | `/api/upm/quota/policies/` | UPM | Administrator | Create a daily quota policy. |
| PUT | `/api/upm/quota/policies/{id}/` | UPM | Administrator | Update the policy and record the change. |
| DELETE | `/api/upm/quota/policies/{id}/` | UPM | Administrator | Disable the policy and retain its audit history. |
| GET | `/api/analysis/tests/jobs/{job_id}/` | AI | Existing job access rules | Poll the existing job endpoint. Q2 adds the `blocked_quota` status. |

The list response contains `policies` and `audit` arrays. Create returns HTTP 201, update returns HTTP 200, and disable returns HTTP 204. Creating a duplicate daily scope returns HTTP 409. User scope values are UPM user IDs, role scope values are UPM role types, and global scope uses null. PUT supplies all three limits. The default maximum for `max_requests` is 50 and is configurable through `QUOTA_MAX_REQUESTS`.

Quota enforcement is internal to the AI gateway. A synchronous quota refusal returns HTTP 403 under the existing route that initiated the call. A refusal during fallback preserves the earlier provider error, as specified in FR-005.

After Q2 is implemented, polling a job that ended because of an initial quota refusal returns HTTP 200 with the existing job response. Its top-level `status` is `"blocked_quota"`. For example, the response includes `{"job_id": "tj_example", "status": "blocked_quota"}` alongside the other existing fields.

## Q3 route

`GET /api/analysis/quota/me/` belongs to AI and is planned for Q3. It returns quota limits and usage for the authenticated user.

See the [Q2 specification](../spec.md) for policy validation, enforcement, and acceptance criteria.
