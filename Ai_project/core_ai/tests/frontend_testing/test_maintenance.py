"""
Unit tests for Spec 06 maintenance tasks: stuck-run sweeper + retention.
"""

from datetime import datetime, timedelta
from unittest.mock import patch

from core_ai.celery_tasks import frontend_tasks
from core_ai.repository.frontend_run_repo import InMemoryFrontendRunRepo


def _repo_with_stuck():
    repo = InMemoryFrontendRunRepo()
    repo.create({"user_id": "u", "status": "queued"})
    running = repo.create({"user_id": "u", "status": "running"})
    repo.update(running["run_id"], {
        "started_at": (datetime.utcnow() - timedelta(minutes=30)).isoformat() + "Z",
    })
    fresh = repo.create({"user_id": "u", "status": "running"})
    repo.update(fresh["run_id"], {"started_at": datetime.utcnow().isoformat() + "Z"})
    done = repo.create({"user_id": "u", "status": "completed"})
    return repo, running["run_id"], fresh["run_id"], done["run_id"]


def test_sweep_closes_only_stale_running():
    repo, stuck_id, fresh_id, done_id = _repo_with_stuck()
    with patch.object(frontend_tasks, "get_run_repo", return_value=repo), \
         patch.object(frontend_tasks, "record_audit") as audit:
        out = frontend_tasks.sweep_stuck_runs()
    assert out["swept"] == 1
    assert repo.get(stuck_id)["status"] == "environment_error"
    assert repo.get(stuck_id)["error"]["code"] == "timeout"
    assert repo.get(stuck_id)["finished_at"]
    assert repo.get(fresh_id)["status"] == "running"
    assert repo.get(done_id)["status"] == "completed"
    audit.assert_called_once()
    assert audit.call_args.args[0] == "status_changed"
    assert audit.call_args.args[1] == "system"


def test_sweep_mongo_down_returns_cleanly():
    repo = InMemoryFrontendRunRepo()
    repo.find_stuck_running = lambda cutoff: (_ for _ in ()).throw(
        RuntimeError("mongo down"))
    with patch.object(frontend_tasks, "get_run_repo", return_value=repo):
        out = frontend_tasks.sweep_stuck_runs()
    assert out["swept"] == 0 and "error" in out


def test_sweep_registered_on_test_frontend():
    assert frontend_tasks.sweep_stuck_runs.name == "f6.sweep_stuck_runs"
    assert frontend_tasks.purge_retention.name == "f6.purge_retention"


def test_purge_retention_task_wires_collections():
    db = {"frontend_artifacts.files": object(), "frontend_runs": object()}
    class FakeDB:
        def __getitem__(self, k):
            return db[k]
    with patch.object(frontend_tasks, "get_mongo_db", return_value=FakeDB()), \
         patch.object(frontend_tasks, "purge_expired_artifacts",
                      return_value={"files_deleted": 0, "runs_flagged": 0}), \
         patch.object(frontend_tasks, "purge_old_runs",
                      return_value={"runs_deleted": 0, "files_deleted": 0}):
        out = frontend_tasks.purge_retention()
    assert out["artifacts"]["files_deleted"] == 0
    assert out["runs"]["runs_deleted"] == 0


def test_purge_retention_mongo_down():
    with patch.object(frontend_tasks, "get_mongo_db", return_value=None):
        out = frontend_tasks.purge_retention()
    assert out["error"] == "mongo_unavailable"
