"""Manifest-backed F4 reads. No staged-only result is exposed."""
from datetime import datetime, timezone

from core_ai.api_errors import ApiError

from .publication import ControlClient, PublicationError, StagedPayloads


def manifest_items(project_id, **filters):
    try:
        return list(ControlClient().manifests(project_id, **filters))
    except PublicationError as exc:
        raise ApiError(503, "affected_control_unavailable", "Affected control is unavailable.") from exc


def committed_payloads(project_id, item):
    manifests = item.get("manifests", ())
    if not manifests:
        return []
    try:
        staging = StagedPayloads.from_settings()
        return [(manifest, staging.resolve_committed(item, manifest, project_id))
                for manifest in manifests]
    except PublicationError as exc:
        raise ApiError(503, "affected_payload_unavailable", "A committed affected payload is unavailable.") from exc


def coverage_points(project_id, **filters):
    points = []
    for item in manifest_items(project_id, include="coverage", **filters):
        for manifest, payload in committed_payloads(project_id, item):
            snapshot = payload.get("snapshot")
            if not snapshot or snapshot.get("snapshot_id") != manifest.get("snapshot_id") or snapshot.get("project_id") != project_id:
                raise ApiError(503, "affected_payload_unavailable", "A committed coverage payload is incomplete.")
            timestamp = datetime.fromisoformat(manifest["committed_at"].replace("Z", "+00:00"))
            points.append({**snapshot, "created_at": timestamp.astimezone(timezone.utc),
                           "line_pct": snapshot["totals"]["line_pct"], "branch_pct": snapshot["totals"]["branch_pct"],
                           "affected_run_id": item["run_id"], "publishing_attempt": item["attempt_number"]})
    return points
