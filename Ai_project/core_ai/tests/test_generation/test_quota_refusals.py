from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import redis
from bson import ObjectId
from rest_framework.test import APIRequestFactory, force_authenticate

from core_ai.ai_engine import llm_client
from core_ai.ai_engine.errors import GatewayUnavailable, QuotaExceeded
from core_ai.ai_engine.gateway import LLMGateway
from core_ai.celery_tasks import testgen_tasks
from core_ai.models.testgen import new_job, new_record
from core_ai.services.evaluation_prompt import evaluation_explanation, llm_judge_exp
from core_ai.services.test_generation import generation, llm_facade, repo
from core_ai.services.test_generation.llm_facade import LLMFacade
from core_ai.services.test_generation.records import InMemoryAttemptRepo, InMemoryRecordRepo
from core_ai.services.test_generation.statuses import JobStatus
from core_ai.views import evaluation_views, testgen_views


REAL_EX = llm_client.LLMClient.call_model_ex
REAL_TEXT = llm_client.LLMClient.call_model


@pytest.fixture
def quota_path(monkeypatch, caplog):
    from django.conf import settings

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "quota-test")
    monkeypatch.setattr(settings, "TESTGEN_EVAL_TAG", "")
    client = llm_client.LLMClient
    monkeypatch.setattr(client, "call_model_ex", staticmethod(REAL_EX))
    monkeypatch.setattr(client, "call_model", staticmethod(REAL_TEXT))
    monkeypatch.setattr(client, "_ordered_models", lambda model: ["primary", "fallback"])
    monkeypatch.setattr(client, "_block_remaining", lambda model: 0)
    monkeypatch.setattr(client, "_get_cached", lambda key: None)
    monkeypatch.setattr(llm_client.time, "sleep", lambda delay: None)
    caplog.set_level("INFO", logger="core_ai.ai_engine.gateway")
    post, resolver, counters, ledger = Mock(), Mock(), Mock(), Mock()
    monkeypatch.setattr(llm_client.requests, "post", post)
    gateway = LLMGateway(policy_resolver=resolver, counters=counters, ledger=ledger)
    llm = LLMFacade(
        lambda system, user, **kwargs: gateway.call_model_ex(
            feature="feature1", owner_id="42", messages=[], estimate_input_tokens=20,
            max_output_tokens=40, **{key: kwargs[key] for key in ("job_id", "record_id", "purpose", "attempt", "model")},
        ),
        attempts := InMemoryAttemptRepo(), gateway_metadata=True,
    )
    jobs = repo.InMemoryJobRepo()
    records = InMemoryRecordRepo()
    unit = {"id": "sample.py::unit", "file": "sample.py"}
    job = new_job(user_id=42, project_id="project", version_number=1, paths=[], levels=["unit"], files=[])
    job.update(status="running", stage="generating", plan={"units": [unit], "skipped": []}, records_created=True)
    jobs.create(job)
    records.create_many([new_record(job["job_id"], unit, "unit")])
    strategy = Mock(prompt_version="test")
    strategy.build_prompt.return_value = ("system", "user")
    strategy.request_hash.return_value = "test-hash"
    monkeypatch.setitem(generation.STRATEGIES, "unit", lambda: strategy)
    monkeypatch.setattr(testgen_tasks, "get_job_repo", lambda: jobs)
    monkeypatch.setattr(testgen_tasks, "get_record_repo", lambda: records)
    monkeypatch.setattr(testgen_tasks, "get_attempt_repo", lambda: attempts)
    monkeypatch.setattr(testgen_tasks, "get_reader", Mock())
    monkeypatch.setattr(testgen_tasks, "LLMFacade", lambda *args, **kwargs: llm)
    monkeypatch.setattr(testgen_tasks.advance_job, "apply_async", enqueue := Mock())
    monkeypatch.setattr(repo, "get_job_repo", lambda: jobs)
    monkeypatch.setattr(testgen_views.records_module, "get_record_repo", lambda: records)
    return SimpleNamespace(
        job_id=job["job_id"], jobs=jobs, attempts=attempts, records=records,
        gateway=gateway, counters=counters, resolver=resolver, ledger=ledger, post=post, enqueue=enqueue,
    )


@pytest.mark.parametrize("usage_available", [True, False])
def test_initial_quota_refusal_blocks_job_and_returns_synchronous_403(
    quota_path, monkeypatch, usage_available,
):
    path = quota_path
    window_start = datetime(2026, 12, 6, tzinfo=timezone.utc)

    def deny(**kwargs):
        raise QuotaExceeded("requests", window_start=window_start)

    path.counters.reserve.side_effect = deny
    path.resolver.resolve.return_value = {
        "id": 3, "scope_type": "global", "scope_value": "",
        "max_requests": 50, "max_input_tokens": None, "max_output_tokens": None,
    }
    used = {"requests": 50, "input_tokens": 25, "output_tokens": 5}
    path.counters.daily_usage.return_value = used
    if not usage_available:
        path.counters.daily_usage.side_effect = GatewayUnavailable("Redis unavailable")
    assert testgen_tasks.advance_job.run(path.job_id)["done"]
    assert path.jobs.get(path.job_id)["status"] in JobStatus.FINAL
    assert path.jobs.get(path.job_id)["llm_requests"] == 0
    path.counters.daily_usage.assert_called_once_with("42", window_start)
    assert path.attempts.list(path.job_id)[0]["quota"] == path.jobs.get(path.job_id)["error"]["quota"]

    database = {"ai_explanations": Mock()}
    database["ai_explanations"].find_one.return_value = {"content": "explanation"}
    monkeypatch.setattr(evaluation_views, "get_mongo_db", lambda: database)
    monkeypatch.setattr(evaluation_explanation, "get_mongo_db", lambda: database)
    monkeypatch.setattr(llm_judge_exp, "LLMGateway", lambda: path.gateway)
    response = evaluation_views.evaluate_explanation(APIRequestFactory().post("/"), str(ObjectId()))
    assert (response.status_code, response.data["error"]["code"]) == (403, "quota_blocked")
    synchronous_quota = response.data["error"]["quota"]

    # Poll after the original window has closed and the live data has changed.
    set_next_day = Mock(return_value=window_start + timedelta(days=1))
    path.counters.current_window = set_next_day
    path.counters.daily_usage.reset_mock()
    path.counters.daily_usage.side_effect = GatewayUnavailable("Old counters unavailable")
    request = APIRequestFactory().get(f"/api/analysis/tests/jobs/{path.job_id}/")
    force_authenticate(request, SimpleNamespace(id=42, is_authenticated=True))
    response = testgen_views.JobDetailView.as_view()(request, job_id=path.job_id)
    assert (response.status_code, response.data["status"]) == (200, "blocked_quota")
    assert response.data["error"]["code"] == "quota_blocked"
    path.counters.daily_usage.assert_not_called()
    set_next_day.assert_not_called()
    if usage_available:
        expected = {
            "owner": "42", "window": {"type": "day", "resets_at": "2026-12-07T00:00:00Z"},
            "effective_policy": {"source": "global", "policy_id": 3},
            "limits": {"requests": 50, "input_tokens": None, "output_tokens": None},
            "used": used,
            "remaining": {"requests": 0, "input_tokens": None, "output_tokens": None},
        }
        assert response.data["error"]["quota"] == expected
        assert synchronous_quota == dict(expected, owner="service:explanation_evaluation")
    else:
        assert synchronous_quota is None
        assert response.data["error"]["quota"] is None
    path.post.assert_not_called()
    assert [entry.args[0]["status"] for entry in path.ledger.append.call_args_list] == [
        "quota_blocked", "quota_blocked",
    ]


def test_fallback_quota_refusal_keeps_provider_error_without_blocking_job(quota_path, caplog):
    path = quota_path
    path.counters.reserve.side_effect = ["first", QuotaExceeded("requests", window_start=datetime.now(timezone.utc))]
    path.post.return_value = Mock(status_code=503, text="provider offline")
    assert testgen_tasks.advance_job.run(path.job_id)["done"]
    path.post.assert_called_once()
    path.counters.refund.assert_called_once_with("first")
    path.counters.daily_usage.assert_not_called()
    attempt, = path.attempts.list(path.job_id)
    assert attempt["outcome"] == "model_unavailable"
    assert attempt["error"] == "HTTP 503 on primary: provider offline"
    assert path.jobs.get(path.job_id)["status"] == "completed_with_issues"
    assert [entry.args[0]["status"] for entry in path.ledger.append.call_args_list] == [
        "provider_error", "quota_blocked",
    ]
    assert any(record.message == "llm_quota_blocked" and record.usage_context["model"] == "fallback"
               for record in caplog.records)


def test_redis_outage_fails_closed_and_exhausts_job_backoff(quota_path, monkeypatch):
    from core_ai.ai_engine.policies import EffectivePolicyResolver

    path = quota_path
    cache = Mock()
    cache.get.side_effect = redis.ConnectionError("Redis unavailable")
    monkeypatch.setattr(path.gateway, "_policy_resolver", EffectivePolicyResolver(cache=cache))

    class Clock(datetime):
        now = datetime(2026, 12, 6, 14)

        @classmethod
        def utcnow(cls):
            return cls.now

    monkeypatch.setattr(llm_facade, "datetime", Clock)
    for delay in (2, 4, 8):
        assert not testgen_tasks.advance_job.run(path.job_id)["done"]
        assert path.enqueue.call_args.kwargs["countdown"] == delay
        Clock.now += timedelta(seconds=delay)
    assert testgen_tasks.advance_job.run(path.job_id)["done"]
    job = path.jobs.get(path.job_id)
    assert (job["status"], job["error"]["code"], job["llm_requests"]) == (
        "completed_with_issues", "environment_error", 0,
    )
    assert path.enqueue.call_count == 3
    assert cache.get.call_count == 4
    path.post.assert_not_called()
    path.ledger.append.assert_not_called()
