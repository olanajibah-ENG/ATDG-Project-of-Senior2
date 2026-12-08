# F3 Coverage History — Frontend Tasks

Follow [spec.md](spec.md) and [plan.md](plan.md).

- [ ] **F01** Inspect the existing frontend: project page, API client, auth, chart and table components.
- [ ] **F02** Add the three API calls and mock data. Mocks can be switched off.
- [ ] **F03** Add the Coverage History section with loading, empty, and error states. Depends on F01, F02.
- [ ] **F04** Add the line and branch chart with point information. Verify nulls, `partial`, missing `commit`, local time.
- [ ] **F05** Add snapshot detail with the file table.
- [ ] **F06** Add comparison: choose `a` and `b`, summary, table. Verify all five statuses and null deltas.
- [ ] **F07** Handle 400, 401, 403, 404, 503 as in the spec.
- [ ] **F08** Connect the three live AI API routes. Backend registration and local acceptance were confirmed on 2026-12-08.
- [ ] **F09** Verify SC-001 to SC-004 with the owning Developer and a Reviewer. Verify the no-access state with a different Developer or an Admin. Backend authorization is ready for frontend verification.
