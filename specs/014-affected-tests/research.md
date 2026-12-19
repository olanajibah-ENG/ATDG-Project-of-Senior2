# F4 Planning Research

## Current head and ordering

**Decision.** GitHub's authenticated current branch ref determines eligibility to advance the accepted branch, including force-pushes. Validate the observation against a binding revision after the network read. On concurrent observations, discard the losing revision and reread GitHub. Use the same admission path for webhook and scheduled reconciler. An ETag is valid only for its exact repository/ref request and credential context. A 304 may reuse its cached SHA under the same revision check.

**Rationale.** Arrival time and an ancestry-only test can misorder events. A GitHub read can become stale immediately after it returns. The local revision check prevents an older observation from displacing a newer locally accepted head, and polling converges if the remote changes before another event arrives.

**Alternatives considered.** Arrival timestamps, event `before`, and treating every descendant as current.

## Branch fence and publication

**Decision.** Keep the binding guard, F4 run/attempt control, publication manifest and outbox in UPM's transactional MySQL store. Keep large immutable content in AI MongoDB/GridFS. Lock binding first on admission and publication. Increment branch sequence for verified head changes. Include branch sequence and attempt number in the fence. Readers only expose payloads authorized by the committed manifest. Stale-state cleanup and orphan payload retention are separate from authority to publish.

**Rationale.** The compose deployment runs separate datastores and does not establish Mongo replica-set transactions. A separate guard read followed by a Mongo write leaves a race. A single relational commit can determine publication authority without a distributed transaction. Snapshot staging and notification delivery are replayable after that decision.

**Alternatives considered.** Redis locks as the correctness boundary, naive check-then-write, and introducing Mongo replica-set infrastructure. Existing queue and lock infrastructure remains useful for scheduling.

## F4 lifecycle

**Decision.** Store aggregate F4 status, including `recovery_pending`, in a dedicated status enum and transition table. Index `(status, recovery_deadline)`. Compare current status, attempt number and relevant deadline under the binding and run locks. Keep attempt outcomes and history separate from aggregate state. Preserve the F1 enum and S4 guard, as verified by T007.

**Rationale.** Recovery claims, supersession and deadline sweeps need one authoritative decision. Explicit status also makes failed and pending runs distinguishable in queries.

**Alternatives considered.** Deriving pending status from a deadline alone or adding the status to F1.

## Retries and operational defaults

**Decision.** Preserve specified defaults of three non-superseded attempts, 24-hour recovery windows, 24-hour SCM authentication email throttle, 50% affected-unit threshold, and unresolved-call fallback over 25% with at least three unresolved sites. Plan an initial configurable **5-minute mean reconciler interval**, staggered by binding, and transient backoff starting at **1 minute**, capped at **30 minutes** and bounded by the recovery deadline. Honor GitHub retry signals and distinguish rate limits from invalid credentials. Phase 0 validates volume and calibrates polling, analysis thresholds and the F4 model budget before enablement.

**Rationale.** Bounded scheduling prevents bursts and preserves prompt recovery for typical failures.

**Alternatives considered.** Relying on manual redelivery, polling every binding simultaneously, and retrying credential failures.

## F1 candidate scope and coverage

**Decision.** Plan integration groups on the complete head graph before filtering by directly changed members. Filter both standalone candidates and integration groups after F1 level assignment. Keep unit-only full-project ratio evaluation separately. Start with unit generation enabled and require F5 and a run-wide allocation of model requests. Reuse F1 counters, all-pass requirements for full mode, stored row provenance and the single escalation limit.

**Rationale.** Filtering graph input can hide an unchanged entry, and per-attempt model budgets can multiply spend. Subset rows can differ from full coverage even with complete unit execution evidence.

**Alternatives considered.** Assigning levels in F4, generating gaps in unchanged callers and averaging file percentages.
