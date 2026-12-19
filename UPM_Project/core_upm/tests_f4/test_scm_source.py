from unittest.mock import Mock, patch
from django.test import SimpleTestCase, TestCase, override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from core_upm.models import ControlIntent, Project, Repository, ScmBinding, ScmVersionBinding
from core_upm.services.affected_control import ControlConflict, admit_verified_head, record_scm_source
from core_upm.celery_tasks.affected_tasks import prepare_source, dispatch_ready_handoff

from core_upm.services.github_service import GitHubService


class PinnedSourceTests(SimpleTestCase):
    def test_source_uses_commit_tree_and_blob_and_preserves_empty_file(self):
        head, tree, blob = "a" * 40, "b" * 40, "c" * 40
        service = GitHubService()
        service.session = Mock()
        service.session.get.side_effect = [
            Mock(json=Mock(return_value={"sha": head, "tree": {"sha": tree}})),
            Mock(json=Mock(return_value={"tree": [{"type": "blob", "path": "empty.py", "sha": blob, "size": 0}]})),
            Mock(json=Mock(return_value={"sha": blob, "encoding": "base64", "content": ""})),
        ]
        self.assertEqual(service.get_pinned_source("https://github.com/example/fixture", head), [("empty.py", "", "python")])
        calls = service.session.get.call_args_list
        self.assertTrue(calls[0].args[0].endswith("/git/commits/" + head))
        self.assertTrue(calls[1].args[0].endswith("/git/trees/" + tree))
        self.assertTrue(calls[2].args[0].endswith("/git/blobs/" + blob))

    def test_truncated_tree_and_compare_are_explicit(self):
        head, base = "a" * 40, "b" * 40
        service = GitHubService()
        service.session = Mock()
        service.session.get.side_effect = [
            Mock(json=Mock(return_value={"sha": head, "tree": {"sha": base}})),
            Mock(json=Mock(return_value={"truncated": True})),
            Mock(json=Mock(return_value={"status": "ahead", "files": [
                {"filename": f"file{i}.py", "status": "renamed", "previous_filename": f"old{i}.py"}
                for i in range(300)
            ]})),
        ]
        with self.assertRaisesMessage(ValueError, "incomplete"):
            service.get_pinned_source("https://github.com/example/fixture", head)
        comparison = service.get_affected_compare("https://github.com/example/fixture", base, head)
        self.assertFalse(comparison["complete"])
        self.assertEqual(comparison["files"][0]["previous_path"], "old0.py")

    @override_settings(F4_MAX_SOURCE_FILE_BYTES=2 * 1024 * 1024)
    def test_source_scope_keeps_code_and_support_but_ignores_unstored_artifacts(self):
        head, tree = "a" * 40, "b" * 40
        service = GitHubService()
        entries = [
            {"type": "blob", "path": "bundle.js", "sha": "c" * 40, "size": 1024 * 1024},
            {"type": "blob", "path": "requirements/dev.txt", "sha": "d" * 40, "size": 1},
            {"type": "blob", "path": "report.pdf", "sha": "e" * 40, "size": 10 * 1024 * 1024},
            {"type": "blob", "path": "evaluation/results.json", "sha": "f" * 40, "size": 10 * 1024 * 1024},
        ]
        service.session = Mock()

        def response(url, **kwargs):
            if "/git/commits/" in url:
                return Mock(json=Mock(return_value={"sha": head, "tree": {"sha": tree}}))
            if "/git/trees/" in url:
                return Mock(json=Mock(return_value={"tree": entries}))
            sha = url.rsplit("/", 1)[-1]
            return Mock(json=Mock(return_value={"sha": sha, "encoding": "base64", "content": "eA=="}))

        service.session.get.side_effect = response
        files = service.get_pinned_source("https://github.com/example/fixture", head)
        self.assertEqual([file[0] for file in files], ["bundle.js", "requirements/dev.txt"])
        self.assertEqual(service.session.get.call_count, 4)

    @override_settings(F4_MAX_SOURCE_FILE_BYTES=10)
    def test_oversized_required_source_fails_before_fetching_blobs(self):
        head, tree, blob = "a" * 40, "b" * 40, "c" * 40
        service = GitHubService()
        service.session = Mock()
        service.session.get.side_effect = [
            Mock(json=Mock(return_value={"sha": head, "tree": {"sha": tree}})),
            Mock(json=Mock(return_value={"tree": [{"type": "blob", "path": "module.py", "sha": blob, "size": 11}]})),
        ]
        with self.assertRaisesMessage(ValueError, "module.py"):
            service.get_pinned_source("https://github.com/example/fixture", head)
        self.assertEqual(service.session.get.call_count, 2)



class SourceHandoffTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="source-owner")
        self.project = Project.objects.create(project_name="Source", user=user)
        self.repository = Repository.objects.create(project=self.project, repo_name="source",
                                                   repo_url="https://github.com/example/source")
        self.binding = ScmBinding.objects.create(project=self.project, repository=self.repository,
                                               tracked_ref="refs/heads/main", signed_only=True,
                                               signed_verified_at=timezone.now(), f4_enabled=True, billing_user=user)
        self.run, _ = admit_verified_head(self.binding.pk, "a" * 40, 0, origin="fixture")
        self.intent = ControlIntent.objects.get(run=self.run, kind="handoff")
        self.source = {"project_id": str(self.project.pk), "commit_sha": "a" * 40, "version_number": 7,
                       "source_manifest_id": "source-manifest-1", "source_ready": True, "analysis_ready": False, "files": []}

    @patch("core_upm.celery_tasks.affected_tasks.requests.get")
    @patch("core_upm.celery_tasks.affected_tasks.requests.post")
    @patch("core_upm.celery_tasks.affected_tasks.GitHubService")
    def test_source_pinned_once_then_readiness_poll(self, github, post, get):
        github.return_value.get_pinned_source.return_value = [("module.py", "x=1", "python")]
        post.return_value = Mock(json=Mock(return_value=self.source))
        self.assertEqual(prepare_source(self.intent.pk), "analysis_pending")
        github.return_value.get_pinned_source.assert_called_once_with(self.repository.repo_url, "a" * 40)
        self.assertEqual(ScmVersionBinding.objects.get().version_number, 7)
        get.return_value = Mock(json=Mock(return_value={**self.source, "analysis_ready": True}))
        self.assertEqual(prepare_source(self.intent.pk), "source_ready")
        post.assert_called_once()
        self.intent.refresh_from_db()
        self.assertTrue(self.intent.payload["analysis_ready"])
        self.assertEqual(self.intent.payload["head_version"], 7)
        self.repository.refresh_from_db()
        self.assertEqual(self.repository.last_commit_sha, "a" * 40)

    def test_stale_source_callback_cannot_move_cursor(self):
        admit_verified_head(self.binding.pk, "b" * 40, 1, origin="fixture")
        with self.assertRaisesMessage(ControlConflict, "stale_branch_sequence"):
            record_scm_source(self.binding.pk, self.run.pk, 1, 1, self.source)
        self.repository.refresh_from_db()
        self.assertIsNone(self.repository.last_commit_sha)
        self.assertFalse(ScmVersionBinding.objects.exists())


    @patch("core_upm.celery_tasks.affected_tasks.requests.post")
    def test_handoff_dispatches_once_only_after_ready(self, post):
        self.intent.payload["delivery_id"] = "github:fixture"
        self.intent.save(update_fields=["payload"])
        record_scm_source(self.binding.pk, self.run.pk, 1, 1, {**self.source, "analysis_ready": True})
        post.return_value = Mock(status_code=202, json=Mock(return_value={
            "affected_run_id": str(self.run.pk), "attempt_number": 1,
        }))
        self.assertEqual(dispatch_ready_handoff(self.intent.pk), "accepted")
        self.assertEqual(dispatch_ready_handoff(self.intent.pk), "duplicate")
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["json"]["head_version"], 7)
