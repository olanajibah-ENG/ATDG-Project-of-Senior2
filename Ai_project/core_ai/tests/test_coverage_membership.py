from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.backends import TokenBackend

from core_ai.services.coverage_history.coverage_repository import CoverageRepository
from core_ai.services.upm_project_access import get_project_access
from core_ai.api_errors import ApiError


_SIGNING_KEY = "coverage-membership-test-signing-key"
_PROJECT_ID = "062d3382-3f12-4417-9277-fa9f64b5fcd8"


@override_settings(TESTGEN_JWT_SIGNING_KEY=_SIGNING_KEY)
class CoverageMembershipTests(SimpleTestCase):
    def request_history(self, role, project_id=_PROJECT_ID, params=None):
        claims = {
            "user_id": 1,
            "token_type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        }
        if role is not None:
            claims["role_type"] = role
        token = TokenBackend("HS256", _SIGNING_KEY).encode(claims)
        response = APIClient().get(
            reverse("coverage-history", kwargs={"project_id": project_id}),
            data=params or {},
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
        return response, token

    def test_authorized_mixed_history_degrades_without_affected_points(self):
        manual = {"snapshot_id": "manual-1", "project_id": _PROJECT_ID, "version_number": 1,
                  "created_at": datetime.now(timezone.utc), "source": "manual", "partial": False}
        unavailable = ApiError(503, "affected_control_unavailable", "unavailable")
        with patch.object(get_project_access(), "status_of", return_value=200), patch.object(
            CoverageRepository, "from_settings",
        ) as repository:
            repository.return_value.list_history.side_effect = [unavailable, [manual], unavailable, [manual], unavailable]
            response, _ = self.request_history("DEVELOPER")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["X-Affected-Unavailable"], "true")
            self.assertEqual([point["snapshot_id"] for point in response.data], ["manual-1"])
            response, _ = self.request_history("DEVELOPER", params={"include_availability": "true"})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.data["affected_unavailable"])
            self.assertEqual(response.data["points"][0]["snapshot_id"], "manual-1")
            response, _ = self.request_history("DEVELOPER", params={"source": "affected"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(repository.return_value.list_history.call_args_list[1].kwargs["source"], "manual")

    def test_reviewer_reads_without_upm_request(self):
        with patch.object(get_project_access(), "status_of") as status_of, patch.object(
            CoverageRepository, "from_settings",
        ) as repository:
            repository.return_value.list_history.return_value = []
            response, _ = self.request_history("REVIEWER")
            self.assertEqual(response.status_code, 200)
            status_of.assert_not_called()
            repository.return_value.list_history.assert_called_once()

    def test_developer_passes_original_token_to_upm(self):
        with patch.object(get_project_access(), "status_of", return_value=200) as status_of, patch.object(
            CoverageRepository, "from_settings",
        ) as repository:
            repository.return_value.list_history.return_value = []
            response, token = self.request_history("DEVELOPER")
            self.assertEqual(response.status_code, 200)
            status_of.assert_called_once_with(_PROJECT_ID, token)
            repository.return_value.list_history.assert_called_once()

    def test_developer_ownership_denial_and_upm_failure_skip_mongo(self):
        for upm_status, expected in ((403, 403), (404, 403), (401, 401), (None, 503), (500, 503)):
            with self.subTest(upm_status=upm_status), patch.object(
                get_project_access(), "status_of", return_value=upm_status,
            ) as status_of, patch.object(CoverageRepository, "from_settings") as repository:
                response, token = self.request_history("DEVELOPER")
                self.assertEqual(response.status_code, expected)
                status_of.assert_called_once_with(_PROJECT_ID, token)
                repository.assert_not_called()

    def test_disallowed_role_or_invalid_developer_project_skips_upm_and_mongo(self):
        with patch.object(get_project_access(), "status_of") as status_of, patch.object(
            CoverageRepository, "from_settings",
        ) as repository:
            for role, project_id in (("ADMIN", _PROJECT_ID), (None, _PROJECT_ID), ("DEVELOPER", "?x")):
                with self.subTest(role=role, project_id=project_id):
                    response, _ = self.request_history(role, project_id)
                    self.assertEqual(response.status_code, 403)
            status_of.assert_not_called()
            repository.assert_not_called()
