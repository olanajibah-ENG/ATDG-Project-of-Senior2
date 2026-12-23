"""
F6 Celery tasks — Spec 04 executor worker.

``f6.run_smoke`` executes one queued frontend run inside an ephemeral
``atdg-f6-runner:1`` container via ``F6DockerRunner`` and writes the terminal
status back to ``frontend_runs``. ``f6.reap_expired`` periodically removes
runner containers past their ``f6.runner.expires`` label TTL.

Both tasks live on the ``test_frontend`` queue (Redis DB 1), consumed only by
``f6_worker``. Feature 1 queues and Redis DB 0 are untouched.
"""

import base64
import json
import logging
from datetime import datetime, timezone

from celery import shared_task
from celery.signals import worker_ready
from django.conf import settings

from core_ai.services.frontend_testing import RunStatus, get_run_repo
from core_ai.repository.frontend_artifact_repo import get_artifact_store
from core_ai.repository.frontend_audit_repo import record_audit
from core_ai.repository.frontend_secret_repo import get_secret_repo
from core_ai.services.frontend_testing.docker_runner import F6DockerRunner
from core_ai.services.frontend_testing import secrets as f6_secrets
from core_ai.services.frontend_testing.retention import (
    purge_expired_artifacts,
    purge_old_runs,
)
from core_ai.mongo_utils import get_mongo_db

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = frozenset({
    RunStatus.COMPLETED,
    RunStatus.COMPLETED_WITH_ISSUES,
    RunStatus.FAILED,
    RunStatus.CANCELLED,
    RunStatus.ENVIRONMENT_ERROR,
})

_DEFAULT_TIMEOUTS = {"navigation_ms": 30000, "total_ms": 180000}
_DEFAULT_USER_AGENT = "ATDG-FrontendTester/1.0"

# Spec 07: scenario viewport names → runner viewport dicts.
_SCENARIO_VIEWPORT_DEFS = {
    "desktop": {"name": "desktop", "width": 1280, "height": 800, "mobile": False},
    "mobile": {"name": "mobile", "width": 375, "height": 667, "mobile": True},
}


def _timeout_seconds() -> int:
    try:
        value = int(getattr(settings, "F6_RUNNER_TIMEOUT_SECONDS", 180))
    except (TypeError, ValueError):
        value = 180
    return value if value > 0 else 180


def _parse_started_at(value):
    """Normalize a stored ``started_at`` (datetime or ISO string) to naive UTC."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _first_failed_step(steps):
    """Return the first step dict with status 'failed', or None."""
    if not isinstance(steps, list):
        return None
    for step in steps:
        if isinstance(step, dict) and step.get("status") == "failed":
            return step
    return None


def _spec_total_ms(run: dict) -> int:
    """Extract the effective total_ms budget from a run doc's config."""
    config = run.get("configuration")
    config = config if isinstance(config, dict) else {}
    raw = config.get("timeouts")
    if isinstance(raw, dict):
        value = raw.get("total_ms")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            # Mirror the runner-side cap (240 s) for headroom math.
            return min(value, 240000)
    return _DEFAULT_TIMEOUTS["total_ms"]


def _build_run_spec(run: dict) -> str:
    """Build the Base64 run spec from a run document (OQ-2 extract-with-defaults)."""
    config = run.get("configuration")
    if not isinstance(config, dict):
        config = {}

    depth = config.get("crawl_depth", 0)
    if isinstance(depth, bool):
        depth = 0
    else:
        try:
            depth = int(depth)
        except (TypeError, ValueError):
            depth = 0
    if depth not in (0, 1):
        depth = 0

    max_pages = config.get("max_pages", 1)
    if isinstance(max_pages, bool) or not isinstance(max_pages, int):
        max_pages = 1
    if not 1 <= max_pages <= 10:
        max_pages = 1

    spec = {
        "schema": 1,
        "run_id": run["run_id"],
        "mode": run.get("mode") or "smoke",
        "target_url": run["target_url"],
    }

    if spec["mode"] == "scenario":
        # Spec 07: scenario spec — no crawl fields; steps carry
        # ${secret:NAME} references only (values travel via F6_SECRETS_B64).
        scenario = run.get("scenario") or {}
        spec["steps"] = scenario.get("steps") or []
        spec["allow_submit"] = bool(scenario.get("allow_submit"))
        try:
            step_timeout = int(getattr(settings, "F6_SCENARIO_STEP_TIMEOUT_MS", 10000))
        except (TypeError, ValueError):
            step_timeout = 10000
        spec["step_timeout_ms"] = min(max(step_timeout, 1000), 30000)
        vnames = scenario.get("viewports") or ["desktop"]
        spec["viewports"] = [
            dict(_SCENARIO_VIEWPORT_DEFS[v]) for v in vnames
            if v in _SCENARIO_VIEWPORT_DEFS
        ] or [dict(_SCENARIO_VIEWPORT_DEFS["desktop"])]
    else:
        spec["crawl_depth"] = depth
        spec["max_pages"] = max_pages

    if "timeouts" in config:
        raw_timeouts = config.get("timeouts")
        if isinstance(raw_timeouts, dict):
            timeouts = dict(_DEFAULT_TIMEOUTS)
            for key in ("navigation_ms", "total_ms"):
                value = raw_timeouts.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                    timeouts[key] = value
            spec["timeouts"] = timeouts

    user_agent = config.get("user_agent")
    if isinstance(user_agent, str) and user_agent.strip():
        spec["user_agent"] = user_agent

    payload = json.dumps(spec, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(payload).decode("ascii")


def _error(code: str, message: str, details=None) -> dict:
    return {"code": code, "message": message, "details": details or {}}


def _map_result(run_result) -> tuple:
    """Map a ``RunResult`` to ``(RunStatus value, error dict | None)``.

    Implements the exit-code table in spec.md § 7.
    """
    if not run_result.started:
        return RunStatus.ENVIRONMENT_ERROR, _error(
            "container_start_failed",
            run_result.start_error or "Runner container failed to start.",
        )
    if run_result.timed_out or run_result.exit_code == 124:
        return RunStatus.ENVIRONMENT_ERROR, _error(
            "runner_timeout", "Runner exceeded the configured timeout."
        )
    if run_result.oom_killed or run_result.exit_code == 137:
        return RunStatus.ENVIRONMENT_ERROR, _error(
            "runner_oom", "Runner container was killed (OOM)."
        )

    code = run_result.exit_code
    result_json = run_result.result_json

    if code == 0:
        if not isinstance(result_json, dict) or result_json.get("schema") != 1:
            return RunStatus.ENVIRONMENT_ERROR, _error(
                "missing_result", "Runner exited 0 but produced no valid result.json."
            )
        if result_json.get("blocked"):
            return RunStatus.COMPLETED_WITH_ISSUES, _error(
                "blocked_by_guard", "Browser navigation was blocked by the L2 guard."
            )
        runner_error = result_json.get("error")
        if isinstance(runner_error, dict) and runner_error.get("code"):
            return RunStatus.COMPLETED_WITH_ISSUES, {
                "code": str(runner_error.get("code")),
                "message": str(runner_error.get("message") or "Runner reported an error."),
                "details": runner_error.get("details") or {},
            }
        # Spec 07: any failed scenario step → completed_with_issues.
        failed_step = _first_failed_step(result_json.get("steps"))
        if failed_step is not None:
            return RunStatus.COMPLETED_WITH_ISSUES, _error(
                "step_failed",
                f"Scenario step {failed_step.get('index')} ({failed_step.get('action')}) failed.",
                {"step": failed_step.get("index"),
                 "action": failed_step.get("action")},
            )
        return RunStatus.COMPLETED, None

    if code == 2:
        return RunStatus.ENVIRONMENT_ERROR, _error(
            "proxy_unavailable", "Egress proxy was unavailable to the runner."
        )
    if code == 3:
        return RunStatus.COMPLETED_WITH_ISSUES, _error(
            "blocked_by_guard", "Target URL was blocked by the L2 guard."
        )
    if code == 4:
        return RunStatus.COMPLETED_WITH_ISSUES, _error(
            "root_unreachable", "Target root page was unreachable or not HTML."
        )
    # 70, None, and any other unexpected code.
    return RunStatus.ENVIRONMENT_ERROR, _error(
        "runner_internal_error", "Runner exited with an unexpected code."
    )


@shared_task(bind=True, name="f6.run_smoke", queue="test_frontend",
             max_retries=3, default_retry_delay=30)
def run_smoke(self, run_id):
    """Execute one queued F6 run end-to-end (Spec 04 FR-008)."""
    repo = get_run_repo()
    run = repo.get(run_id)
    if run is None:
        logger.warning("[F6] f6.run_smoke: run %s not found", run_id)
        return {"run_id": run_id, "done": True, "reason": "not_found"}

    current = run.get("status")
    if current in TERMINAL_STATUSES:
        return {"run_id": run_id, "done": True, "reason": "terminal", "status": current}
    if current == RunStatus.RUNNING:
        # Duplicate-run guard (FR-008 step 2): a 'running' run whose started_at
        # is older than timeout+60s is stale — a previous attempt died mid-run
        # and its container may still exist — so skip it. A fresh 'running'
        # run is this task's own earlier attempt (e.g. Celery retry after a
        # failed terminal write) and execution proceeds.
        started = _parse_started_at(run.get("started_at"))
        stale_after = _timeout_seconds() + 60
        age = (datetime.utcnow() - started).total_seconds() if started else None
        if age is not None and age > stale_after:
            logger.info("[F6] f6.run_smoke: run %s running for %ss (> %ss); skipping",
                        run_id, int(age), stale_after)
            return {"run_id": run_id, "done": True, "reason": "stale_running"}

    running_fields = {"status": RunStatus.RUNNING, "started_at": _utcnow_iso()}
    if current == RunStatus.QUEUED:
        # Compete atomically with the API's dispatch-failure compensation.
        if not repo.update_if_status(run_id, RunStatus.QUEUED, running_fields):
            return {"run_id": run_id, "done": True, "reason": "already_claimed"}
    else:
        repo.update(run_id, running_fields)
    record_audit("status_changed", "worker", run_id, changes={
        "status": {"from": current, "to": RunStatus.RUNNING},
    })

    run_spec_b64 = _build_run_spec(run)

    # Spec 07: resolve secrets for scenario runs. Values exist only in
    # memory here and inside the runner container env — never in the run
    # doc, Celery message, logs, or artifacts.
    secret_values = {}
    secrets_b64_env = None
    if (run.get("mode") or "smoke") == "scenario":
        try:
            secret_values = f6_secrets.resolve_for_run(run_id)
        except Exception as exc:
            logger.error("[F6] f6.run_smoke: secret resolution failed for %s: %s",
                         run_id, exc)
            secret_values = {}
        if secret_values:
            secrets_b64_env = f6_secrets.secrets_b64(secret_values)

    # Docker kill must sit above the runner's internal budget plus margin
    # so /out artifacts are archived before any container kill.
    needed_s = int(_spec_total_ms(run) / 1000) + 30
    timeout_s = max(_timeout_seconds(), needed_s)

    run_result = F6DockerRunner().run({
        "run_id": run_id,
        "run_spec_b64": run_spec_b64,
        "timeout_s": timeout_s,
        "secrets_b64": secrets_b64_env,
    })

    status_value, error = _map_result(run_result)
    result_json = run_result.result_json if isinstance(run_result.result_json, dict) else {}

    # Spec 07: redact resolved secret values from the result payload and
    # every /out file BEFORE artifact ingestion (trace zips, result.json,
    # screenshots are binary-safe no-ops for redact_zip_bytes/text paths).
    out_files = dict(run_result.out_files or {})
    if secret_values:
        result_json = f6_secrets.redact_json_strings(result_json, secret_values)
        for name, blob in list(out_files.items()):
            if not isinstance(blob, (bytes, bytearray)):
                continue
            if name.endswith(".zip"):
                out_files[name] = f6_secrets.redact_zip_bytes(bytes(blob), secret_values)
            else:
                try:
                    text = bytes(blob).decode("utf-8")
                except UnicodeDecodeError:
                    continue
                redacted = f6_secrets.redact_text(text, secret_values)
                if redacted != text:
                    out_files[name] = redacted.encode("utf-8")

    # Spec 05: persist /out artifacts (idempotent across Celery retries).
    # Policy drops never raise; a catastrophic store failure propagates so the
    # task retries before the terminal status is committed (FR-020/FR-021).
    art = get_artifact_store().store_run_artifacts(
        run, result_json, out_files)

    pages = []
    for page in result_json.get("pages") or []:
        if isinstance(page, dict):
            page = dict(page)
            shot = page.get("screenshot")
            page["screenshot_artifact_id"] = (
                art["screenshot_ids"].get(shot) if isinstance(shot, str) else None
            )
        pages.append(page)

    # Spec 07: steps[] results with failure/explicit screenshot artifact links.
    steps = []
    for step in result_json.get("steps") or []:
        if isinstance(step, dict):
            step = dict(step)
            shot = step.get("screenshot")
            step["screenshot_artifact_id"] = (
                art["screenshot_ids"].get(shot) if isinstance(shot, str) else None
            )
        steps.append(step)

    terminal = {
        "status": status_value,
        "error": error,
        "finished_at": _utcnow_iso(),
        "pages": pages,
        "exit_code": run_result.exit_code,
        "blocked": bool(result_json.get("blocked")),
        "artifacts": art["artifacts"],
        "artifacts_expired": False,
    }
    if (run.get("mode") or "smoke") == "scenario":
        terminal["steps"] = steps
    try:
        repo.update(run_id, terminal)
    except Exception as exc:
        # Container and volume are already cleaned up inside run()'s finally;
        # only the Mongo write is retried (FR-010). Secrets are kept so the
        # retry can still resolve them.
        logger.error("[F6] f6.run_smoke: terminal update failed for %s: %s", run_id, exc)
        raise self.retry(exc=exc)

    # Spec 07: secrets are single-run; delete once the terminal state is
    # committed. The frontend_secrets TTL index is the crash backstop.
    if secret_values or (run.get("mode") or "smoke") == "scenario":
        f6_secrets.delete_for_run(run_id)

    record_audit("status_changed", "worker", run_id, changes={
        "status": {"from": RunStatus.RUNNING, "to": status_value},
        "error_code": (error or {}).get("code") if isinstance(error, dict) else None,
    })
    return {"run_id": run_id, "done": True, "status": status_value}


@shared_task(name="f6.reap_expired", queue="test_frontend", ignore_result=True)
def reap_expired_runners():
    """Remove runner containers whose expires label has passed (FR-009)."""
    return F6DockerRunner().reap_expired()


def _stuck_run_minutes() -> int:
    try:
        value = int(getattr(settings, "F6_STUCK_RUN_MINUTES", 10))
    except (TypeError, ValueError):
        value = 10
    return value if value > 0 else 10


@shared_task(name="f6.sweep_stuck_runs", queue="test_frontend",
             ignore_result=True)
def sweep_stuck_runs():
    """Close runs stuck in ``running`` beyond the stuck threshold (Spec 06).

    Marks them ``environment_error``/``timeout`` so they cannot stay
    ``running`` forever after a worker crash. Per-run failures are logged,
    never raised.
    """
    from datetime import timedelta
    repo = get_run_repo()
    cutoff = datetime.utcnow() - timedelta(minutes=_stuck_run_minutes())
    try:
        stuck = repo.find_stuck_running(cutoff)
    except Exception as exc:
        logger.error("[F6] f6.sweep_stuck_runs: query failed: %s", exc)
        return {"swept": 0, "error": str(exc)}

    swept = 0
    for run in stuck:
        run_id = run.get("run_id")
        try:
            repo.update(run_id, {
                "status": RunStatus.ENVIRONMENT_ERROR,
                "error": {
                    "code": "timeout",
                    "message": "Run exceeded the maximum duration and was "
                               "closed by the stuck-run sweeper.",
                },
                "finished_at": _utcnow_iso(),
            })
            record_audit("status_changed", "system", run_id, changes={
                "status": {"from": RunStatus.RUNNING,
                           "to": RunStatus.ENVIRONMENT_ERROR},
                "error_code": "timeout",
            })
            swept += 1
            logger.warning("[F6] f6.sweep_stuck_runs: closed stuck run %s", run_id)
        except Exception as exc:
            logger.error("[F6] f6.sweep_stuck_runs: failed on %s: %s",
                         run_id, exc)
    return {"swept": swept}


@shared_task(name="f6.purge_retention", queue="test_frontend",
             ignore_result=True)
def purge_retention():
    """Run the Spec 06 retention purge (artifacts 30d, runs 90d)."""
    db = get_mongo_db()
    if db is None:
        logger.error("[F6] f6.purge_retention: MongoDB unavailable")
        return {"error": "mongo_unavailable"}
    settings_obj = getattr(settings, "F6_ARTIFACTS_COLLECTION", "frontend_artifacts")
    files_col = db[f"{settings_obj}.files"]
    runs_col = db[settings.F6_RUNS_COLLECTION]
    try:
        art = purge_expired_artifacts(files_col, runs_col)
        runs = purge_old_runs(runs_col, files_col)
    except Exception as exc:
        logger.error("[F6] f6.purge_retention failed: %s", exc)
        return {"error": str(exc)}
    try:
        secrets_purged = get_secret_repo().delete_expired()
    except Exception as exc:
        logger.warning("[F6] f6.purge_retention: secret cleanup failed: %s", exc)
        secrets_purged = 0
    return {"artifacts": art, "runs": runs, "secrets": secrets_purged}


@worker_ready.connect
def schedule_f6_runner_cleanup(sender, **kwargs):
    """Schedule ``f6.reap_expired`` every 300s on workers consuming test_frontend."""
    consumer = getattr(sender, "task_consumer", None)
    queues = getattr(consumer, "queues", None) or []
    if any(getattr(q, "name", None) == "test_frontend" for q in queues):
        sender.timer.call_repeatedly(300, reap_expired_runners.apply_async,
                                     kwargs={"expires": 300})
        sweep_s = int(getattr(settings, "F6_SWEEP_INTERVAL_SECONDS", 300))
        sender.timer.call_repeatedly(
            sweep_s, sweep_stuck_runs.apply_async,
            kwargs={"expires": sweep_s})
        retention_s = int(getattr(settings, "F6_RETENTION_INTERVAL_SECONDS", 86400))
        sender.timer.call_repeatedly(
            retention_s, purge_retention.apply_async,
            kwargs={"expires": retention_s})
