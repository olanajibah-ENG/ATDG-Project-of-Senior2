import hashlib
import hmac
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from core_upm.models import AffectedRun, Project, Repository, ScmBinding, ScmIngress
from core_upm.celery_tasks.affected_tasks import handle_signed_delivery
from core_upm.services.affected_webhook import configure_binding


@override_settings(F4_ROLLOUT_ENABLED=True)
class SignedWebhookTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="webhook-owner", email="fixture@example.com")
        self.project = Project.objects.create(project_name="Webhook", user=self.owner)
        self.repo = Repository.objects.create(
            project=self.project, repo_name="fixture", repo_url="https://github.com/example/fixture",
            source_type="github", branch="main", last_commit_sha="a" * 40,
        )
        self.client = APIClient()
        self.url = reverse("github-webhook", kwargs={"project_id": self.project.pk})
        self.body = {"after": "b" * 40, "before": "a" * 40, "ref": "refs/heads/main"}
        self.binding, self.secret = configure_binding(self.project.pk, self.owner.pk, self.repo.pk)

    def send(self, secret=None, delivery="delivery-1", body=None, event="push", url=None):
        raw = json.dumps(body or self.body).encode()
        headers = {"HTTP_X_GITHUB_EVENT": event, "HTTP_X_GITHUB_DELIVERY": delivery}
        if secret is not None:
            headers["HTTP_X_HUB_SIGNATURE_256"] = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return self.client.post(url or self.url, raw, content_type="application/json", **headers)

    @patch("core_upm.views.github_views.process_signed_delivery.apply_async")
    def test_cutover_duplicate_and_rotation(self, queue):
        first = self.send(self.secret)
        self.assertEqual(first.status_code, 202, first.data)
        self.assertEqual(self.send(self.secret).status_code, 200)
        queue.assert_called_once()
        self.binding.refresh_from_db()
        self.assertTrue(self.binding.signed_only)
        self.assertEqual(self.send().status_code, 401)
        self.assertEqual(self.send("incorrect").status_code, 401)

        _, new_secret = configure_binding(self.project.pk, self.owner.pk, self.repo.pk, rotate=True)
        self.assertEqual(self.send(self.secret, "delivery-2").status_code, 202)
        self.assertEqual(self.send(new_secret, "delivery-3").status_code, 202)
        configure_binding(self.project.pk, self.owner.pk, self.repo.pk, retire=True)
        self.assertEqual(self.send(self.secret, "delivery-4").status_code, 401)
        self.assertEqual(self.send(new_secret, "delivery-4").status_code, 202)

    @patch("core_upm.views.github_views.process_signed_delivery.apply_async")
    def test_failed_enqueue_preserves_delivery_and_replay(self, queue):
        queue.side_effect = RuntimeError("broker down")
        self.assertEqual(self.send(self.secret).status_code, 503)
        ingress = ScmIngress.objects.get()
        self.assertIsNone(ingress.accepted_at)
        queue.side_effect = None
        self.assertEqual(self.send(self.secret).status_code, 202)
        ingress.refresh_from_db()
        self.assertIsNotNone(ingress.accepted_at)
        self.assertEqual(self.send(self.secret).status_code, 200)
        self.assertEqual(queue.call_count, 2)

    @patch("core_upm.views.github_views.process_signed_delivery.apply_async")
    def test_ignored_and_unknown_events(self, queue):
        self.assertEqual(self.send(self.secret, event="ping").status_code, 200)
        self.assertEqual(self.send(self.secret, body={**self.body, "ref": "refs/tags/v1"}).status_code, 200)
        self.assertEqual(self.send(self.secret, body={**self.body, "deleted": True}).status_code, 200)
        unknown = reverse("github-webhook", kwargs={"project_id": "00000000-0000-0000-0000-000000000001"})
        self.assertEqual(self.send(self.secret, url=unknown).status_code, 401)
        queue.assert_not_called()

    @patch("core_upm.celery_tasks.affected_tasks.process_github_sync_task.apply_async")
    @patch("core_upm.celery_tasks.affected_tasks.GitHubService")
    @patch("core_upm.views.github_views.process_signed_delivery.apply_async")
    def test_disabled_signed_binding_preserves_legacy_sync(self, queue, github, sync):
        self.assertEqual(self.send(self.secret).status_code, 202)
        github.return_value.observe_tracked_head.return_value = ("b" * 40, "")
        github.return_value.get_changed_files.return_value = [("source.py", "def f(): pass", "python")]
        ingress = ScmIngress.objects.get()
        self.assertFalse(ingress.f4_requested)
        self.assertEqual(handle_signed_delivery(ingress.pk), "legacy_sync")
        self.assertEqual(handle_signed_delivery(ingress.pk), "duplicate")
        sync.assert_called_once()
        self.assertEqual(sync.call_args.kwargs["kwargs"]["user_email"], self.owner.email)
        self.assertFalse(AffectedRun.objects.exists())

    @patch("core_upm.celery_tasks.affected_tasks.GitHubService")
    @patch("core_upm.views.github_views.process_signed_delivery.apply_async")
    def test_enabled_signed_binding_admits_only_verified_current_head(self, queue, github):
        self.send(self.secret, event="ping")
        configure_binding(self.project.pk, self.owner.pk, self.repo.pk, enabled=True)
        self.assertEqual(self.send(self.secret).status_code, 202)
        github.return_value.observe_tracked_head.return_value = ("b" * 40, "")
        ingress = ScmIngress.objects.get()
        self.assertTrue(ingress.f4_requested)
        run_id = handle_signed_delivery(ingress.pk)
        self.assertEqual(str(AffectedRun.objects.get().pk), run_id)
        self.assertEqual(handle_signed_delivery(ingress.pk), "duplicate")

        later = {**self.body, "after": "c" * 40}
        self.assertEqual(self.send(self.secret, "delivery-2", later).status_code, 202)
        old = ScmIngress.objects.get(delivery_id="github:delivery-2")
        self.assertEqual(handle_signed_delivery(old.pk), "stale_head")
        self.assertEqual(AffectedRun.objects.count(), 1)

    @patch("core_upm.views.github_views.GitHubService")
    def test_legacy_unsigned_flow_until_signed_cutover(self, github):
        github.return_value.get_changed_files.return_value = []
        self.assertEqual(self.send().status_code, 200)
        self.assertFalse(AffectedRun.objects.exists())
        self.assertFalse(ScmIngress.objects.exists())

    @patch("core_upm.views.github_views.process_signed_delivery.apply_async")
    def test_connect_owner_enable_disable_and_secret_disclosure(self, queue):
        connect = reverse("github-connect", kwargs={"project_id": self.project.pk})
        other = get_user_model().objects.create_user(username="not-owner")
        self.client.force_authenticate(other)
        self.assertEqual(self.client.post(connect, {"f4_enabled": True}, format="json").status_code, 403)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post(connect, {"f4_enabled": True}, format="json").status_code, 409)
        self.client.force_authenticate(None)
        self.assertEqual(self.send(self.secret, event="ping").status_code, 200)
        self.client.force_authenticate(self.owner)
        enabled = self.client.post(connect, {"f4_enabled": True}, format="json")
        self.assertEqual(enabled.status_code, 200, enabled.data)
        self.assertTrue(enabled.data["f4_enabled"])
        self.assertNotIn("webhook_secret", enabled.data)
        disabled = self.client.post(connect, {"f4_enabled": False}, format="json")
        self.assertEqual(disabled.status_code, 200, disabled.data)
        self.assertFalse(disabled.data["f4_enabled"])
        rotated = self.client.post(connect, {"rotate_webhook_secret": True}, format="json")
        self.assertEqual(rotated.status_code, 200, rotated.data)
        self.assertIn("webhook_secret", rotated.data)
        self.binding.refresh_from_db()
        self.assertNotEqual(bytes(self.binding.signing_secret), rotated.data["webhook_secret"].encode())

    def test_owner_can_read_binding_status_without_mutation_or_secrets(self):
        connect = reverse("github-connect", kwargs={"project_id": self.project.pk})
        other = get_user_model().objects.create_user(username="status-not-owner")
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(connect).status_code, 403)
        self.client.force_authenticate(self.owner)
        original_revision = self.binding.control_revision
        response = self.client.get(connect)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["secret_provisioned"])
        self.assertFalse(response.data["signed_verified"])
        self.assertEqual(response.data["webhook_path"], self.url)
        self.assertEqual(response.data["tracked_branch"], "main")
        self.assertNotIn("webhook_secret", response.data)
        self.assertNotIn("credential_ref", response.data)
        self.binding.refresh_from_db()
        self.assertEqual(self.binding.control_revision, original_revision)
        self.binding.delete()
        response = self.client.get(connect)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["signing_mode"], "legacy_migration")
        self.assertFalse(response.data["secret_provisioned"])
        self.assertIsNone(response.data["binding_id"])
        self.assertFalse(ScmBinding.objects.filter(project=self.project).exists())


    @patch("core_upm.views.github_views.process_github_sync_task.delay")
    @patch("core_upm.views.github_views.GitHubService")
    def test_new_connect_provisions_signed_binding_and_pins_initial_fetch(self, github, sync):
        project = Project.objects.create(project_name="New", user=self.owner)
        github.return_value.get_latest_commit_sha.return_value = "e" * 40
        github.return_value.get_all_files.return_value = [("source.py", "def f(): pass", "python")]
        sync.return_value.id = "fixture-task"
        self.client.force_authenticate(self.owner)
        url = reverse("github-connect", kwargs={"project_id": project.pk})
        response = self.client.post(url, {"repo_url": "https://github.com/example/new", "branch": "main"}, format="json")
        self.assertEqual(response.status_code, 202, response.data)
        self.assertIn("webhook_secret", response.data)
        self.assertEqual(response.data["signing_mode"], "signed_only")
        self.assertFalse(response.data["f4_enabled"])
        github.return_value.get_all_files.assert_called_once_with("https://github.com/example/new", "e" * 40)
        binding = ScmBinding.objects.get(project=project)
        self.assertIsNone(binding.signed_verified_at)
        self.client.force_authenticate(None)
        webhook = reverse("github-webhook", kwargs={"project_id": project.pk})
        self.assertEqual(self.send(url=webhook).status_code, 401)
