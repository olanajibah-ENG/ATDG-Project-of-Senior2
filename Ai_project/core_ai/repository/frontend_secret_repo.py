"""
F6 secret store repository (Spec 07).

Canonical implementation in the unified core_ai/repository/ layout.
Interface + Mongo + InMemory implementations with get_secret_repo() /
set_secret_repo() helpers. Stores Fernet-encrypted secret maps per run in
the ``frontend_secrets`` collection with TTL expiry.
"""

import copy
import threading
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Dict, List, Optional

from django.conf import settings

from core_ai.mongo_utils import get_mongo_db


class SecretRepo(ABC):
    """Interface for the F6 secrets store."""

    @abstractmethod
    def put(self, run_id: str, user_id: str, secrets: Dict[str, str],
            expires_at: datetime) -> None:
        """Store encrypted secrets for a run (upsert by run_id)."""
        pass

    @abstractmethod
    def get_for_run(self, run_id: str) -> Optional[Dict]:
        """Return the doc for run_id, or None if missing/expired."""
        pass

    @abstractmethod
    def delete(self, run_id: str) -> None:
        """Delete the secrets doc for run_id (idempotent)."""
        pass

    @abstractmethod
    def delete_expired(self, now: Optional[datetime] = None) -> int:
        """Delete docs whose expires_at has passed. Returns count."""
        pass


def _as_utc(dt: datetime) -> datetime:
    """Normalize to naive UTC (PyMongo rejects tz-aware datetimes)."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class InMemorySecretRepo(SecretRepo):
    """In-memory implementation for unit tests."""

    def __init__(self):
        self._docs: Dict[str, Dict] = {}
        self._lock = threading.RLock()

    def put(self, run_id: str, user_id: str, secrets: Dict[str, str],
            expires_at: datetime) -> None:
        with self._lock:
            self._docs[run_id] = {
                "run_id": run_id,
                "user_id": user_id,
                "secrets": copy.deepcopy(secrets),
                "expires_at": _as_utc(expires_at),
                "created_at": datetime.utcnow(),
            }

    def get_for_run(self, run_id: str) -> Optional[Dict]:
        with self._lock:
            doc = self._docs.get(run_id)
            if doc is None:
                return None
            expires = doc.get("expires_at")
            if isinstance(expires, datetime) and _as_utc(expires) <= datetime.utcnow():
                return None
            return copy.deepcopy(doc)

    def delete(self, run_id: str) -> None:
        with self._lock:
            self._docs.pop(run_id, None)

    def delete_expired(self, now: Optional[datetime] = None) -> int:
        now = _as_utc(now) if now else datetime.utcnow()
        with self._lock:
            doomed = [
                rid for rid, doc in self._docs.items()
                if isinstance(doc.get("expires_at"), datetime)
                and _as_utc(doc["expires_at"]) <= now
            ]
            for rid in doomed:
                del self._docs[rid]
            return len(doomed)


class MongoSecretRepo(SecretRepo):
    """MongoDB implementation for production."""

    def __init__(self, collection=None):
        self._collection = collection
        self._indexed = False

    def _col(self):
        if self._collection is None:
            db = get_mongo_db()
            if db is None:
                raise RuntimeError("MongoDB is not reachable")
            self._collection = db[settings.F6_SECRETS_COLLECTION]
        collection = self._collection
        if not self._indexed:
            collection.create_index("run_id", unique=True)
            # TTL backstop: Mongo deletes docs once expires_at passes.
            collection.create_index("expires_at", expireAfterSeconds=0)
            self._indexed = True
        return collection

    def put(self, run_id: str, user_id: str, secrets: Dict[str, str],
            expires_at: datetime) -> None:
        doc = {
            "run_id": run_id,
            "user_id": user_id,
            "secrets": dict(secrets),
            "expires_at": _as_utc(expires_at),
            "created_at": datetime.utcnow(),
        }
        self._col().update_one(
            {"run_id": run_id}, {"$set": doc}, upsert=True)

    def get_for_run(self, run_id: str) -> Optional[Dict]:
        doc = self._col().find_one({"run_id": run_id})
        if doc is None:
            return None
        expires = doc.get("expires_at")
        if isinstance(expires, datetime):
            exp = _as_utc(expires)
            if exp <= datetime.utcnow():
                return None
        doc.pop("_id", None)
        return doc

    def delete(self, run_id: str) -> None:
        self._col().delete_one({"run_id": run_id})

    def delete_expired(self, now: Optional[datetime] = None) -> int:
        now = _as_utc(now) if now else datetime.utcnow()
        result = self._col().delete_many({"expires_at": {"$lte": now}})
        return result.deleted_count


# Global repo accessor (thread-safe)
_repo: Optional[SecretRepo] = None
_repo_lock = threading.RLock()


def get_secret_repo() -> SecretRepo:
    """Get the current secret repo (Mongo by default)."""
    global _repo
    with _repo_lock:
        if _repo is None:
            _repo = MongoSecretRepo()
        return _repo


def set_secret_repo(repo: Optional[SecretRepo]) -> None:
    """Set the secret repo (for tests). None resets to Mongo."""
    global _repo
    with _repo_lock:
        _repo = repo
