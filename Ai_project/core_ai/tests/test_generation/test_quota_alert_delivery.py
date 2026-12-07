from unittest.mock import Mock

import requests
from django.test import override_settings

from core_ai.ai_engine.quota_alert_delivery import QuotaAlertDelivery, _GROUP

from .test_quota_counters import redis_quota
from .test_quota_thresholds import reserve


@override_settings(QUOTA_NOTIFICATION_TOKEN="worker-test-token", NOTIFICATION_SERVICE_URL="http://notifications")
def test_settlement_queues_alerts_and_delivery_retries_transient_failures(redis_quota):
    client, counters, prefix = redis_quota
    stream = f"{prefix}:alerts"
    repository = Mock()
    repository.active_user_exists.return_value = True
    post = Mock(side_effect=[requests.Timeout(), Mock(status_code=201), Mock(status_code=200)])
    delivery = QuotaAlertDelivery(client=client, repository=repository, post=post, stream=stream)
    reservation = reserve(counters, input_limit=10, input_tokens=1)
    assert counters.settle(reservation, input_tokens=10)
    assert client.hget(reservation.key, "state") == "settled"
    post.assert_not_called()
    [(first, _), _] = client.xrange(stream)

    assert delivery.run() == 1
    assert [entry[0] for entry in client.xrange(stream)] == [first]
    owner = repository.active_user_exists.call_args.args[0]
    assert owner == "42"
    assert post.call_args.kwargs["headers"] == {"X-Quota-Service-Token": "worker-test-token"}
    assert post.call_args.kwargs["json"]["notification_type"] == "QUOTA_THRESHOLD"
    assert post.call_args.kwargs["json"]["threshold"] == "100"
    assert delivery.run() == 0
    assert post.call_count == 2

    client.xclaim(stream, _GROUP, "old-worker", 0, [first], idle=31_000)
    attempts, due = map(int, client.hget(f"{stream}:retry", first).split(":"))
    assert attempts == 1 and due > client.time()[0]
    client.hset(f"{stream}:retry", first, "1:0")
    assert delivery.run() == 1
    assert post.call_args.kwargs["json"] == post.call_args_list[0].kwargs["json"]
    assert client.xlen(stream) == 0
    assert client.xpending(stream, _GROUP)["pending"] == 0
    assert client.hlen(f"{stream}:retry") == 0


@override_settings(QUOTA_NOTIFICATION_TOKEN="worker-test-token")
def test_delivery_discards_inactive_owners_and_blocks_service_ids(redis_quota):
    client, counters, prefix = redis_quota
    stream = f"{prefix}:alerts"
    repository = Mock()
    repository.active_user_exists.return_value = False
    post = Mock()
    delivery = QuotaAlertDelivery(client=client, repository=repository, post=post, stream=stream)
    assert counters.settle(reserve(counters, input_limit=10), input_tokens=8)
    client.xadd(stream, {"user_id": "service:documentation"})
    assert delivery.run() == 0
    repository.active_user_exists.assert_called_once_with("42")
    post.assert_not_called()
    assert client.xlen(stream) == 0
    [(_, failure)] = client.xrange(f"{stream}:failed")
    assert failure["failure"] == "invalid_owner"


@override_settings(QUOTA_NOTIFICATION_TOKEN="worker-test-token")
def test_delivery_cleans_up_only_after_bounded_retries(redis_quota):
    client, counters, prefix = redis_quota
    stream = f"{prefix}:alerts"
    repository = Mock()
    repository.active_user_exists.return_value = True
    post = Mock(return_value=Mock(status_code=503))
    delivery = QuotaAlertDelivery(client=client, repository=repository, post=post, stream=stream)
    assert counters.settle(reserve(counters, input_limit=10), input_tokens=8)
    [(event_id, _)] = client.xrange(stream)
    for attempt in range(4):
        assert delivery.run() == 0
        if attempt < 3:
            assert client.xlen(stream) == 1
            client.hset(f"{stream}:retry", event_id, f"{attempt + 1}:0")
            client.xclaim(stream, _GROUP, "old-worker", 0, [event_id], idle=31_000)
    assert post.call_count == 4
    assert client.xlen(stream) == 0
    [(_, failure)] = client.xrange(f"{stream}:failed")
    assert failure["failure"] == "retries_exhausted"
