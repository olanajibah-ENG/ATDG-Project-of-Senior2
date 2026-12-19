from unittest.mock import Mock, patch

from django.test import override_settings, TestCase

from core_upm.models import ControlIntent, Project, Repository, ScmBinding
from core_upm.services.affected_control import admit_verified_head, settle_scm_auth_failure
from core_upm.celery_tasks.affected_tasks import dispatch_notification
from django.contrib.auth import get_user_model
from django.utils import timezone


@override_settings(F4_NOTIFICATION_TOKEN="fixture-notification-key")
class NotificationDispatchTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="notice-owner", email="owner@example.invalid")
        project = Project.objects.create(project_name="Notice", user=owner)
        repo = Repository.objects.create(project=project, repo_name="fixture")
        self.binding = ScmBinding.objects.create(
            project=project, repository=repo, tracked_ref="refs/heads/main", billing_user=owner,
            signed_only=True, signed_verified_at=timezone.now(), f4_enabled=True)
        self.run, _ = admit_verified_head(self.binding.pk, "a"*40, 0, origin="fixture")

    @patch("core_upm.celery_tasks.affected_tasks.requests.post")
    def test_binding_auth_throttle_and_stable_receiver_key(self, post):
        self.binding.refresh_from_db()
        revision = self.binding.control_revision
        settle_scm_auth_failure(self.binding.pk, revision)
        settle_scm_auth_failure(self.binding.pk, revision)
        intent = ControlIntent.objects.get(binding=self.binding, kind="notification")
        post.return_value = Mock(status_code=201, json=Mock(return_value={"idempotency_key": intent.delivery_key}))
        self.assertEqual(dispatch_notification(intent.pk), "accepted")
        self.assertEqual(dispatch_notification(intent.pk), "duplicate")
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["json"]["recipient"], "owner@example.invalid")
        self.assertEqual(post.call_args.kwargs["json"]["kind"], "scm_auth_failed")
