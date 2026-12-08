"""
F6 LLM seam (Spec 08 — AI Scenario Assist).

SOLE F6 module allowed to import ``core_ai.ai_engine.{gateway,estimation,
errors}`` (enforced by tests/frontend_testing/test_boundaries.py). Every
call goes through ``LLMGateway.call_model_ex`` with ``feature="f6"`` and
``purpose="scenario_assist"`` so quota reserve/settle, the usage ledger,
and error semantics are the shared gateway's unchanged behavior.

ai_engine exceptions are translated into the F6-local ``LLM*`` errors
below so no other F6 module ever needs to import ``core_ai.ai_engine``.
"""

import logging
from typing import Dict

from django.conf import settings

logger = logging.getLogger(__name__)


class LLMQuotaExceeded(Exception):
    """Provider/gateway quota refused the call (maps to HTTP 429)."""


class LLMUnavailable(Exception):
    """Gateway/model could not answer (maps to HTTP 503)."""


def _settings_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def suggest_steps(system_prompt: str, user_prompt: str, *,
                  owner_id) -> Dict:
    """One bounded LLM call for scenario-assist drafting.

    Returns ``{"text", "model", "prompt_tokens", "completion_tokens"}``.
    Exactly one provider call per invocation — no retries here.
    """
    # Lazy imports: this module is the only F6 file permitted to touch
    # core_ai.ai_engine — keeping them function-local also avoids importing
    # the gateway during Django app loading.
    from core_ai.ai_engine.errors import (
        AdmissionUnavailable,
        GatewayUnavailable,
        ModelUnavailable,
        QuotaExceeded,
    )
    from core_ai.ai_engine.gateway import LLMGateway, prompt_messages
    from core_ai.ai_engine.estimation import estimate_input_tokens

    model = (getattr(settings, "F6_AI_MODEL", "") or "").strip() or None
    max_tokens = _settings_int("F6_AI_MAX_OUTPUT_TOKENS", 3000)
    messages = prompt_messages(system_prompt, user_prompt)

    try:
        result = LLMGateway().call_model_ex(
            feature="f6",
            purpose="scenario_assist",
            job_id=None,
            record_id=None,
            attempt=1,
            owner_id=str(owner_id),
            model=model,
            messages=messages,
            estimate_input_tokens=estimate_input_tokens(messages, model),
            max_output_tokens=max_tokens,
        )
    except QuotaExceeded as exc:
        raise LLMQuotaExceeded(str(exc)) from exc
    except (GatewayUnavailable, AdmissionUnavailable, ModelUnavailable) as exc:
        raise LLMUnavailable(str(exc)) from exc

    return {
        "text": result.get("text") or "",
        "model": result.get("model"),
        "prompt_tokens": int(result.get("prompt_tokens") or 0),
        "completion_tokens": int(result.get("completion_tokens") or 0),
    }
