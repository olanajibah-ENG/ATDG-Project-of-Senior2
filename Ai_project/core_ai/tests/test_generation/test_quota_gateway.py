from unittest.mock import Mock, call

from django.test import override_settings
from pymongo.errors import ConnectionFailure

from core_ai.ai_engine import llm_client
from core_ai.ai_engine import gateway as gateway_module
from core_ai.ai_engine.gateway import LLMGateway
from core_ai.ai_engine.ledger import QuotaLedger
from core_ai.services.test_generation.llm_facade import LLMFacade, default_client
from core_ai.services.test_generation.records import InMemoryAttemptRepo


# The directory fixture blocks real model calls. These tests replace HTTP itself
# and restore the real client method solely to exercise its attempt boundary.
REAL_CALL = llm_client.LLMClient.call_model_ex
REAL_TEXT_CALL = llm_client.LLMClient.call_model


@override_settings(OPENROUTER_API_KEY="test-key", TESTGEN_EVAL_TAG="")
def test_feature_attempts_are_accounted_across_provider_fallback(monkeypatch):
    client = llm_client.LLMClient
    monkeypatch.setattr(client, "call_model_ex", staticmethod(REAL_CALL))
    monkeypatch.setattr(client, "_ordered_models", lambda model: [model, "fallback"])
    monkeypatch.setattr(client, "_block_remaining", lambda model: 0)
    monkeypatch.setattr(llm_client.time, "sleep", lambda seconds: None)
    failure = Mock(status_code=503, text="Unavailable")
    success = Mock(status_code=200)
    success.json.return_value = {
        "choices": [{"message": {"content": "answer"}}],
        "usage": {"prompt_tokens": 25, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 10}},
    }
    timeline = Mock()
    policy = {"id": 1}
    timeline.lookup.return_value = policy
    timeline.reserve.side_effect = ["first", "fallback", "repair"]
    post = timeline.post
    post.side_effect = [failure, success, success]
    resolver = Mock(resolve=timeline.lookup)
    counters = Mock(reserve=timeline.reserve, settle=timeline.settle, refund=timeline.refund)
    monkeypatch.setattr(gateway_module, "EffectivePolicyResolver", lambda: resolver)
    monkeypatch.setattr(gateway_module, "QuotaCounters", lambda: counters)
    monkeypatch.setattr(llm_client.requests, "post", post)
    entries = []
    monkeypatch.setattr(QuotaLedger, "append", lambda self, entry: entries.append(entry))

    facade = LLMFacade(default_client(owner_id="owner"), InMemoryAttemptRepo(), model="primary",
                       max_tokens=40, gateway_metadata=True)
    jobs = Mock()
    jobs.reserve.return_value = True
    for attempt, purpose in enumerate(("generate", "repair"), start=1):
        result = facade.request(
            jobs=jobs, limit=10, n=attempt, earlier=None, system="system", user="user",
            purpose=purpose, job_id="job", record_id="record", unit_id="a.py::f",
            level="unit", request_hash=purpose, prompt_version="v1",
        )
        assert result.text == "answer"

    assert [(entry["model"], entry["status"]) for entry in entries] == [
        ("primary", "provider_error"), ("fallback", "ok"), ("primary", "ok"),
    ]
    assert [entry["attempt"] for entry in entries] == [1, 1, 2]
    assert [entry["purpose"] for entry in entries] == ["generate", "generate", "repair"]
    assert all((entry["owner_id"], entry["job_id"], entry["record_id"]) == ("owner", "job", "record") for entry in entries)
    expected_fields = {
        "owner_id", "feature", "purpose", "job_id", "record_id", "attempt", "model",
        "input_tokens", "cache_read_tokens", "output_tokens", "estimate_input_tokens",
        "reserve_tokens", "status", "latency_ms", "created_at",
    }
    for entry in entries:
        assert set(entry) == expected_fields
        assert entry["reserve_tokens"] == entry["estimate_input_tokens"] + 40
    assert entries[0]["input_tokens"] is None
    assert (entries[1]["input_tokens"], entries[1]["cache_read_tokens"], entries[1]["output_tokens"]) == (25, 10, 3)
    assert post.call_count == 3
    assert [event[0] for event in timeline.mock_calls] == [
        "lookup", "reserve", "post", "refund",
        "lookup", "reserve", "post", "settle",
        "lookup", "reserve", "post", "settle",
    ]
    assert timeline.refund.call_args_list == [call("first")]
    assert timeline.settle.call_args_list == [
        call("fallback", input_tokens=25, output_tokens=3), call("repair", input_tokens=25, output_tokens=3),
    ]
    assert timeline.reserve.call_args_list == [
        call(owner_id="owner", policy=policy, estimate_input_tokens=entry["estimate_input_tokens"], max_output_tokens=40)
        for entry in entries
    ]


def test_ledger_connection_failure_is_logged(caplog):
    ledger = QuotaLedger(database=Mock(side_effect=ConnectionFailure("offline")))
    ledger.append(dict(owner_id="owner", feature="feature1", purpose="generate", job_id="job",
                       record_id="record", attempt=1, model="primary"))
    assert caplog.records[-1].usage_context["job_id"] == "job"


@override_settings(OPENROUTER_API_KEY="test-key")
def test_legacy_cache_and_ledger_outage_preserve_provider_behavior(monkeypatch, caplog):
    client = llm_client.LLMClient
    monkeypatch.setattr(client, "call_model", staticmethod(REAL_TEXT_CALL))
    monkeypatch.setattr(client, "_block_remaining", lambda model: 0)
    monkeypatch.setattr(client, "_ordered_models", lambda model: ["primary"])
    monkeypatch.setattr(client, "_get_cached", Mock(side_effect=["cached", None]))
    monkeypatch.setattr(client, "_set_cached", Mock())
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{"message": {"content": "fresh"}}]}
    post = Mock(return_value=response)
    monkeypatch.setattr(llm_client.requests, "post", post)
    database = Mock(side_effect=ConnectionFailure("offline"))
    resolver = Mock()
    counters = Mock()
    gateway = LLMGateway(ledger=QuotaLedger(database=database), policy_resolver=resolver, counters=counters)

    assert gateway.call_text("system", "user", feature="documentation") == "cached"
    post.assert_not_called()
    resolver.resolve.assert_not_called()
    counters.reserve.assert_not_called()
    database.assert_not_called()
    assert gateway.call_text("system", "user", feature="documentation") == "fresh"
    post.assert_called_once()
    resolver.resolve.assert_called_once_with("service:documentation")
    counters.reserve.assert_called_once()
    counters.settle.assert_called_once_with(counters.reserve.return_value, input_tokens=None, output_tokens=None)
    database.assert_called_once()
    assert caplog.records[-1].usage_context["owner_id"] == "service:documentation"


@override_settings(OPENROUTER_API_KEY="test-key")
def test_no_effective_policy_passes_through_without_reserving(monkeypatch):
    client = llm_client.LLMClient
    monkeypatch.setattr(client, "call_model_ex", staticmethod(REAL_CALL))
    monkeypatch.setattr(client, "_block_remaining", lambda model: 0)
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{"message": {"content": "answer"}}]}
    post = Mock(return_value=response)
    monkeypatch.setattr(llm_client.requests, "post", post)
    resolver = Mock()
    resolver.resolve.return_value = None
    counters = Mock()
    ledger = Mock()
    gateway = LLMGateway(ledger=ledger, strict_model=True, policy_resolver=resolver, counters=counters)

    result = gateway.call_model_ex(
        feature="feature1", purpose="generate", job_id="job", record_id="record", owner_id="42",
        model="primary", messages=[], estimate_input_tokens=10, max_output_tokens=40,
    )
    assert result["text"] == "answer"
    post.assert_called_once()
    counters.reserve.assert_not_called()
    ledger.append.assert_called_once()
