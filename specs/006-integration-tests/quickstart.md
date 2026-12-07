# S6 Postman acceptance

Import the S6 collection in `docs/postman/feature1_s6.postman_collection.json`. Set `base_url`, `token`, `project_id` and `version_number` to the local test service, an owner token and a project version containing both files in `docs/demo_versions/s6_cases/`. Set the two path variables to the paths reported by the uploaded project version.

Run with the S6 application and workers loaded and an image that includes the call-phase coverage plugin. The Compose build target is `testgen_sandbox_image`. The isolated verification image used during development was `autotest-sandbox:py3.10-s6-check`.

1. In **Enrollment**, create the integration job and poll its status until terminal. Inspect the plan for the entry `Student.enroll` and member `Course.add_student`. Inspect the ready record and both covered IDs. Download the bundle and verify the generated integration path, then inspect the test for assertions on both the student's course list and the course roster.
2. In **Subset**, submit the ready record twice. Poll each run until terminal. Confirm distinct run IDs, the same selected record ID and independent results. Check the original job and bundle again.
3. In **Zero work**, submit only the no-call file. Poll until it reports `completed` at `planned` with zero work and requests. Confirm that the coverage response reports `no_ready_tests`.
4. In **Idempotency**, set a fresh `idempotency_key` before the first request and leave it fixed for the replay and conflict requests. Expect 202, 200 with the original job ID, then 409 for a changed selection.
5. In **Cancellation**, first cancel a freshly submitted active job. Poll until `cancelled`, repeat cancellation, and confirm the timestamp is unchanged. If completion wins first, the contract returns 409 and a fresh active job is needed for the successful cancellation case.

Record each job, record and run ID and the observed response codes for T029.
