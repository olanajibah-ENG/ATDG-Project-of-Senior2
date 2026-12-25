"""
F6 retention purge (Spec 06 — deferred from Spec 05 OQ-5/OQ-7).

Two policies, both idempotent and injectable-collection based:

- ``purge_expired_artifacts``: GridFS files in ``frontend_artifacts``
  whose ``metadata.created_at`` is older than
  ``F6_ARTIFACT_RETENTION_DAYS`` (30) are deleted (files + chunks docs);
  affected run documents get ``artifacts_expired=true``.
- ``purge_old_runs``: ``frontend_runs`` documents older than
  ``F6_RUN_RETENTION_DAYS`` (90) are deleted together with any remaining
  GridFS files for that ``run_id`` (defensive cascade).

Never touches the default ``fs`` bucket or Feature-1 collections.
"""

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from django.conf import settings

from core_ai.repository.frontend_audit_repo import record_audit

logger = logging.getLogger(__name__)


def _artifact_retention_days() -> int:
    return int(getattr(settings, "F6_ARTIFACT_RETENTION_DAYS", 30))


def _run_retention_days() -> int:
    return int(getattr(settings, "F6_RUN_RETENTION_DAYS", 90))


def purge_expired_artifacts(files_col, runs_col, audit_col=None,
                            now: Optional[datetime] = None) -> Dict[str, int]:
    """Delete artifact files older than the retention window.

    Args:
        files_col: the ``frontend_artifacts.files`` collection.
        runs_col: the ``frontend_runs`` collection.
        audit_col: unused (audit goes through record_audit); kept for
            signature symmetry.
        now: injectable clock for tests.

    Returns: {"files_deleted": n, "runs_flagged": n}
    """
    now = now or datetime.utcnow()
    cutoff = now - timedelta(days=_artifact_retention_days())

    # Collect candidate file docs. metadata.created_at is stored as a
    # datetime by the artifact store (Spec 05).
    cursor = files_col.find(
        {"metadata.created_at": {"$lt": cutoff}},
        {"_id": 1, "metadata.run_id": 1, "metadata.created_at": 1},
    )
    file_ids: List[Any] = []
    run_ids: set = set()
    for doc in cursor:
        file_ids.append(doc["_id"])
        run_id = (doc.get("metadata") or {}).get("run_id")
        if run_id:
            run_ids.add(run_id)

    if not file_ids:
        return {"files_deleted": 0, "runs_flagged": 0}

    deleted = _delete_files(files_col, file_ids)

    flagged = 0
    if run_ids:
        result = runs_col.update_many(
            {"run_id": {"$in": list(run_ids)}, "artifacts_expired": {"$ne": True}},
            {"$set": {"artifacts_expired": True}},
        )
        flagged = result.modified_count if result else 0
        for run_id in run_ids:
            record_audit("updated", "system", run_id, changes={
                "artifacts_expired": True,
                "artifacts_purged": deleted,
            })

    logger.info("[F6] retention: purged %d artifact files, flagged %d runs",
                deleted, flagged)
    return {"files_deleted": deleted, "runs_flagged": flagged}


def _delete_files(files_col, file_ids: List[Any]) -> int:
    """Delete GridFS files docs and their chunks.

    ``files_col`` is the bucket's ``*.files`` collection (e.g.
    ``frontend_artifacts.files``); the sibling ``*.chunks`` collection is
    derived from its name. For the default bucket the files collection is
    named ``fs.files`` → chunks ``fs.chunks``.
    """
    if files_col.name.endswith(".files"):
        chunks_col = files_col.database[
            files_col.name[: -len("files")] + "chunks"
        ]
    else:
        chunks_col = files_col.database["fs.chunks"]

    deleted = 0
    for fid in file_ids:
        try:
            chunks_col.delete_many({"files_id": fid})
            res = files_col.delete_one({"_id": fid})
            deleted += res.deleted_count
        except Exception as exc:
            logger.warning("[F6] retention: failed deleting file %s: %s", fid, exc)
    return deleted


def purge_old_runs(runs_col, files_col, audit_col=None,
                   now: Optional[datetime] = None) -> Dict[str, int]:
    """Delete run documents older than the run retention window.

    Also deletes any remaining GridFS files for each deleted run_id
    (defensive cascade — artifacts are normally purged at 30 days).

    Returns: {"runs_deleted": n, "files_deleted": n}
    """
    now = now or datetime.utcnow()
    cutoff = now - timedelta(days=_run_retention_days())

    cursor = runs_col.find({"created_at": {"$lt": cutoff}}, {"run_id": 1})
    run_ids = [doc["run_id"] for doc in cursor]
    if not run_ids:
        return {"runs_deleted": 0, "files_deleted": 0}

    # Defensive artifact cascade.
    files_deleted = 0
    try:
        leftover = files_col.find(
            {"metadata.run_id": {"$in": run_ids}}, {"_id": 1}
        )
        leftover_ids = [doc["_id"] for doc in leftover]
        if leftover_ids:
            files_deleted = _delete_files(files_col, leftover_ids)
    except Exception as exc:
        logger.warning("[F6] retention: artifact cascade failed: %s", exc)

    result = runs_col.delete_many({"run_id": {"$in": run_ids}})
    runs_deleted = result.deleted_count if result else 0

    for run_id in run_ids:
        record_audit("deleted", "system", run_id, changes={
            "run_retention_days": _run_retention_days(),
            "artifacts_deleted": files_deleted,
        })

    logger.info("[F6] retention: deleted %d run docs, %d leftover files",
                runs_deleted, files_deleted)
    return {"runs_deleted": runs_deleted, "files_deleted": files_deleted}
