from django.db import transaction

from core_upm.models import QuotaAudit, QuotaPolicy
from core_upm.quota_policy_cache import invalidate_effective_policies


LIMIT_FIELDS = ("max_requests", "max_input_tokens", "max_output_tokens")


def _snapshot(policy):
    return {
        "scope_type": policy.scope_type,
        "scope_value": policy.scope_value or None,
        **{field: getattr(policy, field) for field in LIMIT_FIELDS},
        "window_type": policy.window_type,
        "active": policy.active,
    }


@transaction.atomic
def create_policy(
    *, actor_id, scope_type, scope_value=None, max_requests=None,
    max_input_tokens=None, max_output_tokens=None,
):
    policy = QuotaPolicy.objects.create(
        created_by_id=actor_id, scope_type=scope_type, scope_value=scope_value or "",
        max_requests=max_requests, max_input_tokens=max_input_tokens,
        max_output_tokens=max_output_tokens,
    )
    QuotaAudit.objects.create(
        policy=policy, actor_id=actor_id, action=QuotaAudit.Action.CREATE,
        before=None, after=_snapshot(policy),
    )
    transaction.on_commit(invalidate_effective_policies)
    return policy


@transaction.atomic
def update_policy(policy_id, *, actor_id, max_requests, max_input_tokens, max_output_tokens):
    policy = QuotaPolicy.objects.select_for_update().get(pk=policy_id)
    before = _snapshot(policy)
    policy.max_requests = max_requests
    policy.max_input_tokens = max_input_tokens
    policy.max_output_tokens = max_output_tokens
    policy.save(update_fields=(*LIMIT_FIELDS, "updated_at"))
    QuotaAudit.objects.create(
        policy=policy, actor_id=actor_id, action=QuotaAudit.Action.UPDATE,
        before=before, after=_snapshot(policy),
    )
    transaction.on_commit(invalidate_effective_policies)
    return policy


@transaction.atomic
def disable_policy(policy_id, *, actor_id):
    policy = QuotaPolicy.objects.select_for_update().get(pk=policy_id)
    if not policy.active:
        return policy
    before = _snapshot(policy)
    policy.active = False
    policy.save(update_fields=("active", "updated_at"))
    QuotaAudit.objects.create(
        policy=policy, actor_id=actor_id, action=QuotaAudit.Action.DISABLE,
        before=before, after=_snapshot(policy),
    )
    transaction.on_commit(invalidate_effective_policies)
    return policy
