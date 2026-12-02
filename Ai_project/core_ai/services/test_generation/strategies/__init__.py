"""Strategies available to the generation pipeline."""
from .edge import EdgeStrategy
from .unit import UnitStrategy

STRATEGIES = {UnitStrategy.level: UnitStrategy, EdgeStrategy.level: EdgeStrategy}


def active_level(job, records):
    """Derive the next executable tier from current records on every delivery."""
    job_id = job["job_id"]
    for level in STRATEGIES:
        if level not in job["levels"]:
            continue
        if (job.get("error") or {}).get("code") != "model_unavailable" and records.next_pending(job_id, level):
            return level
        if records.next_generated(job_id, level) or records.next_repairable(job_id, level):
            return level
    return None
