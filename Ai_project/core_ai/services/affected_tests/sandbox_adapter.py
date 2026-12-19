"""Narrow F1 adapter for the opt-in F4 vertical fixture."""
from pathlib import PurePosixPath
from uuid import uuid4

from django.conf import settings

from core_ai.services.test_generation import coverage, results
from .impact import calculate_impact
from .impact_adapter import analysis_side
from core_ai.services.test_generation.acceptance import test_sha256
from core_ai.services.test_generation.languages.python_adapter import expected_test_names, is_python
from core_ai.services.test_generation.repo import get_job_repo
from core_ai.services.test_generation.records import get_record_repo
from core_ai.services.test_generation.readers import get_reader
from core_ai.services.test_generation.sandbox import workspace
from core_ai.services.test_generation.sandbox.executor import RunRequest, get_executor


class FixtureUnavailable(Exception):
    pass


class FixtureSandboxUnavailable(Exception):
    pass


def _relative(path):
    parsed = PurePosixPath(path)
    return bool(path and not parsed.is_absolute() and ".." not in parsed.parts and "\\" not in path
                and str(parsed) == path)


def execute_fixture(handoff, record_id, *, jobs=None, records=None, reader=None, executor=None):
    jobs = jobs if jobs is not None else get_job_repo()
    records = records if records is not None else get_record_repo()
    reader = reader if reader is not None else get_reader()
    executor = executor if executor is not None else get_executor()
    record = records.get(record_id)
    job = jobs.get(record["job_id"]) if record else None
    if not record or not job or job["project_id"] != handoff["project_id"] or job["version_number"] != handoff["head_version"]:
        raise FixtureUnavailable("Fixture record must belong to the pinned head")
    evidence = record.get("evidence") or {}
    code, path = record.get("test_code"), record.get("test_path")
    if (
        record.get("status") != "ready" or record.get("level") != "unit"
        or job.get("status") not in ("completed", "completed_with_issues")
        or not isinstance(code, str) or not isinstance(path, str) or not _relative(path)
        or not path.startswith("tests/generated/") or not path.endswith(".py")
        or evidence.get("version_number") != handoff["head_version"]
        or evidence.get("test_sha256") != test_sha256(code)
    ):
        raise FixtureUnavailable("Fixture record lacks trusted acceptance evidence")
    entries = reader.files_of_version(handoff["project_id"], handoff["head_version"])
    source = workspace.version_files(reader, job)
    if not source or len(source) != len(entries) or record["file"] not in source or not all(_relative(p) for p in source):
        raise FixtureUnavailable("Pinned fixture source is incomplete")

    # Prove the fixture really measures the whole eligible unit suite.
    head = analysis_side(reader, handoff["project_id"], handoff["head_version"])
    if head["incomplete_units"]:
        raise FixtureUnavailable("Required fixture analysis is missing")
    if head["eligible_units"] != [record.get("unit_id")]:
        raise FixtureUnavailable("The fixture must have exactly one planned unit")
    change = handoff.get("change_metadata") or {}
    base = analysis_side(reader, handoff["project_id"], change.get("base_version"))
    impact = calculate_impact(change.get("files", []), base, head, eligible_units=head["eligible_units"],
                              compare_complete=change.get("compare_complete", False),
                              baseline_available=change.get("baseline_available", False),
                              ancestry_verified=change.get("ancestry_verified", False),
                              force_push=change.get("force_push", False))
    python_paths = {entry["path"] for entry in entries if is_python(entry.get("file_type"), entry["path"])}

    run_id = f"f4_{uuid4().hex}"
    try:
        volume = executor.prepare_source(run_id, source)
    except Exception as exc:
        raise FixtureSandboxUnavailable from exc
    try:
        output = executor.run(RunRequest(
            run_id=run_id, job_id=run_id, src_volume=volume,
            env_volume=(job.get("preflight") or {}).get("volume"),
            test_files=workspace.record_test_files([record]), test_paths=[path],
            timeout_s=settings.TESTGEN_SANDBOX_FINAL_MAX_SECONDS, with_coverage=True,
        ))
    except Exception as exc:
        raise FixtureSandboxUnavailable from exc
    finally:
        executor.discard_source(volume)

    cases = results.parse_junit(output.junit_xml)
    expected = set(expected_test_names(code))
    actual = {results._base_name(case["name"]) for case in cases or []}
    usable = output.started and not output.timed_out and not output.oom_killed and bool(cases) and expected == actual
    passed = usable and output.exit_code == 0 and all(case["outcome"] == "passed" for case in cases)
    reduced = results.reduce_coverage(output.cov_json) if passed else None
    complete = reduced is not None and python_paths <= set(reduced["files"])
    report = coverage.job_report(reduced, final_run_id=run_id, ready_count=1, plan_ranges=[],
                                 version_paths=source) if complete else None
    return {
        "mode": "full", "impact": impact, "record_id": record_id, "sandbox_run_id": run_id,
        "usable": bool(usable), "passed": bool(passed), "coverage": report,
        "cases": cases or [], "exit_code": output.exit_code,
        "sandbox_started": output.started, "timed_out": output.timed_out,
    }
