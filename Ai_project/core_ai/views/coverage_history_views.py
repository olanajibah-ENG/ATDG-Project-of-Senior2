"""HTTP entry points for project coverage history."""

from datetime import datetime, timezone
from decimal import Decimal

from pymongo.errors import PyMongoError
from rest_framework import exceptions
from rest_framework.authentication import get_authorization_header
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core_ai import api_errors as errors
from core_ai.authentication import UpmJWTAuthentication
from core_ai.services.coverage_history.coverage_repository import CoverageRepository
from core_ai.services.upm_project_access import (
    MembershipUnavailable,
    ProjectMembershipVerifier,
    UpmProjectMembershipVerifier,
    get_project_access,
)


def get_membership_verifier() -> ProjectMembershipVerifier:
    return UpmProjectMembershipVerifier(get_project_access().status_of)


def _read_bound(params, name):
    value = params.get(name)
    if value is None:
        return None

    try:
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        bound = datetime.fromisoformat(value)
        if bound.utcoffset() is None:
            raise ValueError("Missing UTC offset")
        return bound.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise errors.validation_error(
            f"'{name}' must be an ISO 8601 date-time with a UTC offset."
        ) from exc


def _serialize_history_point(snapshot):
    timestamp = snapshot["created_at"]
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    point = {
        "snapshot_id": snapshot["snapshot_id"],
        "project_id": snapshot["project_id"],
        "version": snapshot["version_number"],
        "timestamp": timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "line_pct": snapshot.get("line_pct"),
        "branch_pct": snapshot.get("branch_pct"),
        "source": snapshot["source"],
        "partial": snapshot["partial"],
    }
    if snapshot.get("commit") is not None:
        point["commit"] = snapshot["commit"]
    for name in ("affected_run_id", "publishing_attempt", "provenance"):
        if name in snapshot:
            point[name] = snapshot[name]
    return point


def _coverage_delta(before, after, metric):
    baseline = before.get(metric)
    target = after.get(metric)
    if baseline is None or target is None:
        return None
    return float(Decimal(str(target)) - Decimal(str(baseline)))


def _compare_files(baseline, target):
    before = {entry["file"]: entry for entry in (baseline.get("files") or [])}
    after = {entry["file"]: entry for entry in (target.get("files") or [])}
    summary = dict.fromkeys(("improved", "regressed", "unchanged", "added", "removed"), 0)
    files = []

    for path in sorted(before.keys() | after.keys()):
        line_delta = branch_delta = None
        if path not in before:
            status = "added"
        elif path not in after:
            status = "removed"
        else:
            line_delta = _coverage_delta(before[path], after[path], "line_pct")
            branch_delta = _coverage_delta(before[path], after[path], "branch_pct")
            deciding_delta = line_delta or branch_delta or 0
            status = "unchanged"
            if deciding_delta > 0:
                status = "improved"
            elif deciding_delta < 0:
                status = "regressed"

        summary[status] += 1
        files.append({
            "path": path,
            "line_delta": line_delta,
            "branch_delta": branch_delta,
            "status": status,
            **({"before_provenance": before[path]["provenance"]}
               if path in before and "provenance" in before[path] else {}),
            **({"after_provenance": after[path]["provenance"]}
               if path in after and "provenance" in after[path] else {}),
        })

    return summary, files


class CoverageApiView(APIView):
    authentication_classes = [UpmJWTAuthentication]
    permission_classes = [IsAuthenticated]

    def handle_exception(self, exc):
        if isinstance(exc, errors.ApiError):
            return errors.to_response(exc)
        if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
            return errors.to_response(errors.unauthorized(str(exc.detail)))
        return super().handle_exception(exc)

    def _require_membership(self, request, project_id):
        # UpmJWTAuthentication validated the Bearer header before dispatch.
        token = get_authorization_header(request).split()[1].decode("utf-8")
        try:
            allowed = get_membership_verifier().verify(request.user, project_id, token)
        except MembershipUnavailable as exc:
            raise errors.service_unavailable("Could not verify project membership.") from exc
        if not allowed:
            raise errors.forbidden("You do not have access to this project.")


class CoverageHistoryView(CoverageApiView):
    def get(self, request, project_id):
        from_time = _read_bound(request.query_params, "from")
        to_time = _read_bound(request.query_params, "to")
        if from_time is not None and to_time is not None and from_time > to_time:
            raise errors.validation_error("'from' must be earlier than or equal to 'to'.")

        self._require_membership(request, project_id)

        # A supplied source is an exact filter. Unknown sources return an empty list.
        source = request.query_params.get("source")
        affected_unavailable = False
        try:
            repo = CoverageRepository.from_settings()
            try:
                history = repo.list_history(project_id, from_time=from_time, to_time=to_time, source=source)
            except errors.ApiError as exc:
                if source is not None or exc.code != "affected_control_unavailable":
                    raise
                history = repo.list_history(project_id, from_time=from_time, to_time=to_time, source="manual")
                affected_unavailable = True
        except PyMongoError as exc:
            raise errors.service_unavailable("Could not read the coverage database.") from exc

        points = [_serialize_history_point(snapshot) for snapshot in history]
        if request.query_params.get("include_availability") == "true":
            return Response({"points": points, "affected_unavailable": affected_unavailable})
        response = Response(points)
        if affected_unavailable:
            response["X-Affected-Unavailable"] = "true"
        return response


class CoverageSnapshotDetailView(CoverageApiView):
    def get(self, request, project_id, snapshot_id):
        self._require_membership(request, project_id)
        try:
            snapshot = CoverageRepository.from_settings().get_snapshot(project_id, snapshot_id)
        except PyMongoError as exc:
            raise errors.service_unavailable("Could not read the coverage database.") from exc
        if snapshot is None:
            raise errors.not_found("Coverage snapshot not found.")

        point = _serialize_history_point(snapshot)
        point["files"] = [
            {
                "path": entry["file"],
                "line_pct": entry.get("line_pct"),
                "branch_pct": entry.get("branch_pct"),
                **({"provenance": entry["provenance"]} if "provenance" in entry else {}),
            }
            for entry in (snapshot.get("files") or [])
        ]
        return Response(point)


class CoverageCompareView(CoverageApiView):
    def get(self, request, project_id):
        a = request.query_params.get("a", "").strip()
        b = request.query_params.get("b", "").strip()
        if not a or not b:
            raise errors.validation_error("Both 'a' and 'b' snapshot IDs are required.")

        self._require_membership(request, project_id)
        try:
            repo = CoverageRepository.from_settings()
            baseline = repo.get_snapshot(project_id, a)
            if baseline is None:
                raise errors.not_found("Coverage snapshot not found.")
            target = repo.get_snapshot(project_id, b)
        except PyMongoError as exc:
            raise errors.service_unavailable("Could not read the coverage database.") from exc
        if target is None:
            raise errors.not_found("Coverage snapshot not found.")

        summary, files = _compare_files(baseline, target)
        return Response({"a": a, "b": b, "summary": summary, "files": files})
