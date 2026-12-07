from datetime import timedelta

from pymongo.errors import PyMongoError

from .counters import QuotaCounters
from .errors import GatewayUnavailable
from .ledger import QuotaLedger
from .policies import EffectivePolicyResolver


_DIMENSIONS = ("requests", "input_tokens", "output_tokens")


def _snapshot(owner_id, start, effective_policy, limits, used):
    remaining = {
        dimension: None if limit is None else max(0, limit - used[dimension])
        for dimension, limit in limits.items()
    }
    reset = (start + timedelta(days=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {
        "owner": owner_id,
        "window": {"type": "day", "resets_at": reset},
        "effective_policy": effective_policy,
        "limits": limits,
        "used": used,
        "remaining": remaining,
    }


def enforced_snapshot(owner_id, window_start, policy, counters):
    scope = policy["scope_type"]
    effective = {
        "source": "global" if scope == "global" else f"{scope}:{policy['scope_value']}",
        "policy_id": policy["id"],
    }
    limits = {dimension: policy[f"max_{dimension}"] for dimension in _DIMENSIONS}
    return _snapshot(owner_id, window_start, effective, limits, counters.daily_usage(owner_id, window_start))


class QuotaSnapshots:
    def __init__(self, *, resolver=None, counters=None, ledger=None):
        self._resolver = resolver if resolver is not None else EffectivePolicyResolver()
        self._counters = counters if counters is not None else QuotaCounters()
        self._ledger = ledger if ledger is not None else QuotaLedger()

    def for_owner(self, owner_id):
        owner_id = str(owner_id)
        policy = self._resolver.resolve(owner_id)
        start = self._counters.current_window()
        if policy is not None:
            return enforced_snapshot(owner_id, start, policy, self._counters)
        try:
            used = self._ledger.daily_usage(owner_id, start, start + timedelta(days=1))
        except PyMongoError as exc:
            raise GatewayUnavailable("Quota usage ledger unavailable") from exc
        return _snapshot(owner_id, start, None, dict.fromkeys(_DIMENSIONS), used)
