# F5 Q1 — T15 Acceptance Evidence

**Q1: Done.** Linux verification of the current checkout passed all 605 tests in the recorded scope.

## AC1 — Gateway routing

`test_feature_attempts_are_accounted_across_provider_fallback` puts an HTTP spy behind the real OpenRouter client and calls the Feature 1 facade for one generation and one repair. It checks the owner, job, record, purpose, and logical attempt. The simulated first call makes a failed provider attempt followed by a successful fallback. Both rows share the logical generation attempt.

## AC2 — Usage reconciliation and experiment 3

The live smoke run stored one successful provider attempt in the isolated `q1_verification.llm_usage` collection. This is the single-call version of the F5 §8 ledger-accuracy experiment.

| Evidence | Result |
| --- | --- |
| Job ID | `q1-smoke-efb74bfca59944aab59958a13c3278f6` |
| Source | Actual OpenRouter response through the `openrouter/free` router |
| Provider and ledger input | 24 tokens each |
| Provider and ledger output | 56 tokens each |
| Difference | 0 input tokens and 0 output tokens |
| Database | MongoDB job lookup returned one `ok` row. The live check also verified the `job_id` index. |

The HTTP-spy test separately checks the exact 15 application fields before MongoDB adds `_id`, including `reserve_tokens = estimate_input_tokens + max_output_tokens` for every observed attempt. It checks reported cache-read usage as a subset of input.

## AC3 — Failure, retry, and cache behavior

- A separate live call returned HTTP 404 and wrote one `provider_error` row for `q1-smoke-f9c4d4dc3df148f6a4df27082fa9e9de`. The two live calls were issued separately. Fallback within a single logical call was verified using the HTTP spy.
- The cache and MongoDB outage test verifies zero provider calls and zero ledger writes on a local cache hit. A simulated MongoDB failure preserves a fresh provider result and produces a correlated error without another provider call.

## AC4 — Regression scope and reproducibility

The PDF lists 662 tests as a reference. The earlier Windows total of 586 covers all tests under `core_ai/tests/test_generation` and two named suites for the OpenRouter client and code-vs-doc. The original 662 collection command and manifest are unavailable, so the 76-test arithmetic difference cannot be attributed to specific tests. The Windows PDF import workaround allowed the named suites to collect. It did not exclude test modules from that command.

The Feature 1 test fixture pins `TESTGEN_CONTEXT_MODE=graph` and `TESTGEN_UNIT_PROMPT=unit-v4` per test. Individual tests can still exercise `plain`. The Linux command deliberately passes `TESTGEN_CONTEXT_MODE=plain` from outside the suite to verify the fixture isolates the graph expectations.

```powershell
docker exec -w /app -e PYTHONPATH=/tmp/q1-pytest:/app -e TESTGEN_CONTEXT_MODE=plain ai_django_app python -m pytest core_ai/tests/test_generation core_ai/tests/test_llm_client_ex.py core_ai/tests/test_doc_semantic_analyzer.py core_ai/tests/test_behavior_analyzer.py -q --tb=short --disable-warnings
```

`pytest` was installed under `/tmp/q1-pytest` in the test container. The app bind mount covers `/app`, so the two existing S4 demo ZIPs were copied to `/docs/demo_versions/s4_cases` inside the container before the successful run. Linux used the project's Tree-sitter dependencies and normal PDF imports. The resulting **605 passed, zero failures** includes the 19 behavior analyzer tests, including the 14 that failed on Windows before the JavaScript parser could initialize.

## AC5 — Q1 boundary

Q1 adds internal Python accounting and no HTTP routes. The boundary tests restrict Feature 1's imports to the shared gateway modules through the facade and reject direct provider-client imports. The Feature 1 suite exercises existing routes and logical request budgets. [Decision 7](spec.md#implementation-decisions) records when service attribution is permitted and Q2's intended behavior for a service owner without an effective policy.
