# S5 acceptance evidence

Registry checkpoint: 438 S4 tests, with the mixed count still at 42. The final local test-generation regression passed 487 tests, with 7 warnings. S5 eligibility updates the mixed count to 35.

Controlled Docker acceptance used scripted model replies and in-memory stores.

| Criterion | Evidence | Result |
| --- | --- | --- |
| SC-002 | Baseline `baseline_040c36e062f6`, edge run `sbx_job_4a24a1aaf762_t_3d2ff78e67_1` | Refusal lines 17 and 19 moved from missing to executed. Branches covered went from 2/4 to 4/4. |
| SC-006 | Job `job_48917fd30817`, record `t_df34ff45f3` | Capacity regression detected at the sixth enrollment. Record was `test_failed / suspected_code_bug`. |

## Manual Postman acceptance — 2026-11-29

Project `6071be02-001b-4c6c-8502-a79d161e6b09`.

| Case | Version and job | Observed result |
| --- | --- | --- |
| 01 — Edge only | v1, `job_b2f1110ebb24` | One ready Edge record, `t_10bf0b245f`. Six tests passed, including duplicate rejection, fifth acceptance and sixth rejection. |
| 02 — Planted capacity defect | v2, `job_86d0f3a4aef9` | `edge-v2` expected the sixth enrollment to return False. The assertion failed and `t_6b744d8ce3` reported `test_failed / suspected_code_bug`. The initial `edge-v1` run `job_66a3d8bd070a` had accepted the defective behavior. |
| 03 — Zero work | v3, `job_e6c665acb5b7` | `completed / planned` with zero records and model calls, no preflight or sandbox, `no_edge_conditions` in the plan and `available: false / no_ready_tests` for coverage. |
| 04 — Unit and Edge | v1, `job_b544384a1a38` | Three ready records: Unit `t_2a47a12fbc` and `t_8b91d93341`, Edge `t_5b5a0f504a`. All five Edge tests passed with `edge-v2`, including fifth acceptance and sixth rejection. |

The downloaded Case 04 ZIP contains the manifest, plan, coverage report, JUnit results, record summary, pytest configuration and these three test files:

- `tests/generated/unit/test_registration_Student___init____unit.py`
- `tests/generated/unit/test_registration_Student_enroll__unit.py`
- `tests/generated/edge/test_registration_Student_enroll__edge.py`

Manual acceptance passed. The final 487-test run used the local primary checkout with `edge-v2`. A final commit SHA is unavailable because these changes are still in the local working tree.
