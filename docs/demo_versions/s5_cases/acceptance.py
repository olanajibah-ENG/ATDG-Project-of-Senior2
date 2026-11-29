"""From the application environment, run with the real sandbox executor and no model credentials."""
import json
import os
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "Ai_project.settings")
import django
django.setup()

from core_ai.models.testgen import new_job
from core_ai.services.test_generation import generation, preflight, repair, results, snapshots
from core_ai.services.test_generation.languages.base import adapter_for
from core_ai.services.test_generation.llm_facade import LLMFacade
from core_ai.services.test_generation.readers import InMemoryAnalysisReader
from core_ai.services.test_generation.records import InMemoryAttemptRepo, InMemoryRecordRepo
from core_ai.services.test_generation.repo import InMemoryJobRepo
from core_ai.services.test_generation.runner import run_pass
from core_ai.services.test_generation.runs import InMemoryRunRepo
from core_ai.services.test_generation.run_stage import run_sandbox_pass
from core_ai.services.test_generation.sandbox.executor import get_executor, RunSpec
from core_ai.tests.test_generation.helpers import build_analysis

ROOT = Path(__file__).parent
BASE = "from registration import Student\n\ndef test_enroll():\n    assert Student('a').enroll('m') is True\n"
EDGE = """from registration import Student

def test_capacity():
    s = Student("a")
    for n in range(5):
        assert s.enroll(n) is True
    assert s.enroll(5) is False
    assert len(s.courses) == 5

def test_duplicate():
    s = Student("a")
    assert s.enroll("m") is True
    assert s.enroll("m") is False
    assert len(s.courses) == 1
"""
BUG = """VERDICT: suspect_code
LOCATION: registration.py::Student.enroll
EXPECTED: Refuse a sixth distinct course.
EXPLANATION: The capacity check accepts an enrollment when five courses are already present."""
executor = get_executor()
source = (ROOT / "registration.py").read_bytes()
uid = uuid4().hex[:12]
volume = executor.prepare_source(uid, {"registration.py": source})
try:
    path = "tests/generated/test_baseline.py"
    run = executor.run(RunSpec("baseline_" + uid, uid, volume, {"generated/test_baseline.py": BASE.encode()},
                               [path], 60))
    assert run.exit_code == 0, run.output
    baseline = results.reduce_coverage(run.cov_json)["files"]["registration.py"]
finally:
    executor.discard_source(volume)

report = dict(baseline_run=run.run_id, baseline=baseline, jobs=[])
for version, filename in enumerate(("01_correct.zip", "02_capacity_bug.zip"), 1):
    with ZipFile(ROOT / filename) as z:
        code = z.read("registration.py").decode()
    jobs, records, attempts, runs = InMemoryJobRepo(), InMemoryRecordRepo(), InMemoryAttemptRepo(), InMemoryRunRepo()
    snapshots.set_snapshot_repo(snapshots.InMemorySnapshotRepo())
    reader = InMemoryAnalysisReader()
    reader.add_file("src", "registration.py", analysis=build_analysis(code), content=code)
    reader.add_version("demo", version, ["src"])
    file = dict(path="registration.py", file_id="src", file_type="python")
    jid = jobs.create(new_job(user_id=1, project_id="demo", version_number=version, paths=["registration.py"],
                              levels=["edge"], files=[file]))["job_id"]
    replies = iter([EDGE, BUG] if version == 2 else [EDGE])
    facade = LLMFacade(lambda *a, **kw: {"text": next(replies), "model": "FakeModel"}, attempts)
    run_pass(jid, jobs, reader, None, datetime.utcnow(), then_generate=True, record_repo=records)
    for _ in range(35):
        job = jobs.get(jid)
        if job["status"] in ("completed", "completed_with_issues", "failed"):
            break
        if job["stage"] == "preflight":
            preflight.run_preflight_pass(jid, jobs=jobs, records=records, reader=reader, envs=None,
                                         executor=executor, adapter=adapter_for("python"))
        elif job["stage"] == "generating":
            generation.run_generation_pass(jid, jobs, records, attempts, reader, facade, datetime.utcnow())
        elif job["stage"] == "repairing":
            repair.run_repair_pass(jid, jobs=jobs, records=records, attempts=attempts, reader=reader, llm=facade)
        else:
            run_sandbox_pass(jid, jobs, records, runs, reader, executor, datetime.utcnow())
    record, = records.list(jid)
    entry = dict(version=version, job=jid, record=record["record_id"], run=record.get("run_id"),
                 status=job["status"], record_status=record["status"], reason=record["reason_code"])
    if version == 1:
        assert record["status"] == "ready" and record["evidence"], record
        contribution = record["coverage_contribution"]["files"][0]
        refusal = [i for i, line in enumerate(code.splitlines(), 1) if line.strip() == "return False"]
        assert len(refusal) == 2 and set(refusal) <= set(baseline["missing_lines"])
        assert set(refusal) <= set(contribution["covered_lines"])
        assert contribution["covered_branches"] > baseline["branches_covered"]
        entry.update(refusal_lines=refusal, contribution=contribution, final_run=job["final_run_id"])
    else:
        assert record["reason_code"] == "suspected_code_bug", record
        assert "assert s.enroll(5) is False" in record["test_code"] and not record["evidence"]
        entry.update(detail=record["reason_detail"], explanation=record["explanation"])
    report["jobs"].append(entry)
print("S5_RESULT " + json.dumps(report))
