"""
F6 error handling.

Mirrors Feature 1's error shape: {"error": {"code": <string>, "message": <string>, "details": <dict>}}.
"""

from typing import Any, Dict
from rest_framework.response import Response


class ApiError(Exception):
    """Base exception for F6 API errors."""

    def __init__(self, code: str, message: str, details: Dict[str, Any] | None = None):
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(self.message)

    def body(self) -> Dict[str, Any]:
        """Return the error response body."""
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}

    def to_response(self, status: int) -> Response:
        """Convert this error to a DRF Response."""
        response = Response(self.body(), status=status)
        if status == 401:
            response["WWW-Authenticate"] = "Bearer"
        if status == 429:
            retry_after = self.details.get("retry_after_seconds")
            if isinstance(retry_after, int) and retry_after >= 0:
                response["Retry-After"] = str(retry_after)
        return response


def validation_error(message: str, details: Dict[str, Any] | None = None) -> ApiError:
    """Create a validation error (400)."""
    return ApiError("validation_error", message, details)


def unauthorized(message: str, details: Dict[str, Any] | None = None) -> ApiError:
    """Create an unauthorized error (401)."""
    return ApiError("unauthorized", message, details)


def not_found(message: str, details: Dict[str, Any] | None = None) -> ApiError:
    """Create a not found error (404)."""
    return ApiError("not_found", message, details)


def service_unavailable(message: str, details: Dict[str, Any] | None = None) -> ApiError:
    """Create a service unavailable error (503)."""
    return ApiError("service_unavailable", message, details)


def rate_limited(message: str, details: Dict[str, Any] | None = None) -> ApiError:
    """Create a rate limited error (429)."""
    return ApiError("rate_limited", message, details)


def artifacts_expired(message: str = "Artifacts were purged after retention",
                      details: Dict[str, Any] | None = None) -> ApiError:
    """Create an artifacts-expired error (410, Spec 05)."""
    return ApiError("artifacts_expired", message, details)
