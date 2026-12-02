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

from core_ai.services.test_generation.records import new_attempt


def logical_attempt_id(record_id, purpose, n):
    key = json.dumps([record_id, purpose, n], separators=(",", ":"))
    return "a_" + hashlib.sha256(key.encode()).hexdigest()


class RequestLimit(Exception):
    pass


class DispatchPending(Exception):
    pass


class ModelUnavailable(Exception):
    """The model could not answer for a reason that has nothing to do with the unit: every model
    busy, quota used up, no API key, network down."""


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    attempt_id: str
    reused: bool = False


def default_client():
    """The service's real client. Imported lazily so tests never load it by accident."""
    from core_ai.ai_engine.llm_client import LLMClient

    from django.conf import settings

    if not settings.TESTGEN_EVAL_TAG:
        return LLMClient.call_model_ex

    def evaluation_client(system, user, *, model, **kwargs):
        if not model:
            raise ModelUnavailable("TESTGEN_LLM_MODEL is required for evaluation")
        result = LLMClient.call_model_ex(system, user, model=model, strict_model=True, **kwargs)
        if result["model"] != model:
            raise ModelUnavailable("Evaluation response used an unexpected model")
        return result

    return evaluation_client


class LLMFacade:
    def __init__(self, client, attempt_repo, *, max_tokens=2000, model=None):
        self._client = client
        self._attempts = attempt_repo
        self._max_tokens = max_tokens
        self._model = model

    def request(self, *, jobs, limit, n, earlier, system, user, **common):
        """Persist a logical attempt and charge at most once across worker deliveries."""
        repair_of = common.pop("repair_of", None)
        attempt = new_attempt(**common)
        aid = logical_attempt_id(common["record_id"], common["purpose"], n)
        attempt.update(attempt_id=aid, attempt_state="claimed", n=n, repair_of=repair_of)
        stored = self._attempts.claim(attempt)
        state = stored.get("attempt_state", "finished")
        if state == "claimed":
            if earlier:
                fields = dict(attempt_state="finished", outcome="answered", reused=True,
                              answer_text=earlier["answer_text"], model=earlier.get("model"))
                self._attempts.advance(aid, "claimed", fields)
            else:
                if not jobs.reserve(common["job_id"], aid, limit):
                    raise RequestLimit
                deadline = datetime.utcnow() + timedelta(minutes=15)
                if self._attempts.advance(aid, "claimed", dict(attempt_state="dispatching", dispatch_deadline_at=deadline)):
                    started = time.monotonic()
                    try:
                        answer = self._client(system, user, model=self._model, temperature=0.0, max_tokens=self._max_tokens)
                        fields = dict(outcome="answered", model=answer.get("model"), answer_text=answer.get("text") or "",
                                      prompt_tokens=int(answer.get("prompt_tokens") or 0),
                                      completion_tokens=int(answer.get("completion_tokens") or 0))
                    except Exception as exc:
                        fields = dict(outcome="model_unavailable", error=str(exc)[:500])
                    fields.update(attempt_state="finished", duration_ms=int(1000 * (time.monotonic() - started)))
                    self._attempts.advance(aid, "dispatching", fields)
        stored = self._attempts.claim(attempt)
        if stored["attempt_state"] == "dispatching":
            if stored["dispatch_deadline_at"] > datetime.utcnow():
                raise DispatchPending
            self._attempts.advance(aid, "dispatching", dict(attempt_state="finished",
                                   outcome="model_unavailable", error="Dispatch deadline expired"))
            stored = self._attempts.claim(attempt)
        if stored["outcome"] != "answered":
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
            answer = self._client(system, user, model=self._model, temperature=0.0,
                                  max_tokens=self._max_tokens)
        except Exception as exc:  # the client raises plain exceptions for every "cannot answer" case
            attempt["duration_ms"] = int((time.monotonic() - started) * 1000)
            attempt["outcome"] = "model_unavailable"
            attempt["error"] = str(exc)[:500]
            self._attempts.add(attempt)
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
