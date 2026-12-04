"""
Unit tests for F6 rate limiter.
"""

import pytest
from unittest.mock import Mock, patch
from redis.exceptions import RedisError

from core_ai.services.frontend_testing.rate_limiter import RateLimiter
from core_ai.services.frontend_testing.errors import ApiError, rate_limited, service_unavailable


@pytest.fixture
def rate_limiter():
    """Fixture for RateLimiter."""
    return RateLimiter()


def test_rate_limit_first_request(rate_limiter):
    """Test first request increments counter and sets TTL."""
    with patch.object(rate_limiter, '_get_redis') as mock_redis:
        mock_client = Mock()
        mock_client.incr.return_value = 1
        mock_client.expire.return_value = True
        mock_client.ttl.return_value = 3600
        mock_redis.return_value = mock_client

        # Should not raise
        rate_limiter.check_rate_limit("user123", "project-uuid")

        mock_client.incr.assert_called_once()
        mock_client.expire.assert_called_once()


def test_rate_limit_within_limit(rate_limiter):
    """Test requests within limit are allowed."""
    with patch.object(rate_limiter, '_get_redis') as mock_redis:
        mock_client = Mock()
        mock_client.incr.return_value = 5  # Below default limit of 10
        mock_client.ttl.return_value = 3600
        mock_redis.return_value = mock_client

        # Should not raise
        rate_limiter.check_rate_limit("user123", "project-uuid")


def test_rate_limit_exceeded(rate_limiter):
    """Test requests exceeding limit raise rate_limited error."""
    with patch.object(rate_limiter, '_get_redis') as mock_redis:
        mock_client = Mock()
        mock_client.incr.return_value = 11  # Above default limit of 10
        mock_client.ttl.return_value = 3600
        mock_redis.return_value = mock_client

        with pytest.raises(ApiError) as exc_info:
            rate_limiter.check_rate_limit("user123", "project-uuid")

        assert exc_info.value.code == "rate_limited"
        assert exc_info.value.details["limit"] == 10
        assert exc_info.value.details["remaining"] == 0
        assert exc_info.value.details["reset_at"] == 3600
        assert exc_info.value.details["retry_after_seconds"] == 3600
        response = exc_info.value.to_response(429)
        assert response["Retry-After"] == "3600"


def test_rate_limit_redis_error(rate_limiter):
    """Test Redis errors raise service_unavailable (fail closed)."""
    with patch.object(rate_limiter, '_get_redis') as mock_redis:
        mock_redis.side_effect = RedisError("Connection failed")

        with pytest.raises(ApiError) as exc_info:
            rate_limiter.check_rate_limit("user123", "project-uuid")

        assert exc_info.value.code == "service_unavailable"


def test_rate_limit_key_format(rate_limiter):
    """Test that rate limit key uses correct format."""
    with patch.object(rate_limiter, '_get_redis') as mock_redis:
        mock_client = Mock()
        mock_client.incr.return_value = 1
        mock_client.expire.return_value = True
        mock_redis.return_value = mock_client

        rate_limiter.check_rate_limit("user123", "project-uuid")

        # Check the key format
        call_args = mock_client.incr.call_args
        key = call_args[0][0]
        assert key == "f6:rate_limit:user123:project-uuid"
