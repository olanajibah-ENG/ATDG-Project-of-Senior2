from datetime import datetime

from django.conf import settings

from . import assembler
from .acceptance import test_sha256
from .generation import STOP_MESSAGES, _analyses_for, _planned_target, block_for_quota
from .languages.base import adapter_for
from .languages.python_adapter import split_unit_id
from .llm_facade import DispatchPending, GatewayUnavailable, ModelUnavailable, QuotaExceeded, RequestLimit, logical_attempt_id
from .prompts import repair as prompt
from .records import max_repair_attempts
from .runner import PassResult
from .statuses import Actor, JobStage, JobStatus, RecordStatus, RepairReason, StopReason
from .strategies import STRATEGIES, active_level
from .validation import repair_guards, validator
from .validation.contract_metrics import contract_metrics


def finalize(records, record):
    cause = record["reason_code"]
    status = (RecordStatus.GENERATION_FAILED if cause in
              {"collection_error", "no_tests", "syntax_error", "weak_test", "forbidden_import"}
              else RecordStatus.TEST_FAILED)
    records.transition(record["record_id"], status, Actor.FINALIZE, {"repair_closed": True})


def exhaust_all(job_id, jobs, records, level):
    while record := records.next_repairable(job_id, level):
        records.transition(record["record_id"], record["status"], Actor.FINALIZE, {
            "repair_closed": True, "reason_code": RepairReason.REPAIR_BUDGET_EXHAUSTED,
            "reason_detail": record["reason_code"]})
    jobs.update(job_id, {"stage": JobStage.SANDBOX_RUN})
    return PassResult(done=True, handover=True)


def _close_after_environment_error(job_id, jobs, records, level):
    reason = StopReason.ENVIRONMENT_ERROR
    while record := records.next_repairable(job_id, level):
        finalize(records, record)
    jobs.update(job_id, {"stage": JobStage.SANDBOX_RUN,
                         "error": {"code": reason, "message": STOP_MESSAGES[reason]}})
    return PassResult(done=True, handover=True)


def run_repair_pass(job_id, *, jobs, records, attempts, llm, reader, strategy=None, adapter=None):
    job = jobs.get(job_id)
    level = active_level(job, records)
    record = records.next_repairable(job_id, level) if level else None
    if record is None:
        jobs.update(job_id, {"stage": JobStage.SANDBOX_RUN})
        return PassResult(done=True, handover=True)
    stop_reason = (job.get("error") or {}).get("code")
    if stop_reason == StopReason.MODEL_UNAVAILABLE:
        return exhaust_all(job_id, jobs, records, level)
    if stop_reason == StopReason.ENVIRONMENT_ERROR:
        return _close_after_environment_error(job_id, jobs, records, level)
    level = record["level"]
    strategy = strategy or STRATEGIES[level]()
    adapter = adapter or adapter_for("python", record["file"])
    unit = _planned_target(job, record)
    context = strategy.build_context(unit, _analyses_for(unit, job, reader), adapter)
    history = record.get("attempts") or []
    generated = next((a for a in attempts.list(job_id) if history and a["attempt_id"] == history[0]["attempt_id"]), {})
    if job.get("lite_previous") and history and not generated:
        generated = next((a for a in attempts.list(job["lite_previous"])
                          if a["attempt_id"] == history[0]["attempt_id"]), {})
    original = record.get("test_code") or generated.get("answer_text") or ""
    failure = dict(record, **(record.get("run_result") or {}))
    failure["test_code"] = original
    system, user = strategy.build_repair_prompt(context, failure, adapter)
    key = test_sha256(level + ":" + prompt.PROMPT_VERSION + system + user)
    eval_tag = record.get("eval_tag")
    if eval_tag:
        key = test_sha256(f"{key}:{eval_tag}")
    rid = record["record_id"]
    common = dict(job_id=job_id, record_id=rid, unit_id=unit["id"], level=level, purpose="repair",
                  repair_of=history[-1]["attempt_id"] if history else None, prompt_version=prompt.PROMPT_VERSION,
                  request_hash=key)
    if eval_tag:
        common["eval_tag"] = eval_tag
    earlier = attempts.find_reusable(key)
    if earlier and ((earlier.get("validation") or {}).get("ok") is False
                    or strategy.parse_repair_answer(earlier.get("answer_text") or "").verdict == "invalid"):
        earlier = None
    try:
        n = int(record.get("attempts_used") or 0) + 2
        aid = logical_attempt_id(rid, "repair", n)
        request_limit = job.get("max_model_requests", settings.TESTGEN_MAX_REQUESTS_PER_JOB)
        if (earlier is None and job.get("llm_requests", 0) >= request_limit
                and aid not in job.get("llm_reservations", [])):
            raise RequestLimit
        result = llm.request(jobs=jobs, limit=request_limit,
                             n=n, earlier=earlier,
                             system=system, user=user, **common)
    except DispatchPending as exc:
        return PassResult(done=False, countdown=exc.countdown)
    except RequestLimit:
        jobs.update(job_id, {"error": {"code": "request_limit_reached", "message": "Model request limit reached."}})
        records.transition(rid, record["status"], Actor.FINALIZE, {"repair_closed": True,
                           "reason_code": RepairReason.REPAIR_BUDGET_EXHAUSTED, "reason_detail": record["reason_code"]})
        jobs.update(job_id, {"stage": JobStage.SANDBOX_RUN})
        return PassResult(done=True, handover=True)
    except ModelUnavailable:
        if "lite_units" in job:
            jobs.update(job_id, {"status": JobStatus.FAILED, "error": {"code": "model_unavailable"}})
            return PassResult(done=True)
        return exhaust_all(job_id, jobs, records, level)
    except QuotaExceeded as exc:
        return block_for_quota(job, jobs, records, exc)
    except GatewayUnavailable:
        if "lite_units" in job:
            jobs.update(job_id, {"status": JobStatus.FAILED, "error": {"code": "gateway_unavailable"}})
            return PassResult(done=True)
        return _close_after_environment_error(job_id, jobs, records, level)
    answer = strategy.parse_repair_answer(result.text)
    used = int(record.get("attempts_used") or 0) + 1
    fields = {"attempts_used": used}
    item = dict(n=used + 1, purpose="repair", attempt_id=result.attempt_id, run_id=None, outcome="invalid",
                cause=record["reason_code"], created_at=datetime.utcnow(), test_sha256=test_sha256(result.text),
                changed_assertions=[])
    item["prompt_version"] = prompt.PROMPT_VERSION
    item["input_tokens"] = result.prompt_tokens
    if eval_tag:
        item["eval_tag"] = eval_tag
    status = record["status"]
    unsupported = None
    if answer.verdict == "suspect_code":
        docstring = ((context or {}).get("unit") or {}).get("docstring")
        failure_text = "\n".join(str(failure.get(key) or "") for key in ("reason_detail", "output", "tests"))
        problems = prompt.check_suspect(answer, docstring, failure_text)
        item["suspect_problems"] = problems
        unsupported = next((problem for problem in problems if problem in prompt.HARD_PROBLEMS), None)
    if answer.verdict == "suspect_code" and record["reason_code"] == "assertion" and not unsupported:
        fields.update(reason_code="suspected_code_bug", repair_closed=True, explanation={
            "location": answer.location, "quote": answer.quote, "observed": answer.observed,
            "expected": answer.expected, "explanation": answer.explanation})
        item["outcome"] = "suspect_code"
    elif answer.verdict == "fix_test":
        checked = validator.validate(result.text, unit_id=unit["id"], context=context, level=level, allowed_roots=adapter.allowed_import_roots(
            [f["path"] for f in job["files"] if f["path"].endswith(".py")]))
        metrics = contract_metrics(checked.code, context) if checked.ok else {}
        item.update(metrics)
        attempts.set_validation(result.attempt_id, {**checked.as_dict(), **metrics})
        rule, detail = checked.reason_code, checked.reason_detail
        if checked.ok:
            _, cls, name = split_unit_id(unit["id"])
            guard = repair_guards.check(validator.extract_code(original) or original, checked.code, name, cls)
            code = assembler.assemble(checked.code, unit_id=unit["id"], level=level, body_hash=record.get("body_hash"), job_id=job_id)
            item["test_sha256"] = test_sha256(code)
            if not guard.ok:
                rule, detail = guard.rule, guard.detail
                item.update(outcome="guard_violation", cause="guard:" + rule)
                attempts.set_validation(result.attempt_id, dict(ok=False, reason_code=item["cause"], reason_detail=detail))
            elif any(a.get("test_sha256") == item["test_sha256"] for a in history):
                item["outcome"] = "duplicate"
            else:
                status = RecordStatus.GENERATED
                fields.update(test_code=code, test_path=assembler.test_path(
                    unit["id"], level, group_id=record.get("group_id"),
                ), reason_code=None,
                              reason_detail=None, last_rejection=None)
                item.update(outcome="written", changed_assertions=guard.changed_assertions)
        if rule:
            fields["last_rejection"] = {"rule": rule, "detail": detail, "code": answer.code}
            item["rejection"] = fields["last_rejection"]
    else:
        if answer.verdict == "invalid":
            rule, detail = "invalid_answer", answer.problem
        elif unsupported:
            rule, detail = "suspect_unsupported:" + unsupported, unsupported
        else:
            rule, detail = "inapplicable_verdict", "Only assertion failures can receive suspect_code."
        rejection = dict(rule=rule, detail=detail)
        fields["last_rejection"] = item["rejection"] = rejection
        attempts.set_validation(result.attempt_id, dict(ok=False, reason_code=rule, reason_detail=detail))
    if not records.publish(rid, status, Actor.REPAIR, dict(fields, attempts=[*history, item])):
        return PassResult(done=False)
    if status != RecordStatus.GENERATED and not fields.get("repair_closed"):
        if used >= max_repair_attempts() or item["outcome"] == "duplicate":
            finalize(records, record)
    return PassResult(done=False)
