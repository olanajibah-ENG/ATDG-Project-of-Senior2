import hashlib
import json
from datetime import datetime

import pytest

from core_ai.services.test_generation import assembler, repair
from core_ai.services.test_generation.generation import run_generation_pass
from core_ai.services.test_generation.languages.base import PythonAdapter
from core_ai.services.test_generation.llm_facade import LLMFacade
from core_ai.services.test_generation.run_stage import run_sandbox_pass
from core_ai.services.test_generation.runner import run_pass
from core_ai.services.test_generation.strategies import STRATEGIES
from core_ai.services.test_generation.validation.validator import validate
from core_ai.tests.test_generation.helpers import build_analysis
from core_ai.tests.test_generation.test_planner import _graph, _ready
from core_ai.services.test_generation.planner import build_plan


def test_integration_strategy_rebuilds_the_group_context_and_uses_group_names():
    ready = _ready({"game.py": "game.py"})
    plan, _ = build_plan(ready, [], ["integration"], _graph(ready))
    entry = "game.py::Student.enroll"
    group = next(group for group in plan["integration_groups"] if group["entry_unit_id"] == entry)
    adapter = PythonAdapter()
    strategy = STRATEGIES["integration"]()
    context = strategy.build_context(group, dict(ready), adapter)
    assert [member["unit"]["id"] for member in context["members"]] == group["member_unit_ids"]
    assert all(member["unit"]["body"] for member in context["members"])
    _, prompt = strategy.build_prompt(context, adapter)
    assert "Do not replace, patch or spy on any local group member" in prompt
    expected_stem = f"test_Student_enroll_{group['group_id']}__integration"
    assert f"{expected_stem}_<n>" in prompt
    assert assembler.test_path(entry, "integration", group_id=group["group_id"]) == (
        f"tests/generated/integration/{expected_stem}.py"
    )
    answer = (
        "from game import Student\n"
        "def test_enrollment():\n"
        "    student = Student('Ada')\n"
        "    assert student.enroll(object())\n"
    )
    result = validate(answer, unit_id=entry, level="integration", context=context, allowed_roots={"game"})
    assert result.ok
    assert f"def {expected_stem}_1(" in result.code


def test_integration_patches_a_planned_external_but_cannot_replace_a_local_member():
    template = (
        "import game\n"
        "def test_entry(monkeypatch):\n"
        "    monkeypatch.setattr({target}, lambda *args: True)\n"
        "    assert game.enroll()\n"
    )
    args = {
        "unit_id": "game.py::enroll", "level": "integration", "allowed_roots": {"game"},
        "context": {"group_id": "example", "mock_targets": [{"patch_target": "game.client.get"}]},
    }
    assert validate(template.format(target='"game.client.get"'), **args).ok
    result = validate(template.format(target='game.Course, "add_student"'), **args)
    assert not result.ok
    assert "game.Course.add_student" in result.reason_detail


@pytest.mark.parametrize("call_lines", [[3, 6, 7], [6, 7]], ids=["both-members", "entry-only"])
def test_enrollment_group_reaches_ready_with_bound_call_evidence(
    repo, reader, records, attempts, runs, sandbox, call_lines,
):
    source = (
        "class Course:\n"
        "    def add_student(self, student):\n"
        "        self.student = student\n"
        "class Student:\n"
        "    def enroll(self, course: Course):\n"
        "        self.course = course\n"
        "        course.add_student(self)\n"
    )
    answer = (
        "from enrollment import Course, Student\n"
        "def test_relationship():\n"
        "    student, course = Student(), Course()\n"
        "    student.enroll(course)\n"
        "    assert student.course is course\n"
        "    assert course.student is student\n"
    )
    from core_ai.models.testgen import new_job

    reader.add_file("source", "enrollment.py", analysis=build_analysis(source), content=source)
    reader.add_version("project", 1, ["source"])
    job = new_job(user_id=1, project_id="project", version_number=1, paths=[], levels=["integration"],
                  files=[{"path": "enrollment.py", "file_id": "source", "file_type": "python"}])
    repo.create(job)
    job_id = job["job_id"]
    now = datetime(2026, 12, 2)
    run_pass(job_id, repo, reader, None, now, then_generate=True, record_repo=records)
    llm = LLMFacade(lambda *args, **kwargs: {"text": answer}, attempts)
    for _ in range(2):
        run_generation_pass(job_id, repo, records, attempts, reader, llm, now)
    record, = records.list(job_id)
    assert record["status"] == "generated"

    original_run = sandbox.run

    def run_with_evidence(spec):
        output = original_run(spec)
        if spec.mode == "full" and spec.evidence_version is not None:
            path = record["test_path"].removeprefix("tests/")
            output.call_lines_json = json.dumps({
                "schema_version": 1, "run_id": spec.run_id, "version_number": spec.evidence_version,
                "test_sha256": hashlib.sha256(spec.test_files[path]).hexdigest(),
                "files": {"enrollment.py": call_lines},
            })
        return output

    sandbox.run = run_with_evidence
    run_sandbox_pass(job_id, repo, records, runs, reader, sandbox, now)
    accepted = records.get(record["record_id"])
    if 3 in call_lines:
        assert accepted["status"] == "ready"
        assert accepted["covered_unit_ids"] == [
            "enrollment.py::Course.add_student", "enrollment.py::Student.enroll",
        ]
    else:
        repair_model = LLMFacade(lambda *args, **kwargs: {"text": "invalid repair"}, attempts)
        for _ in range(10):
            job = repo.get(job_id)
            if job["status"].startswith("completed"):
                break
            if job["stage"] == "repairing":
                repair.run_repair_pass(
                    job_id, jobs=repo, records=records, attempts=attempts, reader=reader, llm=repair_model,
                )
            else:
                run_sandbox_pass(job_id, repo, records, runs, reader, sandbox, now)
        failed = records.get(record["record_id"])
        assert repo.get(job_id)["status"] == "completed_with_issues"
        assert (failed["status"], failed["reason_code"]) == ("test_failed", "integration_coverage_missing")
        assert failed["covered_unit_ids"] == [] and failed["evidence"] is None
        assert failed["attempts_used"] == 2
