# S5 API contract — Edge tests

Expected behavior for the [frozen spec](../spec.md). Use the existing authenticated job API. Examples describe acceptance expectations.

## Start an edge-only job

POST /api/analysis/tests/jobs/ with a Bearer token and a JSON body. Substitute the uploaded fixture version and its actual path.

```json
{
  "project_id": "{{project_id}}",
  "version_number": 1,
  "paths": ["registration.py"],
  "levels": ["edge"]
}
```

Read job_id from the existing start response. Edge-only schedules one edge record per eligible source unit. Multiple conditions in Student.enroll still produce one record. A unit baseline used to measure SC-002 is a separate acceptance run. To schedule both levels in one job, send ["unit", "edge"].

## Inspect results

Routes below are relative to /api/analysis/tests/jobs/{{job_id}}/.

| GET | Expected response |
|---|---|
| plan/ | Top-level units, skipped and work_items_count. For an edge-only request, skipped reports no_edge_conditions for an ineligible unit and body_truncated for an unavailable body, with body_truncated taking precedence. Each such unit contributes zero records and zero work items. |
| Job URL itself | Status and progress for the requested levels. For an edge-only request where no edge work qualifies, status=completed, total=done=0 and llm_requests=0. No install or sandbox invocation occurs. In a mixed job with all 21 executable records accepted and 14 pending integration placeholders, `status=completed`, `progress.done=21`, `progress.total=35` and `progress.by_status.pending=14`. |
| records/?level=edge | items and total for the edge level. With only edge requested, records/?level=unit returns an empty list and total=0. Add status=pending to inspect ungenerated records after a budget stop. |
| records/{{record_id}}/ | Inspect level, unit_id, status, test_path, attempts and run. Review `attempts[].changed_assertions` for assertion changes recorded per attempt. For the planted defect, expect test_failed with reason_code=suspected_code_bug, a retained failing assertion and explanation. |
| coverage/ | Existing coverage report; a zero-work job gives available=false and reason=no_ready_tests. The job summary shows null coverage in this case. |
| bundle/ | When accepted tests exist, their edge paths follow tests/generated/edge/test_<unit>__edge.py. Mixed-level bundles retain the distinct unit and edge paths. |

For example, with two eligible units and one straight-line unit without qualifying constructs, an edge-only plan reports 2 work items. The skipped unit appears only in the plan's skipped list with respect to generated work. Record status and measured coverage come from actual execution.

For a job blocked by the shared request limit, the terminal job detail includes a fragment such as `{"status":"completed_with_issues","error":{"code":"request_limit_reached","message":"Model request limit reached."}}`. Assert the code in Postman. The message is illustrative.
