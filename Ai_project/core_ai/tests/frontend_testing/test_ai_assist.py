"""Unit tests for Spec 08 ai_assist orchestrator (fake LLM seam only)."""

import json
from unittest.mock import Mock, patch

import pytest

from core_ai.services.frontend_testing import ai_assist, llm_access
from core_ai.services.frontend_testing.errors import ApiError


VALID_STEPS_JSON = json.dumps({"steps": [
    {"action": "goto", "url": "/login"},
    {"action": "fill", "target": {"label": "Password"},
     "value": "${secret:TEST_PASS}"},
    {"action": "click", "target": {"role": "button", "name": "Sign in"}},
    {"action": "expect_url", "contains": "/secure"},
]})


class FakeRedis:
    def __init__(self, counts=None):
        self.counts = counts or {}
        self.ttl_value = 3600

    def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def expire(self, key, ttl):
        return True

    def decr(self, key):
        self.counts[key] = self.counts.get(key, 0) - 1
        return self.counts[key]

    def ttl(self, key):
        return self.ttl_value


@pytest.fixture
def fake_redis():
    r = FakeRedis()
    with patch.object(ai_assist, "_get_redis", return_value=r):
        yield r


def _answer(text=VALID_STEPS_JSON):
    return {"text": text, "model": "test/model",
            "prompt_tokens": 10, "completion_tokens": 20}


def test_suggest_happy_path(fake_redis):
    with patch.object(llm_access, "suggest_steps", return_value=_answer()) as call:
        out = ai_assist.suggest(
            target_url="https://example.com", goal="log in",
            secret_names=["TEST_PASS"], context_mode="none",
            owner_id="u1")
    assert [s["action"] for s in out["suggested_steps"]] == [
        "goto", "fill", "click", "expect_url"]
    assert out["suggested_steps"][1]["value"] == "${secret:TEST_PASS}"
    assert out["warnings"] == []
    assert out["usage"]["calls"] == 1
    # exactly one model call
    assert call.call_count == 1


def test_suggest_accepts_markdown_fenced_json(fake_redis):
    fenced = "```json\n" + VALID_STEPS_JSON + "\n```"
    with patch.object(llm_access, "suggest_steps", return_value=_answer(fenced)):
        out = ai_assist.suggest(
            target_url="https://example.com", goal="g",
            secret_names=["TEST_PASS"], context_mode="none", owner_id="u1")
    assert len(out["suggested_steps"]) == 4


def test_suggest_rejects_invalid_json(fake_redis):
    with patch.object(llm_access, "suggest_steps",
                      return_value=_answer("not json at all")):
        with pytest.raises(ApiError) as ei:
            ai_assist.suggest(target_url="https://example.com", goal="g",
                              secret_names=[], context_mode="none",
                              owner_id="u1")
    assert ei.value.code == "assist_invalid"


def test_suggest_rejects_steps_failing_validator(fake_redis):
    bad = json.dumps({"steps": [{"action": "evaluate", "script": "x"}]})
    with patch.object(llm_access, "suggest_steps", return_value=_answer(bad)):
        with pytest.raises(ApiError) as ei:
            ai_assist.suggest(target_url="https://example.com", goal="g",
                              secret_names=[], context_mode="none",
                              owner_id="u1")
    assert ei.value.code == "assist_invalid"


def test_suggest_rejects_undeclared_secret_ref(fake_redis):
    # ${secret:OTHER} is not in secret_names → validator rejects.
    bad = json.dumps({"steps": [
        {"action": "fill", "target": {"label": "P"},
         "value": "${secret:OTHER}"}]})
    with patch.object(llm_access, "suggest_steps", return_value=_answer(bad)):
        with pytest.raises(ApiError) as ei:
            ai_assist.suggest(target_url="https://example.com", goal="g",
                              secret_names=["TEST_PASS"], context_mode="none",
                              owner_id="u1")
    assert ei.value.code == "assist_invalid"


def test_suggest_quota_exceeded_maps_429(fake_redis):
    with patch.object(llm_access, "suggest_steps",
                      side_effect=llm_access.LLMQuotaExceeded("quota")):
        with pytest.raises(ApiError) as ei:
            ai_assist.suggest(target_url="https://example.com", goal="g",
                              secret_names=[], context_mode="none",
                              owner_id="u1")
    assert ei.value.code == "rate_limited"


def test_suggest_unavailable_maps_503(fake_redis):
    with patch.object(llm_access, "suggest_steps",
                      side_effect=llm_access.LLMUnavailable("down")):
        with pytest.raises(ApiError) as ei:
            ai_assist.suggest(target_url="https://example.com", goal="g",
                              secret_names=[], context_mode="none",
                              owner_id="u1")
    assert ei.value.code == "service_unavailable"
    assert ei.value.details.get("code") == "assist_unavailable"


def test_daily_quota_limit_429(fake_redis):
    from django.test import override_settings
    fake_redis.counts[ai_assist._daily_quota_key("u1")] = 20
    with override_settings(F6_AI_DAILY_LIMIT=20):
        with pytest.raises(ApiError) as ei:
            ai_assist._check_and_count_daily("u1")
    assert ei.value.code == "rate_limited"
    # counter compensated back down
    assert fake_redis.counts[ai_assist._daily_quota_key("u1")] == 20


def test_daily_quota_redis_down_503():
    with patch.object(ai_assist, "_get_redis",
                      side_effect=Exception("redis down")):
        # _get_redis raises non-RedisError here → wrapped below
        pass
    import redis
    with patch.object(ai_assist, "_get_redis",
                      side_effect=redis.RedisError("down")):
        with pytest.raises(ApiError) as ei:
            ai_assist._check_and_count_daily("u1")
    assert ei.value.code == "service_unavailable"


def test_normalize_secret_names():
    assert ai_assist.normalize_secret_names(None) == []
    assert ai_assist.normalize_secret_names(["A_B", "A_B", "C1"]) == ["A_B", "C1"]
    with pytest.raises(ApiError):
        ai_assist.normalize_secret_names(["lowercase"])
    with pytest.raises(ApiError):
        ai_assist.normalize_secret_names(["${secret:X}"])
    with pytest.raises(ApiError):
        ai_assist.normalize_secret_names("NOT_A_LIST")
    with pytest.raises(ApiError):
        ai_assist.normalize_secret_names([f"N{i}" for i in range(21)])
