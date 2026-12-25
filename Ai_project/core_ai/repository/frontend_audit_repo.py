"""
F6 audit writer (Feature 6 — Spec 06).

Canonical implementation in the unified core_ai/repository/ layout.
Appends events to the ``frontend_audit`` MongoDB collection using the
Spec 01 audit document schema. Writes are best-effort: any failure is
logged and swallowed so audit can never break a run or an API response.
"""

import logging
from datetime import datetime
from typing import Any, Dict, Optional

from bson import ObjectId
from django.conf import settings

from core_ai.mongo_utils import get_mongo_db

logger = logging.getLogger(__name__)

# Allowed action values (Spec 01 data-model.md + Spec 06 additions)
AUDIT_ACTIONS = frozenset({
    "created",
    "updated",
    "deleted",
    "status_changed",
    "artifact_dropped",
    "ai_suggestion",  # Spec 08: advisory assist calls (run_id null)
})


def _audit_col():
    db = get_mongo_db()
    if db is None:
        raise RuntimeError("MongoDB is not reachable")
    return db[settings.F6_AUDIT_COLLECTION]


def record_audit(action: str, actor: str, run_id: str,
                 changes: Optional[Dict[str, Any]] = None) -> None:
    """Append one audit document. Never raises; logs on failure.

    Args:
        action: one of AUDIT_ACTIONS (created/updated/deleted/
            status_changed/artifact_dropped).
        actor: ``user:{user_id}``, ``worker``, or ``system``.
        run_id: the ``fr_...`` run this event belongs to.
        changes: optional delta/context dict — statuses, error codes, and
            counts only; never secrets, credential-bearing URLs, or bytes.
    """
    try:
        if action not in AUDIT_ACTIONS:
            logger.warning("[F6] audit: unknown action %r dropped", action)
            return
        doc = {
            "audit_id": ObjectId(),
            "run_id": run_id,
            "action": action,
            "actor": actor,
            "changes": changes,
            "timestamp": datetime.utcnow(),
        }
        _audit_col().insert_one(doc)
    except Exception as exc:  # best-effort by design (FR-004/FR-005)
        logger.warning("[F6] audit write failed (action=%s run=%s): %s",
                       action, run_id, exc)
