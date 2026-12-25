from django.conf import settings
import pytest
from core_ai.services.affected_tests.generation import generation_candidates


def test_generation_only_direct_changes_and_integration_with_unchanged_entry(monkeypatch):
    monkeypatch.setattr(settings, "F4_GENERATION_LEVELS", ("unit",))
    monkeypatch.setattr(settings, "F4_MODEL_REQUEST_LIMIT", 0)
    changed, caller = "a.py::changed", "b.py::caller"
    items = [{"unit_id": changed, "level": "unit"}, {"unit_id": changed, "level": "edge"},
             {"unit_id": caller, "level": "unit"}, {"unit_id": caller, "level": "edge"},
             {"unit_id": caller, "level": "integration", "member_unit_ids": [caller, changed]}]
    plan = generation_candidates(items, [], [changed])
    assert len(plan["candidates"]) == 3
    assert {row["reason"] for row in plan["skipped_levels"]} == {"request_limit_reached", "level_disabled"}
    assert not any(row["unit_id"] == caller and row["level"] != "integration" for row in plan["candidates"])

def test_f1_exact_candidate_filter_preserves_planner_levels():
    from core_ai.services.test_generation.generation import planned_work_items
    unit = {"id": "a.py::f", "edge_hints": ["branch"], "file": "a.py"}
    job = {"plan": {"units": [unit], "integration_groups": []}, "levels": ["unit", "edge"],
           "f4_candidates": [{"unit_id": "a.py::f", "level": "edge"}]}
    assert planned_work_items(job) == [(unit, "edge")]


def test_internal_generation_job_uses_billing_owner_and_run_limit(monkeypatch):
    from unittest.mock import Mock
    import pytest
    from core_ai.services.affected_tests import generation_adapter

    monkeypatch.setattr(settings, "F4_GENERATION_ENABLED", True)
    monkeypatch.setattr(settings, "F4_MODEL_REQUEST_LIMIT", 3)
    monkeypatch.setattr(generation_adapter, "generation_authorized", lambda _: True)
    jobs, reader, enqueue = Mock(), Mock(), Mock()
    reader.files_of_version.return_value = []
    jobs.get.return_value = None
    jobs.create_or_replay.side_effect = lambda job: (job, True)
    handoff = {"project_id": "p", "run_id": "r", "attempt_number": 1, "branch_sequence": 1,
               "head_version": 2, "billing_user_id": 42}
    with pytest.raises(generation_adapter.GenerationPending):
        generation_adapter.ensure_generation(handoff, [{"unit_id": "a.py::f", "level": "unit"}],
                                             jobs=jobs, reader=reader, enqueue=enqueue)
    job = jobs.create_or_replay.call_args.args[0]
    assert job["user_id"] == "42"
    assert job["max_model_requests"] == 3
    assert job["skip_snapshot"] is True
    enqueue.assert_called_once_with(job["job_id"])


def test_f4_job_suppresses_snapshot_only():
    from unittest.mock import Mock, patch
    from core_ai.services.test_generation.run_stage import finish

    job = {"job_id": "fixture", "plan": {}, "sandbox": {}, "skip_snapshot": True,
           "final_run_id": "run", "coverage": {"available": True}, "error": None}
    repo, records, executor = Mock(), Mock(), Mock()
    records.counts.return_value = {}
    records.list.return_value = []
    with patch("core_ai.services.test_generation.run_stage.snapshots.get_snapshot_repo") as snapshots:
        finish(job, repo, records, executor)
    snapshots.assert_not_called()
    assert job["coverage"] == {"available": True}
    assert repo.update.call_args.args[1]["snapshot_id"] is None


def test_recovered_attempt_reuses_the_consumed_run_budget(monkeypatch):
    from unittest.mock import Mock
    from datetime import datetime
    import pytest
    from core_ai.services.affected_tests import generation_adapter
    from core_ai.services.test_generation.repo import InMemoryJobRepo

    monkeypatch.setattr(settings, "F4_GENERATION_ENABLED", True)
    monkeypatch.setattr(settings, "F4_MODEL_REQUEST_LIMIT", 1)
    monkeypatch.setattr(generation_adapter, "generation_authorized", lambda _: True)
    jobs, reader, enqueue = InMemoryJobRepo(), Mock(), Mock()
    reader.files_of_version.return_value = []
    handoff = {"project_id": "p", "run_id": "r", "attempt_number": 1,
               "branch_sequence": 1, "head_version": 2, "billing_user_id": 42}
    candidates = [{"unit_id": "a.py::f", "level": "unit"}]
    with pytest.raises(generation_adapter.GenerationPending):
        generation_adapter.ensure_generation(handoff, candidates, jobs=jobs, reader=reader, enqueue=enqueue)
    job_id = enqueue.call_args.args[0]
    assert jobs.reserve(job_id, "first-request", 1)
    with pytest.raises(generation_adapter.GenerationPending):
        generation_adapter.ensure_generation({**handoff, "attempt_number": 2}, candidates,
                                             jobs=jobs, reader=reader, enqueue=enqueue)
    assert enqueue.call_args.args[0] == job_id
    assert jobs.get(job_id)["llm_requests"] == 1
    assert not jobs.reserve(job_id, "second-request", 1)
    jobs.request_cancellation(job_id, datetime.utcnow())
    jobs.finish_cancellation(job_id, {})
    outcome = generation_adapter.ensure_generation({**handoff, "attempt_number": 2}, candidates,
                                                   jobs=jobs, reader=reader, enqueue=enqueue)
    assert outcome["error"]["code"] == "request_limit_reached"
    assert outcome["f4_generation_job_ids"] == [job_id]


def test_recovered_attempt_can_generate_with_remaining_budget(monkeypatch):
    import os
    from datetime import datetime
    from uuid import uuid4
    from unittest.mock import Mock
    from pymongo import MongoClient
    import pytest
    from core_ai.services.affected_tests import generation_adapter
    from core_ai.services.test_generation.repo import MongoJobRepo

    url = os.environ.get("F4_TEST_MONGO_URI")
    if not url:
        pytest.skip("Requires an isolated test MongoDB")
    mongo = MongoClient(url, serverSelectionTimeoutMS=5000)
    db = mongo[f"f4_generation_recovery_{uuid4().hex}"]
    monkeypatch.setattr(settings, "F4_GENERATION_ENABLED", True)
    monkeypatch.setattr(settings, "F4_MODEL_REQUEST_LIMIT", 3)
    monkeypatch.setattr(generation_adapter, "generation_authorized", lambda _: True)
    jobs, reader, enqueue = MongoJobRepo(db.jobs), Mock(), Mock()
    reader.files_of_version.return_value = []
    handoff = {"project_id": "p", "run_id": "r", "attempt_number": 1,
               "branch_sequence": 1, "head_version": 2, "billing_user_id": 42}
    candidates = [{"unit_id": "a.py::f", "level": "unit"}]
    try:
        with pytest.raises(generation_adapter.GenerationPending):
            generation_adapter.ensure_generation(handoff, candidates, jobs=jobs, reader=reader, enqueue=enqueue)
        first_id = enqueue.call_args.args[0]
        assert jobs.reserve(first_id, "request-1", 3)
        jobs.request_cancellation(first_id, datetime.utcnow())
        jobs.finish_cancellation(first_id, {})

        monkeypatch.setattr(settings, "F4_MODEL_REQUEST_LIMIT", 5)
        resumed = {**handoff, "attempt_number": 2}
        with pytest.raises(generation_adapter.GenerationPending):
            generation_adapter.ensure_generation(resumed, candidates, jobs=jobs, reader=reader, enqueue=enqueue)
        second_id = enqueue.call_args.args[0]
        assert second_id != first_id
        assert jobs.get(second_id)["max_model_requests"] == 2
        assert jobs.get(second_id)["f4_run_identity"]["attempt_number"] == 2
        assert jobs.reserve(second_id, "request-2", 2)
        assert jobs.reserve(second_id, "request-3", 2)
        assert not jobs.reserve(second_id, "request-4", 2)
        jobs.update(second_id, {"status": "completed_with_issues"})
        outcome = generation_adapter.ensure_generation(resumed, candidates, jobs=jobs, reader=reader, enqueue=enqueue)
        assert outcome["f4_generation_job_ids"] == [first_id, second_id]
        assert sum(job["llm_requests"] for job in db.jobs.find()) == 3
    finally:
        mongo.drop_database(db.name)
        mongo.close()


def test_f1_gateway_attributes_internal_billing_owner_without_jwt(monkeypatch):
    from unittest.mock import patch
    from core_ai.services.test_generation.llm_facade import default_client

    monkeypatch.setattr(settings, "TESTGEN_EVAL_TAG", "")
    response = {"model": "fixture", "answer": "fixture"}
    with patch("core_ai.ai_engine.gateway.LLMGateway") as gateway:
        gateway.return_value.call_model_ex.return_value = response
        client = default_client(owner_id=42)
        assert client("system", "user", model="fixture", temperature=0, max_tokens=100,
                      purpose="generate", job_id="job", record_id="record", attempt=1) == response
        assert gateway.return_value.call_model_ex.call_args.kwargs["owner_id"] == "42"

@pytest.mark.parametrize("job_outcome, detail", [
    ({"status": "blocked_quota"}, "quota_blocked"),
    ({"status": "failed", "error": {"code": "environment_error"}}, "environment_error"),
])
def test_general_execution_continues_after_generation_quota_stop(monkeypatch, job_outcome, detail):
    from unittest.mock import Mock, patch
    from core_ai.services.affected_tests.runner import run_general

    monkeypatch.setattr(settings, "F4_GENERATION_ENABLED", True)
    monkeypatch.setattr(settings, "F4_MODEL_REQUEST_LIMIT", 2)
    handoff = {"project_id": "p", "binding_id": "b", "run_id": "r", "attempt_number": 1,
               "branch_sequence": 1, "head_version": 2, "head_commit": "a" * 40}
    client, staging = Mock(), Mock()
    client.claim.return_value = {"claim_id": "c", "claim_generation": 1}
    staging.stage.return_value = {"payload_ref": "payload", "payload_digest": "d" * 64}
    compatible = {"record_id": "existing", "job_id": "original", "unit_id": "a.py::f", "level": "unit"}
    work = [{"unit_id": "a.py::f", "level": "unit"}, {"unit_id": "a.py::new", "level": "unit"}]
    impact = {"direct_head_units": ["a.py::new"]}
    result = {"coverage": None, "selected_records": [compatible], "excluded_records": [],
              "generation": {"plan": [], "candidates": [], "generated_records": [], "skipped_levels": [
                  {"unit_id": "a.py::new", "level": "unit", "reason": "quota_skipped"}
              ]}}
    execute = Mock(return_value=result)
    with patch("core_ai.mongo_utils.get_mongo_db", return_value={}), \
            patch("core_ai.services.affected_tests.suite_adapter.get_reader", return_value=Mock()), \
            patch("core_ai.services.affected_tests.runner.prepare_suite", return_value=(
                {"work_items": work}, impact, [compatible], [], [])), \
            patch("core_ai.services.affected_tests.runner.ensure_generation",
                  return_value={"job_id": "f4-generation", **job_outcome}):
        run_general(handoff, client=client, staging=staging, execute=execute)
    execute.assert_called_once()
    assert staging.stage.call_args.args[1]["selected_records"] == [compatible]
    assert staging.stage.call_args.args[1]["generation"]["skipped_levels"][0]["reason"] == "quota_skipped"
    assert staging.stage.call_args.args[1]["generation"]["skipped_levels"][0]["reason_detail"] == detail


def test_generation_skip_reports_actual_f1_limit_and_keeps_disabled_level():
    from core_ai.services.affected_tests.generation import record_generation_outcome

    generation = {"skipped_levels": [{"level": "unit", "reason": "quota_skipped"},
                                      {"level": "edge", "reason": "level_disabled"}]}
    record_generation_outcome(generation, {"status": "completed_with_issues",
                                            "error": {"code": "request_limit_reached"}})
    assert generation["skipped_levels"] == [
        {"level": "unit", "reason": "request_limit_reached", "reason_detail": "request_limit_reached"},
        {"level": "edge", "reason": "level_disabled"},
    ]
