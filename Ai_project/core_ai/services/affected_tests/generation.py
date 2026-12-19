"""Planner-derived generation candidates for the F4 run."""
from django.conf import settings


def generation_candidates(work_items, compatible, directly_changed):
    """Only direct changes generate candidates; reverse closure is for execution."""
    changed = set(directly_changed)
    present = set()
    for record in compatible:
        if record["level"] == "integration":
            present.add((record["entry_unit_id"], tuple(sorted(record["member_unit_ids"])), "integration"))
        else:
            present.add((record["unit_id"], (), record["level"]))
    planned, candidates, skips = [], [], []
    for item in work_items:
        unit, level = item["unit_id"], item["level"]
        members = tuple(sorted(item.get("member_unit_ids", ())))
        if level == "integration":
            if not changed.intersection(members):
                continue
        elif unit not in changed:
            continue
        planned.append(item)
        if (unit, members, level) in present:
            continue
        candidates.append(item)
        if level not in settings.F4_GENERATION_LEVELS:
            reason = "level_disabled"
        elif settings.F4_MODEL_REQUEST_LIMIT <= 0:
            reason = "request_limit_reached"
        else:
            reason = "quota_skipped"
        detail = {"reason_detail": "generation_disabled"} if reason == "quota_skipped" and not settings.F4_GENERATION_ENABLED else {}
        skips.append({**item, "reason": reason, **detail})
    return {"plan": planned, "candidates": candidates, "generated_records": [], "skipped_levels": skips}


def record_generation_outcome(generation, job):
    """Preserve the F1 stop cause for candidates still missing after execution."""
    error = job.get("error") or {}
    code = error.get("code")
    if code == "request_limit_reached":
        reason, detail = "request_limit_reached", "request_limit_reached"
    elif code == "quota_blocked" or job["status"] == "blocked_quota":
        reason, detail = "quota_skipped", "quota_blocked"
    elif code in ("environment_error", "model_unavailable"):
        reason, detail = "quota_skipped", code
    else:
        reason, detail = "quota_skipped", code or "generation_not_accepted"
    for item in generation["skipped_levels"]:
        if item["reason"] != "level_disabled":
            item["reason"] = reason
            item["reason_detail"] = detail
