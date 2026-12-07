from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from threading import Barrier
from unittest.mock import patch

import jwt
from django.db import IntegrityError, close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from .models import Notification, QUOTA_THRESHOLD, QuotaAlertReceipt


_URL = "/api/notifications/custom/"
_SECRET = "quota-delivery-test-secret"
_SIGNING_KEY = "upm-test-signing-key-with-at-least-32-bytes"


def event(day=date(2026, 12, 6), threshold=80):
    return {
        "notification_type": QUOTA_THRESHOLD, "user_id": 42, "scope_type": "role",
        "scope_value": "DEVELOPER", "window_date": day.isoformat(), "threshold": threshold,
        "resets_at_ms": ((day - date(1970, 1, 1)).days + 1) * 86_400_000,
    }


def send(payload=None):
    return APIClient().post(_URL, payload or event(), format="json", HTTP_X_QUOTA_SERVICE_TOKEN=_SECRET)


def user_client(owner):
    client = APIClient()
    token = jwt.encode({
        "user_id": owner, "token_type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
    }, _SIGNING_KEY, algorithm="HS256")
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@override_settings(QUOTA_NOTIFICATION_TOKEN=_SECRET, UPM_JWT_SIGNING_KEY=_SIGNING_KEY)
class QuotaNotificationTests(TestCase):
    def test_internal_auth_scope_and_atomic_rollback(self):
        response = APIClient().post(_URL, event(), format="json")
        self.assertEqual(response.status_code, 403)
        alias = APIClient().post("/api/notifications/create/", event(), format="json")
        self.assertEqual(alias.status_code, 403)
        self.assertEqual(send(dict(event(), user_id="service:documentation")).status_code, 400)
        self.assertEqual(send(dict(event(), scope_type="user", scope_value="43")).status_code, 400)
        self.assertEqual(send(dict(event(), resets_at_ms=0)).status_code, 400)
        with patch.object(Notification.objects, "create", side_effect=IntegrityError("notification write failed")):
            with self.assertRaises(IntegrityError):
                send()
        self.assertEqual(QuotaAlertReceipt.objects.count(), 0)
        self.assertEqual(Notification.objects.count(), 0)
        self.assertEqual(send().status_code, 201)

    def test_replay_dismissal_next_day_and_threshold_specific_receipts(self):
        created = send()
        self.assertEqual(created.status_code, 201, created.data)
        notification_id = created.data["notification_id"]
        replay = send()
        self.assertEqual((replay.status_code, replay.data), (200, {"duplicate": True, "notification_id": notification_id}))
        self.assertEqual(send(event(threshold=100)).status_code, 201)
        self.assertEqual(user_client(42).delete(f"/api/notifications/{notification_id}/delete/").status_code, 200)
        dismissed = send()
        self.assertEqual((dismissed.status_code, dismissed.data), (200, {"duplicate": True, "notification_id": None}))
        self.assertEqual(send(event(day=date(2026, 12, 7))).status_code, 201)
        self.assertEqual(QuotaAlertReceipt.objects.count(), 3)
        self.assertEqual(Notification.objects.count(), 2)

    def test_quota_alert_is_private_and_existing_email_filter_still_displays_it_to_owner(self):
        notification_id = send().data["notification_id"]
        legacy = Notification.objects.create(user_email="owner@example.com", title="Legacy", message="Legacy")
        detail = f"/api/notifications/{notification_id}/"
        def ids(client):
            return {row["id"] for row in client.get("/api/notifications/", {"user_email": "owner@example.com"}).data["results"]}

        for outsider in (APIClient(), user_client(43)):
            self.assertEqual(ids(outsider), {legacy.pk})
            self.assertEqual(outsider.get(detail).status_code, 404)
            self.assertEqual(outsider.patch(f"{detail}mark-read/", {}).status_code, 404)
            self.assertEqual(outsider.delete(f"{detail}delete/").status_code, 404)
            outsider.post("/api/notifications/mark-all-read/", {"user_email": "owner@example.com"})
            self.assertFalse(Notification.objects.get(pk=notification_id).is_read)
        owner = user_client(42)
        self.assertEqual(ids(owner), {legacy.pk, notification_id})
        self.assertEqual(owner.get(detail).status_code, 200)
        self.assertEqual(owner.patch(f"{detail}mark-read/", {}).status_code, 200)
        self.assertEqual(owner.post(f"{detail}resend/").status_code, 404)
        self.assertTrue(Notification.objects.get(pk=notification_id).is_read)


@override_settings(QUOTA_NOTIFICATION_TOKEN=_SECRET)
class ConcurrentQuotaNotificationTests(TransactionTestCase):
    def test_concurrent_delivery_creates_one_receipt_and_notification(self):
        if connection.vendor == "sqlite" and str(connection.settings_dict["NAME"]).startswith("file:memory"):
            self.skipTest("Use a file-backed SQLite test database to test concurrent writers")
        start = Barrier(2)

        def submit(_):
            close_old_connections()
            try:
                start.wait(timeout=5)
                return send().status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertEqual(sorted(workers.map(submit, range(2))), [200, 201])
        self.assertEqual(QuotaAlertReceipt.objects.count(), 1)
        self.assertEqual(Notification.objects.filter(notification_type=QUOTA_THRESHOLD).count(), 1)
