"""
Unit tests for F6 Spec 04 executor worker.

Covers F6DockerRunner (run, reap_expired, _read_result_json), the
_build_run_spec/_map_result helpers, and the f6.run_smoke / f6.reap_expired
task bodies — all with fakes/mocks, no real Docker or Mongo.
"""

import base64
import io
import json
import tarfile
import time
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from core_ai.services.frontend_testing.docker_runner import (
    F6DockerRunner,
    RunResult,
    _read_result_json,
)
from core_ai.services.frontend_testing.statuses import RunStatus
from core_ai.repository.frontend_run_repo import InMemoryFrontendRunRepo
from core_ai.repository.frontend_artifact_repo import (
    InMemoryArtifactStore,
    set_artifact_store,
)
from core_ai.celery_tasks import frontend_tasks


# ── Fakes for the docker SDK ────────────────────────────────────────────────


def _tar_bytes(files):
    """Build an in-memory tar archive {name: bytes|str}."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in files.items():
            if isinstance(data, str):
                data = data.encode("utf-8")
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _result_tar(payload):
    return _tar_bytes({"result.json": json.dumps(payload)})


VALID_RESULT = {
    "schema": 1,
    "mode": "smoke",
    "blocked": False,
    "error": None,
    "pages": [{"url": "https://example.com", "viewport": "desktop"}],
}


class FakeVolume:
    def __init__(self, client, name):
        self.client = client
        self.name = name
        self.removed = False

    def remove(self, force=False):
        self.removed = True


class FakeVolumes:
    def __init__(self, client):
        self.client = client
        self.created = []

    def create(self, name=None, labels=None, **kwargs):
        volume = FakeVolume(self.client, name)
        self.created.append(volume)
        self.client.all_volumes.append(volume)
        return volume

    def get(self, name):
        for volume in self.client.all_volumes:
            if volume.name == name:
                return volume
        raise Exception(f"no such volume: {name}")


class FakeContainer:
    def __init__(self, client, **kwargs):
        self.client = client
        self.kwargs = kwargs
        self.id = "fake-container-id"
        self.name = kwargs.get("name")
        self.labels = dict(kwargs.get("labels") or {})
        self.attrs = {"State": {"OOMKilled": client.oom_killed}}
        self.started = False
        self.killed = False
        self.removed = False
        self.wait_calls = []

    def start(self):
        if self.client.start_error is not None:
            raise self.client.start_error
        self.started = True

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        if self.client.wait_error is not None:
            raise self.client.wait_error
        return self.client.wait_result

    def kill(self):
        self.killed = True

    def reload(self):
        self.attrs = {"State": {"OOMKilled": self.client.oom_killed}}

    def remove(self, force=False):
        self.removed = True
        self.client.removed_containers.append(self)

    def get_archive(self, path):
        if self.client.archive_error is not None:
            raise self.client.archive_error
        if self.client.archive_payload is None:
            raise Exception("archive not found")
        return iter([self.client.archive_payload]), {}


class FakeContainers:
    def __init__(self, client):
        self.client = client
        self.created = []

    def create(self, **kwargs):
        container = FakeContainer(self.client, **kwargs)
        self.created.append(container)
        self.client.all_containers.append(container)
        return container

    def list(self, all=False, filters=None):
        return list(self.client.all_containers)


class FakeDockerClient:
    def __init__(self):
        self.containers = FakeContainers(self)
        self.volumes = FakeVolumes(self)
        self.all_containers = []
        self.all_volumes = []
        self.removed_containers = []
        self.wait_result = {"StatusCode": 0}
        self.wait_error = None
        self.start_error = None
        self.archive_payload = _result_tar(VALID_RESULT)
        self.archive_error = None
        self.oom_killed = False


@pytest.fixture
def docker_client():
    return FakeDockerClient()


@pytest.fixture
def runner(docker_client):
    return F6DockerRunner(docker_client=docker_client)


RUN_SPEC = {"run_id": "fr_unittest01", "run_spec_b64": "e30=", "timeout_s": 30}


# ── T004: client property ───────────────────────────────────────────────────


def test_client_property_uses_docker_client_when_injected(runner, docker_client):
    assert runner.client is docker_client


def test_client_property_lazy_default(monkeypatch):
    fake_sdk_client = MagicMock()
    monkeypatch.setenv("DOCKER_HOST", "tcp://f6_socket_proxy:2375")
    with patch("docker.DockerClient", return_value=fake_sdk_client) as ctor:
        runner = F6DockerRunner()
        assert runner.client is fake_sdk_client
        ctor.assert_called_once_with(base_url="tcp://f6_socket_proxy:2375")


# ── T008: run() happy path (US1) ─────────────────────────────────────────────


def test_run_happy_path(runner, docker_client):
    result = runner.run(RUN_SPEC)

    assert result.started is True
    assert result.exit_code == 0
    assert result.timed_out is False
    assert result.oom_killed is False
    assert isinstance(result.result_json, dict)
    assert result.result_json["schema"] == 1
    assert result.duration_s >= 0

    # Volume created with F6 labels and removed afterwards.
    assert len(docker_client.volumes.created) == 1
    volume = docker_client.volumes.created[0]
    assert volume.name == "f6-out-fr_unittest01"
    assert volume.removed is True

    # Container created once and removed in cleanup.
    assert len(docker_client.containers.created) == 1
    container = docker_client.containers.created[0]
    assert container.removed is True
    assert container.started is True


# ── T009: run() error paths (US2) ────────────────────────────────────────────


def test_run_start_failure(runner, docker_client):
    docker_client.start_error = RuntimeError("docker daemon exploded")
    result = runner.run(RUN_SPEC)

    assert result.started is False
    assert "docker daemon exploded" in (result.start_error or "")
    assert result.exit_code is None
    assert result.result_json is None

    container = docker_client.containers.created[0]
    assert container.removed is True
    assert docker_client.volumes.created[0].removed is True


def test_run_wait_timeout(runner, docker_client):
    docker_client.wait_error = TimeoutError("timed out")
    result = runner.run(RUN_SPEC)

    assert result.started is True
    assert result.timed_out is True
    assert result.exit_code == 124
    container = docker_client.containers.created[0]
    assert container.killed is True
    assert container.removed is True
    assert docker_client.volumes.created[0].removed is True


def test_run_oom_killed(runner, docker_client):
    docker_client.wait_result = {"StatusCode": 137}
    docker_client.oom_killed = True
    result = runner.run(RUN_SPEC)

    assert result.oom_killed is True
    assert result.exit_code == 137
    assert docker_client.containers.created[0].removed is True
    assert docker_client.volumes.created[0].removed is True


def test_run_missing_result_json(runner, docker_client):
    docker_client.archive_error = Exception("no such file")
    result = runner.run(RUN_SPEC)

    assert result.started is True
    assert result.exit_code == 0
    assert result.result_json is None
    assert docker_client.containers.created[0].removed is True
    assert docker_client.volumes.created[0].removed is True


# ── T010: reap_expired (US4) ─────────────────────────────────────────────────


def test_reap_expired_removes_only_expired(runner, docker_client):
    now = time.time()
    expired_old = FakeContainer(docker_client, name="f6-run-old",
                                labels={"atdg.f6": "1", "f6.runner.expires": str(now - 10)})
    expired_edge = FakeContainer(docker_client, name="f6-run-edge",
                                 labels={"atdg.f6": "1", "f6.runner.expires": str(now - 1)})
    fresh = FakeContainer(docker_client, name="f6-run-fresh",
                          labels={"atdg.f6": "1", "f6.runner.expires": str(now + 600)})
    no_label = FakeContainer(docker_client, name="f6-run-nolabel",
                             labels={"atdg.f6": "1"})
    docker_client.all_containers.extend([expired_old, expired_edge, fresh, no_label])

    removed = runner.reap_expired()

    assert removed == 2
    assert expired_old.removed is True
    assert expired_edge.removed is True
    assert fresh.removed is False
    assert no_label.removed is False


def test_reap_expired_never_raises(runner, docker_client):
    docker_client.containers.list = MagicMock(side_effect=RuntimeError("daemon down"))
    assert runner.reap_expired() == 0


# ── T011: _read_result_json ──────────────────────────────────────────────────


def _stub_container(payload=None, error=None):
    container = MagicMock()
    if error is not None:
        container.get_archive.side_effect = error
    elif payload is not None:
        container.get_archive.return_value = (iter([payload]), {})
    else:
        container.get_archive.side_effect = Exception("missing")
    return container


def test_read_result_json_valid():
    payload = _result_tar(VALID_RESULT)
    assert _read_result_json(_stub_container(payload)) == VALID_RESULT


def test_read_result_json_invalid_json():
    payload = _tar_bytes({"result.json": "{not json"})
    assert _read_result_json(_stub_container(payload)) is None


def test_read_result_json_empty_tar():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w"):
        pass
    assert _read_result_json(_stub_container(buf.getvalue())) is None


def test_read_result_json_get_archive_raises():
    assert _read_result_json(_stub_container(error=RuntimeError("gone"))) is None


# ── T012: container network isolation (FR-016, FR-017) ───────────────────────


def test_run_container_network_is_f6_runner_only(runner, docker_client):
    runner.run(RUN_SPEC)
    kwargs = docker_client.containers.created[0].kwargs
    assert kwargs["network"] == "f6_runner"
    spec_text = json.dumps({k: str(v) for k, v in kwargs.items()})
    assert "upm_network" not in spec_text
    assert "f6_control" not in spec_text


# ── T018: _build_run_spec ────────────────────────────────────────────────────


def _decode_spec(b64):
    return json.loads(base64.b64decode(b64).decode("utf-8"))


def _run_doc(configuration=None):
    return {
        "run_id": "fr_spec001",
        "project_id": "p",
        "user_id": "u",
        "target_url": "https://example.com",
        "configuration": configuration or {},
        "status": "queued",
        "error": None,
    }


def test_build_run_spec_valid_config():
    spec = _decode_spec(frontend_tasks._build_run_spec(_run_doc({
        "crawl_depth": 1,
        "max_pages": 5,
        "timeouts": {"navigation_ms": 5000, "total_ms": 60000},
        "user_agent": "TestAgent/2.0",
    })))
    assert spec["schema"] == 1
    assert spec["run_id"] == "fr_spec001"
    assert spec["mode"] == "smoke"
    assert spec["target_url"] == "https://example.com"
    assert spec["crawl_depth"] == 1
    assert spec["max_pages"] == 5
    assert spec["timeouts"] == {"navigation_ms": 5000, "total_ms": 60000}
    assert spec["user_agent"] == "TestAgent/2.0"


def test_build_run_spec_clamps_depth():
    for bad in (2, -1, "x", None, True):
        spec = _decode_spec(frontend_tasks._build_run_spec(_run_doc({"crawl_depth": bad})))
        assert spec["crawl_depth"] == 0


def test_build_run_spec_clamps_max_pages():
    for bad in (0, 11, "x", None, True, 3.5):
        spec = _decode_spec(frontend_tasks._build_run_spec(_run_doc({"max_pages": bad})))
        assert spec["max_pages"] == 1
    spec = _decode_spec(frontend_tasks._build_run_spec(_run_doc({"max_pages": 10})))
    assert spec["max_pages"] == 10


def test_build_run_spec_defaults_and_non_dict_config():
    spec = _decode_spec(frontend_tasks._build_run_spec(_run_doc()))
    assert spec["crawl_depth"] == 0
    assert spec["max_pages"] == 1
    assert "timeouts" not in spec
    assert "user_agent" not in spec

    spec = _decode_spec(frontend_tasks._build_run_spec(_run_doc({"timeouts": "bad", "user_agent": 42})))
    assert "timeouts" not in spec
    assert "user_agent" not in spec

    spec = _decode_spec(frontend_tasks._build_run_spec({**_run_doc(), "configuration": None}))
    assert spec["crawl_depth"] == 0
    assert spec["max_pages"] == 1


def test_build_run_spec_partial_timeouts():
    spec = _decode_spec(frontend_tasks._build_run_spec(_run_doc({
        "timeouts": {"navigation_ms": 9000},
    })))
    assert spec["timeouts"]["navigation_ms"] == 9000
    assert spec["timeouts"]["total_ms"] == 180000


# ── T019: _map_result ────────────────────────────────────────────────────────


def _rr(**kwargs):
    base = dict(run_id="fr_x", started=True, exit_code=0, result_json=None,
                start_error=None, timed_out=False, oom_killed=False, duration_s=0.1)
    base.update(kwargs)
    return RunResult(**base)


def test_map_result_completed():
    status, error = frontend_tasks._map_result(_rr(result_json=VALID_RESULT))
    assert status == RunStatus.COMPLETED
    assert error is None


def test_map_result_completed_with_issues_blocked_flag():
    status, error = frontend_tasks._map_result(_rr(result_json={**VALID_RESULT, "blocked": True}))
    assert status == RunStatus.COMPLETED_WITH_ISSUES
    assert error["code"] == "blocked_by_guard"


def test_map_result_completed_with_issues_runner_error():
    result = {**VALID_RESULT, "error": {"code": "page_check_failed", "message": "boom", "details": {"x": 1}}}
    status, error = frontend_tasks._map_result(_rr(result_json=result))
    assert status == RunStatus.COMPLETED_WITH_ISSUES
    assert error["code"] == "page_check_failed"
    assert error["details"] == {"x": 1}


def test_map_result_missing_result():
    status, error = frontend_tasks._map_result(_rr(result_json=None))
    assert status == RunStatus.ENVIRONMENT_ERROR
    assert error["code"] == "missing_result"


def test_map_result_missing_result_bad_schema():
    status, error = frontend_tasks._map_result(_rr(result_json={"schema": 2}))
    assert status == RunStatus.ENVIRONMENT_ERROR
    assert error["code"] == "missing_result"


@pytest.mark.parametrize("code,expected_status,expected_code", [
    (2, RunStatus.ENVIRONMENT_ERROR, "proxy_unavailable"),
    (3, RunStatus.COMPLETED_WITH_ISSUES, "blocked_by_guard"),
    (4, RunStatus.COMPLETED_WITH_ISSUES, "root_unreachable"),
    (70, RunStatus.ENVIRONMENT_ERROR, "runner_internal_error"),
    (1, RunStatus.ENVIRONMENT_ERROR, "runner_internal_error"),
    (None, RunStatus.ENVIRONMENT_ERROR, "runner_internal_error"),
])
def test_map_result_exit_codes(code, expected_status, expected_code):
    status, error = frontend_tasks._map_result(_rr(exit_code=code))
    assert status == expected_status
    assert error["code"] == expected_code


def test_map_result_timeout_flag_and_124():
    for kwargs in ({"timed_out": True, "exit_code": 124}, {"exit_code": 124}):
        status, error = frontend_tasks._map_result(_rr(**kwargs))
        assert status == RunStatus.ENVIRONMENT_ERROR
        assert error["code"] == "runner_timeout"


def test_map_result_oom_flag_and_137():
    for kwargs in ({"oom_killed": True, "exit_code": 137}, {"exit_code": 137}):
        status, error = frontend_tasks._map_result(_rr(**kwargs))
        assert status == RunStatus.ENVIRONMENT_ERROR
        assert error["code"] == "runner_oom"


def test_map_result_not_started():
    status, error = frontend_tasks._map_result(
        _rr(started=False, exit_code=None, start_error="boom"))
    assert status == RunStatus.ENVIRONMENT_ERROR
    assert error["code"] == "container_start_failed"
    assert "boom" in error["message"]


# ── T020–T022: f6.run_smoke task ─────────────────────────────────────────────


@pytest.fixture
def run_repo():
    repo = InMemoryFrontendRunRepo()
    artifact_store = InMemoryArtifactStore()
    set_artifact_store(artifact_store)
    try:
        with patch.object(frontend_tasks, "get_run_repo", return_value=repo):
            yield repo
    finally:
        set_artifact_store(None)


def _fake_runner_class(result):
    calls = []

    class FakeRunner:
        def __init__(self, docker_client=None):
            pass

        def run(self, run_spec):
            calls.append(run_spec)
            return result

    return FakeRunner, calls


def _create_run(repo, status="queued", **extra):
    doc = {
        "project_id": "p1",
        "user_id": "u1",
        "target_url": "https://example.com",
        "configuration": {},
        "status": status,
        "error": None,
    }
    doc.update(extra)
    return repo.create(doc)


def test_run_smoke_completes_run(run_repo):
    created = _create_run(run_repo)
    result = RunResult(run_id=created["run_id"], started=True, exit_code=0,
                       result_json=VALID_RESULT, duration_s=1.0)
    FakeRunner, calls = _fake_runner_class(result)

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["status"] == RunStatus.COMPLETED
    assert len(calls) == 1
    assert calls[0]["run_id"] == created["run_id"]
    assert calls[0]["timeout_s"] > 0

    stored = run_repo.get(created["run_id"])
    assert stored["status"] == RunStatus.COMPLETED
    assert stored["error"] is None
    assert stored["exit_code"] == 0
    assert stored["blocked"] is False
    expected_pages = [
        {**p, "screenshot_artifact_id": None} for p in VALID_RESULT["pages"]
    ]
    assert stored["pages"] == expected_pages
    assert stored["artifacts"] == []
    assert stored["artifacts_expired"] is False
    assert stored["started_at"]
    assert stored["finished_at"]


def test_run_smoke_environment_error(run_repo):
    created = _create_run(run_repo)
    result = RunResult(run_id=created["run_id"], started=False,
                       start_error="cannot connect", duration_s=0.0)
    FakeRunner, _ = _fake_runner_class(result)

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["status"] == RunStatus.ENVIRONMENT_ERROR
    stored = run_repo.get(created["run_id"])
    assert stored["status"] == RunStatus.ENVIRONMENT_ERROR
    assert stored["error"]["code"] == "container_start_failed"
    assert stored["exit_code"] is None


def test_run_smoke_skips_terminal(run_repo):
    created = _create_run(run_repo, status=RunStatus.COMPLETED)
    FakeRunner, calls = _fake_runner_class(RunResult(run_id=created["run_id"]))

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["reason"] == "terminal"
    assert calls == []


def test_run_smoke_missing_run(run_repo):
    FakeRunner, calls = _fake_runner_class(RunResult(run_id="fr_none"))
    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke("fr_doesnotexist")
    assert out["reason"] == "not_found"
    assert calls == []


def test_run_smoke_stale_running_skipped(run_repo):
    stale_started = (datetime.utcnow() - timedelta(seconds=99999)).isoformat() + "Z"
    created = _create_run(run_repo, status=RunStatus.RUNNING, started_at=stale_started)
    FakeRunner, calls = _fake_runner_class(RunResult(run_id=created["run_id"]))

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["reason"] == "stale_running"
    assert calls == []
    assert run_repo.get(created["run_id"])["status"] == RunStatus.RUNNING


def test_run_smoke_fresh_running_proceeds(run_repo):
    # A fresh 'running' is this task's own earlier attempt (e.g. Celery retry
    # after a failed terminal write) — it must re-execute, not skip.
    fresh_started = datetime.utcnow().isoformat() + "Z"
    created = _create_run(run_repo, status=RunStatus.RUNNING, started_at=fresh_started)
    result = RunResult(run_id=created["run_id"], started=True, exit_code=0,
                       result_json=VALID_RESULT, duration_s=1.0)
    FakeRunner, calls = _fake_runner_class(result)

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke(created["run_id"])

    assert len(calls) == 1
    assert out["status"] == RunStatus.COMPLETED


def test_run_smoke_terminal_update_retries(run_repo):
    created = _create_run(run_repo)
    result = RunResult(run_id=created["run_id"], started=True, exit_code=0,
                       result_json=VALID_RESULT, duration_s=1.0)
    FakeRunner, _ = _fake_runner_class(result)

    real_update = run_repo.update
    calls = {"n": 0}

    def flaky_update(run_id, fields):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("mongo down")
        return real_update(run_id, fields)

    task = frontend_tasks.run_smoke
    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner), \
         patch.object(run_repo, "update", side_effect=flaky_update), \
         patch.object(task, "retry", side_effect=RuntimeError("retry")) as retry:
        with pytest.raises(RuntimeError):
            task(created["run_id"])
        retry.assert_called_once()


# ── Spec 05: /out archival + artifact ingestion ─────────────────────────────


def test_run_populates_out_files(runner, docker_client):
    result = runner.run(RUN_SPEC)
    # FakeContainer.get_archive returns the same tar for any path; the /out
    # archive normalizes member names to /out-relative paths.
    assert isinstance(result.out_files, dict)
    assert "result.json" in result.out_files


def test_run_archive_failure_tolerated(runner, docker_client):
    docker_client.archive_error = Exception("archive gone")
    result = runner.run(RUN_SPEC)
    # result.json read also fails -> missing_result environment_error path,
    # but cleanup still ran and out_files is an empty dict.
    assert result.out_files == {}
    assert docker_client.containers.created[0].removed is True
    assert docker_client.volumes.created[0].removed is True


def test_run_smoke_stores_artifacts_and_links_pages(run_repo):
    created = _create_run(run_repo)
    result_json = {
        "schema": 1, "mode": "smoke", "blocked": False, "error": None,
        "pages": [{"url": "https://example.com", "viewport": "desktop",
                   "screenshot": "screenshots/home_desktop.png", "checks": []}],
        "traces": {"desktop": "trace-desktop.zip"},
    }
    result = RunResult(run_id=created["run_id"], started=True, exit_code=0,
                       result_json=result_json, duration_s=1.0)
    # Patch get_archive so /out archive returns artifact files while
    # /out/result.json returns the result tar.
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    zdata = b"PK\x03\x04" + b"\x00" * 32
    result.out_files = {
        "result.json": json.dumps(result_json).encode(),
        "screenshots/home_desktop.png": png,
        "trace-desktop.zip": zdata,
    }
    FakeRunner, _ = _fake_runner_class(result)

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["status"] == RunStatus.COMPLETED
    stored = run_repo.get(created["run_id"])
    assert stored["artifacts_expired"] is False
    types = sorted(a["type"] for a in stored["artifacts"])
    assert types == ["result", "screenshot", "trace"]
    shot = next(a for a in stored["artifacts"] if a["type"] == "screenshot")
    assert stored["pages"][0]["screenshot_artifact_id"] == shot["id"]

    # Idempotent: second ingestion yields identical artifact ids.
    store = frontend_tasks.get_artifact_store()
    again = store.store_run_artifacts(
        stored, result_json, result.out_files)
    assert [a["id"] for a in again["artifacts"]] == \
        [a["id"] for a in stored["artifacts"]]


def test_run_smoke_partial_artifacts_on_blocked(run_repo):
    created = _create_run(run_repo)
    result_json = {
        "schema": 1, "mode": "smoke", "blocked": True, "error": None,
        "pages": [], "traces": {},
    }
    result = RunResult(run_id=created["run_id"], started=True, exit_code=3,
                       result_json=result_json, duration_s=1.0,
                       out_files={"result.json": json.dumps(result_json).encode()})
    FakeRunner, _ = _fake_runner_class(result)

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner):
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["status"] == RunStatus.COMPLETED_WITH_ISSUES
    stored = run_repo.get(created["run_id"])
    assert [a["type"] for a in stored["artifacts"]] == ["result"]


# ── Spec 07: scenario mode ──────────────────────────────────────────────────


def _scenario_doc(**extra):
    doc = _run_doc({})
    doc.update({
        "mode": "scenario",
        "scenario": {
            "steps": [
                {"action": "goto", "url": "/login"},
                {"action": "fill", "target": {"label": "Password"},
                 "value": "${secret:PW}"},
                {"action": "click",
                 "target": {"role": "button", "name": "Sign in"}},
            ],
            "allow_submit": True,
            "viewports": ["desktop", "mobile"],
        },
    })
    doc.update(extra)
    return doc


def test_build_run_spec_scenario():
    spec = _decode_spec(frontend_tasks._build_run_spec(_scenario_doc()))
    assert spec["mode"] == "scenario"
    assert spec["steps"] == _scenario_doc()["scenario"]["steps"]
    assert spec["allow_submit"] is True
    assert spec["step_timeout_ms"] == 10000
    assert [v["name"] for v in spec["viewports"]] == ["desktop", "mobile"]
    assert "crawl_depth" not in spec and "max_pages" not in spec
    # Secret refs travel as references only — never plaintext.
    assert "${secret:PW}" in json.dumps(spec["steps"])


def test_build_run_spec_scenario_timeouts_and_ua():
    doc = _scenario_doc(configuration={
        "timeouts": {"navigation_ms": 9000, "total_ms": 120000},
        "user_agent": "Agent/9",
    })
    spec = _decode_spec(frontend_tasks._build_run_spec(doc))
    assert spec["timeouts"] == {"navigation_ms": 9000, "total_ms": 120000}
    assert spec["user_agent"] == "Agent/9"


def test_map_result_step_failed():
    result = {
        **VALID_RESULT,
        "steps": [
            {"index": 0, "viewport": "desktop", "action": "goto",
             "status": "passed", "duration_ms": 5, "message": None},
            {"index": 1, "viewport": "desktop", "action": "expect_url",
             "status": "failed", "duration_ms": 9,
             "message": "expect_url failed"},
        ],
    }
    status, error = frontend_tasks._map_result(_rr(result_json=result))
    assert status == RunStatus.COMPLETED_WITH_ISSUES
    assert error["code"] == "step_failed"
    assert error["details"] == {"step": 1, "action": "expect_url"}


def test_map_result_all_steps_passed_completes():
    result = {
        **VALID_RESULT,
        "steps": [{"index": 0, "viewport": "desktop", "action": "goto",
                   "status": "passed", "duration_ms": 5, "message": None}],
    }
    status, error = frontend_tasks._map_result(_rr(result_json=result))
    assert status == RunStatus.COMPLETED
    assert error is None


def test_run_smoke_scenario_end_to_end(run_repo):
    created = _create_run(
        run_repo, mode="scenario",
        scenario={
            "steps": [{"action": "goto", "url": "/login"}],
            "allow_submit": False,
            "viewports": ["desktop"],
        })
    secret = "sup3r-s3cret-value"
    result_json = {
        "schema": 1, "mode": "scenario", "blocked": False, "error": None,
        "pages": [],
        "steps": [
            {"index": 0, "viewport": "desktop", "action": "goto",
             "status": "passed", "duration_ms": 3, "message": None},
            {"index": 1, "viewport": "desktop", "action": "fill",
             "status": "failed", "duration_ms": 7,
             "message": f"filled {secret} then timed out"},
        ],
        "traces": {"desktop": "trace-desktop.zip"},
    }
    import zipfile
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("trace.html", f"<input value='{secret}'>")
    result = RunResult(run_id=created["run_id"], started=True, exit_code=0,
                       result_json=result_json, duration_s=1.0,
                       out_files={
                           "result.json": json.dumps(result_json).encode(),
                           "trace-desktop.zip": zip_buf.getvalue(),
                       })
    FakeRunner, calls = _fake_runner_class(result)

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner), \
         patch.object(frontend_tasks.f6_secrets, "resolve_for_run",
                      return_value={"PW": secret}), \
         patch.object(frontend_tasks.f6_secrets, "delete_for_run") as delete_mock:
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["status"] == RunStatus.COMPLETED_WITH_ISSUES
    assert len(calls) == 1
    # secrets_b64 env was injected for the container
    assert calls[0].get("secrets_b64")
    env_payload = json.loads(base64.b64decode(calls[0]["secrets_b64"]))
    assert env_payload == {"PW": secret}
    # run spec itself carries only the ${secret:} reference form
    spec = _decode_spec(calls[0]["run_spec_b64"])
    assert spec["mode"] == "scenario"
    assert secret not in json.dumps(spec)

    stored = run_repo.get(created["run_id"])
    assert stored["status"] == RunStatus.COMPLETED_WITH_ISSUES
    assert stored["error"]["code"] == "step_failed"
    assert len(stored["steps"]) == 2
    assert stored["steps"][1]["status"] == "failed"
    # Secret redacted from persisted step messages and artifacts
    assert secret not in json.dumps(stored["steps"])
    assert "***" in stored["steps"][1]["message"]
    # Trace zip bytes were redacted before artifact ingestion.
    trace_art = next(a for a in stored["artifacts"] if a["type"] == "trace")
    store = frontend_tasks.get_artifact_store()
    art = store.get_artifact(created["run_id"], trace_art["id"])
    assert secret.encode() not in art["data"]
    assert b"***" in art["data"]
    delete_mock.assert_called_once_with(created["run_id"])


def test_run_smoke_scenario_no_secrets_still_cleans_up(run_repo):
    created = _create_run(
        run_repo, mode="scenario",
        scenario={"steps": [{"action": "goto", "url": "/"}],
                  "allow_submit": False, "viewports": ["desktop"]})
    result_json = {"schema": 1, "mode": "scenario", "blocked": False,
                   "error": None, "pages": [], "steps": [], "traces": {}}
    result = RunResult(run_id=created["run_id"], started=True, exit_code=0,
                       result_json=result_json, duration_s=0.5)
    FakeRunner, calls = _fake_runner_class(result)

    with patch.object(frontend_tasks, "F6DockerRunner", FakeRunner), \
         patch.object(frontend_tasks.f6_secrets, "resolve_for_run",
                      return_value={}), \
         patch.object(frontend_tasks.f6_secrets, "delete_for_run") as delete_mock:
        out = frontend_tasks.run_smoke(created["run_id"])

    assert out["status"] == RunStatus.COMPLETED
    assert calls[0].get("secrets_b64") is None
    assert "steps" in run_repo.get(created["run_id"])
    delete_mock.assert_called_once_with(created["run_id"])
