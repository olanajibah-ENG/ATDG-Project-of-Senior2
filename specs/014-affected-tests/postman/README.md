# F4 Postman acceptance

Use this collection against an isolated project and disposable service databases. The notification requests deliberately create a receiver receipt, so configure a captured console mail backend for this collection. The F4 pilot must start with a signed, verified, enabled binding, a developer owner and a second developer without project membership. The first push must have a partial result. The second push must publish exactly one legitimate 100% coverage snapshot on version 2 for `module.py`, with its original signed delivery GUID retained. This matches the small F4 acceptance fixture, not a general production project's run count or coverage.

## Import and run

Import `F4-Affected-Tests.postman_collection.json` and `F4-Isolated.postman_environment.json`. Fill the environment with the disposable fixture values. Keep all credentials in a local environment and do not export them to source control. The template defaults to loopback service ports 18101 (UPM), 18102 (AI), and 18104 (Notification Service). Adjust ports to the actual test environment.

- `owner_token`, `nonmember_token`: role-aware UPM access tokens from the fixture's developer accounts.
- `project_id`, `binding_id`, `owner_id`, `run_id`, `partial_run_id`, `snapshot_id`, `head_commit`: the fixture IDs and full pinned SHA.
- `control_key`, `ai_key`, `notification_key`, `webhook_secret`: the dedicated disposable service keys and binding signing secret.
- `delivery_guid`, `delivery_body`: the exact GUID and UTF-8 raw JSON body of the second accepted push. The collection calculates its HMAC in the pre-request script. Do not reformat the body between acceptance and replay.
- `notification_test_id`: a unique receipt key for each collection execution. `notification_receipt_id` is assigned by the acceptance test.

Run all requests in order using the Postman Collection Runner or Newman:

```powershell
newman run F4-Affected-Tests.postman_collection.json -e F4-Isolated.local.postman_environment.json
```

The initial notification acceptance expects 201. Its exact replay expects 200 and the same receipt. Use a fresh `notification_test_id` for another collection run. The subsequent conflicting replay must return 409. The exact webhook replay must stay at two affected runs.

## Coverage

The collection checks public authentication and membership, webhook signature rejection and replay, affected run list/detail/impact, partial and official coverage, file paths, history and compare, immutable source authorization and conflict, internal handoff and control authorization/validation, receiver notification authentication and idempotency. More extensive concurrent fencing, recovery, retention, quota, sandbox, and publication tests remain in the backend test suites referenced in the F4 quickstart and acceptance report.
