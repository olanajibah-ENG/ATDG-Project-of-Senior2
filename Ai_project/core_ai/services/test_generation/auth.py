"""Owner checks for Feature 1 test jobs."""

from core_ai.authentication import TokenUser as TokenUser, UpmJWTAuthentication as UpmJWTAuthentication
from core_ai.services.test_generation import errors


def require_owner(job, user):
    """A job is readable only by the user who created it."""
    if str(job.get("user_id")) != str(getattr(user, "id", None)):
        raise errors.forbidden()
