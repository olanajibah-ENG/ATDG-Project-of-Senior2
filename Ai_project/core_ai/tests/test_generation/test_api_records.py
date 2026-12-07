import json
from datetime import datetime

import pytest
from rest_framework.test import APIRequestFactory

from core_ai.views import testgen_views as views
from core_ai.services.test_generation.generation import run_generation_pass
from core_ai.services.test_generation.llm_facade import LLMFacade
from core_ai.services.test_generation.runner import run_pass
from core_ai.tests.test_generation.conftest import PROJECT_ID, make_token
from core_ai.tests.test_generation.fakes import FakeModel

factory = APIRequestFactory()
NOW = datetime(2026, 11, 13, 12, 0, 0)


@pytest.fixture(autouse=True)
def _no_celery(monkeypatch):
    monkeypatch.setattr(views, "_enqueue", lambda job_id: None)


def _headers(user_id=7, auth=True):
    return {"HTTP_AUTHORIZATION": f"Bearer {make_token(user_id=user_id)}"} if auth else {}


def _start(body=None, user_id=7):
    request = factory.post("/x", data=json.dumps(body or {"project_id": PROJECT_ID}),
                           content_type="application/json", **_headers(user_id))
    response = views.JobListView.as_view()(request)
    response.render()
    return response.data["job_id"]


def _get(view, job_id, record_id=None, query="", user_id=7, auth=True):
    request = factory.get("/x" + query, **_headers(user_id, auth))
    kwargs = {"job_id": job_id}
    if record_id is not None:
        kwargs["record_id"] = record_id
    response = view.as_view()(request, **kwargs)
    response.render()
    return response


def _generate(job_id, repo, reader, records, attempts, model=None, max_requests=20):
    run_pass(job_id, repo, reader, lambda f: None, NOW, then_generate=True, record_repo=records)
    facade = LLMFacade(model or FakeModel(), attempts)
    for _ in range(100):
        if repo.get(job_id)["status"] != "running" or repo.get(job_id)["stage"] == "sandbox_run":
            break
        run_generation_pass(job_id, repo, records, attempts, reader, facade, NOW, max_requests=max_requests)


@pytest.fixture
def job(repo, reader, records, attempts, make_project):
    make_project({"game.py": "game.py", "shop/models.py": "shop/models.py"})
    job_id = _start()
    _generate(job_id, repo, reader, records, attempts,
              FakeModel(answers={"Course.add_student": "nothing useful"}))
    return job_id


# ── list ─────────────────────────────────────────────────────────────────────

def test_list_shape_and_total(job):
    response = _get(views.JobRecordsView, job)
    assert response.status_code == 200
    assert response.data["total"] == len(response.data["items"]) == 20 + 7 + 3
    for item in response.data["items"]:
        expected = {"id", "file", "unit_id", "level", "status", "reason_code", "test_path", "executed", "attempts_used"}
        if item["level"] == "integration":
            expected.update({"group_id", "entry_unit_id", "member_unit_ids", "covered_unit_ids"})
            assert item["entry_unit_id"] == item["unit_id"] == item["member_unit_ids"][0]
            assert item["covered_unit_ids"] == []
        assert set(item) == expected
    assert "test_code" not in json.dumps(response.data)


def test_list_filters(job):
    assert _get(views.JobRecordsView, job, query="?level=unit").data["total"] == 20
    assert _get(views.JobRecordsView, job, query="?level=edge").data["total"] == 7
    assert _get(views.JobRecordsView, job, query="?path=shop/models.py").data["total"] == 6
    assert _get(views.JobRecordsView, job, query="?level=integration").data["total"] == 3
    assert _get(views.JobRecordsView, job, query="?status=generated").data["total"] == 19
    failed = _get(views.JobRecordsView, job, query="?status=generation_failed").data
    assert [(i["unit_id"], i["reason_code"], i["test_path"]) for i in failed["items"]] == [
        ("game.py::Course.add_student", "no_code", None)]
    both = _get(views.JobRecordsView, job, query="?level=unit&path=shop/models.py&status=generated").data
    assert both["total"] == 6 and {i["file"] for i in both["items"]} == {"shop/models.py"}
    assert _get(views.JobRecordsView, job, query="?status=ready").data == {"items": [], "total": 0}


@pytest.mark.parametrize("query", ["?status=nonsense", "?level=smoke"])
def test_unknown_filter_value_is_400(job, query):
    response = _get(views.JobRecordsView, job, query=query)
    assert response.status_code == 400 and response.data["error"]["code"] == "validation_error"


def test_no_records_before_planning(repo, reader, records, make_project):
    make_project({"game.py": "game.py"})
    job_id = _start()
    assert _get(views.JobRecordsView, job_id).data == {"items": [], "total": 0}


# ── detail ───────────────────────────────────────────────────────────────────

def test_generated_record_shows_its_code_and_says_it_was_not_run(job):
    item = _get(views.JobRecordsView, job, query="?status=generated&path=game.py").data["items"][0]
    response = _get(views.JobRecordDetailView, job, item["id"])
    assert response.status_code == 200
    data = response.data
    assert data["id"] == item["id"] and data["status"] == "generated"
    assert data["test_code"].startswith("# Generated by") and "def test_" in data["test_code"]
    assert data["executed"] is False and "has not been run" in data["notice"]
    assert (data["model"], data["prompt_version"]) == ("fake/model", "unit-v4")
    assert data["test_path"] == item["test_path"]


def test_failed_and_pending_records_have_no_code(job):
    failed = _get(views.JobRecordsView, job, query="?status=generation_failed").data["items"][0]
    data = _get(views.JobRecordDetailView, job, failed["id"]).data
    assert data["test_code"] is None and data["reason_code"] == "no_code" and data["reason_detail"]
    pending = _get(views.JobRecordsView, job, query="?level=edge").data["items"][0]
    assert _get(views.JobRecordDetailView, job, pending["id"]).data["test_code"] is None


def test_unknown_record_or_record_of_another_job_is_404(job, repo, reader, records, attempts):
    assert _get(views.JobRecordDetailView, job, "t_0000000000").status_code == 404
    other = _start()
    _generate(other, repo, reader, records, attempts)
    foreign = _get(views.JobRecordsView, other).data["items"][0]["id"]
    response = _get(views.JobRecordDetailView, job, foreign)
    assert response.status_code == 404 and response.data["error"]["code"] == "not_found"


# ── access ───────────────────────────────────────────────────────────────────

def test_record_routes_need_a_token_and_the_owner(job):
    some_id = _get(views.JobRecordsView, job).data["items"][0]["id"]
    for view, record_id in ((views.JobRecordsView, None), (views.JobRecordDetailView, some_id)):
        assert _get(view, job, record_id, auth=False).status_code == 401
        stranger = _get(view, job, record_id, user_id=8)
        assert stranger.status_code == 403 and stranger.data["error"]["code"] == "forbidden"
        assert _get(view, job, record_id, user_id=7).status_code == 200
    assert _get(views.JobRecordsView, "job_000000000000").status_code == 404


# ── the job route after generation ───────────────────────────────────────────

def test_legacy_integration_placeholder_remains_readable(repo, reader, records, attempts, make_project):
    make_project({"game.py": "game.py", "shop/models.py": "shop/models.py"})
    job = _start({"project_id": PROJECT_ID, "levels": ["unit", "edge"]})
    _generate(job, repo, reader, records, attempts)
    from core_ai.services.test_generation.records import new_record

    stored = repo.get(job)
    plan = stored["plan"]
    progress = stored["progress"]
    plan["work_items_count"] = 28
    progress["total"] = 28
    progress["by_status"]["pending"] = 8
    repo.update(job, {"plan": plan, "progress": progress})
    placeholder = new_record(job, plan["units"][0], "integration")
    records.create_many([placeholder])

    assert _get(views.JobPlanView, job).data["work_items_count"] == 28
    progress = _get(views.JobDetailView, job).data["progress"]
    assert (progress["total"], progress["by_status"]["pending"]) == (28, 8)
    result = _get(views.JobRecordsView, job, query="?level=integration").data
    assert result["total"] == 1
    assert result["items"][0]["id"] == placeholder["record_id"]


def test_job_status_after_generation(job):
    data = _get(views.JobDetailView, job).data
    assert (data["status"], data["stage"], data["error"]) == ("running", "sandbox_run", None)   # handed to S3
    assert data["progress"]["total"] == 30 and data["progress"]["done"] == 20
    by_status = data["progress"]["by_status"]
    assert (by_status["generated"], by_status["generation_failed"], by_status["pending"], by_status["ready"]) == (19, 1, 10, 0)
    files = {f["path"]: f for f in data["files"]}
    assert files["shop/models.py"]["status"] == "generated"
    assert files["shop/models.py"]["levels"] == {"unit": "generated"}
    assert files["game.py"]["status"] == "partial" and files["game.py"]["levels"]["unit"] == "partial"


def test_job_status_when_generation_stopped_early(repo, reader, records, attempts, make_project):
    make_project({"game.py": "game.py"})
    job_id = _start({"project_id": PROJECT_ID, "levels": ["unit"]})
    _generate(job_id, repo, reader, records, attempts, FakeModel(fail_from=3))
    data = _get(views.JobDetailView, job_id).data
    assert data["status"] == "running" and data["error"]["code"] == "model_unavailable"   # S3 runs what exists
    assert data["progress"]["by_status"]["generated"] == 2 and data["progress"]["by_status"]["pending"] == 12
    assert data["files"][0]["status"] == "partial"


def test_record_routes_are_mounted():
    from django.urls import resolve

    assert resolve("/api/analysis/tests/jobs/job_a/records/").func.view_class is views.JobRecordsView
    assert resolve("/api/analysis/tests/jobs/job_a/records/t_1/").func.view_class is views.JobRecordDetailView


# ── S3: a record after its run ───────────────────────────────────────────────

def _detail(job_id, record_id):
    return _get(views.JobRecordDetailView, job_id, record_id)


def _run_stage(job_id, repo, reader, records, runs, sandbox):
    from datetime import datetime

    from core_ai.services.test_generation.run_stage import run_sandbox_pass

    for _ in range(100):
        if run_sandbox_pass(job_id, repo, records, runs, reader, sandbox, datetime.utcnow()).done:
            return


def test_detail_of_a_ready_record_shows_the_run_and_the_evidence(job, repo, reader, records, runs, sandbox):
    _run_stage(job, repo, reader, records, runs, sandbox)
    ready = records.list(job, status="ready")
    assert ready, "the fake sandbox passes every generated test"
    data = _detail(job, ready[0]["record_id"]).data
    assert data["status"] == "ready" and data["executed"] is True
    assert data["evidence"]["run_id"] == data["run"]["run_id"] and data["evidence"]["passed"] >= 1
    assert "passed" in data["notice"] and data["test_code"]


def test_detail_of_a_failed_record_has_messages_and_no_evidence(job, repo, reader, records, runs, sandbox):
    from core_ai.tests.test_generation.fake_sandbox import junit_fail

    target = records.list(job, status="generated")[0]
    names = [l.split("(")[0][4:] for l in target["test_code"].splitlines() if l.startswith("def test_")]
    sandbox.script[target["test_path"]] = {"exit_code": 1, "junit": junit_fail(names, names[0], "assert 1 == 2")}
    _run_stage(job, repo, reader, records, runs, sandbox)
    data = _detail(job, target["record_id"]).data
    assert (data["status"], data["reason_code"], data["evidence"]) == ("test_failed", "assertion", None)
    assert data["run"]["tests"][0]["message"] == "assert 1 == 2"
    assert "did not pass" in data["notice"] and data["test_code"]


def test_detail_of_a_generated_record_is_unchanged_before_the_run(job, records):
    target = records.list(job, status="generated")[0]
    data = _detail(job, target["record_id"]).data
    assert data["executed"] is False and data["run"] is None and data["evidence"] is None
    assert data["notice"] == "This test was generated and checked for form only. It has not been run."
