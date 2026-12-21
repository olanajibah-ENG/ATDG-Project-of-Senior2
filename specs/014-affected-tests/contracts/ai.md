# AI Contracts

## Pinned SCM source

`POST /api/analysis/internal/f4/source/` accepts the existing AI service credential. Required JSON fields are `project_id`, `project_name`, full lowercase `commit_sha`, and `files` (array of distinct canonical relative `path` and UTF-8 `content`). Allocate the project integer through the shared atomic counter and reserve permanent commit identity before publishing the full version document. Exact replay returns the existing version (200); initial publication returns 201; a different source digest under the same commit identity returns 409 `source_conflict`. `GET` on the same path with `project_id` and `commit_sha` reads the existing source and current analysis readiness. Responses contain project and commit identity, integer version, immutable `source_manifest_id`, `source_ready`, `analysis_ready`, and visible file references. UPM must validate these fields and fence its callback and sync cursor before sending the affected-run handoff.

After service authentication, the source endpoint accepts bounded UTF-8 JSON with its own `F4_MAX_SOURCE_REQUEST_BYTES` limit, initially 32 MiB. Requests exceeding this bound return 413 `source_request_too_large` before version allocation. Non-JSON uploads return 415 `unsupported_media_type`. Public upload endpoints retain their existing Django request limits.

Source readiness requires every file in the pinned manifest to be stored. Analysis readiness requires completed analysis results for the Python source files consumed by the F1 planner, using the existing Python file classification. Non-Python and support-file analysis can continue independently because F4 does not use it to create or select F1 work items.

## Internal handoff

`POST /api/analysis/internal/affected-runs/` accepts service authentication only using the existing AI `X-API-KEY` convention. Required fields are `project_id`, `binding_id`, `tracked_ref`, `delivery_id` (namespaced), `run_id`, positive integers `branch_sequence` and `attempt_number`, pinned `head_commit`, integer `head_version`, authorized `billing_user_id`, and boolean `source_ready` and `analysis_ready`. Optional fields are `change_metadata` and `redispatch_id` (required for recovery handoffs). Verify the authoritative UPM claim and version binding. Resolve and persist the first-parent coverage baseline independently of the sync cursor and the delivery's `before`.

Return 202 with `affected_run_id` and attempt number for accepted work. A handoff for an existing attempt reuses its identity. A live claim or committed stage outcome prevents duplicate execution. If the current active attempt has pending work and no live claim, a UPM-authorized redispatch schedules the unfinished work again under the same attempt. Carry the durable `redispatch_id` on recovery handoffs as the enqueue idempotency key. Retry the same ID safely and let a later distinct redispatch ID recover a task lost after acknowledgement. Stage claims arbitrate execution if messages race. Reject a conflicting or stale claim with 409. Return JSON errors with `code` and `message`: 400 `invalid_request`, 403 `invalid_service_credentials` (existing AI service permission), 409 `stale_branch_sequence`, `stale_attempt` or `handoff_conflict`, and 503 `control_unavailable` or `enqueue_unavailable`. Never return a webhook secret or SCM credential.

## Internal generation budget

Use the F1 job repository and acceptance pipeline, with one deterministic internal job identity per F4 attempt. Preserve the legacy run-scoped job ID for the first attempt and for existing stored jobs. Before allocating a later job, wait until each older generation job has reached an F1 terminal status. Requeue a stale active job so F1 can finalize its cancellation. The first generation job pins the run request ceiling, and a later lower configured limit may reduce it. Subtract the durable model reservations consumed by earlier jobs before assigning the current job's ceiling. Never reopen a terminal F1 job or reset its counters. The current attempt's generation evidence can reference accepted records from earlier jobs under the same run. All calls still use the authorized numeric billing owner and the shared F5 gateway.

## Project endpoints

| Method and path under `/api/analysis/tests/projects/{pid}` | Successful response |
| --- | --- |
| `GET /affected-runs/` | Persisted project runs with run status, head/version, latest attempt, recovery state and committed coverage link when present. |
| `GET /affected-runs/{id}/` | Run summary and attempt history, impact and analysis limitations, selected/executed records and origin, generation plan/outcomes and level skips, fallback reasons and coverage provenance. |
| `GET /impact/?base=&head=` | Persisted matching attempt and impact. Default to newest matching attempt and return 404 when absent. |

Apply existing JWT and project membership authorization to every read. Scope lookups by project. Public responses expose the committed manifest data and eligible recovery status. Stage payloads remain private until committed. Public S6 subset and F1 job creation contracts remain intact. If authoritative UPM lookup fails, return 503 with code `affected_control_unavailable` and no partial or cached F4 result. Apply this to explicit affected history, detail and compare. T008 approves a mixed-history exception after successful membership authorization: when the affected control lookup is unavailable, return only manual points with HTTP 200. Preserve the existing array by default and set the exposed response header `X-Affected-Unavailable: true`. Clients may request `include_availability=true` to receive an object containing `points` and the boolean `affected_unavailable`. Membership authorization failures retain their existing failure behavior. Merge committed affected references with manual results in the coverage repository, preserving existing filtering and chronological ordering. An explicit manual-only history query, a known manual detail, or a comparison between two known manual snapshots uses the existing repository path. Missing IDs require authoritative lookup before returning 404. Mixed history includes affected points only when authoritative data is available. Explicit affected reads require that data. T029 owns the AI integration seam and C2 compatibility tests. If a committed reference points to a temporarily unavailable AI payload, return 503 with code `affected_payload_unavailable`.

## Coverage and notifications

Extend F3 history, detail and compare with committed affected points, `affected_run_id`, publishing attempt and applicable provenance. Keep existing F3 behavior for manual records. Return partial evidence through affected-run detail without publishing it as an official point.

Terminal notification contains the durable delivery key, recipient, affected-run identity, execution counts, regression flags, generation skips, and optional snapshot link. Include reconnect action for `scm_auth_failed`; its binding-window claim deduplicates across runs. Retry Notification Service acceptance with the same idempotency key. Deduplicate notification records and queueing at the receiver. If SMTP acceptance is ambiguous and the transport cannot deduplicate, retain an inspectable ambiguous delivery state and avoid blind resends. Validate that behavior under T004. The notification authorization point is the commit of its outbox intent in the fenced UPM transaction. Dispatch and retry that committed intent even after a later branch advance. If the branch advances before the intent commits, the stale commit returns `stale_branch_sequence` and creates no notification. Notification Service acceptance time does not determine authorization.

### Notification Service acceptance (T009)

The first release includes durable receiver deduplication. Add a scoped service endpoint, `POST /api/notifications/internal/f4-summaries/`, authenticated with a dedicated configured `X-F4-Notification-Token`. Keep the legacy custom endpoint unchanged. Reuse the existing quota-alert receipt pattern where suitable.

| Direction | Fields |
| --- | --- |
| Request | `idempotency_key`, `project_id`, `binding_id`, `affected_run_id` (nullable for binding-level authentication failure), `user_id` (numeric authorized recipient identity), `kind` (`terminal` or `scm_auth_failed`), `recipient`, `title`, `message` |
| Success | 201 on first durable receipt, 200 on exact replay, with `receipt_id`, `idempotency_key`, `delivery_status` |
| Errors | 400 `invalid_request`, 401 `invalid_service_credentials`, 409 `notification_conflict` for a changed payload under the same key, 503 `notification_unavailable` |

Store the key, canonical payload digest and pending delivery transactionally. Recover an accepted receipt whose dispatch was lost. Deduplicate concurrent acceptances and claim send work atomically. Persist `pending`, `sending`, `sent`, `failed` and `ambiguous` receipt states. Retry confirmed pre-send transient failures with the same receipt. A lost send acknowledgement is ambiguous and requires inspection rather than automatic resend. The receiver does not recheck the branch sequence because the committed UPM intent authorizes historical delivery. T030 owns the receiver endpoint, receipt, dispatch and tests; T004 verifies existing callbacks and sender suppression before release.
