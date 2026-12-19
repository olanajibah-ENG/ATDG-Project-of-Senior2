"""Project-scoped reads of coverage snapshots published by S4."""

from copy import deepcopy
from datetime import timedelta, timezone


_HISTORY_FIELDS = (
    "snapshot_id",
    "project_id",
    "version_number",
    "commit",
    "created_at",
    "line_pct",
    "branch_pct",
    "source",
    "partial",
)
_HISTORY_PROJECTION = {**dict.fromkeys(_HISTORY_FIELDS, 1), "_id": 0}
_HISTORY_SORT = [("created_at", 1), ("snapshot_id", 1)]


def _utc(value):
    """S4 stores naive UTC datetimes. Accept aware UTC or offset bounds too."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class CoverageRepository:
    def __init__(self, collection, affected_reader=None):
        self._collection = collection
        self._affected_reader = affected_reader

    @classmethod
    def from_settings(cls):
        from django.conf import settings
        from pymongo.errors import ConnectionFailure

        from core_ai.mongo_utils import get_mongo_db

        db = get_mongo_db()
        if db is None:
            raise ConnectionFailure("Coverage snapshot database is unavailable.")
        from core_ai.services.affected_tests.read_model import coverage_points
        return cls(db[settings.TEST_COVERAGE_SNAPSHOTS_COLLECTION], coverage_points)

    def list_history(self, project_id, *, from_time=None, to_time=None, source=None):
        query = {"project_id": project_id}
        if source is not None:
            query["source"] = source

        time_range = {}
        if from_time is not None:
            lower = _utc(from_time)
            # BSON stores milliseconds. A sub-millisecond lower bound rounds up.
            remainder = lower.microsecond % 1000
            if remainder:
                lower += timedelta(microseconds=1000 - remainder)
            time_range["$gte"] = lower
        if to_time is not None:
            time_range["$lte"] = _utc(to_time)
        if time_range:
            query["created_at"] = time_range

        rows = [row for row in self._collection.find(query, _HISTORY_PROJECTION).sort(_HISTORY_SORT)
                if row.get("source") != "affected"]
        if self._affected_reader and source in (None, "affected"):
            for point in self._affected_reader(project_id):
                timestamp = _utc(point["created_at"])
                if from_time is not None and timestamp < _utc(from_time):
                    continue
                if to_time is not None and timestamp > _utc(to_time):
                    continue
                rows.append(point)
            rows.sort(key=lambda row: (_utc(row["created_at"]), row["snapshot_id"]))
        return rows

    def get_snapshot(self, project_id, snapshot_id):
        snapshot = self._collection.find_one(
            {"project_id": project_id, "snapshot_id": snapshot_id}, {"_id": 0},
        )
        if snapshot and snapshot.get("source") != "affected":
            return snapshot
        if self._affected_reader:
            return next(iter(self._affected_reader(project_id, snapshot_id=snapshot_id)), None)
        return None


class InMemoryCoverageRepository:
    def __init__(self, snapshots=()):
        self._snapshots = deepcopy(list(snapshots))

    def list_history(self, project_id, *, from_time=None, to_time=None, source=None):
        lower = _utc(from_time) if from_time is not None else None
        upper = _utc(to_time) if to_time is not None else None
        history = []
        for snapshot in self._snapshots:
            if snapshot["project_id"] != project_id:
                continue
            if source is not None and snapshot.get("source") != source:
                continue
            timestamp = _utc(snapshot["created_at"])
            if lower is not None and timestamp < lower:
                continue
            if upper is not None and timestamp > upper:
                continue
            history.append({key: snapshot[key] for key in _HISTORY_FIELDS if key in snapshot})

        history.sort(key=lambda point: (_utc(point["created_at"]), point["snapshot_id"]))
        return deepcopy(history)

    def get_snapshot(self, project_id, snapshot_id):
        for snapshot in self._snapshots:
            if snapshot["project_id"] == project_id and snapshot["snapshot_id"] == snapshot_id:
                return deepcopy({key: value for key, value in snapshot.items() if key != "_id"})
        return None
