"""
github_views.py  ← معدّل لـ Message Broker
===============
الفرق عن النسخة القديمة:
    قبل: _sync_files_to_ai() كانت تبعث HTTP لـ AI وتنتظر (timeout خطر على repos الكبيرة)
    بعد: نقرأ الملفات من GitHub → نحطها في Redis كرسالة → نرجع فوراً
         AI Celery worker يشيل الرسالة ويحفظ الملفات بالخلفية

شو اتحذف؟
    - _sync_files_to_ai() كاملة (HTTP + _save_to_mysql)
    - AI_FOLDER_UPLOAD_URL
    - BATCH_SIZE loop

شو أُضيف؟
    - _files_to_data() تحوّل tuples لـ list قابل للتخزين في Redis
    - process_github_sync_task.delay() بدل HTTP
"""

import logging
import threading
import os
from django.conf import settings
from django.shortcuts import get_object_or_404
from django.db import transaction
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated, AllowAny

from core_upm.permissions import IsDeveloperRole
from core_upm.models.project import Project
from core_upm.models.repository import Repository
from core_upm.models.affected import ScmBinding
from core_upm.services.affected_control import ControlConflict
from core_upm.services.affected_webhook import (
    authenticate_signed, binding_response, configure_binding, enqueue_signed_push, parse_tracked_push,
)
from core_upm.celery_tasks.affected_tasks import process_signed_delivery
from core_upm.services.github_service import GitHubService
from core_upm.celery_tasks.upload_tasks import process_github_sync_task

logger = logging.getLogger(__name__)

SHA_THREAD_TIMEOUT   = 60
FILES_THREAD_TIMEOUT = 600

import os
GITHUB_MAX_FILES = int(os.environ.get('GITHUB_MAX_FILES', 0)) or None


def _binding_error(exc):
    code = exc.code
    return Response({"code": code, "message": code.replace("_", " ")},
                    status={"project_access_denied": 403, "invalid_request": 400}.get(code, 409))


def _configure(project, repo, request, *, new_repository=False):
    flags = {"provision_webhook_secret": "provision", "rotate_webhook_secret": "rotate",
             "retire_previous_secret": "retire", "f4_enabled": "enabled"}
    values = {}
    for field, argument in flags.items():
        if field in request.data:
            if not isinstance(request.data[field], bool):
                raise ControlConflict("invalid_request")
            values[argument] = request.data[field]
    token = request.data.get("github_token") or None
    if token is not None and not isinstance(token, str):
        raise ControlConflict("invalid_request")
    return configure_binding(project.pk, request.user.pk, repo.pk,
                             new_repository=new_repository, token=token, **values)


def _binding_status(project, repo, binding=None, secret=None):
    status_data = binding_response(binding, secret) if binding else {
        "binding_id": None, "f4_enabled": False, "signing_mode": "legacy_migration", "signed_verified": False,
    }
    return {
        **status_data,
        "project_id": str(project.pk),
        "repository_url": repo.repo_url,
        "tracked_branch": repo.branch,
        "webhook_path": reverse("github-webhook", kwargs={"project_id": project.pk}),
        "secret_provisioned": bool(binding and binding.signing_secret),
        "current_secret_verified": bool(binding and binding.current_secret_verified_at),
        "previous_secret_expires_at": binding.previous_secret_expires_at if binding else None,
        "rollout_available": settings.F4_ROLLOUT_ENABLED,
    }


def _signed_webhook(request, binding, signature):
    body = request.body
    try:
        binding = authenticate_signed(binding.pk, signature, body)
        delivery = request.headers.get("X-GitHub-Delivery", "")
        result = parse_tracked_push(binding, request.headers.get("X-GitHub-Event", ""), delivery, body)
        if result is None:
            return Response({"message": "Event ignored."})
        ingress, queued = enqueue_signed_push(
            binding.pk, delivery, *result,
            enqueue=lambda ingress_id: process_signed_delivery.apply_async(args=[ingress_id], queue="uploads", retry=False),
        )
    except ControlConflict as exc:
        if exc.code == "invalid_signature":
            return Response({"code": "invalid_signature"}, status=401)
        return Response({"code": exc.code}, status=400 if exc.code == "invalid_request" else 409)
    except Exception:
        logger.exception("Signed GitHub delivery could not be queued")
        return Response({"code": "enqueue_unavailable"}, status=503)
    return Response({"delivery_id": ingress.delivery_id, "status": "queued" if queued else "duplicate"},
                    status=202 if queued else 200)


@method_decorator(csrf_exempt, name='dispatch')
class GitHubConnectView(APIView):
    """
    POST /projects/<project_id>/github/connect/

    يربط repo ويجيب كل الملفات → يحطها في Redis → يرجع task_id فوراً.
    قبل كان ينتظر حتى يخلص — الحين يرجع فوراً.

    Body:
        {"repo_url": "https://github.com/user/repo", "branch": "main", "github_token": "..."}

    Response (فوري):
        {
            "task_id"     : "celery-uuid",
            "status"      : "processing",
            "repo_id"     : "uuid",
            "check_status": "/api/upm/tasks/celery-uuid/"
        }
    """
    permission_classes = [IsAuthenticated, IsDeveloperRole]

    def get(self, request, project_id):
        project = get_object_or_404(Project, project_id=project_id)
        if project.user != request.user:
            return Response({"code": "project_access_denied"}, status=403)
        binding = ScmBinding.objects.filter(project=project).select_related("repository").first()
        repo = binding.repository if binding else Repository.objects.filter(project=project, source_type="github").first()
        if not repo:
            return Response({"code": "binding_not_found"}, status=404)
        return Response(_binding_status(project, repo, binding))

    def post(self, request, project_id):
        project = get_object_or_404(Project, project_id=project_id)
        if project.user != request.user:
            return Response({"error": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)

        repo_url = request.data.get("repo_url", "")
        branch = request.data.get("branch", "main")
        github_token = request.data.get("github_token") or ""
        if not all(isinstance(value, str) for value in (repo_url, branch, github_token)):
            return Response({"code": "invalid_request"}, status=400)
        repo_url, branch = repo_url.strip(), branch.strip()
        github_token = github_token.strip() or None

        if not repo_url:
            if any(field in request.data for field in ("provision_webhook_secret", "rotate_webhook_secret",
                                                       "retire_previous_secret", "f4_enabled")):
                existing = ScmBinding.objects.filter(project=project).select_related("repository").first()
                repo = existing.repository if existing else Repository.objects.filter(project=project, source_type="github").first()
                if not repo:
                    return Response({"code": "binding_not_found"}, status=404)
                try:
                    binding, secret = _configure(project, repo, request)
                except ControlConflict as exc:
                    return _binding_error(exc)
                return Response(_binding_status(project, repo, binding, secret))
            return Response({"error": "repo_url is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not repo_url.startswith('https://github.com/'):
            return Response({"error": "Only GitHub repos are supported."}, status=status.HTTP_400_BAD_REQUEST)

        existing_binding = ScmBinding.objects.filter(project=project).select_related("repository").first()
        if existing_binding and (existing_binding.repository.repo_url != repo_url or
                                 existing_binding.tracked_ref != f"refs/heads/{branch}"):
            return Response({"code": "binding_mismatch"}, status=409)

        github = GitHubService(token=github_token)

        # جلب آخر SHA
        sha_result = {'sha': None, 'error': None}
        def fetch_sha():
            try:
                sha_result['sha'] = github.get_latest_commit_sha(repo_url, branch)
            except Exception as e:
                sha_result['error'] = str(e)

        t = threading.Thread(target=fetch_sha)
        t.start()
        t.join(timeout=SHA_THREAD_TIMEOUT)

        if sha_result['error']:
            return Response({"error": sha_result['error']}, status=status.HTTP_400_BAD_REQUEST)
        if not sha_result['sha']:
            return Response({"error": "Timeout connecting to GitHub."}, status=status.HTTP_504_GATEWAY_TIMEOUT)

        latest_sha = sha_result['sha']

        # حفظ Repository في MySQL
        repo_name = repo_url.rstrip('/').split('/')[-1]
        repo, repo_created = Repository.objects.update_or_create(
            project=project,
            repo_url=repo_url,
            defaults={
                'repo_name':       repo_name,
                'branch':          branch,
                'last_commit_sha': latest_sha,
                'source_type':     'github',
            },
        )

        # جلب الملفات من GitHub
        files_result = {'files': None, 'error': None}
        def fetch_files():
            try:
                files_result['files'] = github.get_all_files(repo_url, latest_sha)
            except Exception as e:
                files_result['error'] = str(e)

        t2 = threading.Thread(target=fetch_files)
        t2.start()
        t2.join(timeout=FILES_THREAD_TIMEOUT)

        if files_result['error']:
            return Response({"error": files_result['error']}, status=status.HTTP_400_BAD_REQUEST)
        if files_result['files'] is None:
            return Response({"error": "Timeout fetching files from GitHub."}, status=status.HTTP_504_GATEWAY_TIMEOUT)

        files = files_result['files']
        if not files:
            return Response({"error": "No supported files found."}, status=status.HTTP_400_BAD_REQUEST)

        if GITHUB_MAX_FILES and len(files) > GITHUB_MAX_FILES:
            files = files[:GITHUB_MAX_FILES]

        try:
            binding, secret = _configure(project, repo, request, new_repository=repo_created)
        except ControlConflict as exc:
            return _binding_error(exc)

        # تحويل الملفات لـ format قابل لـ Redis
        files_data = self._files_to_data(files)

        # بعث الرسالة لـ Redis — يرجع فوراً
        task = process_github_sync_task.delay(
            project_id   = str(project_id),
            project_name = project.project_name,
            user_email   = request.user.email,
            files_data   = files_data,
            repo_id      = str(repo.repo_id),
            new_sha      = latest_sha,
        )

        logger.info(f"[GITHUB-CONNECT] Queued — task:{task.id}, files:{len(files_data)}")

        return Response({
            "task_id":      task.id,
            "status":       "processing",
            "repo_id":      str(repo.repo_id),
            "files_queued": len(files_data),
            "check_status": f"/api/upm/tasks/{task.id}/",
            **_binding_status(project, repo, binding, secret),
        }, status=status.HTTP_202_ACCEPTED)

    def _files_to_data(self, files):
        """
        يحوّل List of (filepath, content, file_type) لـ List of dicts.
        ليش؟ لأن Celery يخزن الرسائل كـ JSON — tuples ما تنمشي.
        """
        result = []
        for filepath, content, file_type in files:
            result.append({
                'filename':     filepath,
                'content':      content,
                'content_type': 'text/plain',
            })
        return result


@method_decorator(csrf_exempt, name='dispatch')
class GitHubSyncView(APIView):
    """
    POST /projects/<project_id>/github/sync/

    مزامنة يدوية — يجيب الملفات المتغيرة فقط → Redis → task_id فوراً.
    """
    permission_classes = [IsAuthenticated, IsDeveloperRole]

    def post(self, request, project_id):
        project = get_object_or_404(Project, project_id=project_id)
        if project.user != request.user:
            return Response({"error": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)

        repo = Repository.objects.filter(project=project, source_type='github').first()
        if not repo:
            return Response(
                {"error": "No GitHub repo connected. Use /github/connect/ first."},
                status=status.HTTP_404_NOT_FOUND
            )

        github = GitHubService()

        try:
            new_sha = github.get_latest_commit_sha(repo.repo_url, repo.branch)
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if new_sha == repo.last_commit_sha:
            return Response({"message": "Already up to date.", "commit_sha": new_sha})

        try:
            removed_paths = []
            changed_files = github.get_changed_files(
                repo.repo_url, repo.branch,
                repo.last_commit_sha, new_sha,
                removed_out=removed_paths,
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if not changed_files and not removed_paths:
            repo.last_commit_sha = new_sha
            repo.save()
            return Response({"message": "No supported files changed.", "commit_sha": new_sha})

        files_data = self._files_to_data(changed_files)

        task = process_github_sync_task.delay(
            project_id   = str(project_id),
            project_name = project.project_name,
            user_email   = request.user.email,
            files_data   = files_data,
            repo_id      = str(repo.repo_id),
            new_sha      = new_sha,
            deleted_paths = removed_paths,
        )

        logger.info(f"[GITHUB-SYNC] Queued — task:{task.id}, files:{len(files_data)}")

        return Response({
            "task_id":        task.id,
            "status":         "processing",
            "new_sha":        new_sha,
            "files_queued":   len(files_data),
            "check_status":   f"/api/upm/tasks/{task.id}/",
        }, status=status.HTTP_202_ACCEPTED)

    def _files_to_data(self, files):
        return [
            {'filename': fp, 'content': content, 'content_type': 'text/plain'}
            for fp, content, ft in files
        ]


@method_decorator(csrf_exempt, name='dispatch')
class GitHubWebhookView(APIView):
    """
    POST /projects/<project_id>/github/webhook/

    يستقبل push event من GitHub تلقائياً.
    لا يحتاج auth — GitHub هو اللي بيبعت.
    الحين بدل ما ينتظر AI يخلص → يحط رسالة في Redis ويرد لـ GitHub فوراً.
    """
    permission_classes = [AllowAny]

    def post(self, request, project_id):
        signature = request.headers.get("X-Hub-Signature-256", "")
        binding = ScmBinding.objects.filter(project_id=project_id).select_related("repository", "project").first()
        if signature or (binding and binding.signed_only):
            if not binding or not signature:
                return Response({"code": "invalid_signature"}, status=401)
            return _signed_webhook(request, binding, signature)

        project = Project.objects.filter(project_id=project_id).first()
        if not project:
            return Response({"code": "invalid_signature"}, status=401)
        repo = binding.repository if binding else Repository.objects.filter(project=project, source_type='github').first()
        if not repo:
            return Response({"code": "invalid_signature"}, status=401)

        event = request.headers.get('X-GitHub-Event', '')
        if event != 'push':
            return Response({"message": f"Event '{event}' ignored."})

        payload       = request.data
        new_sha       = payload.get('after', '')
        pushed_branch = payload.get('ref', '').replace('refs/heads/', '')

        if pushed_branch != repo.branch:
            return Response({"message": f"Push on '{pushed_branch}' ignored."})

        if not new_sha or new_sha == repo.last_commit_sha:
            return Response({"message": "No new changes."})

        logger.info(f"[WEBHOOK] New push — SHA:{new_sha[:7]}, repo:{repo.repo_url}")

        github = GitHubService()
        try:
            removed_paths = []
            changed_files = github.get_changed_files(
                repo.repo_url, repo.branch,
                repo.last_commit_sha, new_sha,
                removed_out=removed_paths,
            )
        except Exception as e:
            logger.error(f"[WEBHOOK] get_changed_files error: {e}")
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        with transaction.atomic():
            Project.objects.select_for_update().get(pk=project.pk)
            current_binding = ScmBinding.objects.select_for_update().filter(project=project).first()
            if current_binding and current_binding.signed_only:
                return Response({"code": "invalid_signature"}, status=401)
            if not changed_files and not removed_paths:
                repo.last_commit_sha = new_sha
                repo.save(update_fields=["last_commit_sha"])
                return Response({"message": "No supported files changed."})

            files_data = [
                {'filename': fp, 'content': content, 'content_type': 'text/plain'}
                for fp, content, ft in changed_files
            ]
            task = process_github_sync_task.delay(
                project_id=str(project_id), project_name=project.project_name,
                user_email=project.user.email if project.user else '',
                files_data=files_data, repo_id=str(repo.repo_id),
                new_sha=new_sha, deleted_paths=removed_paths,
            )

        logger.info(f"[WEBHOOK] Queued — task:{task.id}, files:{len(files_data)}")

        return Response({
            "message":      "Webhook received. Processing in background.",
            "task_id":      task.id,
            "files_queued": len(files_data),
        })