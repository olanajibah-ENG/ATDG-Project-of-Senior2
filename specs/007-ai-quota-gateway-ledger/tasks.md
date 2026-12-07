# F5 Q1 Tasks — AI Gateway and Usage Ledger

Follow the four phases in [plan.md](plan.md) and the requirements in [spec.md](spec.md). Mark each task complete when its Done criterion is met.

## 1. Establish the baseline

- [ ] **T01 — Measure the Feature 1 regression baseline.** Done when the suite command and collected, passed, failed, and skipped counts are recorded for this checkout.
- [ ] **T02 — Inventory runtime model callers and provider boundaries.** Done when the inventory identifies generation and repair paths, other known runtime callers, and where provider attempts, retries, fallback, and local cache hits occur. Identify offline tooling separately.
- [ ] **T03 — Trace trusted identity and existing behavior.** Depends on T02. Done when each caller has a documented identity source and expected result and error behavior, and Feature 1 request-budget behavior is recorded.

## 2. Build the gateway and accounting components

- [ ] **T04 — Define the shared errors in `errors.py`.** Depends on T03. Done when `QuotaExceeded`, `ModelUnavailable`, and `GatewayUnavailable` are defined and importable.
- [ ] **T05 — Add input estimation in `estimation.py`.** Depends on T04. Done when estimation uses the outbound messages and chat framing and both the model tokenizer and deterministic fallback paths are verified.
- [ ] **T06 — Add MongoDB append and job queries in `ledger.py`.** Depends on T05. Done when entries can be appended and queried by job, unknown usage remains distinct from zero, and write failures produce a correlated structured error in AI service logs.
- [ ] **T07 — Expose per-attempt outcomes from the OpenRouter client.** Depends on T02 and T06. Done when success and failure outcomes are observable for each outbound provider attempt and checks confirm the existing retry, model fallback, and local response-cache behavior.
- [ ] **T08 — Implement `LLMGateway.call_model_ex` in `gateway.py`.** Depends on T04–T07. Done when the specified signature delegates provider calls, records one entry per attempt with the logical attempt metadata and normalized usage, and adds zero provider retries. Verify the components in isolation before migrating callers.

## 3. Wire runtime callers

- [ ] **T09 — Route Feature 1 generation through the gateway.** Depends on T08. Done when the unit, edge, and integration generation paths use the existing facade to call the gateway with `generate` and trusted owner and job metadata, with existing error behavior preserved.
- [ ] **T10 — Route Feature 1 repair through the gateway.** Depends on T09. Done when repair uses the facade with `repair` and the correct job, record, owner, and logical attempt, with existing repair budgets and error behavior preserved.
- [ ] **T11 — Migrate other inventoried runtime callers.** Depends on T03 and T08. Done when each identified caller uses the shared gateway with trusted identity and preserves its caller-visible result and error behavior. If the inventory contains only Feature 1, record that no additional runtime callers were identified.

## 4. Verify the slice

- [ ] **T12 — Verify generation and repair routing.** Depends on T09 and T10. Done when a provider spy verifies gateway routing and owner, job, record, and attempt metadata for at least one generation and one repair path.
- [ ] **T13 — Reconcile usage and verify cache and retries.** Depends on T08 and T12. Done when ledger totals match mocked provider usage, cache-read tokens are counted once, missing and zero usage remain distinct, retries and failures have separate entries, and a local cache hit produces zero provider calls and ledger entries.
- [ ] **T14 — Verify MongoDB outage handling.** Depends on T08. Done when a simulated ledger write failure preserves the provider result or error, emits the correlated log event, and causes zero additional provider calls.
- [x] **T15 — Run final regression and capture acceptance evidence.** Depends on T01 and T11–T14. Done when the Feature 1 suite passes, its counts are compared against the baseline, the HTTP routes, request budgets, and error behavior are verified against Q1, and evidence for all five acceptance criteria in spec.md is saved. See [T15 evidence](t15-evidence.md).
