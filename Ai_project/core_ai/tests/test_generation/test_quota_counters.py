import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import pytest
import redis
from django.test import override_settings

from core_ai.ai_engine import llm_client
from core_ai.ai_engine.counters import QuotaCounters
from core_ai.ai_engine.errors import QuotaExceeded
from core_ai.ai_engine.gateway import LLMGateway


REAL_CALL = llm_client.LLMClient.call_model_ex


@pytest.fixture
def redis_quota():
    url = os.environ.get("TEST_QUOTA_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_QUOTA_REDIS_URL to run Lua tests against Redis")
    client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=3)
    prefix = f"test:quota:admission:{uuid4().hex}"
    try:
        yield client, QuotaCounters(client, key_prefix=prefix), prefix
    finally:
        keys = list(client.scan_iter(f"{prefix}:*"))
        if keys:
            client.unlink(*keys)
        client.close()


def reserve(counters, owner_id="42", *, requests=1, input_limit=10, output_limit=10, input_tokens=5):
    return counters.reserve(
        owner_id=owner_id,
        policy={"max_requests": requests, "max_input_tokens": input_limit, "max_output_tokens": output_limit},
        estimate_input_tokens=input_tokens,
        max_output_tokens=3,
    )


def usage(client, key):
    fields = ("requests", "input_tokens", "output_tokens")
    return dict(zip(fields, client.hmget(key, fields)))


def snapshot(client, prefix):
    return {key: client.dump(key) for key in client.scan_iter(f"{prefix}:*")}


def test_only_one_parallel_attempt_can_reserve_last_request(redis_quota):
    client, counters, prefix = redis_quota
    barrier = Barrier(2)

    def compete():
        barrier.wait(timeout=3)
        try:
            return reserve(counters)
        except QuotaExceeded:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: compete(), range(2)))

    winner, = [reservation for reservation in results if reservation is not None]
    assert usage(client, winner.counter_key) == {"requests": "1", "input_tokens": "5", "output_tokens": "3"}
    assert client.hget(winner.key, "state") == "pending"
    assert client.hget(winner.key, "window_date") == winner.window_date
    assert client.zrange(f"{prefix}:recovery", 0, -1) == [winner.key]
    other = reserve(counters, owner_id="43")
    assert other.counter_key != winner.counter_key
    assert usage(client, other.counter_key) == usage(client, winner.counter_key)


@pytest.mark.parametrize(("limit", "dimension"), [
    ("requests", "requests"),
    ("input_limit", "input_tokens"),
    ("output_limit", "output_tokens"),
])
def test_rejected_dimension_does_not_change_any_state(redis_quota, limit, dimension):
    client, counters, prefix = redis_quota
    for initial_state in (False, True):
        if initial_state:
            reserve(counters)
        before = snapshot(client, prefix)
        limits = {"requests": 10, "input_limit": 100, "output_limit": 100, limit: 0}
        with pytest.raises(QuotaExceeded, match=dimension):
            reserve(counters, **limits)
        assert snapshot(client, prefix) == before


def test_token_comparison_is_exact_above_lua_number_precision(redis_quota):
    client, counters, prefix = redis_quota
    limit = 2**63 - 1
    reservation = reserve(counters, requests=None, input_limit=limit, input_tokens=limit)
    assert client.hget(reservation.counter_key, "input_tokens") == str(limit)
    before = snapshot(client, prefix)
    with pytest.raises(QuotaExceeded, match="input_tokens"):
        reserve(counters, requests=None, input_limit=limit, input_tokens=1)
    assert snapshot(client, prefix) == before


@pytest.mark.parametrize(("actual_input", "actual_output", "expected_input", "expected_output"), [
    (3212, 341, 3212, 341),
    (3600, 1400, 3600, 1400),
    (None, 0, 3400, 0),
    (0, None, 0, 1200),
    (None, None, 3400, 1200),
])
def test_settlement_charges_actual_usage_and_retains_missing_dimensions(
    redis_quota, actual_input, actual_output, expected_input, expected_output,
):
    client, counters, prefix = redis_quota
    reservation = counters.reserve(
        owner_id="42", policy={"max_requests": 1, "max_input_tokens": 3400, "max_output_tokens": 1200},
        estimate_input_tokens=3400, max_output_tokens=1200,
    )
    assert counters.settle(reservation, input_tokens=actual_input, output_tokens=actual_output)
    assert usage(client, reservation.counter_key) == {
        "requests": "1", "input_tokens": str(expected_input), "output_tokens": str(expected_output),
    }
    assert client.hget(reservation.key, "state") == "settled"
    assert client.zscore(f"{prefix}:recovery", reservation.key) is None
    before = snapshot(client, prefix)
    assert not counters.settle(reservation, input_tokens=100, output_tokens=100)
    assert not counters.refund(reservation)
    assert not counters.expire(reservation)
    assert snapshot(client, prefix) == before


def test_refund_returns_all_dimensions_without_touching_other_reservations(redis_quota):
    client, counters, prefix = redis_quota
    refunded = reserve(counters, requests=2)
    pending = reserve(counters, requests=2)
    assert counters.refund(refunded)
    assert usage(client, refunded.counter_key) == {
        "requests": "1", "input_tokens": "5", "output_tokens": "3",
    }
    assert client.hget(refunded.key, "state") == "refunded"
    assert client.zrange(f"{prefix}:recovery", 0, -1) == [pending.key]
    assert not counters.refund(refunded)
    assert not counters.settle(refunded, input_tokens=7, output_tokens=9)
    assert not counters.expire(refunded)
    assert reserve(counters, requests=2).counter_key == pending.counter_key


def test_expire_requires_deadline_and_never_recreates_missing_counters(redis_quota):
    client, counters, prefix = redis_quota
    reservation = reserve(counters)
    assert not counters.expire(reservation)
    assert client.hget(reservation.key, "state") == "pending"
    client.hset(reservation.key, "deadline_ms", 0)
    client.unlink(reservation.counter_key)
    assert counters.expire(reservation)
    assert not client.exists(reservation.counter_key)
    assert client.hget(reservation.key, "state") == "expired"
    assert client.zscore(f"{prefix}:recovery", reservation.key) is None
    assert not counters.expire(reservation)


def test_settle_and_expire_race_has_one_winner(redis_quota):
    client, counters, prefix = redis_quota
    for _ in range(5):
        reservation = reserve(counters, requests=None, input_limit=None, output_limit=None)
        before = {field: int(count) for field, count in usage(client, reservation.counter_key).items()}
        client.hset(reservation.key, "deadline_ms", 0)
        barrier = Barrier(2)

        def compete(operation):
            barrier.wait(timeout=3)
            return operation(reservation)

        with ThreadPoolExecutor(max_workers=2) as pool:
            settled = pool.submit(compete, lambda item: counters.settle(item, input_tokens=4, output_tokens=2))
            expired = pool.submit(compete, counters.expire)
            outcomes = (settled.result(), expired.result())

        assert sum(outcomes) == 1
        assert client.hget(reservation.key, "state") == ("settled" if outcomes[0] else "expired")
        assert client.zscore(f"{prefix}:recovery", reservation.key) is None
        after = {field: int(count) for field, count in usage(client, reservation.counter_key).items()}
        assert after == {
            "requests": before["requests"] - (0 if outcomes[0] else 1),
            "input_tokens": before["input_tokens"] - (1 if outcomes[0] else 5),
            "output_tokens": before["output_tokens"] - (1 if outcomes[0] else 3),
        }


def make_due(client, prefix, reservation):
    client.hset(reservation.key, "deadline_ms", 0)
    client.zadd(f"{prefix}:recovery", {reservation.key: 0})


def test_sweeper_recovers_abandoned_reservations_only(redis_quota):
    client, counters, prefix = redis_quota
    abandoned = reserve(counters, requests=3)
    still_running = reserve(counters, requests=3)
    settled = reserve(counters, requests=3, input_limit=15)
    missing_window = reserve(counters, owner_id="43")
    assert counters.settle(settled, input_tokens=2, output_tokens=0)
    make_due(client, prefix, abandoned)
    make_due(client, prefix, missing_window)
    client.unlink(missing_window.counter_key)

    assert counters.sweep_expired(batch_size=1) == 1
    assert counters.sweep_expired() == 1
    assert counters.sweep_expired() == 0
    assert usage(client, abandoned.counter_key) == {
        "requests": "2", "input_tokens": "7", "output_tokens": "3",
    }
    assert client.hget(abandoned.key, "state") == client.hget(missing_window.key, "state") == "expired"
    assert not client.exists(missing_window.counter_key)
    assert client.hget(settled.key, "state") == "settled"
    assert client.hget(still_running.key, "state") == "pending"
    assert client.zrange(f"{prefix}:recovery", 0, -1) == [still_running.key]


def test_concurrent_sweepers_refund_only_once(redis_quota):
    client, counters, prefix = redis_quota
    reservation = reserve(counters)
    make_due(client, prefix, reservation)
    barrier = Barrier(2)

    def sweep(_):
        barrier.wait(timeout=3)
        return counters.sweep_expired()

    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(sweep, range(2)))

    assert sorted(counts) == [0, 1]
    assert usage(client, reservation.counter_key) == {"requests": "0", "input_tokens": "0", "output_tokens": "0"}
    assert client.hget(reservation.key, "state") == "expired"
    assert not client.zcard(f"{prefix}:recovery")


def test_recovery_is_scheduled_only_by_workers_consuming_default_queue():
    from core_ai.celery_tasks.quota_tasks import (
        deliver_quota_alerts, schedule_quota_recovery, sweep_expired_quota_reservations,
    )

    timer = Mock()
    sender = SimpleNamespace(
        app=SimpleNamespace(conf=SimpleNamespace(task_default_queue="celery")),
        task_consumer=SimpleNamespace(queues=[SimpleNamespace(name="test_sandbox")]),
        timer=timer,
    )
    schedule_quota_recovery(sender)
    timer.call_repeatedly.assert_not_called()
    sender.task_consumer.queues.append(SimpleNamespace(name="celery"))
    schedule_quota_recovery(sender)
    assert timer.call_repeatedly.call_args_list == [
        call(30, task.apply_async, kwargs={"queue": "celery", "expires": 30})
        for task in (sweep_expired_quota_reservations, deliver_quota_alerts)
    ]


class FrozenRedisClock:
    """Run the real scripts on Redis with TIME supplied by the test."""

    def __init__(self, client, now):
        self.client = client
        self.now = now

    def time(self):
        return int(self.now.timestamp()), self.now.microsecond

    def register_script(self, source):
        script = self.client.register_script(
            source.replace('redis.call("TIME")', "{ARGV[#ARGV - 1], ARGV[#ARGV]}")
        )

        def execute(*, keys, args):
            return script(keys=keys, args=(*args, int(self.now.timestamp()), self.now.microsecond))

        return execute


@pytest.mark.parametrize("operation", ["settle", "refund"])
def test_utc_rollover_preserves_original_window_until_its_counters_expire(redis_quota, operation):
    client, _, prefix = redis_quota
    seconds, _ = client.time()
    today = datetime.fromtimestamp(seconds, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    midnight = today + timedelta(days=2)
    clock = FrozenRedisClock(client, midnight - timedelta(minutes=1))
    counters = QuotaCounters(clock, key_prefix=prefix, recovery_seconds=150)
    original = reserve(counters, requests=2)
    late = reserve(counters, requests=2)
    assert original.counter_key == late.counter_key
    assert original.window_date == (midnight - timedelta(days=1)).date().isoformat()
    expiry = client.pexpiretime(original.counter_key)
    assert expiry >= int((midnight + timedelta(seconds=150)).timestamp()) * 1000

    clock.now = midnight + timedelta(minutes=1)
    current = reserve(counters)
    assert current.window_date == midnight.date().isoformat()
    assert current.counter_key != original.counter_key
    current_counts = usage(client, current.counter_key)
    assert current_counts == {"requests": "1", "input_tokens": "5", "output_tokens": "3"}

    def finish(reservation):
        if operation == "settle":
            return counters.settle(reservation, input_tokens=2, output_tokens=1)
        return counters.refund(reservation)

    assert finish(original)
    expected = (
        {"requests": "2", "input_tokens": "7", "output_tokens": "4"}
        if operation == "settle" else {"requests": "1", "input_tokens": "5", "output_tokens": "3"}
    )
    assert usage(client, original.counter_key) == expected
    assert client.pexpiretime(original.counter_key) == expiry
    assert usage(client, current.counter_key) == current_counts

    # Advance the test clock and expire the old key on the real Redis server.
    clock.now = datetime.fromtimestamp(expiry / 1000, timezone.utc) + timedelta(seconds=1)
    assert client.pexpireat(original.counter_key, 1)
    assert not client.exists(original.counter_key)
    assert not finish(original)
    assert finish(late)
    assert not finish(late)
    assert not client.exists(original.counter_key)
    assert usage(client, current.counter_key) == current_counts


def test_admission_retries_if_redis_passes_midnight_after_window_read(redis_quota):
    client, _, prefix = redis_quota
    seconds, _ = client.time()
    today = datetime.fromtimestamp(seconds, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    clock = FrozenRedisClock(client, today + timedelta(days=2))
    midnight_seconds = int(clock.now.timestamp())
    clock.time = Mock(side_effect=[(midnight_seconds - 1, 999_999), (midnight_seconds, 0)])
    reservation = reserve(QuotaCounters(clock, key_prefix=prefix))
    assert clock.time.call_count == 2
    assert reservation.window_date == clock.now.date().isoformat()
    assert list(client.scan_iter(f"{prefix}:day:*")) == [reservation.counter_key]


@override_settings(OPENROUTER_API_KEY="test-key")
def test_gateway_refunds_fallback_and_settles_actual_usage_on_redis(redis_quota, monkeypatch):
    client, counters, prefix = redis_quota
    provider = llm_client.LLMClient
    monkeypatch.setattr(provider, "call_model_ex", staticmethod(REAL_CALL))
    monkeypatch.setattr(provider, "_ordered_models", lambda model: [model, "fallback"])
    monkeypatch.setattr(provider, "_block_remaining", lambda model: 0)
    monkeypatch.setattr(llm_client.time, "sleep", lambda seconds: None)
    failure = Mock(status_code=503, text="Unavailable")
    success = Mock(status_code=200)
    success.json.return_value = {
        "choices": [{"message": {"content": "answer"}}],
        "usage": {"prompt_tokens": 3212, "completion_tokens": 341, "prompt_tokens_details": {"cached_tokens": 12}},
    }
    attempts = []

    def post(_url, *, headers, json, timeout):
        key, = client.zrange(f"{prefix}:recovery", 0, -1)
        attempts.append(key)
        counter_key = client.hget(key, "counter_key")
        assert usage(client, counter_key) == {"requests": "1", "input_tokens": "3400", "output_tokens": "1200"}
        return failure if json["model"] == "primary" else success

    monkeypatch.setattr(llm_client.requests, "post", post)
    resolver = Mock()
    resolver.resolve.return_value = {"max_requests": 1, "max_input_tokens": 3400, "max_output_tokens": 1200}
    ledger = Mock()
    gateway = LLMGateway(ledger=ledger, policy_resolver=resolver, counters=counters)
    result = gateway.call_model_ex(
        feature="feature1", purpose="generate", job_id="job", record_id="record", owner_id="42",
        model="primary", messages=[], estimate_input_tokens=3400, max_output_tokens=1200,
    )
    assert result["text"] == "answer"
    first, second = attempts
    assert first != second
    assert client.hget(first, "state") == "refunded"
    assert client.hget(second, "state") == "settled"
    assert usage(client, client.hget(second, "counter_key")) == {
        "requests": "1", "input_tokens": "3212", "output_tokens": "341",
    }
    error, answer = [entry.args[0] for entry in ledger.append.call_args_list]
    assert (error["status"], answer["status"], answer["cache_read_tokens"]) == ("provider_error", "ok", 12)


@override_settings(OPENROUTER_API_KEY="test-key")
def test_fifty_first_request_is_blocked_before_provider_dispatch(redis_quota, monkeypatch):
    client, counters, prefix = redis_quota
    for _ in range(50):
        reservation = reserve(counters, requests=50, input_limit=None, output_limit=None)
        assert counters.settle(reservation, input_tokens=0, output_tokens=0)

    before = snapshot(client, prefix)
    monkeypatch.setattr(llm_client.LLMClient, "call_model_ex", staticmethod(REAL_CALL))
    monkeypatch.setattr(llm_client.LLMClient, "_block_remaining", lambda model: 0)
    provider = Mock()
    monkeypatch.setattr(llm_client.requests, "post", provider)
    resolver = Mock()
    resolver.resolve.return_value = {
        "id": 1, "scope_type": "global", "scope_value": "",
        "max_requests": 50, "max_input_tokens": None, "max_output_tokens": None,
    }
    ledger = Mock()
    gateway = LLMGateway(ledger=ledger, strict_model=True, policy_resolver=resolver, counters=counters)
    with pytest.raises(QuotaExceeded) as refusal:
        gateway.call_model_ex(
            feature="feature1", purpose="generate", job_id="job", record_id="record", owner_id="42",
            model="primary", messages=[], estimate_input_tokens=5, max_output_tokens=3,
        )
    provider.assert_not_called()
    ledger.append.assert_called_once()
    assert ledger.append.call_args.args[0]["status"] == "quota_blocked"
    assert refusal.value.quota["used"] == {"requests": 50, "input_tokens": 0, "output_tokens": 0}
    assert refusal.value.quota["remaining"] == {"requests": 0, "input_tokens": None, "output_tokens": None}
    assert snapshot(client, prefix) == before


@override_settings(OPENROUTER_API_KEY="fixture-key", TESTGEN_EVAL_TAG="", F4_GENERATION_ENABLED=True,
                   F4_GENERATION_LEVELS=("unit",), F4_MODEL_REQUEST_LIMIT=2,
                   TESTGEN_MAX_REPAIR_ATTEMPTS=0, TESTGEN_FLAKY_RERUNS=0)
def test_f4_internal_generation_uses_live_quota_and_usage_ledger(
    redis_quota, monkeypatch, repo, reader, records, attempts, runs, make_project, sandbox, snapshots_repo
):
    from pymongo import MongoClient
    from core_ai.ai_engine import gateway as gateway_module
    from core_ai.ai_engine.ledger import QuotaLedger
    from core_ai.services.affected_tests import generation_adapter
    from core_ai.services.test_generation.generation import run_generation_pass
    from core_ai.services.test_generation.llm_facade import LLMFacade, default_client
    from core_ai.services.test_generation.runner import run_pass
    from core_ai.services.test_generation.run_stage import RunLimits, run_sandbox_pass
    from core_ai.services.test_generation.languages.python_adapter import expected_test_names
    from core_ai.tests.test_generation.fakes import context_in, good_answer
    from core_ai.tests.test_generation.fake_sandbox import cov_json, junit_pass

    mongo_url = os.environ.get("TEST_QUOTA_MONGO_URL")
    if not mongo_url:
        pytest.skip("Set TEST_QUOTA_MONGO_URL to verify F4 generation accounting")
    mongo = MongoClient(mongo_url, serverSelectionTimeoutMS=5000)
    db = mongo[f"test_f4_quota_{uuid4().hex}"]
    redis_client, counters, prefix = redis_quota
    resolver = Mock()
    resolver.resolve.return_value = {"id": 42, "scope_type": "user", "scope_value": "42",
                                     "max_requests": 1, "max_input_tokens": None, "max_output_tokens": None}
    gateway = LLMGateway(ledger=QuotaLedger(database=lambda: db), policy_resolver=resolver, counters=counters)
    monkeypatch.setattr(gateway_module, "LLMGateway", lambda **kwargs: gateway)
    monkeypatch.setattr(llm_client.LLMClient, "call_model_ex", staticmethod(REAL_CALL))
    monkeypatch.setattr(llm_client.LLMClient, "_ordered_models", lambda model: ["fixture/model"])
    monkeypatch.setattr(llm_client.LLMClient, "_block_remaining", lambda model: 0)
    monkeypatch.setattr(generation_adapter, "generation_authorized", lambda identity: True)

    def fake_provider(_url, *, headers, json, timeout):
        response = Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": good_answer(
            context_in(json["messages"][-1]["content"]))}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 22}}
        return response

    provider = Mock(side_effect=fake_provider)
    monkeypatch.setattr(llm_client.requests, "post", provider)
    try:
        project = make_project({"game.py": "game.py"})
        handoff = {"project_id": project, "run_id": str(uuid4()), "attempt_number": 1,
                   "branch_sequence": 1, "head_version": 1, "billing_user_id": 42}
        queue = Mock()
        with pytest.raises(generation_adapter.GenerationPending):
            generation_adapter.ensure_generation(handoff, [{"unit_id": "game.py::Student.enroll", "level": "unit"}],
                                                 jobs=repo, reader=reader, enqueue=queue)
        job_id = queue.call_args.args[0]
        owner = repo.get(job_id)["user_id"]
        now = datetime.utcnow()
        run_pass(job_id, repo, reader, lambda file_id: None, now, then_generate=True, record_repo=records)
        facade = LLMFacade(default_client(owner_id=owner), attempts, model="fixture/model", gateway_metadata=True)
        for _ in range(5):
            if run_generation_pass(job_id, repo, records, attempts, reader, facade, now, max_requests=2).handover:
                break
        record, = records.list(job_id)
        assert record["status"] == "generated"
        assert record["unit_id"] == "game.py::Student.enroll"
        names = expected_test_names(record["test_code"])
        sandbox.script["final"] = {"exit_code": 0, "junit": junit_pass(names),
                                   "cov": cov_json({"game.py": (2, [1, 2], [], 0, 0)})}
        for _ in range(10):
            if run_sandbox_pass(job_id, repo, records, runs, reader, sandbox, now, RunLimits()).done:
                break
        assert records.get(record["record_id"])["status"] == "ready"
        assert repo.get(job_id)["coverage"]["available"]
        assert repo.get(job_id)["snapshot_id"] is None
        assert snapshots_repo.get(job_id) is None

        with pytest.raises(QuotaExceeded):
            default_client(owner_id=owner)("system", "second request", model="fixture/model", temperature=0,
                                           max_tokens=30, purpose="generate", job_id=job_id,
                                           record_id="second", attempt=1)
        provider.assert_called_once()
        assert all(call.args == ("42",) for call in resolver.resolve.call_args_list)
        entries = list(db.llm_usage.find({"job_id": job_id}).sort("_id", 1))
        assert [(entry["owner_id"], entry["status"]) for entry in entries] == [("42", "ok"), ("42", "quota_blocked")]
        key, = list(redis_client.scan_iter(f"{prefix}:day:*"))
        assert usage(redis_client, key) == {"requests": "1", "input_tokens": "11", "output_tokens": "22"}

        from core_ai.ai_engine.errors import AdmissionUnavailable, GatewayUnavailable
        resolver.resolve.side_effect = GatewayUnavailable("fixture quota enforcement unavailable")
        with pytest.raises(AdmissionUnavailable):
            default_client(owner_id=owner)("system", "unavailable enforcement", model="fixture/model",
                                           temperature=0, max_tokens=30, purpose="generate", job_id=job_id,
                                           record_id="third", attempt=1)
        provider.assert_called_once()
        assert resolver.resolve.call_args.args == ("42",)
    finally:
        mongo.drop_database(db.name)
        mongo.close()
