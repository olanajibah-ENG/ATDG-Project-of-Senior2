"""F6 frontend test run API views (Spec 01)."""

import logging

import kombu
from django.http import HttpResponse
from celery import current_app
from django.conf import settings
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core_ai.services.frontend_testing.upm_access import (
    UpmJWTAuthentication,
    ensure_can_use_project,
)
from core_ai.services.frontend_testing import (
    RateLimiter,
    RunStatus,
    get_run_repo,
    new_run_id,
    validate_target_url,
)
from core_ai.repository.frontend_audit_repo import record_audit
from core_ai.repository.frontend_artifact_repo import get_artifact_store
from core_ai.services.frontend_testing.errors import (
    ApiError,
    artifacts_expired,
    not_found,
    service_unavailable,
    unauthorized,
)
from core_ai.serializers.frontend_test_serializer import (
    AISuggestSerializer,
    CreateRunSerializer,
    RunDetailSerializer,
    RunSerializer,
)
from core_ai.services.frontend_testing.scenario_validator import (
    validate_mode_fields,
    validate_secrets,
    validate_steps,
)
from core_ai.services.frontend_testing import secrets as f6_secrets
from core_ai.services.frontend_testing import ai_assist

logger = logging.getLogger(__name__)

# Spec 07: flat fields that map into the legacy configuration knobs.
_FLAT_CONFIG_KEYS = ("crawl_depth", "max_pages", "timeouts", "user_agent")
_SCENARIO_VIEWPORTS = ("desktop", "mobile")
_VIEWPORT_DEFS = {
    "desktop": {"name": "desktop", "width": 1280, "height": 800, "mobile": False},
    "mobile": {"name": "mobile", "width": 375, "height": 667, "mobile": True},
}


def _normalize_run_config(validated: dict):
    """Merge flat Spec-07 fields with legacy ``configuration{}``.

    Returns ``(mode, configuration, scenario_payload, secrets_map)``.
    ``scenario_payload``/``secrets_map`` are None/{} for smoke.
    """
    config = dict(validated.get("configuration") or {})
    flat_present = {k for k in validated if k != "configuration"}

    # Flat fields win over configuration keys.
    for key in _FLAT_CONFIG_KEYS:
        if key in validated:
            config[key] = validated[key]

    mode = validated.get("mode") or config.get("mode") or "smoke"
    if mode not in ("smoke", "scenario"):
        raise ApiError(
            "validation_error",
            "Invalid request data.",
            {"mode": [f"Unknown mode {mode!r}; expected 'smoke' or 'scenario'."]},
        )

    # Mode-field matrix over every field the client actually sent.
    present = set(flat_present) | set(config)
    matrix_err = validate_mode_fields(mode, present)
    if matrix_err is not None:
        raise ApiError(
            "validation_error", "Invalid request data.",
            {matrix_err["field"]: [matrix_err["message"]]},
        )

    scenario_payload = None
    secrets_map = {}
    if mode == "scenario":
        if validated.get("ownership_confirmed") is not True and \
                config.get("ownership_confirmed") is not True:
            raise ApiError(
                "validation_error", "Invalid request data.",
                {"ownership_confirmed": ["ownership_confirmed must be true for scenario runs."]},
            )

        raw_secrets = validated.get("secrets", config.get("secrets"))
        max_per_run = int(getattr(settings, "F6_SECRETS_MAX_PER_RUN", 20))
        secrets_map, err = validate_secrets(raw_secrets, max_per_run=max_per_run)
        if err is not None:
            raise ApiError(
                "validation_error", "Invalid request data.",
                {err["field"]: [err["message"]]},
            )

        raw_steps = validated.get("steps", config.get("steps"))
        if raw_steps is None:
            raise ApiError(
                "validation_error", "Invalid request data.",
                {"steps": ["steps is required for scenario runs."]},
            )
        max_steps = int(getattr(settings, "F6_SCENARIO_MAX_STEPS", 30))
        steps, err = validate_steps(
            raw_steps, secret_names=secrets_map.keys(), max_steps=max_steps)
        if err is not None:
            raise ApiError(
                "validation_error", "Invalid request data.",
                {err["field"]: [err["message"]]},
            )

        allow_submit = validated.get(
            "allow_submit", config.get("allow_submit", False))
        if not isinstance(allow_submit, bool):
            raise ApiError(
                "validation_error", "Invalid request data.",
                {"allow_submit": ["allow_submit must be a boolean."]},
            )

        raw_vports = validated.get("viewports", config.get("viewports"))
        if raw_vports is None:
            vport_names = ["desktop"]
        else:
            if not isinstance(raw_vports, list) or not raw_vports:
                raise ApiError(
                    "validation_error", "Invalid request data.",
                    {"viewports": ["viewports must be a non-empty list."]},
                )
            vport_names = []
            for v in raw_vports:
                if v not in _SCENARIO_VIEWPORTS:
                    raise ApiError(
                        "validation_error", "Invalid request data.",
                        {"viewports": [f"Unknown viewport {v!r}."]},
                    )
                if v not in vport_names:
                    vport_names.append(v)

        scenario_payload = {
            "steps": steps,
            "allow_submit": allow_submit,
            "viewports": vport_names,
        }

    # Spec 07: never persist scenario-only request fields inside the run
    # doc's configuration — secrets plaintext must not land in Mongo, and
    # steps/allow_submit live under run["scenario"] in normalized form.
    for key in ("steps", "secrets", "allow_submit", "viewports",
                "ownership_confirmed", "mode"):
        config.pop(key, None)

    return mode, config, scenario_payload, secrets_map


def _user_id(request):
    user = getattr(request, "user", None)
    return str(getattr(user, "id", getattr(user, "user_id", "unknown")))


def _utcnow_iso_view() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _f6_broker_connection():
    """Kombu connection to the F6 worker broker (Redis DB 1, Spec 04 OQ-4)."""
    return kombu.Connection(settings.F6_WORKER_BROKER_URL)


def _map_project_access_error(exc):
    code = getattr(exc, "code", None)
    http_status = getattr(exc, "http_status", None)
    if code == "unauthorized" or http_status == 401:
        return unauthorized("UPM refused the token.")
    if code == "not_found" or code == "forbidden" or http_status in (403, 404):
        return not_found("Project not found.", {"resource": "project"})
    return service_unavailable("Could not check the project with UPM. Try again shortly.")


def _ensure_project(project_id, request):
    token = request.META.get("HTTP_AUTHORIZATION", "").replace("Bearer ", "", 1)
    try:
        ensure_can_use_project(str(project_id), token)
    except Exception as exc:
        raise _map_project_access_error(exc)


def _list_runs(request, project_id):
    try:
        _ensure_project(project_id, request)
        runs = get_run_repo().list_by_project(str(project_id), _user_id(request))
        return Response({"runs": [RunSerializer(run).data for run in runs], "total": len(runs)}, status=200)
    except ApiError:
        raise
    except Exception as exc:
        logger.error("[F6] Mongo or infrastructure unavailable while listing runs: %s", exc)
        raise service_unavailable("A service this route needs did not answer. Try again shortly.")


class F6APIView(APIView):
    authentication_classes = [UpmJWTAuthentication]

    def handle_exception(self, exc):
        if isinstance(exc, (AuthenticationFailed, NotAuthenticated)):
            err = unauthorized("A valid access token is required.")
            return err.to_response(401)
        if isinstance(exc, ApiError):
            status_map = {
                "validation_error": 400,
                "unauthorized": 401,
                "not_found": 404,
                "rate_limited": 429,
                "service_unavailable": 503,
                "task_dispatch_failed": 503,
                "artifact_not_found": 404,
                "artifacts_expired": 410,
                "assist_invalid": 502,
            }
            return exc.to_response(status_map.get(exc.code, 500))
        return super().handle_exception(exc)


@method_decorator(csrf_exempt, name="dispatch")
class CreateRunView(F6APIView):
    def get(self, request, project_id):
        return _list_runs(request, project_id)

    def post(self, request, project_id):
        try:
            _ensure_project(project_id, request)
            serializer = CreateRunSerializer(data=request.data)
            if not serializer.is_valid():
                raise ApiError("validation_error", "Invalid request data.", serializer.errors)

            target_url = serializer.validated_data["target_url"]
            validate_target_url(target_url)

            mode, config, scenario_payload, secrets_map = _normalize_run_config(
                serializer.validated_data)

            user_id = _user_id(request)
            limiter = RateLimiter()
            limiter.check_rate_limit(user_id, str(project_id), target_url)

            run = {
                "project_id": str(project_id),
                "user_id": user_id,
                "target_url": target_url,
                "configuration": config,
                "mode": mode,
                "status": RunStatus.QUEUED,
                "error": None,
            }
            if scenario_payload is not None:
                run["scenario"] = scenario_payload
            created = get_run_repo().create(run)

            # Spec 07: persist encrypted secrets BEFORE dispatch; on failure
            # close the run so nothing references missing secrets.
            if secrets_map:
                try:
                    f6_secrets.store_for_run(
                        created["run_id"], user_id, secrets_map)
                except Exception as exc:
                    logger.error("[F6] Secret store failed for %s: %s",
                                 created["run_id"], exc)
                    try:
                        get_run_repo().update(created["run_id"], {
                            "status": RunStatus.ENVIRONMENT_ERROR,
                            "error": {
                                "code": "service_unavailable",
                                "message": "Secret storage unavailable.",
                                "details": {},
                            },
                            "finished_at": _utcnow_iso_view(),
                        })
                    except Exception:
                        pass
                    limiter.decrement_counters(user_id, target_url)
                    raise service_unavailable(
                        "Secret storage unavailable. Try again shortly.")

            record_audit(
                "created",
                f"user:{user_id}",
                created["run_id"],
                changes={
                    "project_id": str(project_id),
                    "status": "queued",
                    **({"secret_count": len(secrets_map)} if secrets_map else {}),
                },
            )
            try:
                current_app.send_task(
                    "f6.run_smoke",
                    args=[created["run_id"]],
                    queue="test_frontend",
                    connection=_f6_broker_connection(),
                )
            except Exception as exc:
                logger.error("[F6] Task dispatch failed: %s", exc)
                # The broker may have accepted the task before its acknowledgement
                # was lost. Only close a run which the worker has not claimed.
                closed = get_run_repo().update_if_status(
                    created["run_id"], RunStatus.QUEUED, {
                        "status": RunStatus.ENVIRONMENT_ERROR,
                        "error": {
                            "code": "task_dispatch_failed",
                            "message": "Task queue unavailable. Try again shortly.",
                            "details": {},
                        },
                        "finished_at": _utcnow_iso_view(),
                    },
                )
                if not closed:
                    current = get_run_repo().get(created["run_id"])
                    if current is not None:
                        return Response(RunSerializer(current).data, status=status.HTTP_202_ACCEPTED)
                f6_secrets.delete_for_run(created["run_id"])
                limiter.decrement_counters(user_id, target_url)
                raise ApiError(
                    "task_dispatch_failed",
                    "Task queue unavailable. Try again shortly.",
                )
            return Response(RunSerializer(created).data, status=status.HTTP_202_ACCEPTED)
        except ApiError:
            raise
        except Exception as exc:
            logger.error("[F6] Mongo or infrastructure unavailable while creating run: %s", exc)
            raise service_unavailable("A service this route needs did not answer. Try again shortly.")


@method_decorator(csrf_exempt, name="dispatch")
class ListRunsView(F6APIView):
    def get(self, request, project_id):
        return _list_runs(request, project_id)


@method_decorator(csrf_exempt, name="dispatch")
class GetRunView(F6APIView):
    def get(self, request, project_id, run_id):
        try:
            run = get_run_repo().get(run_id)
            if run is None:
                raise not_found("Run not found.")
            if run.get("user_id") != _user_id(request) or run.get("project_id") != str(project_id):
                raise not_found("Run not found.")
            return Response(RunDetailSerializer(run).data, status=200)
        except ApiError:
            raise
        except Exception as exc:
            logger.error("[F6] Mongo or infrastructure unavailable while getting run: %s", exc)
            raise service_unavailable("A service this route needs did not answer. Try again shortly.")


@method_decorator(csrf_exempt, name="dispatch")
class GetArtifactView(F6APIView):
    def get(self, request, project_id, run_id, artifact_id):
        try:
            run = get_run_repo().get(run_id)
            if run is None:
                raise not_found("Run not found.")
            if run.get("user_id") != _user_id(request) or run.get("project_id") != str(project_id):
                raise not_found("Run not found.")
        except ApiError:
            raise
        except Exception as exc:
            logger.error("[F6] Mongo or infrastructure unavailable while authorizing artifact: %s", exc)
            raise service_unavailable("A service this route needs did not answer. Try again shortly.")

        # Spec 05: artifacts_expired gate (Spec 06 purge sets the flag).
        if run.get("artifacts_expired"):
            raise artifacts_expired()

        try:
            artifact = get_artifact_store().get_artifact(run_id, artifact_id)
        except Exception as exc:
            logger.error("[F6] GridFS unavailable while fetching artifact %s: %s", artifact_id, exc)
            raise service_unavailable("A service this route needs did not answer. Try again shortly.")
        if artifact is None:
            raise not_found("Artifact not found.", {"resource": "artifact"})

        content_type = artifact.get("content_type") or "application/octet-stream"
        filename = artifact.get("filename") or artifact_id
        safe_name = "".join(ch for ch in filename if ch not in '"\\\r\n') or artifact_id

        response = HttpResponse(artifact["data"], content_type=content_type)
        response["X-Content-Type-Options"] = "nosniff"
        if content_type == "image/png":
            response["Content-Disposition"] = f'inline; filename="{safe_name}"'
            response["Cache-Control"] = "private, max-age=3600"
        else:
            response["Content-Disposition"] = f'attachment; filename="{safe_name}"'
        return response


@method_decorator(csrf_exempt, name="dispatch")
class AiScenarioSuggestView(F6APIView):
    """Spec 08: advisory AI scenario suggestions (suggest_only).

    Returns a validated ``steps[]`` draft. Never creates a run doc,
    never enqueues a Celery task, never stores secrets.
    """

    def post(self, request, project_id):
        audit_changes = {"project_id": str(project_id), "status": "failed"}
        try:
            _ensure_project(project_id, request)
            serializer = AISuggestSerializer(data=request.data)
            if not serializer.is_valid():
                raise ApiError("validation_error", "Invalid request data.", serializer.errors)
            # DRF ignores undeclared keys; the assist contract rejects them.
            unknown = set(request.data.keys()) - {
                "target_url", "goal", "ownership_confirmed",
                "secret_names", "context"}
            if unknown:
                raise ApiError(
                    "validation_error", "Invalid request data.",
                    {"unknown_fields": [f"Unknown field {k!r}." for k in sorted(unknown)]},
                )

            data = serializer.validated_data
            if data.get("ownership_confirmed") is not True:
                raise ApiError(
                    "validation_error", "Invalid request data.",
                    {"ownership_confirmed": ["ownership_confirmed must be true."]},
                )

            target_url = data["target_url"]
            validate_target_url(target_url)
            goal = data["goal"].strip()
            if not goal or len(goal) > 2000:
                raise ApiError(
                    "validation_error", "Invalid request data.",
                    {"goal": ["goal must be 1-2000 characters."]},
                )
            secret_names = ai_assist.normalize_secret_names(
                data.get("secret_names"))

            user_id = _user_id(request)
            draft = ai_assist.suggest(
                target_url=target_url,
                goal=goal,
                secret_names=secret_names,
                context_mode=data.get("context") or "none",
                owner_id=user_id,
            )

            audit_changes.update({
                "status": "completed",
                "steps_count": len(draft["suggested_steps"]),
                "model": draft["usage"].get("model"),
                "prompt_tokens": draft["usage"].get("prompt_tokens"),
                "completion_tokens": draft["usage"].get("completion_tokens"),
                "error_code": None,
            })
            record_audit(
                "ai_suggestion", f"user:{user_id}", None,
                changes=audit_changes,
            )
            return Response(draft, status=200)
        except ApiError as exc:
            audit_changes.update({
                "status": ("quota_blocked" if exc.code == "rate_limited"
                           else "unavailable" if exc.code == "service_unavailable"
                           else "failed"),
                "error_code": exc.code,
            })
            try:
                record_audit(
                    "ai_suggestion",
                    f"user:{_user_id(request)}",
                    None,
                    changes=audit_changes,
                )
            except Exception:
                pass
            raise
