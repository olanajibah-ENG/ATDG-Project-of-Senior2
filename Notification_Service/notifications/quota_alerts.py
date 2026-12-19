from datetime import date
from hmac import compare_digest

import jwt
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import serializers, status
from rest_framework.response import Response

from .models import Notification, QUOTA_THRESHOLD, F4_AFFECTED_SUMMARY, QuotaAlertReceipt


def _owner_id(request):
    parts = request.headers.get("Authorization", "").split()
    if not settings.UPM_JWT_SIGNING_KEY or len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    try:
        claims = jwt.decode(
            parts[1], settings.UPM_JWT_SIGNING_KEY, algorithms=["HS256"], options={"require": ["exp"]},
        )
    except jwt.InvalidTokenError:
        return None
    owner = str(claims.get("user_id"))
    if claims.get("token_type") == "access" and owner.isascii() and owner.isdecimal():
        return owner
    return None


def visible_notifications(request, *, email=None):
    queryset = Notification.objects.all()
    protected_types = (QUOTA_THRESHOLD, F4_AFFECTED_SUMMARY)
    legacy = ~Q(notification_type__in=protected_types)
    if email is not None:
        legacy &= Q(user_email=email)
    owner = _owner_id(request)
    if owner is None:
        return queryset.filter(legacy)
    return queryset.filter(legacy | Q(notification_type__in=protected_types, user_id=owner))


class QuotaAlertSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    scope_type = serializers.ChoiceField(choices=("global", "role", "user"))
    scope_value = serializers.CharField(max_length=64, allow_blank=True)
    window_date = serializers.DateField()
    resets_at_ms = serializers.IntegerField(min_value=0)
    threshold = serializers.ChoiceField(choices=(80, 100))

    def validate(self, attrs):
        scope, value = attrs["scope_type"], attrs["scope_value"]
        if (scope == "global" and value) or (scope == "role" and not value) or (
            scope == "user" and value != str(attrs["user_id"])
        ):
            raise serializers.ValidationError({"scope_value": "Invalid quota policy scope."})
        reset_day = (attrs["window_date"] - date(1970, 1, 1)).days + 1
        if attrs["resets_at_ms"] != reset_day * 86_400_000:
            raise serializers.ValidationError({"resets_at_ms": "Expected the end of the UTC quota day."})
        return attrs


def create_quota_alert(request):
    secret = settings.QUOTA_NOTIFICATION_TOKEN
    supplied = request.headers.get("X-Quota-Service-Token", "")
    if not secret or not compare_digest(secret.encode(), supplied.encode()):
        return Response({"detail": "Quota service authentication required."}, status=status.HTTP_403_FORBIDDEN)
    serializer = QuotaAlertSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    event = serializer.validated_data.copy()
    reset_ms = event.pop("resets_at_ms")
    event["user_id"] = str(event["user_id"])
    threshold = event["threshold"]
    try:
        with transaction.atomic():
            receipt = QuotaAlertReceipt.objects.create(**event)
            receipt.notification = Notification.objects.create(
                user_id=event["user_id"], user_email="", notification_type=QUOTA_THRESHOLD,
                title=f"AI quota at {threshold}%",
                message=f"Your daily AI quota reached {threshold}%. It resets at midnight UTC.",
                status="SENT", action_url="/dashboard",
                extra_data={**event, "window_date": event["window_date"].isoformat(), "resets_at_ms": reset_ms},
            )
            receipt.save(update_fields=["notification"])
    except IntegrityError:
        receipt = QuotaAlertReceipt.objects.filter(**event).first()
        if receipt is None:
            raise
        return Response({"notification_id": receipt.notification_id, "duplicate": True})
    return Response({"notification_id": receipt.notification_id, "duplicate": False}, status=status.HTTP_201_CREATED)
