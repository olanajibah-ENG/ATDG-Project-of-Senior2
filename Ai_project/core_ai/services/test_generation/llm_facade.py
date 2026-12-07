"""The one door to the language model.

This is the only module of core_ai.services.test_generation allowed to import the model client (checked by
tests/test_boundaries.py). Every request made through it is recorded as an attempt: who it was
for, which model answered, what it cost and how long it took.
"""
import time
import hashlib
import json
from datetime import datetime, timedelta
from dataclasses import dataclass
from math import ceil

from core_ai.ai_engine.errors import AdmissionUnavailable, GatewayUnavailable, ModelUnavailable, QuotaExceeded
from core_ai.services.test_generation.records import new_attempt


def logical_attempt_id(record_id, purpose, n):
    key = json.dumps([record_id, purpose, n], separators=(",", ":"))
    return "a_" + hashlib.sha256(key.encode()).hexdigest()


class RequestLimit(Exception):
    pass


class DispatchPending(Exception):
    def __init__(self, countdown=2):
        self.countdown = countdown


_ADMISSION_BACKOFF_SECONDS = (2, 4, 8)


def _failure(exc):
    if isinstance(exc, QuotaExceeded):
        return dict(outcome="quota_blocked", error=str(exc)[:500], quota=exc.quota)
    elif isinstance(exc, GatewayUnavailable):
        outcome = "environment_error"
    else:
        outcome = "model_unavailable"
    return dict(outcome=outcome, error=str(exc)[:500])


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    attempt_id: str
    reused: bool = False


def default_client(*, owner_id):
    from core_ai.ai_engine.estimation import estimate_input_tokens
    from core_ai.ai_engine.gateway import LLMGateway, prompt_messages
    from django.conf import settings

    strict_model = bool(settings.TESTGEN_EVAL_TAG)
    gateway = LLMGateway(strict_model=strict_model)

    def call(system, user, *, model, temperature, max_tokens, purpose, job_id, record_id, attempt):
        if strict_model and not model:
            raise ModelUnavailable("TESTGEN_LLM_MODEL is required for evaluation")
        messages = prompt_messages(system, user)
        result = gateway.call_model_ex(
            feature="feature1", purpose=purpose, job_id=job_id, record_id=record_id,
            attempt=attempt, owner_id=str(owner_id), model=model, messages=messages,
            estimate_input_tokens=estimate_input_tokens(messages, model), max_output_tokens=max_tokens,
        )
        if strict_model and result["model"] != model:
            raise ModelUnavailable("Evaluation response used an unexpected model")
        return result

    return call


class LLMFacade:
    def __init__(self, client, attempt_repo, *, max_tokens=2000, model=None, gateway_metadata=False):
        self._client = client
        self._attempts = attempt_repo
        self._max_tokens = max_tokens
        self._model = model
        self._gateway_metadata = gateway_metadata

    def _call(self, system, user, *, job_id, record_id, purpose, attempt):
        kwargs = dict(model=self._model, temperature=0.0, max_tokens=self._max_tokens)
        if self._gateway_metadata:
            kwargs.update(job_id=job_id, record_id=record_id, purpose=purpose, attempt=attempt)
        return self._client(system, user, **kwargs)

    def request(self, *, jobs, limit, n, earlier, system, user, **common):
        """Persist a logical attempt and charge at most once across worker deliveries."""
        repair_of = common.pop("repair_of", None)
        attempt = new_attempt(**common)
        aid = logical_attempt_id(common["record_id"], common["purpose"], n)
        attempt.update(attempt_id=aid, attempt_state="claimed", n=n, repair_of=repair_of)
        stored = self._attempts.claim(attempt)
        state = stored.get("attempt_state", "finished")
        if state == "claimed":
            retry_at = stored.get("admission_retry_at")
            now = datetime.utcnow()
            if retry_at is not None and retry_at > now:
                raise DispatchPending(ceil((retry_at - now).total_seconds()))
            if earlier:
                fields = dict(attempt_state="finished", outcome="answered", reused=True,
                              answer_text=earlier["answer_text"], model=earlier.get("model"))
                self._attempts.advance(aid, "claimed", fields)
            else:
                if not jobs.reserve(common["job_id"], aid, limit):
                    raise RequestLimit
                deadline = datetime.utcnow() + timedelta(minutes=15)
                if self._attempts.advance(
                    aid, "claimed", dict(attempt_state="dispatching", dispatch_deadline_at=deadline),
                    expected_fields={"admission_retry_at": retry_at},
                ):
                    started = time.monotonic()
                    try:
                        answer = self._call(system, user, job_id=common["job_id"], record_id=common["record_id"],
                                            purpose=common["purpose"], attempt=n)
                        fields = dict(outcome="answered", model=answer.get("model"), answer_text=answer.get("text") or "",
                                      prompt_tokens=int(answer.get("prompt_tokens") or 0),
                                      completion_tokens=int(answer.get("completion_tokens") or 0))
                    except Exception as exc:
                        if isinstance(exc, AdmissionUnavailable):
                            retries = stored.get("admission_retries", 0)
                            if retries < len(_ADMISSION_BACKOFF_SECONDS):
                                delay = _ADMISSION_BACKOFF_SECONDS[retries]
                                self._attempts.advance(aid, "dispatching", dict(
                                    attempt_state="claimed", admission_retries=retries + 1,
                                    admission_retry_at=datetime.utcnow() + timedelta(seconds=delay),
                                ))
                                raise DispatchPending(delay) from exc
                        fields = _failure(exc)
                        if isinstance(exc, (QuotaExceeded, AdmissionUnavailable)):
                            fields["not_dispatched"] = True
                    fields.update(attempt_state="finished", duration_ms=int(1000 * (time.monotonic() - started)))
                    self._attempts.advance(aid, "dispatching", fields)
        stored = self._attempts.claim(attempt)
        if stored["attempt_state"] == "claimed":
            raise DispatchPending
        if stored["attempt_state"] == "dispatching":
            if stored["dispatch_deadline_at"] > datetime.utcnow():
                raise DispatchPending
            self._attempts.advance(aid, "dispatching", dict(attempt_state="finished",
                                   outcome="model_unavailable", error="Dispatch deadline expired"))
            stored = self._attempts.claim(attempt)
        if stored["outcome"] != "answered":
            if stored.get("not_dispatched"):
                jobs.release_rejected(common["job_id"], aid)
            if stored["outcome"] == "quota_blocked":
                raise QuotaExceeded(stored.get("error"), quota=stored.get("quota"))
            if stored["outcome"] == "environment_error":
                raise GatewayUnavailable(stored.get("error"))
            # S4 reports successfully submitted generation calls. A confirmed rate-limit refusal
            # has no completion. Keep uncertain dispatches charged.
            if common["purpose"] == "generate" and "rate-limited" in stored.get("error", "").lower():
                jobs.release_rejected(common["job_id"], aid)
            raise ModelUnavailable(stored.get("error"))
        return LLMResult(stored["answer_text"], stored["model"], stored["prompt_tokens"],
                         stored["completion_tokens"], aid, bool(stored.get("reused")))

    def complete(self, *, job_id, record_id, unit_id, level, purpose, system, user,
                 request_hash, prompt_version, repair_of=None):
        attempt = new_attempt(job_id=job_id, record_id=record_id, unit_id=unit_id, level=level,
                              purpose=purpose, prompt_version=prompt_version, request_hash=request_hash)
        if repair_of is not None:
            attempt['repair_of'] = repair_of
        started = time.monotonic()
        try:
            answer = self._call(system, user, job_id=job_id, record_id=record_id, purpose=purpose, attempt=1)
        except Exception as exc:  # the client raises plain exceptions for every "cannot answer" case
            attempt["duration_ms"] = int((time.monotonic() - started) * 1000)
            attempt.update(_failure(exc))
            self._attempts.add(attempt)
            if isinstance(exc, (QuotaExceeded, GatewayUnavailable)):
                raise
            raise ModelUnavailable(str(exc)) from exc

        attempt.update(
            duration_ms=int((time.monotonic() - started) * 1000),
            outcome="answered",
            model=answer.get("model"),
            prompt_tokens=int(answer.get("prompt_tokens") or 0),
            completion_tokens=int(answer.get("completion_tokens") or 0),
            answer_text=answer.get("text") or "",
        )
        self._attempts.add(attempt)
        return LLMResult(text=attempt["answer_text"], model=attempt["model"],
                         prompt_tokens=attempt["prompt_tokens"],
                         completion_tokens=attempt["completion_tokens"],
                         attempt_id=attempt["attempt_id"])

    def reuse(self, earlier, *, job_id, record_id, unit_id, level, purpose, request_hash, prompt_version, repair_of=None):
        """Records that an earlier answer was used again. No request is sent."""
        attempt = new_attempt(job_id=job_id, record_id=record_id, unit_id=unit_id, level=level,
                              purpose=purpose, prompt_version=prompt_version, request_hash=request_hash)
        if repair_of is not None:
            attempt['repair_of'] = repair_of
        attempt.update(reused=True, outcome="answered", model=earlier.get("model"),
                       answer_text=earlier.get("answer_text"))
        self._attempts.add(attempt)
        return LLMResult(text=earlier.get("answer_text") or "", model=earlier.get("model"),
                         prompt_tokens=0, completion_tokens=0,
                         attempt_id=attempt["attempt_id"], reused=True)
