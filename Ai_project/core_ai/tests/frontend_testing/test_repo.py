"""
Unit tests for the F6 run repository pattern.
"""

import pytest

from core_ai.models.frontend_testing import new_run_id
from core_ai.repository.frontend_run_repo import InMemoryFrontendRunRepo, set_run_repo, get_run_repo


@pytest.fixture
def repo():
    value = InMemoryFrontendRunRepo()
    set_run_repo(value)
    yield value
    set_run_repo(None)


def _run(project="550e8400-e29b-41d4-a716-446655440000", user="123"):
    return {"project_id": project, "user_id": user, "target_url": "https://example.com", "configuration": {}, "status": "queued", "error": None}


def test_create_run(repo):
    created = repo.create(_run())
    assert created["run_id"].startswith("fr_")
    assert len(created["run_id"]) == 15
    assert created["created_at"] is not None
    assert created["updated_at"] is not None


def test_get_run(repo):
    created = repo.create(_run())
    assert repo.get(created["run_id"])["project_id"] == created["project_id"]


def test_get_nonexistent_run(repo):
    assert repo.get("fr_nonexistent") is None


def test_list_is_project_and_user_scoped(repo):
    project = "550e8400-e29b-41d4-a716-446655440000"
    repo.create(_run(project, "123"))
    repo.create(_run(project, "123"))
    repo.create(_run(project, "456"))
    runs = repo.list_by_project(project, "123")
    assert len(runs) == 2
    assert all(run["user_id"] == "123" for run in runs)


def test_update_run(repo):
    created = repo.create(_run())
    repo.update(created["run_id"], {"status": "running"})
    assert repo.get(created["run_id"])["status"] == "running"


def test_update_if_status_cannot_close_a_claimed_run(repo):
    run_id = repo.create(_run())["run_id"]
    assert repo.update_if_status(run_id, "queued", {"status": "running"})
    assert not repo.update_if_status(run_id, "queued", {"status": "environment_error"})
    assert repo.get(run_id)["status"] == "running"


def test_id_generation_is_unique():
    ids = {new_run_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(value.startswith("fr_") and len(value) == 15 for value in ids)


def test_default_repo_is_cached_and_resettable():
    set_run_repo(None)
    first = get_run_repo()
    second = get_run_repo()
    assert first is second
    set_run_repo(None)
