"""Shared numeric version reservation for ordinary and SCM uploads."""
import hashlib

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError


def reserve_number(db, project_id, minimum=0):
    """One counter per project; existing projects initialize from the latest version."""
    counters = db["project_version_counters"]
    try:
        counters.update_one({"_id": project_id}, {"$max": {"last": minimum}}, upsert=True)
    except DuplicateKeyError:
        counters.update_one({"_id": project_id}, {"$max": {"last": minimum}})
    row = counters.find_one_and_update(
        {"_id": project_id}, {"$inc": {"last": 1}}, return_document=ReturnDocument.AFTER
    )
    return row["last"]


def reserve_scm_version(db, project_id, commit_sha, source_digest, minimum):
    identity = hashlib.sha256(f"{project_id}:{commit_sha}".encode()).hexdigest()
    reservations = db["scm_version_reservations"]
    current = reservations.find_one({"_id": identity})
    if not current:
        candidate = {
            "_id": identity, "project_id": project_id, "commit_sha": commit_sha,
            "source_digest": source_digest, "version_number": reserve_number(db, project_id, minimum),
            "version_id": ObjectId(),
        }
        try:
            reservations.insert_one(candidate)
            current = candidate
        except DuplicateKeyError:
            current = reservations.find_one({"_id": identity})
    if current["source_digest"] != source_digest:
        raise ValueError("SCM source identity was reused with different content")
    return current
