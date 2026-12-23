# F4 Validation Quickstart

This is a validation guide for the implementation branch after the planned code and tests land. It does not provision GitHub credentials or send real email.

## Prerequisites

1. Record the integration branch and commit in [Phase 0 gates](tasks.md). Verify F1 S3/S4/S6, F3 history and publication reads, and F5 or the generation-disabled path.
2. Run the existing compose project with disposable test databases. Start UPM Beat, UPM worker, Notification F4 Beat and Notification worker and verify both reconciliation and independent expiry ticks. Use signed webhook fixtures, a GitHub API stub supporting ref changes and compare, fake LLM responses and captured Notification Service deliveries. Apply the UPM migrations on the test database. Confirm API authorization and sandbox prerequisites.
3. For the F4 fixture, explicitly set F4_ROLLOUT_ENABLED=true, F4_FIXTURE_PROJECT_ID and F4_FIXTURE_RECORD_ID in the disposable environment, verify signing, assign a valid billing owner and set `f4_enabled=true` through the authorized `github/connect` flow. For the generation scenario, set F4_GENERAL_EXECUTION_ENABLED=true, F4_GENERATION_ENABLED=true, an approved positive F4_MODEL_REQUEST_LIMIT, and use a fixture gateway. Set the same dedicated F4_NOTIFICATION_TOKEN in UPM and Notification Service for notification testing; use a captured mail backend. All rollout and generation switches default to false. Leave the budget disabled for the degradation check.
4. Run from the repo root. Compose service/test selectors are confirmed during Phase 0. Baseline service checks on the reviewed layout:

```powershell
docker compose config --services
docker compose exec -T web python manage.py check
docker compose exec -T ai_web python manage.py check
docker compose build testgen_sandbox_image
docker compose exec -T ai_web python -m pip install -r requirements-dev.txt
docker compose exec -T ai_web python -m pytest core_ai/tests/test_generation -q -ra
```

Use pytest for the AI test-generation suite, which uses pytest fixtures. The development dependencies installed in a running container need reinstalling after recreation. Record passed, failed and skipped counts. Run a separate smoke through the real Docker sandbox executor and verify execution, JUnit and coverage output. The test-generation suite can use fake sandbox executors. The quickstart fixture uses no real GitHub, model, or email calls.

For Redis and Mongo recovery regressions, use isolated disposable instances and set `F4_AI_RECOVERY_BROKER_URL` to the empty AI Celery broker, alongside `F4_TEST_MONGO_URI`. Set `F4_RECOVERY_BROKER_TEST_URL` to a separate empty UPM broker and use a disposable MySQL database. The AI test deliberately removes its acknowledged fixture task from `test_sandbox`; the UPM test simulates losing an acknowledged source handoff. Never run these failure-injection tests against shared worker queues.

## Validation Scenarios

| Scenario | Exercise and expected result |
| --- | --- |
| Webhook migration and intake | Start with an unsigned legacy binding, configure signing in the fixture, and confirm cutover only after a valid signed request. While signed but F4-disabled, verify that a tracked push still syncs and sends its existing notification without an affected run. Submit a signed tracked push and observe 202 after queue acceptance. Repeat the GitHub delivery ID and verify 200 and one claim. |
| Recovery without GitHub redelivery | Fail enqueue, advance the stub's tracked ref and restore the broker. Run the reconciliation tick. Verify one recovered attempt and no reliance on redelivery. Race a poll and live delivery. |
| Stalled attempt | Drop the first AI handoff task after queue acknowledgement but before claim. In a separate case, crash a worker after claim and wait for the lease to lapse. Verify same-attempt redispatch, no duplicate execution while a claim is live, and transient `worker_lost` after the redispatch ceiling and final stall interval. |
| Fence across services | Deliver B before A while GitHub reports B. Pause an older AI attempt after staging, accept B, then release the older attempt's publication request. Verify the old write is rejected and absent from history, baseline and notifications. Repeat with a genuine force-push back, verifying sequence increment and reuse of prior head identity. |
| Recovery and expiry | Inject transient SCM or sandbox failure, advance the clock to eligibility, and verify a new attempt under the original ID. Disable polling and cross the deadline to verify independent expiry. Accept a replacement head before expiry and verify cancellation without an email. Exercise missing/revoked credentials and one reconnect email per binding/window. |
| Impact and compatible tests | Change one unit in a multi-unit file, rename and delete paths, and include a two-hop caller and unresolved dispatch. Confirm exact path/unit mapping, stable ordering, full fallback when required and collision-safe staging of selected artifacts across jobs. |
| Generation, coverage and notifications | Use an unchanged integration entry with a changed member. Confirm candidate visibility with only unit generation enabled, skip behavior without F5, exact counter aggregation, exclusion on flaky/failing runs, one escalation per attempt and a single visible official point when eligible. Verify a committed notification still dispatches after a later branch advance and that no intent is created after a stale commit. |

Use the [UPM contract](contracts/upm.md), [AI contract](contracts/ai.md) and [data model](data-model.md) to inspect control records, stage payloads and committed references. Keep contract assertions, failure-injection results and branch evidence with the Phase 0 gates and acceptance report.

For deployed Compose services, confirm the AI web accepts general F4 handoffs and that `testgen_sandbox_worker` receives the same general execution flag, internal UPM control configuration and Mongo database. F4 generation settings are explicitly forwarded to the sandbox coordinator; the model provider secret remains with the ordinary AI worker. Use `docker compose config` to inspect the effective configuration without displaying credentials. Rollout stays disabled by default.

In the frontend, open the project's GitHub Repository tab to read the binding status, copy the webhook URL, provision or rotate the signing secret, and refresh after GitHub verifies a signed delivery. Enable automatic tests only after verification and the server-wide rollout flag permit it. In Test Generation, choose the project's **GitHub runs** action to inspect runs and their attempts. In a C2-enabled frontend, a mixed-history outage displays manual coverage with an explicit unavailability banner; affected snapshot provenance remains visible when available.


For Compose, use valid DNS hostnames without underscores for Django HTTP requests. The F4 AI source and handoff use `http://ai-web:8000/api/analysis/internal/` through the `ai-web` network alias; the notification service uses `http://notification-service:8000` through its existing alias. Update existing local environment overrides that reference underscore-containing container names. During the manual UI acceptance, the old AI host returned `DisallowedHost` (HTTP 400); after recreating the services with the corrected aliases, the same pending run recovered, the first pinned version completed with partial evidence, and version 2 executed a compatible record in the real sandbox and published one eligible 100% fixture snapshot. The owner-authenticated binding, run list and coverage history returned HTTP 200 through the frontend proxy.
