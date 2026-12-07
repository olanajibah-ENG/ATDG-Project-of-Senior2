from django.db import IntegrityError
from django.http import Http404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from core_upm.models import QuotaAudit, QuotaPolicy
from core_upm.permissions import IsAdminRole
from core_upm.quota_policies import create_policy, disable_policy, update_policy
from core_upm.serializers.quota_serializer import (
    QuotaAuditSerializer, QuotaLimitsSerializer, QuotaPolicyCreateSerializer, QuotaPolicySerializer,
)


class QuotaPolicyListView(APIView):
    permission_classes = (IsAdminRole,)

    def get(self, request):
        policies = QuotaPolicy.objects.order_by("id")
        history = QuotaAudit.objects.order_by("-id")
        return Response({
            "policies": QuotaPolicySerializer(policies, many=True).data,
            "audit": QuotaAuditSerializer(history, many=True).data,
        })

    def post(self, request):
        serializer = QuotaPolicyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        try:
            policy = create_policy(actor_id=request.user.pk, **values)
        except IntegrityError:
            if not QuotaPolicy.objects.filter(
                scope_type=values["scope_type"], scope_value=values.get("scope_value") or "",
                window_type="day",
            ).exists():
                raise
            return Response({"detail": "A daily policy already exists for this scope."},
                            status=status.HTTP_409_CONFLICT)
        return Response(QuotaPolicySerializer(policy).data, status=status.HTTP_201_CREATED)


class QuotaPolicyDetailView(APIView):
    permission_classes = (IsAdminRole,)

    def put(self, request, policy_id):
        serializer = QuotaLimitsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            policy = update_policy(policy_id, actor_id=request.user.pk, **serializer.validated_data)
        except QuotaPolicy.DoesNotExist as exc:
            raise Http404 from exc
        return Response(QuotaPolicySerializer(policy).data)

    def delete(self, request, policy_id):
        try:
            disable_policy(policy_id, actor_id=request.user.pk)
        except QuotaPolicy.DoesNotExist as exc:
            raise Http404 from exc
        return Response(status=status.HTTP_204_NO_CONTENT)
