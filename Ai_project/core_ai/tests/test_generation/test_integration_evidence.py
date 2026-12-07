import json
from types import SimpleNamespace

import pytest

from core_ai.services.test_generation.acceptance import NotAcceptable, accept
from core_ai.services.test_generation.acceptance import test_sha256 as body_hash
from core_ai.services.test_generation.integration_evidence import verify_call_evidence
from core_ai.services.test_generation.results import Verdict


SOURCE = """class Course:
    def add(self):
        return True

def enroll(course):
    def nested():
        return 'nested'
    return course.add()
"""


def test_call_report_is_bound_to_attempt_and_ignores_nested_bodies():
    record = {
        "test_code": "def test_enroll(): pass",
        "member_unit_ids": ["game.py::enroll", "game.py::Course.add"],
    }
    job = {"version_number": 2, "files": [{"path": "game.py", "file_id": "file1"}]}
    reader = SimpleNamespace(content_of=lambda file_id: SOURCE)
    report = {
        "schema_version": 1, "run_id": "run1", "version_number": 2,
        "test_sha256": body_hash(record["test_code"]), "files": {"game.py": [2, 3, 5, 6, 7]},
    }

    def verify():
        return verify_call_evidence(json.dumps(report), reader=reader, job=job, record=record, run_id="run1")

    assert verify()[1] == ["game.py::Course.add"]
    report["files"]["game.py"].append(8)
    assert verify()[1] == ["game.py::Course.add", "game.py::enroll"]
    for key, wrong in [("run_id", "other"), ("version_number", 3), ("test_sha256", "other")]:
        correct = report[key]
        report[key] = wrong
        assert verify() == (None, [])
        report[key] = correct


def test_acceptance_gate_requires_entry_and_another_member_and_publishes_sorted_evidence():
    entry, callee = "game.py::enroll", "game.py::Course.add"
    record = {
        "record_id": "t1", "group_id": "group", "entry_unit_id": entry,
        "member_unit_ids": [entry, callee], "test_code": "def test_enroll(): pass",
    }
    writes = {}
    repo = SimpleNamespace(accept_ready=lambda record_id, fields: writes.update({record_id: fields}))
    args = {
        "job": {"version_number": 2}, "run_id": "run1",
        "verdict": Verdict("ready", tests=[{"outcome": "passed"}]), "duration_s": 0.1,
    }

    with pytest.raises(NotAcceptable):
        accept(repo, record, **args, covered_unit_ids=[entry])
    assert writes == {}
    accept(repo, record, **args, covered_unit_ids=[entry, callee])
    assert writes["t1"]["covered_unit_ids"] == [callee, entry]
    assert writes["t1"]["evidence"]["call_lines_run_id"] == "run1"
