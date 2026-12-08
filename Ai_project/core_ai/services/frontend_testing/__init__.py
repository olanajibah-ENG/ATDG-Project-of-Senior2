"""
F6: Frontend UI Testing (Playwright) - API Foundation

This package provides the foundational API, persistence, and security layer
for frontend UI testing with Playwright. Spec 01 covers API endpoints,
MongoDB collections, Redis DB 1 integration, SSRF L1 protection, and rate limiting.
"""

from core_ai.models.frontend_testing import new_run_id, new_artifact_id
from .errors import ApiError, validation_error, unauthorized, not_found, service_unavailable, rate_limited
from .statuses import RunStatus
from core_ai.repository.frontend_run_repo import (
    FrontendRunRepo,
    InMemoryFrontendRunRepo,
    MongoFrontendRunRepo,
    get_run_repo,
    set_run_repo,
)
from .upm_access import UpmJWTAuthentication, ensure_can_use_project, get_mongo_db
from .url_validator import validate_target_url
from .rate_limiter import RateLimiter

__all__ = [
    # Models
    "new_run_id",
    "new_artifact_id",
    # Errors
    "ApiError",
    "validation_error",
    "unauthorized",
    "not_found",
    "service_unavailable",
    "rate_limited",
    # Statuses
    "RunStatus",
    # Repository
    "FrontendRunRepo",
    "InMemoryFrontendRunRepo",
    "MongoFrontendRunRepo",
    "get_run_repo",
    "set_run_repo",
    # Seam module (allowed shared imports)
    "UpmJWTAuthentication",
    "ensure_can_use_project",
    "get_mongo_db",
    # Validators
    "validate_target_url",
    # Rate limiting
    "RateLimiter",
]
