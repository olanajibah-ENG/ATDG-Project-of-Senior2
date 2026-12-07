class QuotaExceeded(Exception):
    """The caller's quota cannot admit the request."""

    def __init__(self, message, *, window_start=None, quota=None):
        super().__init__(message)
        self.window_start = window_start
        self.quota = quota

    def as_error(self):
        return {"code": "quota_blocked", "message": "Daily AI quota exceeded.", "quota": self.quota}


class ModelUnavailable(Exception):
    """The model could not answer the request."""


class GatewayUnavailable(Exception):
    """The gateway cannot process the request."""


class AdmissionUnavailable(GatewayUnavailable):
    """Admission failed before any provider dispatch; retrying the call is safe."""
