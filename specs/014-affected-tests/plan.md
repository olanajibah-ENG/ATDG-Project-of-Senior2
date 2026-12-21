# Implementation Plan — F4 Affected Tests on GitHub Push

**Design target**: `014-affected-tests` · **Date**: 2026-12-13 · **Spec**: [spec.md](spec.md)

**Integration baseline**: `feature/development` at `6f6b23ba23f35df43763da01c9c34cc2434c41c9`. T001 passed on 2026-12-18.

## Summary

Extend UPM's GitHub webhook and connect flow. Verify the current tracked ref asynchronously, allocate a monotonic branch sequence, and sync and analyze a numbered version pinned to its SHA. AI computes impact and executes compatible tests on that version, generates eligible gaps through F1 and F5, and prepares coverage and a terminal summary. A UPM-owned transactional publication check coordinates authority across heads and attempts.

## Technical Context

| Area | Approach |
| --- | --- |
| Stack | Existing Django/DRF services, Celery and Redis, UPM MySQL 8 and AI MongoDB/GridFS. Python 3.10 and pytest in the existing sandbox image. |
| Cross-service consistency | InnoDB branch guard, run state, committed output references and outbox in UPM. AI holds immutable run payloads and coverage data in MongoDB. The committed manifest controls visibility. |
| Acceptance latency | Return 202 after broker acknowledgement on the existing webhook path. Compare, branch verification, source fetch and analysis are asynchronous. |
| Background work | Add UPM Celery Beat and dedicated periodic task routing. The checked-in UPM worker consumes the uploads queue and has no Beat service. Reconcile signed bindings and dispatch durable outbox work. A separate expiry task runs without SCM credentials. Workers poll and re-enqueue across stages. |
| Read APIs | Existing AI JWT and project membership checks. Internal UPM/AI endpoints use configured service credentials. |
| Testing | Django service and contract tests, real MySQL concurrency tests, GitHub and notification fakes, fake LLM, and sandbox fixture acceptance. |

## Constitution Check

The constitution governs F1. F4's GitHub entry point and coordinator stay outside F1. AI uses explicit, narrow adapters around F1 planner, artifact validation, sandbox and generation entry points. Review the existing package import boundary before exposing these adapters. Avoid new feature-specific dependencies inside F1. The only planned F1 behavior extensions are internal work-item restriction and budget propagation as needed, and suppressing its snapshot writer for F4-generated work.

Preserve trusted acceptance evidence and public F1/S6 contracts. Head-specific F4 results do not reclassify the original records. Official F1 reports use the existing all-pass rule. F4 coverage provenance records whether rows came from subset or full measurement or a baseline. Reuse the shared graph and existing F5 quota and ledger path, with no direct provider calls. Never pass repository credentials, service keys or webhook secrets into a sandbox. The F4 lifecycle and transitions are independent of F1 and S4.

**Design re-check**: These boundaries are maintained by the planned contracts and storage split. Phase 0 remains pending and feature implementation requires the approved integration baseline.

## Source Layout

| Service | Existing touchpoints and proposed additions |
| --- | --- |
| UPM | `UPM_Project/core_upm/views/github_views.py`, `services/github_service.py`, repository/version models, `celery_tasks/upload_tasks.py`, `views/upload_complete_view.py`, URLs and internal authentication. Add F4 admission/control, relational models, version binding, reconciliation and outbox tasks inside `core_upm`. |
| AI | New F4 orchestration inside `Ai_project/core_ai/services/affected_tests/` with AI routes, serializers and Celery entry points in `core_ai`. Reuse `services/test_generation/`, `ai_engine/gateway.py`, `services/coverage_history/` and the existing membership path. Extend F3 reads to resolve committed affected snapshots. |
| Notification Service | Use the existing service. Add the dedicated authenticated F4 summary acceptance endpoint with durable F4 idempotency. Reuse the existing quota-alert receipt pattern where suitable. The current custom path creates work per request and the email worker sends before recording success. |

## Implementation Order

| Phase | Work and exit condition |
| --- | --- |
| 0 | Preserve and execute [T001–T011](tasks.md) on the designated integration branch. Capture service contracts, notification topology, fixture strategy and pinned toolchain. |
| P0 + P1A | Thin internal slice: signed webhook → verified admission and pinned version → one fixture subset → fenced official publication. Establish binding sequence, run/attempt control, stage claims, manifest and a narrow handoff intent. Prove race behavior before building recovery. |
| P1B | Add reconciler, independent expiry, stalled-attempt redispatch and recovery handoff for broker downtime. Keep F4 disabled for real projects until P1B is complete. Implement notification outbox delivery with the P5 summary according to the T009 receiver contract. |
| P2 | Reuse version-scoped analysis. Map base/head hunks, deletions and renames. Traverse reverse extracted calls, record uncertain calls and evaluate fallback. Show saved impact and determinism. |
| P3 | Plan compatible winners, stage isolated test identities and execute against pinned source. Preserve original evidence and expose attempt-specific outcomes. Exercise collision, supersession and partial failure races. |
| P4+P5 | Use F1's plans, enabled levels, per-run budget and F5 admission. Integrate row eligibility, full fallback and committed coverage visibility. Verify one terminal notification and no stale publications. |

## Release Cut and Estimate Gate

Technical scope selected on 2026-12-18 under the user's delegated design decision. The original three-to-four-week target predates the transaction design. The estimates below are engineering planning ranges, with no confirmed staff availability or independent service-owner commitment.

Ship the internal P1A slice first. Retain binding sequence, run/attempt control, stage claims, transactional manifest publication, P1B recovery, P2/P3 execution and P5 coverage and notification guarantees in the release. Include F4-specific receiver idempotency and ambiguous SMTP handling. Keep the outbox scoped to F4 handoff, cleanup and terminal intent. F4 generation remains off until T002 verifies F5 and an authorized positive budget is configured. Keep the default unit-only generation policy. Public rollout remains gated by T032.

Use staggered polling and rate-limit backoff. T006 determines whether ETag is necessary for the observed API budget; defer its optimization when that budget is met without conditional requests. Preserve the publication fence and 503 for explicit affected F3 reads. After project membership is verified, mixed history may return manual points with the availability indicator defined in the AI contract.

### T010 Estimate and Dependencies

| Workstream | Engineering effort (person-days) | Dependency |
| --- | ---: | --- |
| UPM | 8–13 | Control, signing, version sync, outbox, recovery and Beat |
| AI | 10–16 | Thin slice, impact, execution, generation, coverage and staging cleanup |
| F3/C2 | 2–4 | Manifest read seam, manual compatibility and outage behavior |
| Notification Service | 3–5 | Scoped receiver receipt, delivery recovery and ambiguity handling |
| Integration and release validation | 4–6 | Cross-service fixtures, race tests and rollout verification |
| Total | 27–44 | Parallel work where contracts permit |

With two effective full-time engineers and timely coordination, allow approximately 3–5 calendar weeks; with one, approximately 6–9 weeks. These are planning estimates, not committed dates. T010 still requires confirmation of available capacity, release ownership and acceptance of the target dates. The user confirmed delegated service-owner authority and approved the T008/T009 contracts, including the revised mixed-history fallback. The selected release scope is the full implemented backend, with public enablement, actual provider generation and SMTP deferred until their production configuration has been validated. Final backend acceptance disposition for T010: the owner delegated the decision to retain the planning ranges above and defer actual deployment staffing and launch dates until the planned production activation. This closes T010 for backend integration by explicit scope deferral; the ranges remain estimates and are not represented as historical staffing commitments. Before production rollout, confirm the activation owner, staffing and calendar, and verify real credentials, provider policy and SMTP.

## Settings and Rollout

T012a centralizes typed settings with validation on the owning service. Proposed new defaults are planning values until reviewed in T010/T011. Each binding starts with `f4_enabled=false`. Require a signed and explicitly enabled binding for F4 admission and reconciliation. Enable the test fixture explicitly. Keep model calls disabled when quota enforcement is unavailable or no approved positive request budget is configured.

| Owner | Settings and starting values |
| --- | --- |
| UPM | Claim takeover lease 900 seconds. Three non-superseded attempts. Recovery window 24 hours. Initial active-attempt stall period 30 minutes, with three same-attempt redispatches without progress. SCM-auth email window 24 hours. Secret overlap 24 hours. Mean polling interval 5 minutes, staggered. Transient backoff starts at 1 minute and caps at 30 minutes, bounded by polling policy and the recovery deadline. F4 required-source file ceiling `F4_MAX_SOURCE_FILE_BYTES` initially 2 MiB. |
| AI | Affected-unit threshold 50%, strict greater-than. Unresolved-call threshold 25%, strict greater-than, with a minimum of 3 unresolved sites. Enabled generation levels `["unit"]`. Configurable run-wide model budget, unset by default so it must be explicitly approved and configured before model generation. Orphan staging grace period 7 days. Internal F4 source JSON request ceiling `F4_MAX_SOURCE_REQUEST_BYTES` initially 32 MiB. |

Treat the 900-second claim lease as an initial setting. Before enabling a stage, validate that the configured lease exceeds its worst-case operation duration under bounded timeouts and retries. Use separate stable operation keys for bounded sandbox or model batches when a stage cannot fit. Keep the model request budget shared across batches and attempts. Emit a takeover event with stage, elapsed time and old/new claim generations. Track takeovers with evidence of continued activity from the previous holder, such as an overlapping worker execution or stale commit, and distinguish those from unknown worker liveness. Review rates and stage durations before retaining the default.

## Critical Path and Invariants

1. UPM fetches the current ref outside the transaction. Apply an observation only if its returned SHA matches the candidate and the binding's observed control revision is still current. On conflict, reread GitHub and retry within the request budget. Treat stale observations as recoverable reconciliation work. Equal head observations are idempotent. A verified different SHA increments the branch sequence even for a force-push back.
2. In one UPM transaction, lock the binding first and update the branch sequence, new/current run or handoff intent, and cancellation/cleanup intent. A same-head retry advances only the attempt number. Cleanup reflects supersession in stored run states after the sequence cutoff. Until cleanup finishes, derive stale active/pending visibility from the authoritative binding revision. Terminal historical publications committed before the cutoff remain readable.
3. AI stages immutable result and snapshot payloads before asking UPM to publish. In the UPM transaction, write-lock the same binding and run control, validate branch sequence, current attempt and active state, then commit the payload reference and any baseline/notification intent. An old worker can neither publish a payload nor move the current baseline by slipping between a read check and an AI Mongo write.
4. Public F4 and F3 coverage readers use the committed manifest. A failed or fenced-out staging write cannot leak through an unrestricted Mongo coverage query. Authorization for terminal notification is the fenced UPM commit of the outbox intent. Dispatch and retry committed intents with their durable idempotency key even after a later branch advance.

## Deliverables

[Research](research.md) · [Data model](data-model.md) · [UPM contract](contracts/upm.md) · [AI contract](contracts/ai.md) · [Quickstart](quickstart.md)

This plan ends at Phase 1 design. Preserve the current Phase 0 gates when task generation runs.
