"""Service-authenticated F4 publication and read endpoints."""
import hmac

from django.conf import settings
from django.core import signing
from django.db import DatabaseError
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core_upm.models.affected import AffectedAttempt, PublicationManifest, ScmBinding, AffectedRun
from core_upm.services.affected_control import ControlConflict, claim_stage, commit_stage, effective_status, tombstone_staged_payload


class ScopeSerializer(serializers.Serializer):
    project_id = serializers.UUIDField()
    binding_id = serializers.UUIDField()
    run_id = serializers.UUIDField()
    branch_sequence = serializers.IntegerField(min_value=1)
    attempt_number = serializers.IntegerField(min_value=1)
    stage = serializers.CharField(max_length=64)
    batch_id = serializers.CharField(max_length=128)
    operation_key = serializers.RegexField(r"^[a-f0-9]{64}$")


class ClaimSerializer(ScopeSerializer):
    claim_request_id = serializers.CharField(max_length=128)


class OutcomeSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=("progress", "terminal"))
    status = serializers.CharField(max_length=32)
    reason = serializers.CharField(max_length=64, required=False)


class SnapshotIntentSerializer(serializers.Serializer):
    snapshot_id = serializers.CharField(max_length=255)
    version_number = serializers.IntegerField(min_value=1)
    commit = serializers.RegexField(r"^[a-f0-9]{40}$")
    source = serializers.ChoiceField(choices=("affected",))
    baseline_eligible = serializers.BooleanField()


class NotificationIntentSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=("terminal",))
    summary_ref = serializers.CharField(max_length=255)


class CommitSerializer(ScopeSerializer):
    claim_id = serializers.UUIDField()
    claim_generation = serializers.IntegerField(min_value=1)
    payload_ref = serializers.CharField(max_length=255)
    payload_digest = serializers.RegexField(r"^[a-f0-9]{64}$")
    outcome = OutcomeSerializer()
    snapshot_intent = SnapshotIntentSerializer(required=False)
    notification_intent = NotificationIntentSerializer(required=False)


class ManifestQuerySerializer(serializers.Serializer):
    project_id = serializers.UUIDField()
    run_id = serializers.UUIDField(required=False)
    attempt_number = serializers.IntegerField(min_value=1, required=False)
    snapshot_id = serializers.CharField(max_length=255, required=False)
    base = serializers.RegexField(r"^[a-f0-9]{40}$", required=False)
    head = serializers.RegexField(r"^[a-f0-9]{40}$", required=False)
    include = serializers.ChoiceField(choices=("runs", "coverage"), default="runs")
    cursor = serializers.CharField(max_length=4096, required=False)


def _error(code, status):
    return Response({"code": code, "message": code.replace("_", " ")}, status=status)


class ControlView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def dispatch(self, request, *args, **kwargs):
        expected = getattr(settings, "INTERNAL_SERVICE_KEY", "")
        actual = request.headers.get("X-Internal-Key", "")
        if not expected or not actual or not hmac.compare_digest(expected.encode(), actual.encode()):
            from django.http import JsonResponse
            return JsonResponse({"code": "invalid_service_credentials", "message": "Invalid service credentials"}, status=401)
        return super().dispatch(request, *args, **kwargs)

    def handle_exception(self, exc):
        if isinstance(exc, ControlConflict):
            status = {"invalid_request": 400, "project_access_denied": 403}.get(exc.code, 409)
            return _error(exc.code, status)
        if isinstance(exc, (ScmBinding.DoesNotExist, AffectedRun.DoesNotExist, AffectedAttempt.DoesNotExist)):
            return _error("control_not_found", 404)
        if isinstance(exc, DatabaseError):
            return _error("control_unavailable", 503)
        return super().handle_exception(exc)

    def _validated(self, serializer):
        if not serializer.is_valid():
            raise ControlConflict("invalid_request")
        return dict(serializer.data)


class ClaimsView(ControlView):
    def post(self, request):
        return Response(claim_stage(self._validated(ClaimSerializer(data=request.data))))


class CommitsView(ControlView):
    def post(self, request):
        return Response(commit_stage(self._validated(CommitSerializer(data=request.data))))


class ManifestsView(ControlView):
    page_size = 100

    def get(self, request):
        query = self._validated(ManifestQuerySerializer(data=request.query_params))
        cursor = query.pop("cursor", None)
        after = 0
        if cursor:
            try:
                decoded = signing.loads(cursor, salt="f4-manifest-cursor")
                if decoded["query"] != query:
                    raise ValueError
                after = decoded["after"]
            except (signing.BadSignature, KeyError, TypeError, ValueError):
                raise ControlConflict("invalid_request")

        attempts = AffectedAttempt.objects.filter(run__project_id=query["project_id"], pk__gt=after)
        for field, lookup in (("run_id", "run_id"), ("attempt_number", "number"),
                              ("base", "base_commit"), ("head", "run__head_commit")):
            if field in query:
                attempts = attempts.filter(**{lookup: query[field]})
        manifests = PublicationManifest.objects.filter(project_id=query["project_id"])
        if query["include"] == "coverage":
            manifests = manifests.filter(snapshot_id__isnull=False)
        if "snapshot_id" in query:
            manifests = manifests.filter(snapshot_id=query["snapshot_id"])
        if query["include"] == "coverage" or "snapshot_id" in query:
            attempts = attempts.filter(pk__in=manifests.values("operation__attempt_id"))

        rows = list(attempts.select_related("run", "run__binding").order_by("pk")[:self.page_size + 1])
        page = rows[:self.page_size]
        references = {}
        for manifest in manifests.filter(operation__attempt_id__in=[row.pk for row in page]).select_related("operation").order_by("committed_at", "pk"):
            references.setdefault(manifest.operation.attempt_id, []).append({
                "manifest_id": str(manifest.pk), "operation_key": manifest.operation.operation_key,
                "payload_ref": manifest.payload_ref, "payload_digest": manifest.payload_digest,
                "committed_at": manifest.committed_at, "snapshot_id": manifest.snapshot_id,
                "baseline_eligible": manifest.baseline_eligible, "outcome": manifest.outcome,
            })
        items = []
        for attempt in page:
            run = attempt.run
            status, reason = effective_status(run.binding, run, attempt)
            # Historical attempts must not turn the aggregate run into a superseded run.
            if attempt.number != run.current_attempt:
                status, reason = run.status, run.reason
            items.append({
                "run_id": str(run.pk), "run_status": status, "reason": reason,
                "binding_id": str(run.binding_id), "billing_user_id": run.binding.billing_user_id,
                "tracked_ref": run.binding.tracked_ref,
                "branch_sequence": attempt.branch_sequence, "attempt_number": attempt.number,
                "attempt_status": attempt.status, "attempt_reason": attempt.reason,
                "head_commit": run.head_commit, "head_version": attempt.head_version,
                "base_commit": attempt.base_commit or None, "base_version": attempt.base_version,
                "recovery_deadline": run.recovery_deadline,
                "run_created_at": run.created_at, "attempt_started_at": attempt.started_at,
                "manifests": references.get(attempt.pk, []),
            })
        next_cursor = None
        if len(rows) > self.page_size:
            next_cursor = signing.dumps({"query": query, "after": page[-1].pk}, salt="f4-manifest-cursor")
        return Response({"items": items, "next_cursor": next_cursor})


class TombstoneSerializer(serializers.Serializer):
    project_id = serializers.UUIDField()
    run_id = serializers.UUIDField()
    attempt_number = serializers.IntegerField(min_value=1)
    branch_sequence = serializers.IntegerField(min_value=1)
    payload_ref = serializers.CharField(max_length=255)
    payload_digest = serializers.RegexField(r"^[a-f0-9]{64}$")


class TombstonesView(ControlView):
    def post(self, request):
        return Response(tombstone_staged_payload(self._validated(TombstoneSerializer(data=request.data))))
