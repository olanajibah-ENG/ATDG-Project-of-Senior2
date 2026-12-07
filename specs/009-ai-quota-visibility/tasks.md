# F5 Q3 — Implementation Tasks

1. [x] **T01 — Add the authenticated quota snapshot.** The authenticated route uses only the signed owner ID. Live Redis verified pending, settled, and refunded usage and owner isolation. Live MongoDB verified successful daily ledger totals, window boundaries, and missing usage. The scoped Linux quota regression passed 39 tests (AC1).
2. [x] **T02 — Attach quota details to refusal responses.** HTTP 403 and terminal job polling share the snapshot schema. The gateway captures the original denial window, and the job retains that snapshot after rollover. Unavailable details return `quota: null` with the original error and status. Tests also verified that a denied fallback preserves the Q2 provider-error path. The scoped Linux regression passed 71 tests (AC4).
3. [x] **T03 — Calculate finalized usage and enqueue threshold events.** Live Redis tests covered pending and legacy reservations, concurrent settlements, finite positive limits, original scope and UTC window, and a settlement crossing both thresholds. The quota suite passed 41 tests. Notification delivery and durable receipt deduplication remain T04 (AC2).
4. [x] **T04 — Deliver private, idempotent in-app alerts.** Four Notification Service tests passed on file-backed SQLite, including concurrent delivery, rollback, private access, and replay after dismissal. The AI quota suite passed 44 checks with live Redis and MongoDB. A loopback HTTP smoke test delivered both threshold alerts from Redis and acknowledged replays without creating duplicates. Deployment configuration and migration are documented in the plan (AC2).
5. [x] **T05 — Add quota usage and refusal display to the existing dashboard.** A mobile-browser check with mocked API responses verified authenticated quota loading and refresh, unlimited and unavailable states, exact token values, UTC reset, and the original snapshot in the blocked job view (AC1, AC4).
6. [x] **T06 — Add policy and audit controls to the existing admin page.** A browser check with mocked Q2 responses verified listing, create and edit, field validation, disable confirmation and cancellation, and audit history. UPM authorization is covered by the Q2 API tests (AC3–AC4).
7. [x] **T07 — Record Q3 acceptance and regression evidence.** AC1–AC4 are evidenced below. The full Linux regression passed 652 tests. Postman remains a manual demo step.

## Acceptance evidence

| Criterion | Verification |
|---|---|
| AC1 · Usage visibility | `test_quota_snapshot.py` verified the UPM-signed owner, ignoring a caller-supplied owner ID, unlimited limits, UTC reset, and availability errors. Live Redis covered pending, settled, and refunded usage. Live MongoDB verified daily successful ledger totals, exclusions, and unknown token counts. |
| AC2 · Threshold notifications | `test_quota_thresholds.py` verified finalized-only 80% and 100% events, both thresholds in one settlement, scope and day attribution, and concurrent enqueue on live Redis. `test_quota_alert_delivery.py` covered retries and recipient validation. Notification Service tests on file-backed SQLite covered atomic creation, concurrent delivery, owner-only access, replay after dismissal, and a new UTC day. A Redis-to-HTTP smoke test delivered two alerts and accepted both replays without adding notifications. |
| AC3 · Administrator authorization | `QuotaPolicyApiTests.test_all_verbs_require_admin` verified HTTP 403 for a signed-in non-admin and 401 without a token across GET, POST, PUT, and DELETE. The UPM lifecycle and validation tests verified administrator access, configured limits, and retained audit history. |
| AC4 · Dashboard, administration, and refusals | Browser checks with mocked APIs verified mobile quota display and refresh, the original blocked-job snapshot, and admin list, create, validation, edit, disable confirmation, and audit history. `test_quota_refusals.py` verified the shared `error.quota` payload, original UTC window, null on dependency failure, and unchanged provider-error behavior for denied fallback. |

## Regression and demo handoff

- **AI Linux regression** · 652 passed, eight warnings, no failures or skips. The collection scope matches [Q2's 636-test regression](../008-ai-quota-enforcement/tasks.md) and [Q1's 605-test baseline](../007-ai-quota-gateway-ledger/t15-evidence.md). The suite covered `core_ai/tests/test_generation`, `test_llm_client_ex.py`, `test_doc_semantic_analyzer.py`, and `test_behavior_analyzer.py` with isolated Redis and MongoDB test data.
- **Service tests** · Four UPM API/transaction tests and four Notification Service tests passed. Q2's separate live MySQL verification remains recorded in its acceptance evidence.
- **Frontend** · Vite build, lint for the new quota files, and headless browser checks passed. The full `npm run build` still encounters pre-existing TypeScript errors, including the argument mismatch in `ClassDiagramPage.tsx` and unused declarations in existing pages. Track those independently of Feature 5.
- **Boundary regression** · The full suite caught Q3 importing Feature 1's auth module. The shared UPM JWT implementation now lives in `core_ai/authentication.py`. Feature 1 keeps its existing imports through a compatibility re-export, and both auth and boundary tests passed on rerun.
- **Live demo setup** · Apply `0004_quota_alert_receipt` to the intended Notification Service database. Configure the AI read-only MySQL account, including recipient lookup, shared Redis, the matching `QUOTA_NOTIFICATION_TOKEN`, and the UPM JWT signing key as documented in the [plan](plan.md). The isolated verification did not apply those deployment changes.
- **Postman** · The project owner ran the local demo manually. Results are recorded below.

## Live Postman demo · 2026-12-07

| Scenario | Observed result |
|---|---|
| Policy administration | Admin user 9 created policy 2 for user 6 with one request per day, then updated it to five requests. User 6's update was refused. Admin disable returned HTTP 204, and the policy remained listed as inactive with a disable audit entry. |
| Quota and ledger | Job `job_f5c32f8f59ba` stopped at `blocked_quota` after one successful request. Polling, `quota/me`, and the MongoDB ledger agreed on 859 input tokens and 360 output tokens. The ledger also recorded the blocked attempt. After disable, the usage remained visible and the effective policy and limits returned null. |
| In-app delivery | User 6's notification feed showed one 80% alert (ID 10) and one 100% alert (ID 11). The notification database contained one receipt and one notification per threshold. The two queued events were delivered without another provider call. |
