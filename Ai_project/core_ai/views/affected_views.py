"""Service-only F4 fixture handoff for the P1A vertical slice."""
from django.conf import settings
from pymongo.errors import DuplicateKeyError, PyMongoError
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from core_ai.mongo_utils import get_mongo_db
from core_ai.permissions import IsServiceToService
from core_ai.services.affected_tests.publication import ControlClient, PublicationError, canonical_digest
from core_ai.celery_tasks.affected_tasks import fixture_stage


class HandoffSerializer(serializers.Serializer):
    project_id = serializers.UUIDField()
    binding_id = serializers.UUIDField()
    run_id = serializers.UUIDField()
    tracked_ref = serializers.CharField(max_length=255)
    delivery_id = serializers.CharField(max_length=128)
    branch_sequence = serializers.IntegerField(min_value=1)
    attempt_number = serializers.IntegerField(min_value=1)
    head_commit = serializers.RegexField(r"^[a-f0-9]{40}$")
    head_version = serializers.IntegerField(min_value=1)
    billing_user_id = serializers.IntegerField(min_value=1)
    source_ready = serializers.BooleanField()
    analysis_ready = serializers.BooleanField()
    redispatch_id = serializers.CharField(max_length=128, required=False)
    change_metadata = serializers.DictField(required=False)


class AffectedHandoffView(APIView):
    authentication_classes = []
    permission_classes = [IsServiceToService]

    def post(self, request):
        serializer = HandoffSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"code": "invalid_request"}, status=400)
        data = dict(serializer.data)
        fixture = data["project_id"] == settings.F4_FIXTURE_PROJECT_ID and settings.F4_FIXTURE_RECORD_ID
        if (not fixture and not settings.F4_GENERAL_EXECUTION_ENABLED) or not data["source_ready"] or not data["analysis_ready"]:
            return Response({"code": "fixture_unavailable"}, status=503)
        try:
            items = list(ControlClient().manifests(data["project_id"], run_id=data["run_id"],
                                                   attempt_number=data["attempt_number"]))
        except PublicationError:
            return Response({"code": "control_unavailable"}, status=503)
        if not items:
            return Response({"code": "stale_attempt"}, status=409)
        item = items[0]
        if item["branch_sequence"] != data["branch_sequence"] or item["run_status"] == "cancelled":
            return Response({"code": "stale_branch_sequence"}, status=409)
        if any(item.get(key) != data[key] for key in ("binding_id", "head_commit", "head_version", "billing_user_id", "tracked_ref")):
            return Response({"code": "handoff_conflict"}, status=409)

        try:
            db = get_mongo_db()
            if db is None:
                return Response({"code": "control_unavailable"}, status=503)
            receipts = db["f4_handoff_receipts"]
            identity = f"{data['run_id']}:{data['attempt_number']}"
            # One immutable attempt identity, with separate redispatch receipts.
            immutable = {key: value for key, value in data.items() if key not in ("redispatch_id", "delivery_id", "change_metadata")}
            digest = canonical_digest(immutable)
            try:
                receipts.insert_one({"_id": identity, "digest": digest})
            except DuplicateKeyError:
                if receipts.find_one({"_id": identity})["digest"] != digest:
                    return Response({"code": "handoff_conflict"}, status=409)
            dispatch_key = f"{identity}:{data.get('redispatch_id', 'initial')}"
            dispatches = db["f4_handoff_dispatches"]
            accepted = dispatches.find_one({"_id": dispatch_key})
            if accepted is None and item["run_status"] == "running" and item["attempt_status"] == "running":
                fixture_stage.apply_async(args=[data], queue="test_sandbox")
                try:
                    dispatches.insert_one({"_id": dispatch_key})
                except DuplicateKeyError:
                    pass
        except PyMongoError:
            return Response({"code": "control_unavailable"}, status=503)
        except Exception:
            return Response({"code": "enqueue_unavailable"}, status=503)
        return Response({"affected_run_id": data["run_id"], "attempt_number": data["attempt_number"]}, status=202)


from core_ai.views.coverage_history_views import CoverageApiView
from core_ai.services.affected_tests.read_model import manifest_items, committed_payloads
from core_ai import api_errors


class AffectedRunsView(CoverageApiView):
    def get(self, request, project_id):
        self._require_membership(request, project_id)
        runs = {}
        for item in manifest_items(project_id):
            previous = runs.get(item["run_id"])
            if previous is None or item["attempt_number"] > previous["attempt_number"]:
                runs[item["run_id"]] = item
        return Response({"runs": sorted(runs.values(), key=lambda item: item.get("attempt_started_at", ""), reverse=True)})


class AffectedRunDetailView(CoverageApiView):
    def get(self, request, project_id, run_id):
        self._require_membership(request, project_id)
        items = manifest_items(project_id, run_id=run_id)
        if not items:
            raise api_errors.not_found("Affected run not found.")
        attempts = [{**item, "results": [payload for _, payload in committed_payloads(project_id, item)]}
                    for item in items]
        return Response({"run_id": run_id, "attempts": attempts})


class AffectedImpactView(CoverageApiView):
    def get(self, request, project_id):
        import re

        self._require_membership(request, project_id)
        filters = {}
        for field in ("base", "head"):
            value = request.query_params.get(field)
            if value is not None:
                if not re.fullmatch(r"[a-f0-9]{40}", value):
                    raise api_errors.validation_error("Impact requires full commit SHAs.")
                filters[field] = value
        items = manifest_items(project_id, **filters)
        for item in reversed(items):
            for _, payload in reversed(committed_payloads(project_id, item)):
                if payload.get("impact") is not None:
                    return Response({"run_id": item["run_id"], "attempt_number": item["attempt_number"],
                                     "impact": payload["impact"]})
        raise api_errors.not_found("Affected impact not found.")


class AffectedSummaryView(APIView):
    authentication_classes = []
    permission_classes = [IsServiceToService]

    def get(self, request):
        project_id = request.query_params.get("project_id")
        run_id = request.query_params.get("run_id")
        reference = request.query_params.get("summary_ref")
        if not project_id or not run_id or not reference:
            return Response({"code": "invalid_request"}, status=400)
        for item in manifest_items(project_id, run_id=run_id):
            for manifest, payload in committed_payloads(project_id, item):
                if manifest["payload_ref"] != reference:
                    continue
                history = payload.get("history") or []
                counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
                if history:
                    for row in history[-1]["outcomes"]:
                        for key in counts:
                            counts[key] += row.get(key, 0)
                else:
                    for case in payload.get("cases", []):
                        key = "errors" if case["outcome"] == "error" else case["outcome"]
                        counts[key] = counts.get(key, 0) + 1
                return Response({"counts": counts, "record_outcomes": payload.get("excluded_records", []),
                                 "generation_skips": (payload.get("generation") or {}).get("skipped_levels", []),
                                 "snapshot_id": manifest.get("snapshot_id"),
                                 "head_commit": item["head_commit"], "status": item["run_status"]})
        return Response({"code": "summary_not_found"}, status=404)

    def handle_exception(self, exc):
        if isinstance(exc, api_errors.ApiError):
            return api_errors.to_response(exc)
        return super().handle_exception(exc)
