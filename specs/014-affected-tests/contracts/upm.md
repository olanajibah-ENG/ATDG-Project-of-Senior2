# UPM Contracts

## Existing GitHub connection and webhook

For the F4 settings UI, `GET /api/upm/projects/{project_id}/github/connect/` reads owner-authorized binding status without changing the binding. It returns project and binding identity, repository URL, tracked branch, relative `webhook_path`, `signing_mode`, `signed_verified`, `secret_provisioned`, `current_secret_verified`, `previous_secret_expires_at`, `f4_enabled` and `rollout_available`. Existing legacy repositories without a binding report their unprovisioned migration state; projects without a GitHub repository return 404 `binding_not_found`. A non-owner receives 403. The response never includes the plaintext secret or SCM credential. The existing POST returns the same status metadata and includes the signing secret only when newly provisioned or rotated. A read does not increment the binding revision or enqueue work.

Extend the existing project `github/connect` flow with signing provisioning and migration status. Verify owner authorization, authorized billing owner and repository binding. Return the secret at provisioning or rotation only. Rotation on a signed binding accepts the current and previous keys for a configurable overlap, initially 24 hours. The previous key expires or can be retired early by the owner after a delivery validates with the new key. Rotating never reopens unsigned traffic. Keep legacy unsigned sync during cutover and disable it atomically after the first valid signed delivery. The signed flow is never entered by a legacy unsigned request. The owner can set `f4_enabled` through the existing `github/connect` flow. Configuration-only requests omit `repo_url` and send boolean `provision_webhook_secret`, `rotate_webhook_secret`, `retire_previous_secret` or `f4_enabled`. Responses include `binding_id`, `signing_mode`, `signed_verified`, and `f4_enabled`, with `webhook_secret` only on creation or rotation. The server-wide `F4_ROLLOUT_ENABLED` setting starts false and must be explicitly enabled in the controlled fixture before enabling its binding. Default it to `false`; enabling requires verified signed delivery and a valid billing owner. Disabling blocks new F4 admission and SCM reconciliation while active attempts can finish and pending recovery can expire. Authenticated tracked pushes on a signed, disabled binding still run pre-F4 sync with its existing notifications.

`POST /projects/{project_id}/github/webhook/` consumes GitHub event and delivery headers, HMAC signature on the raw body, tracked ref, head and deletion flag. Treat event `before` as metadata. Respond with 202 for a signed queued delivery, 200 for authenticated duplicate or ignored events, uniform 401 in the signed authentication path, and 503 for unavailable enqueue. The 202 acknowledges queuing. A queued event can later be stale. Mark successful enqueue separately from initial intake. A redelivery with the same ID can enqueue work only if the original was never accepted.

## Worker admission and recovery

GitHub ref verification and source retrieval happen in the worker. Stale events cannot advance the branch, and an observation loses if binding revision changed. Fetch or reconstruct source using the immutable head SHA. Extend the SCM adapter to expose statuses, previous paths, hunks and compare completeness and to distinguish auth failures from rate limits and missing refs. Request version allocation from the existing AI allocator with a stable SCM source identity. Validate and persist the returned SHA and version in the UPM callback, fence any sync-cursor update, then retry the handoff through the outbox after source and analysis readiness. Reconciliation supplies synthetic deliveries to the same admission flow and rechecks binding and head before claims. Expiry requires no GitHub call.

The F4 pinned-source scope uses AI's existing supported code extensions and Python support-file rules, with the existing SCM directory exclusions. Files outside that scope are excluded before downloading blobs. Set `F4_MAX_SOURCE_FILE_BYTES` to the per-file ceiling for required UTF-8 source, initially 2 MiB. An oversized or undecodable required file makes source retrieval fail explicitly; the worker must not reserve a partial source version. The legacy SCM upload filter and its size ceiling are unchanged.

## Internal control API

Design-frozen paths under `/api/upm/internal/f4/`, reviewed against `feature/development` at `6f6b23ba23f35df43763da01c9c34cc2434c41c9`. T014 validates the implemented contract. Authenticate with the existing `X-Internal-Key` convention, then verify project and binding authorization. Identifiers are opaque strings, timestamps are UTC RFC 3339, sequences and attempt numbers are positive integers, and digests are lowercase hexadecimal SHA-256.

### POST `claims/`

| Direction | Fields |
| --- | --- |
| Request, required | `project_id`, `binding_id`, `branch_sequence`, `run_id`, `attempt_number`, `stage`, `batch_id`, `operation_key`, `claim_request_id` |
| Success, 200 | `claim_id`, `claim_generation`, `lease_expires_at`, `run_id`, `attempt_number`, `branch_sequence`, `operation_key`, `status` |

Use a stable operation key scoped to run + attempt + stage + batch identifier. Unbatched stages use batch `0`. Compute the operation key as lowercase SHA-256 of compact UTF-8 JSON array `[run_id, attempt_number, stage, string(batch_id)]` using the canonical UUID string and no whitespace. Set the takeover lease through UPM's `F4_CLAIM_LEASE_SECONDS` setting, initially 900 seconds (15 minutes). An identical claim request returns its existing receipt without extending the lease. A distinct claimant cannot acquire the same operation before `lease_expires_at`. From that timestamp onward, takeover is eligible if the attempt and branch are still current. Each successful takeover atomically increments `claim_generation` and fences the old claimant. Expiration alone does not revoke publication authority. A current claimant may commit after the deadline if no takeover has changed its claim generation.

### POST `commits/`

| Direction | Fields |
| --- | --- |
| Request, required | `project_id`, `binding_id`, `branch_sequence`, `run_id`, `attempt_number`, `stage`, `batch_id`, `operation_key`, `claim_id`, `claim_generation`, `payload_ref`, `payload_digest`, `outcome` |
| Request, optional | `snapshot_intent`, `notification_intent` |
| Success, 200 | `manifest_id`, `run_id`, `attempt_number`, `operation_key`, `outcome`, `committed_at`, `replayed` |

`payload_ref` is an opaque immutable AI payload ID. `outcome` has required `kind` (`progress` or `terminal`) and `status`, plus optional `reason`. `snapshot_intent` contains `snapshot_id`, `version_number`, `commit`, `source`, and `baseline_eligible`. `notification_intent` contains `kind` and `summary_ref`. UPM derives delivery identity and recipients from trusted control data. The stage, outcome, intents and payload identity are included in the canonical request fingerprint.

An exact authorized commit replay returns the original immutable receipt, even after its lease expires or the branch advances. It creates no new side effects. A changed fingerprint for the same operation returns `commit_conflict`. For a new commit, lock binding then run, validate branch sequence, active attempt and current claim identity and generation, then persist the manifest and eligible intents in the same transaction. Commit and takeover arbitrate under the same lock. A successful commit closes the operation to subsequent takeover. A notification obligation starts when that transaction commits its eligible outbox intent and survives a later branch advance. Reject unapproved outcome transitions. Perform remote work and stage the payload before this transaction.

### GET `manifests/`

| Direction | Fields |
| --- | --- |
| Query | Required `project_id`. Optional `run_id`, `attempt_number`, `snapshot_id`, `base`, `head`, `include` (`runs` or `coverage`), and opaque `cursor` |
| Success, 200 | `items`, `next_cursor`. Each item contains `run_id`, effective `run_status`, `branch_sequence`, `attempt_number`, head SHA/version, optional base SHA/version, and committed manifest references with `payload_ref`, `payload_digest`, `committed_at` and optional snapshot identity. |

Project-scope every query and cursor. Run metadata can exist before publication. No manifest references staged-only payloads. Empty lists return 200. AI maps a missing requested run or snapshot to 404 after a successful authoritative lookup.

### Errors

Return a JSON object with required `code` and `message`; fields for diagnostics are optional. Use 400 `invalid_request` for malformed input, 401 `invalid_service_credentials`, 403 `project_access_denied`, 404 `control_not_found`, and 503 `control_unavailable`. Use these distinct 409 codes:

| Code | Condition |
| --- | --- |
| `stale_branch_sequence` | Verified branch sequence has advanced. |
| `stale_attempt` | Attempt changed or is no longer active. |
| `claim_busy` | Another claimant holds a live lease. |
| `stale_claim_generation` | The commit presents a claim identity or generation replaced by a takeover. Lease expiry alone does not return this error. |
| `claim_conflict` | Claim request ID was reused with different inputs. |
| `commit_conflict` | Operation key was committed with a different payload digest, outcome or intents. |
| `invalid_transition` | The active F4 control state does not allow the proposed change. |

For a new claim or commit, check branch sequence before attempt, then validate takeover eligibility for claims or current claim generation for commits. Check an already committed operation for replay or conflict before those stale-write checks, after authentication and scope validation.

### POST tombstones/

The authenticated AI staging sweeper sends project_id, run_id, attempt_number, branch_sequence, payload_ref and payload_digest. UPM locks binding and run, rejects deletion of committed or active evidence with tombstoned: false, and records an immutable tombstone before returning tombstoned: true. Subsequent new commits for that staged identity return 409 payload_tombstoned. Exact committed replays retain their original result.
