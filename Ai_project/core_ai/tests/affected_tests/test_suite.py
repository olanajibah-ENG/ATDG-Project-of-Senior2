from unittest.mock import patch
from core_ai.services.affected_tests.suite_adapter import execute_suite


def record(rid, unit):
    return {"record_id": rid, "unit_id": unit, "level": "unit", "test_path": f"tests/generated/{rid}.py"}


def observation(rid, passed=1, failed=0):
    return {"record_id": rid, "passed": passed, "failed": failed, "errors": 0, "skipped": 0}


def measurement(run, rows, covered=4, exit_code=0):
    return run, {"records": rows}, {"files": {"module.py": {
        "statements": 4, "covered": covered, "branches": 0, "branches_covered": 0, "missing_lines": [],
    }}}, exit_code


def test_subset_row_incomplete_escalates_once():
    first, second = record("one", "module.py::one"), record("two", "module.py::two")
    impact = {"mode": "subset", "reasons": [], "mappings": [{"path": "module.py"}],
              "affected_units": ["module.py::one"]}
    with patch("core_ai.services.affected_tests.suite_adapter._measure", side_effect=[
        measurement("subset", [observation("one")], covered=2),
        measurement("full", [observation("one"), observation("two")]),
    ]) as measure:
        result = execute_suite(None, "volume", [first, second], [first], impact,
                               {"module.py"}, ["module.py::one", "module.py::two"], None)
    assert result["mode"] == "full"
    assert result["fallback_reasons"] == ["coverage_evidence_incomplete"]
    assert result["coverage"]["totals"]["line_pct"] == 100
    assert measure.call_count == 2


def test_full_regression_rerun_excludes_and_remeasures():
    first, second = record("one", "module.py::one"), record("two", "module.py::two")
    impact = {"mode": "full", "reasons": ["baseline_unavailable"], "mappings": [],
              "affected_units": []}
    failed = [observation("one", 0, 1), observation("two")]
    with patch("core_ai.services.affected_tests.suite_adapter._measure", side_effect=[
        measurement("first", failed, exit_code=1),
        measurement("check1", failed, exit_code=1),
        measurement("check2", failed, exit_code=1),
        measurement("final", [observation("two")], covered=2),
    ]):
        result = execute_suite(None, "volume", [first, second], [], impact,
                               {"module.py"}, ["module.py::one", "module.py::two"], None)
    assert result["excluded_records"] == [{"record_id": "one", "reason": "regression_possible"}]
    assert result["coverage"]["totals"]["line_pct"] == 50

import os
from datetime import datetime
import json
from uuid import uuid4

import pytest
from pymongo import MongoClient


@pytest.mark.skipif(not os.environ.get("F4_TEST_MONGO_URI") or os.environ.get("F4_REAL_SANDBOX") != "1",
                    reason="requires disposable Mongo and real sandbox")
def test_real_cross_job_suite_with_colliding_test_names():
    from hashlib import sha256
    from django.conf import settings
    from core_ai.services.affected_tests.suite_adapter import execute_general
    from core_ai.services.test_generation.readers import InMemoryAnalysisReader
    from core_ai.services.test_generation.sandbox.docker_executor import DockerSandboxExecutor

    handoff = json.loads(os.environ['F4_LIVE_HANDOFF']) if os.environ.get('F4_LIVE_HANDOFF') else None
    project = handoff['project_id'] if handoff else str(uuid4())
    version = handoff['head_version'] if handoff else 1
    client = MongoClient(os.environ["F4_TEST_MONGO_URI"], serverSelectionTimeoutMS=5000)
    database = os.environ["F4_LIVE_DB"] if handoff else f"f4_suite_test_{uuid4().hex}"
    db = client[database]
    reader = InMemoryAnalysisReader()
    reader.add_file("module", "module.py", content="def one():\n    return 1\n\ndef two():\n    return 2\n",
                    analysis={"class_diagram_data": {"module_functions": [
                        {"name": "one", "body": "return 1", "line_start": 1, "line_end": 2, "parameters": []},
                        {"name": "two", "body": "return 2", "line_start": 4, "line_end": 5, "parameters": []},
                    ]}})
    reader.add_version(project, version, ["module"])
    try:
        for index, name in enumerate(("one", "two"), 1):
            job_id = f"job-{index}"
            db[settings.TEST_JOBS_COLLECTION].insert_one({
                "job_id": job_id, "project_id": project, "version_number": version, "status": "completed",
            })
            code = f"from module import {name}\ndef test_value():\n    assert {name}() == {index}\n"
            db[settings.TEST_RECORDS_COLLECTION].insert_one({
                "record_id": f"record-{index}", "job_id": job_id, "unit_id": f"module.py::{name}",
                "file": "module.py", "status": "ready", "level": "unit",
                "test_path": "tests/generated/test_value.py", "test_code": code,
                "evidence": {"version_number": version, "test_sha256": sha256(code.encode()).hexdigest(),
                             "tests": 1, "passed": 1, "accepted_at": datetime.utcnow()},
            })
        if handoff:
            from core_ai.services.affected_tests.publication import ControlClient, StagedPayloads
            from core_ai.services.affected_tests.runner import run_general
            control = ControlClient(os.environ["F4_LIVE_UPM_URL"], os.environ["F4_LIVE_UPM_KEY"])
            staging = StagedPayloads(db[settings.F4_STAGED_PAYLOADS_COLLECTION])
            receipt = run_general(handoff, client=control, staging=staging,
                                  execute=lambda data, baseline: execute_general(
                                      data, baseline, reader=reader, executor=DockerSandboxExecutor(), db=db))
            assert receipt["outcome"]["status"] == "completed"
            item, = list(control.manifests(project, run_id=handoff["run_id"], include="coverage"))
            manifest, = item["manifests"]
            result = staging.resolve_committed(item, manifest, project)
        else:
            result = execute_general({"project_id": project, "head_version": version}, None,
                                     reader=reader, executor=DockerSandboxExecutor(), db=db)
        assert result["coverage"] is not None, result
        assert result["coverage"]["totals"]["line_pct"] == 100
        assert len(result["selected_records"]) == 2
        assert len({row["test_path"] for row in result["selected_records"]}) == 2
        assert all(row["passed"] == 1 for row in result["history"][-1]["outcomes"])
    finally:
        if not handoff:
            client.drop_database(database)
        client.close()

def test_flaky_record_excluded_when_rerun_changes():
    first, second = record("one", "module.py::one"), record("two", "module.py::two")
    impact = {"mode": "full", "reasons": [], "mappings": [], "affected_units": []}
    failed = [observation("one", 0, 1), observation("two")]
    passed = [observation("one"), observation("two")]
    with patch("core_ai.services.affected_tests.suite_adapter._measure", side_effect=[
        measurement("first", failed, exit_code=1),
        measurement("check1", passed),
        measurement("check2", failed, exit_code=1),
        measurement("final", [observation("two")], covered=2),
    ]):
        result = execute_suite(None, "volume", [first, second], [], impact,
                               {"module.py"}, ["module.py::one", "module.py::two"], None)
    assert result["excluded_records"] == [{"record_id": "one", "reason": "flaky"}]


@pytest.mark.skipif(not os.environ.get("F4_TEST_MONGO_URI") or os.environ.get("F4_REAL_SANDBOX") != "1",
                    reason="requires disposable Mongo and real sandbox")
def test_real_subset_carries_unchanged_baseline_only():
    from hashlib import sha256
    from django.conf import settings
    from core_ai.services.affected_tests.suite_adapter import execute_general
    from core_ai.services.test_generation.readers import InMemoryAnalysisReader
    from core_ai.services.test_generation.sandbox.docker_executor import DockerSandboxExecutor

    project = str(uuid4())
    client = MongoClient(os.environ["F4_TEST_MONGO_URI"], serverSelectionTimeoutMS=5000)
    database = f"f4_subset_test_{uuid4().hex}"
    db = client[database]
    reader = InMemoryAnalysisReader()
    for version in (1, 2):
        for path, name, expression in (("a.py", "one", "1" if version == 1 else "1 + 0"), ("b.py", "two", "2")):
            fid = f"{version}-{path}"
            reader.add_file(fid, path, content=f"def {name}():\n    return {expression}\n",
                            analysis={"class_diagram_data": {"module_functions": [
                                {"name": name, "body": f"return {expression}", "line_start": 1, "line_end": 2,
                                 "parameters": [], "decorators": [], "is_async": False},
                            ]}})
        reader.add_version(project, version, [f"{version}-a.py", f"{version}-b.py"])
    try:
        for index, (path, name) in enumerate((("a.py", "one"), ("b.py", "two")), 1):
            job_id = f"base-job-{index}"
            db[settings.TEST_JOBS_COLLECTION].insert_one({"job_id": job_id, "project_id": project,
                                                        "version_number": 1, "status": "completed"})
            code = f"from {path[:-3]} import {name}\ndef test_value():\n    assert {name}() == {index}\n"
            db[settings.TEST_RECORDS_COLLECTION].insert_one({
                "record_id": f"record-{index}", "job_id": job_id, "unit_id": f"{path}::{name}",
                "file": path, "status": "ready", "level": "unit",
                "test_path": "tests/generated/test_value.py", "test_code": code,
                "evidence": {"version_number": 1, "test_sha256": sha256(code.encode()).hexdigest(),
                             "tests": 1, "passed": 1, "accepted_at": datetime.utcnow()},
            })
        baseline = {"files": [{"file": path, "statements": 2, "covered": 2, "branches": 0, "branches_covered": 0,
                               "line_pct": 100, "branch_pct": 100} for path in ("a.py", "b.py")]}
        handoff = {"project_id": project, "head_version": 2, "change_metadata": {
            "base_version": 1, "baseline_available": True, "ancestry_verified": True, "compare_complete": True,
            "ancestry_versions": [1, 2], "files": [
                {"path": "a.py", "status": "modified", "patch": "@@ -2 +2 @@\n-    return 1\n+    return 1 + 0"}
            ],
        }}
        result = execute_general(handoff, baseline, reader=reader, executor=DockerSandboxExecutor(), db=db)
        assert result["mode"] == "subset", result
        assert len(result["history"]) == 1
        assert [row["record_id"] for row in result["history"][0]["outcomes"]] == ["record-1"]
        rows = {row["file"]: row for row in result["coverage"]["files"]}
        assert rows["a.py"]["provenance"] == "subset"
        assert rows["b.py"]["provenance"] == "carried_forward"
        assert result["coverage"]["totals"]["line_pct"] == 100
    finally:
        client.drop_database(database)
        client.close()
