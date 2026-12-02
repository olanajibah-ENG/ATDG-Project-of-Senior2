# S5 quickstart — Verify edge tests

Use this guide after implementation. Record observed values alongside the expectations below.

## 1. Verify the implementation baseline

At T000, record the intended remote branch and the S4 close SHA reachable from it. Verify that SHA includes the required_imports fix for package-local imports and its regression case. Start the clean 005-edge-tests implementation branch at that SHA. Keep the exploratory worktree separate.

At the registry-only checkpoint run the original suite from the S4 project environment:

```powershell
docker exec ai_django_app python -m pytest core_ai/tests/test_generation -q
```

Record the registry SHA and the result (expected 438 passed with the original assertions). After FR-002, check 14 unit + 7 edge + 14 integration placeholders = 35 planned and created records for the mixed fixture. The registry-only expectation is 42.

## 2. Measure SC-002 and SC-006

Use the two registration.py versions described in the [acceptance fixture](spec.md#acceptance-fixture). Use scripted FakeModel replies, in-memory repositories and the real DockerExecutor. Keep the model replies fixed and collect pytest and coverage output from the executor. Run the same file path and sandbox configuration for the baseline and edge measurements.

| Run | Exercise | Capture and verify |
|---|---|---|
| Correct version, hand-written baseline | Enroll a new student once in one course and assert success. | Record source version, run ID, registration.py branches_covered and missing_lines. Identify the two distinct return False lines in Student.enroll. Both must be missing. |
| Same correct version, edge-only | Script an edge test that accepts five distinct courses and rejects the sixth. Exercise duplicate enrollment while a seat is still available. | Record job, record and run IDs. Verify ready and acceptance evidence. Both refusal lines must now appear in executed_lines and the file's branches_covered must exceed the baseline. |
| Planted version, edge-only | Change the capacity comparison from >= to >. Use the same sixth-course assertion. Script the repair analysis to identify the contract violation. | Capture the observed pytest failure, the retained assertion, explanation, attempt history and test_failed / suspected_code_bug. The failed record has no acceptance evidence. |

Keep both sets of line numbers and both branch counts in the acceptance note. A job-wide coverage percentage cannot identify which refusal paths actually ran.

## 3. Try the API manually in Postman

1. Upload the correct registration fixture to the demo project. Save the returned project ID, the actual uploaded version number and the relative source path. Set Bearer authentication on the collection.
2. Send POST /api/analysis/tests/jobs/ with the [edge-only request body](contracts/api.md#start-an-edge-only-job). Save the returned job_id. Poll GET /api/analysis/tests/jobs/{{job_id}}/ until status is terminal.
3. Under that job URL, open plan/ and records/?level=edge. Locate Student.enroll, copy its record ID and open records/{{record_id}}/. Inspect test_code, run and evidence. Check records/?level=unit reports total=0.
4. Open coverage/ and download bundle/ for the successful run. Locate the accepted edge file under tests/generated/edge/ and match it to the record's test_path.
5. Repeat with the planted version and inspect the sixth-enrollment assertion and reason_code. Save the actual response if a live model generates a different assertion. The reproducible acceptance measurement is the controlled run in section 2.
6. For an edge-only zero-work check, upload a file containing only a public function that returns its argument. Inspect plan/ for no_edge_conditions, then verify work_items_count=0, completed, zero model calls, an empty records list and coverage reason no_ready_tests.
7. For mixed levels, submit ["unit", "edge"] on the correct version. Check both level filters, distinct generated paths for the same eligible unit, collection in the combined final run and acceptance in the bundle. For a mixed job including integration placeholders, use terminal status to end polling even when done is below total.

On a controlled budget-stop run, inspect error.code=request_limit_reached and records/?level=edge&status=pending. Retain job and record IDs with the response. With 14 unit generations, 12 unit repairs, a limit of 30 and no cache hits, exactly three of seven edge records remain pending.
