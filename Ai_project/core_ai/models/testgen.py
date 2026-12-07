"""Documents of Feature 1 (Generate Trusted Tests), as they are stored in MongoDB.

  test_jobs      one request for tests, with its plan inside        → new_job
  test_records   one work item: a unit at a level                   → new_record
  test_attempts  one request to the language model, or one reuse    → new_attempt

Field by field: specs/001-test-job-plan/data-model.md and specs/002-unit-test-generation/data-model.md
"""
import uuid
import hashlib
from datetime import datetime


def new_job_id():
    """`job_` + 12 hexadecimal characters. This is the id used in URLs and responses."""
    return "job_" + uuid.uuid4().hex[:12]


def new_job(*, user_id, project_id, version_number, paths, levels, files, now=None):
    """A fresh job document (see specs/001-test-job-plan/data-model.md)."""
    now = now or datetime.utcnow()
    return {
        "llm_reservations": [],
        "llm_requests": 0,
        "job_id": new_job_id(),
        "user_id": str(user_id),
        "project_id": project_id,
        "version_number": version_number,
        "paths": list(paths),
        "levels": list(levels),
        "status": "pending",
        "stage": "queued",
        "files": files,
        "plan": None,
        "progress": None,
        "gate": {"deadline_at": None, "passes": 0},
        "error": None,
        "created_at": now,
        "updated_at": now,
    }


def new_record(job_id, unit, level, now=None):
    now = now or datetime.utcnow()
    record = {
        "record_id": "t_" + uuid.uuid4().hex[:10],
        "job_id": job_id,
        "unit_id": unit["id"],
        "file": unit["file"],
        "level": level,
        "status": "pending",
        "reason_code": None,
        "reason_detail": None,
        "test_path": None,
        "test_code": None,
        "body_hash": unit.get("body_hash"),
        "model": None,
        "prompt_version": None,
        "reused": False,
        # S4: every write of the test, and the repair bookkeeping
        "attempts": [],
        "attempts_used": 0,
        "explanation": None,
        "fwo_repaired": False,
        "last_rejection": None,
        "repair_closed": False,
        "created_at": now,
        "updated_at": now,
    }
    if "group_id" in unit:
        record.update(
            record_id="t_" + hashlib.sha256(f"{job_id}:{unit['group_id']}".encode("utf-8")).hexdigest(),
            group_id=unit["group_id"], entry_unit_id=unit["entry_unit_id"],
            member_unit_ids=list(unit["member_unit_ids"]), covered_unit_ids=[],
        )
    return record


def new_attempt(*, job_id, record_id, unit_id, level, purpose, prompt_version, request_hash, now=None, eval_tag=None):
    return {
        "attempt_id": "a_" + uuid.uuid4().hex[:10],
        "job_id": job_id,
        "record_id": record_id,
        "unit_id": unit_id,
        "level": level,
        "purpose": purpose,
        "prompt_version": prompt_version,
        "request_hash": request_hash,
        **({"eval_tag": eval_tag} if eval_tag else {}),
        "reused": False,
        "model": None,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "duration_ms": 0,
        "outcome": None,
        "answer_text": None,
        "validation": None,
        "created_at": now or datetime.utcnow(),
    }
