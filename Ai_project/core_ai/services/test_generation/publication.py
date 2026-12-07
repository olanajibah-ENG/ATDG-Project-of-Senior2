"""Replayable outcome writes ordered against cancellation on standalone Mongo."""

from datetime import datetime
from uuid import uuid4

from django.conf import settings
from pymongo import ReturnDocument
from pymongo.collection import Collection

from .statuses import JobStatus


class PublicationClosed(RuntimeError):
    """The job's cancellation or completion has won the publication race."""


class PublicationGuard:
    def __init__(self, jobs, staged):
        self.jobs = jobs
        self.staged = staged

    def drain(self, job):
        slot = job.get("pending_outcome")
        if not slot:
            return False
        operation = self.staged.find_one({"_id": slot["operation_id"], "job_id": job["job_id"]})
        if operation is None:
            # A concurrent drainer may already have cleared and cleaned up this slot.
            current = self.jobs.find_one({"job_id": job["job_id"]}, {"pending_outcome": 1})
            if current and current.get("pending_outcome") == slot:
                raise RuntimeError("Reserved test outcome payload is missing")
            return False
        target = self.jobs.database[operation["collection"]]
        sequence = slot["sequence"]
        marker = {"publication_seq": sequence, "publication_operation_id": operation["_id"]}
        if "insert" in operation:
            item = {**operation["insert"], **marker}
            result = target.update_one({"_id": item["_id"]}, {"$setOnInsert": item}, upsert=True)
            applied = result.upserted_id is not None
        else:
            query = {"$and": [operation["query"], {"_id": operation["target_id"]},
                              operation["expected_sequence"]]}
            change = dict(operation["update"])
            change["$set"] = {**change.get("$set", {}), **marker}
            applied = bool(target.update_one(query, change).matched_count)
        if not applied:
            target_id = operation["insert"]["_id"] if "insert" in operation else operation["target_id"]
            existing = target.find_one({"_id": target_id}, {"publication_operation_id": 1})
            applied = bool(existing and existing.get("publication_operation_id") == operation["_id"])
        self.staged.update_one({"_id": operation["_id"], "applied": {"$exists": False}},
                               {"$set": {"applied": applied}})
        saved = self.staged.find_one({"_id": operation["_id"]}, {"applied": 1})
        self.jobs.update_one(
            {"job_id": job["job_id"], "pending_outcome": slot},
            {"$unset": {"pending_outcome": ""}},
        )
        return saved["applied"] if saved else applied

    def publish(self, job_id, target, *, initial=None, query=None, update=None):
        operation_id = uuid4().hex
        operation = {
            "_id": operation_id, "job_id": job_id, "collection": target.name, "created_at": datetime.utcnow(),
        }
        if initial is not None:
            operation["insert"] = initial
        else:
            row = target.find_one(query, {"publication_seq": 1})
            if not row:
                return False
            operation.update(
                query=query, update=update, target_id=row["_id"],
                expected_sequence={"publication_seq": row["publication_seq"]} if "publication_seq" in row
                else {"publication_seq": {"$exists": False}},
            )
        self.staged.insert_one(operation)
        while True:
            # Reserve the sequence and slot in a single update. Mongo expressions use the pre-update values.
            reserved = self.jobs.find_one_and_update(
                {"job_id": job_id, "status": {"$nin": list(JobStatus.FINAL)},
                 "cancel_requested_at": None, "pending_outcome": None},
                [{"$set": {
                    "publication_seq": {"$add": [{"$ifNull": ["$publication_seq", 0]}, 1]},
                    "pending_outcome": {
                        "operation_id": operation_id,
                        "sequence": {"$add": [{"$ifNull": ["$publication_seq", 0]}, 1]},
                    },
                }}],
                return_document=ReturnDocument.AFTER,
            )
            if reserved:
                return self.drain(reserved)
            job = self.jobs.find_one({"job_id": job_id})
            if not job or job.get("cancel_requested_at") is not None or job.get("status") in JobStatus.FINAL:
                raise PublicationClosed(job_id)
            self.drain(job)


def guard_for(collection):
    if not isinstance(collection, Collection):
        return None
    database = collection.database
    return PublicationGuard(database[settings.TEST_JOBS_COLLECTION], database["test_outcome_publications"])


def update_outcome(collection, query, update):
    guard = guard_for(collection)
    if not guard:
        return bool(collection.update_one(query, update).matched_count)
    existing = collection.find_one(query, {"job_id": 1})
    return bool(existing and guard.publish(existing["job_id"], collection, query=query, update=update))


def insert_outcome(collection, document, key):
    guard = guard_for(collection)
    if not guard:
        collection.insert_one(document)
        return
    guard.publish(document["job_id"], collection, initial={"_id": key, **document})
