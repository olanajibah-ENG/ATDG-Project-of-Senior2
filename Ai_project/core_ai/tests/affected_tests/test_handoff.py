from unittest.mock import Mock, patch
from uuid import uuid4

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
