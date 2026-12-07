"""Persist and execute isolated reruns of accepted records."""

import copy
import logging
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import datetime, timedelta
from uuid import uuid4

from django.conf import settings
from pymongo import ReturnDocument

from . import errors, results
from .acceptance import test_sha256
from .languages.python_adapter import expected_test_names
from .sandbox import workspace
from .sandbox.executor import RunSpec
from .statuses import JobStatus, RecordStatus


logger = logging.getLogger(__name__)


def _error(code, message):
    return {"code": code, "message": message, "details": {}}


def require_eligible(job):
    if job["status"] not in (JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_ISSUES):
        raise errors.ApiError(409, "job_not_subset_eligible", "The job is not eligible for a subset run.")


def create_run(job, payload, records, repo):
    require_eligible(job)
    if not isinstance(payload, Mapping):
        raise errors.ApiError(400, "invalid_subset_selection", "Select distinct ready records from this job.")
    ids = payload.get("record_ids")
    if (payload.get("mode") != "subset" or not isinstance(ids, list) or not ids
            or any(not isinstance(record_id, str) or not record_id for record_id in ids)
            or len(ids) != len(set(ids))):
        raise errors.ApiError(400, "invalid_subset_selection", "Select distinct ready records from this job.")
    by_id = {record["record_id"]: record for record in records.list(job["job_id"], status=RecordStatus.READY)}
    selection = []
    for record_id in ids:
        record = by_id.get(record_id, {})
        evidence = record.get("evidence") or {}
        digest = evidence.get("test_sha256")
        if (not record.get("file") or not record.get("test_path") or not isinstance(digest, str) or len(digest) != 64
                or evidence.get("version_number") != job["version_number"]):
            raise errors.ApiError(400, "invalid_subset_selection", "Select distinct ready records with acceptance evidence.")
        selection.append({
            "record_id": record_id, "file": record["file"],
            "test_path": record["test_path"], "test_sha256": digest,
        })
    now = datetime.utcnow()
    return repo.create({
        "run_id": "sub_" + uuid4().hex, "job_id": job["job_id"], "mode": "subset",
        "record_ids": ids, "selection": selection, "version_number": job["version_number"],
        "status": "queued", "results": None, "error": None, "created_at": now, "updated_at": now,
    })


def response(run, *, queued=False):
    fields = ("run_id", "mode", "record_ids", "status")
    if not queued:
        fields += ("results", "error")
    return {field: run[field] for field in fields}


class MongoSubsetRunRepo:
    def __init__(self, collection=None):
        self._collection = collection

    def _col(self):
        if self._collection is None:
            from core_ai.mongo_utils import get_mongo_db

            self._collection = get_mongo_db()["test_subset_runs"]
        return self._collection

    def create(self, run):
        self._col().insert_one({"_id": run["run_id"], **copy.deepcopy(run)})
        return run

    def get(self, run_id):
        return self._col().find_one({"_id": run_id}, {"_id": 0})

    def claim(self, run_id, token, now, deadline):
        return self._col().find_one_and_update(
            {"_id": run_id, "$or": [{"status": "queued"}, {"status": "running", "lease_until": {"$lte": now}}]},
            {"$set": {"status": "running", "lease_token": token, "lease_until": deadline, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )

    def finish(self, run_id, token, *, data=None, error=None):
        now = datetime.utcnow()
        self._col().update_one(
            {"_id": run_id, "status": "running", "lease_token": token},
            {"$set": {"status": "failed" if error else "completed", "results": data,
                      "error": error, "finished_at": now, "updated_at": now},
             "$unset": {"lease_token": "", "lease_until": ""}},
        )


def _record_outcomes(cases, selected):
    owners = defaultdict(list)
    totals = {}
    for record in selected:
        path = workspace.tests_dir_path(record["test_path"])
        module = path.removesuffix(".py").replace("/", ".")
        for name in expected_test_names(record["test_code"]):
            owners[name].append((record["record_id"], module))
        totals[record["record_id"]] = Counter()
    for case in cases:
        targets = owners[results._base_name(case["name"])]
        if len(targets) != 1:
            targets = [(record_id, module) for record_id, module in targets
                       if case["classname"] == module or case["classname"].endswith("." + module)]
        if len(targets) != 1:
            return None
        totals[targets[0][0]][case["outcome"]] += 1
    if not all(totals.values()):
        return None
    return {"records": [
        {
            "record_id": record["record_id"], "test_sha256": record["test_sha256"],
            "passed": totals[record["record_id"]]["passed"], "failed": totals[record["record_id"]]["failed"],
            "errors": totals[record["record_id"]]["error"], "skipped": totals[record["record_id"]]["skipped"],
        }
        for record in selected
    ]}


def execute(run_id, *, repo, jobs, records, reader, executor):
    token = uuid4().hex
    now = datetime.utcnow()
    timeout = settings.TESTGEN_SANDBOX_FINAL_MAX_SECONDS
    run = repo.claim(run_id, token, now, now + timedelta(seconds=timeout + 120))
    if run is None:
        existing = repo.get(run_id)
        if existing and existing["status"] == "running":
            return max(1, int((existing["lease_until"] - now).total_seconds()) + 1)
        return None
    execution_error = _error("subset_execution_failed", "The sandbox did not return usable test outcomes.")
    try:
        data, error = _run_selected(run, token, jobs, records, reader, executor, timeout)
    except Exception:
        logger.exception("Subset run %s did not return usable outcomes", run_id)
        data, error = None, execution_error
    repo.finish(run_id, token, data=data, error=error)
    return None


def _run_selected(run, token, jobs, records, reader, executor, timeout):
    artifact_error = _error("subset_artifact_unavailable", "The selected test artifact could not be verified.")
    job = jobs.get(run["job_id"])
    if not job or job["version_number"] != run["version_number"]:
        return None, artifact_error
    selected = []
    for item in run["selection"]:
        record = records.get(item["record_id"]) or {}
        code = record.get("test_code")
        if (record.get("job_id") != run["job_id"] or not isinstance(code, str) or not code
                or not item.get("test_path") or not item.get("file")
                or test_sha256(code) != item.get("test_sha256")):
            return None, artifact_error
        selected.append({**item, "test_code": code})

    attempt_id = f"{run['run_id']}_{token[:12]}"
    source = workspace.version_files(reader, job)
    if not source or any(item["file"] not in source for item in selected):
        return None, artifact_error
    volume = executor.prepare_source(attempt_id, source)
    try:
        output = executor.run(RunSpec(
            run_id=attempt_id, job_id=job["job_id"], src_volume=volume,
            env_volume=(job.get("preflight") or {}).get("volume"),
            test_files=workspace.record_test_files(selected), test_paths=[item["test_path"] for item in selected],
            timeout_s=timeout, with_coverage=False,
        ))
        if output.started and not output.timed_out and not output.oom_killed and output.exit_code in (0, 1):
            data = _record_outcomes(results.parse_junit(output.junit_xml) or (), selected)
            if data is not None:
                return data, None
        return None, _error("subset_execution_failed", "The sandbox did not return usable test outcomes.")
    finally:
        try:
            executor.discard_source(volume)
        except Exception:
            logger.exception("Unable to discard subset source volume for %s", run["run_id"])
