"""F4 branch and attempt authority. All state changes lock the binding first."""
import hashlib
import json
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core_upm.models.affected import (
    AffectedAttempt,
    AffectedRun,
    F4AttemptStatus,
    F4RunStatus,
    ScmBinding,
    ScmVersionBinding,
    StageOperation,
    StageClaim,
    PublicationManifest,
    ControlIntent,
    StagedPayloadTombstone,
)


logger = logging.getLogger(__name__)

TRANSIENT_FAILURES = frozenset({"scm_error", "sandbox_unavailable", "worker_lost"})
ACTIVE_RUN_STATUSES = (F4RunStatus.RUNNING, F4RunStatus.RECOVERY_PENDING)


class ControlConflict(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def effective_status(binding, run, attempt):
    if run.status in ACTIVE_RUN_STATUSES and attempt.branch_sequence != binding.branch_sequence:
        return F4RunStatus.CANCELLED, "superseded"
    return run.status, run.reason


def _current_attempt(binding, run, number, sequence):
    if sequence != binding.branch_sequence:
        raise ControlConflict("stale_branch_sequence")
    if run.current_attempt != number or run.status != F4RunStatus.RUNNING:
        raise ControlConflict("stale_attempt")
    attempt = AffectedAttempt.objects.select_for_update().get(run=run, number=number)
    if attempt.branch_sequence != sequence or attempt.status != F4AttemptStatus.RUNNING:
        raise ControlConflict("stale_attempt")
    return attempt


def _supersede(binding, now):
    """Persist the branch cutoff without changing prior failed attempt outcomes."""
    runs = AffectedRun.objects.select_for_update().filter(
        binding=binding, status__in=ACTIVE_RUN_STATUSES
    )
    for run in runs:
        attempt = AffectedAttempt.objects.select_for_update().get(
            run=run, number=run.current_attempt
        )
        if attempt.branch_sequence == binding.branch_sequence:
            continue
        if attempt.status == F4AttemptStatus.RUNNING:
            attempt.status = F4AttemptStatus.CANCELLED
            attempt.reason = "superseded"
            attempt.completed_at = now
            attempt.save(update_fields=["status", "reason", "completed_at"])
        run.status = F4RunStatus.CANCELLED
        run.reason = "superseded"
        run.recovery_deadline = None
        run.recovery_not_before = None
        run.save(update_fields=["status", "reason", "recovery_deadline", "recovery_not_before"])


@transaction.atomic
def admit_verified_head(binding_id, head_commit, observed_revision, *, origin):
    """Admit a GitHub-verified current head at the recorded observation revision."""
    if not re.fullmatch(r"[0-9a-f]{40}", head_commit):
        raise ValueError("A full lowercase commit SHA is required")
    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    if binding.control_revision != observed_revision:
        raise ControlConflict("stale_observation")
    if not binding.f4_enabled or not binding.signed_only or not binding.signed_verified_at:
        raise ControlConflict("binding_disabled")
    if binding.billing_user_id is None or binding.billing_user_id != binding.project.user_id:
        raise ControlConflict("invalid_billing_owner")

    now = timezone.now()
    changed = binding.tracked_head != head_commit
    if changed:
        binding.tracked_head = head_commit
        binding.branch_sequence += 1
        binding.control_revision += 1
        binding.save(update_fields=["tracked_head", "branch_sequence", "control_revision"])
        _supersede(binding, now)

    run, created = AffectedRun.objects.select_for_update().get_or_create(
        project=binding.project, head_commit=head_commit, defaults={"binding": binding}
    )
    if not created:
        if run.binding_id != binding.pk:
            raise ControlConflict("binding_mismatch")
        if run.status == F4RunStatus.RECOVERY_PENDING:
            if origin != "reconciliation" or now < run.recovery_not_before:
                return run, False
            if now >= run.recovery_deadline:
                raise ControlConflict("recovery_window_expired")
        elif not (changed and run.status == F4RunStatus.CANCELLED and run.reason == "superseded"):
            return run, False
        consumed = run.attempts.exclude(reason="superseded").count()
        if consumed >= settings.F4_MAX_ATTEMPTS:
            run.status = F4RunStatus.FAILED
            run.reason = "attempt_limit_reached"
            run.recovery_deadline = None
            run.recovery_not_before = None
            run.save(update_fields=["status", "reason", "recovery_deadline", "recovery_not_before"])
            _failure_notification(run)
            return run, False
        run.current_attempt += 1
        run.status = F4RunStatus.RUNNING
        run.reason = ""
        run.recovery_deadline = None
        run.recovery_not_before = None
        run.save(update_fields=["current_attempt", "status", "reason", "recovery_deadline", "recovery_not_before"])

    AffectedAttempt.objects.create(
        run=run,
        number=run.current_attempt,
        branch_sequence=binding.branch_sequence,
        origin=origin,
    )
    ControlIntent.objects.create(
        run=run,
        kind="handoff",
        delivery_key=f"handoff:{run.pk}:{run.current_attempt}",
        payload={"attempt_number": run.current_attempt, "branch_sequence": binding.branch_sequence},
    )
    return run, True


@transaction.atomic
def fail_attempt(binding_id, run_id, attempt_number, branch_sequence, reason):
    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    run = AffectedRun.objects.select_for_update().get(pk=run_id, binding=binding)
    attempt = _current_attempt(binding, run, attempt_number, branch_sequence)
    result = _settle_failure(run, attempt, reason)
    if result.status == F4RunStatus.FAILED:
        _failure_notification(result)
    return result


def _settle_failure(run, attempt, reason):
    now = timezone.now()
    attempt.status = F4AttemptStatus.FAILED
    attempt.reason = reason
    attempt.completed_at = now
    attempt.save(update_fields=["status", "reason", "completed_at"])

    consumed = run.attempts.exclude(reason="superseded").count()
    if reason in TRANSIENT_FAILURES and consumed < settings.F4_MAX_ATTEMPTS:
        run.status = F4RunStatus.RECOVERY_PENDING
        run.reason = reason
        run.recovery_deadline = now + timedelta(seconds=settings.F4_RECOVERY_WINDOW_SECONDS)
        backoff = min(settings.F4_BACKOFF_MAX_SECONDS, settings.F4_BACKOFF_INITIAL_SECONDS * 2 ** (consumed - 1))
        run.recovery_not_before = now + timedelta(seconds=backoff)
    else:
        run.status = F4RunStatus.FAILED
        run.reason = "attempt_limit_reached" if reason in TRANSIENT_FAILURES else reason
        run.recovery_deadline = None
        run.recovery_not_before = None
    run.save(update_fields=["status", "reason", "recovery_deadline", "recovery_not_before"])
    return run


@transaction.atomic
def expire_recovery(binding_id, run_id, expected_attempt):
    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    run = AffectedRun.objects.select_for_update().get(pk=run_id, binding=binding)
    if run.status != F4RunStatus.RECOVERY_PENDING or run.current_attempt != expected_attempt:
        return False
    attempt = AffectedAttempt.objects.select_for_update().get(run=run, number=expected_attempt)
    now = timezone.now()
    if attempt.branch_sequence != binding.branch_sequence or run.recovery_deadline > now:
        return False
    run.status = F4RunStatus.FAILED
    run.reason = "recovery_window_expired"
    run.recovery_deadline = None
    run.recovery_not_before = None
    run.save(update_fields=["status", "reason", "recovery_deadline", "recovery_not_before"])
    _failure_notification(run)
    return True


def _fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def operation_key(run_id, attempt_number, stage, batch_id):
    return _fingerprint([str(run_id), attempt_number, stage, str(batch_id)])


def _scope(data):
    binding = ScmBinding.objects.select_for_update().get(pk=data["binding_id"])
    if str(binding.project_id) != str(data["project_id"]):
        raise ControlConflict("project_access_denied")
    run = AffectedRun.objects.select_for_update().get(pk=data["run_id"])
    if run.binding_id != binding.pk or run.project_id != binding.project_id:
        raise ControlConflict("project_access_denied")
    return binding, run


def _operation_identity(data):
    expected = operation_key(data["run_id"], data["attempt_number"], data["stage"], data["batch_id"])
    if data["operation_key"] != expected:
        raise ControlConflict("invalid_request")
    return expected


def _claim_receipt(claim, data):
    return {
        "claim_id": str(claim.pk),
        "claim_generation": claim.generation,
        "lease_expires_at": claim.lease_expires_at,
        "run_id": str(data["run_id"]),
        "attempt_number": data["attempt_number"],
        "branch_sequence": data["branch_sequence"],
        "operation_key": data["operation_key"],
        "status": "claimed",
    }


@transaction.atomic
def claim_stage(data):
    binding, run = _scope(data)
    _operation_identity(data)
    # Historical receipts are immutable, including after takeover.
    attempt = AffectedAttempt.objects.filter(run=run, number=data["attempt_number"]).first()
    if attempt is not None:
        existing = StageClaim.objects.filter(attempt=attempt, request_id=data["claim_request_id"]).select_related("operation").first()
        if existing:
            if existing.operation.operation_key != data["operation_key"] or attempt.branch_sequence != data["branch_sequence"]:
                raise ControlConflict("claim_conflict")
            return _claim_receipt(existing, data)

    attempt = _current_attempt(binding, run, data["attempt_number"], data["branch_sequence"])
    operation, _ = StageOperation.objects.get_or_create(
        attempt=attempt, stage=data["stage"], batch_id=data["batch_id"],
        defaults={"operation_key": data["operation_key"]},
    )
    if PublicationManifest.objects.filter(operation=operation).exists():
        raise ControlConflict("invalid_transition")
    previous = operation.claims.order_by("-generation").first()
    now = timezone.now()
    if previous and previous.lease_expires_at > now:
        raise ControlConflict("claim_busy")
    claim = StageClaim.objects.create(
        operation=operation, attempt=attempt, request_id=data["claim_request_id"],
        generation=previous.generation + 1 if previous else 1,
        lease_expires_at=now + timedelta(seconds=settings.F4_CLAIM_LEASE_SECONDS),
    )
    if previous:
        logger.info("F4 stage takeover run=%s attempt=%s stage=%s old=%s new=%s",
                    run.pk, attempt.number, operation.stage, previous.generation, claim.generation)
    return _claim_receipt(claim, data)


def _manifest_receipt(manifest, data, replayed):
    return {
        "manifest_id": str(manifest.pk), "run_id": str(data["run_id"]),
        "attempt_number": data["attempt_number"], "operation_key": data["operation_key"],
        "outcome": manifest.outcome, "committed_at": manifest.committed_at, "replayed": replayed,
    }


def _snapshot_fields(run, attempt, outcome, snapshot):
    if snapshot is None:
        return {}
    if outcome["kind"] != "terminal" or outcome["status"] not in (
        F4AttemptStatus.COMPLETED, F4AttemptStatus.COMPLETED_WITH_ISSUES
    ):
        raise ControlConflict("invalid_transition")
    if snapshot["source"] != "affected" or snapshot["commit"] != run.head_commit:
        raise ControlConflict("invalid_transition")
    if attempt.head_version != snapshot["version_number"] or not ScmVersionBinding.objects.filter(
        project=run.project, commit_sha=run.head_commit, version_number=attempt.head_version,
        source_ready=True, analysis_ready=True,
    ).exists():
        raise ControlConflict("invalid_transition")
    if PublicationManifest.objects.filter(project=run.project, snapshot_id=snapshot["snapshot_id"]).exists() or PublicationManifest.objects.filter(
        project=run.project, version_number=attempt.head_version, commit_sha=run.head_commit
    ).exists():
        raise ControlConflict("commit_conflict")
    return {
        "snapshot_id": snapshot["snapshot_id"], "version_number": snapshot["version_number"],
        "commit_sha": snapshot["commit"], "baseline_eligible": snapshot["baseline_eligible"],
    }


@transaction.atomic
def commit_stage(data):
    binding, run = _scope(data)
    _operation_identity(data)
    fingerprint = _fingerprint(data)
    operation = StageOperation.objects.filter(
        attempt__run=run, attempt__number=data["attempt_number"], operation_key=data["operation_key"]
    ).first()
    if operation:
        existing = PublicationManifest.objects.filter(operation=operation).first()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise ControlConflict("commit_conflict")
            return _manifest_receipt(existing, data, True)

    attempt = _current_attempt(binding, run, data["attempt_number"], data["branch_sequence"])
    if not operation:
        raise ControlConflict("stale_claim_generation")
    current = operation.claims.order_by("-generation").first()
    if not current or str(current.pk) != str(data["claim_id"]) or current.generation != data["claim_generation"]:
        logger.info("F4 stale stage commit run=%s attempt=%s operation=%s", run.pk, attempt.number, operation.operation_key)
        raise ControlConflict("stale_claim_generation")

    if StagedPayloadTombstone.objects.filter(project=run.project, payload_ref=data["payload_ref"]).exists():
        raise ControlConflict("payload_tombstoned")
    outcome = data["outcome"]
    kind, status = outcome["kind"], outcome["status"]
    if (kind == "progress" and status != F4AttemptStatus.RUNNING) or (
        kind == "terminal" and status not in (
            F4AttemptStatus.COMPLETED, F4AttemptStatus.COMPLETED_WITH_ISSUES, F4AttemptStatus.FAILED
        )
    ) or kind not in ("progress", "terminal"):
        raise ControlConflict("invalid_transition")
    fields = _snapshot_fields(run, attempt, outcome, data.get("snapshot_intent"))
    notification = data.get("notification_intent")
    if notification and (kind != "terminal" or notification["kind"] != "terminal"):
        raise ControlConflict("invalid_transition")
    if kind == "terminal":
        if status == F4AttemptStatus.FAILED:
            if not outcome.get("reason"):
                raise ControlConflict("invalid_transition")
            _settle_failure(run, attempt, outcome["reason"])
        else:
            attempt.status = status
            attempt.reason = outcome.get("reason", "")
            attempt.completed_at = timezone.now()
            attempt.save(update_fields=["status", "reason", "completed_at"])
            run.status = status
            run.reason = attempt.reason
            run.save(update_fields=["status", "reason"])
    if notification and run.status == F4RunStatus.RECOVERY_PENDING:
        raise ControlConflict("invalid_transition")

    manifest = PublicationManifest.objects.create(
        operation=operation, project=run.project, payload_ref=data["payload_ref"],
        payload_digest=data["payload_digest"], request_fingerprint=fingerprint,
        outcome=outcome, **fields,
    )
    if run.status == F4RunStatus.FAILED and (not notification or run.reason == "scm_auth_failed"):
        _failure_notification(run)
        notification = None
    if notification:
        ControlIntent.objects.create(
            run=run, binding=binding, manifest=manifest, kind="notification",
            delivery_key=f"notification:{run.pk}",
            payload={"kind": notification["kind"], "summary_ref": notification["summary_ref"],
                     "billing_user_id": binding.billing_user_id, "recipient": binding.billing_user.email if binding.billing_user else ""},
        )
    attempt.last_progress_at = timezone.now()
    attempt.redispatch_count = 0
    attempt.save(update_fields=["last_progress_at", "redispatch_count"])
    return _manifest_receipt(manifest, data, False)


@transaction.atomic
def record_scm_source(binding_id, run_id, attempt_number, branch_sequence, source):
    """Validate a pinned AI reservation before advancing the independent sync cursor."""
    from core_upm.models import Repository
    from core_upm.views.upload_complete_view import InternalUploadCompleteView

    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    run = AffectedRun.objects.select_for_update().get(pk=run_id, binding=binding)
    attempt = _current_attempt(binding, run, attempt_number, branch_sequence)
    if (
        source.get("project_id") != str(run.project_id)
        or source.get("commit_sha") != run.head_commit
        or type(source.get("version_number")) is not int
        or source["version_number"] <= 0
        or source.get("source_ready") is not True
        or not isinstance(source.get("source_manifest_id"), str)
        or not source["source_manifest_id"]
        or type(source.get("analysis_ready")) is not bool
        or not isinstance(source.get("files"), list)
    ):
        raise ControlConflict("source_conflict")
    if ScmVersionBinding.objects.filter(project=run.project, version_number=source["version_number"]).exclude(
        commit_sha=run.head_commit
    ).exists():
        raise ControlConflict("source_conflict")
    mapping, _ = ScmVersionBinding.objects.get_or_create(
        project=run.project, commit_sha=run.head_commit,
        defaults={"version_number": source["version_number"],
                  "source_manifest_id": source["source_manifest_id"]},
    )
    if mapping.version_number != source["version_number"] or mapping.source_manifest_id != source["source_manifest_id"]:
        raise ControlConflict("source_conflict")
    new_progress = not mapping.source_ready or (not mapping.analysis_ready and source["analysis_ready"])
    mapping.source_ready = True
    mapping.analysis_ready = mapping.analysis_ready or source["analysis_ready"]
    mapping.save(update_fields=["source_ready", "analysis_ready"])
    attempt.head_version = mapping.version_number
    if new_progress:
        attempt.last_progress_at = timezone.now()
        attempt.redispatch_count = 0
        attempt.save(update_fields=["head_version", "last_progress_at", "redispatch_count"])
    else:
        attempt.save(update_fields=["head_version"])
    repo = Repository.objects.select_for_update().get(pk=binding.repository_id)
    InternalUploadCompleteView()._save_to_mysql(run.project, source, repo)
    repo.last_commit_sha = run.head_commit
    repo.save(update_fields=["last_commit_sha"])

    intent = ControlIntent.objects.select_for_update().get(
        delivery_key=f"handoff:{run.pk}:{attempt.number}"
    )
    intent.payload = {
        **intent.payload, "project_id": str(run.project_id), "binding_id": str(binding.pk),
        "run_id": str(run.pk), "tracked_ref": binding.tracked_ref,
        "head_commit": run.head_commit, "head_version": mapping.version_number,
        "billing_user_id": binding.billing_user_id, "source_ready": True,
        "analysis_ready": mapping.analysis_ready,
    }
    intent.save(update_fields=["payload"])
    return mapping


def _auth_notification(binding, run=None):
    now = timezone.now()
    if binding.last_auth_notification_at and now < binding.last_auth_notification_at + timedelta(
        seconds=settings.F4_SCM_AUTH_EMAIL_WINDOW_SECONDS
    ):
        return
    owner = binding.billing_user
    ControlIntent.objects.create(
        run=run, binding=binding, kind="notification",
        delivery_key=f"scm-auth:{binding.pk}:{int(now.timestamp() * 1000000)}",
        payload={"kind": "scm_auth_failed", "status": "failed", "reason": "scm_auth_failed",
                 "billing_user_id": binding.billing_user_id, "recipient": owner.email if owner else ""},
    )
    binding.last_auth_notification_at = now
    binding.save(update_fields=["last_auth_notification_at"])


def _failure_notification(run):
    binding = ScmBinding.objects.select_for_update().get(pk=run.binding_id)
    if run.reason == "scm_auth_failed":
        binding.last_error = "scm_auth_failed"
        binding.save(update_fields=["last_error"])
        _auth_notification(binding, run)
        return
    owner = binding.billing_user
    ControlIntent.objects.get_or_create(
        delivery_key=f"notification:{run.pk}",
        defaults={"run": run, "binding": binding, "kind": "notification",
                  "payload": {"kind": "terminal", "status": "failed", "reason": run.reason,
                              "billing_user_id": binding.billing_user_id, "recipient": owner.email if owner else ""}},
    )


@transaction.atomic
def sweep_stalled_attempt(binding_id, run_id, expected_attempt, now=None):
    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    run = AffectedRun.objects.select_for_update().get(pk=run_id, binding=binding)
    if run.status != F4RunStatus.RUNNING or run.current_attempt != expected_attempt:
        return None
    attempt = AffectedAttempt.objects.select_for_update().get(run=run, number=expected_attempt)
    if attempt.branch_sequence != binding.branch_sequence:
        return None
    now = now or timezone.now()
    latest = max(value for value in (attempt.started_at, attempt.last_progress_at, attempt.last_redispatch_at) if value)
    if now < latest + timedelta(seconds=settings.F4_STALL_SECONDS):
        return None
    if StageClaim.objects.filter(attempt=attempt, lease_expires_at__gt=now,
                                 operation__publicationmanifest__isnull=True).exists():
        return None
    if attempt.redispatch_count >= settings.F4_MAX_REDISPATCHES:
        _settle_failure(run, attempt, "worker_lost")
        if run.status == F4RunStatus.FAILED:
            _failure_notification(run)
        return None
    attempt.redispatch_count += 1
    attempt.redispatch_ordinal += 1
    attempt.last_redispatch_at = now
    attempt.save(update_fields=["redispatch_count", "redispatch_ordinal", "last_redispatch_at"])
    # The ordinal must not repeat if a later progress commit resets the stall counter.
    key = f"redispatch:{run.pk}:{attempt.number}:{attempt.redispatch_ordinal}"
    return ControlIntent.objects.create(run=run, kind="redispatch", delivery_key=key, payload={
        "attempt_number": attempt.number, "branch_sequence": attempt.branch_sequence,
        "redispatch_id": key, "root_intent_id": str(ControlIntent.objects.get(
            delivery_key=f"handoff:{run.pk}:{attempt.number}"
        ).pk),
    })


@transaction.atomic
def settle_scm_auth_failure(binding_id, observed_revision):
    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    if binding.control_revision != observed_revision:
        return False
    binding.last_error = "scm_auth_failed"
    binding.save(update_fields=["last_error"])
    run = AffectedRun.objects.select_for_update().filter(
        binding=binding, head_commit=binding.tracked_head, status=F4RunStatus.RECOVERY_PENDING
    ).first()
    if run:
        attempt = AffectedAttempt.objects.get(run=run, number=run.current_attempt)
        if attempt.branch_sequence == binding.branch_sequence:
            run.status = F4RunStatus.FAILED
            run.reason = "scm_auth_failed"
            run.recovery_deadline = None
            run.recovery_not_before = None
            run.save(update_fields=["status", "reason", "recovery_deadline", "recovery_not_before"])
            _auth_notification(binding, run)
            return True
    _auth_notification(binding)
    return True


@transaction.atomic
def record_baseline_observation(intent_id, observed):
    """Bind a verified base and compare metadata to the current attempt only."""
    intent = ControlIntent.objects.select_related("run").get(pk=intent_id)
    binding = ScmBinding.objects.select_for_update().get(pk=intent.run.binding_id)
    run = AffectedRun.objects.select_for_update().get(pk=intent.run_id)
    attempt = _current_attempt(binding, run, intent.payload["attempt_number"], intent.payload["branch_sequence"])
    intent = ControlIntent.objects.select_for_update().get(pk=intent_id)
    if "change_metadata" in intent.payload:
        return intent.payload["change_metadata"]
    attempt.base_commit = observed.get("base_commit") or ""
    attempt.base_version = observed.get("base_version")
    attempt.save(update_fields=["base_commit", "base_version"])
    intent.payload = {**intent.payload, "change_metadata": observed}
    intent.save(update_fields=["payload"])
    return observed


@transaction.atomic
def tombstone_staged_payload(data):
    candidate = AffectedRun.objects.get(pk=data["run_id"], project_id=data["project_id"])
    binding = ScmBinding.objects.select_for_update().get(pk=candidate.binding_id)
    run = AffectedRun.objects.select_for_update().get(pk=candidate.pk)
    attempt = AffectedAttempt.objects.get(run=run, number=data["attempt_number"])
    if attempt.branch_sequence != data["branch_sequence"]:
        raise ControlConflict("stale_attempt")
    if PublicationManifest.objects.filter(project=run.project, payload_ref=data["payload_ref"]).exists():
        return {"tombstoned": False, "reason": "retained_manifest"}
    if run.status in ACTIVE_RUN_STATUSES and run.current_attempt == attempt.number and attempt.branch_sequence == binding.branch_sequence:
        return {"tombstoned": False, "reason": "active_attempt"}
    tombstone, _ = StagedPayloadTombstone.objects.get_or_create(
        project=run.project, payload_ref=data["payload_ref"],
        defaults={"run": run, "payload_digest": data["payload_digest"]},
    )
    if tombstone.payload_digest != data["payload_digest"]:
        raise ControlConflict("commit_conflict")
    return {"tombstoned": True}
