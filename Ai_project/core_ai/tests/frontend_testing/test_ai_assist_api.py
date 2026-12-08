"""API tests for Spec 08 AiScenarioSuggestView (fake assist only)."""

import json
from unittest.mock import Mock, patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from core_ai.views.frontend_test_views import AiScenarioSuggestView
from core_ai.services.frontend_testing.errors import ApiError


PROJECT_ID = "550e8400-e29b-41d4-a716-446655440000"
URL = f"/api/analysis/tests/projects/{PROJECT_ID}/ai-scenario-suggestions/"

DRAFT = {
    "suggested_steps": [{"action": "goto", "url": "/login"}],
    "warnings": [],
    "usage": {"model": "m", "prompt_tokens": 1, "completion_tokens": 2,
              "calls": 1},
}


@pytest.fixture
def factory():
    return APIRequestFactory()


@pytest.fixture
def user():
    value = Mock()
    value.id = "123"
    value.is_authenticated = True
    return value


def _post(factory, user, payload):
    request = factory.post(URL, payload, format="json")
    force_authenticate(request, user=user)
    return request


def _call(request):
    return AiScenarioSuggestView.as_view()(request, project_id=PROJECT_ID)


def test_suggest_200(factory, user):
    payload = {"target_url": "http://8.8.8.8/", "goal": "log in",
               "ownership_confirmed": True, "secret_names": ["TEST_PASS"]}
    request = _post(factory, user, payload)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project",
               return_value=None), \
         patch("core_ai.services.frontend_testing.ai_assist.suggest",
               return_value=DRAFT) as suggest, \
         patch("core_ai.views.frontend_test_views.record_audit") as audit:
        response = _call(request)
    assert response.status_code == 200
    assert response.data["suggested_steps"] == DRAFT["suggested_steps"]
    assert response.data["usage"]["calls"] == 1
    kwargs = suggest.call_args.kwargs
    assert kwargs["secret_names"] == ["TEST_PASS"]
    assert kwargs["context_mode"] == "none"
    # audit recorded with run_id None and non-sensitive fields only
    args, ckwargs = audit.call_args
    assert args[0] == "ai_suggestion"
    assert args[2] is None
    assert ckwargs["changes"]["status"] == "completed"
    assert "goal" not in json.dumps(ckwargs["changes"])


def test_suggest_no_run_no_task(factory, user):
    payload = {"target_url": "http://8.8.8.8/", "goal": "g",
               "ownership_confirmed": True}
    request = _post(factory, user, payload)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project",
               return_value=None), \
         patch("core_ai.services.frontend_testing.ai_assist.suggest",
               return_value=DRAFT), \
         patch("core_ai.views.frontend_test_views.get_run_repo") as repo, \
         patch("core_ai.views.frontend_test_views.current_app") as celery:
        response = _call(request)
    assert response.status_code == 200
    repo.return_value.create.assert_not_called()
    celery.send_task.assert_not_called()


def test_suggest_validation_errors(factory, user):
    cases = [
        {"goal": "g", "ownership_confirmed": True},                      # no target_url
        {"target_url": "http://8.8.8.8/", "goal": "g"},                  # no ownership
        {"target_url": "http://8.8.8.8/", "goal": "g",
         "ownership_confirmed": False},                                  # false ownership
        {"target_url": "http://8.8.8.8/", "goal": "g",
         "ownership_confirmed": True, "context": "bogus"},               # bad enum
        {"target_url": "http://8.8.8.8/", "goal": "g",
         "ownership_confirmed": True, "secret_names": ["bad name!"]},    # bad name
        {"target_url": "http://8.8.8.8/", "goal": "g",
         "ownership_confirmed": True, "mode": "scenario"},               # unknown field
        {"target_url": "http://localhost:9/", "goal": "g",
         "ownership_confirmed": True},                                   # SSRF L1
    ]
    for payload in cases:
        request = _post(factory, user, payload)
        with patch("core_ai.views.frontend_test_views.ensure_can_use_project",
                   return_value=None), \
             patch("core_ai.views.frontend_test_views.record_audit"):
            response = _call(request)
        assert response.status_code == 400, (payload, response.status_code,
                                             getattr(response, "data", None))


def test_suggest_quota_429(factory, user):
    payload = {"target_url": "http://8.8.8.8/", "goal": "g",
               "ownership_confirmed": True}
    request = _post(factory, user, payload)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project",
               return_value=None), \
         patch("core_ai.services.frontend_testing.ai_assist.suggest",
               side_effect=ApiError("rate_limited", "Daily AI suggestion limit reached.",
                                    {"retry_after_seconds": 60})), \
         patch("core_ai.views.frontend_test_views.record_audit"):
        response = _call(request)
    assert response.status_code == 429
    assert response.data["error"]["code"] == "rate_limited"


def test_suggest_unavailable_503(factory, user):
    payload = {"target_url": "http://8.8.8.8/", "goal": "g",
               "ownership_confirmed": True}
    request = _post(factory, user, payload)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project",
               return_value=None), \
         patch("core_ai.services.frontend_testing.ai_assist.suggest",
               side_effect=ApiError("service_unavailable", "down",
                                    {"code": "assist_unavailable"})), \
         patch("core_ai.views.frontend_test_views.record_audit"):
        response = _call(request)
    assert response.status_code == 503


def test_suggest_invalid_502(factory, user):
    payload = {"target_url": "http://8.8.8.8/", "goal": "g",
               "ownership_confirmed": True}
    request = _post(factory, user, payload)
    with patch("core_ai.views.frontend_test_views.ensure_can_use_project",
               return_value=None), \
         patch("core_ai.services.frontend_testing.ai_assist.suggest",
               side_effect=ApiError("assist_invalid", "bad steps",
                                    {"reason": "validation_failed"})), \
         patch("core_ai.views.frontend_test_views.record_audit"):
        response = _call(request)
    assert response.status_code == 502
    assert response.data["error"]["code"] == "assist_invalid"
