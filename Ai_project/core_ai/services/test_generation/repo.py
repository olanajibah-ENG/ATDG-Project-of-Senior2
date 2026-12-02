"""Storage of test jobs. One collection (`test_jobs`); the plan lives inside the job.

Two implementations of the same small interface:
- MongoJobRepo     — used by the service
- InMemoryJobRepo  — used by tests (the test container has no database)
"""
import copy
from threading import RLock
from datetime import datetime


from core_ai.models.testgen import new_job, new_job_id  # noqa: F401  (re-exported)


class InMemoryJobRepo:
    def __init__(self):
        self._jobs = {}
        self._lock = RLock()

    def create(self, job):
        self._jobs[job["job_id"]] = copy.deepcopy(job)
        return copy.deepcopy(job)

    def get(self, job_id):
        job = self._jobs.get(job_id)
        return copy.deepcopy(job) if job is not None else None

    def update(self, job_id, fields):
        if job_id not in self._jobs:
            return
        with self._lock:
            fields = dict(fields)
            job = self._jobs[job_id]
            if (job.get("error") or {}).get("code") == "request_limit_reached":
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
            ids = job.setdefault("llm_reservations", [])
            if attempt_id in ids:
                return True
            if job.get("llm_requests", 0) >= limit:
                return False
            ids.append(attempt_id)
            job["llm_requests"] = job.get("llm_requests", 0) + 1
            return True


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
            self._indexed = True
        return self._collection

    def create(self, job):
        doc = copy.deepcopy(job)
        self._col().insert_one(doc)
        doc.pop("_id", None)
        return doc

    def get(self, job_id):
        doc = self._col().find_one({"job_id": job_id})
        if doc is None:
            return None
        doc.pop("_id", None)
        return doc

    def update(self, job_id, fields):
        fields = dict(fields)
        fields["updated_at"] = datetime.utcnow()
        query = {"job_id": job_id}
        if "error" in fields and (fields["error"] or {}).get("code") != "request_limit_reached":
            guarded = {**query, "error.code": {"$ne": "request_limit_reached"}}
            if self._col().update_one(guarded, {"$set": fields}).matched_count:
                return
            fields.pop("error")
        self._col().update_one(query, {"$set": fields})

    def release_rejected(self, job_id, attempt_id):
        self._col().update_one({"job_id": job_id, "llm_reservations": attempt_id},
                               {"$inc": {"llm_requests": -1}, "$pull": {"llm_reservations": attempt_id}})

    def reserve(self, job_id, attempt_id, limit):
        query = {"job_id": job_id, "llm_reservations": {"$ne": attempt_id},
                 "$or": [{"llm_requests": {"$lt": limit}}, {"llm_requests": {"$exists": False}}]}
        if limit > 0 and self._col().update_one(query, {"$inc": {"llm_requests": 1},
                "$addToSet": {"llm_reservations": attempt_id}}).matched_count:
            return True
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        return attempt_id in job.get("llm_reservations", [])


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
