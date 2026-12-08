"""
Unit tests for F6 rate limiter (Spec 06 contract).

Limits: 1 active run/user (Mongo), 20 runs/day/user (Redis f6:day:*),
5 runs/hour/target-host (Redis f6:host:*). Fail closed → 503.
"""

import pytest
from unittest.mock import Mock, patch
from redis.exceptions import RedisError

from core_ai.services.frontend_testing.rate_limiter import RateLimiter
from core_ai.services.frontend_testing.errors import ApiError
from core_ai.repository.frontend_run_repo import InMemoryFrontendRunRepo

TARGET = "https://example.com/page"


def _limiter(active=0, redis=None, **kw):
    repo = InMemoryFrontendRunRepo()
    for _ in range(active):
        repo.create({
            "user_id": "user123", "project_id": "p", "status": "queued",
        })
    return RateLimiter(redis_client=redis, repo=repo, **kw)


def _redis_mock(day=1, host=1, ttl=3600):
    client = Mock()
    client.incr.side_effect = [day, host]
    client.expire.return_value = True
    client.ttl.return_value = ttl
    return client


# ── Active-run limit (Mongo) ────────────────────────────────────────────────

def test_active_run_blocks_second():
    limiter = _limiter(active=1)
    with pytest.raises(ApiError) as exc:
        limiter.check_rate_limit("user123", "proj", TARGET)
    assert exc.value.code == "rate_limited"
    assert exc.value.details["limit"] == "1 active run"
    assert exc.value.details["retry_after_seconds"] == 60
    resp = exc.value.to_response(429)
    assert resp["Retry-After"] == "60"


def test_active_count_only_for_same_user():
    limiter = _limiter(active=1)
    # different user has no active runs -> passes mongo check
    with patch.object(limiter, "_get_redis", return_value=_redis_mock()):
        limiter.check_rate_limit("other_user", "proj", TARGET)


def test_active_run_mongo_failure_fails_closed():
    limiter = _limiter()
    limiter._repo = Mock()
    limiter._repo.count_active.side_effect = RuntimeError("mongo down")
    with pytest.raises(ApiError) as exc:
        limiter.check_rate_limit("user123", "proj", TARGET)
    assert exc.value.code == "service_unavailable"


# ── Daily + per-host caps (Redis) ───────────────────────────────────────────

def test_first_request_increments_both_counters():
    limiter = _limiter()
    client = _redis_mock()
    with patch.object(limiter, "_get_redis", return_value=client):
        limiter.check_rate_limit("user123", "proj", TARGET)
    assert client.incr.call_count == 2
    keys = [c.args[0] for c in client.incr.call_args_list]
    assert keys == ["f6:day:user123", "f6:host:example.com"]
    assert client.expire.call_count == 2


def test_within_limits_passes():
    limiter = _limiter()
    with patch.object(limiter, "_get_redis", return_value=_redis_mock(day=20, host=5)):
        limiter.check_rate_limit("user123", "proj", TARGET)


def test_daily_cap_exceeded():
    limiter = _limiter()
    with patch.object(limiter, "_get_redis", return_value=_redis_mock(day=21, host=1, ttl=4000)):
        with pytest.raises(ApiError) as exc:
            limiter.check_rate_limit("user123", "proj", TARGET)
    assert exc.value.code == "rate_limited"
    assert "20 runs per day" in str(exc.value.details["limit"])
    assert exc.value.details["retry_after_seconds"] == 4000


def test_host_cap_exceeded():
    limiter = _limiter()
    with patch.object(limiter, "_get_redis", return_value=_redis_mock(day=1, host=6, ttl=120)):
        with pytest.raises(ApiError) as exc:
            limiter.check_rate_limit("user123", "proj", TARGET)
    assert exc.value.code == "rate_limited"
    assert "per hour per host" in str(exc.value.details["limit"])
    assert exc.value.details["retry_after_seconds"] == 120


def test_host_normalization_strips_port_and_case():
    assert RateLimiter.target_host("HTTPS://Example.COM:443/x") == "example.com"
    assert RateLimiter.target_host("https://user:pw@example.com:8443/") == "example.com"


def test_redis_failure_fails_closed():
    limiter = _limiter()
    with patch.object(limiter, "_get_redis", side_effect=RedisError("down")):
        with pytest.raises(ApiError) as exc:
            limiter.check_rate_limit("user123", "proj", TARGET)
    assert exc.value.code == "service_unavailable"


def test_decrement_counters_compensates():
    limiter = _limiter()
    client = Mock()
    client.decr.side_effect = [0, -1]
    client.delete.return_value = True
    with patch.object(limiter, "_get_redis", return_value=client):
        limiter.decrement_counters("user123", TARGET)
    keys = [c.args[0] for c in client.decr.call_args_list]
    assert keys == ["f6:day:user123", "f6:host:example.com"]
    client.delete.assert_called_once_with("f6:host:example.com")


def test_legacy_hourly_setting_ignored():
    """F6_RATE_LIMIT_RUNS_PER_HOUR no longer drives behavior."""
    limiter = _limiter()
    with patch.object(limiter, "_get_redis", return_value=_redis_mock(day=15, host=2)):
        limiter.check_rate_limit("user123", "proj", TARGET)  # > old 10/hr? no—day key separate
