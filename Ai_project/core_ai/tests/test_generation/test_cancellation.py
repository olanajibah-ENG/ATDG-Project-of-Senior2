from datetime import datetime

import pytest
from rest_framework.test import APIRequestFactory

from core_ai.models.testgen import new_record
from core_ai.services.test_generation.cancellation import finish
from core_ai.services.test_generation.publication import PublicationClosed
from core_ai.tests.test_generation.conftest import make_token
from core_ai.views import testgen_views as views


def _request(job_id):
    request = APIRequestFactory().post(
        "/cancel/", HTTP_AUTHORIZATION=f"Bearer {make_token(user_id=7)}",
    )
    return views.JobCancelView.as_view()(request, job_id=job_id)


@pytest.fixture
def cancellable(repo, monkeypatch):
    now = datetime.utcnow()
    repo.create({
        "job_id": "job_cancel", "user_id": "7", "status": "running", "stage": "sandbox_run",
        "updated_at": now, "created_at": now, "progress": {"total": 2},
    })
    queued = []
    monkeypatch.setattr(views, "_enqueue_cancellation", queued.append)
    return "job_cancel", queued


def test_cancel_preserves_ready_record_stage_and_original_timestamp(cancellable, repo, records):
    job_id, queued = cancellable
    unit = {"id": "demo.py::f", "file": "demo.py"}
    first = dict(new_record(job_id, unit, "unit"), status="ready", evidence={"run_id": "old"})
    second = new_record(job_id, unit, "edge")
    records.create_many([first, second])
    accepted = _request(job_id)
    assert accepted.status_code == 202 and accepted.data["status"] == "running"
    with pytest.raises(PublicationClosed):
        repo.update(job_id, {"status": "completed", "stage": "final_run"})
    finish(job_id, repo, records)
    repeat = _request(job_id)
    assert repeat.status_code == 200 and repeat.data["status"] == "cancelled"
    assert repeat.data["cancel_requested_at"] == accepted.data["cancel_requested_at"]
    job = repo.get(job_id)
    assert job["stage"] == "sandbox_run"
    assert job["progress"]["total"] == job["progress"]["done"] == 2
    assert job["progress"]["by_status"]["cancelled"] == 1
    assert records.get(first["record_id"]) == first
    assert records.get(second["record_id"])["reason_code"] == "job_cancelled"
    request = APIRequestFactory().get(
        "/records/?status=cancelled", HTTP_AUTHORIZATION=f"Bearer {make_token(user_id=7)}",
    )
    result = views.JobRecordsView.as_view()(request, job_id=job_id)
    assert result.status_code == 200 and result.data["total"] == 1 and len(queued) == 1


def test_cancel_zero_records_and_terminal_conflict(cancellable, repo, records):
    job_id, _ = cancellable
    repo.update(job_id, {"status": "pending", "stage": "queued", "progress": None})
    response = _request(job_id)
    assert response.status_code == 202
    finish(job_id, repo, records)
    assert repo.get(job_id)["progress"]["by_status"]["cancelled"] == 0
    repo.create({"job_id": "conflict", "user_id": "7", "status": "completed", "stage": "final_run"})
    response = _request("conflict")
    assert response.status_code == 409 and response.data["error"]["code"] == "job_not_cancellable"
