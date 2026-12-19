from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core_upm.models import AffectedRun, Project, Repository, ScmBinding
from core_upm.models.affected import ControlIntent, PublicationManifest, ScmVersionBinding, StageClaim
from core_upm.services.affected_control import admit_verified_head, operation_key


@override_settings(INTERNAL_SERVICE_KEY="f4-fixture-service-key")
class PublicationTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="f4-publication-owner")
        self.project = Project.objects.create(project_name="Publication", user=owner)
        repo = Repository.objects.create(project=self.project, repo_name="fixture")
        self.binding = ScmBinding.objects.create(
            project=self.project, repository=repo, tracked_ref="refs/heads/main",
            billing_user=owner, signed_only=True, signed_verified_at=timezone.now(), f4_enabled=True,
        )
        self.head = "a" * 40
        self.run, _ = admit_verified_head(self.binding.pk, self.head, 0, origin="webhook")
        self.client = APIClient()
        self.client.credentials(HTTP_X_INTERNAL_KEY="f4-fixture-service-key")
        self.scope = {
            "project_id": str(self.project.pk), "binding_id": str(self.binding.pk),
            "run_id": str(self.run.pk), "branch_sequence": 1, "attempt_number": 1,
            "stage": "sandbox", "batch_id": "0",
            "operation_key": operation_key(self.run.pk, 1, "sandbox", "0"),
        }

    def claim(self, request_id="first", **overrides):
        return self.client.post(reverse("f4-claims"), {
            **self.scope, "claim_request_id": request_id, **overrides,
        }, format="json")

    def commit_data(self, claim, **overrides):
        return {
            **self.scope, "claim_id": claim["claim_id"], "claim_generation": claim["claim_generation"],
            "payload_ref": "fixture-payload", "payload_digest": "d" * 64,
            "outcome": {"kind": "progress", "status": "running"}, **overrides,
        }

    def commit(self, data):
        return self.client.post(reverse("f4-commits"), data, format="json")

    def expire(self, claim):
        StageClaim.objects.filter(pk=claim["claim_id"]).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )

    def advance(self):
        admit_verified_head(self.binding.pk, "b" * 40, 1, origin="webhook")

    def test_authentication_and_project_scope(self):
        self.client.credentials()
        self.assertEqual(self.claim().status_code, 401)
        self.client.credentials(HTTP_X_INTERNAL_KEY="f4-fixture-service-key")
        other = Project.objects.create(project_name="Other")
        response = self.claim(project_id=str(other.pk))
        self.assertEqual(response.status_code, 403)

    def test_commit_after_expiry_without_takeover_and_exact_replay(self):
        claim = self.claim().json()
        self.expire(claim)
        data = self.commit_data(claim)
        committed = self.commit(data)
        self.assertEqual(committed.status_code, 200, committed.data)
        self.assertFalse(committed.json()["replayed"])
        self.advance()
        replay = self.commit(data)
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertTrue(replay.json()["replayed"])
        self.assertEqual(replay.json()["manifest_id"], committed.json()["manifest_id"])
        self.assertEqual(PublicationManifest.objects.count(), 1)
        conflict = self.commit({**data, "payload_digest": "e" * 64})
        self.assertEqual(conflict.json()["code"], "commit_conflict")

    def test_takeover_fences_old_generation(self):
        first = self.claim().json()
        busy = self.claim("second")
        self.assertEqual(busy.json()["code"], "claim_busy")
        self.expire(first)
        second = self.claim("second").json()
        self.assertEqual(second["claim_generation"], 2)
        replay = self.claim().json()
        self.assertEqual(replay["claim_id"], first["claim_id"])
        self.assertEqual(self.commit(self.commit_data(first)).json()["code"], "stale_claim_generation")
        self.assertEqual(self.commit(self.commit_data(second)).status_code, 200)
        self.assertEqual(self.claim("third").json()["code"], "invalid_transition")

    def test_stale_sequence_prevents_publication_and_notification(self):
        first = self.claim().json()
        self.advance()
        data = self.commit_data(first, outcome={"kind": "terminal", "status": "completed"},
                                notification_intent={"kind": "terminal", "summary_ref": "summary"})
        response = self.commit(data)
        self.assertEqual(response.json()["code"], "stale_branch_sequence")
        self.assertFalse(PublicationManifest.objects.exists())
        self.assertFalse(ControlIntent.objects.filter(kind="notification").exists())

    def test_staging_tombstone_protects_retained_and_active_payloads(self):
        claim = self.claim().json()
        data = self.commit_data(claim)
        request = {key: data[key] for key in (
            "project_id", "run_id", "attempt_number", "branch_sequence", "payload_ref", "payload_digest"
        )}
        response = self.client.post(reverse("f4-tombstones"), request, format="json")
        self.assertEqual(response.json()["reason"], "active_attempt")
        self.assertEqual(self.commit(data).status_code, 200)
        self.advance()
        response = self.client.post(reverse("f4-tombstones"), request, format="json")
        self.assertEqual(response.json()["reason"], "retained_manifest")
        orphan = {**request, "payload_ref": "orphaned-payload"}
        self.assertTrue(self.client.post(reverse("f4-tombstones"), orphan, format="json").json()["tombstoned"])

    def test_committed_terminal_intent_survives_advance_and_manifest_is_visible(self):
        ScmVersionBinding.objects.create(project=self.project, commit_sha=self.head, version_number=2,
                                         source_ready=True, analysis_ready=True)
        self.run.attempts.update(head_version=2)
        claim = self.claim().json()
        data = self.commit_data(claim, outcome={"kind": "terminal", "status": "completed"},
                                snapshot_intent={"snapshot_id": "fixture-snapshot", "version_number": 2,
                                                 "commit": self.head, "source": "affected", "baseline_eligible": True},
                                notification_intent={"kind": "terminal", "summary_ref": "summary"})
        committed = self.commit(data)
        self.assertEqual(committed.status_code, 200, committed.data)
        self.advance()
        self.assertEqual(self.commit(data).status_code, 200)
        self.assertEqual(ControlIntent.objects.filter(kind="notification").count(), 1)
        response = self.client.get(reverse("f4-manifests"), {"project_id": str(self.project.pk), "include": "coverage"})
        self.assertEqual(response.status_code, 200, response.data)
        items = response.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["run_status"], "completed")
        self.assertEqual(items[0]["manifests"][0]["snapshot_id"], "fixture-snapshot")
        self.assertEqual(AffectedRun.objects.get(pk=self.run.pk).status, "completed")
@override_settings(INTERNAL_SERVICE_KEY="f4-fixture-service-key")
class PublicationRaceTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != "mysql":
            self.skipTest("Requires real MySQL row locks")
        owner = get_user_model().objects.create_user(username="f4-race-owner")
        project = Project.objects.create(project_name="Race", user=owner)
        repo = Repository.objects.create(project=project, repo_name="fixture")
        self.binding = ScmBinding.objects.create(
            project=project, repository=repo, tracked_ref="refs/heads/main",
            billing_user=owner, signed_only=True, signed_verified_at=timezone.now(), f4_enabled=True,
        )
        self.run, _ = admit_verified_head(self.binding.pk, "a" * 40, 0, origin="webhook")
        self.scope = {
            "project_id": str(project.pk), "binding_id": str(self.binding.pk),
            "run_id": str(self.run.pk), "branch_sequence": 1, "attempt_number": 1,
            "stage": "sandbox", "batch_id": "0",
            "operation_key": operation_key(self.run.pk, 1, "sandbox", "0"),
        }

    def request(self, name, data):
        client = APIClient()
        client.credentials(HTTP_X_INTERNAL_KEY="f4-fixture-service-key")
        response = client.post(reverse(name), data, format="json")
        return response.status_code, response.json()

    def race(self, first, second):
        barrier = Barrier(2)

        def execute(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(execute, first)
            b = pool.submit(execute, second)
            return a.result(timeout=20), b.result(timeout=20)

    def test_two_claimants_cannot_hold_same_generation(self):
        first, second = self.race(
            lambda: self.request("f4-claims", {**self.scope, "claim_request_id": "first"}),
            lambda: self.request("f4-claims", {**self.scope, "claim_request_id": "second"}),
        )
        self.assertEqual(sorted([first[0], second[0]]), [200, 409])
        self.assertEqual(StageClaim.objects.count(), 1)

    def test_terminal_commit_and_advance_are_serialized(self):
        _, claim = self.request("f4-claims", {**self.scope, "claim_request_id": "first"})
        data = {
            **self.scope, "claim_id": claim["claim_id"], "claim_generation": 1,
            "payload_ref": "race-payload", "payload_digest": "c" * 64,
            "outcome": {"kind": "terminal", "status": "completed"},
            "notification_intent": {"kind": "terminal", "summary_ref": "race-summary"},
        }
        result, _ = self.race(
            lambda: self.request("f4-commits", data),
            lambda: admit_verified_head(self.binding.pk, "b" * 40, 1, origin="webhook"),
        )
        self.run.refresh_from_db()
        if result[0] == 200:
            self.assertEqual(self.run.status, "completed")
            self.assertEqual(ControlIntent.objects.filter(kind="notification").count(), 1)
        else:
            self.assertEqual(result[1]["code"], "stale_branch_sequence")
            self.assertEqual(self.run.status, "cancelled")
            self.assertFalse(ControlIntent.objects.filter(kind="notification").exists())
