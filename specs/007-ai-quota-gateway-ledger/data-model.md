# F5 Q1 Data Model — LLM Usage Ledger

`llm_usage` is an append-only MongoDB collection owned by the AI service. `QuotaLedger` appends one document per outbound provider attempt, including failures, and queries entries by job for reconciliation. See the [Q1 specification](spec.md) for the gateway contract.

| Field | Type | Meaning |
| --- | --- | --- |
| `owner_id` | String | Trusted authenticated owner, or the persisted job owner in a worker. |
| `feature`, `purpose` | String | Calling feature and operation. Expected purposes are `generate`, `repair`, and `vision_review`. Vision review is reserved for future calls. |
| `job_id`, `record_id` | String or null | Job and record correlation. Either can be absent when it does not apply. |
| `attempt` | Integer | Logical generation or repair attempt, starting at 1 and shared by its provider retries. |
| `model` | String | Model used for this provider attempt, including fallback selections. |
| `input_tokens`, `cache_read_tokens`, `output_tokens` | Nonnegative integer or null | Provider-reported usage. Input is the total prompt count. Cache reads are a subset of input. Null represents unavailable usage and zero represents a reported zero. |
| `estimate_input_tokens`, `reserve_tokens` | Nonnegative integer | Estimated input and the sum of estimated input plus maximum output tokens. |
| `status` | String | `ok` or `provider_error` in Q1. Q2 introduces `quota_blocked`. |
| `latency_ms` | Nonnegative integer | Elapsed time for the provider attempt in milliseconds. |
| `created_at` | BSON datetime | UTC timestamp for the ledger entry. |

## Reconciliation rules

- Use a non-unique index on `job_id` for job reconciliation. A compound index on `(owner_id, created_at)` is optional if owner-and-time queries are introduced.
- Use a distinct MongoDB `_id` for every entry. The logical `attempt` can repeat within a job and record when the provider retries.
- Calculate job totals from reported input and output values. Include cache-read tokens once through `input_tokens`. Surface missing usage separately when assessing completeness.
- A local response-cache hit creates no ledger entry. A MongoDB write failure preserves the provider outcome and emits a correlated `ERROR` in the AI service logs. Include those errors when checking whether the ledger is complete.
