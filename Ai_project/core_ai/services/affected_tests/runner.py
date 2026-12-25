"""Fixture execution uses UPM claims and commits, never public F1 job mutation."""
from uuid import uuid4

from django.conf import settings

from .publication import ControlClient, StagedPayloads, operation_key
from .sandbox_adapter import FixtureUnavailable, FixtureSandboxUnavailable, execute_fixture
from .suite_adapter import execute_general, prepare_suite
from .generation import generation_candidates, record_generation_outcome
from .generation_adapter import ensure_generation


def fixture_scope(handoff):
    return {
        **{key: handoff[key] for key in ("project_id", "binding_id", "run_id", "branch_sequence", "attempt_number")},
        "stage": "fixture_execution", "batch_id": "0",
        "operation_key": operation_key(handoff["run_id"], handoff["attempt_number"], "fixture_execution", "0"),
    }


def run_fixture(handoff, *, client=None, staging=None, execute=execute_fixture):
    client = client or ControlClient()
    staging = staging or StagedPayloads.from_settings()
    scope = fixture_scope(handoff)
    claim = client.claim(scope, str(uuid4()))
    snapshot = None
    try:
        result = execute(handoff, settings.F4_FIXTURE_RECORD_ID)
    except FixtureUnavailable as exc:
        result = {"reason": "fixture_unavailable", "detail": str(exc), "coverage": None}
        outcome = {"kind": "terminal", "status": "failed", "reason": "fixture_unavailable"}
    except FixtureSandboxUnavailable:
        result = {"reason": "sandbox_unavailable", "coverage": None}
        outcome = {"kind": "terminal", "status": "failed", "reason": "sandbox_unavailable"}
    else:
        if not result["usable"]:
            outcome = {"kind": "terminal", "status": "failed", "reason": "sandbox_unavailable"}
        elif result["coverage"] is None:
            outcome = {"kind": "terminal", "status": "completed_with_issues", "reason": "partial"}
        else:
            outcome = {"kind": "terminal", "status": "completed"}
            snapshot = {
                "snapshot_id": f"affected_{handoff['run_id']}", "version_number": handoff["head_version"],
                "commit": handoff["head_commit"], "source": "affected", "baseline_eligible": True,
            }
            result["snapshot"] = {**snapshot, "project_id": handoff["project_id"],
                                  "files": result["coverage"]["files"], "totals": result["coverage"]["totals"],
                                  "partial": False, "provenance": "full"}
    ref = staging.stage(scope, result)
    intents = {"snapshot_intent": snapshot} if snapshot else {}
    return client.commit(scope, claim, ref, outcome, **intents)


def run_general(handoff, *, client=None, staging=None, execute=execute_general):
    client = client or ControlClient()
    staging = staging or StagedPayloads.from_settings()
    generation_job = None
    initial_generation = None
    if settings.F4_GENERATION_ENABLED and settings.F4_MODEL_REQUEST_LIMIT > 0:
        from core_ai.mongo_utils import get_mongo_db
        from .suite_adapter import get_reader
        db = get_mongo_db()
        if db is not None:
            head, impact, compatible, _, _ = prepare_suite(handoff, get_reader(), db)
            initial_generation = generation_candidates(head["work_items"], compatible, impact["direct_head_units"])
            generation_job = ensure_generation(handoff, initial_generation["candidates"])
    scope = {**fixture_scope(handoff), "stage": "affected_execution",
             "operation_key": operation_key(handoff["run_id"], handoff["attempt_number"], "affected_execution", "0")}
    claim = client.claim(scope, str(uuid4()))
    baseline = None
    base_commit = (handoff.get("change_metadata") or {}).get("base_commit")
    if base_commit:
        for item in client.manifests(handoff["project_id"], head=base_commit, include="coverage"):
            for manifest in item["manifests"]:
                if manifest["baseline_eligible"]:
                    baseline = staging.resolve_committed(item, manifest, handoff["project_id"]).get("snapshot")
                    break
            if baseline is not None:
                break
    snapshot = None
    try:
        result = execute(handoff, baseline)
        if generation_job and initial_generation:
            generation_job_ids = generation_job.get("f4_generation_job_ids", [generation_job["job_id"]])
            generated = [record for record in result["selected_records"]
                         if record["job_id"] in generation_job_ids]
            result["generation"]["plan"] = initial_generation["plan"]
            result["generation"]["candidates"] = initial_generation["candidates"]
            result["generation"]["generated_records"] = generated
            record_generation_outcome(result["generation"], generation_job)
    except FixtureSandboxUnavailable:
        result = {"reason": "sandbox_unavailable", "coverage": None}
        outcome = {"kind": "terminal", "status": "failed", "reason": "sandbox_unavailable"}
    else:
        if result["coverage"] is None:
            outcome = {"kind": "terminal", "status": "completed_with_issues", "reason": "coverage_evidence_incomplete"}
        else:
            outcome = {"kind": "terminal", "status": "completed_with_issues" if result["excluded_records"] else "completed"}
            snapshot = {"snapshot_id": f"affected_{handoff['run_id']}", "version_number": handoff["head_version"],
                        "commit": handoff["head_commit"], "source": "affected", "baseline_eligible": True}
            result["snapshot"] = {**snapshot, "project_id": handoff["project_id"], "partial": False,
                                  "files": result["coverage"]["files"], "totals": result["coverage"]["totals"],
                                  "provenance": result["mode"]}
    ref = staging.stage(scope, result)
    intents = {"snapshot_intent": snapshot} if snapshot else {}
    if outcome["status"] != "failed":
        intents["notification_intent"] = {"kind": "terminal", "summary_ref": ref["payload_ref"]}
    return client.commit(scope, claim, ref, outcome, **intents)
