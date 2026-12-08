"""
F6 rate limiter (Spec 06 contract).

Enforces, in order, on every run creation:

1. **Active run** — at most ``F6_ACTIVE_RUN_LIMIT`` (default 1) runs in
   ``queued``/``running`` status per user, counted in Mongo
   ``frontend_runs`` (fail closed: Mongo down → 503).
2. **Daily cap** — ``F6_DAILY_RUN_LIMIT`` (default 20) runs per user per
   24 h sliding window, Redis DB 1 key ``f6:day:{user_id}``.
3. **Per-target-host cap** — ``F6_RATE_LIMIT_HOST_RUNS_PER_HOUR``
   (default 5) runs per normalized target host per hour, Redis DB 1 key
   ``f6:host:{host}``.

Counters for (2) and (3) are incremented during the check; the view
compensates with ``decrement_counters`` if task dispatch fails.
Redis DB 0 is never touched.
"""

import logging
from typing import Optional, Tuple
from urllib.parse import urlsplit

from django.conf import settings
from redis import Redis as RedisClient
from redis.exceptions import RedisError

from core_ai.repository.frontend_run_repo import get_run_repo
from .errors import service_unavailable, rate_limited

logger = logging.getLogger(__name__)


class RateLimiter:
    """Rate limiter: Mongo active-run count + Redis DB 1 daily/host caps."""

    def __init__(self, redis_client: Optional[RedisClient] = None,
                 repo=None):
        self._redis: Optional[RedisClient] = redis_client
        self._repo = repo
        self._active_limit = getattr(settings, "F6_ACTIVE_RUN_LIMIT", 1)
        self._daily_limit = getattr(settings, "F6_DAILY_RUN_LIMIT", 20)
        self._host_limit = getattr(
            settings, "F6_RATE_LIMIT_HOST_RUNS_PER_HOUR", 5)
        self._db = getattr(settings, "F6_REDIS_DB", 1)
        self._prefix = getattr(settings, "F6_REDIS_PREFIX", "f6:")

    def _get_redis(self) -> RedisClient:
        if self._redis is None:
            redis_host = getattr(settings, "REDIS_HOST", "localhost")
            redis_port = getattr(settings, "REDIS_PORT", 6379)
            self._redis = RedisClient(
                host=redis_host, port=redis_port, db=self._db,
                decode_responses=True)
        return self._redis

    def _repo_get(self):
        return self._repo if self._repo is not None else get_run_repo()

    @staticmethod
    def target_host(target_url: str) -> str:
        """Normalized hostname for the per-host bucket (no port/userinfo)."""
        host = urlsplit(target_url).hostname or ""
        return host.lower()

    def _counter_key(self, kind: str, ident: str) -> str:
        return f"{self._prefix}{kind}:{ident}"

    @staticmethod
    def _ttl_seconds(redis: RedisClient, key: str, default: int) -> int:
        ttl = redis.ttl(key)
        return ttl if isinstance(ttl, int) and ttl > 0 else default

    def _bump(self, redis: RedisClient, key: str, ttl: int) -> int:
        "INcr key; set TTL only on first hit. Returns new count."
        count = redis.incr(key)
        if count == 1:
            redis.expire(key, ttl)
        return count

    def check_rate_limit(self, user_id: str, project_id: str,
                         target_url: str) -> None:
        """Enforce active/daily/per-host limits. Raises ApiError on breach.

        Args:
            user_id: user id from the JWT.
            project_id: project UUID (kept for signature compatibility).
            target_url: validated target URL (host extracted here).
        """
        # 1. Active-run limit — Mongo, fail closed.
        try:
            active = self._repo_get().count_active(user_id)
        except Exception as exc:
            logger.error("[F6] active-run count failed: %s", exc)
            raise service_unavailable(
                "Run status store unavailable. Try again shortly."
            ) from exc
        if active >= self._active_limit:
            raise rate_limited(
                "Rate limit exceeded. Maximum 1 active run.",
                {
                    "limit": f"{self._active_limit} active run",
                    "remaining": 0,
                    "retry_after_seconds": 60,
                },
            )

        host = self.target_host(target_url)
        day_key = self._counter_key("day", user_id)
        host_key = self._counter_key("host", host)

        # 2+3. Redis counters — fail closed.
        try:
            redis = self._get_redis()
            day_count = self._bump(redis, day_key, 86400)
            host_count = self._bump(redis, host_key, 3600)
        except RedisError as exc:
            logger.error("[F6] Redis error in rate limiter: %s", exc)
            raise service_unavailable(
                "Rate limiting service unavailable. Try again shortly."
            ) from exc

        if day_count > self._daily_limit:
            retry = self._ttl_seconds(redis, day_key, 86400)
            raise rate_limited(
                "Rate limit exceeded. Maximum 20 runs per day.",
                {
                    "limit": f"{self._daily_limit} runs per day",
                    "remaining": 0,
                    "retry_after_seconds": retry,
                },
            )
        if host_count > self._host_limit:
            retry = self._ttl_seconds(redis, host_key, 3600)
            raise rate_limited(
                "Rate limit exceeded. Too many runs for this target host.",
                {
                    "limit": f"{self._host_limit} runs per hour per host",
                    "remaining": 0,
                    "retry_after_seconds": retry,
                },
            )

    def decrement_counters(self, user_id: str,
                           target_url: str) -> None:
        """Best-effort compensation when dispatch fails after a passed check."""
        try:
            redis = self._get_redis()
            for key in (
                self._counter_key("day", user_id),
                self._counter_key("host", self.target_host(target_url)),
            ):
                if redis.decr(key) < 0:
                    redis.delete(key)
        except Exception as exc:
            logger.warning("[F6] rate-limit counter compensation failed: %s", exc)
