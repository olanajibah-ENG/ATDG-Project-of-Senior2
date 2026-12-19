from unittest.mock import Mock
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core_upm.models import Project, Repository, ScmBinding, ScmVersionBinding
from core_upm.models.affected import StageOperation, PublicationManifest
from core_upm.services.affected_baseline import resolve_baseline
from core_upm.services.affected_control import admit_verified_head


class BaselineTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="baseline-owner")
        self.project = Project.objects.create(project_name="Baseline", user=owner)
        repo = Repository.objects.create(project=self.project, repo_name="fixture")
        self.binding = ScmBinding.objects.create(project=self.project, repository=repo, tracked_ref="refs/heads/main",
                                                 billing_user=owner, signed_only=True, signed_verified_at=timezone.now(),
                                                 f4_enabled=True)

    def publish(self, sha, number):
        self.binding.refresh_from_db()
        run, _ = admit_verified_head(self.binding.pk, sha, self.binding.control_revision, origin="fixture")
        attempt = run.attempts.get()
        operation = StageOperation.objects.create(attempt=attempt, stage="test", batch_id="0", operation_key=f"key-{number}")
        PublicationManifest.objects.create(operation=operation, project=self.project,
            payload_ref=f"payload-{number}", payload_digest="a"*64, request_fingerprint="b"*64,
            outcome={"status": "completed"}, snapshot_id=f"snapshot-{number}", version_number=number,
            commit_sha=sha, baseline_eligible=True)
        ScmVersionBinding.objects.create(project=self.project, commit_sha=sha, version_number=number,
                                         source_ready=True, analysis_ready=True)

    def test_nearest_first_parent_not_latest_publication_time(self):
        self.publish("b"*40, 1)
        self.publish("c"*40, 2)
        github = Mock()
        github.get_first_parent.side_effect = ["b"*40, "c"*40]
        github.get_affected_compare.return_value = {"files": [], "complete": True, "merge_base_commit": "b"*40}
        result = resolve_baseline(github, self.binding, "d"*40)
        self.assertEqual(result["base_commit"], "b"*40)
        self.assertEqual(result["base_version"], 1)
        self.assertTrue(result["compare_complete"])
        self.assertEqual(result["ancestry_versions"], [1, 2])
        self.assertEqual(github.get_first_parent.call_count, 2)

    def test_non_ancestor_previous_head_forces_full(self):
        self.publish("b"*40, 1)
        github = Mock()
        github.get_first_parent.side_effect = ["b"*40, None]
        github.get_affected_compare.return_value = {"files": [], "complete": True, "merge_base_commit": "b"*40}
        result = resolve_baseline(github, self.binding, "d"*40, previous_head="c"*40)
        self.assertTrue(result["force_push"])
        self.assertEqual(result["base_commit"], "b"*40)
