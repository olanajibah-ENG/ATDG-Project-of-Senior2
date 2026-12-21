from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import timedelta
import json
import os
import subprocess
import sys
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.conf import settings
from django.test import TestCase, TransactionTestCase, override_settings
from django.db import close_old_connections, connection
from django.utils import timezone

from core_upm.models import AffectedRun, ControlIntent, Project, Repository, ScmBinding, StageClaim
from core_upm.services.affected_control import (
    ControlConflict, admit_verified_head, claim_stage, expire_recovery, fail_attempt, operation_key, sweep_stalled_attempt,
)
from core_upm.celery_tasks.affected_tasks import reconcile_binding, sweep_recovery, _queue_source
from core_upm.services.github_service import GitHubAuthenticationFailed, GitHubRateLimited


@override_settings(F4_ROLLOUT_ENABLED=True, F4_STALL_SECONDS=30, F4_MAX_REDISPATCHES=2)
class RecoveryTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="recovery-owner")
        project = Project.objects.create(project_name="Recovery", user=owner)
        repo = Repository.objects.create(project=project, repo_name="fixture", repo_url="https://github.com/example/recovery")
        self.binding = ScmBinding.objects.create(project=project, repository=repo, tracked_ref="refs/heads/main",
                                                billing_user=owner, signed_only=True, signed_verified_at=timezone.now(),
                                                f4_enabled=True)
        self.run, _ = admit_verified_head(self.binding.pk, "a" * 40, 0, origin="webhook")
        self.attempt = self.run.attempts.get()

    def stall(self, now):
        return sweep_stalled_attempt(self.binding.pk, self.run.pk, 1, now)

    def test_lost_message_and_worker_loss_redispatch_same_attempt(self):
        now = self.attempt.started_at + timedelta(seconds=31)
        first = self.stall(now)
        self.assertEqual(first.payload["attempt_number"], 1)
        self.assertIsNone(self.stall(now))
        second = self.stall(now + timedelta(seconds=31))
        self.assertNotEqual(first.delivery_key, second.delivery_key)
        self.assertIsNone(self.stall(now + timedelta(seconds=62)))
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, "recovery_pending")
        self.assertEqual(self.run.current_attempt, 1)
        self.assertEqual(self.run.attempts.get().reason, "worker_lost")

    def test_live_claim_prevents_stall_and_expiry_allows_redispatch(self):
        scope = {"project_id": str(self.run.project_id), "binding_id": str(self.binding.pk),
                 "run_id": str(self.run.pk), "branch_sequence": 1, "attempt_number": 1,
                 "stage": "sandbox", "batch_id": "0",
                 "operation_key": operation_key(self.run.pk, 1, "sandbox", "0"),
                 "claim_request_id": "fixture"}
        claim = claim_stage(scope)
        now = self.attempt.started_at + timedelta(seconds=31)
        self.assertIsNone(self.stall(now))
        StageClaim.objects.filter(pk=claim["claim_id"]).update(lease_expires_at=now - timedelta(seconds=1))
        self.assertIsNotNone(self.stall(now))

    @override_settings(F4_MAX_ATTEMPTS=3)
    def test_transient_failures_exhaust_attempt_budget_once(self):
        for number in (1, 2, 3):
            fail_attempt(self.binding.pk, self.run.pk, number, 1, "worker_lost")
            self.run.refresh_from_db()
            if number < 3:
                self.assertEqual(self.run.status, "recovery_pending")
                AffectedRun.objects.filter(pk=self.run.pk).update(recovery_not_before=timezone.now() - timedelta(seconds=1))
                self.binding.refresh_from_db()
                recovered, created = admit_verified_head(self.binding.pk, "a" * 40,
                                                         self.binding.control_revision, origin="reconciliation")
                self.assertTrue(created)
                self.assertEqual(recovered.current_attempt, number + 1)
        self.assertEqual(self.run.status, "failed")
        self.assertEqual(self.run.reason, "attempt_limit_reached")
        self.assertEqual(self.run.attempts.count(), 3)
        self.binding.refresh_from_db()
        _, created = admit_verified_head(self.binding.pk, "a" * 40, self.binding.control_revision, origin="reconciliation")
        self.assertFalse(created)
        self.assertEqual(ControlIntent.objects.filter(run=self.run, kind="notification").count(), 1)

    @patch("core_upm.celery_tasks.affected_tasks.GitHubService")
    def test_reconciler_recovers_current_head_after_failure(self, github):
        fail_attempt(self.binding.pk, self.run.pk, 1, 1, "sandbox_unavailable")
        AffectedRun.objects.filter(pk=self.run.pk).update(recovery_not_before=timezone.now() - timedelta(seconds=1))
        github.return_value.observe_tracked_head.return_value = ("a" * 40, '"fixture-etag"')
        reconcile_binding(self.binding.pk)
        self.run.refresh_from_db()
        self.assertEqual(self.run.current_attempt, 2)
        self.assertEqual(self.run.status, "running")
        intent = ControlIntent.objects.get(delivery_key=f"handoff:{self.run.pk}:2")
        self.assertTrue(intent.payload["delivery_id"].startswith("reconcile:"))
        self.binding.refresh_from_db()
        self.assertEqual(self.binding.poll_etag, '"fixture-etag"')

    @patch("core_upm.celery_tasks.affected_tasks.GitHubService")
    def test_missing_delivery_reconciled_and_rate_limit_not_auth_failure(self, github):
        github.return_value.observe_tracked_head.side_effect = GitHubRateLimited()
        reconcile_binding(self.binding.pk)
        self.binding.refresh_from_db()
        self.assertEqual(self.binding.last_error, "scm_rate_limited")
        self.binding.next_poll_at = timezone.now() - timedelta(seconds=1)
        self.binding.save(update_fields=["next_poll_at"])
        github.return_value.observe_tracked_head.side_effect = None
        github.return_value.observe_tracked_head.return_value = ("b" * 40, '"next"')
        reconcile_binding(self.binding.pk)
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, "cancelled")
        self.assertTrue(AffectedRun.objects.filter(head_commit="b" * 40, status="running").exists())

    @patch("core_upm.celery_tasks.affected_tasks.GitHubService")
    def test_auth_failure_settles_pending_without_consuming_attempt(self, github):
        fail_attempt(self.binding.pk, self.run.pk, 1, 1, "scm_error")
        github.return_value.observe_tracked_head.side_effect = GitHubAuthenticationFailed()
        reconcile_binding(self.binding.pk)
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, "failed")
        self.assertEqual(self.run.reason, "scm_auth_failed")
        self.assertEqual(self.run.current_attempt, 1)
        self.assertEqual(ControlIntent.objects.filter(run=self.run, kind="notification").count(), 1)

    def test_disabled_binding_expiry_and_superseded_run_no_notification(self):
        fail_attempt(self.binding.pk, self.run.pk, 1, 1, "scm_error")
        AffectedRun.objects.filter(pk=self.run.pk).update(recovery_deadline=timezone.now() - timedelta(seconds=1))
        self.binding.f4_enabled = False
        self.binding.save(update_fields=["f4_enabled"])
        self.assertTrue(expire_recovery(self.binding.pk, self.run.pk, 1))
        self.assertEqual(ControlIntent.objects.filter(run=self.run, kind="notification").count(), 1)

    @patch("core_upm.celery_tasks.affected_tasks.GitHubService")
    def test_poll_etag_reuses_verified_head(self, github):
        self.binding.poll_etag = '"old"'
        self.binding.last_polled_head = "a" * 40
        self.binding.save(update_fields=["poll_etag", "last_polled_head"])
        github.return_value.observe_tracked_head.return_value = ("a" * 40, '"old"')
        reconcile_binding(self.binding.pk)
        github.return_value.observe_tracked_head.assert_called_once_with(
            self.binding.repository.repo_url, "main", etag='"old"', cached_head="a" * 40
        )
        self.assertEqual(AffectedRun.objects.count(), 1)



@override_settings(F4_ROLLOUT_ENABLED=True, F4_STALL_SECONDS=30, F4_MAX_REDISPATCHES=3)
class BrokerRecoveryTests(TransactionTestCase):
    def test_dropped_message_and_terminated_claimant_on_disposable_services(self):
        broker_url = os.environ.get("F4_RECOVERY_BROKER_TEST_URL")
        if not broker_url or connection.vendor != "mysql":
            self.skipTest("Requires a dedicated empty Redis broker and real MySQL")
        from redis import Redis
        self.assertEqual(settings.CELERY_BROKER_URL, broker_url)
        broker = Redis.from_url(broker_url)
        self.assertEqual(broker.llen("uploads"), 0)
        self.addCleanup(broker.close)
        owner = get_user_model().objects.create_user(username="broker-recovery")
        project = Project.objects.create(project_name="Broker recovery", user=owner)
        repository = Repository.objects.create(project=project, repo_name="fixture")
        binding = ScmBinding.objects.create(project=project, repository=repository, tracked_ref="refs/heads/main",
                                            billing_user=owner, signed_only=True, signed_verified_at=timezone.now(),
                                            f4_enabled=True)
        run, _ = admit_verified_head(binding.pk, "a" * 40, 0, origin="fixture")
        attempt = run.attempts.get()
        original = ControlIntent.objects.get(run=run, kind="handoff")
        self.assertTrue(_queue_source(original.pk))
        self.assertIsNotNone(broker.lpop("uploads"))  # Simulate loss after broker acceptance.

        def age_attempt():
            run.attempts.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(seconds=31),
                                                      last_redispatch_at=timezone.now() - timedelta(seconds=31))

        age_attempt()
        sweep_recovery()
        first = ControlIntent.objects.get(run=run, kind="redispatch")
        self.assertEqual(first.payload["attempt_number"], 1)
        self.assertIsNotNone(broker.lpop("uploads"))

        scope = {"project_id": str(project.pk), "binding_id": str(binding.pk), "run_id": str(run.pk),
                 "branch_sequence": 1, "attempt_number": 1, "stage": "sandbox", "batch_id": "0",
                 "operation_key": operation_key(run.pk, 1, "sandbox", "0"), "claim_request_id": "crashed-worker"}
        env = {**os.environ, "MYSQL_DATABASE": connection.settings_dict["NAME"]}
        code = ("import os, json; from core_upm.services.affected_control import claim_stage; "
                "claim_stage(json.loads(os.environ['F4_CRASH_SCOPE'])); os._exit(17)")
        process = subprocess.run([sys.executable, "manage.py", "shell", "-c", code],
                                 env={**env, "F4_CRASH_SCOPE": json.dumps(scope)}, timeout=30)
        self.assertEqual(process.returncode, 17)
        claim = StageClaim.objects.get(attempt__run=run)
        age_attempt()
        sweep_recovery()
        self.assertEqual(broker.llen("uploads"), 0)
        StageClaim.objects.filter(pk=claim.pk).update(lease_expires_at=timezone.now() - timedelta(seconds=1))
        sweep_recovery()
        self.assertIsNotNone(broker.lpop("uploads"))
        self.assertEqual(ControlIntent.objects.filter(run=run, kind="redispatch").count(), 2)
        replacement = claim_stage({**scope, "claim_request_id": "replacement-worker"})
        self.assertEqual(replacement["claim_generation"], 2)
        run.refresh_from_db()
        self.assertEqual(run.current_attempt, 1)
        self.assertEqual(run.status, "running")


class RecoveryRaceTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != "mysql":
            self.skipTest("Requires real MySQL transaction locks")
        owner = get_user_model().objects.create_user(username="recovery-race", email="fixture@example.invalid")
        project = Project.objects.create(project_name="Recovery race", user=owner)
        repo = Repository.objects.create(project=project, repo_name="fixture")
        self.binding = ScmBinding.objects.create(project=project, repository=repo, tracked_ref="refs/heads/main",
                                                billing_user=owner, signed_only=True, signed_verified_at=timezone.now(),
                                                f4_enabled=True)
        self.run, _ = admit_verified_head(self.binding.pk, "a"*40, 0, origin="fixture")
        fail_attempt(self.binding.pk, self.run.pk, 1, 1, "worker_lost")
        AffectedRun.objects.filter(pk=self.run.pk).update(
            recovery_deadline=timezone.now() - timedelta(seconds=1),
            recovery_not_before=timezone.now() - timedelta(seconds=30),
        )

    def race(self, first, second):
        barrier = Barrier(2)

        def invoke(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action()
            except ControlConflict as exc:
                return exc.code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(invoke, first)
            b = pool.submit(invoke, second)
            return a.result(timeout=20), b.result(timeout=20)

    def test_expired_recovery_cannot_claim_new_attempt(self):
        self.race(lambda: expire_recovery(self.binding.pk, self.run.pk, 1),
                  lambda: admit_verified_head(self.binding.pk, "a"*40, 1, origin="reconciliation"))
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, "failed")
        self.assertEqual(self.run.reason, "recovery_window_expired")
        self.assertEqual(self.run.current_attempt, 1)
        self.assertEqual(ControlIntent.objects.filter(run=self.run, kind="notification").count(), 1)

    def test_new_head_or_expiry_wins_atomically(self):
        expired, _ = self.race(lambda: expire_recovery(self.binding.pk, self.run.pk, 1),
                              lambda: admit_verified_head(self.binding.pk, "b"*40, 1, origin="reconciliation"))
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, "failed" if expired else "cancelled")
        self.assertEqual(ControlIntent.objects.filter(run=self.run, kind="notification").count(), int(expired))
