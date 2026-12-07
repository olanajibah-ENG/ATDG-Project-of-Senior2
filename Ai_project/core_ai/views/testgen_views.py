"""The three routes of S1. Thin: validate, call the logic, shape the answer.

    POST /api/analysis/tests/jobs/                 start a job            → 202
    GET  /api/analysis/tests/jobs/{job_id}/        status, stage, progress, files
    GET  /api/analysis/tests/jobs/{job_id}/plan/   units, skipped, work_items_count
    GET  /api/analysis/tests/jobs/{job_id}/records/                list of work items (no code)
    GET  /api/analysis/tests/jobs/{job_id}/records/{record_id}/    one work item, with its test code
"""
import hashlib
import json
import logging
from datetime import datetime

from django.conf import settings
from django.http import HttpResponse
from rest_framework import exceptions
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core_ai.serializers import testgen_serializer as serializers
from core_ai.services.test_generation import errors, project_access, staleness
from core_ai.services.test_generation import repo as repo_module
from core_ai.services.test_generation import readers as readers_module
from core_ai.services.test_generation import records as records_module
from core_ai.services.test_generation import runs as runs_module
from core_ai.services.test_generation import scope as scope_module
from core_ai.services.test_generation import subset_runs
from core_ai.services.test_generation.auth import UpmJWTAuthentication, require_owner
from core_ai.services.test_generation.statuses import FileStatus, JobStatus

logger = logging.getLogger(__name__)


def _bearer_token(request):
    parts = request.META.get("HTTP_AUTHORIZATION", "").split()
    return parts[1] if len(parts) == 2 else ""


def _enqueue(job_id):
    from core_ai.celery_tasks import testgen_tasks as tasks

    tasks.enqueue_advance(job_id)


class JobApiView(APIView):
    """Every test route: a UPM token is required, and every error uses the common body."""

    authentication_classes = [UpmJWTAuthentication]
    permission_classes = [IsAuthenticated]

    def handle_exception(self, exc):
        if isinstance(exc, errors.ApiError):
            return errors.to_response(exc)
        if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
            return errors.to_response(errors.unauthorized(str(exc.detail)))
        if isinstance(exc, exceptions.PermissionDenied):
            return errors.to_response(errors.forbidden(str(exc.detail)))
        if isinstance(exc, exceptions.ParseError):
            return errors.to_response(errors.validation_error("The request body is not valid JSON."))
        return super().handle_exception(exc)

    def _owned_job(self, request, job_id):
        repo = repo_module.get_job_repo()
        job = repo.get(job_id)
        if job is None:
            raise errors.not_found()
        require_owner(job, request.user)
        # A job whose background work never arrived is reported as failed, not left pending forever.
        return staleness.fail_if_stale(
            job, repo, datetime.utcnow(),
            getattr(settings, "TESTGEN_QUEUE_TIMEOUT_SECONDS", 120),
            getattr(settings, "TESTGEN_GATE_MAX_WAIT_SECONDS", 600),
        )


class JobListView(JobApiView):
    def post(self, request):
        data = serializers.validate_start_request(request.data)
        # Only the project's owner may start a job on it: UPM decides, with the caller's token.
        project_access.ensure_can_use_project(data["project_id"], _bearer_token(request))
        scope = scope_module.resolve(data, readers_module.get_reader())

        files = [{
            "path": f["path"], "file_id": f["file_id"], "file_type": f["file_type"],
            "status": FileStatus.PENDING, "reason": None,
            "analysis_requests": 0, "requested_at": None,
        } for f in scope.files]

        job = repo_module.new_job(
            user_id=request.user.id,
            project_id=scope.project_id,
            version_number=scope.version_number,
            paths=scope.paths,
            levels=scope.levels,
            files=files,
        )
        repo = repo_module.get_job_repo()
        key = request.headers.get("Idempotency-Key")
        if key:
            effective = [scope.project_id, scope.version_number, sorted(scope.paths), sorted(scope.levels)]
            normalized = json.dumps(effective, ensure_ascii=False, separators=(",", ":"), default=str)
            request_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
            job.update(idempotency_key=key, creation_request_hash=request_hash)
            job, created = repo.create_or_replay(job)
            if not created:
                if job["creation_request_hash"] != request_hash:
                    raise errors.ApiError(409, "idempotency_key_conflict", "This key already belongs to a different request.")
                return Response(serializers.start_response(job), status=200)
        else:
            job = repo.create(job)
        _enqueue(job["job_id"])
        logger.info("[TESTS] job %s created: project=%s version=%s files=%d",
                    job["job_id"], scope.project_id, scope.version_number, len(files))
        return Response(serializers.start_response(job), status=202)


class JobDetailView(JobApiView):
    def get(self, request, job_id):
        job = self._owned_job(request, job_id)
        records = records_module.get_record_repo().list(job_id) if job.get("records_created") else []
        return Response(serializers.status_response(job, records))


def _enqueue_cancellation(job_id):
    from core_ai.celery_tasks.testgen_tasks import finalize_cancellation

    finalize_cancellation.delay(job_id)


class JobCancelView(JobApiView):
    def post(self, request, job_id):
        self._owned_job(request, job_id)
        job, created = repo_module.get_job_repo().request_cancellation(job_id, datetime.utcnow())
        if not job:
            raise errors.ApiError(409, "job_not_cancellable", "The job has already finished.")
        if job["status"] != JobStatus.CANCELLED:
            _enqueue_cancellation(job_id)
        timestamp = job["cancel_requested_at"]
        return Response(
            {"job_id": job_id, "status": job["status"], "cancel_requested_at": timestamp.isoformat() + "Z"},
            status=202 if created else 200,
        )


def _enqueue_subset(run_id):
    from core_ai.celery_tasks.testgen_tasks import subset_run

    subset_run.delay(run_id)


class JobSubsetRunsView(JobApiView):
    def post(self, request, job_id):
        job = self._owned_job(request, job_id)
        subset_runs.require_eligible(job)
        run = subset_runs.create_run(
            job, request.data, records_module.get_record_repo(), subset_runs.MongoSubsetRunRepo(),
        )
        _enqueue_subset(run["run_id"])
        return Response(subset_runs.response(run, queued=True), status=202)


class JobSubsetRunDetailView(JobApiView):
    def get(self, request, job_id, run_id):
        self._owned_job(request, job_id)
        run = subset_runs.MongoSubsetRunRepo().get(run_id)
        if run is None or run["job_id"] != job_id:
            raise errors.not_found()
        return Response(subset_runs.response(run))


class JobPlanView(JobApiView):
    def get(self, request, job_id):
        job = self._owned_job(request, job_id)
        if job.get("plan") is None:
            if job.get("status") == JobStatus.FAILED:
                raise errors.plan_not_ready("The job failed before a plan was built. Read the job for the error.")
            raise errors.plan_not_ready()
        return Response(serializers.plan_response(job))


class JobRecordsView(JobApiView):
    def get(self, request, job_id):
        self._owned_job(request, job_id)
        filters = serializers.validate_record_filters(request.query_params)
        records = records_module.get_record_repo().list(job_id, **filters)
        return Response(serializers.records_response(records))


class JobRecordDetailView(JobApiView):
    def get(self, request, job_id, record_id):
        job = self._owned_job(request, job_id)
        record = records_module.get_record_repo().get(record_id)
        if record is None or record["job_id"] != job_id:
            raise errors.not_found("No record with that id in this job.")
        return Response(serializers.record_detail_response(record, job.get("version_number")))


class JobCoverageView(JobApiView):
    """GET jobs/{job_id}/coverage/ — the report of the final all-pass run (S3)."""

    def get(self, request, job_id):
        job = self._owned_job(request, job_id)
        if job["status"] not in JobStatus.FINAL:
            raise errors.coverage_not_ready()
        return Response(serializers.coverage_response(job))


class JobBundleView(JobApiView):
    """GET jobs/{job_id}/bundle/ — the ready tests as one ZIP, built in memory (S3)."""

    def get(self, request, job_id):
        from core_ai.services.test_generation.bundle import build_bundle

        job = self._owned_job(request, job_id)
        if job["status"] not in JobStatus.FINAL:
            raise errors.bundle_not_ready()
        records = records_module.get_record_repo().list(job_id)
        final_run = runs_module.get_run_repo().get(job["final_run_id"]) if job.get("final_run_id") else None
        name, data = build_bundle(job, records, final_run)
        response = HttpResponse(data, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response
