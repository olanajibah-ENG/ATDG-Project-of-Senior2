"""Resolve one effective policy through the shared, generation-scoped cache."""

import json
from uuid import uuid4

import pymysql
import redis
from django.conf import settings

from .errors import GatewayUnavailable


GENERATION_KEY = "quota:policies:generation"
CACHE_TTL_SECONDS = 60


class MySQLPolicyRepository:
    def __init__(self, connect=None):
        self._connect = connect if connect is not None else self._connect_readonly

    @staticmethod
    def _connect_readonly():
        config = settings.QUOTA_POLICY_DB
        if not config["user"] or not config["password"]:
            raise GatewayUnavailable("Quota policy reader credentials are missing")
        return pymysql.connect(
            **config, connect_timeout=3, read_timeout=3, write_timeout=3, autocommit=True,
            cursorclass=pymysql.cursors.DictCursor,
        )

    def lookup(self, owner_id):
        with self._connect() as connection, connection.cursor() as cursor:
            if owner_id.startswith("service:"):
                cursor.execute("""
                    SELECT id, scope_type, scope_value, max_requests, max_input_tokens, max_output_tokens
                    FROM quota_policy
                    WHERE active = TRUE AND window_type = 'day' AND scope_type = 'global'
                """)
            else:
                cursor.execute("""
                    SELECT id, scope_type, scope_value, max_requests, max_input_tokens, max_output_tokens
                    FROM quota_policy
                    WHERE active = TRUE AND window_type = 'day' AND (
                        (scope_type = 'user' AND scope_value = %s)
                        OR (scope_type = 'role' AND scope_value = (
                            SELECT COALESCE(role.role_type, 'DEVELOPER')
                            FROM core_upm_userprofile AS profile
                            LEFT JOIN core_upm_role AS role ON role.role_id = profile.role_id
                            WHERE profile.user_id = %s
                        ))
                        OR scope_type = 'global'
                    )
                    ORDER BY CASE scope_type WHEN 'user' THEN 1 WHEN 'role' THEN 2 ELSE 3 END
                    LIMIT 1
                """, (owner_id, int(owner_id)))
            return cursor.fetchone()

    def active_user_exists(self, owner_id):
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT id FROM auth_user WHERE id = %s AND is_active = TRUE", (int(owner_id),))
            return cursor.fetchone() is not None


class EffectivePolicyResolver:
    def __init__(self, repository=None, cache=None):
        self._repository = repository if repository is not None else MySQLPolicyRepository()
        self._cache = cache if cache is not None else redis.Redis.from_url(
            settings.QUOTA_POLICY_REDIS_URL, decode_responses=True,
            socket_connect_timeout=2, socket_timeout=2,
        )

    def resolve(self, owner_id):
        owner_id = str(owner_id)
        if not owner_id.startswith("service:") and not (owner_id.isascii() and owner_id.isdecimal()):
            raise GatewayUnavailable("Invalid quota owner identity")
        try:
            generation = self._cache.get(GENERATION_KEY)
            if generation is None:
                self._cache.set(GENERATION_KEY, uuid4().hex, nx=True)
                generation = self._cache.get(GENERATION_KEY)
                if generation is None:
                    raise GatewayUnavailable("Quota policy cache generation unavailable")
            key = f"quota:policies:{generation}:{owner_id}"
            cached = self._cache.get(key)
            if cached is not None:
                return json.loads(cached)
            policy = self._repository.lookup(owner_id)
            # A concurrent invalidation rotates the namespace. This fill can only
            # write under the generation read before the database lookup.
            self._cache.set(key, json.dumps(policy), ex=CACHE_TTL_SECONDS)
            return policy
        except (redis.RedisError, pymysql.MySQLError, ValueError) as exc:
            raise GatewayUnavailable("Quota policy lookup unavailable") from exc
