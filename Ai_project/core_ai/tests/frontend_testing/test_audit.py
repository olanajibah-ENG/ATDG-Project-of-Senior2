"""
Unit tests for F6 audit writer (Spec 06 FR-004/FR-005).
"""

from datetime import datetime
from unittest.mock import Mock, patch

from bson import ObjectId

from core_ai.repository import frontend_audit_repo as audit_repo
from core_ai.repository.frontend_audit_repo import record_audit, AUDIT_ACTIONS


def _fake_db():
    col = Mock()
    db = Mock()
    db.__getitem__ = Mock(return_value=col)
    return db, col


def test_record_audit_writes_schema_doc():
    db, col = _fake_db()
    with patch.object(audit_repo, "get_mongo_db", return_value=db):
        record_audit("created", "user:2", "fr_abc123", changes={"status": "queued"})
    doc = col.insert_one.call_args.args[0]
    assert isinstance(doc["audit_id"], ObjectId)
    assert doc["run_id"] == "fr_abc123"
    assert doc["action"] == "created"
    assert doc["actor"] == "user:2"
    assert doc["changes"] == {"status": "queued"}
    assert isinstance(doc["timestamp"], datetime)


def test_record_audit_all_actions_allowed():
    db, col = _fake_db()
    with patch.object(audit_repo, "get_mongo_db", return_value=db):
        for action in AUDIT_ACTIONS:
            record_audit(action, "worker", "fr_x")
    assert col.insert_one.call_count == len(AUDIT_ACTIONS)


def test_record_audit_rejects_unknown_action():
    db, col = _fake_db()
    with patch.object(audit_repo, "get_mongo_db", return_value=db):
        record_audit("bogus_action", "worker", "fr_x")
    col.insert_one.assert_not_called()


def test_record_audit_never_raises_on_mongo_down():
    with patch.object(audit_repo, "get_mongo_db", return_value=None):
        record_audit("created", "user:2", "fr_x")  # must not raise
    with patch.object(audit_repo, "get_mongo_db", side_effect=RuntimeError("down")):
        record_audit("created", "user:2", "fr_x")  # must not raise


def test_record_audit_swallows_insert_failure():
    db, col = _fake_db()
    col.insert_one.side_effect = RuntimeError("write failed")
    with patch.object(audit_repo, "get_mongo_db", return_value=db):
        record_audit("status_changed", "system", "fr_x")  # must not raise
