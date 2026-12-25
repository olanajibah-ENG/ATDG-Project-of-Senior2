from datetime import datetime, timezone
from unittest.mock import Mock, patch

from core_ai.services.coverage_history.coverage_repository import CoverageRepository


def test_manual_read_does_not_depend_on_affected_control():
    now = datetime.now(timezone.utc)
    manual = {"project_id": "p", "snapshot_id": "s_manual", "source": "manual", "created_at": now}
    collection = Mock()
    collection.find.return_value.sort.return_value = [manual]
    collection.find_one.return_value = manual
    affected = Mock(side_effect=AssertionError("manual reads must not call control"))
    repo = CoverageRepository(collection, affected)
    assert repo.list_history("p", source="manual") == [manual]
    assert repo.get_snapshot("p", "s_manual") == manual
    affected.assert_not_called()


def test_mixed_history_includes_only_authoritative_affected_points():
    now = datetime.now(timezone.utc)
    manual = {"project_id": "p", "snapshot_id": "s_manual", "source": "manual", "created_at": now}
    staged = {"project_id": "p", "snapshot_id": "uncommitted", "source": "affected", "created_at": now}
    published = {"project_id": "p", "snapshot_id": "published", "source": "affected", "created_at": now}
    collection = Mock()
    collection.find.return_value.sort.return_value = [manual, staged]
    affected = Mock(return_value=[published])
    repo = CoverageRepository(collection, affected)
    assert {point["snapshot_id"] for point in repo.list_history("p")} == {"s_manual", "published"}

def test_mixed_history_fails_closed_when_control_is_unavailable():
    import pytest
    from core_ai.api_errors import ApiError

    collection = Mock()
    collection.find.return_value.sort.return_value = []
    affected = Mock(side_effect=ApiError(503, "affected_control_unavailable", "unavailable"))
    repo = CoverageRepository(collection, affected)
    with pytest.raises(ApiError) as exc:
        repo.list_history("p")
    assert exc.value.http_status == 503
    assert exc.value.code == "affected_control_unavailable"


def test_pending_attempt_can_be_read_without_private_staging():
    from core_ai.services.affected_tests.read_model import committed_payloads

    with patch("core_ai.services.affected_tests.read_model.StagedPayloads.from_settings") as staging:
        assert committed_payloads("p", {"attempt_status": "running", "manifests": []}) == []
        staging.assert_not_called()
