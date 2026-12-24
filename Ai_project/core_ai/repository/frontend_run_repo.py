"""
F6 frontend-run repository (Feature 6).

Canonical implementation in the unified core_ai/repository/ layout.
Interface + Mongo + InMemory implementations with get_run_repo() /
set_run_repo() helpers. Canonical F6 run repository.
"""

import copy
import threading
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Dict, List, Optional

from django.conf import settings

from core_ai.mongo_utils import get_mongo_db
from core_ai.models.frontend_testing import new_run_id


class FrontendRunRepo(ABC):
    """Interface for frontend run repository."""

    @abstractmethod
    def create(self, run: Dict) -> Dict:
        """Create a new run. Returns the run with run_id."""
        pass

    @abstractmethod
    def get(self, run_id: str) -> Optional[Dict]:
        """Get a run by run_id. Returns None if not found."""
        pass

    @abstractmethod
    def list_by_project(self, project_id: str, user_id: str) -> List[Dict]:
        """List all runs for a project owned by a user."""
        pass

    @abstractmethod
    def update(self, run_id: str, fields: Dict) -> None:
        """Update run fields."""
        pass

    @abstractmethod
    def update_if_status(self, run_id: str, status: str, fields: Dict) -> bool:
        """Atomically update the run only if its current status matches."""
        pass

    @abstractmethod
    def count_active(self, user_id: str) -> int:
        """Count runs in queued/running status for a user (rate limit)."""
        pass

    @abstractmethod
    def find_stuck_running(self, cutoff: datetime) -> List[Dict]:
        """Runs with status=running and started_at older than cutoff."""
        pass

    @abstractmethod
    def delete_older_than(self, cutoff: datetime) -> List[str]:
        """Delete runs created before cutoff; return deleted run_ids."""
        pass


class InMemoryFrontendRunRepo(FrontendRunRepo):
    """In-memory implementation for unit tests."""

    def __init__(self):
        self._runs: Dict[str, Dict] = {}
        self._lock = threading.RLock()

    def create(self, run: Dict) -> Dict:
        with self._lock:
            run = copy.deepcopy(run)
            run_id = new_run_id()
            run["run_id"] = run_id
            run["created_at"] = datetime.utcnow()
            run["updated_at"] = datetime.utcnow()
            self._runs[run_id] = run
            return copy.deepcopy(run)

    def get(self, run_id: str) -> Optional[Dict]:
        with self._lock:
            run = self._runs.get(run_id)
            if run:
                return copy.deepcopy(run)
            return None

    def list_by_project(self, project_id: str, user_id: str) -> List[Dict]:
        with self._lock:
            return [
                copy.deepcopy(run)
                for run in self._runs.values()
                if run.get("project_id") == project_id and run.get("user_id") == user_id
            ]

    def update(self, run_id: str, fields: Dict) -> None:
        with self._lock:
            if run_id in self._runs:
                self._runs[run_id].update(fields)
                self._runs[run_id]["updated_at"] = datetime.utcnow()

    def update_if_status(self, run_id: str, status: str, fields: Dict) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None or run.get("status") != status:
                return False
            run.update(fields)
            run["updated_at"] = datetime.utcnow()
            return True

    def count_active(self, user_id: str) -> int:
        with self._lock:
            return sum(
                1 for run in self._runs.values()
                if run.get("user_id") == user_id
                and run.get("status") in ("queued", "running")
            )

    def find_stuck_running(self, cutoff: datetime) -> List[Dict]:
        with self._lock:
            out = []
            for run in self._runs.values():
                if run.get("status") != "running":
                    continue
                started = run.get("started_at")
                if isinstance(started, str):
                    try:
                        started = datetime.fromisoformat(
                            started.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                if isinstance(started, datetime):
                    if started.tzinfo is not None:
                        started = started.astimezone(timezone.utc).replace(tzinfo=None)
                    cutoff_naive = cutoff.replace(tzinfo=None) \
                        if cutoff.tzinfo is not None else cutoff
                    if started < cutoff_naive:
                        out.append(copy.deepcopy(run))
            return out

    def delete_older_than(self, cutoff: datetime) -> List[str]:
        with self._lock:
            doomed = [
                run_id for run_id, run in self._runs.items()
                if isinstance(run.get("created_at"), datetime)
                and run["created_at"] < cutoff
            ]
            for run_id in doomed:
                del self._runs[run_id]
            return doomed


class MongoFrontendRunRepo(FrontendRunRepo):
    """MongoDB implementation for production."""

    def __init__(self, collection=None):
        self._collection = collection
        self._indexed = False

    def _col(self):
        if self._collection is None:
            db = get_mongo_db()
            if db is None:
                raise RuntimeError("MongoDB is not reachable")
            self._collection = db[settings.F6_RUNS_COLLECTION]
        collection = self._collection
        if not self._indexed:
            collection.create_index("run_id", unique=True)
            collection.create_index([("project_id", 1), ("user_id", 1)])
            # Spec 06: rate-limit active count, stuck-run sweeper, retention
            collection.create_index([("user_id", 1), ("status", 1)])
            collection.create_index([("status", 1), ("started_at", 1)])
            collection.create_index([("created_at", 1)])
            self._indexed = True
        return collection

    def create(self, run: Dict) -> Dict:
        doc = copy.deepcopy(run)
        doc["run_id"] = new_run_id()
        doc["created_at"] = datetime.utcnow()
        doc["updated_at"] = datetime.utcnow()
        self._col().insert_one(doc)
        doc.pop("_id", None)
        return doc

    def get(self, run_id: str) -> Optional[Dict]:
        doc = self._col().find_one({"run_id": run_id})
        if doc is None:
            return None
        doc.pop("_id", None)
        return doc

    def list_by_project(self, project_id: str, user_id: str) -> List[Dict]:
        cursor = self._col().find(
            {"project_id": project_id, "user_id": user_id},
            {"_id": 0}
        )
        return list(cursor)

    def update(self, run_id: str, fields: Dict) -> None:
        fields = dict(fields)
        fields["updated_at"] = datetime.utcnow()
        self._col().update_one({"run_id": run_id}, {"$set": fields})

    def update_if_status(self, run_id: str, status: str, fields: Dict) -> bool:
        fields = dict(fields)
        fields["updated_at"] = datetime.utcnow()
        result = self._col().update_one(
            {"run_id": run_id, "status": status}, {"$set": fields}
        )
        return result.matched_count == 1

    def count_active(self, user_id: str) -> int:
        return self._col().count_documents(
            {"user_id": user_id, "status": {"$in": ["queued", "running"]}}
        )

    def find_stuck_running(self, cutoff: datetime) -> List[Dict]:
        # started_at is stored as an ISO-8601 "...Z" string by run_smoke;
        # accept datetime-typed docs too for robustness.
        cutoff_iso = cutoff.isoformat(timespec="seconds").replace("+00:00", "Z")
        cursor = self._col().find(
            {
                "status": "running",
                "$or": [
                    {"started_at": {"$lt": cutoff_iso}},
                    {"started_at": {"$lt": cutoff}},
                ],
            },
            {"_id": 0},
        )
        return list(cursor)

    def delete_older_than(self, cutoff: datetime) -> List[str]:
        docs = self._col().find(
            {"created_at": {"$lt": cutoff}}, {"run_id": 1, "_id": 0}
        )
        run_ids = [doc["run_id"] for doc in docs]
        if run_ids:
            self._col().delete_many({"run_id": {"$in": run_ids}})
        return run_ids


# Global repo accessor (thread-safe)
_repo: Optional[FrontendRunRepo] = None
_repo_lock = threading.RLock()


def get_run_repo() -> FrontendRunRepo:
    """Get the current run repo (Mongo by default)."""
    global _repo
    with _repo_lock:
        if _repo is None:
            _repo = MongoFrontendRunRepo()
        return _repo


def set_run_repo(repo: Optional[FrontendRunRepo]) -> None:
    """Set the run repo (for tests). None resets to Mongo."""
    with _repo_lock:
        global _repo
        _repo = repo
