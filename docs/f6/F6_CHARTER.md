# F6 Charter: Frontend UI Testing (Playwright)

Status: authoritative for all F6 specs. Place at `docs/f6/F6_CHARTER.md`. Changes need the owner's approval.
Reference documents (same folder): `F6_Frontend_Testing_Final_Spec_Kit.pdf`, `F6_Frontend_Developer_Handoff_and_API_Contract.pdf`.
If a reference document, this charter, and the running code disagree, STOP and report. This charter's Errata section overrides the PDFs.

## 1. Scope
- Backend only, with Postman / CLI / automated-test verification. No frontend code.
- Targets: public http/https on ports 80 and 443 only. No localhost, private, link-local, or metadata exception, ever.
- `start_cmd` and any arbitrary command execution are permanently excluded.
- No mocks, fake executors, or canned results in product code. InMemory repositories are allowed only in unit tests. Acceptance evidence comes from real Mongo, Redis, Docker, and network.

## 2. Order and gates
- Smoke path first: Specs 01 to 06. Then 07 (Scenario), 08 (AI Scenario Assist). The PDF's standalone `observe` mode is cancelled and `vision` is deferred — see the Phase 3 Errata in §7.
- Three gates per spec, each STOP and wait for approval:
  - Gate A: after `research.md`.
  - Gate B: after specify, clarify, plan, tasks, analyze.
  - Gate C: after implement and verify (`verification.md` complete).
- A spec starts only after the previous spec passed Gate C.

## 3. Spec numbering (continues the existing sequence 001 to 005)
| F6 slice | Folder |
|---|---|
| 01 API foundation | `specs/006-f6-01-api-foundation` |
| 02 Runner | `specs/007-f6-02-runner` |
| 03 Egress and networks | `specs/008-f6-03-egress-network` |
| 04 Executor and worker | `specs/009-f6-04-executor-worker` |
| 05 Artifacts | `specs/010-f6-05-artifacts` |
| 06 Hardening | `specs/011-f6-06-hardening` |
| 07 Scenario | `specs/012-f6-07-scenario` |
| 08 AI Scenario Assist | `specs/013-f6-08-ai-scenario-assist` |
| ~~08 Observe~~ cancelled | — (see §7 Phase 3 Errata) |
| ~~09 AI values~~ deferred | — pending re-scope (see §7 Phase 3 Errata) |
| ~~10 Vision~~ deferred | — out of current scope (see §7 Phase 3 Errata) |
Pass the number explicitly when creating a spec; never rely on auto-numbering. Per-spec files mirror the layout of `specs/005-edge-tests` and add `research.md`, `verification.md`, and `postman/`.

## 4. Ownership and isolation
F6 owns:
- Code: `Ai_project/core_ai/services/frontend_testing/`, `views/frontend_test_views.py`, `serializers/frontend_test_serializer.py`, `celery_tasks/frontend_tasks.py`, `tests/frontend_testing/`.
- Mongo: `frontend_runs`, `frontend_audit`, `frontend_secrets`. GridFS collection: `frontend_artifacts`.
- Redis DB 1, key prefix `f6:`. Celery queue `test_frontend`, task names `f6.*`.
- Compose services and networks named `f6_*`, container label `atdg.f6=1`, env vars `F6_*`.

F6 never touches (Feature 1 owned): `services/test_generation/**`, `models/testgen.py`, `specs/001` to `specs/005`, collections `test_jobs`, `test_records`, `test_attempts`, default GridFS bucket `fs`, Redis DB 0, the default Celery queue, queue `test_sandbox`.

## 5. Shared files (additive edits only)
`urls.py`, `settings.py`, `requirements.txt`, `docker-compose.yml`, `celery_tasks/__init__.py`, and `test_boundaries.py` may be edited only to ADD F6 lines, in clearly marked F6 blocks, each in its own commit with a one-line justification. Never reformat, reorder, or remove existing lines. `UPM_Project/` is not modified by F6.

## 6. Allowed shared reuse
- Call or import ONLY `UpmJWTAuthentication`, `ensure_can_use_project`, and `get_mongo_db`.
- `UpmJWTAuthentication` and `ensure_can_use_project` are imported in exactly one F6 file, the seam module `services/frontend_testing/upm_access.py`, which re-exports them. The boundary-test allowlist names only that file.
- Mirror, never import: the error shape (`{"error":{"code","message","details"}}`), the Repository pattern (interface, Mongo, InMemory, `get_x_repo()` / `set_x_repo()`), the `statuses.py` style, and id prefixes (`fr_` run, `fa_` artifact). F6 has its own id helper.
- F6 adds no new JWT key or UPM URL setting; it reuses what Feature 1 already reads.

## 7. Errata (overrides the PDFs)
- `project_id` is a UUID (UPM routes use `<uuid:project_id>`). Examples such as "42" are illustrative. F6 routes use the uuid converter; the id is stored as a string.
- `ensure_can_use_project` maps UPM 403 and 404 to 404. A non-owner or missing project on POST and list returns 404 `not_found` with `details.resource = "project"`. 401 passes through as 401 `unauthorized`. Any other UPM failure returns 503 `service_unavailable`. The code `forbidden` stays defined but is not used for project access.
- GET run and GET artifact authorize by stored `run.user_id` and path `project_id`; any mismatch returns 404 `not_found`.

### Phase 3 Errata — Spec 08 re-scope (owner-approved, 2026-12-08)
This section overrides the Spec Kit's Spec 08/09/10 plan and the Developer Handoff's "Mode C: observe".

- **Spec 08 = AI Scenario Assist.** The feature suggests `steps[]` drafts from a user-provided `goal` + `target_url` + `ownership_confirmed` (+ optional bounded internal page context). The default flow is `suggest_only`: the API returns a draft for user review/approval, and execution happens **only** when the user posts the approved steps to the existing Spec 07 pipeline (`POST .../frontend-runs` with `mode: "scenario"`). The assist endpoint never creates or dispatches a run.
- **Standalone user-facing `Observe` mode is cancelled.** There is no `mode: "observe"` run, no `forms[]`/`suggested_steps[]` report fields on runs, and no `frontend_runner/modes/observe.py`. Limited page-context collection survives only as an **internal helper/context pack** used by the assist flow — strictly inside the existing security and network boundaries (same L1/L2 URL rules, no private/metadata targets), and **never** via `page.evaluate` or any script evaluation.
- **`Vision` / visual regression is deferred and out of current scope.** No image inputs to any model, no screenshot review, no Spec-10-style observations. Old Spec 09 (AI input values on observe) is likewise deferred pending re-scope; nothing in this errata authorizes it.
- **Existing runtime is unchanged.** `Smoke` (Specs 01–06) and `Scenario` (Spec 07) behavior — endpoints, modes, runner contract, secrets lifecycle — remain intact. Spec 08 adds an assist endpoint and its own bounded context collection; it does not modify run execution.

## 8. Security rules
- Fail closed: Redis or Mongo unavailable returns 503 `service_unavailable`.
- Secrets are stored only in `frontend_secrets` (encrypted, TTL) and never logged or returned.
- Never weaken isolation or skip a security check to make a test pass; report it instead.

## 9. Evidence
Each spec ends with `verification.md` containing raw evidence: requests and responses, `redis-cli` and mongo shell output, test output. A spec without it is not done.
