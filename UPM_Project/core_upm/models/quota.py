from django.conf import settings
from django.db import models


class QuotaPolicy(models.Model):
    class Scope(models.TextChoices):
        USER = "user"
        ROLE = "role"
        GLOBAL = "global"

    scope_type = models.CharField(max_length=6, choices=Scope.choices)
    # A non-null empty value gives the global scope a unique key in MySQL.
    scope_value = models.CharField(max_length=64, blank=True, default="")
    max_requests = models.PositiveIntegerField(null=True, blank=True)
    max_input_tokens = models.PositiveBigIntegerField(null=True, blank=True)
    max_output_tokens = models.PositiveBigIntegerField(null=True, blank=True)
    window_type = models.CharField(max_length=3, default="day")
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "quota_policy"
        constraints = [
            models.UniqueConstraint(
                fields=("scope_type", "scope_value", "window_type"), name="quota_policy_unique_scope",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(scope_type="global", scope_value="")
                    | (models.Q(scope_type__in=("user", "role")) & ~models.Q(scope_value=""))
                ),
                name="quota_policy_valid_scope",
            ),
            models.CheckConstraint(check=models.Q(window_type="day"), name="quota_policy_daily_window"),
        ]


class QuotaAudit(models.Model):
    class Action(models.TextChoices):
        CREATE = "create"
        UPDATE = "update"
        DISABLE = "disable"

    policy = models.ForeignKey(QuotaPolicy, on_delete=models.PROTECT, related_name="audit_events")
    actor_id = models.PositiveBigIntegerField()
    action = models.CharField(max_length=7, choices=Action.choices)
    before = models.JSONField(null=True)
    after = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "quota_audit"
