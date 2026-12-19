from unittest.mock import patch
from datetime import timedelta
from uuid import uuid4

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from .models import F4NotificationReceipt, Notification
from .f4_summaries import deliver_f4_summary, sweep_f4_summaries


@override_settings(F4_NOTIFICATION_TOKEN="fixture-summary-key")
class F4SummaryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.data = {"idempotency_key": "fixture-run", "project_id": str(uuid4()), "binding_id": str(uuid4()),
                     "affected_run_id": str(uuid4()), "user_id": 1, "kind": "terminal",
                     "recipient": "owner@example.invalid", "title": "Affected tests", "message": "One passed."}

    def submit(self, data=None, key="fixture-summary-key"):
        return self.client.post(reverse("f4-summary"), data or self.data, format="json",
                                HTTP_X_F4_NOTIFICATION_TOKEN=key)

    @patch("notifications.f4_summaries._enqueue")
    def test_receipt_idempotency_and_conflicting_digest(self, queue):
        self.assertEqual(self.submit(key="bad").status_code, 401)
        with self.captureOnCommitCallbacks(execute=True):
            created = self.submit()
            replay = self.submit()
        self.assertEqual(created.status_code, 201)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(created.json()["receipt_id"], replay.json()["receipt_id"])
        self.assertEqual(F4NotificationReceipt.objects.count(), 1)
        self.assertEqual(Notification.objects.count(), 1)
        queue.assert_called_once()
        self.assertEqual(self.submit({**self.data, "message": "Changed payload"}).status_code, 409)

    @patch("notifications.f4_summaries.send_mail", return_value=1)
    def test_send_claim_is_idempotent(self, mail):
        receipt = self.submit().json()["receipt_id"]
        self.assertEqual(deliver_f4_summary(receipt), "sent")
        self.assertEqual(deliver_f4_summary(receipt), "duplicate")
        mail.assert_called_once()
        self.assertEqual(F4NotificationReceipt.objects.get(pk=receipt).delivery_status, "sent")

    @patch("notifications.f4_summaries.send_mail", side_effect=TimeoutError("lost acknowledgement"))
    def test_ambiguous_send_has_no_blind_retry(self, mail):
        receipt = self.submit().json()["receipt_id"]
        self.assertEqual(deliver_f4_summary(receipt), "ambiguous")
        self.assertEqual(deliver_f4_summary(receipt), "duplicate")
        mail.assert_called_once()
        self.assertEqual(self.submit().json()["delivery_status"], "ambiguous")

    @patch("notifications.f4_summaries._enqueue")
    def test_sweep_settles_interrupted_send_and_visible_status(self, enqueue):
        receipt_id = self.submit().json()["receipt_id"]
        F4NotificationReceipt.objects.filter(pk=receipt_id).update(
            delivery_status="sending", sending_started_at=timezone.now() - timedelta(minutes=16)
        )
        sweep_f4_summaries()
        receipt = F4NotificationReceipt.objects.get(pk=receipt_id)
        self.assertEqual(receipt.delivery_status, "ambiguous")
        self.assertEqual(receipt.notification.status, "FAILED")
        self.assertFalse(receipt.notification.email_sent)
        self.assertEqual(deliver_f4_summary(receipt_id), "duplicate")
        enqueue.assert_not_called()

    def test_public_custom_route_cannot_create_f4_summary(self):
        response = self.client.post(reverse("custom-notification"), {
            "notification_type": "F4_AFFECTED_SUMMARY", "user_email": "owner@example.invalid",
            "title": "Forged summary", "message": "Forbidden",
        }, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Notification.objects.count(), 0)
