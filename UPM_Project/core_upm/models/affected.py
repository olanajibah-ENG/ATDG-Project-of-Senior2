"""Relational authority for F4, independent of F1 lifecycle status."""
import uuid

from django.conf import settings
from django.db import models

from .project import Project
from .repository import Repository


class F4AttemptStatus(models.TextChoices):
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ISSUES = "completed_with_issues"
    FAILED = "failed"
    CANCELLED = "cancelled"


class F4RunStatus(models.TextChoices):
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ISSUES = "completed_with_issues"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RECOVERY_PENDING = "recovery_pending"


class ScmBinding(models.Model):
    """One tracked F4 binding per project, including its branch publication fence."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.OneToOneField(Project, on_delete=models.CASCADE)
    repository = models.ForeignKey(Repository, on_delete=models.CASCADE)
    tracked_ref = models.CharField(max_length=255)
    f4_enabled = models.BooleanField(default=False)
    signed_only = models.BooleanField(default=False)
    signed_verified_at = models.DateTimeField(null=True, blank=True)
    current_secret_verified_at = models.DateTimeField(null=True, blank=True)
    signing_secret = models.BinaryField(null=True, editable=False)
    previous_signing_secret = models.BinaryField(null=True, editable=False)
    previous_secret_expires_at = models.DateTimeField(null=True, blank=True)
    billing_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    credential_ref = models.TextField(blank=True, editable=False)
    tracked_head = models.CharField(max_length=40, blank=True)
    branch_sequence = models.PositiveBigIntegerField(default=0)
    control_revision = models.PositiveBigIntegerField(default=0)
    next_poll_at = models.DateTimeField(null=True, blank=True)
    poll_failure_count = models.PositiveIntegerField(default=0)
    poll_etag = models.CharField(max_length=255, blank=True)
    last_polled_head = models.CharField(max_length=40, blank=True)
    last_error = models.CharField(max_length=64, blank=True)
    last_auth_notification_at = models.DateTimeField(null=True, blank=True)


class ScmVersionBinding(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    commit_sha = models.CharField(max_length=40)
    version_number = models.PositiveIntegerField()
    source_manifest_id = models.CharField(max_length=255, blank=True)
    source_ready = models.BooleanField(default=False)
    analysis_ready = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("project", "commit_sha"), name="f4_project_commit_version"),
            models.UniqueConstraint(fields=("project", "version_number"), name="f4_project_number_version"),
        ]


class AffectedRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    binding = models.ForeignKey(ScmBinding, on_delete=models.CASCADE)
    head_commit = models.CharField(max_length=40)
    current_attempt = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=32, choices=F4RunStatus.choices, default=F4RunStatus.RUNNING)
    reason = models.CharField(max_length=64, blank=True)
    recovery_deadline = models.DateTimeField(null=True, blank=True)
    recovery_not_before = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("project", "head_commit"), name="f4_project_head_run"),
        ]
        indexes = [
            models.Index(fields=("status", "recovery_deadline"), name="f4_recovery_due_idx"),
        ]


class AffectedAttempt(models.Model):
    run = models.ForeignKey(AffectedRun, related_name="attempts", on_delete=models.CASCADE)
    number = models.PositiveIntegerField()
    branch_sequence = models.PositiveBigIntegerField()
    status = models.CharField(max_length=32, choices=F4AttemptStatus.choices, default=F4AttemptStatus.RUNNING)
    reason = models.CharField(max_length=64, blank=True)
    origin = models.CharField(max_length=32)
    base_commit = models.CharField(max_length=40, blank=True)
    base_version = models.PositiveIntegerField(null=True, blank=True)
    head_version = models.PositiveIntegerField(null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    last_progress_at = models.DateTimeField(null=True, blank=True)
    redispatch_count = models.PositiveIntegerField(default=0)
    redispatch_ordinal = models.PositiveIntegerField(default=0)
    last_redispatch_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "number"), name="f4_run_attempt_number"),
        ]

class StageOperation(models.Model):
    attempt = models.ForeignKey(AffectedAttempt, on_delete=models.CASCADE)
    stage = models.CharField(max_length=64)
    batch_id = models.CharField(max_length=128)
    operation_key = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("attempt", "stage", "batch_id"), name="f4_stage_batch"),
            models.UniqueConstraint(fields=("attempt", "operation_key"), name="f4_operation_key"),
        ]


class StageClaim(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation = models.ForeignKey(StageOperation, related_name="claims", on_delete=models.CASCADE)
    attempt = models.ForeignKey(AffectedAttempt, on_delete=models.CASCADE)
    request_id = models.CharField(max_length=128)
    generation = models.PositiveIntegerField()
    lease_expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("attempt", "request_id"), name="f4_claim_request"),
            models.UniqueConstraint(fields=("operation", "generation"), name="f4_claim_generation"),
        ]


class PublicationManifest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation = models.OneToOneField(StageOperation, on_delete=models.CASCADE)
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    payload_ref = models.CharField(max_length=255)
    payload_digest = models.CharField(max_length=64)
    request_fingerprint = models.CharField(max_length=64)
    outcome = models.JSONField()
    snapshot_id = models.CharField(max_length=255, null=True)
    version_number = models.PositiveIntegerField(null=True)
    commit_sha = models.CharField(max_length=40, null=True)
    baseline_eligible = models.BooleanField(default=False)
    committed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("project", "snapshot_id"), name="f4_snapshot_identity"),
            models.UniqueConstraint(fields=("project", "version_number", "commit_sha"), name="f4_snapshot_version"),
        ]


class ControlIntent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(AffectedRun, null=True, on_delete=models.CASCADE)
    binding = models.ForeignKey(ScmBinding, null=True, on_delete=models.CASCADE)
    manifest = models.ForeignKey(PublicationManifest, null=True, on_delete=models.CASCADE)
    kind = models.CharField(max_length=32)
    delivery_key = models.CharField(max_length=128, unique=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    dispatched_at = models.DateTimeField(null=True)
    queued_at = models.DateTimeField(null=True)
    next_dispatch_at = models.DateTimeField(null=True)

class ScmIngress(models.Model):
    binding = models.ForeignKey(ScmBinding, on_delete=models.CASCADE)
    delivery_id = models.CharField(max_length=128)
    head_commit = models.CharField(max_length=40)
    before_commit = models.CharField(max_length=40, blank=True)
    force_push = models.BooleanField(default=False)
    f4_requested = models.BooleanField(default=False)
    accepted_at = models.DateTimeField(null=True)
    processed_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("binding", "delivery_id"), name="f4_binding_delivery"),
        ]

class StagedPayloadTombstone(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    run = models.ForeignKey(AffectedRun, on_delete=models.CASCADE)
    payload_ref = models.CharField(max_length=255)
    payload_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("project", "payload_ref"), name="f4_payload_tombstone"),
        ]
