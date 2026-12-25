"""
API tests for F6 frontend run endpoints.
"""

import json
from unittest.mock import Mock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from core_ai.repository.frontend_run_repo import InMemoryFrontendRunRepo, set_run_repo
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
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project", return_value=None), \
         patch("core_ai.views.frontend_test_views.RateLimiter") as limiter, \
         patch("core_ai.views.frontend_test_views.current_app") as celery_app:
        limiter.return_value.check_rate_limit.return_value = None
        response = CreateRunView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 202
    assert response.data["run_id"].startswith("fr_")
    assert response.data["status"] == "queued"
    celery_app.send_task.assert_called_once()
    assert celery_app.send_task.call_args.kwargs["queue"] == "test_frontend"
    assert celery_app.send_task.call_args.args[0] == "f6.run_smoke"


def test_create_run_dispatch_failure_returns_503(repo, factory, user):
    request = factory.post(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs", {"target_url": "http://8.8.8.8:80", "configuration": {}}, format="json")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project", return_value=None), \
         patch("core_ai.views.frontend_test_views.RateLimiter"), \
         patch("core_ai.views.frontend_test_views.current_app") as celery_app:
        celery_app.send_task.side_effect = ConnectionError("redis down")
        response = CreateRunView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 503
    assert response.data["error"]["code"] == "task_dispatch_failed"
    run, = repo.list_by_project(PROJECT_ID, "123")
    assert run["status"] == "environment_error"
    assert run["error"]["code"] == "task_dispatch_failed"
    assert repo.count_active("123") == 0


def test_create_run_dispatch_ack_lost_after_worker_claim_returns_accepted(repo, factory, user):
    request = factory.post(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs",
        {"target_url": "http://8.8.8.8:80", "configuration": {}},
        format="json",
    )
    force_authenticate(request, user=user)

    def claim_then_lose_ack(*args, **kwargs):
        run_id = kwargs["args"][0]
        assert repo.update_if_status(run_id, "queued", {"status": "running"})
        raise ConnectionError("broker acknowledgement lost")

    with patch("core_ai.views.frontend_test_views.ensure_can_use_project", return_value=None), \
         patch("core_ai.views.frontend_test_views.RateLimiter") as limiter, \
         patch("core_ai.views.frontend_test_views.current_app") as celery_app:
        celery_app.send_task.side_effect = claim_then_lose_ack
        response = CreateRunView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 202
    assert response.data["status"] == "running"
    assert repo.count_active("123") == 1
    limiter.return_value.decrement_counters.assert_not_called()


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


def test_artifact_not_found(repo, factory, user):
    created = repo.create({"project_id": PROJECT_ID, "user_id": "123", "target_url": "https://example.com", "configuration": {}, "status": "completed", "error": None})
    request = factory.get(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/{created['run_id']}/artifacts/fa_1234567890")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.get_artifact_store") as gs:
        gs.return_value.get_artifact.return_value = None
        response = GetArtifactView.as_view()(request, project_id=PROJECT_ID, run_id=created["run_id"], artifact_id="fa_1234567890")
    assert response.status_code == 404
    assert response.data["error"]["code"] == "not_found"


# ── Spec 05: artifact download ──────────────────────────────────────────────

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
ZIP = b"PK\x03\x04" + b"\x00" * 32


def _seed_run(repo, **extra):
    doc = {"project_id": PROJECT_ID, "user_id": "123",
           "target_url": "https://example.com", "configuration": {},
           "status": "completed", "error": None}
    doc.update(extra)
    return repo.create(doc)


def _artifact_store_with(files):
    """files: {artifact_id: (content_type, filename, bytes, type, viewport)}"""
    store = Mock()
    table = files
    def _get(run_id, aid):
        entry = table.get(aid)
        if entry is None:
            return None
        ct, fn, data, t, v = entry
        return {"content_type": ct, "filename": fn, "data": data,
                "type": t, "viewport": v}
    store.get_artifact.side_effect = _get
    return store


def test_artifact_download_png_inline(repo, factory, user):
    created = _seed_run(repo)
    store = _artifact_store_with({
        "fa_shot00001": ("image/png", "home_desktop.png", PNG,
                         "screenshot", "desktop"),
    })
    request = factory.get(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/"
        f"{created['run_id']}/artifacts/fa_shot00001")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.get_artifact_store",
               return_value=store):
        response = GetArtifactView.as_view()(
            request, project_id=PROJECT_ID, run_id=created["run_id"],
            artifact_id="fa_shot00001")
    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert "inline" in response["Content-Disposition"]
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Cache-Control"] == "private, max-age=3600"
    assert response.content == PNG


def test_artifact_download_trace_attachment(repo, factory, user):
    created = _seed_run(repo)
    store = _artifact_store_with({
        "fa_trace0001": ("application/zip", "trace-fr_x-desktop.zip", ZIP,
                         "trace", "desktop"),
    })
    request = factory.get(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/"
        f"{created['run_id']}/artifacts/fa_trace0001")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.get_artifact_store",
               return_value=store):
        response = GetArtifactView.as_view()(
            request, project_id=PROJECT_ID, run_id=created["run_id"],
            artifact_id="fa_trace0001")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"
    assert "attachment" in response["Content-Disposition"]
    assert 'filename="trace-fr_x-desktop.zip"' in response["Content-Disposition"]
    assert response["X-Content-Type-Options"] == "nosniff"


def test_artifact_download_result_json(repo, factory, user):
    created = _seed_run(repo)
    store = _artifact_store_with({
        "fa_result001": ("application/json", "result-fr_x.json",
                         b'{"schema":1}', "result", None),
    })
    request = factory.get(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/"
        f"{created['run_id']}/artifacts/fa_result001")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.get_artifact_store",
               return_value=store):
        response = GetArtifactView.as_view()(
            request, project_id=PROJECT_ID, run_id=created["run_id"],
            artifact_id="fa_result001")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert "attachment" in response["Content-Disposition"]


def test_artifact_download_owner_mismatch_404(repo, factory, user):
    other = Mock(); other.id = "999"; other.is_authenticated = True
    created = _seed_run(repo)  # owned by user 123
    request = factory.get(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/"
        f"{created['run_id']}/artifacts/fa_x")
    force_authenticate(request, user=other)
    response = GetArtifactView.as_view()(
        request, project_id=PROJECT_ID, run_id=created["run_id"],
        artifact_id="fa_x")
    assert response.status_code == 404


def test_artifact_download_expired_410(repo, factory, user):
    created = _seed_run(repo, artifacts_expired=True)
    request = factory.get(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/"
        f"{created['run_id']}/artifacts/fa_x")
    force_authenticate(request, user=user)
    response = GetArtifactView.as_view()(
        request, project_id=PROJECT_ID, run_id=created["run_id"],
        artifact_id="fa_x")
    assert response.status_code == 410
    assert response.data["error"]["code"] == "artifacts_expired"


def test_artifact_download_store_down_503(repo, factory, user):
    created = _seed_run(repo)
    store = Mock()
    store.get_artifact.side_effect = RuntimeError("mongo down")
    request = factory.get(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/"
        f"{created['run_id']}/artifacts/fa_x")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.get_artifact_store",
               return_value=store):
        response = GetArtifactView.as_view()(
            request, project_id=PROJECT_ID, run_id=created["run_id"],
            artifact_id="fa_x")
    assert response.status_code == 503


# ── Spec 07: scenario mode API ───────────────────────────────────────────────

from core_ai.repository.frontend_secret_repo import (
    InMemorySecretRepo,
    set_secret_repo,
)
from cryptography.fernet import Fernet
from django.test import override_settings

FERNET_KEY = Fernet.generate_key().decode("ascii")


@pytest.fixture
def secret_repo():
    repo = InMemorySecretRepo()
    set_secret_repo(repo)
    yield repo
    set_secret_repo(None)


SCENARIO_BODY = {
    "target_url": "https://example.com",
    "mode": "scenario",
    "ownership_confirmed": True,
    "steps": [
        {"action": "goto", "url": "/login"},
        {"action": "fill", "target": {"label": "Password"},
         "value": "${secret:PW}"},
        {"action": "click", "target": {"role": "button", "name": "Sign in"}},
    ],
    "secrets": {"PW": "sup3r-secret"},
    "allow_submit": True,
    "viewports": ["desktop"],
}


def _post(body, factory, user):
    request = factory.post(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs",
        body, format="json")
    force_authenticate(request, user=user)
    return request


def _view_patches():
    return (
        patch("core_ai.views.frontend_test_views.ensure_can_use_project",
              return_value=None),
        patch("core_ai.views.frontend_test_views.RateLimiter"),
        patch("core_ai.views.frontend_test_views.current_app"),
    )


def test_create_scenario_success(repo, factory, user, secret_repo):
    p1, p2, p3 = _view_patches()
    with p1, p2, p3 as celery_app, \
         override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(SCENARIO_BODY, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 202
    assert response.data["mode"] == "scenario"
    stored = repo.get(response.data["run_id"])
    assert stored["mode"] == "scenario"
    assert stored["scenario"]["allow_submit"] is True
    assert stored["scenario"]["viewports"] == ["desktop"]
    assert len(stored["scenario"]["steps"]) == 3
    # Plaintext secret never lands in the run doc
    assert "sup3r-secret" not in json.dumps(stored["scenario"])
    assert "sup3r-secret" not in json.dumps(stored.get("configuration") or {})
    # Encrypted secret doc exists for the worker
    doc = secret_repo.get_for_run(response.data["run_id"])
    assert doc is not None
    assert "sup3r-secret" not in json.dumps(doc["secrets"])
    celery_app.send_task.assert_called_once()

    run_id = response.data["run_id"]
    results = [{"index": 0, "action": "goto", "status": "failed"}]
    repo.update(run_id, {"steps": results})
    request = factory.get(f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs/{run_id}")
    force_authenticate(request, user=user)
    detail = GetRunView.as_view()(request, project_id=PROJECT_ID, run_id=run_id)
    assert detail.status_code == 200
    assert detail.data["steps"] == results
    assert detail.data["scenario_steps"] == stored["scenario"]["steps"]
    assert detail.data["scenario_viewports"] == ["desktop"]
    assert detail.data["allow_submit"] is True
    assert "sup3r-secret" not in json.dumps(detail.data, default=str)


def test_create_scenario_requires_ownership(repo, factory, user, secret_repo):
    body = dict(SCENARIO_BODY)
    body.pop("ownership_confirmed")
    p1, p2, p3 = _view_patches()
    with p1, p2, p3, override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(body, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 400
    assert "ownership_confirmed" in str(response.data)


def test_create_scenario_requires_steps(repo, factory, user, secret_repo):
    body = dict(SCENARIO_BODY)
    body.pop("steps")
    p1, p2, p3 = _view_patches()
    with p1, p2, p3, override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(body, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 400
    assert "steps" in str(response.data)


def test_create_scenario_rejects_smoke_fields(repo, factory, user, secret_repo):
    body = dict(SCENARIO_BODY, crawl_depth=1)
    p1, p2, p3 = _view_patches()
    with p1, p2, p3, override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(body, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 400


def test_create_smoke_rejects_scenario_fields(repo, factory, user):
    request = factory.post(
        f"/api/analysis/tests/projects/{PROJECT_ID}/frontend-runs",
        {"target_url": "https://example.com", "steps": [{"action": "goto", "url": "/"}]},
        format="json")
    force_authenticate(request, user=user)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project",
               return_value=None), \
         patch("core_ai.views.frontend_test_views.RateLimiter"):
        response = CreateRunView.as_view()(request, project_id=PROJECT_ID)
    assert response.status_code == 400


def test_create_scenario_undefined_secret_ref_400(repo, factory, user, secret_repo):
    body = dict(SCENARIO_BODY)
    body["steps"] = [{"action": "fill", "target": {"label": "P"},
                      "value": "${secret:UNDEFINED}"}]
    p1, p2, p3 = _view_patches()
    with p1, p2, p3, override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(body, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 400
    assert "UNDEFINED" in str(response.data)


def test_create_scenario_nested_config_secrets_not_persisted(
        repo, factory, user, secret_repo):
    """configuration.secrets must be validated+encrypted but never stored."""
    body = {
        "target_url": "https://example.com",
        "mode": "scenario",
        "ownership_confirmed": True,
        "configuration": {"secrets": {"PW": "nested-secret"}},
        "steps": [{"action": "fill", "target": {"label": "P"},
                   "value": "${secret:PW}"}],
    }
    p1, p2, p3 = _view_patches()
    with p1, p2, p3, override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(body, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 202
    stored = repo.get(response.data["run_id"])
    assert "nested-secret" not in json.dumps(stored, default=str)
    assert "secrets" not in (stored.get("configuration") or {})
    doc = secret_repo.get_for_run(response.data["run_id"])
    assert doc is not None


def test_create_scenario_bad_step_400(repo, factory, user, secret_repo):
    body = dict(SCENARIO_BODY)
    body["steps"] = [{"action": "evaluate", "script": "alert(1)"}]
    p1, p2, p3 = _view_patches()
    with p1, p2, p3, override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(body, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 400


def test_create_scenario_dispatch_failure_cleans_secrets(
        repo, factory, user, secret_repo):
    p1, p2, p3 = _view_patches()
    celery_app = Mock()
    celery_app.send_task.side_effect = ConnectionError("redis down")
    with p1, p2 as _rl, patch(
            "core_ai.views.frontend_test_views.current_app",
            celery_app), override_settings(F6_SECRETS_KEY=FERNET_KEY):
        response = CreateRunView.as_view()(_post(SCENARIO_BODY, factory, user),
                                           project_id=PROJECT_ID)
    assert response.status_code == 503
    # No secret doc may linger for a run that was never dispatched.
    runs = repo.list_by_project(PROJECT_ID, "123")
    for run in runs:
        assert secret_repo.get_for_run(run["run_id"]) is None
