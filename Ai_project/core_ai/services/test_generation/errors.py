"""Error codes of the test routes and the one body shape every error uses."""

from core_ai.api_errors import ApiError, service_unavailable, to_response, unauthorized, validation_error


def forbidden(message="This job belongs to another user."):
    return ApiError(403, "forbidden", message)


def not_found(message="No job with that id."):
    return ApiError(404, "not_found", message)


def plan_not_ready(message="The plan is not ready yet. Poll the job and try again."):
    return ApiError(409, "plan_not_ready", message)


def no_python_files(message="The selection contains no Python file."):
    return ApiError(422, "no_python_files", message)


def coverage_not_ready(message="The coverage is not ready yet: the job has not finished. Poll the job and try again."):
    return ApiError(409, "coverage_not_ready", message)


def bundle_not_ready(message="The package is not ready yet: the job has not finished. Poll the job and try again."):
    return ApiError(409, "bundle_not_ready", message)
