"""
API tests for F6 frontend run endpoints.
"""

from unittest.mock import Mock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from core_ai.services.frontend_testing.repo import InMemoryFrontendRunRepo, set_run_repo
from core_ai.views.frontend_test_views import CreateRunView, ListRunsView, GetRunView, GetArtifactView


PROJECT_ID = "550e8400-e29b-41d4-a716-446655440000"


@pytest.fixture
def repo():
    value = InMemoryFrontendRunRepo()
    set_run_repo(value)
    yield value
    set_run_repo(None)


@pytest.fixture
def factory():
    return APIRequestFactory()


@pytest.fixture
def user():
    value = Mock()
    value.id = "123"
    value.is_authenticated = True
    return value


def test_create_run_success(repo, factory, user):
    request = factory.post(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs", {"target_url": "http://8.8.8.8:80", "configuration": {}}, format="json")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project", return_value=None), patch("core_ai.views.frontend_test_views.RateLimiter") as limiter:
        limiter.return_value.check_rate_limit.return_value = None
        response = CreateRunView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 202
    assert response.data["run_id"].startswith("fr_")
    assert response.data["status"] == "queued"


def test_create_run_validation(repo, factory, user):
    request = factory.post(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs", {"target_url": "http://localhost:8080"}, format="json")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project", return_value=None), patch("core_ai.views.frontend_test_views.RateLimiter"):
        response = CreateRunView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 400
    assert response.data["error"]["code"] == "validation_error"


def test_create_non_owner(repo, factory, user):
    request = factory.post(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs", {"target_url": "https://example.com"}, format="json")
    force_authenticate(request, user=user)
    from core_ai.services.test_generation import errors
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project", side_effect=errors.not_found("Project not found.")):
        response = CreateRunView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 404
    assert response.data["error"]["code"] == "not_found"
    assert response.data["error"]["details"] == {"resource": "project"}


def test_list_runs(repo, factory, user):
    repo.create({"project_id": PROJECT_ID, "user_id": "123", "target_url": "https://example.com", "configuration": {}, "status": "queued", "error": None})
    request = factory.get(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project", return_value=None):
        response = ListRunsView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 200
    assert response.data["total"] == 1


def test_get_run_authorized(repo, factory, user):
    created = repo.create({"project_id": PROJECT_ID, "user_id": "123", "target_url": "https://example.com", "configuration": {}, "status": "queued", "error": None})
    request = factory.get(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/{created['run_id']}")
    force_authenticate(request, user=user)
    response = GetRunView.as_view()(request, project_id=PROJECT_ID, run_id=created["run_id"])
    assert response.status_code == 200


def test_get_run_user_mismatch(repo, factory, user):
    created = repo.create({"project_id": PROJECT_ID, "user_id": "456", "target_url": "https://example.com", "configuration": {}, "status": "queued", "error": None})
    request = factory.get(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/{created['run_id']}")
    force_authenticate(request, user=user)
    response = GetRunView.as_view()(request, project_id=PROJECT_ID, run_id=created["run_id"])
    assert response.status_code == 404


def test_get_run_project_mismatch(repo, factory, user):
    created = repo.create({"project_id": "11111111-1111-1111-1111-111111111111", "user_id": "123", "target_url": "https://example.com", "configuration": {}, "status": "queued", "error": None})
    request = factory.get(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/{created['run_id']}")
    force_authenticate(request, user=user)
    response = GetRunView.as_view()(request, project_id=PROJECT_ID, run_id=created["run_id"])
    assert response.status_code == 404


def test_artifact_placeholder(repo, factory, user):
    created = repo.create({"project_id": PROJECT_ID, "user_id": "123", "target_url": "https://example.com", "configuration": {}, "status": "queued", "error": None})
    request = factory.get(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/{created['run_id']}/artifacts/fa_1234567890")
    force_authenticate(request, user=user)
    response = GetArtifactView.as_view()(request, project_id=PROJECT_ID, run_id=created["run_id"], artifact_id="fa_1234567890")
    assert response.status_code == 404
    assert response.data["error"]["code"] == "artifact_not_found"
