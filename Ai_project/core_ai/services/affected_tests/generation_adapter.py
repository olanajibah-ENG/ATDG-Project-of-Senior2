"""Optional F4 generation via the existing F1 planner, preflight and acceptance gate."""
from django.conf import settings

from core_ai.models.testgen import new_job
from core_ai.services.test_generation.repo import get_job_repo
from core_ai.services.test_generation.readers import get_reader
from core_ai.services.test_generation.statuses import JobStatus

from .publication import ControlClient, PublicationError, canonical_digest


class GenerationPending(Exception):
    pass


def generation_authorized(identity, client=None):
    client = client or ControlClient()
    try:
        items = list(client.manifests(identity["project_id"], run_id=identity["run_id"],
                                      attempt_number=identity["attempt_number"]))
    except PublicationError:
        return None
    return any(item["branch_sequence"] == identity["branch_sequence"] and item["run_status"] == "running"
               and item["attempt_status"] == "running" for item in items)


def _job_id(run_id, attempt_number=None):
    # Keep the original run-scoped ID for existing first-attempt jobs.
    key = run_id if attempt_number in (None, 1) else [run_id, attempt_number]
    return "job_f4_" + canonical_digest(key)[:16]


def _enqueue(job_id, enqueue):
    if enqueue is None:
        from core_ai.celery_tasks.testgen_tasks import enqueue_advance
        enqueue = enqueue_advance
    enqueue(job_id)


def ensure_generation(handoff, candidates, *, jobs=None, reader=None, enqueue=None):
    if not settings.F4_GENERATION_ENABLED or settings.F4_MODEL_REQUEST_LIMIT <= 0:
        return None
    enabled = [item for item in candidates if item["level"] in settings.F4_GENERATION_LEVELS]
    if not enabled:
        return None
    identity = {key: handoff[key] for key in ("project_id", "run_id", "attempt_number", "branch_sequence")}
    authority = generation_authorized(identity)
    if authority is not True:
        raise PublicationError("control_unavailable" if authority is None else "stale_attempt")
    jobs = jobs or get_job_repo()
    reader = reader or get_reader()
    attempt_number = handoff["attempt_number"]
    run_id = handoff["run_id"]
    limit = min(settings.F4_MODEL_REQUEST_LIMIT, settings.TESTGEN_MAX_REQUESTS_PER_JOB)
    previous = []
    # Earlier releases created a single F1 job under the run's ID. Preserve it,
    # then use a new F1 job for later attempts without reopening terminal F1 jobs.
    for number in range(1, attempt_number + 1):
        prior = jobs.get(_job_id(run_id, number))
        if not prior:
            continue
        prior_attempt = prior["f4_run_identity"]["attempt_number"]
        if prior_attempt == attempt_number:
            if prior["status"] in JobStatus.FINAL:
                return {**prior, "f4_generation_job_ids": [item["job_id"] for item in previous] + [prior["job_id"]]}
            if prior.get("stage") == "queued":
                _enqueue(prior["job_id"], enqueue)
            raise GenerationPending()
        if prior_attempt > attempt_number:
            raise PublicationError("stale_attempt")
        if prior["status"] not in JobStatus.FINAL:
            # The F1 worker checks the old attempt's authority and cancels it.
            # Wait for cancellation before allocating any of its remaining budget.
            _enqueue(prior["job_id"], enqueue)
            raise GenerationPending()
        previous.append(prior)
    if previous:
        first = previous[0]
        limit = min(limit, first.get("f4_run_request_limit", first["max_model_requests"]))
    consumed = sum(item.get("llm_requests", 0) for item in previous)
    remaining = max(0, limit - consumed)
    previous_ids = [item["job_id"] for item in previous]
    if remaining == 0:
        return {"job_id": None, "status": JobStatus.COMPLETED_WITH_ISSUES,
                "error": {"code": "request_limit_reached"}, "f4_generation_job_ids": previous_ids}
    version = handoff["head_version"]
    files = [{**entry, "status": "pending", "reason": None, "analysis_requests": 0}
             for entry in reader.files_of_version(handoff["project_id"], version)]
    job = new_job(user_id=handoff["billing_user_id"], project_id=handoff["project_id"], version_number=version,
                  paths=[], levels=list(settings.F4_GENERATION_LEVELS), files=files)
    job["job_id"] = _job_id(run_id, attempt_number)
    idempotency_key = f"f4:{run_id}" if attempt_number == 1 else f"f4:{run_id}:{attempt_number}"
    job.update(idempotency_key=idempotency_key, f4_run_identity=identity,
               f4_candidates=enabled, skip_snapshot=True,
               f4_run_request_limit=limit, max_model_requests=remaining)
    current, created = jobs.create_or_replay(job)
    if current["status"] in JobStatus.FINAL:
        return {**current, "f4_generation_job_ids": previous_ids + [current["job_id"]]}
    if created or current.get("stage") == "queued":
        _enqueue(current["job_id"], enqueue)
    raise GenerationPending()
