import copy
import io
import json
from datetime import datetime
from zipfile import ZipFile

import pytest
from rest_framework.test import APIRequestFactory

from core_ai.services.test_generation import subset_runs
from core_ai.services.test_generation.acceptance import test_sha256 as digest
from core_ai.services.test_generation.bundle import build_bundle
from core_ai.tests.test_generation.conftest import make_token
from core_ai.tests.test_generation.fake_sandbox import junit
from core_ai.views import testgen_views as views


class RunStore:
    def __init__(self):
        self.items = {}

    def create(self, run):
        self.items[run["run_id"]] = copy.deepcopy(run)
        return run

    def get(self, run_id):
        return copy.deepcopy(self.items.get(run_id))

    def claim(self, run_id, token, now, deadline):
        run = self.items[run_id]
        if run["status"] == "queued" or (run["status"] == "running" and run["lease_until"] <= now):
            run.update(status="running", lease_token=token, lease_until=deadline)
            return copy.deepcopy(run)
        return None

    def finish(self, run_id, token, *, data=None, error=None):
        run = self.items[run_id]
        if run["status"] == "running" and run["lease_token"] == token:
            run.update(status="failed" if error else "completed", results=data, error=error)


@pytest.fixture
def fixture(repo, reader, records, monkeypatch):
    now = datetime.utcnow()
    job = {
        "job_id": "job_subset", "user_id": "7", "project_id": "project", "version_number": 1,
        "status": "completed", "stage": "final_run", "updated_at": now, "created_at": now,
        "coverage": {"available": True}, "final_run_id": "original_final",
    }
    repo.create(job)
    reader.add_file("example", "example.py", content="def value():\n    return 1\n")
    reader.add_version("project", 1, ["example"])
    for index in (1, 2):
        code = f"def test_value_{index}():\n    assert True\n"
        records.create_many([{
            "record_id": f"t_{index}", "job_id": job["job_id"], "level": "unit", "status": "ready",
            "unit_id": "example.py::value",
            "file": "example.py", "test_path": f"tests/generated/test_example_{index}.py", "test_code": code,
            "evidence": {"version_number": 1, "test_sha256": digest(code)},
        }])
    store = RunStore()
    queued = []
    monkeypatch.setattr(subset_runs, "MongoSubsetRunRepo", lambda: store)
    monkeypatch.setattr(views, "_enqueue_subset", queued.append)
    return job, store, queued


def _post(job, ids):
    request = APIRequestFactory().post(
        "/runs/", data=json.dumps({"mode": "subset", "record_ids": ids}), content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {make_token(user_id=7)}",
    )
    return views.JobSubsetRunsView.as_view()(request, job_id=job["job_id"])


@pytest.mark.parametrize("status", ["running", "failed", "cancelled"])
def test_ineligible_job_takes_precedence_over_invalid_selection(fixture, repo, status):
    job, store, queued = fixture
    repo.update(job["job_id"], {"status": status})
    result = _post(job, [])
    assert result.status_code == 409 and result.data["error"]["code"] == "job_not_subset_eligible"
    assert not store.items and not queued


@pytest.mark.parametrize("ids", [[], ["t_1", "t_1"], ["unknown"], [{}]])
def test_invalid_selection_is_atomic(fixture, ids):
    job, store, queued = fixture
    result = _post(job, ids)
    assert result.status_code == 400 and result.data["error"]["code"] == "invalid_subset_selection"
    assert not store.items and not queued


def test_identical_selections_have_independent_results(fixture, repo, reader, records, sandbox, snapshots_repo):
    job, store, queued = fixture
    repo.update(job["job_id"], {"status": "completed_with_issues"})
    before_job = repo.get(job["job_id"])
    before_records = records.list(job["job_id"])
    snapshot = {"job_id": job["job_id"], "final_run_id": "original_final", "snapshot_id": "original_snapshot"}
    snapshots_repo.add(snapshot)

    def manifest(current_job, current_records):
        _, archive = build_bundle(current_job, current_records, {"junit_xml": "<testsuites/>"})
        with ZipFile(io.BytesIO(archive)) as bundle:
            return bundle.read("MANIFEST.json")

    before_manifest = manifest(before_job, before_records)
    first, second = (_post(job, ["t_1"]) for _ in range(2))
    assert first.status_code == second.status_code == 202
    assert [first.data["run_id"], second.data["run_id"]] == queued
    assert len(set(queued)) == 2
    sandbox.script["tests/generated/test_example_1.py"] = [
        {"exit_code": 1, "junit": junit([("test_value_1[a]", "failed", "AssertionError"),
                                       ("test_value_1[b]", "skipped", "optional")])},
        {"exit_code": 0, "junit": junit([("test_value_1", "passed", None)])},
    ]
    for run_id in queued:
        subset_runs.execute(run_id, repo=store, jobs=repo, records=records, reader=reader, executor=sandbox)
    assert [spec.test_paths for spec in sandbox.specs] == [["tests/generated/test_example_1.py"]] * 2
    assert sandbox.specs[0].src_volume != sandbox.specs[1].src_volume
    request = APIRequestFactory().get("/runs/1/", HTTP_AUTHORIZATION=f"Bearer {make_token(user_id=7)}")
    result = views.JobSubsetRunDetailView.as_view()(request, job_id=job["job_id"], run_id=queued[0])
    assert result.status_code == 200 and result.data["status"] == "completed"
    first_counts = result.data["results"]["records"][0]
    assert (first_counts["passed"], first_counts["failed"], first_counts["errors"], first_counts["skipped"]) == (0, 1, 0, 1)
    assert store.get(queued[1])["results"]["records"][0]["passed"] == 1
    assert repo.get(job["job_id"]) == before_job and records.list(job["job_id"]) == before_records
    assert snapshots_repo.get(job["job_id"]) == snapshot
    assert manifest(repo.get(job["job_id"]), records.list(job["job_id"])) == before_manifest


def test_changed_accepted_test_is_a_run_failure(fixture, repo, reader, records, sandbox):
    job, store, _ = fixture
    run_id = _post(job, ["t_1"]).data["run_id"]
    records.update("t_1", {"test_code": "def test_value_1():\n    assert False\n"})
    subset_runs.execute(run_id, repo=store, jobs=repo, records=records, reader=reader, executor=sandbox)
    run = store.get(run_id)
    assert run["status"] == "failed" and run["error"]["code"] == "subset_artifact_unavailable"
    assert run["results"] is None and not sandbox.specs
