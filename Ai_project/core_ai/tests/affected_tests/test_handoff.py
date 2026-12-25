from unittest.mock import Mock, patch
from uuid import uuid4
import json
import os

import pytest

from django.conf import settings
from rest_framework.test import APIRequestFactory

from core_ai.views.affected_views import AffectedHandoffView


def test_handoff_uses_authoritative_identity_and_queues_once(monkeypatch):
    project, binding, run = (str(uuid4()) for _ in range(3))
    data = {"project_id": project, "binding_id": binding, "run_id": run,
            "tracked_ref": "refs/heads/main", "delivery_id": "github:fixture",
            "branch_sequence": 1, "attempt_number": 1, "head_commit": "a" * 40,
            "head_version": 2, "billing_user_id": 1, "source_ready": True, "analysis_ready": True}
    monkeypatch.setattr(settings, "F4_FIXTURE_PROJECT_ID", project)
    monkeypatch.setattr(settings, "F4_FIXTURE_RECORD_ID", "record")
    monkeypatch.setattr(settings, "SERVICE_API_KEY", "fixture-key")
    receipts, dispatches = Mock(), Mock()
    db = {"f4_handoff_receipts": receipts, "f4_handoff_dispatches": dispatches}
    dispatches.find_one.return_value = None
    factory = APIRequestFactory()

    def submit(body):
        return AffectedHandoffView.as_view()(factory.post(
            "/internal/affected-runs/", body, format="json", HTTP_X_API_KEY="fixture-key"
        ))

    with patch("core_ai.views.affected_views.get_mongo_db", return_value=db), \
            patch("core_ai.views.affected_views.ControlClient") as client, \
            patch("core_ai.views.affected_views.fixture_stage.apply_async") as queue:
        client.return_value.manifests.return_value = [{**data, "run_status": "running", "attempt_status": "running"}]
        result = submit(data)
        assert result.status_code == 202
        dispatches.find_one.return_value = {"_id": "accepted"}
        assert submit(data).status_code == 202
        queue.assert_called_once()
        conflict = submit({**data, "head_version": 3})
        assert conflict.status_code == 409


def test_real_broker_lost_ai_message_can_be_redispatched(monkeypatch):
    from pymongo import MongoClient
    from redis import Redis
    from core_ai.celery_tasks.affected_tasks import fixture_stage

    mongo_url = os.environ.get("F4_TEST_MONGO_URI")
    redis_url = os.environ.get("F4_AI_RECOVERY_BROKER_URL")
    if not mongo_url or not redis_url:
        pytest.skip("Requires an isolated MongoDB and empty AI Redis broker")
    broker = Redis.from_url(redis_url)
    mongo = MongoClient(mongo_url, serverSelectionTimeoutMS=5000)
    db = mongo[f"f4_handoff_recovery_{uuid4().hex}"]
    project, binding, run = (str(uuid4()) for _ in range(3))
    data = {"project_id": project, "binding_id": binding, "run_id": run,
            "tracked_ref": "refs/heads/main", "delivery_id": "github:fixture",
            "branch_sequence": 1, "attempt_number": 1, "head_commit": "a" * 40,
            "head_version": 2, "billing_user_id": 1, "source_ready": True, "analysis_ready": True}
    monkeypatch.setattr(settings, "F4_FIXTURE_PROJECT_ID", project)
    monkeypatch.setattr(settings, "F4_FIXTURE_RECORD_ID", "record")
    monkeypatch.setattr(settings, "SERVICE_API_KEY", "fixture-key")
    monkeypatch.setattr(fixture_stage.app.conf, "broker_url", redis_url)
    factory = APIRequestFactory()

    def submit(body):
        return AffectedHandoffView.as_view()(factory.post(
            "/internal/affected-runs/", body, format="json", HTTP_X_API_KEY="fixture-key"))

    try:
        assert broker.llen("test_sandbox") == 0
        with patch("core_ai.views.affected_views.get_mongo_db", return_value=db), \
                patch("core_ai.views.affected_views.ControlClient") as client:
            client.return_value.manifests.return_value = [{**data, "run_status": "running", "attempt_status": "running"}]
            assert submit(data).status_code == 202
            lost = json.loads(broker.lpop("test_sandbox"))
            assert lost["headers"]["task"] == "core_ai.f4.fixture_stage"
            assert submit(data).status_code == 202
            assert broker.llen("test_sandbox") == 0

            retry = {**data, "redispatch_id": f"redispatch:{run}:1:1"}
            response = submit(retry)
            assert response.status_code == 202
            assert response.data == {"affected_run_id": run, "attempt_number": 1}
            replacement = json.loads(broker.lpop("test_sandbox"))
            assert replacement["headers"]["task"] == lost["headers"]["task"]
            assert replacement["headers"]["id"] != lost["headers"]["id"]
            assert submit(retry).status_code == 202
            assert broker.llen("test_sandbox") == 0
            assert db.f4_handoff_receipts.count_documents({}) == 1
            assert db.f4_handoff_dispatches.count_documents({}) == 2
    finally:
        mongo.drop_database(db.name)
        mongo.close()
        broker.close()
