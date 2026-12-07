import os
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from django.test import override_settings
from django.urls import reverse
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure
from rest_framework.test import APIClient

from core_ai.ai_engine.errors import GatewayUnavailable
from core_ai.ai_engine.ledger import QuotaLedger
from core_ai.ai_engine.quota_snapshot import QuotaSnapshots
from core_ai.views import quota_views

from .test_quota_counters import redis_quota  # noqa: F401


START = datetime(2026, 12, 6, tzinfo=timezone.utc)
SIGNING_KEY = "test-quota-snapshot-key-with-adequate-length"


def test_snapshot_uses_effective_limits_without_merge_and_clamps_remaining():
    resolver = Mock()
    resolver.resolve.return_value = {
        "id": 3, "scope_type": "role", "scope_value": "DEVELOPER",
        "max_requests": 1, "max_input_tokens": None, "max_output_tokens": 2,
    }
    counters = Mock()
    counters.current_window.return_value = START
    counters.daily_usage.return_value = {"requests": 1, "input_tokens": 17, "output_tokens": 4}
    ledger = Mock()
    snapshot = QuotaSnapshots(resolver=resolver, counters=counters, ledger=ledger).for_owner("42")

    assert snapshot == {
        "owner": "42", "window": {"type": "day", "resets_at": "2026-12-07T00:00:00Z"},
        "effective_policy": {"source": "role:DEVELOPER", "policy_id": 3},
        "limits": {"requests": 1, "input_tokens": None, "output_tokens": 2},
        "used": {"requests": 1, "input_tokens": 17, "output_tokens": 4},
        "remaining": {"requests": 0, "input_tokens": None, "output_tokens": 0},
    }
    resolver.resolve.assert_called_once_with("42")
    counters.daily_usage.assert_called_once_with("42", START)
    ledger.daily_usage.assert_not_called()


def test_snapshot_returns_unlimited_with_recorded_usage_and_reports_ledger_outage():
    resolver, counters, ledger = Mock(), Mock(), Mock()
    resolver.resolve.return_value = None
    counters.current_window.return_value = START
    ledger.daily_usage.return_value = {"requests": 3, "input_tokens": None, "output_tokens": 4}
    snapshots = QuotaSnapshots(resolver=resolver, counters=counters, ledger=ledger)
    snapshot = snapshots.for_owner("42")
    assert snapshot["effective_policy"] is None
    assert snapshot["limits"] == snapshot["remaining"] == dict.fromkeys(("requests", "input_tokens", "output_tokens"))
    assert snapshot["used"] == ledger.daily_usage.return_value
    ledger.daily_usage.assert_called_once_with("42", START, START + timedelta(days=1))
    counters.daily_usage.assert_not_called()
    ledger.daily_usage.side_effect = ConnectionFailure("offline")
    with pytest.raises(GatewayUnavailable):
        snapshots.for_owner("42")


def token_for(user_id):
    return jwt.encode({
        "user_id": user_id, "token_type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
    }, SIGNING_KEY, algorithm="HS256")


@override_settings(TESTGEN_JWT_SIGNING_KEY=SIGNING_KEY)
def test_quota_me_uses_only_the_signed_owner_and_handles_outage(monkeypatch):
    snapshots = Mock()
    snapshots.for_owner.side_effect = lambda owner: {"owner": owner}
    monkeypatch.setattr(quota_views, "QuotaSnapshots", lambda: snapshots)
    client = APIClient()
    url = reverse("quota-me")
    assert url == "/api/analysis/quota/me/"
    assert client.get(url).status_code == 401
    snapshots.for_owner.assert_not_called()
    for own, other in ((42, 43), (43, 42)):
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token_for(own)}")
        response = client.get(url, {"owner": other})
        assert (response.status_code, response.data) == (200, {"owner": str(own)})
        assert "no-store" in response["Cache-Control"]
    snapshots.for_owner.side_effect = GatewayUnavailable("private database error")
    response = client.get(url)
    assert response.status_code == 503
    assert response.data["error"]["code"] == "environment_error"
    assert "private" not in str(response.data)


def test_redis_snapshot_counts_pending_settles_success_and_refunds_failure(redis_quota):
    _, counters, _ = redis_quota
    policy = {
        "id": 1, "scope_type": "global", "scope_value": "",
        "max_requests": 3, "max_input_tokens": None, "max_output_tokens": 10,
    }
    resolver = Mock()
    resolver.resolve.return_value = policy
    snapshots = QuotaSnapshots(resolver=resolver, counters=counters)
    initial = snapshots.for_owner("42")
    assert initial["used"] == {"requests": 0, "input_tokens": 0, "output_tokens": 0}
    success = counters.reserve(owner_id="42", policy=policy, estimate_input_tokens=5, max_output_tokens=3)
    failure = counters.reserve(owner_id="42", policy=policy, estimate_input_tokens=6, max_output_tokens=4)
    counters.reserve(owner_id="43", policy=policy, estimate_input_tokens=7, max_output_tokens=8)
    assert snapshots.for_owner("42")["used"] == {"requests": 2, "input_tokens": 11, "output_tokens": 7}
    assert counters.settle(success, input_tokens=8, output_tokens=2)
    assert counters.refund(failure)
    assert snapshots.for_owner("42")["used"] == {"requests": 1, "input_tokens": 8, "output_tokens": 2}
    assert snapshots.for_owner("43")["used"] == {"requests": 1, "input_tokens": 7, "output_tokens": 8}


def test_live_ledger_filters_owner_window_and_status_and_tracks_unknown_usage():
    url = os.environ.get("TEST_QUOTA_MONGO_URL")
    if not url:
        pytest.skip("Set TEST_QUOTA_MONGO_URL to exercise the live usage aggregation")
    with MongoClient(url, serverSelectionTimeoutMS=4000) as client:
        db = client[f"test_q3_snapshot_{uuid4().hex}"]
        end = START + timedelta(days=1)
        try:
            db.llm_usage.insert_many([
                {"owner_id": "42", "status": "ok", "created_at": START,
                 "input_tokens": 10, "cache_read_tokens": 3, "output_tokens": 0},
                {"owner_id": "42", "status": "ok", "created_at": end - timedelta(seconds=1),
                 "input_tokens": 5},
                {"owner_id": "42", "status": "provider_error", "created_at": START, "input_tokens": 100},
                {"owner_id": "42", "status": "quota_blocked", "created_at": START},
                {"owner_id": "42", "status": "ok", "created_at": end, "input_tokens": 100},
                {"owner_id": "42", "status": "ok", "created_at": START - timedelta(seconds=1), "input_tokens": 100},
                {"owner_id": "43", "status": "ok", "created_at": START, "input_tokens": 100, "output_tokens": 4},
            ])
            ledger = QuotaLedger(database=lambda: db)
            assert ledger.daily_usage("42", START, end) == {"requests": 2, "input_tokens": 15, "output_tokens": None}
            assert ledger.daily_usage("43", START, end) == {"requests": 1, "input_tokens": 100, "output_tokens": 4}
            assert ledger.daily_usage("44", START, end) == {"requests": 0, "input_tokens": 0, "output_tokens": 0}
        finally:
            client.drop_database(db.name)
