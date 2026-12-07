import logging
from datetime import datetime, timezone
from functools import partial

from .counters import QuotaCounters
from .errors import GatewayUnavailable, QuotaExceeded
from .estimation import estimate_input_tokens as estimate_messages
from .ledger import QuotaLedger
from .llm_client import LLMClient, provider_attempt_admission, provider_attempt_observer
from .policies import EffectivePolicyResolver
from .quota_snapshot import enforced_snapshot


LLMResponse = dict
logger = logging.getLogger(__name__)


def _tokens(values, key):
    value = values.get(key)
    return value if type(value) is int and value >= 0 else None


class LLMGateway:
    def __init__(self, *, ledger=None, strict_model=False, policy_resolver=None, counters=None):
        self._ledger = ledger if ledger is not None else QuotaLedger()
        self._strict_model = strict_model
        self._policy_resolver = policy_resolver
        self._counters = counters

    def call_model_ex(
        self, *, feature: str, purpose: str, job_id: str | None,
        record_id: str | None, attempt: int = 1, owner_id: str, model: str,
        messages: list, estimate_input_tokens: int, max_output_tokens: int,
    ) -> LLMResponse:
        call = partial(
            LLMClient.call_model_ex, "", "", model=model, messages=messages,
            max_tokens=max_output_tokens, strict_model=self._strict_model,
        )
        metadata = dict(
            feature=feature, purpose=purpose, job_id=job_id, record_id=record_id,
            attempt=attempt, owner_id=owner_id, estimate_input_tokens=estimate_input_tokens,
            reserve_tokens=estimate_input_tokens + max_output_tokens,
        )
        return self._account(call, metadata, max_output_tokens)

    def call_text(self, system_prompt, user_prompt, *, feature, owner_id=None, attempt=1, **options):
        """Keep the legacy text API and its local response cache behind the gateway."""
        messages = prompt_messages(system_prompt, user_prompt)
        estimate = estimate_messages(messages, options.get("model"))
        metadata = dict(
            feature=feature, purpose="generate", job_id=None, record_id=None, attempt=attempt,
            owner_id=str(owner_id) if owner_id is not None else f"service:{feature}",
            estimate_input_tokens=estimate, reserve_tokens=estimate + LLMClient.TEXT_MAX_TOKENS,
        )
        return self._account(
            partial(LLMClient.call_model, system_prompt, user_prompt, **options),
            metadata, LLMClient.TEXT_MAX_TOKENS,
        )

    def _account(self, call, metadata, max_output_tokens):
        reservation = None
        provider_attempt_reported = False

        def reserve_attempt(model):
            nonlocal reservation
            if self._policy_resolver is None:
                self._policy_resolver = EffectivePolicyResolver()
            policy = self._policy_resolver.resolve(metadata["owner_id"])
            if policy is not None:
                if self._counters is None:
                    self._counters = QuotaCounters()
                try:
                    reservation = self._counters.reserve(
                        owner_id=metadata["owner_id"], policy=policy,
                        estimate_input_tokens=metadata["estimate_input_tokens"],
                        max_output_tokens=max_output_tokens,
                    )
                except QuotaExceeded as exc:
                    record(model, 0, "quota_blocked", None)
                    context = dict(metadata, model=model)
                    logger.info("llm_quota_blocked", extra={"usage_context": context})
                    if not provider_attempt_reported and exc.window_start is not None:
                        try:
                            exc.quota = enforced_snapshot(
                                str(metadata["owner_id"]), exc.window_start, policy, self._counters,
                            )
                        except GatewayUnavailable:
                            logger.warning("llm_quota_snapshot_unavailable", extra={"usage_context": context})
                    raise

        def record(model, latency_ms, status, usage):
            nonlocal reservation, provider_attempt_reported
            if status in ("ok", "provider_error"):
                provider_attempt_reported = True
            usage = usage if isinstance(usage, dict) else {}
            details = usage.get("prompt_tokens_details")
            details = details if isinstance(details, dict) else {}
            input_tokens = _tokens(usage, "prompt_tokens")
            output_tokens = _tokens(usage, "completion_tokens")
            entry = dict(
                metadata, model=model, status=status, latency_ms=latency_ms,
                created_at=datetime.now(timezone.utc),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_tokens=_tokens(details, "cached_tokens"),
            )
            try:
                if reservation is not None:
                    if status == "ok":
                        self._counters.settle(reservation, input_tokens=input_tokens, output_tokens=output_tokens)
                    else:
                        self._counters.refund(reservation)
            finally:
                reservation = None
                self._ledger.append(entry)

        observer_token = provider_attempt_observer.set(record)
        admission_token = provider_attempt_admission.set(reserve_attempt)
        try:
            return call()
        finally:
            provider_attempt_admission.reset(admission_token)
            provider_attempt_observer.reset(observer_token)


def prompt_messages(system, user):
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
