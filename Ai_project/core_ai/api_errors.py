"""Shared API error envelope for AI service endpoints."""


class ApiError(Exception):
    def __init__(self, http_status, code, message, details=None):
        super().__init__(message)
        self.http_status = http_status
        self.code = code
        self.message = message
        self.details = details or {}

    def body(self):
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


def validation_error(message, details=None):
    return ApiError(400, "validation_error", message, details)


def unauthorized(message="A valid access token is required."):
    return ApiError(401, "unauthorized", message)


def forbidden(message):
    return ApiError(403, "forbidden", message)


def not_found(message):
    return ApiError(404, "not_found", message)


def service_unavailable(message="A service this route needs did not answer. Try again shortly."):
    return ApiError(503, "service_unavailable", message)


def to_response(err):
    from rest_framework.response import Response

    response = Response(err.body(), status=err.http_status)
    if err.http_status == 401:
        response["WWW-Authenticate"] = "Bearer"
    return response
