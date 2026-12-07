"""Finalize a job after its cancellation cutoff has committed."""

from .statuses import JobStatus, RecordStatus


def finish(job_id, jobs, records):
    job = jobs.get(job_id)
    if not job or not job.get("cancel_requested_at") or job["status"] in JobStatus.FINAL:
        return
    jobs.drain_publication(job)
    records.cancel_unfinished(job_id)
    counts = records.counts(job_id)
    counts.setdefault(RecordStatus.CANCELLED, 0)
    done = sum(counts.values())
    prior = job.get("progress") or {}
    total = prior.get("total", (job.get("plan") or {}).get("work_items_count", done))
    counts[RecordStatus.SKIPPED] += len((job.get("plan") or {}).get("skipped") or [])
    jobs.finish_cancellation(job_id, {**prior, "total": total, "done": done, "by_status": counts})
