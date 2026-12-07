# F5 Q1 Implementation Plan — AI Gateway and Usage Ledger

**Status**: Draft for review  
**Scope**: Implement the internal accounting flow in the [Q1 specification](spec.md).

## 1. Establish the baseline

- Run the current Feature 1 regression suite and record its collected and passing counts. Use 662 as the source reference and record the measured count for this checkout.
- Inventory runtime model callers and distinguish them from offline evaluation scripts. Trace generation and repair through `core_ai/services/test_generation/llm_facade.py` and identify the provider client's HTTP attempt, fallback, retry, and local cache boundaries.
- Record how authenticated identity enters each request and how the job owner is persisted for asynchronous workers. Capture the current caller-visible result, error, and request-budget behavior before wiring the gateway.

**Done when** the measured baseline, runtime caller inventory, and behavior to preserve are recorded.

## 2. Build the gateway and accounting components

- Build and verify the components in this order under `core_ai/ai_engine`: `errors.py` → `estimation.py` → `ledger.py` → `gateway.py`. Start caller migration in phase 3 after component verification. Preserve the keyword-only gateway signature from Q1. Reuse the current OpenRouter provider client and the AI service's MongoDB access conventions.
- Estimate tokens from the outbound messages and framing using the selected model's tokenizer when available and a deterministic fallback otherwise. Record the estimate and output budget separately from actual usage. Use the estimate plus the output budget for `reserve_tokens`.
- Normalize provider usage at the individual HTTP attempt boundary. Record the actual attempted model, latency, timestamp, status, and available usage. Treat cache-read tokens as part of the provider's input total and preserve the distinction between missing usage and zero.
- Give the gateway access to per-attempt outcomes while the provider client retains retry and fallback ownership. Append an entry for every provider attempt, including failures, and skip ledger writes on local response-cache hits. A failed MongoDB write emits a structured `ERROR` through the ledger module logger and preserves the provider result or error. Include correlation metadata for reconciliation.

**Done when** all four components pass isolated verification and caller migration is ready to begin.

## 3. Wire runtime callers

- Switch the Feature 1 facade to the gateway for unit, edge, and integration generation and repair. Propagate `generate` or `repair`, the authenticated owner or stored job owner, the job and record IDs, and the logical attempt. Reuse the logical attempt across provider retries for the same call.
- Migrate the other known runtime callers identified in the baseline. Resolve identity from trusted request or worker context. Keep the existing provider error mapping and caller-visible results. Define `QuotaExceeded` in the shared error module for Q2.
- Provide internal append and job query operations for ledger reconciliation. Q1 verification uses those operations and the existing public entry points.

**Done when** the Feature 1 facade and inventoried runtime callers use the gateway with trusted owner metadata and preserve their existing results and errors.

## 4. Verify the slice

| Checkpoint | Evidence to capture |
| --- | --- |
| Baseline | Actual Feature 1 test counts, runtime caller inventory, and preserved behavior. |
| Provider path | Spy evidence from at least one generation and one repair path, including owner, job, record, and logical attempt metadata. |
| Accounting | Exact job totals from mocked provider usage, including cache-read tokens, missing versus zero usage, retry and failure entries, and a local cache hit with zero provider calls and ledger entries. |
| Ledger outage | A simulated write failure preserves the original provider outcome, emits a correlated AI service log, and causes zero additional provider requests. |
| Regression | Full Feature 1 suite results, existing request budget and error behavior, and preserved HTTP routes. |

**Done when** every checkpoint has recorded evidence and the Feature 1 regression suite passes.

## Files

| Change | Files |
| --- | --- |
| Add | `core_ai/ai_engine/errors.py`, `core_ai/ai_engine/estimation.py`, `core_ai/ai_engine/ledger.py`, `core_ai/ai_engine/gateway.py` |
| Update | `core_ai/services/test_generation/llm_facade.py`, the existing OpenRouter client for per-attempt outcomes, and runtime callers identified in phase 1 |

## Risks and verification

- **Facade migration**. A generation or repair path may bypass the gateway or change the existing request budget or error mapping. Verify routing with the provider spy and run the Feature 1 regression suite.
- **Provider usage and ledger availability**. Verify normalization against captured or mocked OpenRouter usage shapes, including missing usage and cache-read fields. Simulate a MongoDB write failure during call processing and verify the original outcome, correlated error log, and provider call count.

## Task breakdown

After plan approval, `tasks.md` will turn phases 1–4 into small, numbered checkbox tasks in dependency order. Each phase's completion criterion becomes a verification task.
