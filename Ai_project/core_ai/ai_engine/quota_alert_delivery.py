import logging
import os
import socket

import pymysql
import redis
import requests
from django.conf import settings

from .counters import QUOTA_ALERT_OUTBOX
from .errors import GatewayUnavailable
from .policies import MySQLPolicyRepository


logger = logging.getLogger(__name__)
_GROUP = "quota-notification"
_RETRY_SECONDS = (30, 60, 120)
_CLAIM_IDLE_MS = 30_000
_BATCH = 20


class QuotaAlertDelivery:
    def __init__(self, *, client=None, repository=None, post=None, stream=QUOTA_ALERT_OUTBOX):
        self._client = client if client is not None else redis.Redis.from_url(
            settings.QUOTA_POLICY_REDIS_URL, decode_responses=True,
            socket_connect_timeout=2, socket_timeout=2,
        )
        self._repository = repository if repository is not None else MySQLPolicyRepository()
        self._post = post if post is not None else requests.post
        self._stream = stream
        self._consumer = f"{socket.gethostname()}:{os.getpid()}"
        self._retry = f"{stream}:retry"
        self._dead = f"{stream}:failed"

    def run(self):
        token = settings.QUOTA_NOTIFICATION_TOKEN
        if not token:
            return 0
        try:
            self._client.xgroup_create(self._stream, _GROUP, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if not str(exc).startswith("BUSYGROUP"):
                raise
        cursor_key = f"{self._stream}:claim_cursor"
        cursor = self._client.get(cursor_key) or "0-0"
        claimed = self._client.xautoclaim(
            self._stream, _GROUP, self._consumer, _CLAIM_IDLE_MS, cursor, count=_BATCH,
        )
        self._client.set(cursor_key, claimed[0])
        messages = list(claimed[1])
        for _, entries in self._client.xreadgroup(_GROUP, self._consumer, {self._stream: ">"}, count=_BATCH):
            messages.extend(entries)
        return sum(self._deliver(event_id, event, token) for event_id, event in messages)

    def _deliver(self, event_id, event, token):
        retry = self._client.hget(self._retry, event_id)
        attempts, due = map(int, retry.split(":")) if retry else (0, 0)
        now, _ = self._client.time()
        if now < due:
            return 0
        owner = event.get("user_id", "")
        if not owner.isascii() or not owner.isdecimal() or not 0 < int(owner) < 2**63:
            self._complete(event_id, event, "invalid_owner")
            return 0
        try:
            if not self._repository.active_user_exists(owner):
                self._complete(event_id)
                return 0
            response = self._post(
                f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/notifications/custom/",
                json={**event, "notification_type": "QUOTA_THRESHOLD"},
                headers={"X-Quota-Service-Token": token},
                timeout=(2, 4), allow_redirects=False,
            )
        except (requests.RequestException, pymysql.MySQLError, GatewayUnavailable):
            return self._retry_later(event_id, event, attempts)
        if 200 <= response.status_code < 300:
            self._complete(event_id)
            return 1
        if response.status_code >= 500 or response.status_code in (408, 429):
            return self._retry_later(event_id, event, attempts)
        self._complete(event_id, event, f"http_{response.status_code}")
        return 0

    def _retry_later(self, event_id, event, attempts):
        if attempts >= len(_RETRY_SECONDS):
            self._complete(event_id, event, "retries_exhausted")
        else:
            now, _ = self._client.time()
            self._client.hset(self._retry, event_id, f"{attempts + 1}:{now + _RETRY_SECONDS[attempts]}")
        return 0

    def _complete(self, event_id, event=None, failure=None):
        with self._client.pipeline(transaction=True) as pipe:
            if failure is not None:
                logger.warning("Quota notification delivery failed for event %s (%s)", event_id, failure)
                pipe.xadd(self._dead, {**event, "event_id": event_id, "failure": failure})
            pipe.xack(self._stream, _GROUP, event_id)
            pipe.xdel(self._stream, event_id)
            pipe.hdel(self._retry, event_id)
            pipe.execute()
