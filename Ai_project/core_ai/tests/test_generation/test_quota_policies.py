import json
import sqlite3
from contextlib import contextmanager
from unittest.mock import Mock

import pytest
import redis

from core_ai.ai_engine.errors import GatewayUnavailable
from core_ai.ai_engine.policies import EffectivePolicyResolver, GENERATION_KEY, MySQLPolicyRepository


def test_lookup_uses_one_policy_and_service_only_uses_global():
    database = sqlite3.connect(":memory:")
    database.row_factory = lambda cursor, row: dict(zip((item[0] for item in cursor.description), row))
    with database:
        database.executescript("""
            CREATE TABLE quota_policy (id, scope_type, scope_value, max_requests,
                max_input_tokens, max_output_tokens, active, window_type);
            CREATE TABLE core_upm_userprofile (user_id INTEGER, role_id INTEGER);
            CREATE TABLE core_upm_role (role_id INTEGER, role_type);
            INSERT INTO core_upm_userprofile VALUES (42, 1);
            INSERT INTO core_upm_role VALUES (1, 'DEVELOPER');
            INSERT INTO quota_policy VALUES
                (1, 'global', '', 50, 500, 100, 1, 'day'),
                (2, 'role', 'DEVELOPER', 20, 200, 50, 1, 'day'),
                (3, 'user', '42', 10, NULL, NULL, 1, 'day'),
                (4, 'user', 'service:documentation', 1, 1, 1, 1, 'day');
        """)

        class Connection:
            @contextmanager
            def cursor(self):
                cursor = database.cursor()
                yield cursor_adapter(cursor)
                cursor.close()

        def cursor_adapter(cursor):
            return Mock(
                execute=lambda query, params=(): cursor.execute(query.replace("%s", "?"), params),
                fetchone=cursor.fetchone,
            )

        @contextmanager
        def connect():
            yield Connection()

        repository = MySQLPolicyRepository(connect=connect)
        policy = repository.lookup("42")
        assert policy["id"] == 3
        assert policy["max_input_tokens"] is None and policy["max_output_tokens"] is None
        database.execute("UPDATE quota_policy SET active = 0 WHERE id = 3")
        assert repository.lookup("42")["id"] == 2
        assert repository.lookup("service:documentation")["id"] == 1
        database.execute("UPDATE quota_policy SET active = 0 WHERE id = 1")
        assert repository.lookup("service:documentation") is None
    database.close()


class Cache:
    def __init__(self):
        self.values = {}
        self.ttls = {}
        self.now = 0

    def get(self, key):
        deadline = self.ttls.get(key)
        if deadline is not None and self.now >= deadline:
            return None
        return self.values.get(key)

    def set(self, key, value, *, nx=False, ex=None):
        if not nx or key not in self.values:
            self.values[key] = value
            self.ttls[key] = self.now + ex if ex is not None else None


@pytest.mark.parametrize("old_policy", [None, {"id": 1}])
def test_rotating_generation_invalidates_hits_and_cached_misses(old_policy):
    cache = Cache()
    repository = Mock()
    repository.lookup.return_value = old_policy
    resolver = EffectivePolicyResolver(repository, cache)
    assert resolver.resolve("42") == old_policy
    assert resolver.resolve("42") == old_policy
    repository.lookup.assert_called_once_with("42")
    assert cache.ttls[f"quota:policies:{cache.get(GENERATION_KEY)}:42"] == 60
    cache.set(GENERATION_KEY, "after-commit")
    repository.lookup.return_value = {"id": 2}
    assert resolver.resolve("42") == {"id": 2}


def test_in_flight_fill_cannot_repopulate_new_generation():
    cache = Cache()
    cache.set(GENERATION_KEY, "before")
    repository = Mock()
    resolver = EffectivePolicyResolver(repository, cache)

    def lookup(_):
        cache.set(GENERATION_KEY, "after")
        return {"id": 1}

    repository.lookup.side_effect = lookup
    assert resolver.resolve("42") == {"id": 1}
    assert json.loads(cache.get("quota:policies:before:42")) == {"id": 1}
    assert cache.get("quota:policies:after:42") is None
    repository.lookup.side_effect = None
    repository.lookup.return_value = {"id": 2}
    assert resolver.resolve("42") == {"id": 2}


def test_ttl_refreshes_when_invalidation_is_missed():
    cache = Cache()
    repository = Mock()
    repository.lookup.side_effect = [None, {"id": 1}]
    resolver = EffectivePolicyResolver(repository, cache)
    assert resolver.resolve("42") is None
    cache.now = 59
    assert resolver.resolve("42") is None
    cache.now = 60
    assert resolver.resolve("42") == {"id": 1}
    assert repository.lookup.call_count == 2


def test_redis_error_is_gateway_unavailable():
    cache = Mock()
    cache.get.side_effect = redis.ConnectionError("unavailable")
    repository = Mock()
    with pytest.raises(GatewayUnavailable):
        EffectivePolicyResolver(repository, cache).resolve("42")
    repository.lookup.assert_not_called()
