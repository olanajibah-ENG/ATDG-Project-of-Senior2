"""Signed delivery intake worker. GitHub calls stay outside database locks."""
import logging
import hashlib
from datetime import timedelta

import requests
from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core_upm.celery_tasks.upload_tasks import process_github_sync_task
from core_upm.models import Repository, ScmBinding, ScmIngress, ControlIntent, ScmVersionBinding, AffectedRun
from core_upm.services.affected_control import (
    ControlConflict, admit_verified_head, record_scm_source, expire_recovery, fail_attempt,
    sweep_stalled_attempt, settle_scm_auth_failure, record_baseline_observation,
)
from core_upm.services.affected_webhook import github_token
from core_upm.services.affected_baseline import resolve_baseline
from core_upm.services.github_service import GitHubService, GitHubRateLimited, GitHubAuthenticationFailed


@shared_task(bind=True, name="affected_tasks.process_signed_delivery", max_retries=3, default_retry_delay=60)
def process_signed_delivery(self, ingress_id):
    try:
        return handle_signed_delivery(ingress_id)
    except Exception as exc:
        raise self.retry(exc=exc)


def handle_signed_delivery(ingress_id):
    ingress = ScmIngress.objects.select_related("binding__repository", "binding__project__user").get(pk=ingress_id)
    if ingress.processed_at:
        return "duplicate"
    binding = ingress.binding
    repo = binding.repository
    observed_revision = binding.control_revision
    github = GitHubService(token=github_token(binding))
    try:
        current, _ = github.observe_tracked_head(repo.repo_url, binding.tracked_ref.removeprefix("refs/heads/"))
    except GitHubAuthenticationFailed:
        if ingress.f4_requested:
            if settle_scm_auth_failure(binding.pk, observed_revision):
                ScmIngress.objects.filter(pk=ingress_id).update(last_error="scm_auth_failed")
                return "scm_auth_failed"
            raise ControlConflict("stale_observation")
        raise
    if current != ingress.head_commit:
        with transaction.atomic():
            locked = ScmBinding.objects.select_for_update().get(pk=binding.pk)
            if locked.control_revision != observed_revision:
                raise ControlConflict("stale_observation")
            ScmIngress.objects.filter(pk=ingress.pk, processed_at__isnull=True).update(
                processed_at=timezone.now(), last_error="stale_head"
            )
        return "stale_head"

    f4 = ingress.f4_requested and binding.f4_enabled and settings.F4_ROLLOUT_ENABLED
    if f4:
        with transaction.atomic():
            locked = ScmBinding.objects.select_for_update().get(pk=binding.pk)
            pending = ScmIngress.objects.select_for_update().get(pk=ingress.pk)
            if pending.processed_at:
                return "duplicate"
            if locked.control_revision != observed_revision:
                raise ControlConflict("stale_observation")
            run, created = admit_verified_head(locked.pk, current, observed_revision, origin="webhook")
            pending.processed_at = timezone.now()
            pending.save(update_fields=["processed_at"])
            if created:
                intent = ControlIntent.objects.get(delivery_key=f"handoff:{run.pk}:{run.current_attempt}")
                intent.payload = {**intent.payload, "delivery_id": pending.delivery_id,
                                  "previous_head": binding.tracked_head, "force_push": pending.force_push}
                intent.save(update_fields=["payload"])
                transaction.on_commit(lambda: _queue_source(intent.pk))
        return str(run.pk)

    removed = []
    changed = []
    if current != repo.last_commit_sha:
        changed = github.get_changed_files(repo.repo_url, repo.branch, repo.last_commit_sha, current, removed_out=removed)
    with transaction.atomic():
        locked = ScmBinding.objects.select_for_update().get(pk=binding.pk)
        pending = ScmIngress.objects.select_for_update().get(pk=ingress.pk)
        locked_repo = Repository.objects.select_for_update().get(pk=repo.pk)
        if pending.processed_at:
            return "duplicate"
        if locked.control_revision != observed_revision or locked_repo.last_commit_sha != repo.last_commit_sha:
            raise ControlConflict("stale_observation")
        if changed or removed:
            process_github_sync_task.apply_async(kwargs={
                "project_id": str(binding.project_id),
                "project_name": binding.project.project_name,
                "user_email": binding.project.user.email if binding.project.user else "",
                "files_data": [{"filename": fp, "content": content, "content_type": "text/plain"}
                               for fp, content, _ in changed],
                "repo_id": str(repo.pk), "new_sha": current, "deleted_paths": removed,
            }, queue="uploads")
        elif current != locked_repo.last_commit_sha:
            locked_repo.last_commit_sha = current
            locked_repo.save(update_fields=["last_commit_sha"])
        pending.processed_at = timezone.now()
        pending.save(update_fields=["processed_at"])
    return "legacy_sync"


logger = logging.getLogger(__name__)


def _queue_source(intent_id):
    with transaction.atomic():
        intent = ControlIntent.objects.select_for_update().get(pk=intent_id)
        if intent.queued_at or intent.dispatched_at:
            return False
        now = timezone.now()
        if intent.next_dispatch_at and intent.next_dispatch_at > now:
            return False
        try:
            prepare_pinned_source.apply_async(args=[str(intent_id)], queue="uploads", retry=False)
        except Exception:
            intent.next_dispatch_at = now + timedelta(seconds=settings.F4_BACKOFF_INITIAL_SECONDS)
            intent.save(update_fields=["next_dispatch_at"])
            logger.exception("F4 source dispatch failed for intent %s", intent_id)
            return False
        intent.queued_at = now
        intent.save(update_fields=["queued_at"])
        return True


def _settle_source_failure(intent_id, reason):
    intent = ControlIntent.objects.select_related("run").get(pk=intent_id)
    try:
        fail_attempt(intent.run.binding_id, intent.run_id, intent.payload["attempt_number"],
                     intent.payload["branch_sequence"], reason)
    except ControlConflict as exc:
        if exc.code not in ("stale_branch_sequence", "stale_attempt"):
            raise


@shared_task(bind=True, name="affected_tasks.prepare_pinned_source", max_retries=20, default_retry_delay=30)
def prepare_pinned_source(self, intent_id):
    try:
        intent = ControlIntent.objects.get(pk=intent_id)
        root_id = intent.payload.get("root_intent_id", intent_id)
        result = prepare_source(root_id)
        if result == "source_ready":
            prepare_baseline(root_id)
            dispatch_ready_handoff(root_id, redispatch_id=intent_id if intent.kind == "redispatch" else None)
    except ControlConflict as exc:
        if exc.code in ("stale_branch_sequence", "stale_attempt"):
            return exc.code
        if self.request.retries >= self.max_retries:
            _settle_source_failure(intent_id, "scm_error")
            return "scm_error"
        raise self.retry(exc=exc)
    except GitHubAuthenticationFailed:
        _settle_source_failure(intent_id, "scm_auth_failed")
        return "scm_auth_failed"
    except (requests.RequestException, ValueError) as exc:
        if self.request.retries >= self.max_retries:
            _settle_source_failure(intent_id, "scm_error")
            return "scm_error"
        raise self.retry(exc=exc)
    if result == "analysis_pending":
        if self.request.retries >= self.max_retries:
            _settle_source_failure(intent_id, "scm_error")
            return "scm_error"
        raise self.retry()
    return result


def prepare_source(intent_id):
    intent = ControlIntent.objects.select_related("run__binding__repository", "run__project").get(pk=intent_id, kind="handoff")
    run = intent.run
    binding = run.binding
    attempt_number = intent.payload["attempt_number"]
    sequence = intent.payload["branch_sequence"]
    if binding.branch_sequence != sequence or run.current_attempt != attempt_number or run.status != "running":
        raise ControlConflict("stale_branch_sequence")
    mapping = ScmVersionBinding.objects.filter(project=run.project, commit_sha=run.head_commit, source_ready=True).first()
    url = settings.F4_AI_INTERNAL_URL.rstrip("/") + "/f4/source/"
    headers = {"X-API-KEY": settings.AI_SERVICE_KEY}
    if mapping:
        response = requests.get(url, params={"project_id": str(run.project_id), "commit_sha": run.head_commit},
                                headers=headers, timeout=30)
    else:
        github = GitHubService(token=github_token(binding))
        try:
            files = github.get_pinned_source(binding.repository.repo_url, run.head_commit)
        except requests.HTTPError as exc:
            response = exc.response
            if response is not None and (response.status_code == 401 or (
                response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") != "0"
                and not response.headers.get("Retry-After")
            )):
                raise GitHubAuthenticationFailed() from exc
            raise
        response = requests.post(url, json={
            "project_id": str(run.project_id), "project_name": run.project.project_name,
            "commit_sha": run.head_commit, "files": [{"path": path, "content": content} for path, content, _ in files],
        }, headers=headers, timeout=600)
    response.raise_for_status()
    mapping = record_scm_source(binding.pk, run.pk, attempt_number, sequence, response.json())
    if not mapping.analysis_ready:
        return "analysis_pending"
    return "source_ready"


def dispatch_ready_handoff(intent_id, redispatch_id=None):
    intent = ControlIntent.objects.select_related("run__binding").get(pk=intent_id, kind="handoff")
    dispatch = ControlIntent.objects.get(pk=redispatch_id, run=intent.run, kind="redispatch") if redispatch_id else intent
    if dispatch.dispatched_at:
        return "duplicate"
    run, payload = intent.run, intent.payload
    if run.binding.branch_sequence != payload["branch_sequence"] or run.current_attempt != payload["attempt_number"]:
        raise ControlConflict("stale_branch_sequence")
    if not payload.get("source_ready") or not payload.get("analysis_ready") or not payload.get("delivery_id"):
        raise ControlConflict("source_conflict")
    body = {key: payload[key] for key in (
        "project_id", "binding_id", "run_id", "tracked_ref", "delivery_id",
        "branch_sequence", "attempt_number", "head_commit", "head_version",
        "billing_user_id", "source_ready", "analysis_ready",
    )}
    if "change_metadata" in payload:
        body["change_metadata"] = payload["change_metadata"]
    if redispatch_id:
        body["redispatch_id"] = dispatch.delivery_key
    url = settings.F4_AI_INTERNAL_URL.rstrip("/") + "/affected-runs/"
    response = requests.post(url, json=body, headers={"X-API-KEY": settings.AI_SERVICE_KEY}, timeout=30)
    response.raise_for_status()
    accepted = response.json()
    if response.status_code != 202 or accepted.get("affected_run_id") != str(run.pk) or accepted.get("attempt_number") != payload["attempt_number"]:
        raise ValueError("Invalid F4 handoff acknowledgement")
    ControlIntent.objects.filter(pk=dispatch.pk, dispatched_at__isnull=True).update(dispatched_at=timezone.now())
    return "accepted"


def _schedule_poll(binding_id):
    """Reserve one due observation with a stable stagger, before network I/O."""
    with transaction.atomic():
        binding = ScmBinding.objects.select_for_update().select_related("repository").get(pk=binding_id)
        now = timezone.now()
        if (not settings.F4_ROLLOUT_ENABLED or not binding.f4_enabled or not binding.signed_only
                or not binding.signed_verified_at or binding.last_error == "scm_auth_failed"):
            return None
        if binding.next_poll_at and binding.next_poll_at > now:
            return None
        jitter = int(hashlib.sha256(str(binding.pk).encode()).hexdigest()[:8], 16) % max(1, settings.F4_POLL_INTERVAL_SECONDS // 4)
        binding.next_poll_at = now + timedelta(seconds=settings.F4_POLL_INTERVAL_SECONDS + jitter)
        binding.save(update_fields=["next_poll_at"])
        return binding


def _poll_failure(binding, reason):
    with transaction.atomic():
        locked = ScmBinding.objects.select_for_update().get(pk=binding.pk)
        if locked.control_revision != binding.control_revision:
            return
        locked.poll_failure_count += 1
        delay = min(settings.F4_BACKOFF_MAX_SECONDS,
                    settings.F4_BACKOFF_INITIAL_SECONDS * 2 ** min(locked.poll_failure_count - 1, 20))
        locked.next_poll_at = timezone.now() + timedelta(seconds=delay)
        locked.last_error = reason
        locked.save(update_fields=["poll_failure_count", "next_poll_at", "last_error"])


def reconcile_binding(binding_id):
    binding = _schedule_poll(binding_id)
    if binding is None:
        return
    try:
        github = GitHubService(token=github_token(binding))
        head, etag = github.observe_tracked_head(
            binding.repository.repo_url, binding.tracked_ref.removeprefix("refs/heads/"),
            etag=binding.poll_etag, cached_head=binding.last_polled_head,
        )
    except GitHubAuthenticationFailed:
        settle_scm_auth_failure(binding.pk, binding.control_revision)
        _poll_failure(binding, "scm_auth_failed")
        return
    except GitHubRateLimited:
        _poll_failure(binding, "scm_rate_limited")
        return
    except (requests.RequestException, ValueError):
        _poll_failure(binding, "scm_error")
        return

    with transaction.atomic():
        locked = ScmBinding.objects.select_for_update().get(pk=binding.pk)
        if locked.control_revision != binding.control_revision or not locked.f4_enabled:
            return
        locked.last_polled_head = head
        locked.poll_etag = etag
        locked.poll_failure_count = 0
        locked.last_error = ""
        locked.save(update_fields=["last_polled_head", "poll_etag", "poll_failure_count", "last_error"])
        try:
            run, created = admit_verified_head(locked.pk, head, binding.control_revision, origin="reconciliation")
        except ControlConflict as exc:
            if exc.code == "recovery_window_expired":
                return
            raise
        if created:
            intent = ControlIntent.objects.get(delivery_key=f"handoff:{run.pk}:{run.current_attempt}")
            identity = hashlib.sha256(f"{locked.pk}:{locked.tracked_ref}:{head}:{run.current_attempt}".encode()).hexdigest()
            intent.payload = {**intent.payload, "delivery_id": f"reconcile:{identity}",
                              "previous_head": binding.tracked_head}
            intent.save(update_fields=["payload"])
            transaction.on_commit(lambda: _queue_source(intent.pk))


@shared_task(name="affected_tasks.reconcile_bindings")
def reconcile_bindings():
    if not settings.F4_ROLLOUT_ENABLED:
        return
    now = timezone.now()
    due = ScmBinding.objects.filter(f4_enabled=True, signed_only=True).exclude(last_error="scm_auth_failed").filter(
        Q(next_poll_at__isnull=True) | Q(next_poll_at__lte=now)
    ).order_by("next_poll_at").values_list("pk", flat=True)[:100]
    for binding_id in due:
        try:
            reconcile_binding(binding_id)
        except Exception:
            logger.exception("F4 reconciliation failed for binding %s", binding_id)


@shared_task(name="affected_tasks.sweep_recovery")
def sweep_recovery():
    now = timezone.now()
    pending = list(AffectedRun.objects.filter(status="recovery_pending", recovery_deadline__lte=now)
                   .values_list("binding_id", "pk", "current_attempt")[:100])
    for binding_id, run_id, attempt in pending:
        expire_recovery(binding_id, run_id, attempt)
    active = AffectedRun.objects.filter(status="running").order_by("created_at").values_list(
        "binding_id", "pk", "current_attempt"
    ).iterator(chunk_size=100)
    for binding_id, run_id, attempt in active:
        intent = sweep_stalled_attempt(binding_id, run_id, attempt, now)
        if intent:
            _queue_source(intent.pk)


@shared_task(name="affected_tasks.dispatch_outbox")
def dispatch_outbox():
    now = timezone.now()
    pending = ControlIntent.objects.filter(
        kind__in=("handoff", "redispatch"), queued_at__isnull=True, dispatched_at__isnull=True,
        run__status="running",
    ).filter(Q(next_dispatch_at__isnull=True) | Q(next_dispatch_at__lte=now))
    for intent_id in pending.order_by("created_at").values_list("pk", flat=True)[:100]:
        _queue_source(intent_id)


def prepare_baseline(intent_id):
    intent = ControlIntent.objects.select_related("run__binding__repository").get(pk=intent_id)
    if "change_metadata" in intent.payload:
        return intent.payload["change_metadata"]
    binding = intent.run.binding
    github = GitHubService(token=github_token(binding))
    observed = resolve_baseline(github, binding, intent.run.head_commit,
                                intent.payload.get("previous_head", ""), intent.payload.get("force_push", False))
    return record_baseline_observation(intent_id, observed)


@shared_task(bind=True, name="affected_tasks.deliver_notification", max_retries=5, default_retry_delay=60)
def deliver_notification(self, intent_id):
    try:
        return dispatch_notification(intent_id)
    except (requests.RequestException, ValueError) as exc:
        raise self.retry(exc=exc)


def dispatch_notification(intent_id):
    intent = ControlIntent.objects.select_related("binding", "run__binding").get(pk=intent_id, kind="notification")
    if intent.dispatched_at:
        return "duplicate"
    if not settings.F4_NOTIFICATION_TOKEN:
        return "notification_disabled"
    binding = intent.binding or intent.run.binding
    payload = intent.payload
    if not payload.get("recipient") or not payload.get("billing_user_id"):
        return "recipient_unavailable"
    if payload.get("summary_ref"):
        url = settings.F4_AI_INTERNAL_URL.rstrip("/") + "/f4/summary/"
        response = requests.get(url, params={"project_id": str(binding.project_id), "run_id": str(intent.run_id),
                                            "summary_ref": payload["summary_ref"]},
                                headers={"X-API-KEY": settings.AI_SERVICE_KEY}, timeout=30)
        response.raise_for_status()
        summary = response.json()
        counts = summary["counts"]
        details = ", ".join(f"{key}: {value}" for key, value in counts.items())
        message = f"Commit {summary['head_commit']} completed with status {summary['status']}. Tests: {details}."
        if summary["record_outcomes"]:
            message += "\nRecord outcomes: " + ", ".join(str(row["reason"]) for row in summary["record_outcomes"])
        if summary["generation_skips"]:
            message += f"\nGeneration skipped: {len(summary['generation_skips'])} candidates."
        if summary["snapshot_id"]:
            message += f"\nCoverage: /api/analysis/tests/projects/{binding.project_id}/coverage/{summary['snapshot_id']}/"
    elif payload.get("reason") == "scm_auth_failed":
        message = "GitHub credentials are no longer valid. Reconnect GitHub to resume affected tests."
    else:
        message = f"Affected tests could not complete: {payload.get('reason', 'failed')}."
    response = requests.post(
        settings.NOTIFICATION_SERVICE_URL.rstrip("/") + "/api/notifications/internal/f4-summaries/",
        json={"idempotency_key": intent.delivery_key, "project_id": str(binding.project_id),
              "binding_id": str(binding.pk), "affected_run_id": str(intent.run_id) if intent.run_id else None,
              "user_id": payload["billing_user_id"], "kind": payload["kind"], "recipient": payload["recipient"],
              "title": "Affected tests summary", "message": message[:12000]},
        headers={"X-F4-Notification-Token": settings.F4_NOTIFICATION_TOKEN}, timeout=30,
    )
    response.raise_for_status()
    if response.status_code not in (200, 201) or response.json().get("idempotency_key") != intent.delivery_key:
        raise ValueError("Invalid notification receipt")
    ControlIntent.objects.filter(pk=intent.pk, dispatched_at__isnull=True).update(dispatched_at=timezone.now())
    return "accepted"


@shared_task(name="affected_tasks.dispatch_notifications")
def dispatch_notifications():
    if not settings.F4_NOTIFICATION_TOKEN:
        return
    now = timezone.now()
    pending = ControlIntent.objects.filter(kind="notification", dispatched_at__isnull=True).filter(
        Q(next_dispatch_at__isnull=True) | Q(next_dispatch_at__lte=now))
    for intent_id in pending.order_by("created_at").values_list("pk", flat=True)[:100]:
        acquired = ControlIntent.objects.filter(pk=intent_id, dispatched_at__isnull=True).filter(
            Q(next_dispatch_at__isnull=True) | Q(next_dispatch_at__lte=now)
        ).update(next_dispatch_at=now + timedelta(minutes=5))
        if acquired:
            try:
                deliver_notification.apply_async(args=[str(intent_id)], queue="uploads")
            except Exception:
                logger.exception("F4 notification outbox queue unavailable")
