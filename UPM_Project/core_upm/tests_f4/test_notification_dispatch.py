from unittest.mock import Mock, patch
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import requests

from django.test import override_settings, TestCase, TransactionTestCase
from django.db import close_old_connections, connection

from core_upm.models import ControlIntent, Project, Repository, ScmBinding
from core_upm.services.affected_control import admit_verified_head, fail_attempt, settle_scm_auth_failure
from core_upm.celery_tasks.affected_tasks import dispatch_notification, dispatch_notifications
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

    @patch("core_upm.celery_tasks.affected_tasks.deliver_notification.apply_async")
    @patch("core_upm.celery_tasks.affected_tasks.requests.post")
    def test_outbox_recovers_enqueue_failure_and_lost_receiver_ack(self, post, enqueue):
        self.binding.refresh_from_db()
        settle_scm_auth_failure(self.binding.pk, self.binding.control_revision)
        intent = ControlIntent.objects.get(binding=self.binding, kind="notification")
        enqueue.side_effect = [ConnectionError("broker offline"), None]
        dispatch_notifications()
        intent.refresh_from_db()
        self.assertIsNone(intent.dispatched_at)
        ControlIntent.objects.filter(pk=intent.pk).update(next_dispatch_at=timezone.now() - timedelta(seconds=1))
        dispatch_notifications()
        self.assertEqual(enqueue.call_count, 2)

        post.side_effect = [requests.Timeout("receiver acknowledgement lost"),
                            Mock(status_code=200, json=Mock(return_value={"idempotency_key": intent.delivery_key}))]
        with self.assertRaises(requests.Timeout):
            dispatch_notification(intent.pk)
        intent.refresh_from_db()
        self.assertIsNone(intent.dispatched_at)
        self.assertEqual(dispatch_notification(intent.pk), "accepted")
        self.assertEqual(dispatch_notification(intent.pk), "duplicate")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].kwargs["json"], post.call_args_list[1].kwargs["json"])


class AuthenticationThrottleConcurrencyTests(TransactionTestCase):
    def test_auth_failures_across_heads_keep_one_binding_notice(self):
        if connection.vendor != "mysql":
            self.skipTest("Requires MySQL binding row locks")
        owner = get_user_model().objects.create_user(username="auth-race", email="owner@example.invalid")
        project = Project.objects.create(project_name="Auth race", user=owner)
        repo = Repository.objects.create(project=project, repo_name="fixture")
        binding = ScmBinding.objects.create(project=project, repository=repo, tracked_ref="refs/heads/main",
                                            billing_user=owner, signed_only=True,
                                            signed_verified_at=timezone.now(), f4_enabled=True)
        first, _ = admit_verified_head(binding.pk, "a" * 40, 0, origin="fixture")
        fail_attempt(binding.pk, first.pk, 1, 1, "scm_auth_failed")
        binding.refresh_from_db()
        second, _ = admit_verified_head(binding.pk, "b" * 40, binding.control_revision, origin="fixture")
        fail_attempt(binding.pk, second.pk, 1, 2, "scm_error")
        binding.refresh_from_db()
        revision = binding.control_revision
        barrier = Barrier(2)

        def detect_auth_failure():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return settle_scm_auth_failure(binding.pk, revision)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(detect_auth_failure) for _ in range(2)]
            self.assertTrue(all(result.result(timeout=20) for result in results))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, first.reason), ("failed", "scm_auth_failed"))
        self.assertEqual((second.status, second.reason), ("failed", "scm_auth_failed"))
        self.assertEqual(ControlIntent.objects.filter(binding=binding, kind="notification").count(), 1)
