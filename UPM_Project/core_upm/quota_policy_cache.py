import logging
from uuid import uuid4

import redis
from django.conf import settings


logger = logging.getLogger(__name__)
GENERATION_KEY = "quota:policies:generation"


def invalidate_effective_policies():
    try:
        cache = redis.Redis.from_url(
            settings.QUOTA_POLICY_REDIS_URL, socket_connect_timeout=2, socket_timeout=2,
        )
        cache.set(GENERATION_KEY, uuid4().hex)
    except redis.RedisError:
        logger.exception("Quota policy cache invalidation failed")
