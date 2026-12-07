from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Event

import pytest
from django.conf import settings

from core_ai.services.test_generation import generation, repair
from core_ai.services.test_generation.llm_facade import DispatchPending, LLMFacade, ModelUnavailable, RequestLimit, logical_attempt_id
from core_ai.services.test_generation.run_stage import finish
from core_ai.services.test_generation.runner import run_pass
from .test_generation import NOW, start
from .fakes import FakeModel


def test_concurrent_last_slot_and_redelivery(repo, attempts):
    repo.create({"job_id": "j", "llm_requests": 29})
    live, release = Event(), Event()
    calls = []
    def model(*args, **kwargs):
        calls.append(1)
        live.set()
        assert release.wait(5)
        return {"text": "OK"}
    facade = LLMFacade(model, attempts)
    def send(record="a"):
        return facade.request(jobs=repo, limit=30, n=1, earlier=None, system="", user="",
                              job_id="j", record_id=record, unit_id="u", level="edge",
                              purpose="generate", request_hash="hash", prompt_version="edge-v1")
    with ThreadPoolExecutor(2) as pool:
        result = pool.submit(send)
        assert live.wait(5)
        try:
            with pytest.raises(DispatchPending):
                send()
            with pytest.raises(RequestLimit):
                send("b")
        finally:
            release.set()
        first = result.result()
        assert send().attempt_id == first.attempt_id
    assert calls == [1] and repo.get("j")["llm_requests"] == 30


def test_expired_dispatch_is_terminal_without_resend(repo, attempts):
    repo.create({"job_id": "j"})
    aid = logical_attempt_id("r", "generate", 1)
    attempts.claim(dict(attempt_id=aid, job_id="j", attempt_state="dispatching",
                        dispatch_deadline_at=datetime.utcnow()-timedelta(seconds=1)))
    assert repo.reserve("j", aid, 1)
    with pytest.raises(ModelUnavailable):
        LLMFacade(None, attempts).request(jobs=repo, limit=1, n=1, earlier=None, system="", user="",
            job_id="j", record_id="r", unit_id="u", level="edge", purpose="generate",
            request_hash="key", prompt_version="edge-v1")
    assert attempts.list("j")[0]["attempt_state"] == "finished"
    assert repo.get("j")["llm_requests"] == 1


def test_budget_scan_misses_then_hits(repo, reader, records, attempts, make_project):
    make_project({"game.py":"game.py"})
    warm = start(repo, reader, levels=["edge"])
    run_pass(warm, repo, reader, None, NOW, then_generate=True, record_repo=records)
    model = FakeModel()
    facade = LLMFacade(model, attempts)
    for _ in range(2):
        generation.run_generation_pass(warm, repo, records, attempts, reader, facade, NOW)
    # Seed only the second edge answer in the next run's cache.
    from core_ai.services.test_generation.records import InMemoryAttemptRepo
    cache = InMemoryAttemptRepo()
    cache.add(attempts.list(warm)[1])
    job = start(repo, reader, levels=["edge"])
    run_pass(job, repo, reader, None, NOW, then_generate=True, record_repo=records)
    for _ in range(10):
        if generation.run_generation_pass(job, repo, records, cache, reader, LLMFacade(None, cache),
                                          NOW, max_requests=0).done:
            break
    assert len(records.list(job, status="generated")) == 1
    assert len(records.list(job, status="pending")) == 6
    repo.update(job, {"error": None})
    assert repo.get(job)["error"]["code"] == "request_limit_reached"


@pytest.mark.parametrize("failed,expected", [(False,"completed"),(True,"completed_with_issues")])
def test_mixed_terminal_counts(repo, reader, records, make_project, failed, expected):
    make_project({"game.py":"game.py"})
    job = start(repo, reader)
    run_pass(job, repo, reader, None, NOW, then_generate=True, record_repo=records)
    for i, rec in enumerate(records._items):
        if rec["level"] != "integration":
            rec["status"] = "test_failed" if failed and i == 0 else "ready"
    finish(repo.get(job), repo, records, None)
    result = repo.get(job)
    assert result["status"] == expected
    assert (result["progress"]["done"], result["progress"]["total"],
            result["progress"]["by_status"]["pending"]) == (21,24,3)


def test_mixed_job_at_request_limit_dispatches_neither_generation_nor_repair(
    repo, reader, records, attempts, make_project, monkeypatch,
):
    monkeypatch.setattr(settings, "TESTGEN_MAX_REQUESTS_PER_JOB", 1)
    make_project({"game.py": "game.py"})
    job = start(repo, reader)
    run_pass(job, repo, reader, None, NOW, then_generate=True, record_repo=records)
    assert repo.reserve(job, "already-charged", 1)
    failed = next(record for record in records._items if record["level"] == "unit")
    failed.update(status="test_failed", reason_code="assertion")
    model = FakeModel()
    llm = LLMFacade(model, attempts)

    for _ in range(25):
        if generation.run_generation_pass(job, repo, records, attempts, reader, llm, NOW, max_requests=1).done:
            break
    assert len(records.list(job, level="integration", status="pending")) == 3
    assert any(record.get("budget_blocked") for record in records.list(job, status="pending"))
    repair.run_repair_pass(job, jobs=repo, records=records, attempts=attempts, reader=reader, llm=llm)
    assert records.get(failed["record_id"])["reason_code"] == "repair_budget_exhausted"
    assert repo.get(job)["error"]["code"] == "request_limit_reached"
    assert repo.get(job)["llm_requests"] == 1 and model.calls == []


def test_resume_after_reservation_and_exact_budget(repo, attempts):
    repo.create({"job_id":"j","llm_requests":29})
    aid = logical_attempt_id("r","generate",1)
    assert repo.reserve("j", aid, 30)
    model = lambda *args, **kwargs: {"text":"done"}
    result = LLMFacade(model, attempts).request(jobs=repo, limit=30, n=1, earlier=None,
        system="", user="", job_id="j", record_id="r", unit_id="u", level="edge", purpose="generate",
        request_hash="key", prompt_version="edge-v1")
    assert result.text == "done"
    assert repo.get("j")["llm_requests"] == 30 and not repo.get("j").get("error")


def test_four_edge_slots_leave_three_pending(repo, reader, records, attempts, make_project):
    make_project({"game.py":"game.py"})
    job = start(repo, reader, levels=["edge"])
    run_pass(job, repo, reader, None, NOW, then_generate=True, record_repo=records)
    repo.update(job, {"llm_requests":26})
    model = FakeModel()
    for _ in range(12):
        if generation.run_generation_pass(job, repo, records, attempts, reader,
                LLMFacade(model, attempts), NOW, max_requests=30).done:
            break
    assert len(model.calls) == 4 and repo.get(job)["llm_requests"] == 30
    pending = records.list(job, status="pending", level="edge")
    assert len(pending) == 3 and all(not r.get("evidence") and not r.get("executed", False) for r in pending)
