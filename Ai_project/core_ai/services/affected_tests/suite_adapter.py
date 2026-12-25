"""Build and run a compatible F4 suite using narrow F1 sandbox interfaces."""
from uuid import uuid4

from django.conf import settings

from core_ai.mongo_utils import get_mongo_db
from core_ai.services.test_generation import coverage as f1_coverage, results, subset_runs
from core_ai.services.test_generation.readers import get_reader
from core_ai.services.test_generation.languages.python_adapter import expected_test_names
from core_ai.services.test_generation.sandbox import workspace
from core_ai.services.test_generation.sandbox.executor import RunRequest, get_executor

from .coverage import merge_rows
from .impact import calculate_impact
from .impact_adapter import analysis_side
from .selection import select_records
from .generation import generation_candidates
from .sandbox_adapter import FixtureSandboxUnavailable


def prepare_suite(handoff, reader, db):
    project_id, head_version = handoff["project_id"], handoff["head_version"]
    change = handoff.get("change_metadata") or {}
    head = analysis_side(reader, project_id, head_version)
    base = analysis_side(reader, project_id, change.get("base_version"))
    impact = calculate_impact(change.get("files", []), base, head, eligible_units=head["eligible_units"],
                              baseline_available=change.get("baseline_available", False),
                              compare_complete=change.get("compare_complete", False),
                              ancestry_verified=change.get("ancestry_verified", False),
                              force_push=change.get("force_push", False))
    allowed = set(change.get("ancestry_versions", ())) | {head_version}
    jobs = list(db[settings.TEST_JOBS_COLLECTION].find(
        {"project_id": project_id, "version_number": {"$in": sorted(allowed)},
         "status": {"$in": ["completed", "completed_with_issues"]}},
        {"job_id": 1, "version_number": 1},
    ))
    versions = {job["job_id"]: job["version_number"] for job in jobs}
    candidates = [(record, versions[record["job_id"]]) for record in db[settings.TEST_RECORDS_COLLECTION].find(
        {"job_id": {"$in": list(versions)}, "status": "ready"})]
    signatures = {version: analysis_side(reader, project_id, version)["signatures"]
                  for version in set(versions.values()) if version != head_version}
    groups = {(group["entry_unit_id"], tuple(sorted(group["member_unit_ids"])), "integration") for group in head["groups"]}
    selected, excluded = select_records(candidates, head_signatures=head["signatures"], signatures_by_version=signatures,
                                       head_groups=groups, allowed_versions=allowed, head_version=head_version,
                                       affected_units=impact["affected_units"], mode="full")
    affected = set(impact["affected_units"])
    subset = [record for record in selected if affected.intersection(
        (record.get("covered_unit_ids") or []) if record["level"] == "integration" else [record["unit_id"]]
    )]
    return head, impact, selected, subset, excluded


def _measure(executor, volume, suite, timeout, *, with_coverage):
    run_id = f"f4_{uuid4().hex}"
    output = executor.run(RunRequest(
        run_id=run_id, job_id=run_id, src_volume=volume,
        test_files=workspace.record_test_files(suite), test_paths=[record["test_path"] for record in suite],
        timeout_s=timeout, with_coverage=with_coverage,
    ))
    if not output.started or output.timed_out or output.oom_killed:
        raise FixtureSandboxUnavailable()
    cases = results.parse_junit(output.junit_xml)
    mapped = subset_runs._record_outcomes(cases or [], [
        {**record, "test_sha256": record["evidence"]["test_sha256"]} for record in suite
    ])
    if mapped:
        for row in mapped["records"]:
            record = next(item for item in suite if item["record_id"] == row["record_id"])
            names = set(expected_test_names(record["test_code"]))
            module = workspace.tests_dir_path(record["test_path"]).removesuffix(".py").replace("/", ".")
            row["cases"] = sorted((case["name"], case["outcome"]) for case in cases or [] if
                                  results._base_name(case["name"]) in names and
                                  (case["classname"] == module or case["classname"].endswith("." + module)
                                   or case["classname"].endswith(module.rsplit(".", 1)[-1])))
    return run_id, mapped, results.reduce_coverage(output.cov_json), output.exit_code


def _passed(row):
    return row["passed"] > 0 and not any(row[key] for key in ("failed", "errors", "skipped"))


def _outcomes(measure):
    return {row["record_id"]: row for row in (measure[1] or {}).get("records", [])}


def execute_suite(executor, volume, full, subset, impact, python_paths, eligible_units, baseline):
    mode = impact["mode"]
    reasons = list(impact["reasons"])
    suite = subset if mode == "subset" else full
    history = []
    excluded = {}
    final = None
    # At most one escalation from subset to full.
    for _ in range(2):
        if not suite:
            if mode == "subset":
                mode, suite = "full", full
                reasons.append("coverage_evidence_incomplete")
                continue
            break
        initial = _measure(executor, volume, suite, settings.TESTGEN_SANDBOX_TIMEOUT_SECONDS, with_coverage=True)
        observations = _outcomes(initial)
        history.append({"run_id": initial[0], "mode": mode, "outcomes": list(observations.values())})
        if not observations:
            if mode == "subset":
                mode, suite = "full", full
                reasons.append("coverage_evidence_incomplete")
                continue
            break
        failing = [record for record in suite if not _passed(observations[record["record_id"]])]
        if failing:
            checks = []
            for _ in range(2):
                try:
                    rerun = _measure(executor, volume, suite, settings.TESTGEN_SANDBOX_TIMEOUT_SECONDS, with_coverage=False)
                    checks.append(_outcomes(rerun))
                    history.append({"run_id": rerun[0], "mode": mode, "outcomes": list(checks[-1].values())})
                except FixtureSandboxUnavailable:
                    checks.append({})
            for record in failing:
                rid = record["record_id"]
                if any(rid not in check for check in checks):
                    excluded[rid] = "flaky_check_inconclusive"
                elif any(check[rid] != observations[rid] for check in checks):
                    excluded[rid] = "flaky"
                else:
                    excluded[rid] = "regression_possible"
            if mode == "subset":
                mode, suite = "full", full
                reasons.append("record_regression_detected")
                continue
        remaining = [record for record in suite if record["record_id"] not in excluded]
        if not remaining:
            break
        if len(remaining) != len(suite):
            initial = _measure(executor, volume, remaining, settings.TESTGEN_SANDBOX_TIMEOUT_SECONDS, with_coverage=True)
            observations = _outcomes(initial)
            history.append({"run_id": initial[0], "mode": mode, "outcomes": list(observations.values())})
        all_pass = bool(observations) and len(observations) == len(remaining) and all(_passed(row) for row in observations.values())
        if not all_pass or initial[3] != 0 or initial[2] is None:
            if mode == "subset":
                mode, suite = "full", full
                reasons.append("coverage_evidence_incomplete")
                continue
            break
        report = f1_coverage.job_report(initial[2], final_run_id=initial[0], ready_count=len(remaining),
                                        plan_ranges=[], version_paths=python_paths, excluded=excluded.items())
        touched = {item["path"] for item in impact["mappings"]}
        touched.update(unit.partition("::")[0] for unit in impact["affected_units"])
        exercised = {unit for record in remaining for unit in (
            record.get("covered_unit_ids", []) if record["level"] == "integration" else [record["unit_id"]]
        )}
        final = merge_rows(report, baseline, python_paths=python_paths, touched_paths=touched,
                           eligible_units=eligible_units, executed_units=exercised, mode=mode)
        if final is None and mode == "subset":
            mode, suite = "full", full
            reasons.append("coverage_evidence_incomplete")
            continue
        break
    return {"mode": mode, "fallback_reasons": sorted(set(reasons)), "history": history,
            "excluded_records": [{"record_id": rid, "reason": why} for rid, why in sorted(excluded.items())],
            "coverage": final}


def execute_general(handoff, baseline, *, reader=None, executor=None, db=None):
    reader = reader or get_reader()
    executor = executor or get_executor()
    if db is None:
        db = get_mongo_db()
    if db is None:
        raise FixtureSandboxUnavailable()
    head, impact, full, subset, excluded = prepare_suite(handoff, reader, db)
    entries = reader.files_of_version(handoff["project_id"], handoff["head_version"])
    source = workspace.version_files(reader, {"project_id": handoff["project_id"], "version_number": handoff["head_version"]})
    if len(source) != len(entries):
        raise FixtureSandboxUnavailable()
    python_paths = {path for path in source if path.endswith(".py")}
    run_id = f"f4_{uuid4().hex}"
    try:
        volume = executor.prepare_source(run_id, source)
    except Exception as exc:
        raise FixtureSandboxUnavailable() from exc
    try:
        result = execute_suite(executor, volume, full, subset, impact, python_paths, head["eligible_units"], baseline)
    finally:
        executor.discard_source(volume)
    result["impact"] = impact
    result["generation"] = generation_candidates(head["work_items"], full, impact["direct_head_units"])
    result["selection_exclusions"] = excluded
    result["selected_records"] = [
        {"record_id": record["record_id"], "job_id": record["job_id"], "origin_version": record["origin_version"],
         "test_path": record["test_path"], "original_test_path": record["original_test_path"],
         "unit_id": record["unit_id"], "level": record["level"]} for record in full
    ]
    return result
