from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core_upm.models import QuotaAudit, QuotaPolicy, Role
from core_upm.quota_policies import create_policy, disable_policy, update_policy


class QuotaPolicyApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.admin = user_model.objects.create_user(username="quota-admin")
        cls.developer = user_model.objects.create_user(username="quota-developer")
        cls.admin.profile.role = Role.objects.create(role_name="Admin", role_type="ADMIN")
        cls.admin.profile.save(update_fields=["role"])
        Role.objects.create(role_name="Developer", role_type="DEVELOPER")

    def authenticate(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")

    def test_cache_invalidates_after_commit_and_not_after_audit_failure(self):
        actor = self.admin.pk
        with patch("core_upm.quota_policies.invalidate_effective_policies") as invalidate:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                policy = create_policy(actor_id=actor, scope_type="global")
                update_policy(policy.pk, actor_id=actor, max_requests=5,
                              max_input_tokens=None, max_output_tokens=None)
                disable_policy(policy.pk, actor_id=actor)
                disable_policy(policy.pk, actor_id=actor)
                invalidate.assert_not_called()
                with patch.object(QuotaAudit.objects, "create", side_effect=IntegrityError):
                    with self.assertRaises(IntegrityError):
                        create_policy(actor_id=actor, scope_type="role", scope_value="DEVELOPER")
            self.assertEqual(len(callbacks), 3)
            self.assertEqual(invalidate.call_count, 3)
            self.assertFalse(QuotaPolicy.objects.filter(scope_type="role").exists())

    def test_all_verbs_require_admin(self):
        collection = reverse("quota-policy-list")
        detail = reverse("quota-policy-detail", args=[1])
        for user, expected in ((None, 401), (self.developer, 403)):
            if user:
                self.authenticate(user)
            for verb, url in (("get", collection), ("post", collection), ("put", detail), ("delete", detail)):
                with self.subTest(user=user, verb=verb):
                    self.assertEqual(getattr(self.client, verb)(url).status_code, expected)
        self.assertFalse(QuotaPolicy.objects.exists())

    @override_settings(QUOTA_MAX_REQUESTS=50)
    def test_policy_lifecycle_preserves_audit(self):
        self.authenticate(self.admin)
        url = reverse("quota-policy-list")
        data = {"scope_type": "global", "max_requests": 50}
        self.assertEqual(self.client.post(url, {**data, "max_requests": 51}, format="json").status_code, 400)
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data["scope_value"])
        policy_id = response.data["id"]
        self.assertEqual(self.client.post(url, data, format="json").status_code, 409)
        detail = reverse("quota-policy-detail", args=[policy_id])
        response = self.client.put(detail, {
            "max_requests": 20, "max_input_tokens": None, "max_output_tokens": 0,
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["max_output_tokens"], 0)
        self.assertEqual(self.client.delete(detail).status_code, 204)
        self.assertEqual(self.client.delete(detail).status_code, 204)
        listing = self.client.get(url)
        self.assertEqual(listing.status_code, 200)
        self.assertFalse(listing.data["policies"][0]["active"])
        self.assertEqual([event["action"] for event in listing.data["audit"]], ["disable", "update", "create"])
        self.assertEqual(listing.data["audit"][0]["actor_id"], self.admin.pk)
        self.assertEqual(listing.data["audit"][1]["before"]["max_requests"], 50)
        self.assertEqual(QuotaAudit.objects.count(), 3)

    @override_settings(QUOTA_MAX_REQUESTS=12)
    def test_scope_validation_and_configurable_ceiling(self):
        self.authenticate(self.admin)
        url = reverse("quota-policy-list")
        for scope, value in (
            ("user", "999999"), ("role", "MISSING"),
            ("user", "service:documentation"), ("role", "service:documentation"),
            ("global", "not-null"),
        ):
            with self.subTest(scope=scope, value=value):
                response = self.client.post(url, {"scope_type": scope, "scope_value": value}, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("scope_value", response.data)
        for scope, value in (("user", str(self.developer.pk)), ("role", "DEVELOPER")):
            payload = {"scope_type": scope, "scope_value": value, "max_requests": 13}
            response = self.client.post(url, payload, format="json")
            self.assertEqual(response.status_code, 400)
            self.assertIn("max_requests", response.data)
            payload["max_requests"] = 12
            response = self.client.post(url, payload, format="json")
            self.assertEqual(response.status_code, 201, response.data)
            detail = reverse("quota-policy-detail", args=[response.data["id"]])
            response = self.client.put(detail, {
                "max_requests": 13, "max_input_tokens": None, "max_output_tokens": None,
            }, format="json")
            self.assertEqual(response.status_code, 400)
            self.assertIn("max_requests", response.data)
