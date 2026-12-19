from unittest.mock import Mock

import pytest
from pymongo.errors import DuplicateKeyError

from core_ai.services.affected_tests.publication import (
    ControlClient, PublicationError, StagedPayloads, operation_key,
)


def test_payload_retry_reuses_immutable_identity_and_scope():
    collection = Mock()
    staging = StagedPayloads(collection)
    scope = {"project_id": "p", "run_id": "r", "attempt_number": 1, "branch_sequence": 3,
             "operation_key": operation_key("r", 1, "sandbox", 0)}
    payload = {"counts": {"passed": 1}}
    reference = staging.stage(scope, payload)
    recorded = collection.insert_one.call_args.args[0]
    collection.insert_one.side_effect = DuplicateKeyError("duplicate")
    collection.find_one.return_value = recorded
    assert staging.stage(scope, payload) == reference
    assert staging.resolve_committed(scope, {**reference, "operation_key": scope["operation_key"]}, "p") == payload
    assert collection.find_one.call_args.args[0]["scope.project_id"] == "p"
    collection.find_one.return_value = None
    with pytest.raises(PublicationError, match="affected_payload_unavailable"):
        staging.resolve_committed(scope, {**reference, "operation_key": scope["operation_key"]}, "p")


def test_control_client_propagates_fence_conflict_and_pages():
    response = Mock(status_code=409)
    response.json.return_value = {"code": "stale_claim_generation"}
    session = Mock()
    session.request.return_value = response
    client = ControlClient("http://upm", "fixture-key", session)
    with pytest.raises(PublicationError, match="stale_claim_generation"):
        client.claim({"run_id": "r"}, "request")
    assert session.request.call_args.kwargs["headers"] == {"X-Internal-Key": "fixture-key"}

    page1, page2 = Mock(status_code=200), Mock(status_code=200)
    page1.json.return_value = {"items": [{"run_id": "r"}], "next_cursor": "next"}
    page2.json.return_value = {"items": [{"run_id": "s"}], "next_cursor": None}
    session.request.side_effect = [page1, page2]
    assert list(client.manifests("p", include="coverage")) == [{"run_id": "r"}, {"run_id": "s"}]
    assert session.request.call_args.kwargs["params"]["cursor"] == "next"

def test_sweep_deletes_only_after_authority_tombstone():
    from core_ai.services.affected_tests.publication import sweep_staging

    doc = {"_id": "orphan", "digest": "d" * 64, "scope": {"project_id": "p", "run_id": "r",
            "attempt_number": 1, "branch_sequence": 1, "operation_key": "key"}}
    collection, client = Mock(), Mock()
    collection.find.return_value.limit.return_value = [doc]
    client._request.return_value = {"tombstoned": False, "reason": "active_attempt"}
    assert sweep_staging(collection, client) == 0
    collection.delete_one.assert_not_called()
    client._request.return_value = {"tombstoned": True}
    collection.delete_one.return_value.deleted_count = 1
    assert sweep_staging(collection, client) == 1
    collection.delete_one.assert_called_once_with({"_id": "orphan", "digest": "d" * 64})
