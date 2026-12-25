"""F4 immutable staging and UPM publication clients.

Staging is private. Only references returned by the authoritative manifest
reader are eligible for public visibility.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone

import requests
from django.conf import settings
from pymongo.errors import DuplicateKeyError, PyMongoError
from pymongo.collection import Collection
from gridfs import GridFSBucket

from core_ai.mongo_utils import get_mongo_db


class PublicationError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def canonical_digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def operation_key(run_id, attempt_number, stage, batch_id):
    return canonical_digest([str(run_id), attempt_number, stage, str(batch_id)])


class StagedPayloads:
    INLINE_LIMIT = 2 * 1024 * 1024

    def __init__(self, collection):
        self.collection = collection
        self.blobs = GridFSBucket(collection.database, bucket_name="f4_payload_blobs") if isinstance(collection, Collection) else None

    def _load(self, document):
        if "blob_id" in document:
            try:
                return json.loads(self.blobs.open_download_stream(document["blob_id"]).read())
            except (PyMongoError, ValueError) as exc:
                raise PublicationError("affected_payload_unavailable") from exc
        return document["payload"]

    @classmethod
    def from_settings(cls):
        database = get_mongo_db()
        if database is None:
            raise PublicationError("affected_payload_unavailable")
        return cls(database[settings.F4_STAGED_PAYLOADS_COLLECTION])

    def stage(self, scope, payload):
        identity = {
            "project_id": str(scope["project_id"]),
            "run_id": str(scope["run_id"]),
            "attempt_number": scope["attempt_number"],
            "branch_sequence": scope["branch_sequence"],
            "operation_key": scope["operation_key"],
        }
        digest = canonical_digest(payload)
        payload_ref = canonical_digest({"scope": identity, "digest": digest})
        document = {
            "_id": payload_ref, "scope": identity, "digest": digest,
            "created_at": datetime.now(timezone.utc),
        }
        blob_id = None
        try:
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
            if self.blobs is not None and len(encoded) > self.INLINE_LIMIT:
                blob_id = self.blobs.upload_from_stream(
                    payload_ref, encoded, metadata={"scope": identity, "digest": digest, "payload_ref": payload_ref}
                )
                document["blob_id"] = blob_id
            else:
                document["payload"] = payload
            self.collection.insert_one(document)
        except DuplicateKeyError:
            if blob_id is not None:
                self.blobs.delete(blob_id)
            existing = self.collection.find_one({"_id": payload_ref})
            if not existing or existing["scope"] != identity or existing["digest"] != digest:
                raise PublicationError("payload_conflict")
            if canonical_digest(self._load(existing)) != digest:
                raise PublicationError("payload_conflict")
        except PyMongoError as exc:
            raise PublicationError("affected_payload_unavailable") from exc
        return {"payload_ref": payload_ref, "payload_digest": digest}

    def resolve_committed(self, item, manifest, project_id):
        try:
            document = self.collection.find_one({
                "_id": manifest["payload_ref"], "scope.project_id": str(project_id),
                "scope.run_id": item["run_id"], "scope.attempt_number": item["attempt_number"],
                "scope.branch_sequence": item["branch_sequence"],
                "scope.operation_key": manifest["operation_key"],
            })
        except PyMongoError as exc:
            raise PublicationError("affected_payload_unavailable") from exc
        if not document or document["digest"] != manifest["payload_digest"]:
            raise PublicationError("affected_payload_unavailable")
        payload = self._load(document)
        if canonical_digest(payload) != document["digest"]:
            raise PublicationError("affected_payload_unavailable")
        return payload


class ControlClient:
    def __init__(self, base_url=None, key=None, session=None):
        self.base_url = (base_url or settings.UPM_INTERNAL_URL).rstrip("/") + "/api/upm/internal/f4/"
        self.key = settings.F4_UPM_CONTROL_KEY if key is None else key
        self.session = session or requests.Session()

    def _request(self, method, path, **kwargs):
        if not self.key:
            raise PublicationError("control_unavailable")
        try:
            response = self.session.request(
                method, self.base_url + path, headers={"X-Internal-Key": self.key},
                timeout=settings.F4_CONTROL_TIMEOUT_SECONDS, **kwargs,
            )
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise PublicationError("control_unavailable") from exc
        if not isinstance(data, dict):
            raise PublicationError("control_unavailable")
        if response.status_code != 200:
            raise PublicationError(data.get("code", "control_unavailable"))
        return data

    def claim(self, scope, request_id):
        return self._request("POST", "claims/", json={**scope, "claim_request_id": request_id})

    def commit(self, scope, claim, payload, outcome, **intents):
        return self._request("POST", "commits/", json={
            **scope, "claim_id": claim["claim_id"], "claim_generation": claim["claim_generation"],
            **payload, "outcome": outcome, **intents,
        })

    def manifests(self, project_id, **filters):
        params = {"project_id": str(project_id), **filters}
        seen = set()
        while True:
            page = self._request("GET", "manifests/", params=params)
            if not isinstance(page.get("items"), list):
                raise PublicationError("control_unavailable")
            yield from page["items"]
            cursor = page.get("next_cursor")
            if not cursor:
                return
            if cursor in seen:
                raise PublicationError("control_unavailable")
            seen.add(cursor)
            params["cursor"] = cursor


def sweep_staging(collection=None, client=None):
    """Delete only old staging identities that UPM has atomically tombstoned."""
    staging = StagedPayloads.from_settings() if collection is None else StagedPayloads(collection)
    collection = staging.collection
    client = client or ControlClient()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=settings.F4_ORPHAN_GRACE_SECONDS)
    removed = 0

    def tombstone(scope, ref, digest):
        data = {key: scope[key] for key in ("project_id", "run_id", "attempt_number", "branch_sequence")}
        data.update(payload_ref=ref, payload_digest=digest)
        try:
            return bool(client._request("POST", "tombstones/", json=data).get("tombstoned"))
        except PublicationError:
            return False

    for document in collection.find({"created_at": {"$lt": cutoff},
                                     "$or": [{"next_sweep_after": {"$exists": False}}, {"next_sweep_after": {"$lte": now}}]}).limit(100):
        if tombstone(document["scope"], document["_id"], document["digest"]):
            deleted = collection.delete_one({"_id": document["_id"], "digest": document["digest"]}).deleted_count
            removed += deleted
            if deleted and "blob_id" in document:
                staging.blobs.delete(document["blob_id"])
        else:
            collection.update_one({"_id": document["_id"]}, {"$set": {"next_sweep_after": now + timedelta(days=1)}})

    # A worker may have stopped after uploading GridFS bytes but before inserting
    # the staging document. Do not delete a blob referenced by a surviving document.
    if staging.blobs is not None:
        for blob in collection.database["f4_payload_blobs.files"].find({"uploadDate": {"$lt": cutoff}}).limit(100):
            metadata = blob.get("metadata") or {}
            ref = metadata.get("payload_ref")
            if not ref or collection.find_one({"_id": ref, "blob_id": blob["_id"]}):
                continue
            existing = collection.find_one({"_id": ref})
            if existing or tombstone(metadata["scope"], ref, metadata["digest"]):
                staging.blobs.delete(blob["_id"])
    return removed
