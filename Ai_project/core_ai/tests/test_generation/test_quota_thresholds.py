from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest

from core_ai.ai_engine.counters import QuotaCounters

from .test_quota_counters import FrozenRedisClock, redis_quota


def reserve(counters, *, owner="42", scope="role", value="DEVELOPER", requests=None,
            input_limit=None, output_limit=None, input_tokens=1, output_tokens=1):
    return counters.reserve(
        owner_id=owner, estimate_input_tokens=input_tokens, max_output_tokens=output_tokens,
        policy={
            "scope_type": scope, "scope_value": value, "max_requests": requests,
            "max_input_tokens": input_limit, "max_output_tokens": output_limit,
        },
    )


def events(client, prefix):
    return [fields for _, fields in client.xrange(f"{prefix}:alerts")]


def test_pending_and_refunded_capacity_do_not_emit_threshold_events(redis_quota):
    client, counters, prefix = redis_quota
    for _ in range(7):
        assert counters.settle(reserve(counters, requests=10))
    first, second, third = [reserve(counters, requests=10) for _ in range(3)]
    assert counters.daily_usage("42", counters.current_window())["requests"] == 10
    assert events(client, prefix) == []
    assert counters.refund(third)
    assert events(client, prefix) == []
    assert counters.settle(first)
    assert [event["threshold"] for event in events(client, prefix)] == ["80"]
    assert counters.settle(second)
    assert counters.settle(reserve(counters, requests=10))
    assert [event["threshold"] for event in events(client, prefix)] == ["80", "100"]


def test_settlement_crossing_both_thresholds_uses_original_scope_and_utc_window(redis_quota):
    client, _, prefix = redis_quota
    seconds, _ = client.time()
    today = datetime.fromtimestamp(seconds, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    midnight = today + timedelta(days=2)
    clock = FrozenRedisClock(client, midnight - timedelta(minutes=1))
    counters = QuotaCounters(clock, key_prefix=prefix)
    reservation = reserve(counters, input_limit=10, output_limit=10)
    clock.now = midnight + timedelta(minutes=1)
    assert counters.settle(reservation, input_tokens=10, output_tokens=10)
    assert not counters.settle(reservation, input_tokens=10, output_tokens=10)
    expected = {
        "user_id": "42", "scope_type": "role", "scope_value": "DEVELOPER",
        "window_date": reservation.window_date, "resets_at_ms": str(int(midnight.timestamp()) * 1000),
    }
    assert events(client, prefix) == [
        dict(expected, threshold="80"), dict(expected, threshold="100"),
    ]


@pytest.mark.parametrize("finalize_first", [False, True])
def test_pre_q3_pending_hash_bootstraps_without_counting_pending_as_finalized(redis_quota, finalize_first):
    client, counters, prefix = redis_quota
    old = reserve(counters, input_limit=100, input_tokens=70)
    client.hdel(old.counter_key, "pending_requests", "pending_input_tokens", "pending_output_tokens")
    client.hdel(old.key, "scope_type", "scope_value", "window_end_ms",
                "limit_requests", "limit_input_tokens", "limit_output_tokens")
    if finalize_first:
        assert counters.settle(old, input_tokens=70)
        assert events(client, prefix) == []
        assert counters.settle(reserve(counters, input_limit=100, input_tokens=10), input_tokens=10)
        assert [event["threshold"] for event in events(client, prefix)] == ["80"]
    else:
        current = reserve(counters, input_limit=100, input_tokens=15)
        assert counters.settle(current, input_tokens=15)
        assert client.hget(old.counter_key, "pending_input_tokens") == "70"
        assert events(client, prefix) == []
        assert counters.refund(old)
        assert events(client, prefix) == []
        assert counters.settle(reserve(counters, input_limit=100), input_tokens=85)
        assert [event["threshold"] for event in events(client, prefix)] == ["80", "100"]
    assert client.hget(old.counter_key, "pending_input_tokens") == "0"


def test_zero_unlimited_service_and_expired_reservations_do_not_emit(redis_quota):
    client, counters, prefix = redis_quota
    assert counters.settle(reserve(counters, output_limit=0, output_tokens=0), output_tokens=10)
    assert counters.settle(reserve(counters, owner="service:documentation", requests=1))
    abandoned = reserve(counters, requests=2)
    client.hset(abandoned.key, "deadline_ms", 0)
    assert counters.expire(abandoned)
    assert events(client, prefix) == []


def test_concurrent_dimension_crossings_enqueue_one_event_per_threshold(redis_quota):
    client, counters, prefix = redis_quota
    first = reserve(counters, input_limit=10, output_limit=10)
    second = reserve(counters, input_limit=10, output_limit=10)
    barrier = Barrier(2)

    def settle(work):
        reservation, actual_input, actual_output = work
        barrier.wait(timeout=3)
        return counters.settle(reservation, input_tokens=actual_input, output_tokens=actual_output)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(pool.map(settle, [(first, 10, 0), (second, 0, 10)]))
    assert [event["threshold"] for event in events(client, prefix)] == ["80", "100"]


def test_bad_alert_queue_does_not_break_settlement(redis_quota, caplog):
    client, counters, prefix = redis_quota
    client.set(f"{prefix}:alerts", "wrong key type")
    reservation = reserve(counters, requests=1)
    assert counters.settle(reservation)
    assert client.hget(reservation.key, "state") == "settled"
    assert client.hget(reservation.counter_key, "requests") == "1"
    assert "Quota threshold event could not be queued" in caplog.text
