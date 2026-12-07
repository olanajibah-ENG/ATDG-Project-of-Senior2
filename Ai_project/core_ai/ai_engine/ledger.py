import logging

from pymongo.errors import ConnectionFailure, PyMongoError

from core_ai.mongo_utils import get_mongo_db


logger = logging.getLogger(__name__)


class QuotaLedger:
    def __init__(self, database=get_mongo_db):
        self._database = database
        self._collection = None
        self._daily_indexed = False

    def _usage(self):
        if self._collection is None:
            database = self._database()
            if database is None:
                raise ConnectionFailure("Usage ledger database unavailable")
            collection = database["llm_usage"]
            collection.create_index("job_id")
            self._collection = collection
        return self._collection

    def append(self, entry: dict) -> None:
        try:
            self._usage().insert_one(entry.copy())
        except PyMongoError:
            correlation = {
                key: entry[key]
                for key in ("owner_id", "feature", "purpose", "job_id", "record_id", "attempt", "model")
            }
            logger.exception("llm_usage_write_failed %s", correlation, extra={"usage_context": correlation})

    def for_job(self, job_id: str):
        return self._usage().find({"job_id": job_id})

    def daily_usage(self, owner_id, window_start, window_end):
        collection = self._usage()
        if not self._daily_indexed:
            collection.create_index([("owner_id", 1), ("status", 1), ("created_at", 1)])
            self._daily_indexed = True
        token_fields = ("input_tokens", "output_tokens")
        totals = {"_id": None, "requests": {"$sum": 1}}
        for field in token_fields:
            totals[field] = {"$sum": f"${field}"}
            totals[f"{field}_known"] = {"$sum": {"$cond": [
                {"$in": [{"$type": f"${field}"}, ["int", "long"]]}, 1, 0,
            ]}}
        daily = next(collection.aggregate([
            {"$match": {
                "owner_id": owner_id, "status": "ok",
                "created_at": {"$gte": window_start, "$lt": window_end},
            }},
            {"$group": totals},
        ]), None)
        if daily is None:
            return {"requests": 0, "input_tokens": 0, "output_tokens": 0}
        return {
            "requests": daily["requests"],
            **{field: daily[field] if daily[f"{field}_known"] == daily["requests"] else None
               for field in token_fields},
        }
