"""Storage of test jobs. One collection (`test_jobs`); the plan lives inside the job.

Two implementations of the same small interface:
- MongoJobRepo     — used by the service
- InMemoryJobRepo  — used by tests (the test container has no database)
"""
import copy
from threading import RLock
from datetime import datetime

from .publication import PublicationClosed, guard_for
from .statuses import JobStatus, StopReason

from core_ai.models.testgen import new_job, new_job_id  # noqa: F401  (re-exported)


class InMemoryJobRepo:
    def __init__(self):
        self._jobs = {}
        self._lock = RLock()

    def create(self, job):
        self._jobs[job["job_id"]] = copy.deepcopy(job)
        return copy.deepcopy(job)

    def create_or_replay(self, job):
        with self._lock:
            for existing in self._jobs.values():
                if (existing["user_id"] == job["user_id"]
                        and existing.get("idempotency_key") == job["idempotency_key"]):
                    return copy.deepcopy(existing), False
            return self.create(job), True

    def get(self, job_id):
        job = self._jobs.get(job_id)
        return copy.deepcopy(job) if job is not None else None

    def update(self, job_id, fields):
        if job_id not in self._jobs:
            return
        with self._lock:
            fields = dict(fields)
            job = self._jobs[job_id]
            if job.get("cancel_requested_at"):
                raise PublicationClosed(job_id)
            if (job.get("error") or {}).get("code") == StopReason.REQUEST_LIMIT_REACHED and (
                fields.get("error") or {}
            ).get("code") not in (JobStatus.BLOCKED_QUOTA, StopReason.ENVIRONMENT_ERROR):
                fields.pop("error", None)
            job.update(copy.deepcopy(fields))
        self._jobs[job_id]["updated_at"] = datetime.utcnow()


    def release_rejected(self, job_id, attempt_id):
        with self._lock:
            job = self._jobs[job_id]
            if attempt_id in job.get("llm_reservations", []):
                job["llm_reservations"].remove(attempt_id)
                job["llm_requests"] -= 1

    def reserve(self, job_id, attempt_id, limit):
        with self._lock:
            job = self._jobs[job_id]
            if job.get("cancel_requested_at"):
                raise PublicationClosed(job_id)
            ids = job.setdefault("llm_reservations", [])
            if attempt_id in ids:
                return True
            if job.get("llm_requests", 0) >= limit:
                return False
            ids.append(attempt_id)
            job["llm_requests"] = job.get("llm_requests", 0) + 1
            return True

    def request_cancellation(self, job_id, now):
        with self._lock:
            job = self._jobs[job_id]
            if job.get("cancel_requested_at"):
                return copy.deepcopy(job), False
            if job["status"] in JobStatus.FINAL:
                return None, False
            job.update(cancel_requested_at=now, updated_at=now)
            return copy.deepcopy(job), True

    def finish_cancellation(self, job_id, progress):
        with self._lock:
            job = self._jobs[job_id]
            if job.get("cancel_requested_at") and job["status"] not in JobStatus.FINAL:
                job.update(status=JobStatus.CANCELLED, progress=copy.deepcopy(progress), updated_at=datetime.utcnow())

    def drain_publication(self, job):
        return None


class MongoJobRepo:
    def __init__(self, collection=None):
        self._collection = collection
        self._indexed = False

    def _col(self):
        if self._collection is None:
            from django.conf import settings
            from core_ai.mongo_utils import get_mongo_db

            db = get_mongo_db()
            if db is None:
                raise RuntimeError("MongoDB is not reachable")
            self._collection = db[settings.TEST_JOBS_COLLECTION]
        if not self._indexed:
            self._collection.create_index("job_id", unique=True)
            self._collection.create_index(
                [("user_id", 1), ("idempotency_key", 1)], unique=True,
                partialFilterExpression={"idempotency_key": {"$type": "string"}},
            )
            self._indexed = True
        return self._collection

    def create(self, job):
        doc = copy.deepcopy(job)
        self._col().insert_one(doc)
        doc.pop("_id", None)
        return doc

    def create_or_replay(self, job):
        from pymongo.errors import DuplicateKeyError

        key = {field: job[field] for field in ("user_id", "idempotency_key")}
        try:
            return self.create(job), True
        except DuplicateKeyError:
            existing = self._col().find_one(key)
            if existing is None:
                # The winning job may have been deleted, releasing its key.
                return self.create(job), True
            existing.pop("_id", None)
            return existing, False

    def get(self, job_id):
        doc = self._col().find_one({"job_id": job_id})
        if doc is None:
            return None
        doc.pop("_id", None)
        return doc

    def update(self, job_id, fields):
        fields = dict(fields)
        fields["updated_at"] = datetime.utcnow()
        collection = self._col()
        query = {"job_id": job_id, "cancel_requested_at": None, "pending_outcome": None,
                 "status": {"$nin": list(JobStatus.FINAL)}}
        while True:
            selector = query
            if "error" in fields and (fields["error"] or {}).get("code") not in (
                StopReason.REQUEST_LIMIT_REACHED, JobStatus.BLOCKED_QUOTA, StopReason.ENVIRONMENT_ERROR,
            ):
                selector = {**query, "error.code": {"$ne": "request_limit_reached"}}
            if collection.update_one(selector, {"$set": fields}).matched_count:
                return
            job = self.get(job_id)
            if not job:
                return
            if job.get("cancel_requested_at") or job.get("status") in JobStatus.FINAL:
                raise PublicationClosed(job_id)
            if (job.get("error") or {}).get("code") == "request_limit_reached":
                fields.pop("error", None)
            self.drain_publication(job)

    def release_rejected(self, job_id, attempt_id):
        self._col().update_one({"job_id": job_id, "llm_reservations": attempt_id, "cancel_requested_at": None},
                               {"$inc": {"llm_requests": -1}, "$pull": {"llm_reservations": attempt_id}})

    def reserve(self, job_id, attempt_id, limit):
        query = {"job_id": job_id, "llm_reservations": {"$ne": attempt_id},
                 "cancel_requested_at": None, "status": {"$nin": list(JobStatus.FINAL)},
                 "$or": [{"llm_requests": {"$lt": limit}}, {"llm_requests": {"$exists": False}}]}
        if limit > 0 and self._col().update_one(query, {"$inc": {"llm_requests": 1},
                "$addToSet": {"llm_reservations": attempt_id}}).matched_count:
            return True
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.get("cancel_requested_at") or job.get("status") in JobStatus.FINAL:
            raise PublicationClosed(job_id)
        return attempt_id in job.get("llm_reservations", [])

    def request_cancellation(self, job_id, now):
        from pymongo import ReturnDocument

        updated = self._col().find_one_and_update(
            {"job_id": job_id, "status": {"$nin": list(JobStatus.FINAL)}, "cancel_requested_at": None},
            {"$set": {"cancel_requested_at": now, "updated_at": now}}, return_document=ReturnDocument.AFTER,
        )
        if updated:
            return updated, True
        job = self.get(job_id)
        return (job if job and job.get("cancel_requested_at") else None), False

    def finish_cancellation(self, job_id, progress):
        self._col().update_one(
            {"job_id": job_id, "cancel_requested_at": {"$ne": None}, "pending_outcome": None,
             "status": {"$nin": list(JobStatus.FINAL)}},
            {"$set": {"status": JobStatus.CANCELLED, "progress": progress, "updated_at": datetime.utcnow()}},
        )

    def drain_publication(self, job):
        guard = guard_for(self._col())
        if guard:
            guard.drain(job)


_repo = None


def get_job_repo():
    global _repo
    if _repo is None:
        _repo = MongoJobRepo()
    return _repo


def set_job_repo(repo):
    """Tests install an in-memory repo here; pass None to go back to Mongo."""
    global _repo
    _repo = repo
