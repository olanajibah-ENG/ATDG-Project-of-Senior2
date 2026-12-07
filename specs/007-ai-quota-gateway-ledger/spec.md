# Feature Specification: F5 Q1 — AI Gateway and Usage Ledger

**Status**: Done ([T15 acceptance evidence](t15-evidence.md))  
**Service**: AI (`Ai_project`)  
**Source**: F5 AI Quota Full Specification, sections 3 and 7.1.

## User scenarios

1. A user generates unit, edge, or integration tests. Each model call goes through the shared AI gateway and the generation flow continues to return its current results.
2. A generated test needs repair. Each model call for repair can be traced to the authenticated owner, job, record, and repair attempt.
3. A maintainer compares a job's ledger entries with the usage returned by OpenRouter and can distinguish actual usage from estimates and failed calls.

## Functional requirements

- **FR-001**: Use `LLMGateway.call_model_ex` as the shared AI service entry point. For Feature 1 unit, edge, integration, and repair, `core_ai/services/test_generation/llm_facade.py` invokes models exclusively through the gateway. The gateway delegates OpenRouter communication to the provider client. Route known existing runtime model callers through the gateway and require future runtime callers to use it when added.
- **FR-002**: Take `owner_id` from the validated JWT or authenticated server identity when available. In worker contexts without a request identity, use the owner stored on the job. Carry `feature`, `purpose`, `job_id`, `record_id`, and `attempt` across asynchronous calls. Job and record IDs may be absent for calls outside a test job. Every ledger entry must remain attributable to its owner.
- **FR-003**: Estimate input tokens from the outbound messages with a tokenizer. Carry the estimate and output budget separately. Define `reserve_tokens` as their sum for ledger reporting. Q1 operates in accounting mode and allows calls regardless of quota limits.
- **FR-004**: Append one entry to the MongoDB `llm_usage` collection per provider attempt, including failed attempts. Record the model and actual usage returned by the provider, including cache-read tokens when reported. Count cache-read tokens within input usage, once. Keep estimates separate from actual usage and represent unavailable usage distinctly from reported zero. A local response-cache hit produces zero provider attempts and zero ledger entries.
- **FR-005**: Provide internal append and query operations through `QuotaLedger`. Support querying entries for a job to reconcile actual input and output totals against the provider responses.
- **FR-006**: Preserve the existing Feature 1 generation and repair results, provider error handling, request budgets, and public API contracts. Keep policy management, quota enforcement, HTTP quota endpoints, UI, and notifications in Q2 and Q3.

## Internal contract

```python
class LLMGateway:
    def call_model_ex(
        self,
        *,
        feature: str,
        purpose: str,
        job_id: str | None,
        record_id: str | None,
        attempt: int = 1,
        owner_id: str,
        model: str,
        messages: list,
        estimate_input_tokens: int,
        max_output_tokens: int,
    ) -> LLMResponse: ...
```

The AI service provides `gateway.py`, `ledger.py`, `estimation.py`, and `errors.py` under `core_ai/ai_engine`. The error contract defines `QuotaExceeded`, `ModelUnavailable`, and `GatewayUnavailable`. Q2 uses `QuotaExceeded` when it starts enforcing limits and retains the gateway signature above.

Each ledger entry stores `owner_id`, `feature`, `purpose`, `job_id`, `record_id`, `attempt`, `model`, `input_tokens`, `cache_read_tokens`, `output_tokens`, `estimate_input_tokens`, `reserve_tokens`, `status`, `latency_ms`, and `created_at`. Q1 writes `ok` and `provider_error`. Q2 introduces `quota_blocked` entries for rejected calls.

Expected `purpose` values are `generate`, `repair`, and `vision_review`. The last value is reserved for future vision review calls.

## Acceptance criteria

1. Unit, edge, and integration generation and repair use the gateway for OpenRouter calls. A provider spy verifies gateway routing and owner, job, record, and attempt metadata for at least one generation path and one repair path.
2. For a job with known provider usage, ledger totals match the reported input and output totals. A response with cache-read tokens is counted once in input usage.
3. Provider failures produce `provider_error` entries. A provider retry produces a separate entry, and a response-cache hit produces no provider entry.
4. Verify the current Feature 1 regression suite baseline at implementation time and run the full suite with its existing behavior assertions. The source records 662 tests as a reference count.
5. Q1 adds internal gateway and accounting behavior. The existing HTTP route surface and quota behavior are preserved.

## Implementation decisions

1. **Tokenizer**. Estimate from the outgoing message content and chat framing. Prefer the selected model's tokenizer when available and use a deterministic fallback when it is unavailable. Both paths produce estimates recorded separately from provider usage.
2. **Input tokens**. Store OpenRouter's reported total prompt tokens in `input_tokens`. Store reported `cache_read_tokens` as a subset of that total. Preserve unknown usage as `null` and reported zero as `0`.
3. **Ledger write failures**. Preserve the original provider outcome when MongoDB writes fail. Emit a structured `ERROR` event through the ledger module logger to the AI service logs with correlation metadata. A ledger failure must not trigger another model request. Reconciliation accounts for failed writes reported in those logs.
4. **Owner priority**. Use validated request identity first and the persisted job owner in worker contexts. Derive ownership server-side and disregard caller-supplied owner claims in request data.
5. **Retry ownership**. The provider client owns transport retries and model fallback. Feature 1 owns repair attempts. The gateway never retries. Each provider attempt gets its own ledger entry and shares the logical `attempt` of its generation or repair call.
6. **Error propagation**. The gateway preserves the provider outcome and the error behavior current callers depend on. `QuotaExceeded` is defined in Q1 and is reserved for quota enforcement starting in Q2.
7. **Service attribution**. Use a `service:<feature>` owner only when there is neither a job context nor a trusted user context. A job call uses its persisted `job.user_id` and cannot fall back to a service owner. When trusted user context exists, attribute the call to that user. In Q2, a `service:*` owner with no matching effective policy intentionally passes through enforcement. A user-attributed call always follows that user's effective policy resolution.
