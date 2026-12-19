from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core_upm.models import AffectedRun, Project, Repository, ScmBinding
from core_upm.models.affected import F4AttemptStatus, F4RunStatus
from core_upm.services.affected_control import (
    ControlConflict,
    admit_verified_head,
    expire_recovery,
    fail_attempt,
)


class AffectedLifecycleTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="f4-owner")
        project = Project.objects.create(project_name="F4", user=owner)
        repo = Repository.objects.create(project=project, repo_name="fixture")
        self.binding = ScmBinding.objects.create(
            project=project,
            repository=repo,
            tracked_ref="refs/heads/main",
            billing_user=owner,
            signed_only=True,
            signed_verified_at=timezone.now(),
        )

    def admit(self, head, origin="webhook"):
        self.binding.refresh_from_db()
        return admit_verified_head(
            self.binding.pk, head, self.binding.control_revision, origin=origin
        )

    def enable(self):
        self.binding.f4_enabled = True
        self.binding.save(update_fields=["f4_enabled"])

    def test_disabled_binding_cannot_admit(self):
        with self.assertRaisesMessage(ControlConflict, "binding_disabled"):
            self.admit("a" * 40)
        self.assertFalse(AffectedRun.objects.exists())

    def test_supersession_fences_previous_attempt_and_return_reuses_run(self):
        self.enable()
        old, created = self.admit("a" * 40)
        self.assertTrue(created)
        replay, created = self.admit("a" * 40)
        self.assertEqual(replay.pk, old.pk)
        self.assertFalse(created)
        self.admit("b" * 40)
        old.refresh_from_db()
        self.assertEqual(old.status, F4RunStatus.CANCELLED)
        self.assertEqual(old.attempts.get(number=1).reason, "superseded")
        with self.assertRaisesMessage(ControlConflict, "stale_branch_sequence"):
            fail_attempt(self.binding.pk, old.pk, 1, 1, "worker_lost")
        returned, created = self.admit("a" * 40)
        self.assertTrue(created)
        self.assertEqual(returned.pk, old.pk)
        self.assertEqual(returned.current_attempt, 2)
        self.assertEqual(returned.attempts.get(number=2).branch_sequence, 3)

    def test_pending_recovery_supersession_preserves_attempt_failure(self):
        self.enable()
        old, _ = self.admit("a" * 40)
        fail_attempt(self.binding.pk, old.pk, 1, 1, "scm_error")
        self.admit("b" * 40)
        old.refresh_from_db()
        self.assertEqual(old.status, F4RunStatus.CANCELLED)
        self.assertIsNone(old.recovery_deadline)
        self.assertFalse(expire_recovery(self.binding.pk, old.pk, 1))
        attempt = old.attempts.get(number=1)
        self.assertEqual(attempt.status, F4AttemptStatus.FAILED)
        self.assertEqual(attempt.reason, "scm_error")

    def test_recovery_is_reconciler_only_and_expiry_settles(self):
        self.enable()
        run, _ = self.admit("a" * 40)
        fail_attempt(self.binding.pk, run.pk, 1, 1, "worker_lost")
        run.refresh_from_db()
        self.assertEqual(run.status, F4RunStatus.RECOVERY_PENDING)
        AffectedRun.objects.filter(pk=run.pk).update(
            recovery_not_before=timezone.now() - timedelta(seconds=1)
        )
        _, created = self.admit("a" * 40)
        self.assertFalse(created)
        retry, created = self.admit("a" * 40, "reconciliation")
        self.assertTrue(created)
        self.assertEqual(retry.current_attempt, 2)
        fail_attempt(self.binding.pk, run.pk, 2, 1, "sandbox_unavailable")
        AffectedRun.objects.filter(pk=run.pk).update(
            recovery_deadline=timezone.now() - timedelta(seconds=1)
        )
        self.assertTrue(expire_recovery(self.binding.pk, run.pk, 2))
        run.refresh_from_db()
        self.assertEqual(run.status, F4RunStatus.FAILED)
        self.assertEqual(run.reason, "recovery_window_expired")
        self.assertFalse(expire_recovery(self.binding.pk, run.pk, 2))

    def test_stale_observation_cannot_advance_branch(self):
        self.enable()
        self.admit("a" * 40)
        with self.assertRaisesMessage(ControlConflict, "stale_observation"):
            admit_verified_head(self.binding.pk, "b" * 40, 0, origin="webhook")
        self.binding.refresh_from_db()
        self.assertEqual(self.binding.tracked_head, "a" * 40)
