"""Atomic quota admission for the Redis daily counters."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import redis
from django.conf import settings

from .errors import GatewayUnavailable, QuotaExceeded


def _lua_script(*files):
    return "\n".join(Path(__file__).with_name(name).read_text(encoding="utf-8") for name in files)


_RESERVE_SCRIPT = _lua_script("quota_decimal.lua", "quota_pending.lua", "reserve_quota.lua")
_FINALIZE_SCRIPT = _lua_script("quota_decimal.lua", "quota_pending.lua", "quota_thresholds.lua", "finalize_quota.lua")
_LIMIT_FIELDS = ("max_requests", "max_input_tokens", "max_output_tokens")
_COUNTER_FIELDS = ("requests", "input_tokens", "output_tokens")
_MAX_COUNTER = 2**63 - 1
QUOTA_COUNTER_PREFIX = "quota:admission"
QUOTA_ALERT_OUTBOX = f"{QUOTA_COUNTER_PREFIX}:alerts"
logger = logging.getLogger(__name__)


def utc_window_start(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True)
class QuotaReservation:
    key: str
    counter_key: str
    window_date: str


class QuotaCounters:
    def __init__(self, client=None, *, key_prefix=QUOTA_COUNTER_PREFIX, recovery_seconds=150):
        if type(recovery_seconds) is not int or not 0 < recovery_seconds <= 86_400:
            raise ValueError("The quota recovery horizon must be between 1 and 86400 seconds")
        self._client = client if client is not None else redis.Redis.from_url(
            settings.QUOTA_POLICY_REDIS_URL, decode_responses=True,
            socket_connect_timeout=2, socket_timeout=2,
        )
        self._prefix = key_prefix
        self._recovery_key = f"{key_prefix}:recovery"
        self._outbox_key = f"{key_prefix}:alerts"
        self._horizon_ms = recovery_seconds * 1000
        self._reserve = self._client.register_script(_RESERVE_SCRIPT)
        self._finalize = self._client.register_script(_FINALIZE_SCRIPT)

    def current_window(self):
        try:
            seconds, _ = self._client.time()
        except redis.RedisError as exc:
            raise GatewayUnavailable("Quota counters unavailable") from exc
        return utc_window_start(seconds)

    def _counter_key(self, owner_id, window_start):
        return f"{self._prefix}:day:{owner_id}:{window_start.date().isoformat()}"

    def daily_usage(self, owner_id, window_start):
        try:
            values = self._client.hmget(self._counter_key(owner_id, window_start), _COUNTER_FIELDS)
            if all(value is None for value in values):
                return dict.fromkeys(_COUNTER_FIELDS, 0)
            usage = {field: int(value) for field, value in zip(_COUNTER_FIELDS, values)}
            if any(not 0 <= amount <= _MAX_COUNTER for amount in usage.values()):
                raise ValueError("Invalid daily quota counter")
            return usage
        except (redis.RedisError, TypeError, ValueError) as exc:
            raise GatewayUnavailable("Quota counters unavailable") from exc

    def reserve(self, *, owner_id, policy, estimate_input_tokens, max_output_tokens):
        limits = tuple(policy[field] for field in _LIMIT_FIELDS)
        amounts = (estimate_input_tokens, max_output_tokens)
        values = (*amounts, *(limit for limit in limits if limit is not None))
        if any(type(value) is not int or not 0 <= value <= _MAX_COUNTER for value in values):
            raise ValueError("Quota amounts and limits must be nonnegative signed 64-bit integers")
        reservation_key = f"{self._prefix}:pending:{uuid4().hex}"
        limit_args = ["" if limit is None else str(limit) for limit in limits]
        try:
            for _ in range(2):
                day = self.current_window()
                window_date = day.date().isoformat()
                counter_key = self._counter_key(owner_id, day)
                keys = (counter_key, reservation_key, self._recovery_key)
                args = (
                    int(day.timestamp()) * 1000, int((day + timedelta(days=1)).timestamp()) * 1000,
                    self._horizon_ms, *amounts, *limit_args, window_date, str(owner_id),
                    policy.get("scope_type") or "", policy.get("scope_value") or "",
                )
                outcome = self._reserve(keys=keys, args=args)
                if isinstance(outcome, bytes):
                    outcome = outcome.decode("ascii")
                if outcome == "reserved":
                    return QuotaReservation(reservation_key, counter_key, window_date)
                if outcome in _COUNTER_FIELDS:
                    raise QuotaExceeded(f"Daily quota exceeded for {outcome}", window_start=day)
                if outcome != "window_changed":
                    raise GatewayUnavailable(f"Quota reservation failed: {outcome}")
        except redis.RedisError as exc:
            raise GatewayUnavailable("Quota counters unavailable") from exc
        raise GatewayUnavailable("Quota counter window changed during admission")

    def settle(self, reservation, *, input_tokens=None, output_tokens=None):
        for value in (input_tokens, output_tokens):
            if value is not None and (type(value) is not int or not 0 <= value <= _MAX_COUNTER):
                raise ValueError("Actual quota usage must be a nonnegative signed 64-bit integer")
        return self._finish(reservation, "settled", input_tokens, output_tokens)

    def refund(self, reservation):
        return self._finish(reservation, "refunded")

    def expire(self, reservation):
        return self._finish(reservation, "expired")

    def sweep_expired(self, *, batch_size=100):
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("Quota recovery batch size must be a positive integer")
        try:
            seconds, microseconds = self._client.time()
            now_ms = seconds * 1000 + microseconds // 1000
            keys = self._client.zrangebyscore(self._recovery_key, "-inf", now_ms, start=0, num=batch_size)
            recovered = 0
            for key in keys:
                state, counter_key, window_date = self._client.hmget(key, ("state", "counter_key", "window_date"))
                if state not in ("pending", b"pending"):
                    # IDs are never reused. Another sweeper may have finalized this entry.
                    self._client.zrem(self._recovery_key, key)
                    continue
                if not counter_key or not window_date:
                    logger.error("Quota recovery metadata is incomplete for %r", key)
                    continue
                recovered += self.expire(QuotaReservation(key, counter_key, window_date))
            return recovered
        except redis.RedisError as exc:
            raise GatewayUnavailable("Quota recovery unavailable") from exc

    def _finish(self, reservation, state, input_tokens=None, output_tokens=None):
        keys = (reservation.counter_key, reservation.key, self._recovery_key, self._outbox_key)
        args = (
            state, "" if input_tokens is None else input_tokens,
            "" if output_tokens is None else output_tokens, self._horizon_ms,
        )
        try:
            outcome = self._finalize(keys=keys, args=args)
        except redis.RedisError as exc:
            raise GatewayUnavailable("Quota counters unavailable") from exc
        if isinstance(outcome, bytes):
            outcome = outcome.decode("ascii")
        if outcome == "finalized_outbox_error":
            logger.error("Quota threshold event could not be queued for %s", reservation.key)
            return True
        if outcome not in {"finalized", "unchanged"}:
            raise GatewayUnavailable(f"Quota finalization failed: {outcome}")
        return outcome == "finalized"
