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
    version = handoff["head_version"]
    files = [{**entry, "status": "pending", "reason": None, "analysis_requests": 0}
             for entry in reader.files_of_version(handoff["project_id"], version)]
    job = new_job(user_id=handoff["billing_user_id"], project_id=handoff["project_id"], version_number=version,
                  paths=[], levels=list(settings.F4_GENERATION_LEVELS), files=files)
    # One internal F1 job per immutable F4 run shares the model limit over all retries.
    job["job_id"] = "job_f4_" + canonical_digest(handoff["run_id"])[:16]
    job.update(idempotency_key=f"f4:{handoff['run_id']}", f4_run_identity=identity,
               f4_candidates=enabled, skip_snapshot=True,
               max_model_requests=min(settings.F4_MODEL_REQUEST_LIMIT, settings.TESTGEN_MAX_REQUESTS_PER_JOB))
    current, created = jobs.create_or_replay(job)
    if current["status"] in JobStatus.FINAL:
        return current
    if created or current.get("stage") == "queued":
        if enqueue is None:
            from core_ai.celery_tasks.testgen_tasks import enqueue_advance
            enqueue = enqueue_advance
        enqueue(current["job_id"])
    raise GenerationPending()
