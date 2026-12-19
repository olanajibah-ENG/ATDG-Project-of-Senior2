"""Real MongoDB concurrency for the shared numeric version reservation."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from pymongo import MongoClient

from core_ai.services.version_reservations import reserve_number, reserve_scm_version


def test_real_mongo_reservations_are_unique():
    uri = os.environ.get("F4_TEST_MONGO_URI")
    if not uri:
        pytest.skip("F4_TEST_MONGO_URI must point to an isolated test MongoDB")
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    name = "f4_reservation_test_" + uuid4().hex
    db = client[name]
    try:
        project = str(uuid4())
        barrier = Barrier(4)

        def allocate(kind):
            barrier.wait(timeout=10)
            if kind == "manual":
                return reserve_number(db, project, 5)
            return reserve_scm_version(db, project, "a" * 40, "digest", 5)["version_number"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            values = list(pool.map(allocate, ["manual", "scm", "manual", "scm"]))
        assert values[1] == values[3]
        assert len(set(values)) == 3
        assert min(values) >= 6
        assert reserve_scm_version(db, project, "a" * 40, "digest", max(values))["version_number"] == values[1]
        with pytest.raises(ValueError, match="different content"):
            reserve_scm_version(db, project, "a" * 40, "different", max(values))
    finally:
        client.drop_database(name)
        client.close()


def test_real_mongo_large_staged_payload_is_resolved():
    uri = os.environ.get("F4_TEST_MONGO_URI")
    if not uri:
        pytest.skip("F4_TEST_MONGO_URI must point to an isolated test MongoDB")
    from core_ai.services.affected_tests.publication import StagedPayloads
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    name = "f4_large_payload_test_" + uuid4().hex
    db = client[name]
    try:
        staging = StagedPayloads(db["staged"])
        scope = {"project_id": "p", "run_id": "r", "attempt_number": 1, "branch_sequence": 1,
                 "operation_key": "fixture"}
        payload = {"output": "x" * (3 * 1024 * 1024)}
        ref = staging.stage(scope, payload)
        assert staging.stage(scope, payload) == ref
        stored = db["staged"].find_one({"_id": ref["payload_ref"]})
        assert "blob_id" in stored and "payload" not in stored
        assert db["f4_payload_blobs.files"].count_documents({}) == 1
        assert staging.resolve_committed(scope, {**ref, "operation_key": "fixture"}, "p") == payload
    finally:
        client.drop_database(name)
        client.close()
