"""Generation phase of a job: ONE planned work item per pass.

A pass picks the next pending record for the active level, builds its context, gets an answer (an earlier one
when the same context was already answered, otherwise one model request), checks the answer
without running it, and stores the outcome. Then the task re-enqueues itself.

A pass never loops over all units: a model request can take minutes, and one unit per pass keeps
tasks short, shows progress after every unit, and loses at most one unit if the worker stops.

Nothing here can set a record to `ready`.
"""
from core_ai.services.test_generation import assembler, planner
from django.conf import settings

from core_ai.services.test_generation.acceptance import test_sha256
from core_ai.services.test_generation.validation.contract_metrics import contract_metrics
from core_ai.services.test_generation.languages.base import adapter_for
from core_ai.services.test_generation.languages.python_adapter import is_python, split_unit_id
from core_ai.services.test_generation.llm_facade import (
    DispatchPending, GatewayUnavailable, ModelUnavailable, QuotaExceeded, RequestLimit,
)
from core_ai.services.test_generation.records import new_record
from core_ai.services.test_generation.runner import PassResult
from core_ai.services.test_generation.statuses import (
    Actor, JobStage, JobStatus, RecordStatus, StopReason,
)
from core_ai.services.test_generation.strategies import STRATEGIES, active_level
from core_ai.services.test_generation.validation import validator

STOP_MESSAGES = {
    StopReason.MODEL_UNAVAILABLE:
        "The language model could not be reached or its quota is used up. Tests already generated "
        "are kept; the rest are still pending. Start a new job later to continue.",
    StopReason.REQUEST_LIMIT_REACHED:
        "This job reached its limit of model requests. Tests already generated are kept; the rest "
        "are still pending. Start a new job to continue.",
    StopReason.ENVIRONMENT_ERROR:
        "The quota service could not be reached. Tests already generated are kept.",
}


def planned_work_items(job):
    """F1 assigns levels; an internal F4 job can select exact planned work items."""
    items = list(planner.work_items(job["plan"], job["levels"]))
    candidates = job.get("f4_candidates")
    if candidates is None:
        return items
    requested = {(item["unit_id"], item["level"], tuple(sorted(item.get("member_unit_ids", ()))))
                 for item in candidates}
    return [(unit, level) for unit, level in items if (
        unit.get("entry_unit_id", unit["id"]), level, tuple(sorted(unit.get("member_unit_ids", ())))
    ) in requested]


def create_records(job, record_repo):
    """One record per eligible (planned unit, requested level), in plan order."""
    records = [new_record(job["job_id"], unit, level) for unit, level in planned_work_items(job)]
    if job.get("lite_previous"):
        previous = {r["unit_id"]: r for r in record_repo.list(job["lite_previous"])}
        for record in records:
            old = previous.get(record["unit_id"])
            if old and old["status"] in ("generated", "generation_failed", "test_failed"):
                # Resume sandbox/repair work without publishing a previous acceptance.
                for field in ("status", "test_code", "test_path", "attempts", "attempts_used",
                              "model", "prompt_version", "reason_code", "reason_detail",
                              "run_result", "eval_tag", "repair_closed"):
                    if field in old:
                        record[field] = old[field]
    if job.get("f4_candidates") is not None or "lite_units" in job:
        for record in records:
            identity = [job["job_id"], record["unit_id"], record["level"], record.get("group_id", "")]
            record["record_id"] = "t_" + test_sha256(str(identity))
    record_repo.create_many(records)
    return len(records)


def progress_from_records(counts, plan):
    total = sum(counts.values())
    by_status = dict(counts)
    by_status["skipped"] = by_status.get("skipped", 0) + len(plan.get("skipped") or [])
    return {"total": total, "done": total - counts.get(RecordStatus.PENDING, 0), "by_status": by_status}


def _analyses_for(unit, job, reader):
    """Stored analysis of the unit's file and of its callees' files, by path."""
    file_ids = {f["path"]: f["file_id"] for f in job["files"]}
    related = (unit.get("callees") or []) + (unit.get("member_unit_ids") or [])
    paths = {unit["file"]} | {split_unit_id(c)[0] for c in related}
    out = {}
    for path in paths:
        if path in file_ids:
            analysis = reader.analysis_of(file_ids[path])
            if analysis is not None:
                out[path] = analysis
    return out


def _planned_target(job, record):
    unit = next((unit for unit in job["plan"]["units"] if unit["id"] == record["unit_id"]), None)
    if "group_id" not in record or unit is None:
        return unit
    group = next((group for group in job["plan"].get("integration_groups", ())
                  if group["group_id"] == record["group_id"]), None)
    return {**unit, **group} if group else None


def _finish(job, repo, record_repo, *, stop_reason=None):
    stop_reason = stop_reason or (job.get("error") or {}).get("code")
    counts = record_repo.counts(job["job_id"])
    if not job.get("lite_raw_only") and (counts.get(RecordStatus.READY, 0) or counts.get(RecordStatus.GENERATED, 0) or any(record_repo.next_repairable(job['job_id'], level) for level in STRATEGIES)):
        # S3: generated tests are run next. A stop reason is kept on the job and shown at the end.
        repo.update(job["job_id"], {
            "progress": progress_from_records(counts, job["plan"]),
            "stage": JobStage.SANDBOX_RUN, "status": JobStatus.RUNNING,
            "error": {"code": stop_reason, "message": STOP_MESSAGES[stop_reason]} if stop_reason else job.get("error"),
        })
        return PassResult(done=True, handover=True)
    fields = {"progress": progress_from_records(counts, job["plan"]), "stage": JobStage.GENERATED}
    if stop_reason:
        fields.update(status=JobStatus.COMPLETED_WITH_ISSUES,
                      error={"code": stop_reason, "message": STOP_MESSAGES[stop_reason]})
    elif counts.get(RecordStatus.GENERATION_FAILED, 0):
        fields.update(status=JobStatus.COMPLETED_WITH_ISSUES, error=None)
    else:
        fields.update(status=JobStatus.COMPLETED, error=None)
    repo.update(job["job_id"], fields)
    return PassResult(done=True)


def block_for_quota(job, repo, record_repo, refusal):
    repo.update(job["job_id"], {
        "status": JobStatus.BLOCKED_QUOTA,
        "progress": progress_from_records(record_repo.counts(job["job_id"]), job["plan"]),
        "error": refusal.as_error(),
    })
    return PassResult(done=True)


def run_generation_pass(job_id, repo, record_repo, attempt_repo, reader, llm, now, *,
                        max_requests=20, strategy=None):
    job = repo.get(job_id)
    if job is None or job["status"] in JobStatus.FINAL:
        return PassResult(done=True)

    level = active_level(job, record_repo)
    record = record_repo.next_pending(job_id, level) if level and (job.get("error") or {}).get("code") != StopReason.MODEL_UNAVAILABLE else None
    if record is None:
        return _finish(job, repo, record_repo)

    strategy = strategy or STRATEGIES[record["level"]]()
    unit = _planned_target(job, record)
    adapter = adapter_for("python", record["file"])
    context = strategy.build_context(unit, _analyses_for(unit, job, reader), adapter) if unit else None

    if context is None:
        record_repo.transition(record["record_id"], RecordStatus.GENERATION_FAILED, Actor.GENERATE, {
            "reason_code": "no_code",
            "reason_detail": "the unit's stored details could not be found, so nothing was asked",
        })
    else:
        system, user = strategy.build_prompt(context, adapter)
        request_hash = strategy.request_hash(context)
        eval_tag = settings.TESTGEN_EVAL_TAG
        if "lite_freeze" in job:
            eval_tag = f"lite:{eval_tag}:{job['lite_freeze']['model']}"
        if eval_tag:
            request_hash = test_sha256(f"{request_hash}:{eval_tag}")
        common = dict(job_id=job_id, record_id=record["record_id"], unit_id=record["unit_id"],
                      level=level, purpose="generate", request_hash=request_hash,
                      prompt_version=strategy.prompt_version)
        if eval_tag:
            common["eval_tag"] = eval_tag

        earlier = attempt_repo.find_reusable(request_hash)
        if earlier is not None and validator.looks_cut_off(earlier.get("answer_text")):
            earlier = None          # that answer was cut off mid-file: it is worth asking again
        try:
            result = llm.request(jobs=repo, limit=max_requests, n=1, earlier=earlier,
                                 system=system, user=user, **common)
        except DispatchPending as exc:
            return PassResult(done=False, countdown=exc.countdown)
        except RequestLimit:
            repo.update(job_id, {"error": {"code": StopReason.REQUEST_LIMIT_REACHED,
                                          "message": STOP_MESSAGES[StopReason.REQUEST_LIMIT_REACHED]}})
            record_repo.update(record["record_id"], {"budget_blocked": True})
            return PassResult(done=False)
        except ModelUnavailable:
            if "lite_units" in job:
                repo.update(job_id, {"status": JobStatus.FAILED, "error": {"code": "model_unavailable"}})
                return PassResult(done=True)
            return _finish(job, repo, record_repo, stop_reason=StopReason.MODEL_UNAVAILABLE)
        except QuotaExceeded as exc:
            return block_for_quota(job, repo, record_repo, exc)
        except GatewayUnavailable:
            if "lite_units" in job:
                repo.update(job_id, {"status": JobStatus.FAILED, "error": {"code": "gateway_unavailable"}})
                return PassResult(done=True)
            return _finish(job, repo, record_repo, stop_reason=StopReason.ENVIRONMENT_ERROR)

        python_paths = [f["path"] for f in job["files"] if is_python(f.get("file_type"), f.get("path"))]
        checked = validator.validate(result.text, unit_id=record["unit_id"], level=level,
                                     allowed_roots=adapter.allowed_import_roots(python_paths), context=context)
        metrics = contract_metrics(checked.code, context) if checked.ok else {}
        attempt_repo.set_validation(result.attempt_id, {**checked.as_dict(), **metrics})

        fields = {"model": result.model, "prompt_version": strategy.prompt_version, "reused": result.reused}
        if eval_tag:
            fields["eval_tag"] = eval_tag
        if checked.ok:
            to_status = RecordStatus.GENERATED
            fields.update(
                reason_code=None, reason_detail=None,
                test_path=assembler.test_path(record["unit_id"], level, group_id=record.get("group_id")),
                test_code=assembler.assemble(checked.code, unit_id=record["unit_id"],
                                             level=level, body_hash=record.get("body_hash"), job_id=job_id),
            )
        else:
            to_status = RecordStatus.GENERATION_FAILED
            fields.update(reason_code=checked.reason_code, reason_detail=checked.reason_detail)
        fields["attempts"] = [{
            "n": 1, "purpose": "generate", "attempt_id": result.attempt_id, "run_id": None,
            "prompt_version": strategy.prompt_version,
            "input_tokens": result.prompt_tokens,
            **metrics,
            **({"eval_tag": eval_tag} if eval_tag else {}),
            "outcome": "written" if checked.ok else "invalid",
            "cause": None if checked.ok else checked.reason_code,
            "test_sha256": test_sha256(fields.get("test_code") or checked.code or result.text),
            "changed_assertions": [], "created_at": now,
        }]
        if not record_repo.publish(record["record_id"], to_status, Actor.GENERATE, fields):
            return PassResult(done=False)

    repo.update(job_id, {
        "status": JobStatus.RUNNING, "stage": JobStage.GENERATING,
        "progress": progress_from_records(record_repo.counts(job_id), job["plan"]),
    })
    return PassResult(done=False)
