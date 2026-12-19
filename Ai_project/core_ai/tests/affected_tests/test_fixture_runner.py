import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from core_ai.services.affected_tests.runner import run_fixture
from core_ai.services.affected_tests.sandbox_adapter import execute_fixture, FixtureUnavailable
from core_ai.services.test_generation.acceptance import test_sha256 as artifact_digest
from django.conf import settings
from core_ai.services.test_generation.readers import InMemoryAnalysisReader
from core_ai.services.test_generation.sandbox.executor import RunOutput


HANDOFF = {
    "project_id": "fixture-project", "binding_id": "fixture-binding", "run_id": "fixture-run",
    "attempt_number": 1, "branch_sequence": 1, "head_version": 2, "head_commit": "a" * 40,
}
CODE = "from module import value\ndef test_value():\n    assert value() == 7\n"


def dependencies(executor, handoff=HANDOFF):
    reader = InMemoryAnalysisReader()
    reader.add_file("file", "module.py", content="def value():\n    return 7\n",
                    analysis={"class_diagram_data": {"module_functions": [{"name": "value", "body": "return 7", "line_start": 1, "line_end": 2}]}})
    reader.add_version(handoff["project_id"], handoff["head_version"], ["file"])
    jobs = Mock()
    jobs.get.return_value = {"job_id": "job", "project_id": handoff["project_id"], "version_number": handoff["head_version"],
                             "status": "completed"}
    records = Mock()
    records.get.return_value = {
        "record_id": "record", "job_id": "job", "file": "module.py", "unit_id": "module.py::value",
        "status": "ready", "level": "unit", "test_path": "tests/generated/test_module.py", "test_code": CODE,
        "evidence": {"version_number": handoff["head_version"], "test_sha256": artifact_digest(CODE)},
    }
    return {"jobs": jobs, "records": records, "reader": reader, "executor": executor}


def test_fixture_output_is_staged_then_fenced(monkeypatch):
    monkeypatch.setattr(settings, "F4_FIXTURE_RECORD_ID", "record")
    executor = Mock()
    executor.prepare_source.return_value = "source-volume"
    executor.run.return_value = RunOutput(
        run_id="fixture", started=True, exit_code=0,
        junit_xml='<testsuites><testsuite><testcase name="test_value"/></testsuite></testsuites>',
        cov_json=json.dumps({"files": {"src/module.py": {
            "summary": {"num_statements": 2, "covered_lines": 2}, "executed_lines": [1, 2],
        }}}),
    )
    deps = dependencies(executor)
    client, staging = Mock(), Mock()
    client.claim.return_value = {"claim_id": "claim", "claim_generation": 1}
    staging.stage.return_value = {"payload_ref": "payload", "payload_digest": "d" * 64}
    run_fixture(HANDOFF, client=client, staging=staging,
                execute=lambda handoff, record: execute_fixture(handoff, record, **deps))
    spec = executor.run.call_args.args[0]
    assert spec.test_paths == ["tests/generated/test_module.py"]
    assert spec.with_coverage
    executor.discard_source.assert_called_once_with("source-volume")
    staged = staging.stage.call_args.args[1]
    assert staged["coverage"]["totals"]["line_pct"] == 100
    assert client.commit.call_args.kwargs["snapshot_intent"]["baseline_eligible"]
    assert client.commit.call_args.args[3] == {"kind": "terminal", "status": "completed"}


def test_fixture_never_runs_record_for_different_version():
    executor = Mock()
    deps = dependencies(executor)
    deps["records"].get.return_value["evidence"]["version_number"] = 1
    with pytest.raises(FixtureUnavailable):
        execute_fixture(HANDOFF, "record", **deps)
    executor.run.assert_not_called()


@pytest.mark.skipif(os.environ.get("F4_REAL_SANDBOX") != "1", reason="requires isolated Docker sandbox worker")
def test_real_fixture_sandbox():
    from core_ai.services.test_generation.sandbox.docker_executor import DockerSandboxExecutor

    result = execute_fixture(HANDOFF, "record", **dependencies(DockerSandboxExecutor()))
    assert result["sandbox_started"], result
    assert result["passed"], result
    assert result["coverage"]["totals"]["line_pct"] == 100

@pytest.mark.skipif(not os.environ.get("F4_LIVE_HANDOFF"), reason="requires disposable UPM and Mongo services")
def test_real_fixture_publication(monkeypatch):
    from pymongo import MongoClient
    from core_ai.services.affected_tests.publication import ControlClient, StagedPayloads
    from core_ai.services.test_generation.sandbox.docker_executor import DockerSandboxExecutor

    handoff = json.loads(os.environ["F4_LIVE_HANDOFF"])
    monkeypatch.setattr(settings, "F4_FIXTURE_RECORD_ID", "record")
    mongo = MongoClient(os.environ["F4_TEST_MONGO_URI"], serverSelectionTimeoutMS=5000)
    staging = StagedPayloads(mongo["f4_fixture_test"]["staged"])
    client = ControlClient(os.environ["F4_LIVE_UPM_URL"], os.environ["F4_LIVE_UPM_KEY"])
    deps = dependencies(DockerSandboxExecutor(), handoff)
    try:
        receipt = run_fixture(handoff, client=client, staging=staging,
                              execute=lambda data, record: execute_fixture(data, record, **deps))
        assert receipt["outcome"]["status"] == "completed", receipt
        items = list(client.manifests(handoff["project_id"], run_id=handoff["run_id"], include="coverage"))
        assert len(items) == 1
        assert len(items[0]["manifests"]) == 1
        manifest = items[0]["manifests"][0]
        assert manifest["baseline_eligible"]
        payload = staging.resolve_committed(items[0], manifest, handoff["project_id"])
        assert payload["coverage"]["totals"]["line_pct"] == 100
        assert payload["snapshot"]["commit"] == handoff["head_commit"]
    finally:
        mongo.close()


def _recovery_worker(queue, marker, pause):
    """Run the real F4 Celery task with isolated fixture dependencies."""
    from pymongo import MongoClient
    from Ai_project.celery_app import app
    from core_ai.celery_tasks import affected_tasks
    from core_ai.services.affected_tests.publication import ControlClient, StagedPayloads
    from core_ai.services.test_generation.sandbox.docker_executor import DockerSandboxExecutor

    class ObservedControl(ControlClient):
        def claim(self, scope, request_id):
            self.receipt = super().claim(scope, request_id)
            return self.receipt

    handoff = json.loads(os.environ["F4_LIVE_HANDOFF"])
    mongo = MongoClient(os.environ["F4_TEST_MONGO_URI"], serverSelectionTimeoutMS=5000)
    staging = StagedPayloads(mongo["f4_worker_recovery"]["staged"])
    client = ObservedControl(os.environ["F4_LIVE_UPM_URL"], os.environ["F4_LIVE_UPM_KEY"])

    def execute(data, record):
        result = execute_fixture(data, record, **dependencies(DockerSandboxExecutor(), data))
        assert result["passed"], result
        marker_path = Path(marker)
        temporary = marker_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(client.receipt), encoding="utf-8")
        temporary.replace(marker_path)
        if pause:
            time.sleep(120)  # The test kills this process before the commit.
        return result

    def execute_task(data):
        return run_fixture(data, client=client, staging=staging, execute=execute)

    affected_tasks.run_fixture = execute_task
    app.worker_main(["worker", "--pool=solo", "--concurrency=1", "-Q", queue,
                     "--without-gossip", "--without-mingle", "--without-heartbeat", "--loglevel=WARNING"])


@pytest.mark.skipif(not os.environ.get("F4_LIVE_WORKER_RECOVERY"), reason="requires isolated UPM, Redis and Mongo")
def test_real_celery_worker_death_after_sandbox(tmp_path):
    from pymongo import MongoClient
    from core_ai.celery_tasks.affected_tasks import fixture_stage
    from core_ai.services.affected_tests.publication import ControlClient, StagedPayloads

    handoff = json.loads(os.environ["F4_LIVE_HANDOFF"])
    control = ControlClient(os.environ["F4_LIVE_UPM_URL"], os.environ["F4_LIVE_UPM_KEY"])
    queue = "f4_recovery_" + uuid4().hex
    markers = [tmp_path / "first.json", tmp_path / "second.json"]
    env = {**os.environ, "F4_FIXTURE_PROJECT_ID": handoff["project_id"], "F4_FIXTURE_RECORD_ID": "record"}
    workers = []

    def start(marker, pause):
        script = ("import django; django.setup(); "
                  "from core_ai.tests.affected_tests.test_fixture_runner import _recovery_worker; "
                  "import sys; _recovery_worker(sys.argv[1], sys.argv[2], sys.argv[3] == '1')")
        process = subprocess.Popen([sys.executable, "-c", script, queue, str(marker), str(int(pause))], env=env)
        workers.append(process)
        fixture_stage.apply_async(args=[handoff], queue=queue)
        return process

    def wait_for(marker, process):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and process.poll() is None:
            if marker.exists():
                return json.loads(marker.read_text(encoding="utf-8"))
            time.sleep(0.25)
        pytest.fail(f"F4 recovery worker did not finish its sandbox: exit={process.poll()}")

    try:
        first = start(markers[0], True)
        claim = wait_for(markers[0], first)
        first.kill()
        first.wait(timeout=10)
        assert claim["claim_generation"] == 1
        item, = list(control.manifests(handoff["project_id"], run_id=handoff["run_id"]))
        assert not item["manifests"]
        assert item["attempt_status"] == "running"

        expires = datetime.fromisoformat(claim["lease_expires_at"].replace("Z", "+00:00"))
        remaining = (expires - datetime.now(timezone.utc)).total_seconds()
        assert remaining < 60, "Use a short disposable claim lease"
        time.sleep(max(0, remaining) + 1)
        replacement = start(markers[1], False)
        second_claim = wait_for(markers[1], replacement)
        assert second_claim["claim_generation"] == 2
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            item, = list(control.manifests(handoff["project_id"], run_id=handoff["run_id"]))
            if item["manifests"]:
                break
            time.sleep(0.25)
        assert item["attempt_number"] == handoff["attempt_number"]
        assert item["run_status"] == "completed"
        manifest, = item["manifests"]
        with MongoClient(os.environ["F4_TEST_MONGO_URI"], serverSelectionTimeoutMS=5000) as mongo:
            staging = StagedPayloads(mongo["f4_worker_recovery"]["staged"])
            result = staging.resolve_committed(item, manifest, handoff["project_id"])
            assert result["coverage"]["totals"]["line_pct"] == 100
    finally:
        for process in workers:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
