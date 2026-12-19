"""Authenticated, durable F4 notification acceptance and delivery."""
import hashlib
import hmac
import json
import logging
import smtplib
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction, IntegrityError
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from notification_service.celery_app import app
from .models import Notification, F4NotificationReceipt, F4_AFFECTED_SUMMARY

logger = logging.getLogger(__name__)


class SummarySerializer(serializers.Serializer):
    idempotency_key = serializers.CharField(max_length=128)
    project_id = serializers.UUIDField()
    binding_id = serializers.UUIDField()
    affected_run_id = serializers.UUIDField(allow_null=True)
    user_id = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=("terminal", "scm_auth_failed"))
    recipient = serializers.EmailField()
    title = serializers.CharField(max_length=255)
    message = serializers.CharField(max_length=12000)


def _receipt_response(receipt, created):
    return Response({"receipt_id": receipt.pk, "idempotency_key": receipt.idempotency_key,
                     "delivery_status": receipt.delivery_status}, status=201 if created else 200)


def _enqueue(receipt_id):
    try:
        deliver_f4_summary.delay(receipt_id)
    except Exception:
        logger.exception("F4 notification queue unavailable; receipt %s remains pending", receipt_id)


@api_view(["POST"])
@permission_classes([AllowAny])
def accept_f4_summary(request):
    expected = settings.F4_NOTIFICATION_TOKEN
    supplied = request.headers.get("X-F4-Notification-Token", "")
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        return Response({"code": "invalid_service_credentials"}, status=401)
    serializer = SummarySerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"code": "invalid_request"}, status=400)
    data = dict(serializer.data)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    key = data["idempotency_key"]
    try:
        with transaction.atomic():
            receipt = F4NotificationReceipt.objects.create(idempotency_key=key, payload_digest=digest)
            notification = Notification.objects.create(
                user_id=str(data["user_id"]), user_email=data["recipient"], title=data["title"],
                message=data["message"], notification_type=F4_AFFECTED_SUMMARY,
                related_id=data["affected_run_id"] or data["binding_id"], related_type="affected_run",
                extra_data={"project_id": data["project_id"], "kind": data["kind"]},
            )
            receipt.notification = notification
            receipt.save(update_fields=["notification"])
            transaction.on_commit(lambda: _enqueue(receipt.pk))
        return _receipt_response(receipt, True)
    except IntegrityError:
        receipt = F4NotificationReceipt.objects.filter(idempotency_key=key).first()
        if receipt is None:
            return Response({"code": "notification_unavailable"}, status=503)
        if receipt.payload_digest != digest:
            return Response({"code": "notification_conflict"}, status=409)
        return _receipt_response(receipt, False)


@app.task(name="notifications.deliver_f4_summary")
def deliver_f4_summary(receipt_id):
    now = timezone.now()
    with transaction.atomic():
        # Conditional UPDATE also serializes claims on SQLite.
        claimed = F4NotificationReceipt.objects.filter(pk=receipt_id, delivery_status="pending").filter(
            Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now)
        ).update(delivery_status="sending", sending_started_at=now)
        if not claimed:
            return "duplicate"
        receipt = F4NotificationReceipt.objects.select_related("notification").get(pk=receipt_id)
        receipt.send_attempts += 1
        receipt.save(update_fields=["send_attempts"])
        notification = receipt.notification
        if notification is None:
            # A deleted user-visible notification never causes a fresh email.
            receipt.delivery_status = "failed"
            receipt.save(update_fields=["delivery_status"])
            return "failed"
    state = "sent"
    retry_at = None
    try:
        count = send_mail(notification.title, notification.message, settings.DEFAULT_FROM_EMAIL,
                          [notification.user_email], fail_silently=False)
        if count != 1:
            state = "failed"
    except smtplib.SMTPConnectError:
        state = "pending" if receipt.send_attempts < 3 else "failed"
        retry_at = timezone.now() + timedelta(seconds=60) if state == "pending" else None
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused):
        state = "failed"
    except Exception:
        # SMTP may already have accepted DATA. Preserve an inspectable outcome.
        logger.exception("F4 notification send acknowledgement ambiguous: %s", receipt_id)
        state = "ambiguous"

    with transaction.atomic():
        updated = F4NotificationReceipt.objects.filter(pk=receipt_id, delivery_status="sending",
                                                       sending_started_at=now).update(
            delivery_status=state, next_retry_at=retry_at)
        if updated:
            status = "SENT" if state == "sent" else "PENDING" if state == "pending" else "FAILED"
            Notification.objects.filter(pk=notification.pk).update(
                status=status, email_sent=state == "sent", sent_at=timezone.now() if state == "sent" else None)
    return state


@app.task(name="notifications.sweep_f4_summaries")
def sweep_f4_summaries():
    now = timezone.now()
    cutoff = now - timedelta(minutes=15)
    with transaction.atomic():
        expired = list(F4NotificationReceipt.objects.select_for_update().filter(
            delivery_status="sending", sending_started_at__lt=cutoff
        ).order_by("pk")[:100])
        F4NotificationReceipt.objects.filter(pk__in=[receipt.pk for receipt in expired]).update(
            delivery_status="ambiguous")
        Notification.objects.filter(pk__in=[receipt.notification_id for receipt in expired]).update(
            status="FAILED", email_sent=False, sent_at=None)
    pending = F4NotificationReceipt.objects.filter(delivery_status="pending").filter(
        Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now))
    for receipt_id in pending.values_list("pk", flat=True)[:100]:
        _enqueue(receipt_id)
